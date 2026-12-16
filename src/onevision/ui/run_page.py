"""운전 화면 (화면설계 v3, 와이어프레임 v3_운전).

위: 사진 칸 두 개 (① 왼쪽, ② 오른쪽, 고정). 방금 검사한 칸은 청록 테두리.
아래: 생산 현황 (오늘, 세트 기준) · 검사 결과 (항목 | ① | ② | 내용) · 최근 검사 결과 기록 (세트).
최근 기록을 누르면 그 세트의 두 사진과 결과를 위에 보인다. 새 검사가 오면 최신으로 돌아온다.
"""

from datetime import datetime

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from onevision.domain.errors import DomainError
from onevision.domain.status import Judgment
from onevision.ui import alarm, theme
from onevision.ui.display import load_display, save_alarm, save_area, save_ng
from onevision.ui.password import Guard, LockButton
from onevision.ui.runner import PROGRAMS, Runner, Shot, ShotSet
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, ImagePanel, ToggleSwitch, judgment_color, judgment_text


def card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    if title:
        layout.addWidget(label(title, "title"))
    return frame, layout


def shot_info(shot: Shot) -> str:
    mode = " · 바이패스" if shot.mode == "bypass" else ""
    return f"{shot.recipe_label} · 노출 {shot.exposure} · {shot.at:%H:%M:%S}{mode}"


WEEKDAYS = "월화수목금토일"


