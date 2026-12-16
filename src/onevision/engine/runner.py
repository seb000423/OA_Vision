"""순차 실행 엔진 (FLOW-002·003·005, 개발계획 4장 취소와 타임아웃).

- 검사마다 값 보관함을 새로 만든다. 이전 검사의 출력은 다음 검사에서 절대 쓰지 않는다.
- 앞 단계가 실패하면 그 출력을 받는 단계는 실행하지 않고 ERROR(INPUT_MISSING, "상위 실패")로 남긴다.
- 취소·마감은 도구와 도구 사이에서 확인한다 (소프트 취소). 멈춘 단계와 남은 단계는 CANCELLED·TIMEOUT으로 남겨
  어느 단계도 결과에서 빠지지 않게 한다. 실행 중인 도구를 강제로 멈추지는 않는다 (강제 회수는 프로세스 격리 단계).
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from onevision.domain.context import ExecutionContext
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.frame import FrameRef
from onevision.domain.result import InspectionResult, ToolResult
from onevision.domain.status import ExecutionStatus
from onevision.engine.recipe import FRAME, NO_STEPS, RESOURCE, CompiledStep, Recipe, Registry, compile_recipe
from onevision.tools.base import run_tool


@dataclass(frozen=True)
class InspectionRun:
    result: InspectionResult
    outputs: Mapping[str, object]  # "노드.포트" → 값 (화면 표시·디버그용, 이번 검사 것만)


class Engine:
    def __init__(self, recipe: Recipe, registry: Registry, clock_ns: Callable[[], int] = time.monotonic_ns) -> None:
        self._recipe = recipe
        # 실패하면 엔진을 만들지 않음. 빈 검사 설정은 열 수 있게 두고(편집기에서 도구를 넣음) 검사할 때 막는다 (11/30)
        self._steps: tuple[CompiledStep, ...] = compile_recipe(recipe, registry, allow_empty=True)
        self._clock_ns = clock_ns

    @property
    def recipe(self) -> Recipe:
        return self._recipe

    def run(self, frame: FrameRef, context: ExecutionContext) -> InspectionRun:
        recipe = self._recipe
        if context.recipe_version != recipe.version:
            raise DomainError(
                ErrorCode.INVALID_CONFIG, f"요청 검사 설정 {context.recipe_version} ≠ 엔진 검사 설정 {recipe.version}"
            )
        if not self._steps:  # 판정할 것이 없음 → OK로 넘기지 않고 검사를 거절
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{recipe.version}: {NO_STEPS}")
        values: dict[str, object] = {}  # 이번 검사 전용
        results: list[ToolResult] = []
        stop: tuple[ExecutionStatus, ErrorCode, str] | None = None
        for compiled in self._steps:
            step, spec = compiled.step, compiled.tool.spec
            if stop is None and context.cancel_token.cancelled:
                stop = (ExecutionStatus.CANCELLED, ErrorCode.CANCELLED, f"{step.node_id} 전에 취소됨")
            if stop is None and context.expired(self._clock_ns()):
                stop = (ExecutionStatus.TIMEOUT, ErrorCode.TIMEOUT, f"{step.node_id} 전에 마감 시각 지남")
            if stop is not None:
                status, code, message = stop
                results.append(
                    ToolResult(step.node_id, spec.tool_type_id, spec.config_version, status, (), 0.0, code, message)
                )
                continue
            inputs: dict[str, object] = {}
            missing = []
            for key, source in step.inputs.items():
                if source == FRAME:
                    inputs[key] = frame.image
                elif source.startswith(RESOURCE):
                    inputs[key] = recipe.resources[source.removeprefix(RESOURCE)]
                elif source in values:
                    inputs[key] = values[source]
                else:
                    missing.append(source)
            if missing:
                message = f"상위 실패로 실행 안 함: {', '.join(missing)}"
                results.append(
                    ToolResult(
                        step.node_id,
                        spec.tool_type_id,
                        spec.config_version,
                        ExecutionStatus.ERROR,
                        (),
                        0.0,
                        ErrorCode.INPUT_MISSING,
                        message,
                    )
                )
                continue
            out = run_tool(compiled.tool, step.node_id, inputs, step.config)
            results.append(out.result)
            if out.result.status is ExecutionStatus.SUCCESS:
                values.update({f"{step.node_id}.{key}": v for key, v in out.outputs.items()})
        result = InspectionResult(context.inspection_id, recipe.version, (frame.frame_id,), tuple(results))
        return InspectionRun(result, MappingProxyType(values))
