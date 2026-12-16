"""기록 화면 (와이어프레임 v3_기록). 결과 DB를 세트(①+②)로 묶어 보이고, 누르면 두 사진과 값 (정렬 점수 포함).

구분: 생산(plc) · 바이패스(bypass) · 시험(test). 요청 ID 앞머리로 나눈다 (Runner).
사진: DB의 image_source (원본 사진 위치). 같은 폴더에 결과 그림(_result.jpg)이 있으면 그것을 보인다.
"""

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QDate, QLocale, QPoint, Qt
from PySide6.QtGui import QColor, QMouseEvent, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QButtonGroup,
    QCalendarWidget,
    QComboBox,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from onevision.application.image_storage import RESULT_SUFFIX
from onevision.domain.status import Judgment
from onevision.storage.results import HistoryWhere
from onevision.ui import popup, theme
from onevision.ui.run_page import card
from onevision.ui.runner import PROGRAMS, SET_PAIR_S, Runner
from onevision.ui.summary import Summary, line_label
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, ImagePanel, hline, judgment_color, judgment_text

MODES = {"plc": "생산", "bypass": "바이패스", "test": "시험", "manual": "수동"}
LIMIT = 5000


@dataclass
class Row:
    at: datetime
    mode: str
    shots: dict[int, dict[str, object]] = field(default_factory=dict)

    @property
    def judgment(self) -> str:
        found = [str(s["judgment"]) for s in self.shots.values()]
        if "ERROR" in found:
            return "ERROR"
        if "NG" in found:
            return "NG"
        return "OK" if found and all(j == "OK" for j in found) else "-"


def group(rows: list[dict[str, object]], programs: dict[str, int]) -> list[Row]:
    """DB 줄(오래된 것부터) → 세트. ①이 오고 120초 안에 같은 구분의 ②가 오면 한 세트. 시험은 한 줄씩."""
    out: list[Row] = []
    for r in rows:
        mode = str(r.get("request_id", "")).split("-", 1)[0]
        at = datetime.fromisoformat(str(r["started_at"])).astimezone().replace(tzinfo=None)
        number = programs.get(str(r.get("recipe_version", "")).split("@", 1)[0], 1)
        last = out[-1] if out else None
        if (
            mode != "test"
            and number != 1
            and last is not None
            and last.mode == mode
            and number not in last.shots
            and (at - last.at).total_seconds() <= SET_PAIR_S
        ):
            last.shots[number] = r
            continue
        row = Row(at, mode)
        row.shots[number] = r
        out.append(row)
    return out


