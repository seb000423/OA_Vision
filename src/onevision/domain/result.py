"""도구 결과와 검사 결과 (개발계획 5장, TOOL-001 결과 부분, FLOW-001).

최종 판정을 모으는 기본 규칙 (combine):
  하나라도 ERROR → ERROR, 아니고 하나라도 NG → NG, 아니고 하나라도 OK → OK,
  OK·NG·ERROR가 하나도 없으면 → 모두 SKIP이면 SKIP, 아니면 NOT_RUN (아무것도 안 했는데 OK로 나가지 않게)
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.measurement import Measurement
from onevision.domain.status import ExecutionStatus, Judgment


def combine(judgments: Iterable[Judgment]) -> Judgment:
    found = set(judgments)
    for j in (Judgment.ERROR, Judgment.NG, Judgment.OK):
        if j in found:
            return j
    return Judgment.SKIP if found == {Judgment.SKIP} else Judgment.NOT_RUN


@dataclass(frozen=True)
class ToolResult:
    tool_id: str  # 레시피 안의 노드 ID
    tool_type_id: str  # 도구 종류 (예: "blob")
    config_version: str
    status: ExecutionStatus
    measurements: tuple[Measurement, ...] = ()
    duration_s: float = 0.0
    error_code: ErrorCode | None = None
    message: str = ""  # 진단 메시지

    def __post_init__(self) -> None:
        if not self.tool_id or not self.tool_type_id:
            raise DomainError(ErrorCode.INVALID_VALUE, "tool_id·tool_type_id가 비어 있음")
        if not math.isfinite(self.duration_s) or self.duration_s < 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"duration_s={self.duration_s}")
        if self.status is ExecutionStatus.SUCCESS and self.error_code is not None:
            raise DomainError(ErrorCode.INVALID_VALUE, f"{self.tool_id}: 성공인데 오류 코드 {self.error_code}가 있음")
        if self.status is not ExecutionStatus.SUCCESS and self.error_code is None:
            raise DomainError(ErrorCode.INVALID_VALUE, f"{self.tool_id}: {self.status}인데 오류 코드가 없음")

    def judgment(self) -> Judgment:
        if self.status is not ExecutionStatus.SUCCESS:
            return Judgment.ERROR
        return combine(m.judge() for m in self.measurements)


@dataclass(frozen=True)
class InspectionResult:
    inspection_id: str
    recipe_version: str
    frame_ids: tuple[int, ...]  # 이 검사에 쓴 영상 번호 (FrameRef.frame_id)
    tool_results: tuple[ToolResult, ...]
    product_id: str | None = None  # 바코드 등 제품 식별자 (없을 수 있음)

    def __post_init__(self) -> None:
        if not self.inspection_id or not self.recipe_version:
            raise DomainError(ErrorCode.INVALID_VALUE, "inspection_id·recipe_version이 비어 있음")
        ids = [t.tool_id for t in self.tool_results]
        if len(ids) != len(set(ids)):
            raise DomainError(ErrorCode.INVALID_VALUE, f"tool_id 중복: {ids}")

    @property
    def judgment(self) -> Judgment:
        return combine(t.judgment() for t in self.tool_results)
