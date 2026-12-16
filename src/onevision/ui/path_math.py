"""라인(도포 경로 띠) 편집 계산. Qt를 쓰지 않는다 (화면 없이 시험).

라인 번호 = 띠 순서 + 1 = 검사 결과 L 번호 (cover_N, gap_N). 순서를 바꾸면 결과 번호도 바뀐다.
"""

import math
from dataclasses import replace
from enum import Enum
from typing import Any

from onevision.domain.geometry import BeadPath, PathSegment, RectROI

MIN_WIDTH = 1.0


class Grip(Enum):
    """직사각형 손잡이 8개 (12/14 사용자): 끝변 가운데(START·END) = 길이, 옆변 가운데(SIDE_A·SIDE_B) = 폭,
    모서리 = 길이+폭. 반대쪽 변은 고정. 끝변 가운데를 Ctrl 누르고 끌면 자유 이동 (기울기 바꾸기)."""

    START = "start"
    END = "end"
    SIDE_A = "side_a"
    SIDE_B = "side_b"
    START_A = "start_a"
    END_A = "end_a"
    END_B = "end_b"
    START_B = "start_b"
    ROTATE = "rotate"
    BODY = "body"


ROTATE_GAP = 40.0  # 회전 손잡이: A쪽 옆변에서 이만큼 바깥 (사진 px)