def read_picture(path: Path) -> npt.NDArray[np.uint8] | None:
    if not path.is_file():
        return None
    data = np.fromfile(path, np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    return None if image is None else np.asarray(image, np.uint8)


def values_text(measurements: list[dict[str, object]], names: list[str] | None = None) -> tuple[str, bool]:
    """측정값 → 한 줄 (덮임 최저 · 끊김 최대 · NG 라인 · 정렬 점수). 문제가 있으면 True."""
    covers: dict[int, float] = {}
    gaps: dict[int, float] = {}
    bad: set[int] = set()
    score = None
    for m in measurements:
        item, value = str(m["item_id"]), m["value"]
        if value is None:
            continue
        v = float(str(value))
        if item.startswith("cover_") and item[6:].isdigit():
            covers[int(item[6:])] = v
        elif item.startswith("gap_") and item[4:].isdigit():
            gaps[int(item[4:])] = v
        elif item == "score":
            score = v
        else:
            continue
        if m["judgment"] == "NG" and "_" in item and item.rsplit("_", 1)[1].isdigit():
            bad.add(int(item.rsplit("_", 1)[1]))
    parts = []
    if covers:
        low = min(covers, key=lambda i: covers[i])
        parts.append(f"도포율 {covers[low]:.0f} % ({line_label(low, names)})")
    if gaps:
        long = max(gaps, key=lambda i: gaps[i])
        parts.append(f"끊김 {gaps[long]:.0f} px ({line_label(long, names)})")
    if bad:
        parts.append("NG " + ", ".join(line_label(i, names) for i in sorted(bad)))
    if score is not None:
        parts.append(f"정렬 점수 {score:.2f}")
    return " · ".join(parts) or "-", bool(bad)


def summary_of(measurements: list[dict[str, object]], names: list[str] | None, judgment: Judgment) -> Summary:
    """DB 측정값 → 운전 화면과 같은 수치 줄 (12/15 시안: 기록 상세도 운전 화면과 같은 모양)."""
    covers: dict[int, float] = {}
    gaps: dict[int, float] = {}
    bad_cover: set[int] = set()
    bad_gap: set[int] = set()
    for m in measurements:
        item, value = str(m["item_id"]), m["value"]
        if value is None:
            continue
        ng = m["judgment"] == "NG"
        if item.startswith("cover_") and item[6:].isdigit():
            covers[int(item[6:])] = float(str(value))
            if ng:
                bad_cover.add(int(item[6:]))
        elif item.startswith("gap_") and item[4:].isdigit():
            gaps[int(item[4:])] = float(str(value))
            if ng:
                bad_gap.add(int(item[4:]))
    if not covers:
        return Summary(judgment, result_note="ERROR" if judgment is Judgment.ERROR else "")
    low = min(covers, key=lambda i: covers[i])
    bad = sorted(bad_cover | bad_gap)
    return Summary(
        judgment,
        cover_note="NG" if bad_cover else "",
        cover_value=covers[low],
        cover_line=line_label(low, names),
        gap_count=len(bad_gap),
        gap_max=max(gaps.values()) if gaps else None,
        ng_names=tuple(line_label(i, names).removeprefix("라인") for i in bad),
        ng_lines=tuple(bad),
    )


class HistoryPage(QWidget):
    def __init__(self, runner: Runner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner = runner
        self.rows: list[Row] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(12)
        bar, bar_layout = card("")
        line = QHBoxLayout()
        # 기간 (12/14 사용자): 날짜를 달력으로 골라 하루·며칠을 본다. 빠른 단추는 날짜를 채우고 바로 조회
        line.addWidget(label("기간", "muted"))
        self.start = self._date_box()
        self.end = self._date_box()
        line.addWidget(self.start)
        line.addWidget(label("~", "muted"))
        line.addWidget(self.end)
        # 12/15 시안: 오늘 · 어제 · 7일 · 30일 = 한 묶음 선택 칸 (고른 것만 밝게)
        seg = QFrame()
        seg.setObjectName("seg")
        seg_row = QHBoxLayout(seg)
        seg_row.setContentsMargins(3, 3, 3, 3)
        seg_row.setSpacing(2)
        self.quick_group = QButtonGroup(self)
        for k, (text, back, span) in enumerate((("오늘", 0, 0), ("어제", 1, 0), ("7일", 6, -1), ("30일", 29, -1))):
            quick = QPushButton(text)
            quick.setObjectName("segbtn")
            quick.setCheckable(True)
            quick.setChecked(k == 0)
            quick.setCursor(Qt.CursorShape.PointingHandCursor)
            quick.clicked.connect(lambda _c=False, b=back, s=span: self._quick(b, s))
            self.quick_group.addButton(quick, k)
            seg_row.addWidget(quick)
        line.addWidget(seg)
        line.addSpacing(12)
        self.result = QComboBox()
        self.result.addItems(["전체", "OK", "NG", "ERROR"])
        self.kind = QComboBox()
        self.kind.addItems(["생산 · 바이패스 · 시험", "생산", "바이패스", "시험"])
        for name, box in (("결과", self.result), ("구분", self.kind)):
            line.addWidget(label(name, "muted"))
            box.setFixedWidth(100 if box is self.result else 170)
            line.addWidget(box)
            line.addSpacing(12)
        search = QPushButton("조회")
        search.setObjectName("primary")
        search.clicked.connect(self.search)
        line.addWidget(search)
        line.addStretch(1)
        export = QPushButton("CSV 내보내기")
        export.clicked.connect(self._export)
        line.addWidget(export)
        bar_layout.addLayout(line)
        root.addWidget(bar)
        body = QHBoxLayout()
        body.setSpacing(16)
        # 12/15 사용자: 운전 화면처럼 왼쪽 사진 상세 · 오른쪽 기록 목록
        detail, detail_layout = card("")
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(0)
        # 12/15 시안 머리줄: No.128 · 15:46:12 [NG] 레시피 · 레시피 + 아래 구분선
        dhead = QHBoxLayout()
        dhead.setContentsMargins(18, 14, 18, 14)
        dhead.setSpacing(10)
        self.detail_title = label("기록을 선택하세요", "title")
        self.detail_tag = QLabel("")
        self.detail_tag.hide()
        self.detail_recipes = label("", "small")
        dhead.addWidget(self.detail_title)
        dhead.addWidget(self.detail_tag)
        dhead.addWidget(self.detail_recipes, 1)
        detail_layout.addLayout(dhead)
        detail_layout.addWidget(hline())
        pair = QHBoxLayout()
        pair.setContentsMargins(18, 16, 18, 16)
        pair.setSpacing(14)
        self.panels: dict[int, ImagePanel] = {}
        for n in PROGRAMS:
            panel = ImagePanel(n)
            self.panels[n] = panel
            pair.addWidget(panel, 1)
        detail_layout.addLayout(pair, 1)
        body.addWidget(detail, 1)
        table_card, table_layout = card("")
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(18, 14, 18, 14)
        head.setSpacing(10)
        head.addWidget(label("검사 기록", "title"))
        self.count = label("", "small")
        head.addWidget(self.count, 1)
        table_layout.addLayout(head)
        table_layout.addWidget(hline())
        table_layout.addSpacing(8)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["No.", "시각", CIRCLED[1], CIRCLED[2], "결과", "구분"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 60), (1, 120)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
        self.table.currentCellChanged.connect(lambda row, *_: self._pick(row))
        wrap = QHBoxLayout()
        wrap.setContentsMargins(18, 0, 18, 12)
        wrap.addWidget(self.table)
        table_layout.addLayout(wrap, 1)
        table_card.setFixedWidth(560)
        body.addWidget(table_card)
        root.addLayout(body, 1)

    @staticmethod
    def _date_box() -> DateBox:  # noqa: F821
        return DateBox()

    def _quick(self, back: int, span: int) -> None:
        """빠른 기간: 오늘 / 어제 / 최근 7일 / 최근 30일 (span -1 = 오늘까지, 0 = 그날 하루)."""
        today = QDate.currentDate()
        first = today.addDays(-back)
        self.start.setDate(first)
        self.end.setDate(today if span < 0 else first)
        self.search()

    def _where(self) -> HistoryWhere:
        first, last = self.start.date(), self.end.date()
        if last < first:  # 거꾸로 고르면 바꿔서 봄
            first, last = last, first
        start = datetime(first.year(), first.month(), first.day()).astimezone()
        end = datetime(last.year(), last.month(), last.day()).astimezone() + timedelta(days=1)  # 끝 날짜 하루 전체
        judgment = {0: None, 1: "OK", 2: "NG", 3: "ERROR"}[self.result.currentIndex()]
        return HistoryWhere(start, end, judgment=judgment)

    def search(self) -> None:
        store = self.runner.store
        if store is None:
            self.count.setText("결과 DB 없음 (.env ONEVISION_RESULTS_DIR 확인)")
            return
        self.runner._every_second()  # 남은 운영 기록·검사 기록을 먼저 씀
        where = self._where()
        one_day = where.end - where.start <= timedelta(days=1)
        rows = store.search(where, limit=LIMIT)
        programs = {e.recipe_id: n for n, e in self.runner.programs.items()}
        sets = group(rows, programs)
        want = {0: None, 1: "plc", 2: "bypass", 3: "test"}[self.kind.currentIndex()]
        self.rows = [s for s in reversed(sets) if want is None or s.mode == want]
        self.table.setRowCount(len(self.rows))
        for i, s in enumerate(self.rows):
            cells: list[tuple[str, str]] = [
                (str(len(self.rows) - i), theme.MUTED),
                (f"{s.at:%H:%M:%S}" if one_day else f"{s.at:%m-%d %H:%M}", theme.TEXT),
            ]
            for n in PROGRAMS:
                shot = s.shots.get(n)
                j = str(shot["judgment"]) if shot is not None else "-"
                short = judgment_text(j)
                cells.append((short if shot is not None else "-", judgment_color(j)))
            verdict = s.judgment
            text = judgment_text(verdict) if verdict != "-" else "-"
            text = "ERROR" if text == "검사 불가" else text
            if s.mode == "bypass" and verdict == "NG":
                text = "실제 NG"
            cells.append((text, judgment_color(verdict)))
            mode_color = {"bypass": theme.WARN, "test": theme.TEAL}.get(s.mode, theme.MUTED)
            cells.append((MODES.get(s.mode, s.mode), mode_color))
            for col, (t, color) in enumerate(cells):
                item = QTableWidgetItem(t)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setForeground(QColor(color))
                if 2 <= col <= 4:  # 판정 글자는 굵게 (시안)
                    bold = item.font()
                    bold.setBold(True)
                    item.setFont(bold)
                self.table.setItem(i, col, item)
        more = f" (최근 {LIMIT}건까지)" if len(rows) >= LIMIT else ""
        self.count.setText(f"전체 {len(self.rows)}{more}")
        if self.rows:
            self.table.selectRow(0)
            self._pick(0)

    def _pick(self, index: int) -> None:
        if not 0 <= index < len(self.rows) or self.runner.store is None:
            return
        s = self.rows[index]
        number = len(self.rows) - index
        mode = "" if s.mode == "plc" else f" · {MODES.get(s.mode, s.mode)}"
        self.detail_title.setText(f"No.{number} · {s.at:%H:%M:%S}{mode}")
        verdict = s.judgment
        if verdict in ("OK", "NG", "ERROR"):
            color = judgment_color(verdict)
            self.detail_tag.setText(judgment_text(verdict))
            self.detail_tag.setStyleSheet(
                f"background: {color}; color: {'#1b1b1b' if verdict == 'ERROR' else 'white'}; border-radius: 6px;"
                " padding: 3px 14px; font-weight: bold; font-size: 14px; letter-spacing: 1px;"
            )
            self.detail_tag.show()
        else:
            self.detail_tag.hide()
        shots = [s.shots[n] for n in PROGRAMS if n in s.shots]
        self.detail_recipes.setText(" · ".join(str(sh.get("recipe_version", "")).replace("@", " r") for sh in shots))
        for n in PROGRAMS:
            shot = s.shots.get(n)
            panel = self.panels[n]
            if shot is None:
                panel.clear("미검사")
                continue
            judgment = Judgment(str(shot["judgment"]))
            names = self.runner.line_names_of(str(shot.get("recipe_version", "")))
            summary = summary_of(self.runner.store.measurements(str(shot["inspection_id"])), names, judgment)
            recipe = str(shot.get("recipe_version", "")).replace("@", " r")
            image, reason = self._image(shot)
            panel.show_shot(f"{recipe}", judgment, image, reason, summary, "")

    def _image(self, shot: dict[str, object]) -> tuple[npt.NDArray[np.uint8] | None, str]:
        source = shot.get("image_source")
        if not source:
            return None, "저장된 이미지 없음 (시스템 설정 → 이미지 저장 확인)"
        path = Path(str(source))
        if not path.is_absolute() and self.runner.data_root is not None:
            path = self.runner.data_root / path
        result = path.with_name(path.stem + RESULT_SUFFIX)
        image = read_picture(result) if result.is_file() else read_picture(path)
        return image, "" if image is not None else f"이미지 파일 없음: {path}"

    def _export(self) -> None:
        if not self.rows:  # 12/14 사용자: 눌러도 반응 없음 → 기록이 없으면 알려 줌
            popup.notice(self, "CSV 내보내기", "고른 기간에 내보낼 검사 기록이 없습니다.")
            return
        name = f"검사기록_{datetime.now():%Y%m%d_%H%M}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "CSV 내보내기", str(Path.home() / name), "CSV (*.csv)")
        if not path:
            return
        header, lines = self._csv_rows()
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(header)
                w.writerows(lines)
        except OSError as e:
            popup.notice(self, "CSV 내보내기 실패", f"파일을 쓸 수 없습니다 (엑셀에서 열려 있으면 닫아 주세요).\n{e}")
            return
        popup.notice(self, "CSV 내보내기", f"{len(self.rows)}건 저장\n{path}", "ok")

    def _csv_rows(self) -> tuple[list[str], list[list[str]]]:
        """CSV 내용 (12/14 사용자: 바이패스로 실제 값을 모아 기준값을 정함 → 라인별 도포율·끊김까지).

        한 줄 = 한 세트. ①·②마다 판정 · 레시피 · 최저 도포율 · 최대 끊김 · NG 위치, 그 뒤에 라인별 값.
        """
        store = self.runner.store
        per_set: list[tuple[list[str], dict[str, str]]] = []
        line_cols: dict[int, dict[str, int]] = {n: {} for n in PROGRAMS}  # 칸 이름 → 정렬 순서
        for s in self.rows:
            fixed = [f"{s.at:%Y-%m-%d %H:%M:%S}", MODES.get(s.mode, s.mode), judgment_text(s.judgment)]
            values: dict[str, str] = {}
            for n in PROGRAMS:
                shot = s.shots.get(n)
                if shot is None:
                    fixed += ["", "", "", "", ""]
                    continue
                version = str(shot.get("recipe_version", ""))
                names = self.runner.line_names_of(version)
                ms = store.measurements(str(shot["inspection_id"])) if store is not None else []
                covers: dict[int, float] = {}
                gaps: dict[int, float] = {}
                bad: set[int] = set()
                for m in ms:
                    item, value = str(m["item_id"]), m["value"]
                    kind, _, idx = item.rpartition("_")
                    if value is None or kind not in ("cover", "gap") or not idx.isdigit():
                        continue
                    i = int(idx)
                    (covers if kind == "cover" else gaps)[i] = float(str(value))
                    if m["judgment"] == "NG":
                        bad.add(i)
                    unit = "도포율(%)" if kind == "cover" else "끊김(px)"
                    col = f"{CIRCLED[n]} {line_label(i, names)} {unit}"
                    line_cols[n].setdefault(col, i * 2 + (kind == "gap"))
                    values[col] = f"{float(str(value)):g}"
                fixed += [
                    judgment_text(str(shot["judgment"])),
                    version.replace("@", " r"),
                    f"{min(covers.values()):g}" if covers else "",
                    f"{max(gaps.values()):g}" if gaps else "",
                    " ".join(line_label(i, names) for i in sorted(bad)),
                ]
            per_set.append((fixed, values))
        header = ["시각", "구분", "결과"]
        for n in PROGRAMS:
            c = CIRCLED[n]
            header += [f"{c} 판정", f"{c} 레시피", f"{c} 최저 도포율(%)", f"{c} 최대 끊김(px)", f"{c} NG 위치"]
        cols: list[str] = []
        for n in PROGRAMS:
            order = line_cols[n]
            cols += sorted(order, key=order.__getitem__)
        return header + cols, [fixed + [values.get(col, "") for col in cols] for fixed, values in per_set]


KOREAN = QLocale(QLocale.Language.Korean, QLocale.Country.SouthKorea)


class DateBox(QDateEdit):
    """날짜 칸: 칸 어디를 눌러도 달력이 뜸 (12/14 사용자: 오른쪽 칸은 달력이 안 나옴 — 작은 화살표만 열렸음).

    미래 날짜는 고를 수 없음 (오늘까지).
    """

    def __init__(self) -> None:
        super().__init__(QDate.currentDate())
        self.setCalendarPopup(False)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setDisplayFormat("yyyy-MM-dd (ddd)  ▾")
        self.setMinimumWidth(190)
        self.setMaximumDate(QDate.currentDate())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setLocale(KOREAN)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setMaximumDate(QDate.currentDate())  # 밤을 넘겨 켜 둔 경우
        popup = QCalendarWidget(self)
        popup.setWindowFlags(Qt.WindowType.Popup)
        popup.setGridVisible(False)
        popup.setLocale(KOREAN)
        popup.setFirstDayOfWeek(Qt.DayOfWeek.Sunday)
        head = QTextCharFormat()
        head.setBackground(QColor(theme.PANEL_2))
        head.setForeground(QColor(theme.MUTED))
        popup.setHeaderTextFormat(head)
        for day, color in ((Qt.DayOfWeek.Saturday, theme.TEAL), (Qt.DayOfWeek.Sunday, theme.NG)):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            popup.setWeekdayTextFormat(day, fmt)
        popup.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        popup.setMaximumDate(self.maximumDate())
        popup.setSelectedDate(self.date())

        def pick(day: QDate) -> None:
            self.setDate(day)
            popup.close()

        popup.clicked.connect(pick)
        popup.activated.connect(pick)
        popup.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        popup.move(self.mapToGlobal(self.rect().bottomLeft()) + QPoint(0, 4))
        popup.show()
        event.accept()
