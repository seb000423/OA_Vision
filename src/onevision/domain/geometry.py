"""좌표계·단위·ROI (개발계획 5장, ROI-001).

영상 좌표: 왼쪽 위가 (0, 0), x는 오른쪽, y는 아래쪽, 단위 px.
회전 각도: 도(deg), 영상에서 시계 방향이 + (실습 region_geom.py와 같은 규칙).
"""

import math
from dataclasses import dataclass
from enum import StrEnum

from onevision.domain.errors import DomainError, ErrorCode


class Unit(StrEnum):
    PX = "px"
    MM = "mm"
    DEG = "deg"
    COUNT = "count"  # 개수
    UNITLESS = "1"  # 점수·비율처럼 단위가 없는 값


COORDINATE_UNITS = (Unit.PX, Unit.MM)


def require_finite(name: str, value: float) -> None:
    if not math.isfinite(value):
        raise DomainError(ErrorCode.INVALID_VALUE, f"{name}={value} (NaN·무한대 불가)")


@dataclass(frozen=True)
class CoordinateFrame:
    """좌표계. mm 좌표계는 픽셀↔mm 보정 없이는 의미가 없으므로 보정 버전이 있어야 한다."""

    frame_id: str
    unit: Unit
    parent_id: str | None = None
    calibration_version: str | None = None

    def __post_init__(self) -> None:
        if not self.frame_id:
            raise DomainError(ErrorCode.INVALID_VALUE, "frame_id가 비어 있음")
        if self.unit not in COORDINATE_UNITS:
            raise DomainError(ErrorCode.UNIT_MISMATCH, f"좌표계 단위는 px·mm만 가능 ({self.unit})")
        if self.unit is Unit.MM and not self.calibration_version:
            raise DomainError(ErrorCode.UNIT_MISMATCH, f"mm 좌표계 {self.frame_id}에 보정 버전이 없음")


IMAGE_FRAME = CoordinateFrame("image", Unit.PX)


