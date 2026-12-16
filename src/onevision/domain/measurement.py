"""측정값과 허용 범위 판정 (개발계획 5장).

누락·NaN·무효 측정값은 절대 OK가 되지 않는다 → ERROR.
허용 범위가 없는 측정값은 기록용이라 판정하지 않는다 → NOT_RUN.
"""

import math
from dataclasses import dataclass

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import COORDINATE_UNITS, CoordinateFrame, Unit, require_finite
from onevision.domain.status import Judgment


@dataclass(frozen=True)
class Limits:
    """허용 범위. 한쪽만 둘 수 있다 (예: 개수 1 이상). 경계값 포함 여부를 따로 정한다."""

    lower: float | None = None
    upper: float | None = None
    include_lower: bool = True
    include_upper: bool = True

    def __post_init__(self) -> None:
        if self.lower is None and self.upper is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, "하한·상한이 모두 없음")
        if self.lower is not None:
            require_finite("lower", self.lower)
        if self.upper is not None:
            require_finite("upper", self.upper)
        if self.lower is not None and self.upper is not None and self.lower > self.upper:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"하한 {self.lower} > 상한 {self.upper}")

    def contains(self, value: float) -> bool:
        if self.lower is not None and (value < self.lower or (value == self.lower and not self.include_lower)):
            return False
        return not (self.upper is not None and (value > self.upper or (value == self.upper and not self.include_upper)))


def judge_limits(mode: int, low: float, high: float, target: float, tolerance: float) -> Limits:
    """판정 기준 칸 → 허용 범위. mode 0 = 상하한(low ~ high), 1 = 목표 ± 공차 (기능명세서 6장 '상하한·목표±공차')."""
    if mode == 1:
        return Limits(target - tolerance, target + tolerance)
    if low > high:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"측정 범위 최소 {low}이 최대 {high}보다 큼")
    return Limits(low, high)


@dataclass(frozen=True)
class Measurement:
    item_id: str  # 측정 항목 ID (레시피 안에서 고유)
    value: float  # NaN도 기록은 함 → 판정은 ERROR
    unit: Unit
    limits: Limits | None = None
    valid: bool = True  # 도구가 값을 믿을 수 없다고 판단하면 False
    frame: CoordinateFrame | None = None  # 위치·길이 측정이면 어느 좌표계 값인지
    label: str = ""  # 한국어 표시명 (화면용). 비면 item_id를 보인다

    @property
    def name(self) -> str:
        return self.label or self.item_id

    def __post_init__(self) -> None:
        if not self.item_id:
            raise DomainError(ErrorCode.INVALID_VALUE, "item_id가 비어 있음")
        if self.unit in COORDINATE_UNITS and self.frame is not None and self.unit != self.frame.unit:
            raise DomainError(
                ErrorCode.UNIT_MISMATCH,
                f"{self.item_id}: 값 단위 {self.unit} ≠ 좌표계 {self.frame.frame_id} 단위 {self.frame.unit}",
            )

    def judge(self) -> Judgment:
        if not self.valid or not math.isfinite(self.value):
            return Judgment.ERROR
        if self.limits is None:
            return Judgment.NOT_RUN
        return Judgment.OK if self.limits.contains(self.value) else Judgment.NG