class StatBox(QFrame):
    """수량 칸 하나: ■ 이름 / 큰 숫자 (12/15 시안)."""

    def __init__(self, title: str, color: str) -> None:
        super().__init__()
        self.setObjectName("statbox")
        self.setStyleSheet(f"QFrame#statbox {{ background: {theme.BG}; border-radius: 8px; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(2)
        head = QLabel(f'<span style="color:{color};">■</span>&nbsp;{title}')
        head.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; background: transparent;")
        layout.addWidget(head)
        self.value = label("0")
        self.value.setStyleSheet(f"color: {theme.TEXT}; font-size: 24px; font-weight: bold; background: transparent;")
        layout.addWidget(self.value)


class RatioBar(QWidget):
    """양품 · 불량 · 검사 불가 비율 막대."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(6)
        self.parts: list[tuple[int, str]] = []

    def set_parts(self, parts: list[tuple[int, str]]) -> None:
        self.parts = parts
        self.update()

    def paintEvent(self, _event: object) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        total = sum(n for n, _c in self.parts)
        p.setPen(Qt.PenStyle.NoPen)
        if total <= 0:
            p.setBrush(QColor(theme.LINE))
            p.drawRoundedRect(QRectF(self.rect()), 3, 3)
            return
        x = 0.0
        for n, color in self.parts:
            if n <= 0:
                continue
            w = self.width() * n / total
            p.setBrush(QColor(color))
            p.drawRect(QRectF(x, 0, max(w - 2, 1), self.height()))
            x += w


class RunPage(QWidget):
    want_history = Signal()

    def __init__(self, runner: Runner, guard: Guard | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner, self.guard = runner, guard
        self.viewing: ShotSet | None = None  # None = 최신
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(12)
        # 지난 기록 보는 중 띠
        self.past_bar = QFrame()
        self.past_bar.setStyleSheet(f"background: {theme.PANEL_2}; border-radius: 6px;")
        past = QHBoxLayout(self.past_bar)
        past.setContentsMargins(12, 4, 6, 4)
        self.past_text = label("")
        self.past_text.setStyleSheet(f"color: {theme.TEAL}; font-weight: bold;")
        back = QPushButton("최신 결과 보기")
        back.clicked.connect(self.show_latest)
        past.addWidget(self.past_text, 1)
        past.addWidget(back)
        self.past_bar.hide()
        root.addWidget(self.past_bar)
        # 12/15 시안: 왼쪽 사진 두 칸 (①·②), 오른쪽 기둥 (스위치 · 수량 · 최근 검사)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.panels = {n: ImagePanel(n) for n in PROGRAMS}
        for n in PROGRAMS:
            body.addWidget(self.panels[n], 1)
        side = QVBoxLayout()
        side.setSpacing(14)
        side.addWidget(self._switch_card())
        side.addWidget(self._counts_card())
        side.addWidget(self._recent_card(), 1)
        side_box = QWidget()
        side_box.setFixedWidth(400)
        side_box.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        body.addWidget(side_box)
        root.addLayout(body, 1)
        runner.sets_changed.connect(self._refresh_sets)
        runner.shot_ready.connect(self._on_shot)
        self._refresh_sets()
        self._show_set(None)

    # ── 만들기 ──
    def _switch_card(self) -> QFrame:
        frame, layout = card("")
        layout.setContentsMargins(16, 6, 16, 6)
        layout.setSpacing(0)
        # NG 경고음 (12/15 사용자)
        self.alarm_switch = ToggleSwitch(on_color=theme.OK)
        self.alarm_switch.locked = False
        self.alarm_switch.setToolTip("켜면 운전 중 NG 판정 때 경고음 (바이패스는 실제 판정이 NG일 때 울림 · 테스트 모드는 울리지 않음)")
        self.alarm_switch.setChecked(load_display(self.runner._settings_root()).alarm)
        self.alarm_switch.toggled.connect(self._alarm_toggled)
        # 검사 영역 (12/14 사용자: OK 라인도 초록 테두리, NG는 그대로 빨강)
        self.area_switch = ToggleSwitch(on_color=theme.OK)
        self.area_switch.locked = False
        self.area_switch.setToolTip("켜면 판정한 라인을 모두 테두리로 보임 (OK 초록 · NG 빨강)")
        self.area_switch.setChecked(load_display(self.runner._settings_root()).area)
        self.area_switch.toggled.connect(self._area_toggled)
        # NG 위치 (12/15 사용자: 빨간 표시를 껐다 켰다 · 끄면 표시 없는 원본 사진)
        self.ng_switch = ToggleSwitch(on_color=theme.OK)
        self.ng_switch.locked = False
        self.ng_switch.setToolTip("끄면 NG 위치 빨간 표시 없이 원본 사진을 보임 (판정·기록은 그대로)")
        self.ng_switch.setChecked(load_display(self.runner._settings_root()).ng)
        self.ng_switch.toggled.connect(self._ng_toggled)
        switches = (
            ("NG 경고음", self.alarm_switch),
            ("NG 위치 표시", self.ng_switch),
            ("검사 영역 표시", self.area_switch),
        )
        for i, (name, switch) in enumerate(switches):
            if i:
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet(f"background: {theme.LINE};")
                layout.addWidget(line)
            row = QHBoxLayout()
            row.setContentsMargins(0, 10, 0, 10)
            row.addWidget(label(name), 1)
            row.addWidget(switch)
            layout.addLayout(row)
        return frame

    def _counts_card(self) -> QFrame:
        frame, layout = card("")
        layout.setSpacing(12)
        head = QHBoxLayout()
        self.date_label = label("", "title")
        self.clock = label("", "muted")
        self.clock.setStyleSheet(f"color: {theme.MUTED}; font-weight: bold; font-size: 15px;")
        head.addWidget(self.date_label)
        head.addSpacing(6)
        head.addWidget(self.clock)
        head.addStretch(1)
        if self.guard is not None:
            # 12/14 사용자: 운전 화면에서도 초기화 (수량 · 최근 검사 이력). 관리자 비밀번호 → 한 번 더
            reset = LockButton("초기화", self.guard, "reset_counts", "생산 수량·최근 이력 초기화")
            reset.setToolTip("수량과 최근 검사 이력을 비웁니다 (검사 기록·이미지는 [기록]에 그대로 남음)")
            reset.triggered.connect(self.runner.reset_counts)
            head.addWidget(reset)
        layout.addLayout(head)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {theme.LINE};")
        layout.addWidget(line)
        # 전체 수량 박스 (12/15 시안: ■ 전체 수량 · 큰 숫자 · 양품률 · 비율 막대)
        total = QFrame()
        total.setObjectName("totalbox")
        total.setStyleSheet(f"QFrame#totalbox {{ background: {theme.BG}; border-radius: 8px; }}")
        tl = QVBoxLayout(total)
        tl.setContentsMargins(14, 10, 14, 12)
        tl.setSpacing(8)
        top = QHBoxLayout()
        name = QLabel(f'<span style="color:{theme.TEXT};">■</span>&nbsp;전체 수량')
        name.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; background: transparent;")
        self.total_value = label("0")
        self.total_value.setStyleSheet(
            f"color: {theme.TEXT}; font-size: 30px; font-weight: bold; background: transparent;"
        )
        self.rate = label("", "muted")
        self.rate.setStyleSheet(f"color: {theme.MUTED}; font-size: 13px; background: transparent;")
        top.addWidget(name, 0, Qt.AlignmentFlag.AlignBottom)
        top.addSpacing(6)
        top.addWidget(self.total_value, 0, Qt.AlignmentFlag.AlignBottom)
        top.addStretch(1)
        top.addWidget(self.rate, 0, Qt.AlignmentFlag.AlignBottom)
        tl.addLayout(top)
        self.ratio = RatioBar()
        tl.addWidget(self.ratio)
        layout.addWidget(total)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.stat = {
            "ok": StatBox("양품", theme.OK),
            "ng": StatBox("불량", theme.NG),
            "error": StatBox("ERROR", theme.WARN),
        }
        for i, box in enumerate(self.stat.values()):
            grid.addWidget(box, 0, i)
        layout.addLayout(grid)
        self.bypass_count = label("", "muted")
        self.bypass_count.setWordWrap(True)
        self.bypass_count.setStyleSheet(f"color: {theme.NG};")
        layout.addWidget(self.bypass_count)
        self._tick()
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._tick)
        self._clock_timer.start(1000)
        return frame

    def _tick(self) -> None:
        now = datetime.now()
        self.date_label.setText(f"{now:%Y-%m-%d} ({WEEKDAYS[now.weekday()]})")
        self.clock.setText(f"{now:%H:%M:%S}")

    def _result_card(self) -> QFrame:  # 12/15 시안: 결과 표 → 사진 아래 수치 줄 (남겨 둔 이름, 쓰지 않음)
        frame, _layout = card("")
        return frame

    def _recent_card(self) -> QFrame:
        frame, layout = card("")
        head = QHBoxLayout()
        head.addWidget(label("최근 검사", "title"), 1)
        more = QPushButton("전체 기록 →")
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.setStyleSheet(f"background: transparent; border: none; color: {theme.TEXT}; font-size: 13px;")
        more.clicked.connect(self.want_history)
        head.addWidget(more)
        layout.addLayout(head)
        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(["No.", "시각", CIRCLED[1], CIRCLED[2], "결과"])
        table.verticalHeader().hide()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setShowGrid(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(0, 56)
        table.setColumnWidth(1, 96)
        table.cellClicked.connect(self._pick)
        self.recent = table
        layout.addWidget(table, 1)
        return frame

    # ── 보이기 ──
    def _on_shot(self, shot: Shot) -> None:
        if shot.mode == "test":
            return
        # 12/15 사용자: 경고음은 정상 운전(REAL)과 바이패스(실제 판정 NG)에서. 테스트는 울리지 않음
        if shot.mode in ("plc", "bypass") and shot.judgment is Judgment.NG and self.alarm_switch.isChecked():
            alarm.play_ng(self.runner._settings_root())
        self.show_latest()

    def _alarm_toggled(self, on: bool) -> None:
        root = self.runner._settings_root()
        if root is not None:
            try:
                save_alarm(root, on)
            except DomainError, OSError:
                pass  # 저장 못 해도 지금은 적용
        if on:
            alarm.play_ng(root)  # 켤 때 한 번 들려줌 (소리 크기 확인)

    def _ng_toggled(self, on: bool) -> None:
        root = self.runner._settings_root()
        if root is not None:
            try:
                save_ng(root, on)
            except DomainError, OSError:
                pass  # 저장 못 해도 지금 화면에는 적용
        self._show_set(self.viewing or (self.runner.sets[-1] if self.runner.sets else None))

    def _area_toggled(self, on: bool) -> None:
        root = self.runner._settings_root()
        if root is not None:
            try:
                save_area(root, on)
            except DomainError, OSError:
                pass  # 저장 못 해도 지금 화면에는 적용 (다음 실행 때 예전 값)
        self._show_set(self.viewing or (self.runner.sets[-1] if self.runner.sets else None))

    def show_latest(self) -> None:
        self.viewing = None
        self.past_bar.hide()
        self.recent.clearSelection()
        self._show_set(self.runner.sets[-1] if self.runner.sets else None)

    def _pick(self, row: int, _col: int) -> None:
        sets = list(reversed(self.runner.sets))
        if not 0 <= row < len(sets):
            return
        chosen = sets[row]
        if row == 0:
            self.show_latest()
            return
        self.viewing = chosen
        self.past_text.setText(f"이전 기록 표시 중 · No. {chosen.number} · {chosen.at:%H:%M:%S}")
        self.past_bar.show()
        self._show_set(chosen)

    def _show_set(self, shown: ShotSet | None) -> None:
        latest_program = 0
        if shown is not None:
            done = [(s.at, n) for n, s in shown.shots.items() if s is not None]
            latest_program = max(done)[1] if done else 0
        for n, panel in self.panels.items():
            shot = shown.shots.get(n) if shown is not None else None
            panel.set_latest(self.viewing is None and n == latest_program)
            if shot is None:
                panel.clear("검사 대기" if shown is not None else "검사 기록 없음")
                continue
            image = shot.image
            if not self.ng_switch.isChecked() and shot.plain_image is not None:
                image = shot.plain_image  # NG 위치 표시 끔 → 원본
            if self.area_switch.isChecked() and shot.area_image is not None:
                image = shot.area_image  # 검사 영역은 OK·NG 라인을 모두 보여 줌
            panel.show_shot(
                shot_info(shot), shot.judgment, image, shot.no_image_reason, shot.summary, f"{shot.at:%H:%M:%S}"
            )

    def _refresh_sets(self) -> None:
        if not self.runner.sets and self.viewing is None:
            self._show_set(None)  # 초기화 뒤: 사진·결과 칸도 비움
        elif self.viewing is not None and self.viewing not in self.runner.sets:
            self.show_latest()
        counts = self.runner.shown_counts()
        self.total_value.setText(str(counts["sets"]))
        for key in ("ok", "ng", "error"):
            self.stat[key].value.setText(str(counts[key]))
        judged = counts["ok"] + counts["ng"] + counts["error"]
        self.rate.setText(f"양품률 {counts['ok'] / judged * 100:.1f} %" if judged else "")
        self.ratio.set_parts([(counts["ok"], theme.OK), (counts["ng"], theme.NG), (counts["error"], theme.WARN)])
        bypass = counts.get("bypass", 0)
        self.bypass_count.setText(
            f"바이패스 {bypass}세트 (수량 제외) · 실제 OK {counts.get('bypass_ok', 0)}"
            f" · NG {counts.get('bypass_ng', 0)} · ERROR {counts.get('bypass_error', 0)}"
            if bypass
            else ""
        )
        sets = list(reversed(self.runner.sets))
        self.recent.setRowCount(len(sets))
        for row, s in enumerate(sets):
            cells: list[tuple[str, str]] = [(str(s.number), theme.MUTED), (f"{s.at:%H:%M:%S}", theme.TEXT)]
            for n in PROGRAMS:
                shot = s.shots.get(n)
                if shot is None:
                    cells.append(("-", theme.MUTED))
                elif shot.image is None and shot.judgment is Judgment.ERROR:
                    cells.append(("no image", theme.MUTED))
                else:
                    short = judgment_text(shot.judgment)
                    cells.append((short, judgment_color(shot.judgment)))
            verdict = s.judgment
            text = "ERROR" if verdict == "검사 불가" else verdict
            text = f"{text}·BP" if s.bypass and verdict != "-" else text
            cells.append((text, theme.NG if s.bypass else judgment_color(verdict)))
            for col, (text, color) in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setForeground(QColor(color))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)  # 머리글과 같은 가운데
                if col >= 2:
                    item.setFont(theme.font(14, bold=True))
                self.recent.setItem(row, col, item)
        if self.viewing is None:
            self._show_set(self.runner.sets[-1] if self.runner.sets else None)
