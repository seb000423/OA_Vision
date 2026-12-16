"""검사 결과 → 운전 화면 '검사 결과' 표 (화면설계 v3, 12/14 사용자).

표는 네 줄: 덮임 · 끊김 · NG 영역 · 결과. 칸은 ① · ② · 내용.
- 덮임: 가장 덜 덮인 라인의 덮임 (%). 끊김: 가장 긴 끊김 (px). NG 영역: 판정에 걸린 라인 (L3, L7).
- 내용: 기준은 보이지 않고, 문제가 있을 때만 무엇이 잘못됐는지 (예: L3 52 px 끊김 (30 px 넘음)). 없으면 빈 칸.
- 검사 불가면 결과 줄 내용에 이유 (위치 맞춤 실패, 밝기 범위 밖 등). 정렬 점수 숫자는 기록 화면에서만.
Qt를 쓰지 않는다 (화면 없이 시험).
"""

import math
import re
from dataclasses import dataclass, field

from onevision.domain.alarm_code import alarm_of
from onevision.domain.measurement import Measurement
from onevision.domain.result import InspectionResult
from onevision.domain.status import ExecutionStatus, Judgment

_COVER = re.compile(r"cover_(\d+)")
_GAP = re.compile(r"gap_(\d+)")


@dataclass(frozen=True)
class Summary:
    judgment: Judgment
    cover: str = "-"  # 가장 덜 덮인 라인 값 (예: "81 %")
    gap: str = "-"  # 가장 긴 끊김 (예: "52 px")
    ng_area: str = "-"  # 예: "L3, L7"
    cover_note: str = ""
    gap_note: str = ""
    area_note: str = ""
    result_note: str = ""  # 검사 불가 이유
    ng_lines: tuple[int, ...] = field(default=())
    # 운전 화면 수치 줄 (12/15 시안): 도포율 · 끊김 · NG 라인
    cover_value: float | None = None  # 가장 낮은 도포율 (%)
    cover_line: str = ""  # 그 라인 이름 (예: 라인6_2)
    gap_count: int = 0  # 끊김 기준을 넘은 라인 수
    gap_max: float | None = None  # 가장 긴 끊김 (px)
    ng_names: tuple[str, ...] = field(default=())  # NG 라인 이름 (예: 6_2)


def _measurements(result: InspectionResult) -> dict[str, Measurement]:
    found: dict[str, Measurement] = {}
    for tool in result.tool_results:
        for m in tool.measurements:
            found.setdefault(m.item_id, m)
    return found


def error_reason(result: InspectionResult) -> str:
    """검사 불가 이유 (작업자 말). 정렬·밝기·크기처럼 이유가 분명하면 그것, 아니면 오류 코드 이름."""
    for tool in result.tool_results:
        if tool.status is not ExecutionStatus.SUCCESS:
            alarm = alarm_of(result)
            return alarm.title if alarm is not None else (tool.message or "검사 실행 실패")
    m = _measurements(result)
    score, scale, bright = m.get("score"), m.get("scale"), m.get("bright")
    if score is not None and score.judge() is Judgment.ERROR:
        return "위치 보정 실패 (부품 안착 상태 확인)"
    if scale is not None and scale.judge() is Judgment.ERROR:
        side = "큼" if scale.value > 1 else "작음"
        return f"부품 크기 {abs(scale.value - 1) * 100:.0f} % {side} (카메라 위치 확인)"
    if bright is not None and bright.judge() is Judgment.ERROR:
        dark = math.isfinite(bright.value) and bright.value < 1
        return "이미지 어두움 (조명·노출 확인)" if dark else "이미지 밝음 (조명·노출 확인)"
    alarm = alarm_of(result)
    return alarm.title if alarm is not None else ""


def line_label(i: int, names: list[str] | None) -> str:
    """결과 번호 i (1부터) → '라인3_2' (12/14 사용자). 이름을 모르면 'L{i}'."""
    return f"라인{names[i - 1]}" if names and 0 < i <= len(names) else f"L{i}"


def summarize(result: InspectionResult, names: list[str] | None = None) -> Summary:
    judgment = result.judgment
    m = _measurements(result)
    covers = {int(k.group(1)): v for item, v in m.items() if (k := _COVER.fullmatch(item))}
    gaps = {int(k.group(1)): v for item, v in m.items() if (k := _GAP.fullmatch(item))}
    if judgment is Judgment.ERROR or not covers:
        return Summary(judgment, result_note=error_reason(result) if judgment is Judgment.ERROR else "")
    low_line = min(covers, key=lambda i: covers[i].value)
    long_line = max(gaps, key=lambda i: gaps[i].value) if gaps else None
    bad_cover = sorted(i for i, v in covers.items() if v.judge() is Judgment.NG)
    bad_gap = sorted(i for i, v in gaps.items() if v.judge() is Judgment.NG)
    ng_lines = tuple(sorted(set(bad_cover) | set(bad_gap)))
    cover_note = ""
    if bad_cover:
        worst = min(bad_cover, key=lambda i: covers[i].value)
        value = covers[worst].value
        ref = m.get(f"ref_cover_{worst}")
        drop = f" (기준 대비 −{ref.value - value:.0f} %p)" if ref is not None else ""
        cover_note = f"{line_label(worst, names)} 도포율 {value:.0f} %{drop}"
    gap_note = ""
    if bad_gap:
        worst = max(bad_gap, key=lambda i: gaps[i].value)
        g = gaps[worst]
        limit = g.limits.upper if g.limits is not None else None
        over = f" (기준 {limit:.0f} px 초과)" if limit is not None else ""
        gap_note = f"{line_label(worst, names)} 끊김 {g.value:.0f} px{over}"
    area = ", ".join(line_label(i, names) for i in ng_lines)
    return Summary(
        judgment,
        cover=f"{covers[low_line].value:.0f} %",
        gap=f"{gaps[long_line].value:.0f} px" if long_line is not None else "-",
        ng_area=area or "-",
        cover_note=cover_note,
        gap_note=gap_note,
        area_note=f"{area} (이미지의 빨간 표시)" if area else "",
        ng_lines=ng_lines,
        cover_value=covers[low_line].value,
        cover_line=line_label(low_line, names),
        gap_count=len(bad_gap),
        gap_max=gaps[long_line].value if long_line is not None else None,
        ng_names=tuple(line_label(i, names).removeprefix("라인") for i in ng_lines),
    )
