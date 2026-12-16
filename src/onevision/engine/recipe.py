"""레시피(검사 단계 목록)와 실행 전 검증 (개발계획 6장·7장, FLOW-004).

레시피를 만들 때 설정·자원을 복사해 읽기 전용으로 고정한다 (= 실행 스냅샷).
만든 뒤 바깥에서 원래 dict·배열을 고쳐도 레시피는 바뀌지 않는다.
→ 검사 중 화면에서 설정을 고쳐도 진행 중인 검사에 섞이지 않는다.

입력 연결(Step.inputs: 포트 키 → 출처)의 출처 표기:
  "frame"            검사할 영상 (FrameRef.image)
  "resource:<이름>"  레시피 자원 (흰 종이 기준 영상, ROI, 도포 경로 등)
  "<노드 ID>.<포트>"  앞 단계의 출력. 뒤 단계를 가리키면 거절 (순서 = 실행 순서, 순환 없음)
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

import numpy as np

from onevision.domain.ai_model import AnomalyModel
from onevision.domain.calibration import Calibration
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import BeadPath, PartRegion, RectROI
from onevision.domain.tool import ParamValue, PortType
from onevision.tools.base import Tool

FRAME = "frame"
RESOURCE = "resource:"
Registry = Mapping[str, Callable[[], Tool]]  # 도구 종류 ID → 도구를 만드는 함수


@dataclass(frozen=True)
class Step:
    node_id: str
    tool_type_id: str
    config: Mapping[str, ParamValue]
    inputs: Mapping[str, str]

    def __post_init__(self) -> None:
        if not self.node_id or "." in self.node_id:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"노드 ID가 비었거나 '.'이 들어감: {self.node_id!r}")
        object.__setattr__(self, "config", MappingProxyType(dict(self.config)))
        object.__setattr__(self, "inputs", MappingProxyType(dict(self.inputs)))


def _freeze(value: object) -> object:
    if isinstance(value, np.ndarray):
        copy = np.array(value, copy=True)
        copy.flags.writeable = False
        return copy
    if isinstance(value, (RectROI, PartRegion, BeadPath, AnomalyModel, Calibration)):
        return value  # 이미 바꿀 수 없음
    raise DomainError(
        ErrorCode.INVALID_CONFIG,
        f"검사 설정 자원은 영상·ROI·부품 영역·도포 경로·AI 모델·보정만 가능 ({type(value).__name__})",
    )


def resource_port_type(value: object) -> PortType:
    """레시피 자원의 입력 형식 (ROI → Region, 도포 경로 → Path, AI 모델 → Model, 그 밖 = 영상)."""
    if isinstance(value, RectROI | PartRegion):
        return PortType.REGION
    if isinstance(value, AnomalyModel):
        return PortType.MODEL
    if isinstance(value, Calibration):
        return PortType.CALIBRATION
    return PortType.PATH if isinstance(value, BeadPath) else PortType.IMAGE


@dataclass(frozen=True)
class Recipe:
    recipe_id: str
    revision: int  # 저장할 때마다 올린다 (D08)
    steps: tuple[Step, ...]
    resources: Mapping[str, object]

    def __post_init__(self) -> None:
        if not self.recipe_id or self.revision < 1:
            raise DomainError(
                ErrorCode.INVALID_CONFIG, f"검사 설정 ID·버전이 잘못됨 ({self.recipe_id!r}, {self.revision})"
            )
        object.__setattr__(self, "steps", tuple(self.steps))
        frozen = {name: _freeze(v) for name, v in self.resources.items()}
        object.__setattr__(self, "resources", MappingProxyType(frozen))

    @property
    def version(self) -> str:
        return f"{self.recipe_id}@{self.revision}"


@dataclass(frozen=True)
class CompiledStep:
    step: Step
    tool: Tool


NO_STEPS = "검사 단계가 없음 (검사 편집기에서 도구를 하나 이상 넣으세요)"


def compile_recipe(recipe: Recipe, registry: Registry, allow_empty: bool = False) -> tuple[CompiledStep, ...]:
    """실행 전 검증. 문제를 모두 모아 한 번에 INVALID_CONFIG로 알린다 (하나라도 있으면 실행하지 않음).
    allow_empty: 단계가 없어도 통과 (11/30: 새 검사 설정은 빈 채로 시작해 편집기에서 도구를 넣음.
    검사는 엔진이 막음)."""
    problems: list[str] = []
    outputs: dict[str, PortType] = {}  # 앞 단계까지 나온 "노드.포트" → 형식
    compiled = []
    seen: set[str] = set()
    for step in recipe.steps:
        where = f"{step.node_id}({step.tool_type_id})"
        if step.node_id in seen:
            problems.append(f"{where}: 노드 ID 중복")
            continue
        seen.add(step.node_id)
        factory = registry.get(step.tool_type_id)
        if factory is None:
            problems.append(f"{where}: 등록되지 않은 도구")  # 누락 도구를 조용히 건너뛰지 않는다 (6장)
            continue
        tool = factory()
        try:
            tool.spec.validate(step.config)
        except DomainError as e:
            problems.append(f"{where}: {e}")
        ports = {p.key: p.port_type for p in tool.spec.inputs}
        resource_only = {p.key for p in tool.spec.inputs if p.resource_only}
        optional = {p.key for p in tool.spec.inputs if p.optional}
        for key in sorted(set(step.inputs) - set(ports)):
            problems.append(f"{where}: 없는 입력 포트 {key}")
        for key, need in ports.items():
            source = step.inputs.get(key)
            if source is None:
                if key not in optional:
                    problems.append(f"{where}: 입력 {key}가 연결되지 않음")
                continue
            if key in resource_only and not source.startswith(RESOURCE):
                problems.append(f"{where}: 입력 {key}는 검사 설정 기준 데이터만 연결 가능 ({source})")
                continue
            if source == FRAME:
                found: PortType | None = PortType.IMAGE
            elif source.startswith(RESOURCE):
                name = source.removeprefix(RESOURCE)
                found = resource_port_type(recipe.resources[name]) if name in recipe.resources else None
            else:
                found = outputs.get(source)
            if found is None:
                problems.append(f"{where}: 입력 {key}의 출처 {source}가 없음 (뒤 단계·없는 자원 포함)")
            elif found is not need:
                problems.append(f"{where}: 입력 {key}는 {need}인데 {source}는 {found}")
        outputs.update({f"{step.node_id}.{p.key}": p.port_type for p in tool.spec.outputs})
        compiled.append(CompiledStep(step, tool))
    if not recipe.steps and not allow_empty:
        problems.append(NO_STEPS)
    if problems:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"{recipe.version} 실행 전 검증 실패: " + " / ".join(problems))
    return tuple(compiled)