def rotate_handle(s: PathSegment) -> tuple[float, float]:
    """회전 손잡이 자리 (12/14 사용자: 추가한 박스 기울기 조절)."""
    _ux, _uy, nx, ny = _axes(s)
    mx, my = (s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2
    gap = s.width / 2 + ROTATE_GAP
    return mx + nx * gap, my + ny * gap


def _axes(s: PathSegment) -> tuple[float, float, float, float]:
    """(ux, uy) = 라인 방향 단위 벡터, (nx, ny) = 수직 단위 벡터 (corners()의 A쪽)."""
    ux, uy = (s.x2 - s.x1) / s.length, (s.y2 - s.y1) / s.length
    return ux, uy, -uy, ux


def handles(s: PathSegment) -> dict[Grip, tuple[float, float]]:
    """직사각형 손잡이 8개: 네 변 가운데 + 네 모서리. 끝 변 가운데 = 시작·끝 점."""
    _ux, _uy, nx, ny = _axes(s)
    h = s.width / 2
    mx, my = (s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2
    return {
        Grip.START: (s.x1, s.y1),
        Grip.END: (s.x2, s.y2),
        Grip.SIDE_A: (mx + nx * h, my + ny * h),
        Grip.SIDE_B: (mx - nx * h, my - ny * h),
        Grip.START_A: (s.x1 + nx * h, s.y1 + ny * h),
        Grip.END_A: (s.x2 + nx * h, s.y2 + ny * h),
        Grip.END_B: (s.x2 - nx * h, s.y2 - ny * h),
        Grip.START_B: (s.x1 - nx * h, s.y1 - ny * h),
    }


def width_handle(s: PathSegment) -> tuple[float, float]:
    """B쪽 옆변 가운데 (라인 이름을 반대쪽에 둘 때 씀)."""
    return handles(s)[Grip.SIDE_B]


def distance_to_line(s: PathSegment, x: float, y: float) -> tuple[float, float]:
    """(가운데 선까지 거리, 선 위 위치 0~1)."""
    dx, dy = s.x2 - s.x1, s.y2 - s.y1
    t = ((x - s.x1) * dx + (y - s.y1) * dy) / (dx * dx + dy * dy)
    t = min(1.0, max(0.0, t))
    px, py = s.x1 + t * dx, s.y1 + t * dy
    return math.hypot(x - px, y - py), t


def hit(path: BeadPath | None, x: float, y: float, tol: float, selected: int | None) -> tuple[int, Grip] | None:
    """누른 자리: 고른 라인의 손잡이 먼저, 그다음 띠 안 (가장 가까운 가운데 선)."""
    if path is None:
        return None
    if selected is not None and 0 <= selected < len(path.segments):
        near = min(handles(path.segments[selected]).items(), key=lambda g: math.hypot(x - g[1][0], y - g[1][1]))
        if math.hypot(x - near[1][0], y - near[1][1]) <= tol:  # 손잡이끼리 가까우면 제일 가까운 것
            return selected, near[0]
    best: tuple[float, int] | None = None
    for i, s in enumerate(path.segments):
        d, _t = distance_to_line(s, x, y)
        if d <= max(s.width / 2, tol) and (best is None or d < best[0]):
            best = (d, i)
    return (best[1], Grip.BODY) if best is not None else None


_EDGES = {  # 손잡이가 움직이는 변: (시작 변, 끝 변, A변, B변)
    Grip.START: (True, False, False, False),
    Grip.END: (False, True, False, False),
    Grip.SIDE_A: (False, False, True, False),
    Grip.SIDE_B: (False, False, False, True),
    Grip.START_A: (True, False, True, False),
    Grip.END_A: (False, True, True, False),
    Grip.END_B: (False, True, False, True),
    Grip.START_B: (True, False, False, True),
}


def drag(s: PathSegment, grip: Grip, dx: float, dy: float, free: bool = False) -> PathSegment:
    """처음 띠 s를 (dx, dy)만큼 끈 결과. 변·모서리는 반대쪽 변을 고정한 채 늘이고 줄임.
    free = 끝변 가운데를 자유 이동 (기울기까지 바뀜). 1 px 단위로 맞춘다."""
    if grip is Grip.BODY:
        return replace(s, x1=round(s.x1 + dx), y1=round(s.y1 + dy), x2=round(s.x2 + dx), y2=round(s.y2 + dy))
    if grip is Grip.ROTATE:  # 가운데를 축으로 돌림: 손잡이가 움직인 각도만큼
        mx, my = (s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2
        hx, hy = rotate_handle(s)
        turn = math.atan2(hy + dy - my, hx + dx - mx) - math.atan2(hy - my, hx - mx)
        angle = math.degrees(math.atan2(s.y2 - s.y1, s.x2 - s.x1) + turn)
        return with_field(s, "angle", round(angle, 1))
    if grip is Grip.START and free:
        moved = replace(s, x1=round(s.x1 + dx), y1=round(s.y1 + dy))
        return moved if moved.length > 0 else s
    if grip is Grip.END and free:
        moved = replace(s, x2=round(s.x2 + dx), y2=round(s.y2 + dy))
        return moved if moved.length > 0 else s
    ux, uy, nx, ny = _axes(s)
    du, dv = dx * ux + dy * uy, dx * nx + dy * ny
    u0, u1, v0, v1 = 0.0, s.length, -s.width / 2, s.width / 2
    start, end, side_a, side_b = _EDGES[grip]
    u0 += du if start else 0.0
    u1 += du if end else 0.0
    v1 += dv if side_a else 0.0
    v0 += dv if side_b else 0.0
    if u1 - u0 < 1 or v1 - v0 < MIN_WIDTH:
        return s
    vc = (v0 + v1) / 2
    return replace(
        s,
        x1=round(s.x1 + ux * u0 + nx * vc),
        y1=round(s.y1 + uy * u0 + ny * vc),
        x2=round(s.x1 + ux * u1 + nx * vc),
        y2=round(s.y1 + uy * u1 + ny * vc),
        width=float(round(v1 - v0)),
    )


def from_box(x0: float, y0: float, x1: float, y1: float) -> PathSegment | None:
    """드래그한 직사각형 → 라인. 긴 쪽이 라인 방향, 짧은 쪽이 폭 (12/14 사용자: 직사각형으로 그리기)."""
    left, right, top, bottom = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    w, h = right - left, bottom - top
    if w < 3 or h < 3:
        return None
    if w >= h:
        cy = round((top + bottom) / 2)
        return PathSegment(round(left), cy, round(right), cy, float(round(h)))
    cx = round((left + right) / 2)
    return PathSegment(cx, round(top), cx, round(bottom), float(round(w)))


def set_segment(path: BeadPath, index: int, segment: PathSegment) -> BeadPath:
    segs = list(path.segments)
    segs[index] = segment
    return replace(path, segments=tuple(segs))


def nudge(path: BeadPath, index: int, dx: float, dy: float) -> BeadPath:
    return set_segment(path, index, drag(path.segments[index], Grip.BODY, dx, dy))


def add_line(path: BeadPath | None, segment: PathSegment) -> BeadPath:
    if path is None:
        return BeadPath((segment,))
    return replace(path, segments=(*path.segments, segment))


# 목록 칸: 중심 X·Y, 길이, 폭, 각도 (12/14 사용자: 시작·끝 좌표는 감이 안 옴)
FIELDS = ("cx", "cy", "length", "width", "angle")


def describe(s: PathSegment) -> dict[str, float]:
    """띠 → 중심·길이·폭·각도 (각도: 오른쪽 0°, 아래로 돌면 +, 사진 좌표 그대로)."""
    angle = math.degrees(math.atan2(s.y2 - s.y1, s.x2 - s.x1))
    return {
        "cx": round((s.x1 + s.x2) / 2, 1),
        "cy": round((s.y1 + s.y2) / 2, 1),
        "length": round(s.length, 1),
        "width": round(s.width, 1),
        "angle": round(angle, 1),
    }


def with_field(s: PathSegment, key: str, value: float) -> PathSegment:
    """중심·길이·폭·각도 중 하나를 바꾼 띠."""
    d = describe(s) | {key: value}
    if d["length"] < 1 or d["width"] < MIN_WIDTH:
        raise ValueError("길이·폭이 너무 작음")
    angle = math.atan2(s.y2 - s.y1, s.x2 - s.x1) if key != "angle" else math.radians(value)
    cx = (s.x1 + s.x2) / 2 if key != "cx" else value
    cy = (s.y1 + s.y2) / 2 if key != "cy" else value
    half = (s.length if key != "length" else value) / 2
    ux, uy = math.cos(angle), math.sin(angle)
    return replace(
        s,
        x1=round(cx - ux * half, 1),
        y1=round(cy - uy * half, 1),
        x2=round(cx + ux * half, 1),
        y2=round(cy + uy * half, 1),
        width=float(d["width"]),
    )


def unit(path: BeadPath, a: int, b: int) -> PathSegment:
    """묶음 (a~b-1) 전체를 한 직사각형으로: 첫 띠 시작 → 마지막 띠 끝, 폭은 첫 띠."""
    first, last = path.segments[a], path.segments[b - 1]
    return replace(first, x2=last.x2, y2=last.y2)


def split_equal(whole: PathSegment, count: int, like: list[PathSegment]) -> list[PathSegment]:
    """whole을 count개 같은 길이로. 판정 기준은 like의 같은 자리 것 (모자라면 첫 것)."""
    parts = []
    for k in range(count):
        t0, t1 = k / count, (k + 1) / count
        base = like[k] if k < len(like) else like[0]
        parts.append(
            replace(
                base,
                x1=round(whole.x1 + (whole.x2 - whole.x1) * t0, 1),
                y1=round(whole.y1 + (whole.y2 - whole.y1) * t0, 1),
                x2=round(whole.x1 + (whole.x2 - whole.x1) * t1, 1),
                y2=round(whole.y1 + (whole.y2 - whole.y1) * t1, 1),
                width=whole.width,
            )
        )
    return parts


def _put(path: BeadPath, a: int, b: int, new: list[PathSegment]) -> BeadPath:
    segs = list(path.segments)
    segs[a:b] = new
    return replace(path, segments=tuple(segs))


def split(path: BeadPath, a: int, b: int, count: int) -> BeadPath:
    """묶음을 처음~끝 같은 길이 count개로 다시 나눔 (12/14 사용자: 분할 수)."""
    return _put(path, a, b, split_equal(unit(path, a, b), max(1, count), list(path.segments[a:b])))


def set_unit(path: BeadPath, a: int, b: int, new: PathSegment) -> BeadPath:
    """묶음 직사각형을 new로. 옮기기만 했으면 띠마다 그대로 옮기고, 크기·방향이 바뀌면 같은 수로 다시 나눔."""
    old = unit(path, a, b)
    if b - a == 1:
        return _put(path, a, b, [new])
    dx, dy = new.x1 - old.x1, new.y1 - old.y1
    moved_only = math.isclose(new.x2 - old.x2, dx) and math.isclose(new.y2 - old.y2, dy) and new.width == old.width
    if moved_only:
        return _put(path, a, b, [drag(s, Grip.BODY, dx, dy) for s in path.segments[a:b]])
    return _put(path, a, b, split_equal(new, b - a, list(path.segments[a:b])))


def set_all(path: BeadPath, a: int, b: int, **changes: Any) -> BeadPath:
    """묶음의 띠 모두에 같은 값 (판정 기준·판정 사용)."""
    return _put(path, a, b, [replace(s, **changes) for s in path.segments[a:b]])


def remove_range(path: BeadPath, a: int, b: int) -> BeadPath | None:
    segs = path.segments[:a] + path.segments[b:]
    return replace(path, segments=segs) if segs else None


def copy_range(path: BeadPath, a: int, b: int) -> BeadPath:
    """묶음을 폭 두 배만큼 옆(수직 방향)에 복제해 바로 뒤에 넣는다 (번호는 뒤로 하나씩 밀림)."""
    s = unit(path, a, b)
    ux, uy = (s.x2 - s.x1) / s.length, (s.y2 - s.y1) / s.length
    ox, oy = -uy * s.width * 2, ux * s.width * 2
    copies = [drag(c, Grip.BODY, ox, oy) for c in path.segments[a:b]]
    return _put(path, b, b, copies)


def move_range(path: BeadPath, groups: list[tuple[int, int]], g: int, offset: int) -> BeadPath | None:
    """묶음 g를 앞뒤 묶음과 자리 바꿈 (라인 번호가 바뀜). 범위 밖이면 None."""
    h = g + offset
    if not 0 <= h < len(groups):
        return None
    first, second = sorted((g, h))
    (a, b), (c, d) = groups[first], groups[second]
    segs = path.segments
    return replace(path, segments=segs[:a] + segs[c:d] + segs[b:c] + segs[a:b] + segs[d:])


# ── 금지 영역 (keep_out, 12/15 사용자: 라인 편집 화면에서 라인과 같이 편집) ──
# 금지 영역 사각형을 같은 모양의 띠(가운데 선 = 사각형 가로 방향, 폭 = 세로)로 바꿔 라인과 같은 손잡이·끌기를 쓴다.


def zone_band(r: RectROI) -> PathSegment:
    """금지 영역 → 같은 자리 띠 (편집용)."""
    a = math.radians(r.angle_deg)
    hx, hy = math.cos(a) * r.width / 2, math.sin(a) * r.width / 2
    return PathSegment(r.cx - hx, r.cy - hy, r.cx + hx, r.cy + hy, r.height)


def band_zone(s: PathSegment, like: RectROI | None = None) -> RectROI:
    """편집한 띠 → 금지 영역 (좌표계는 like를 따름)."""
    d = describe(s)
    if like is None:
        return RectROI(d["cx"], d["cy"], d["length"], d["width"], d["angle"])
    return replace(like, cx=d["cx"], cy=d["cy"], width=d["length"], height=d["width"], angle_deg=d["angle"])


def zone_from_box(x0: float, y0: float, x1: float, y1: float, frame: Any = None) -> RectROI | None:
    """드래그한 직사각형 → 금지 영역 (기울기 0)."""
    left, right, top, bottom = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
    if right - left < 3 or bottom - top < 3:
        return None
    zone = RectROI(round((left + right) / 2, 1), round((top + bottom) / 2, 1), round(right - left), round(bottom - top))
    return zone if frame is None else replace(zone, frame=frame)


def hit_zone(path: BeadPath | None, x: float, y: float) -> int | None:
    """누른 자리가 들어 있는 금지 영역 번호 (0부터, 겹치면 나중 것)."""
    if path is None:
        return None
    for k in range(len(path.keep_out) - 1, -1, -1):
        z = path.keep_out[k]
        a = math.radians(z.angle_deg)
        u = (x - z.cx) * math.cos(a) + (y - z.cy) * math.sin(a)
        v = -(x - z.cx) * math.sin(a) + (y - z.cy) * math.cos(a)
        if abs(u) <= z.width / 2 and abs(v) <= z.height / 2:
            return k
    return None


def set_zones(path: BeadPath, zones: list[RectROI]) -> BeadPath:
    return replace(path, keep_out=tuple(zones))


def set_zone(path: BeadPath, k: int, zone: RectROI) -> BeadPath:
    zones = list(path.keep_out)
    zones[k] = zone
    return set_zones(path, zones)


def add_zone(path: BeadPath, zone: RectROI) -> BeadPath:
    return set_zones(path, [*path.keep_out, replace(zone, frame=path.frame)])


def remove_zone(path: BeadPath, k: int) -> BeadPath:
    return set_zones(path, [z for i, z in enumerate(path.keep_out) if i != k])


def copy_zone(path: BeadPath, k: int) -> BeadPath:
    """세로 크기만큼 아래(돌린 방향 기준)로 복제해 바로 뒤에."""
    z = path.keep_out[k]
    a = math.radians(z.angle_deg)
    moved = replace(
        z, cx=round(z.cx - math.sin(a) * z.height * 1.5, 1), cy=round(z.cy + math.cos(a) * z.height * 1.5, 1)
    )
    zones = list(path.keep_out)
    zones.insert(k + 1, moved)
    return set_zones(path, zones)


def move_zone(path: BeadPath, k: int, offset: int) -> BeadPath | None:
    j = k + offset
    if not 0 <= j < len(path.keep_out):
        return None
    zones = list(path.keep_out)
    zones[k], zones[j] = zones[j], zones[k]
    return set_zones(path, zones)
