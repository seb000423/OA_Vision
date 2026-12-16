"""레시피 편집본: 편집기에서 바꾼 내용과 되돌리기·되돌리기 취소 (ROI-004, P2-02, 설정 값 C2, 단계 구성 P2-04).

- 열어 둔 레시피 파일 내용(RecipeFile)에서 시작해 바꾼 결과를 새 RecipeFile로 들고 있다.
  운전에서 실행 중인 레시피는 바뀌지 않는다 (운전 적용은 P2-07).
- 바꿀 때마다 바꾸기 전 상태와 바꾼 것(Change)을 쌓는다. 되돌리면 되돌리기 취소 목록으로 옮기고,
  새로 바꾸면 그 목록을 비운다.
  목록은 레시피 전체에 하나다 (단계별이 아님). 화면은 돌려받은 Change로 그 단계를 보여 준다.
- 저장은 늘 새 리비전 파일로 한다 (P2-02 ③). 원래 파일은 덮어쓰지 않는다.
  저장한 파일을 다시 읽어 같은지 확인하고, 그 파일에서 편집을 새로 시작한다 (되돌리기 기록은 비움).
- Qt를 쓰지 않으므로 화면 없이 시험할 수 있다. 마우스 편집(P2-02 ②)도 같은 set_roi를 부른다.
- 단계 넣기·빼기·복제·순서 이동·입력 바꾸기 (P2-04, 명세서 워크플로우 편집기 '구성 편집'):
  넣으면 입력을 앞 단계 결과에 자동으로 잇고, 그 결과를 쓰던 뒤 단계는 새 단계 결과를 받게 다시 잇는다.
  빼면 그 단계 결과를 쓰던 뒤 단계를 뺀 단계가 받던 입력으로 다시 잇는다. 이을 것이 없으면 끊긴 채로 두고
  connection_problem()이 사유를 알린다 (저장은 save_recipe의 검증이 막음). 화면에는 problem_text()가
  끊긴 입력을 "2 도포 – 입력 '도포 경로' 미연결"처럼 화면 이름으로 줄여 보인다.
  순서 이동은 연결이 깨져도 옮긴다 (11/30, 전에는 거절): 이을 수 없는 입력은 끊긴 채로 두고 problem_text()가
  알린다. 끊긴 채로는 저장·검사가 안 되므로(save_recipe·엔진 검증) 잘못된 순서로 검사하지는 않는다.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import BeadPath, PartRegion, RectROI
from onevision.domain.tool import ParamSpec, PortType, ToolSpec
from onevision.engine.recipe import FRAME, RESOURCE, Registry, Step
from onevision.storage.ai_model_file import ModelRef
from onevision.storage.calibration_file import CalibrationRef
from onevision.storage.recipe_file import (
    INFO_FIELDS,
    ImageRef,
    RecipeFile,
    Resource,
    check_connections,
    dumps,
    load_recipe,
    next_revision,
    resource_type,
    save_recipe,
)

EDITABLE_INFO = ("model", "part_number", "description")  # 편집기에서 고치는 정보 칸 (작성자는 저장할 때 자동)


@dataclass(frozen=True)
class Change:
    """바꾼 것 하나: 어디(단계 또는 ROI)의 무엇을 무엇에서 무엇으로. 되돌릴 때 화면이 그 단계로 넘어가는 데 쓴다."""

    node_id: str | None  # 설정 값을 바꾼 단계 (ROI면 None)
    roi: str | None  # 바꾼 ROI 이름 (설정 값이면 None)
    label: str  # 항목 표시명 (예: 임계값)
    old: object
    new: object
    structure: bool = False  # 단계 넣기·빼기·이동 (값 '전 → 후' 대신 label만 보임)


def spec_of(registry: Registry, tool_type_id: str) -> ToolSpec:
    factory = registry.get(tool_type_id)
    if factory is None:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"등록되지 않은 도구 {tool_type_id}")
    return factory().spec


def sources_before(recipe: RecipeFile, index: int, registry: Registry) -> dict[str, PortType]:
    """index번 단계가 입력으로 쓸 수 있는 출처 → 형식: 검사 영상, 레시피 자원, 앞 단계 출력 (가까운 단계가 뒤에)."""
    found: dict[str, PortType] = {FRAME: PortType.IMAGE}
    for name, resource in recipe.resources.items():
        found[RESOURCE + name] = resource_type(resource)
    for step in recipe.steps[:index]:
        factory = registry.get(step.tool_type_id)
        if factory is not None:
            found.update({f"{step.node_id}.{p.key}": p.port_type for p in factory().spec.outputs})
    return found


def check_views(recipe: RecipeFile, index: int, registry: Registry) -> set[str]:
    """index번 단계 앞 단계들의 확인용 그림 출력 (색 뜻이 붙은 '보기': 도포 보기·윤곽 보기·AI 보기 등).
    새 단계를 넣을 때 이런 그림에는 자동으로 잇지 않는다 (11/12: 도포 뒤에 넣은 AI 이상 탐지가 정렬 영상 대신
    '도포 보기'에 이어져 빨강·초록이 칠해진 그림을 검사했음). 입력 칸에서 사용자가 고르는 것은 그대로 됨."""
    views: set[str] = set()
    for step in recipe.steps[:index]:
        factory = registry.get(step.tool_type_id)
        if factory is not None:
            views.update(f"{step.node_id}.{p.key}" for p in factory().spec.outputs if p.legend)
    return views


def pass_through(spec: ToolSpec) -> dict[PortType, str]:
    """형식 → 출력 키: 입력과 같은 이름·형식으로 내는 출력 (블러 image → image, 팽창 mask → mask 등).
    이런 출력만 '받은 것을 처리해 다음 단계로 넘기는 결과'로 보고, 넣기·옮기기 때 뒤 단계를 이 결과로 다시 잇는다.
    확인용 그림(영상 정렬 '윤곽 보기' view, 도포 '도포 보기' view)으로는 잇지 않는다 (11/9: 도포를 정렬 앞에 넣자
    영상 정렬 입력이 '도포 보기'로 바뀌었음)."""
    ins = {(p.key, p.port_type) for p in spec.inputs}
    return {p.port_type: p.key for p in spec.outputs if (p.key, p.port_type) in ins}


def auto_inputs(spec: ToolSpec, available: dict[str, PortType]) -> dict[str, str]:
    """새 단계 입력을 자동으로 잇는다. 1) 포트 이름과 같은 자원 (흰 기준 영상 white, roi)
    2) 형식이 같은 가장 가까운 앞 단계 출력·검사 영상 3) 형식이 같은 첫 자원. 셋 다 없으면 잇지 않는다.
    기준 데이터만 받는 입력(resource_only)은 1)만 본다: 다른 용도의 기준 영상(흰 종이 등)에 멋대로 잇지 않고
    끊긴 채로 두어 사용자가 고르게 한다 (11/9).
    2)에서 그 단계가 같은 형식 출력을 여럿 내면 포트 이름이 같은 것, 없으면 첫 출력(주 결과)을 고른다
    (11/9: 영상 정렬 뒤에 넣은 도구가 '정렬 영상' 대신 마지막 출력인 확인용 '윤곽 보기'에 이어졌음).
    같은 형식 입력이 둘인 도구(영상 합·AND 등)는 B를 A와 다른, 그다음으로 가까운 단계에 잇는다.
    그런 단계가 없으면 A와 같은 곳에 잇는다 (11/10: 둘 다 바로 앞 단계면 자기 자신과 계산이라 뜻이 없음)."""
    inputs: dict[str, str] = {}
    used: set[str] = set()  # 이미 이은 단계 (두 영상을 받는 도구의 B는 A와 다른 단계에 잇는다)
    for port in spec.inputs:
        same = RESOURCE + port.key
        nearest = [s for s, t in available.items() if t is port.port_type and not s.startswith(RESOURCE)]
        nearest = [s for s in nearest if s.split(".", 1)[0] not in used] or nearest
        resources = [s for s, t in available.items() if t is port.port_type]
        if available.get(same) is port.port_type:
            inputs[port.key] = same
        elif port.resource_only:
            continue
        elif nearest:
            node = nearest[-1].split(".", 1)[0]
            outputs = [s for s in nearest if s.split(".", 1)[0] == node]
            inputs[port.key] = next((s for s in outputs if s == f"{node}.{port.key}"), outputs[0])
            used.add(node)
        elif resources and port.port_type is not PortType.REGION:
            # ROI는 '첫 ROI 자원'에 잇지 않는다: 다른 단계 ROI(패턴 학습 영역 등)를 캘리퍼 영역으로 쓰게 됨 (11/18)
            inputs[port.key] = resources[0]
    return inputs


PATH_NAME = "path"  # 편집기에서 처음 그린 도포 경로의 자원 이름 (예제 coating 레시피와 같음)

# 기준 데이터만 받는 입력: 레시피에 그 형식 자원이 하나도 없으면 원인으로 덧붙인다
NO_RESOURCE = {
    PortType.PATH: "검사 설정에 경로 없음",
    PortType.REGION: "검사 설정에 ROI 없음",
    PortType.IMAGE: "검사 설정에 기준 영상 없음",
    PortType.CALIBRATION: "보정 칸에서 계산·저장",
}


def missing_inputs(recipe: RecipeFile, registry: Registry) -> list[str]:
    """연결 안 된 입력(출처가 없거나 사라진 것)을 화면 이름으로.
    예: "2 도포 – 입력 '도포 경로' 미연결 (레시피에 경로 없음)".
    11/9: 실행 전 검증 문장(coating(coating): 입력 path가 연결되지 않음)은 내부 이름이라 어느 단계의 무엇인지 몰랐음.
    형식이 안 맞는 연결 등 다른 문제는 넣지 않는다 (connection_problem의 원래 문장으로 보임)."""
    have = {resource_type(r) for r in recipe.resources.values()}
    texts = []
    for index, step in enumerate(recipe.steps):
        factory = registry.get(step.tool_type_id)
        if factory is None:
            continue
        spec = factory().spec
        available = sources_before(recipe, index, registry)
        for port in spec.inputs:
            source = step.inputs.get(port.key)
            if source is None and port.optional:
                continue
            if source in available and not (port.resource_only and not source.startswith(RESOURCE)):
                continue
            text = f"{index + 1} {spec.display_name} – 입력 '{port.label}' 미연결"
            if port.resource_only and port.port_type in NO_RESOURCE and port.port_type not in have:
                text += f" ({NO_RESOURCE[port.port_type]})"
            texts.append(text)
    return texts


REFERENCE_BRIGHT_CHANGE = 50.0  # [이 사진을 기준으로]가 켜는 허용 밝기 변화 (%) = 도포 덮임 비율 기본값


class RecipeDraft:
    def __init__(self, original: RecipeFile) -> None:
        self._start(original)

    def _start(self, original: RecipeFile) -> None:
        self.original = original
        self.current = original
        self._undo: list[tuple[RecipeFile, Change]] = []  # (바꾸기 전 레시피, 그때 바꾼 것)
        self._redo: list[tuple[RecipeFile, Change]] = []

    @property
    def version(self) -> str:
        return f"{self.current.recipe_id}@{self.current.revision}"

    def rename(self, name: str) -> bool:
        """화면에 보이는 레시피 이름을 바꾼다 (앞뒤 빈칸은 뺌). 같으면 False. 비었거나 여러 줄이면 DomainError."""
        name = name.strip()
        if name == self.current.name:
            return False
        self._push(replace(self.current, name=name), Change(None, None, "검사 설정 이름", self.current.name, name))
        return True

    def set_info(self, key: str, value: str) -> bool:
        """모델명·품번·설명을 바꾼다 (앞뒤 빈칸은 뺌, 비워도 됨). 같으면 False. 여러 줄이면 DomainError."""
        if key not in EDITABLE_INFO:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"편집기에서 고치는 정보 칸이 아님: {key}")
        value, old = value.strip(), getattr(self.current, key)
        if value == old:
            return False
        changes: dict[str, Any] = {key: value}
        self._push(replace(self.current, **changes), Change(None, None, INFO_FIELDS[key], old, value))
        return True

    @property
    def rois(self) -> dict[str, RectROI]:
        return {name: r for name, r in self.current.resources.items() if isinstance(r, RectROI)}

    @property
    def changes(self) -> list[Change]:
        """연(저장한) 뒤 지금까지 바꾼 것, 바꾼 순서 (되돌린 것은 빠짐). 저장 기록(운영 이벤트)에 씀."""
        return [change for _, change in self._undo]

    @property
    def modified(self) -> bool:
        """원래 파일 내용과 다른지 (바꿨다가 되돌려 같아지면 False)."""
        return self.current != self.original

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def path_name(self, node_id: str) -> str:
        """이 단계 도포 경로 입력이 쓰는 자원 이름 (아직 안 이어졌으면 'path')."""
        step = self.current.steps[self._index(node_id)]
        source = next((s for s in step.inputs.values() if s.startswith(RESOURCE)), "")
        name = source.removeprefix(RESOURCE)
        return name if isinstance(self.current.resources.get(name), BeadPath) else PATH_NAME

    def path_of(self, node_id: str) -> BeadPath | None:
        resource = self.current.resources.get(self.path_name(node_id))
        return resource if isinstance(resource, BeadPath) else None

    def set_path(self, node_id: str, registry: Registry, path: BeadPath | None, label: str) -> bool:
        """도포 경로를 바꾼다 (None이면 지움). 처음 그리면 레시피에 경로 자원을 만들고 이 단계 경로 입력에 잇는다.
        11/9: 경로 그리기 화면이 없어 경로가 없는 레시피는 도포 검사를 못 했음. label: 되돌릴 때 보일 말."""
        index = self._index(node_id)
        step = self.current.steps[index]
        port = next(p.key for p in spec_of(registry, step.tool_type_id).inputs if p.port_type is PortType.PATH)
        name = self.path_name(node_id)
        old = self.path_of(node_id)
        if path == old:
            return False
        resources = {k: v for k, v in self.current.resources.items() if k != name}
        if path is not None:
            resources[name] = path
        changed = replace(step, inputs={**step.inputs, port: RESOURCE + name})
        steps = self.current.steps
        recipe = replace(self.current, resources=resources, steps=(*steps[:index], changed, *steps[index + 1 :]))
        self._push(recipe, Change(node_id, None, label, old, path, True))
        return True

    def image_of(self, node_id: str, port: str) -> tuple[str, ImageRef | None]:
        """이 단계 기준 영상 입력이 쓰는 (자원 이름, 영상). 아직 안 이어졌으면 (입력 이름, None)."""
        step = self.current.steps[self._index(node_id)]
        name = step.inputs.get(port, "").removeprefix(RESOURCE)
        resource = self.current.resources.get(name)
        return (name, resource) if isinstance(resource, ImageRef) else (port, None)

    def set_image(self, node_id: str, port: str, image: ImageRef, label: str, own: bool = False) -> None:
        """기준 영상 입력에 새 영상을 넣는다. 이 자원을 같이 쓰는 다른 단계(예: 영상 정렬·도포의 reference)도 바뀐다.
        own=True면 같이 쓰는 다른 단계는 예전 영상 그대로 두고 이 단계만 새 자원으로 잇는다 (11/27: 영상 정렬 기준
        영상을 도포가 '정상 도포 영상'으로 같이 써서, 정렬 기준만 바꿨는데 도포 판정이 NG로 바뀌었음).
        11/9: 도포 전 기준 영상을 화면에서 넣을 수 없어 새 제품은 레시피 파일을 직접 고쳐야 했음."""
        index = self._index(node_id)
        step = self.current.steps[index]
        name, old = self.image_of(node_id, port)
        if own and old is not None and self._own_name(node_id, port, ImageRef) is None:
            name = self._free_name(name, self.current.resources)
        changed = replace(step, inputs={**step.inputs, port: RESOURCE + name})
        steps = self.current.steps
        resources = {**self.current.resources, name: image}
        recipe = replace(self.current, resources=resources, steps=(*steps[:index], changed, *steps[index + 1 :]))
        self._push(recipe, Change(node_id, None, label, old, image, True))

    def use_reference(self, node_id: str, image: ImageRef, label: str, path: BeadPath | None = None) -> str:
        """양품 사진 한 장을 이 단계(도포 덮임 비율)의 기준 사진이자 앞쪽 영상 정렬의 기준 영상으로 넣고
        '기준 사진으로 맞추기'를 켠다. 되돌리기 한 번에 다 돌아간다 (11/29: 레시피 = 기준 사진 + 라인 + 보정값).
        정렬의 넓게 찾기, 밝기 따라가기, 꺼져 있던 밝기 확인(허용 밝기 변화)도 같이 켜고
        놓은 자리 보정은 0으로 되돌린다.
        영상 정렬이 이미 쓰는 자원 이름이 있으면 그 이름을 같이 쓰고(정렬 기준도 바뀜), 없으면 새로 만든다.
        path가 있으면 이 단계 경로도 같이 바꾼다 (옛 기준으로 그린 라인을 새 기준 자리로 옮긴 것).
        쓴 자원 이름을 돌려준다."""
        index = self._index(node_id)
        steps = list(self.current.steps)
        aligns = [i for i, s in enumerate(steps[:index]) if s.tool_type_id == "image_align"]
        name = ""
        if aligns:
            name, _ = self.image_of(steps[aligns[-1]].node_id, "reference")
            name = name if name in self.current.resources else ""
        if not name:
            own, _ = self.image_of(node_id, "reference")
            name = (
                own
                if own in self.current.resources
                else self._free_name(f"{node_id}_reference", self.current.resources)
            )
        old = self.current.resources.get(name)
        for i in (*aligns[-1:], index):
            steps[i] = replace(steps[i], inputs={**steps[i].inputs, "reference": RESOURCE + name})
        if aligns and "scale_nominal" in steps[aligns[-1]].config:
            # 새 기준 = 지금 카메라로 찍은 사진 → 세팅 크기 비율은 1 (옛 기준 대비 비율이 남으면 크기 비율 검사 불가)
            # 넓게 찾기도 켠다 (11/29 실제 41장: 정렬 점수 미달 18 → 6장)
            # 놓은 자리 보정은 옛 기준·카메라 자리에서 잰 값이라 0으로 되돌린다 (다시 재서 넣음).
            # 11/29 단면 good_006(24°): 옛 값 1.97 %가 남아 라인이 몇 px 밀려 양품 NG, 0이면 OK
            fresh = {"scale_nominal": 1.0, "wide_search": True, "place_comp_x": 0.0, "place_comp_y": 0.0}
            steps[aligns[-1]] = replace(steps[aligns[-1]], config={**steps[aligns[-1]].config, **fresh})
        config = {**steps[index].config, "use_reference": True}
        if "bright_follow" in config:
            config["bright_follow"] = True  # 조명·노출이 조금 흔들려도 같은 판정 (밝기 따라가기)
        if config.get("bright_change_max") == 0:
            # 밝기 확인이 꺼진 옛 레시피(설정 2까지)면 기본 허용치로 켠다: 기준 사진과 조명이 크게 다르면 검사 불가
            config["bright_change_max"] = REFERENCE_BRIGHT_CHANGE
        steps[index] = replace(steps[index], config=config)
        resources: dict[str, Resource] = {**self.current.resources, name: image}
        if path is not None:
            resources[self.path_name(node_id)] = path
        recipe = replace(self.current, resources=resources, steps=tuple(steps))
        self._push(recipe, Change(node_id, None, label, old, image, True))
        return name

    def set_model(self, node_id: str, port: str, model: ModelRef | CalibrationRef, label: str) -> str:
        """AI 모델 입력에 학습한 모델을 넣는다. 이 단계만 쓰는 모델 자원이 있으면 바꾸고, 없으면 새로 만든다
        (이름 = '단계 ID_입력 키'). 되돌리기 한 번에 자원과 연결이 같이 돌아간다. 쓴 자원 이름을 돌려준다."""
        index = self._index(node_id)
        step = self.current.steps[index]
        name = self._own_name(node_id, port, type(model)) or self._free_name(
            f"{node_id}_{port}", self.current.resources
        )
        old = self.current.resources.get(name)
        changed = replace(step, inputs={**step.inputs, port: RESOURCE + name})
        steps = self.current.steps
        resources = {**self.current.resources, name: model}
        recipe = replace(self.current, resources=resources, steps=(*steps[:index], changed, *steps[index + 1 :]))
        self._push(recipe, Change(node_id, None, label, old, model, True))
        return name

    def model_of(self, node_id: str, port: str) -> ModelRef | None:
        step = self.current.steps[self._index(node_id)]
        resource = self.current.resources.get(step.inputs.get(port, "").removeprefix(RESOURCE))
        return resource if isinstance(resource, ModelRef) else None

    def calibration_of(self, node_id: str, port: str) -> CalibrationRef | None:
        """보정 입력에 이어진 저장한 보정 (넣기는 set_model과 같음: 파일 참조 자원)."""
        step = self.current.steps[self._index(node_id)]
        resource = self.current.resources.get(step.inputs.get(port, "").removeprefix(RESOURCE))
        return resource if isinstance(resource, CalibrationRef) else None

    def set_roi(self, name: str, roi: RectROI) -> bool:
        """ROI 하나를 바꾼다. 값이 그대로면 기록하지 않고 False."""
        old = self.rois.get(name)
        if old is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"검사 설정에 ROI '{name}'가 없음")
        if roi.frame != old.frame:
            raise DomainError(ErrorCode.UNIT_MISMATCH, f"ROI '{name}' 좌표계를 바꿀 수 없음 ({old.frame.frame_id})")
        if roi == old:
            return False
        change = Change(None, name, f"ROI '{name}'", old, roi)
        self._push(replace(self.current, resources={**self.current.resources, name: roi}), change)
        return True

    def new_roi(self, node_id: str, port: str, roi: RectROI, label: str) -> str:
        """이 단계 입력 하나에 새 ROI 자원을 만들어 잇는다 (11/10: 새 ROI를 만들 수 없어 패턴 찾기 학습 영역이
        블롭 ROI에 이어졌음 → 고치면 블롭 검사 영역까지 바뀜). 이름 = '단계 ID_입력 키' (겹치면 _2, _3 …).
        되돌리기 한 번에 자원과 연결이 같이 돌아간다. 만든 ROI 이름을 돌려준다."""
        index = self._index(node_id)
        step = self.current.steps[index]
        name = self._free_name(f"{node_id}_{port}", self.current.resources)
        changed = replace(step, inputs={**step.inputs, port: RESOURCE + name})
        steps = self.current.steps
        resources = {**self.current.resources, name: roi}
        recipe = replace(self.current, resources=resources, steps=(*steps[:index], changed, *steps[index + 1 :]))
        self._push(recipe, Change(node_id, None, label, step.inputs.get(port), RESOURCE + name, True))
        return name

    def region_of(self, node_id: str, port: str = "region") -> PartRegion | None:
        """정렬 단계 '부품 영역' 입력에 이어진 부품 영역 (없으면 None = 부품 테두리로 맞춤)."""
        step = self.current.steps[self._index(node_id)]
        resource = self.current.resources.get(step.inputs.get(port, "").removeprefix(RESOURCE))
        return resource if isinstance(resource, PartRegion) else None

    def set_region(self, node_id: str, region: PartRegion | None, label: str, port: str = "region") -> bool:
        """부품 영역을 넣거나 바꾼다. None이면 입력 연결과 (이 단계만 쓰던) 자원을 지워 부품 테두리 방식으로.
        되돌리기 한 번에 자원과 연결이 같이 돌아간다. 바뀐 것이 없으면 False."""
        index = self._index(node_id)
        step = self.current.steps[index]
        old = self.region_of(node_id, port)
        if old == region:
            return False
        resources = dict(self.current.resources)
        inputs = dict(step.inputs)
        name = self._own_name(node_id, port, PartRegion)
        if region is None:
            inputs.pop(port, None)
            if name is not None:
                del resources[name]
        else:
            if name is None:
                name = self._free_name(f"{node_id}_{port}", resources)
            resources[name] = region
            inputs[port] = RESOURCE + name
        steps = self.current.steps
        changed = replace(step, inputs=inputs)
        recipe = replace(self.current, resources=resources, steps=(*steps[:index], changed, *steps[index + 1 :]))
        self._push(recipe, Change(node_id, None, label, old, region, True))
        return True

    def _own_name(self, node_id: str, port: str, kind: type) -> str | None:
        """이 입력이 이 단계만 쓰는 kind 자원에 이어져 있으면 그 이름, 아니면 None."""
        step = self.current.steps[self._index(node_id)]
        source = step.inputs.get(port, "")
        name = source.removeprefix(RESOURCE)
        if not source.startswith(RESOURCE) or not isinstance(self.current.resources.get(name), kind):
            return None
        users = [s for s in self.current.steps for v in s.inputs.values() if v == source]
        return name if len(users) == 1 else None

    def _free_name(self, base: str, taken: Mapping[str, object]) -> str:
        name, n = base, 1
        while name in taken:
            n += 1
            name = f"{base}_{n}"
        return name

    def learn(self, node_id: str, image_port: str, image: ImageRef, roi_port: str, roi: RectROI, label: str) -> str:
        """지금 영상으로 학습: 기준 영상을 넣고 학습 영역 ROI를 잇는다. 되돌리기 한 번에 같이 돌아간다.
        - 기준 영상·학습 영역 모두 이 단계만 쓰는 자원으로 (영상 정렬·도포가 같이 쓰는 기준 영상, 블롭 ROI를
          덮지 않게). 이미 이 단계만 쓰는 것이 있으면 그것을 바꾼다.
        - 학습 영역이 이미 이 단계 것이면 자리는 그대로 둔다 (roi는 처음 만들 때만 씀).
        11/10: 기준 영상 바꾸기 → 새 ROI 만들기 → 보기 바꾸기를 따로 해야 했음. 만든(쓴) ROI 이름을 돌려준다."""
        index = self._index(node_id)
        step = self.current.steps[index]
        resources = dict(self.current.resources)
        image_name = self._own_name(node_id, image_port, ImageRef) or self._free_name(
            f"{node_id}_{image_port}", resources
        )
        old_image = resources.get(image_name)
        resources[image_name] = image
        roi_name = self._own_name(node_id, roi_port, RectROI)
        if roi_name is None:
            roi_name = self._free_name(f"{node_id}_{roi_port}", resources)
            resources[roi_name] = roi
        inputs = {**step.inputs, image_port: RESOURCE + image_name, roi_port: RESOURCE + roi_name}
        steps = self.current.steps
        changed = replace(step, inputs=inputs)
        recipe = replace(self.current, resources=resources, steps=(*steps[:index], changed, *steps[index + 1 :]))
        self._push(recipe, Change(node_id, None, label, old_image, image, True))
        return roi_name

    def set_param(self, node_id: str, param: ParamSpec, value: object) -> bool:
        """단계 하나의 설정 값을 바꾼다 (C2). 형식·범위는 도구 명세로 확인한다. 값이 그대로면 기록하지 않고 False."""
        steps = self.current.steps
        index = next((i for i, s in enumerate(steps) if s.node_id == node_id), None)
        if index is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"검사 설정에 단계 '{node_id}'가 없음")
        step = steps[index]
        checked = param.check(value)
        old = step.config.get(param.key, param.default)
        if old == checked:
            return False
        changed = replace(step, config={**step.config, param.key: checked})
        change = Change(node_id, None, param.label, old, checked)
        self._push(replace(self.current, steps=(*steps[:index], changed, *steps[index + 1 :])), change)
        return True

    def set_params(self, node_id: str, values: Mapping[ParamSpec, object], label: str) -> bool:
        """설정 여러 개를 한 번에 바꾼다 (되돌리기 한 번에 같이 돌아감). 원근 변환 꼭짓점 8칸을 찍을 때 (11/10).
        바뀐 것이 없으면 기록하지 않고 False."""
        index = self._index(node_id)
        step = self.current.steps[index]
        checked = {p.key: p.check(v) for p, v in values.items()}
        old = {p.key: step.config.get(p.key, p.default) for p in values}
        if old == checked:
            return False
        changed = replace(step, config={**step.config, **checked})
        steps = self.current.steps
        change = Change(node_id, None, label, None, None, True)
        self._push(replace(self.current, steps=(*steps[:index], changed, *steps[index + 1 :])), change)
        return True

    def _index(self, node_id: str) -> int:
        index = next((i for i, s in enumerate(self.current.steps) if s.node_id == node_id), None)
        if index is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"검사 설정에 단계 '{node_id}'가 없음")
        return index

    def _new_node_id(self, tool_type_id: str) -> str:
        used = {s.node_id for s in self.current.steps}
        if tool_type_id not in used:
            return tool_type_id
        return next(f"{tool_type_id}{n}" for n in range(2, len(used) + 3) if f"{tool_type_id}{n}" not in used)

    def connection_problem(self, registry: Registry) -> str:
        """연결이 깨졌으면 그 사유, 아니면 빈 글."""
        try:
            check_connections(self.current, registry)
        except DomainError as e:
            return e.message
        return ""

    def problem_text(self, registry: Registry) -> str:
        """화면에 보일 연결 문제: 끊긴 입력은 짧은 화면 이름 문장, 그 밖의 문제는 원래 검증 문장. 없으면 빈 글."""
        problem = self.connection_problem(registry)
        missing = missing_inputs(self.current, registry)
        return " / ".join(missing) if problem and missing else problem

    def insert_step(
        self, after: int, tool_type_id: str, registry: Registry, config: dict[str, object] | None = None
    ) -> Step:
        """after번 단계 바로 뒤에 도구를 넣는다 (-1이면 맨 앞). 설정은 기본값 (복제면 config)."""
        spec = spec_of(registry, tool_type_id)
        steps = self.current.steps
        index = after + 1
        available = sources_before(self.current, index, registry)
        views = check_views(self.current, index, registry)
        inputs = auto_inputs(spec, {s: t for s, t in available.items() if s not in views})
        step = Step(self._new_node_id(tool_type_id), tool_type_id, spec.validate(config or {}), inputs)
        # 새 단계가 받은 앞 단계 결과를 뒤 단계가 쓰고 있었으면, 같은 형식의 새 단계 결과로 바꿔 잇는다
        # 두 입력 도구(영상 합 등)는 A 입력(결과와 같은 이름)만: B가 받은 단계를 쓰던 뒤 단계는 그대로 둔다 (11/10)
        through = pass_through(spec).values()
        rewire = {inputs[k]: f"{step.node_id}.{k}" for k in through if k in inputs and "." in inputs[k]}
        rest = [replace(s, inputs={k: rewire.get(v, v) for k, v in s.inputs.items()}) for s in steps[index:]]
        change = Change(step.node_id, None, f"{spec.display_name} ({step.node_id}) 넣기", None, None, True)
        self._push(replace(self.current, steps=(*steps[:index], step, *rest)), change)
        return step

    def duplicate_step(self, node_id: str, registry: Registry) -> Step:
        """같은 설정으로 바로 뒤에 하나 더 넣는다 (입력은 원래 단계 결과에 이어짐)."""
        index = self._index(node_id)
        step = self.current.steps[index]
        return self.insert_step(index, step.tool_type_id, registry, dict(step.config))

    def remove_step(self, node_id: str, registry: Registry) -> None:
        """단계를 뺀다. 그 결과를 쓰던 뒤 단계는 뺀 단계가 받던 같은 형식의 입력으로 다시 잇는다."""
        index = self._index(node_id)
        steps = self.current.steps
        removed = steps[index]
        spec = spec_of(registry, removed.tool_type_id)
        available = sources_before(self.current, index, registry)
        # 같은 형식 입력이 둘이면 첫 입력(A)으로 다시 잇는다 (뒤집어 돌려 앞의 것이 남게)
        by_type = {available[s]: s for s in reversed(list(removed.inputs.values())) if s in available}
        rewire = {f"{node_id}.{p.key}": by_type[p.port_type] for p in spec.outputs if p.port_type in by_type}
        rest = [replace(s, inputs={k: rewire.get(v, v) for k, v in s.inputs.items()}) for s in steps[index + 1 :]]
        change = Change(node_id, None, f"{spec.display_name} ({node_id}) 빼기", None, None, True)
        self._push(replace(self.current, steps=(*steps[:index], *rest)), change)

    def move_step(self, node_id: str, offset: int, registry: Registry) -> bool:
        """단계를 offset칸(음수 위, 양수 아래) 옮긴다. 범위 밖이거나 0이면 False.
        한 칸씩 옆 단계와 맞바꾸며, 서로 이어져 있으면 빼고 새 자리에 넣듯 연결을 다시 잇는다 (자원 입력은 그대로).
        이을 수 없는 입력은 끊긴 채로 옮긴다 (11/30: 순서 때문에 막지 않음, 끊긴 입력은 화면이 알림).
        여러 칸도 되돌리기 한 번."""
        index = self._index(node_id)
        target = index + offset
        if offset == 0 or not 0 <= target < len(self.current.steps):
            return False
        moved = self.current
        for j in range(index, target) if offset > 0 else range(index - 1, target - 1, -1):
            moved, _unwired = self._swap_down(moved, j, registry)  # 위로 옮기기 = 바로 위 단계를 아래로 옮기기
        spec = spec_of(registry, self.current.steps[index].tool_type_id)
        count = "" if abs(offset) == 1 else f"{abs(offset)}칸 "
        label = f"{spec.display_name} ({node_id}) {count}{'위로' if offset < 0 else '아래로'} 옮기기"
        self._push(moved, Change(node_id, None, label, None, None, True))
        return True

    def _swap_down(self, recipe: RecipeFile, i: int, registry: Registry) -> tuple[RecipeFile, str]:
        """i번(F)과 i+1번(S) 단계를 맞바꾼 레시피. S가 F 결과를 쓰고 있었으면 S는 F가 받던 같은 형식 입력을,
        F는 S 결과를 받게 하고, 뒤 단계가 쓰던 S 결과는 F 결과로 바꾼다. 못 이은 입력이 있으면 그 사유도 돌려준다."""
        steps = recipe.steps
        f, s = steps[i], steps[i + 1]
        unwired = ""
        f_spec, s_spec = spec_of(registry, f.tool_type_id), spec_of(registry, s.tool_type_id)
        f_out = {f"{f.node_id}.{p.key}": p.port_type for p in f_spec.outputs}
        if not any(v in f_out for v in s.inputs.values()):  # 서로 안 이어져 있으면 자리만 바꿈
            return replace(recipe, steps=(*steps[:i], s, f, *steps[i + 2 :])), ""
        available = sources_before(recipe, i, registry)
        f_in = {  # 형식 → F가 받던 입력. 같은 형식이 둘이면 첫 입력(A)
            available[v]: v for v in reversed(list(f.inputs.values())) if v in available and not v.startswith(RESOURCE)
        }
        s_inputs = dict(s.inputs)
        for port, source in s.inputs.items():
            if source in f_out:
                if f_out[source] in f_in:
                    s_inputs[port] = f_in[f_out[source]]
                elif not unwired:
                    unwired = f"{s_spec.display_name}의 {port} 입력을 이을 앞 단계가 없음"
        s_out = {t: f"{s.node_id}.{key}" for t, key in pass_through(s_spec).items()}
        f_inputs = dict(f.inputs)
        taken: dict[str, str] = {}  # F가 새로 받은 S 결과 → 같은 형식의 F 결과
        done: set[PortType] = set()  # 같은 형식 입력이 둘이면 A만 S 결과로 (B는 원래 연결 그대로, 11/10)
        for spec in f_spec.inputs:
            source = f.inputs.get(spec.key, "")
            if source.startswith(RESOURCE) or spec.port_type not in s_out or spec.port_type in done:
                continue
            done.add(spec.port_type)
            f_inputs[spec.key] = s_out[spec.port_type]
            out = pass_through(f_spec).get(spec.port_type)
            if out is not None:
                taken[s_out[spec.port_type]] = f"{f.node_id}.{out}"
        rest = [replace(x, inputs={k: taken.get(v, v) for k, v in x.inputs.items()}) for x in steps[i + 2 :]]
        swapped = (replace(s, inputs=s_inputs), replace(f, inputs=f_inputs))
        return replace(recipe, steps=(*steps[:i], *swapped, *rest)), unwired

    def set_input(self, node_id: str, port: str, source: str | None) -> bool:
        """단계 입력 연결을 바꾼다. None = 연결 끊기 (선택 입력, 예: 검색 영역 없음 = 영상 전체).
        값이 그대로면 기록하지 않고 False."""
        index = self._index(node_id)
        step = self.current.steps[index]
        old = step.inputs.get(port)
        if old == source:
            return False
        steps = self.current.steps
        inputs = {k: v for k, v in step.inputs.items() if k != port}
        changed = replace(step, inputs=inputs if source is None else {**inputs, port: source})
        change = Change(node_id, None, f"입력 {port}", old, source)
        self._push(replace(self.current, steps=(*steps[:index], changed, *steps[index + 1 :])), change)
        return True

    def _push(self, changed: RecipeFile, change: Change) -> None:
        self._undo.append((self.current, change))
        self._redo.clear()
        self.current = changed

    def undo(self) -> Change | None:
        """마지막으로 바꾼 것을 되돌리고 그것을 돌려준다 (어느 단계를 보고 있든 레시피 전체에서 마지막 것)."""
        if not self._undo:
            return None
        before, change = self._undo.pop()
        self._redo.append((self.current, change))
        self.current = before
        return change

    def redo(self) -> Change | None:
        """되돌린 것을 다시 바꾸고 그것을 돌려준다."""
        if not self._redo:
            return None
        after, change = self._redo.pop()
        self._undo.append((self.current, change))
        self.current = after
        return change

    def save(self, registry: Registry, folder: Path, author: str = "") -> Path:
        """편집본을 폴더의 다음 리비전 파일로 저장하고 다시 열어 확인한다. 저장한 파일 경로를 돌려준다.
        author = 저장하는 작업자 → 새 리비전의 작성자 (모르면 빈칸. 앞 리비전 작성자를 남기면 누가 고쳤는지 틀림)."""
        revision = next_revision(folder, self.current.recipe_id)
        recipe = replace(self.current, revision=revision, author=author.strip())
        path = save_recipe(recipe, registry, folder)  # 같은 이름 파일이 있으면 거절 (덮어쓰지 않음)
        saved = load_recipe(path, registry)
        if dumps(saved, registry) != dumps(recipe, registry):
            raise DomainError(ErrorCode.INTERNAL, f"{path.name}: 저장한 파일을 다시 읽은 내용이 편집본과 다름")
        self._start(saved)
        return path
