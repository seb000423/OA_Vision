"""도구 공통: 실행 틀과 입력 확인 (개발계획 5장 도구 인터페이스, 4장 장애 격리).

- 도구는 execute(inputs, config)에서 측정값과 출력만 만든다. 시간 재기·오류 → 결과 변환은 run_tool이 한다.
- 도구 안에서 난 오류는 ToolResult(ERROR)로 바뀌고 밖으로 터지지 않는다. 판정은 ERROR가 된다 (자동 OK 없음).
- 출력 영상은 새 배열을 읽기 전용으로 내보낸다. 입력 영상은 바꾸지 않는다 (TOOL-005).
"""

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
import numpy.typing as npt

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.measurement import Measurement
from onevision.domain.result import ToolResult
from onevision.domain.status import ExecutionStatus
from onevision.domain.tool import ParamValue, ToolSpec

Image = npt.NDArray[np.uint8]


@dataclass(frozen=True)
class ToolOutput:
    result: ToolResult
    outputs: Mapping[str, object] = field(default_factory=dict)  # 다음 도구로 넘길 값 (포트 키 → 값)


class Tool(Protocol):
    spec: ToolSpec

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]: ...


def run_tool(tool: Tool, tool_id: str, inputs: Mapping[str, object], config: Mapping[str, object]) -> ToolOutput:
    spec = tool.spec
    start = time.perf_counter()
    try:
        measurements, outputs = tool.execute(inputs, spec.validate(config))
    except DomainError as e:
        status, code, message = ExecutionStatus.ERROR, e.code, str(e)
    except Exception as e:  # 예상 못 한 오류도 검사 전체를 멈추지 않고 이 도구의 ERROR로 남긴다
        status, code, message = ExecutionStatus.ERROR, ErrorCode.INTERNAL, f"{type(e).__name__}: {e}"
    else:
        result = ToolResult(
            tool_id,
            spec.tool_type_id,
            spec.config_version,
            ExecutionStatus.SUCCESS,
            measurements,
            time.perf_counter() - start,
        )
        return ToolOutput(result, outputs)
    result = ToolResult(
        tool_id, spec.tool_type_id, spec.config_version, status, (), time.perf_counter() - start, code, message
    )
    return ToolOutput(result)


def image_input(inputs: Mapping[str, object], key: str, channels: int | None = 1) -> Image:
    """입력 영상을 꺼내 형식을 확인한다. channels=None이면 흑백·컬러 모두 받는다."""
    value = inputs.get(key)
    if value is None:
        raise DomainError(ErrorCode.INPUT_MISSING, f"입력 {key}가 없음")
    if not isinstance(value, np.ndarray) or value.dtype != np.uint8 or value.size == 0:
        raise DomainError(ErrorCode.INVALID_VALUE, f"입력 {key}는 비어 있지 않은 uint8 영상이어야 함")
    found = 1 if value.ndim == 2 else (value.shape[2] if value.ndim == 3 else 0)
    if channels == 1 and found == 3:
        raise DomainError(ErrorCode.INVALID_VALUE, f"입력 {key}: 컬러 영상은 못 받음. 흑백 변환 뒤에 두어야 함")
    if found not in (1, 3) or (channels is not None and found != channels):
        raise DomainError(ErrorCode.INVALID_VALUE, f"입력 {key}: 채널 {found}개 (필요 {channels})")
    return value


def frozen(image: npt.NDArray[np.generic]) -> Image:
    out = np.ascontiguousarray(image, dtype=np.uint8)
    out.flags.writeable = False
    return out
