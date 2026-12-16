"""픽셀/mm 보정 결과 (CAL-001). 계산(체크판·두 점·직접 입력)은 tools/calibration.py, 저장은 storage/calibration_file.py.

Calibration = 저장한 보정 한 버전 (이름@버전 + mm/px). 레시피 자원으로 실행에 들어가고(AI 모델과 같이 파일 참조),
mm 결과에는 frame(보정 버전이 붙은 mm 좌표계)을 붙인다 (명세서 'mm 출력에는 적용된 보정 ID와 보정 평면을 연결').
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import CoordinateFrame, Unit


class Method(StrEnum):
    CHECKERBOARD = "체크판"
    TWO_POINTS = "두 점"
    MANUAL = "직접 입력"


@dataclass(frozen=True)
class CalPoint:
    """보정점 (시안 07 '보정점 목록'): 사진 위치(px)와 그 자리의 오차(mm). 오차를 모르면 None."""

    x: float
    y: float
    error_mm: float | None = None


@dataclass(frozen=True)
class PixelScale:
    """픽셀/mm 보정 결과. image_size = (가로, 세로) px, 이 해상도 영상에만 쓴다."""

    mm_per_px: float
    method: Method
    image_size: tuple[int, int]
    reference_mm: float | None = None  # 기준 거리: 체크판 = 첫 줄 모서리 처음~끝, 두 점 = 두 점 사이
    measured_px: float | None = None  # 측정된 픽셀 수: 기준 거리가 사진에서 몇 화소인지
    points: tuple[CalPoint, ...] = field(default=())

    def __post_init__(self) -> None:
        if not math.isfinite(self.mm_per_px) or self.mm_per_px <= 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"mm/px는 0보다 큰 수여야 함: {self.mm_per_px}")
        if len(self.image_size) != 2 or min(self.image_size) <= 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"영상 크기가 잘못됨: {self.image_size}")

    @property
    def px_per_mm(self) -> float:
        return 1.0 / self.mm_per_px

    @property
    def error_mm(self) -> float | None:
        """검증 오차 = 보정점 오차 중 가장 큰 것 (모르면 None)."""
        errors = [p.error_mm for p in self.points if p.error_mm is not None]
        return max(errors) if errors else None

    def to_mm(self, px: float, image_size: tuple[int, int]) -> float:
        """화소 길이 → mm. 보정과 다른 해상도 영상이면 막는다 (같은 화소가 다른 길이)."""
        if tuple(image_size) != tuple(self.image_size):
            raise DomainError(
                ErrorCode.UNIT_MISMATCH,
                f"보정 해상도 {self.image_size[0]}×{self.image_size[1]}와 영상 {image_size[0]}×{image_size[1]}이 다름",
            )
        return px * self.mm_per_px

    def to_dict(self) -> dict[str, object]:
        return {
            "mm_per_px": self.mm_per_px,
            "method": self.method.value,
            "image_size": list(self.image_size),
            "reference_mm": self.reference_mm,
            "measured_px": self.measured_px,
            "points": [[p.x, p.y, p.error_mm] for p in self.points],
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> PixelScale:
        try:
            size = data["image_size"]
            points = data.get("points") or []
            if not isinstance(size, list) or not isinstance(points, list):
                raise TypeError("image_size·points는 목록")
            return cls(
                mm_per_px=float(data["mm_per_px"]),  # type: ignore[arg-type]
                method=Method(str(data["method"])),
                image_size=(int(size[0]), int(size[1])),
                reference_mm=_optional(data.get("reference_mm")),
                measured_px=_optional(data.get("measured_px")),
                points=tuple(CalPoint(float(x), float(y), _optional(e)) for x, y, e in points),
            )
        except (KeyError, TypeError, ValueError) as e:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"보정 값 형식이 다름: {e}") from e


def _optional(value: object) -> float | None:
    return None if value is None else float(value)  # type: ignore[arg-type]


@dataclass(frozen=True)
class Calibration:
    """저장한 보정 한 버전. version = '이름@번호' (검사 기록 calibration_versions에 남기는 값)."""

    version: str
    scale: PixelScale

    def __post_init__(self) -> None:
        if not self.version or "@" not in self.version:
            raise DomainError(ErrorCode.INVALID_VALUE, f"보정 버전은 '이름@번호': {self.version!r}")

    @property
    def frame(self) -> CoordinateFrame:
        """보정 평면 (mm). 영상(px) 좌표계에서 이 보정으로 바꾼 것."""
        return CoordinateFrame("plane", Unit.MM, parent_id="image", calibration_version=self.version)


def calibration_versions(resources: Mapping[str, object]) -> dict[str, str]:
    """레시피 자원 중 보정 → {자원 이름: '이름@번호'}. 검사 기록(ExecutionContext.calibration_versions)에 남긴다
    (명세서: 검사 요청 시점의 레시피와 보정 버전을 고정·기록)."""
    return {name: r.version for name, r in resources.items() if isinstance(r, Calibration)}
