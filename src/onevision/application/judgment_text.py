"""판정을 사람이 읽는 말로: 운전 화면의 'NG 이유' 한 줄과 저장하는 판정 이유 글 파일이 같은 말을 쓴다 (11/30).

화면(ui)과 영상 저장(application)이 같이 쓰므로 Qt 없이 둔다. 숫자 모양·기준 말은 원래 ui/widgets.py에 있던 것을 옮김.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from onevision.domain.geometry import Unit
from onevision.domain.measurement import Limits, Measurement
from onevision.domain.result import InspectionResult, ToolResult
from onevision.domain.status import ExecutionStatus, Judgment
from onevision.tools.blob import NO_LIMIT
from onevision.tools.coating import MM_SUFFIX, is_section_item

UNLIMITED = "제한 없음"
FLOAT_DECIMALS = 3  # 볼록도 0.994까지
REFERENCE = "참고 (판정 안 함)"  # 기준이 없는 값: 재기는 하지만 OK·NG에 쓰지 않음
UNIT_TEXT = {Unit.COUNT: " 개", Unit.PX: " px", Unit.MM: " mm", Unit.DEG: "°", Unit.UNITLESS: ""}
STATUS_TEXT = {
    ExecutionStatus.SUCCESS: "OK",
    ExecutionStatus.ERROR: "오류",
    ExecutionStatus.TIMEOUT: "시간 초과",
    ExecutionStatus.CANCELLED: "취소",
}


def judgment_text(judgment: Judgment) -> str:
    """판정을 화면에 보일 말: 기능명세서 결과 상태 그대로 OK / NG / ERROR / NOT RUN / SKIP (11/18 화면용어표 7절)."""
    return judgment.value.replace("_", " ")


def tool_reason(result: ToolResult) -> str:
    """도구가 실패한 사유를 사람용으로: 앞의 [오류 코드]는 뗀다 (코드는 결과 기록에 따로 남음)."""
    if result.error_code is None:
        return result.message
    return result.message.removeprefix(f"[{result.error_code}] ")


def number_text(value: float) -> str:
    """설정 칸·결과 표·범위 칸이 같이 쓰는 숫자 모양: 소수 셋째 자리까지(끝 0 지움), 천 단위 쉼표, 지수 없음.
    11/9: 결과 표가 f"{v:g}"라 이동 X 6.80078e-05, 끊김 발생률 46.4601처럼 보였음. 판정·기록은 원래 값 그대로."""
    if value >= NO_LIMIT:  # 1e12는 도구가 '상한 없음'으로 쓰는 값
        return UNLIMITED
    text = f"{value:,.{FLOAT_DECIMALS}f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def limits_text(limits: Limits | None) -> str:
    """기준을 말로 (11/25 사용자: '0.35 ~'·'-'가 무슨 뜻인지 모호함).
    0.35 이상 / 0 이하 / 0.9 ~ 1.1 사이 / 경계를 안 넣으면 초과·미만 / 기준 없음 = 참고 (판정 안 함)."""
    if limits is None:
        return REFERENCE
    low = limits.lower
    high = limits.upper if limits.upper is not None and limits.upper < NO_LIMIT else None
    if low is not None and low == high:
        return number_text(low)
    low_text = None if low is None else f"{number_text(low)} {'이상' if limits.include_lower else '초과'}"
    high_text = None if high is None else f"{number_text(high)} {'이하' if limits.include_upper else '미만'}"
    if low is not None and high is not None and limits.include_lower and limits.include_upper:
        return f"{number_text(low)} ~ {number_text(high)} 사이"
    return ", ".join(t for t in (low_text, high_text) if t is not None) or UNLIMITED


def value_text(m: Measurement, mm: Measurement | None = None) -> str:
    """결과 칸: 숫자 + 단위 (개·px·mm·°). 비율·점수처럼 단위 없는 값은 숫자만 (% 는 이름에 있음).
    mm = 같은 값을 보정으로 바꾼 mm 값이 있으면 괄호로 붙임 '30 px (0.97 mm)' (11/25)."""
    text = number_text(m.value) + UNIT_TEXT.get(m.unit, "")
    return text if mm is None else f"{text} ({mm.value:.2f} mm)"


def judged_first(measurements: list[Measurement]) -> list[Measurement]:
    """운전 화면 결과 표: 판정에 쓰는 항목만(기준 없는 참고값은 뺌, 계산 못 한 값은 남김), NG·ERROR 줄을 맨 위로."""
    judged = [m for m in measurements if m.limits is not None or m.judge() is Judgment.ERROR]
    return sorted(judged, key=lambda m: m.judge() not in (Judgment.NG, Judgment.ERROR))


def verdict_note(result: InspectionResult) -> str:
    """판정 칸 옆 짧은 이유: 실행 오류면 처음 실패한 단계의 사유, 아니면 범위를 벗어난 항목 '개수 0 (범위 1)'.

    실패한 단계 ID(align 등)는 붙이지 않는다: 영문 ID라 읽기 어렵고, 어느 단계인지는 워크플로우 칸에 오류로 보임 (11/4).
    """
    failed = next((t for t in result.tool_results if t.status is not ExecutionStatus.SUCCESS), None)
    if failed is not None:  # 뒤 단계는 '상위 실패'라 처음 것이 원인
        return tool_reason(failed)
    # NG·오류 항목만 (기준 밝기처럼 범위가 없는 값은 판정 없음이라 뺌)
    items = (m for t in result.tool_results for m in t.measurements if m.judge() in (Judgment.NG, Judgment.ERROR))
    return ", ".join(f"{m.name} {number_text(m.value)} (기준 {limits_text(m.limits)})" for m in items)


def measurements_of(result: InspectionResult) -> tuple[list[Measurement], dict[str, Measurement]]:
    """(결과 표에 보일 항목 = 구간 값 뺀 것, 보정 mm 값 {px 항목 ID: mm 항목})."""
    every = [m for t in result.tool_results for m in t.measurements]
    rows = [m for m in every if not is_section_item(m.item_id)]
    mm = {m.item_id: m for m in rows if m.unit is Unit.MM and m.item_id.endswith(MM_SUFFIX)}
    return rows, mm


RETAKE_PREFIX = "검사 불가 (다시 찍기)"  # 정렬 실패·크기 범위 밖 줄의 앞머리 (운전 화면이 안내를 붙일 때 봄)


POOR_COATING = "도포 상태 불량"  # 부품은 제자리인데 안쪽이 기준 영상과 닮지 않음 (12/2 사용자가 정한 말)
_COATING_TOOLS = ("coating", "coverage")


def poor_coating(result: InspectionResult) -> bool:
    """도포 검사에서 부품 윤곽·크기는 맞는데 정렬 점수만 기준 밑이라 NG인 검사면 True (영상 정렬 '윤곽만 맞으면 NG').

    12/2 설비 사진 35장: 이 경우 11장이 도포 안 한 부품 10장 + 많이 벗겨진 부품 1장이었다. 화면에 '정렬 점수 0'·
    '정렬 실패'로 나와 카메라·부품 자리 문제처럼 읽혔음. 정렬 점수는 자리가 아니라 기준 영상과 닮은 정도이고,
    너무 달라 미세 맞춤이 포기하면 0이 된다. 크기 범위 밖·단계 실패(검사 불가)는 해당 없음."""
    tools = result.tool_results
    if any(t.status is not ExecutionStatus.SUCCESS for t in tools):
        return False
    if not any(t.tool_type_id in _COATING_TOOLS for t in tools):
        return False
    aligns = [m for t in tools if t.tool_type_id == "image_align" for m in t.measurements]
    if any(m.judge() is Judgment.ERROR for m in aligns):
        return False
    return any(m.item_id == "score" and m.judge() is Judgment.NG for m in aligns)


def _items(items: Iterable[Measurement], mm: dict[str, Measurement]) -> str:
    return " · ".join(
        f"{m.name} {value_text(m, mm.get(m.item_id + MM_SUFFIX))} (기준 {limits_text(m.limits)})" for m in items
    )


def reason_line(result: InspectionResult) -> str:
    """운전 화면 판정 카드 위 한 줄. OK·판정 없음이면 빈 글.
    검사 불가면 처음 실패한 단계의 사유, 정렬 실패 등 계산 못 한 값이 있으면 그것만, NG면 기준을 벗어난 항목과 기준."""
    if result.judgment not in (Judgment.NG, Judgment.ERROR):
        return ""
    measurements, mm = measurements_of(result)
    rows = judged_first(measurements)
    invalid = [m for m in rows if m.judge() is Judgment.ERROR]
    if any(t.status is not ExecutionStatus.SUCCESS for t in result.tool_results):
        return f"검사 불가: {verdict_note(result)}"
    if invalid:  # 정렬 실패·크기 범위 밖 (11/27): 뒤 단계 NG는 엉뚱한 자리를 잰 것이라 빼고 원인만
        return f"{RETAKE_PREFIX}: " + _items(invalid, mm)
    if poor_coating(result):  # 뒤 단계 값은 미세 맞춤 없이 잰 것이라 늘어놓지 않음 (항목 표에는 그대로 있음)
        return f"NG 이유: {POOR_COATING}"
    return "NG 이유: " + _items((m for m in rows if m.judge() in (Judgment.NG, Judgment.ERROR)), mm)


def reason_report(
    result: InspectionResult,
    at: datetime,
    program: str,
    image: str = "",
    names: dict[str, str] | None = None,
) -> str:
    """저장한 사진 한 장의 판정 이유 글 파일 내용 (메모장으로 바로 읽게).
    program: 검사 설정 이름·리비전, image: 사진 파일(이름 또는 경로), names: 도구 종류 ID → 화면 이름."""
    names = names or {}
    judgment = result.judgment
    line = reason_line(result) or ("모든 판정 항목이 기준 안" if judgment is Judgment.OK else judgment_text(judgment))
    measurements, mm = measurements_of(result)
    out = [
        f"판정: {judgment_text(judgment)}",
        f"이유: {line}",
        f"검사 시각: {at:%Y-%m-%d %H:%M:%S}",
        f"검사 설정: {program}",
    ]
    if image:
        out.append(f"사진: {image}")
    if result.product_id:
        out.append(f"바코드: {result.product_id}")
    out += ["", "[판정 항목] 항목 | 결과 | 기준 | 판정"]
    rows = judged_first(measurements)
    out += [
        f"- {m.name} | {value_text(m, mm.get(m.item_id + MM_SUFFIX))} | {limits_text(m.limits)} | "
        f"{judgment_text(m.judge())}"
        for m in rows
    ] or ["- 없음"]
    out += ["", "[단계] 단계 | 도구 | 실행 | 시간"]
    out += [
        f"- {t.tool_id} | {names.get(t.tool_type_id, t.tool_type_id)} | {STATUS_TEXT[t.status]}"
        f"{'' if t.status is ExecutionStatus.SUCCESS else ' (' + tool_reason(t) + ')'} | {t.duration_s * 1000:.1f} ms"
        for t in result.tool_results
    ] or ["- 없음"]
    return "\n".join(out) + "\n"