@dataclass(frozen=True)
class RectROI:
    """사각형 ROI. angle_deg=0이면 반듯한 사각형, 아니면 가운데를 축으로 돌린 회전 사각형."""

    cx: float
    cy: float
    width: float
    height: float
    angle_deg: float = 0.0
    frame: CoordinateFrame = IMAGE_FRAME

    def __post_init__(self) -> None:
        for name in ("cx", "cy", "width", "height", "angle_deg"):
            require_finite(name, getattr(self, name))
        if self.width <= 0 or self.height <= 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"ROI 크기는 0보다 커야 함 ({self.width}×{self.height})")

    @classmethod
    def from_xywh(
        cls,
        x: float,
        y: float,
        width: float,
        height: float,
        angle_deg: float = 0.0,
        frame: CoordinateFrame = IMAGE_FRAME,
    ) -> RectROI:
        """실습 jobs 형식 [x, y, 너비, 높이, 각도]: (x, y) = 돌리기 전 네모의 왼쪽 위."""
        return cls(x + width / 2.0, y + height / 2.0, width, height, angle_deg, frame)

    def corners(self) -> list[tuple[float, float]]:
        """네 꼭짓점 (왼위, 오른위, 오른아래, 왼아래 — 돌리기 전 기준 순서)."""
        a = math.radians(self.angle_deg)
        c, s = math.cos(a), math.sin(a)
        hw, hh = self.width / 2.0, self.height / 2.0
        return [
            (self.cx + u * c - v * s, self.cy + u * s + v * c) for u, v in [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
        ]

    def fits_in(self, image_width: int, image_height: int) -> bool:
        """꼭짓점이 모두 영상 안에 있는지 (영상 좌표계 ROI만)."""
        if self.frame.unit is not Unit.PX:
            raise DomainError(ErrorCode.UNIT_MISMATCH, f"영상 범위 검사는 px 좌표계만 가능 ({self.frame.frame_id})")
        return all(0 <= x <= image_width and 0 <= y <= image_height for x, y in self.corners())


@dataclass(frozen=True)
class PathSegment:
    """도포 경로의 띠 하나: 시작점 → 끝점을 잇는 가운데 선과 폭 (영상 좌표, px).

    띠 = 가운데 선을 따라 폭만큼 펼친 직사각형 (끝을 둥글게 늘리지 않음). 이웃한 띠는 서로 겹쳐도 된다.
    """

    x1: float
    y1: float
    x2: float
    y2: float
    width: float
    # 구간별 최소 폭 (px, 띠를 길이 순서로 고르게 나눈 구간마다 하나, 11/23). 비면 기준 없음.
    # 도포 도구 '구간 최소 폭 판정'이 이 값 밑으로 좁아진 곳을 파임으로 셈 (방향 상관없이 같은 기준)
    min_widths: tuple[float, ...] = ()
    # 라인별 판정 기준 (덮임 비율 도구, 12/12). None 이면 도구의 공통 값을 씀.
    # line_ok_min: 이 라인 덮임 최소 % (정해지면 기준 사진·허용 감소보다 먼저 씀)
    # line_drop_max: 기준 사진 대비 이 라인 허용 감소 %p (기준 사진을 쓸 때만)
    # gap_max: 이 라인 최대 끊김 길이 px (정해지면 공통 '끊김 판정'이 꺼져 있어도 판정)
    # inspect: False 면 이 라인은 재기만 하고 판정에서 뺌
    line_ok_min: float | None = None
    line_drop_max: float | None = None
    gap_max: float | None = None
    inspect: bool = True

    def __post_init__(self) -> None:
        for name in ("x1", "y1", "x2", "y2", "width"):
            require_finite(name, getattr(self, name))
        for name in ("line_ok_min", "line_drop_max", "gap_max"):
            value = getattr(self, name)
            if value is None:
                continue
            object.__setattr__(self, name, float(value))
            require_finite(name, float(value))
            if value < 0:
                raise DomainError(ErrorCode.INVALID_VALUE, f"라인 기준 {name} 은 0 이상이어야 함 ({value})")
        if self.line_ok_min is not None and self.line_ok_min > 100:
            raise DomainError(ErrorCode.INVALID_VALUE, f"라인 덮임 최소는 100% 이하여야 함 ({self.line_ok_min})")
        object.__setattr__(self, "inspect", bool(self.inspect))
        object.__setattr__(self, "min_widths", tuple(float(v) for v in self.min_widths))
        for v in self.min_widths:
            require_finite("min_widths", v)
            if v < 0:
                raise DomainError(ErrorCode.INVALID_VALUE, f"구간 최소 폭은 0 이상이어야 함 ({v})")
        if self.width <= 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"띠 폭은 0보다 커야 함 ({self.width})")
        if self.length == 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"띠 시작점과 끝점이 같음 ({self.x1}, {self.y1})")

    @property
    def length(self) -> float:
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)

    def corners(self) -> list[tuple[float, float]]:
        """띠 직사각형의 네 꼭짓점 (시작 왼쪽, 끝 왼쪽, 끝 오른쪽, 시작 오른쪽)."""
        ux, uy = (self.x2 - self.x1) / self.length, (self.y2 - self.y1) / self.length
        nx, ny = -uy * self.width / 2.0, ux * self.width / 2.0  # 가운데 선에 수직인 반폭
        return [
            (self.x1 + nx, self.y1 + ny),
            (self.x2 + nx, self.y2 + ny),
            (self.x2 - nx, self.y2 - ny),
            (self.x1 - nx, self.y1 - ny),
        ]


@dataclass(frozen=True)
class BeadPath:
    """도포 경로 (기능명세서 4장 도포 '경로별 폭'): 페이스트를 발라야 하는 띠 목록.

    띠를 모두 합친 자리가 필수 영역(도포 마스크)이다. 영상 정렬 뒤 영상(= 기준 영상 좌표)에서 정한다.
    도포 금지 영역(keep_out, 11/23): 페이스트가 있으면 안 되는 자리(라인 사이 가로줄 등) 사각형 목록. 비면 없음.
    """

    segments: tuple[PathSegment, ...]
    frame: CoordinateFrame = IMAGE_FRAME
    keep_out: tuple[RectROI, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "segments", tuple(self.segments))
        object.__setattr__(self, "keep_out", tuple(self.keep_out))
        if not self.segments:
            raise DomainError(ErrorCode.INVALID_VALUE, "도포 경로에 띠가 없음")
        if not all(isinstance(s, PathSegment) for s in self.segments):
            raise DomainError(ErrorCode.INVALID_VALUE, "도포 경로의 띠는 PathSegment여야 함")
        if not all(isinstance(r, RectROI) and r.frame == self.frame for r in self.keep_out):
            raise DomainError(ErrorCode.INVALID_VALUE, "도포 금지 영역은 도포 경로와 같은 좌표계의 RectROI여야 함")

    @property
    def length(self) -> float:
        return sum(s.length for s in self.segments)

    def fits_in(self, image_width: int, image_height: int) -> bool:
        """모든 띠·도포 금지 영역의 꼭짓점이 영상 안에 있는지 (영상 좌표계만)."""
        if self.frame.unit is not Unit.PX:
            raise DomainError(ErrorCode.UNIT_MISMATCH, f"영상 범위 검사는 px 좌표계만 가능 ({self.frame.frame_id})")
        inside = all(0 <= x <= image_width and 0 <= y <= image_height for s in self.segments for x, y in s.corners())
        return inside and all(r.fits_in(image_width, image_height) for r in self.keep_out)


@dataclass(frozen=True)
class PartRegion:
    """부품 영역 (12/16 사용자): 정렬이 맞출 부품을 기준 영상 위에 사람이 그린 다각형.

    outer = 부품 영역 꼭짓점 (3개 이상), holes = 그 안에서 뺄 제외 영역 다각형 목록 (페이스트·면마다 다른 슬롯 안 등).
    정렬은 이 영역 안 무늬만 기준 영상과 비교한다 (tools/locate.py 위 설명 15).
    """

    outer: tuple[tuple[float, float], ...]
    holes: tuple[tuple[tuple[float, float], ...], ...] = ()
    frame: CoordinateFrame = IMAGE_FRAME

    def __post_init__(self) -> None:
        outer = tuple((float(x), float(y)) for x, y in self.outer)
        holes = tuple(tuple((float(x), float(y)) for x, y in h) for h in self.holes)
        object.__setattr__(self, "outer", outer)
        object.__setattr__(self, "holes", holes)
        for i, poly in enumerate((outer, *holes)):
            where = "부품 영역" if i == 0 else f"제외 영역 {i}"
            if len(poly) < 3:
                raise DomainError(ErrorCode.INVALID_VALUE, f"{where}은 꼭짓점이 3개 이상이어야 함 ({len(poly)}개)")
            for x, y in poly:
                require_finite(f"{where} x", x)
                require_finite(f"{where} y", y)

    def fits_in(self, image_width: int, image_height: int) -> bool:
        return all(0 <= x <= image_width and 0 <= y <= image_height for x, y in self.outer)


GROUP_JOIN_PX = 1.0  # 앞 띠 끝과 다음 띠 시작이 이만큼 안이면 이어진 것


def line_groups(segments: tuple[PathSegment, ...] | list[PathSegment]) -> list[tuple[int, int]]:
    """라인 묶음 (12/14 사용자: 라인1 → 1_1, 1_2 …): 앞 띠 끝 = 다음 띠 시작이고 폭이 같으면 한 라인.
    파일 형식은 그대로(띠 목록)이고 묶음은 모양에서 읽는다. (첫 띠, 끝 띠+1) 목록."""
    groups: list[tuple[int, int]] = []
    start = 0
    for i in range(1, len(segments) + 1):
        if i < len(segments):
            a, b = segments[i - 1], segments[i]
            joined = math.hypot(b.x1 - a.x2, b.y1 - a.y2) <= GROUP_JOIN_PX and abs(a.width - b.width) < 0.5
            if joined:
                continue
        groups.append((start, i))
        start = i
    return groups


def line_names(segments: tuple[PathSegment, ...] | list[PathSegment]) -> list[str]:
    """띠마다 이름: 묶음이 여러 개면 "3_2", 하나면 "3". 결과 화면에는 앞에 '라인'을 붙인다."""
    names: list[str] = []
    for n, (a, b) in enumerate(line_groups(segments), start=1):
        names.extend(f"{n}_{k}" if b - a > 1 else f"{n}" for k in range(1, b - a + 1))
    return names
