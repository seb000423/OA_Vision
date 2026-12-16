"""메인 창: 위 막대 (로고 · 메뉴 5개 · PLC/카메라 램프 · 프로그램 · 상태 배지 · 로그인).

상태 배지 (12/14 사용자): 누르면 모드를 고른다 (REAL · BYPASS · TEST). 바이패스 스위치는 배지로 합쳤다.
- 대기_REAL / 검사중_REAL (청록), 바이패스면 대기_BYPASS / 검사중_BYPASS (빨강), TEST mode (노랑).
- REAL로 돌아가기는 바로. BYPASS·TEST로 바꾸기는 관리자 비밀번호 → 확인 창에서 한 번 더 눌러야 바뀜 (두 단계).
로그인 (12/14): 켤 때 작업자/관리자. 오른쪽 끝에 지금 로그인 (누르면 관리자 로그인·로그아웃).
바이패스가 켜져 있으면 빨간 띠와 창 테두리. 테스트 모드면 노란 띠 + [테스트 끝내기].
"""

from PySide6.QtCore import QByteArray, QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent, QColor, QIcon, QPainter, QPaintEvent, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from onevision.application.program_list import ProgramEntry
from onevision.domain.event import EventKind
from onevision.ui import popup, theme
from onevision.ui.device_page import DevicePage
from onevision.ui.display import load_display
from onevision.ui.history_page import HistoryPage
from onevision.ui.line_editor import LineEditorPage
from onevision.ui.password import Guard
from onevision.ui.program_page import ProgramPage
from onevision.ui.run_page import RunPage
from onevision.ui.runner import PROGRAMS, Runner
from onevision.ui.settings_page import SettingsPage
from onevision.ui.splash import LOGO_FILE
from onevision.ui.test_page import TestPage
from onevision.ui.theme import label
from onevision.ui.title_bar import EdgeResizer, TitleBar
from onevision.ui.toast import CENTER, MessageButton, ToastHost
from onevision.ui.widgets import DropMenu, Lamp, ToggleSwitch

MENUS = ("운전", "검사 설정", "장치", "기록", "시스템 설정")
LINE_PAGE = 6  # 라인 편집 (검사 설정 메뉴 안)


class Logo(QWidget):
    def __init__(self, height: int = 30, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.renderer = QSvgRenderer(QByteArray(theme.logo_svg(LOGO_FILE)), self)
        size = self.renderer.defaultSize()
        self.setFixedSize(QSize(round(size.width() * height / max(size.height(), 1)), height))

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.renderer.render(p, QRectF(self.rect()))


class Banner(QFrame):
    def __init__(self, color: str, button: str = "") -> None:
        super().__init__()
        c = QColor(color)
        tint = f"rgba({c.red()}, {c.green()}, {c.blue()}, 40)"
        # 12/15 사용자: 글자 칸이 따로 박스처럼 보이고 잘림 → 선택자를 이 배너에만 (QLabel도 QFrame이라 같이 칠해졌음)
        self.setObjectName("banner")
        self.setStyleSheet(f"QFrame#banner {{ background: {tint}; border-bottom: 1px solid {color}; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 8, 16, 8)
        self.text = label("")
        self.text.setStyleSheet(
            f"color: {color}; font-weight: bold; font-size: 15px; border: none; background: transparent;"
        )
        self.text.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        row.addWidget(self.text, 1)
        self.button = QPushButton(button)
        self.button.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 2px solid {color}; color: {color};"
            " font-weight: bold; padding: 6px 30px; }"
        )
        self.button.setVisible(bool(button))
        row.addWidget(self.button)
        self.hide()


NAV_ICONS = (  # 12/15 시안: 메뉴 앞 선 아이콘 (24 격자)
    '<path d="M5 4l14 8-14 8z"/>',
    '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1'
    'M4.9 19.1L7 17M17 7l2.1-2.1"/>',
    '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3"/>',
    '<path d="M4 4h16v16H4z"/><path d="M4 9h16M9 9v11"/>',
    '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="15" cy="12" r="2"/>'
    '<circle cx="8" cy="18" r="2"/>',
)


def _icon_renderer(body: str, color: str) -> QSvgRenderer:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}"'
        f' stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    return QSvgRenderer(QByteArray(svg.encode("utf-8")))


class NavTab(QAbstractButton):
    """12/15 시안 메뉴 탭: 아이콘 + 글자, 고른 탭은 흰 글자 + 아래 파란 줄 (배경 칠 없음)."""

    def __init__(self, text: str, icon: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.icon_body = icon
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(120)
        self.setMaximumWidth(150)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(150, 64)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        color = theme.TEXT if on or self.underMouse() else theme.MUTED
        font = theme.font(15, bold=True)
        p.setFont(font)
        tw = p.fontMetrics().horizontalAdvance(self.text())
        icon = 17
        x = (self.width() - (icon + 8 + tw)) / 2
        cy = self.height() / 2
        _icon_renderer(self.icon_body, theme.TEAL if on else color).render(p, QRectF(x, cy - icon / 2, icon, icon))
        p.setPen(QColor(color))
        p.drawText(QRectF(x + icon + 8, 0, tw + 2, self.height()), Qt.AlignmentFlag.AlignVCenter, self.text())
        if on:
            p.fillRect(QRectF(0, self.height() - 2, self.width(), 2), QColor(theme.TEAL))


def _dot_icon(color: str) -> QIcon:
    pix = QPixmap(16, 16)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(1, 1, 14, 14))
    p.end()
    return QIcon(pix)


class NumBadge(QLabel):
    """적용 레시피 칸의 둥근 번호 (1 · 2)."""

    def __init__(self, n: int, parent: QWidget | None = None) -> None:
        super().__init__(str(n), parent)
        self.setFixedSize(20, 20)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            f"background: {theme.PANEL_2}; border-radius: 10px; color: {theme.TEXT};"
            " font-size: 12px; font-weight: bold;"
        )



class MainWindow(QMainWindow):
    theme_change = Signal(str)  # 테마를 바꾸면 __main__이 이 창을 새로 만들어 바꿔 끼움

    def __init__(self, runner: Runner, guard: Guard) -> None:
        super().__init__()
        self.runner, self.guard = runner, guard
        guard.parent_widget = self
        # 12/14 사용자: 윈도우 기본 제목줄 대신 아이콘 + 이름만 있는 제목줄
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowTitle(load_display(runner._settings_root()).window_title())
        self.title_bar = TitleBar(self, self.windowTitle())
        self.windowTitleChanged.connect(self.title_bar.set_name)
        self.resizer = EdgeResizer(self)
        central = QWidget()
        self.central = central
        central.setObjectName("central")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.title_bar)
        outer.addWidget(self._top_bar())
        self.bypass_banner = Banner(theme.NG)
        self.bypass_banner.text.setText(
            "BYPASS 중 · PLC에 항상 OK(1) 전송 · 검사·기록·이미지 저장은 정상 진행 · 수량 별도 집계"
        )
        self.test_banner = Banner(theme.WARN, "테스트 종료")
        self.test_banner.text.setText("TEST 중 · PLC 응답 없음 · 트리거 수신 시 테스트 종료 후 정상 검사")
        self.test_banner.button.clicked.connect(lambda: runner.stop_test("사용자 종료"))
        self.stop_banner = Banner(theme.NG, "운전 재개")
        self.stop_banner.text.setText("정지 중 · 트리거가 와도 검사하지 않고 PLC에 검사 불가(3) 응답")
        self.stop_banner.button.clicked.connect(lambda: runner.set_stopped(False))
        outer.addWidget(self.bypass_banner)
        outer.addWidget(self.test_banner)
        outer.addWidget(self.stop_banner)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.run_page = RunPage(runner, guard)
        self.program_page = ProgramPage(runner, guard)
        self.device_page = DevicePage(runner, guard)
        self.history_page = HistoryPage(runner)
        self.settings_page = SettingsPage(runner, guard)
        self.settings_page.theme_changed.connect(self.theme_change)
        self.test_page = TestPage(runner, guard)
        self.line_page = LineEditorPage(runner.registry, guard, runner.events)
        for page in (
            self.run_page,
            self.program_page,
            self.device_page,
            self.history_page,
            self.settings_page,
            self.test_page,
            self.line_page,
        ):
            self.stack.addWidget(page)
        self.run_page.want_history.connect(lambda: self.go(3))
        self.program_page.edit_requested.connect(self._open_lines)
        self.program_page.edit_entry.connect(self._open_entry)
        self.line_page.closed.connect(lambda: self.go(1))
        self.line_page.change_reference.connect(self._reference_from_editor)
        self.line_page.saved.connect(lambda _name: runner.reload_programs())
        runner.state_changed.connect(self.refresh)
        runner.cameras.connection_changed.connect(self.refresh)
        runner.test_stopped.connect(self._test_stopped)
        guard.changed.connect(self.refresh)
        guard.logged_out.connect(self._admin_features_off)
        guard._clock.timeout.connect(self.refresh)  # 1초마다 상단 표시
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self.resizer)
        self._was_test = False
        self.go(0)
        self.refresh()

    # ── 위 막대 ──
    def _top_bar(self) -> QFrame:
        """위 막대 = 12/15 시안 그대로.

        로고 | 아이콘 메뉴 (밑줄) | 적용 레시피 · ● PLC · ● 카메라 · 모드 알약 · 💬 · 사용자.
        """
        bar = QFrame()
        bar.setObjectName("bar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(28, 0, 28, 0)
        row.setSpacing(0)
        row.addWidget(Logo(26), 0, Qt.AlignmentFlag.AlignVCenter)
        row.addSpacing(40)
        self.menu = QButtonGroup(self)
        self.menu.setExclusive(True)
        row.addStretch(1)
        for i, name in enumerate(MENUS):
            b = NavTab(name, NAV_ICONS[i])
            b.clicked.connect(lambda _c=False, i=i: self.go(i))
            self.menu.addButton(b, i)
            row.addWidget(b)
        row.addStretch(1)
        row.addSpacing(40)
        right = QHBoxLayout()
        right.setSpacing(18)
        recipes = QFrame()
        recipes.setObjectName("rcp")
        recipes.setFixedHeight(36)
        rrow = QHBoxLayout(recipes)
        rrow.setContentsMargins(12, 4, 6, 4)
        rrow.setSpacing(8)
        rrow.addWidget(label("적용 레시피", "small"))
        self.recipe_chips: dict[int, QLabel] = {}
        for n in PROGRAMS:
            item = QFrame()
            item.setObjectName("rcpitem")
            irow = QHBoxLayout(item)
            irow.setContentsMargins(4, 2, 10, 2)
            irow.setSpacing(6)
            irow.addWidget(NumBadge(n))
            chip = QLabel("")
            chip.setTextFormat(Qt.TextFormat.RichText)
            chip.setStyleSheet(f"color: {theme.TEXT}; font-size: 13px; background: transparent;")
            irow.addWidget(chip)
            self.recipe_chips[n] = chip
            rrow.addWidget(item)
        right.addWidget(recipes)
        self.plc_lamp = Lamp("PLC")
        self.camera_lamp = Lamp("카메라")
        self.program_text = label("", "muted")
        right.addWidget(self.plc_lamp)
        right.addWidget(self.camera_lamp)
        # 모드 알약 (시안): ● REAL · 운전 중 + 스위치. 글자 누르면 모드 고르기, 스위치 = 켜고 끔 (비밀번호·확인 없음)
        pill = QFrame()
        pill.setObjectName("pill")
        pill.setFixedHeight(34)
        prow = QHBoxLayout(pill)
        prow.setContentsMargins(6, 0, 8, 0)
        prow.setSpacing(6)
        self.state_badge = QPushButton("REAL · 운전 중")
        self.state_badge.setObjectName("pilltext")
        self.state_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.state_badge.setToolTip("클릭: 모드 고르기 (REAL · BYPASS · TEST)")
        self.state_badge.clicked.connect(self._mode_menu)
        prow.addWidget(self.state_badge)
        self.run_switch = ToggleSwitch(on_color=theme.OK)
        self.run_switch.setFixedSize(34, 20)
        self.run_switch.clicked.connect(self._run_toggled)
        prow.addWidget(self.run_switch)
        right.addWidget(pill)
        # 12/15 사용자: 알림은 오른쪽 위 작은 카드 (3초 · 누르면 닫힘), 지난 알림은 말풍선 버튼으로 펼쳐 봄
        self.toasts = ToastHost(self, CENTER)
        message = MessageButton(CENTER)
        message.plain = True
        right.addWidget(message)
        self.user_button = QPushButton("작업자 ▾")
        self.user_button.setObjectName("user")
        self.user_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.user_button.clicked.connect(self._user_menu)
        right.addWidget(self.user_button)
        row.addLayout(right)
        bar.setFixedHeight(64)
        return bar

    def go(self, index: int) -> None:
        if self.stack.currentIndex() == LINE_PAGE and index != LINE_PAGE and not self.line_page.confirm_discard():
            index = LINE_PAGE  # 저장 안 한 라인 수정을 버리지 않음
        if self.runner.test_active and index == 2:
            index = 5  # 테스트 중에는 장치 메뉴 = 테스트 화면
        if index != self.stack.currentIndex():
            self.guard.close()  # 화면을 떠나면 풀어 둔 버튼은 다시 잠김
        self.stack.setCurrentIndex(index)
        button = self.menu.button({5: 2, LINE_PAGE: 1}.get(index, index))
        if button is not None:
            button.setChecked(True)
        if index == 3:
            self.history_page.search()

    def _open_entry(self, entry: ProgramEntry) -> None:
        """레시피 탭: 번호 없는 레시피도 라인 편집 (번호가 있으면 ①/② 표시)."""
        number = entry.recipe.program_no if entry.recipe is not None else ""
        root = self.runner.data_root
        if root is not None and self.line_page.open(int(number) if number.isdigit() else 0, entry, root):
            self.go(LINE_PAGE)

    def _reference_from_editor(self, entry: ProgramEntry) -> None:
        """레시피 편집 화면 [기준 이미지 바꾸기] → 검사 설정 메뉴의 기준 이미지 탭 (그 레시피 대상)."""
        self.go(1)
        self.program_page._reference_for(entry)

    def _open_lines(self, number: int) -> None:
        entry = self.runner.programs.get(number)
        root = self.runner.data_root
        if entry is not None and root is not None and self.line_page.open(number, entry, root):
            self.go(LINE_PAGE)

    # ── 모드 (상태 배지) ──
    def _mode_menu(self) -> None:
        r = self.runner
        current = "test" if r.test_active else "bypass" if r.bypass else "real"
        menu = DropMenu(self)
        menu.add_row("real", "REAL", "정상 운전", checked=current == "real")
        menu.add_row("bypass", "BYPASS", "PLC에 항상 OK 전송 · 검사·기록 유지", lock=True, checked=current == "bypass")
        menu.add_row("test", "TEST", "라이브·단일 검사 · PLC 응답 없음", lock=True, checked=current == "test")
        chosen = menu.pop(self.state_badge)
        if chosen is not None and chosen != current:
            self.set_mode(chosen)

    def _run_toggled(self) -> None:
        """스위치 = 고른 모드(REAL·BYPASS·TEST)를 켜고 끔 (12/14 사용자). 켜기·끄기 모두 바로."""
        want_run = self.run_switch.isChecked()
        self.run_switch.setChecked(not self.runner.stopped)  # 확인 전에는 그대로 (취소하면 안 바뀜)
        if want_run:
            self.runner.set_stopped(False)
        else:
            self.set_mode("stop")
        self.refresh()

    def set_mode(self, mode: str) -> None:
        """모드 고르기. real = 비밀번호 없이, bypass·test = 비밀번호 → 한 번 더 확인 → 바꿈.
        stop = 스위치 끄기 (비밀번호·확인 없이 바로). 모드를 바꿔도 켜짐·꺼짐(스위치)은 그대로."""
        r = self.runner
        if mode == "real":
            r.stop_test("REAL 전환")
            r.set_bypass(False)
            return
        if mode == "stop":  # 12/14 사용자: 비밀번호·확인 창 없이 바로 멈춤
            r.stop_test("정지")
            r.set_stopped(True)
            return
        name = {"bypass": "바이패스", "test": "테스트 모드"}[mode]
        if not self.guard.ask(f"mode_{mode}", f"{name} 전환"):
            return
        sure = popup.ask(self, f"{name} 전환", f"{name}(으)로 전환합니다.", f"{name} 전환", danger=mode != "test")
        self.guard.close()
        if not sure:
            return
        if mode == "bypass":
            r.stop_test("BYPASS 전환")
            r.set_bypass(True)
        else:
            r.set_bypass(False)
            r.start_test()

    def _admin_features_off(self) -> None:
        """관리자 → 작업자 (12/15 사용자 변경): 관리자가 켜 둔 기능·설정은 그대로 둔다.
        작업자가 건드리지 말라고 관리자가 맞춰 둔 것이라, 사용자만 바뀌었다고 틀어지면 안 됨.
        (12/14에는 모두 껐음 → 바뀜.) 저장 안 한 레시피 편집만 닫는다 (작업자는 편집 권한 없음)."""
        r = self.runner
        kept = [
            name
            for on, name in (
                (r.test_active, "테스트 모드"),
                (r.bypass, "BYPASS"),
                (r.sim is not None, "PLC 시뮬레이터"),
                (bool(r.photo_paths), "이미지 테스트"),
            )
            if on
        ]
        if self.stack.currentIndex() == LINE_PAGE:
            self.line_page.leave_unsaved()
            self.go(1)
        if kept:
            r.events.add(EventKind.OPERATION, "운전", "작업자 전환 · 켜 둔 기능 유지", detail=", ".join(kept))
        self.refresh()

    # ── 로그인 ──
    def _user_menu(self) -> None:
        if not self.guard.admin:
            self.guard.login_admin()
            return
        menu = DropMenu(self)
        menu.add_row("logout", "로그아웃", "작업자로 전환 · 켜 둔 기능·설정은 그대로")
        if menu.pop(self.user_button) == "logout":
            self.guard.logout()

    def _test_stopped(self, reason: str) -> None:
        if self.stack.currentIndex() == 5:
            self.go(0 if "PLC" in reason else 2)

    # ── 보이기 ──
    def refresh(self) -> None:
        r = self.runner
        self.plc_lamp.set_on(r.plc_connected)
        cam = r.cameras
        self.camera_lamp.set_on(cam.camera is not None or bool(r.photo_paths), warn=cam.lost is not None)
        self.camera_lamp.text.setText("카메라" if not r.photo_paths or cam.camera is not None else "이미지 테스트")
        program = r.link.program if r.link is not None and r.link.program is not None else None
        if program is None and r.session is not None:
            number = r.session.recipe_file.program_no
            program = int(number) if number.isdigit() else None
        self.program_text.setText(f"프로그램 {program}" if program is not None else "프로그램 -")
        for n, chip in self.recipe_chips.items():
            entry = r.programs.get(n)
            name = entry.recipe_id if entry is not None else "없음"
            rev = f' <b style="color:{theme.TEAL};">r{entry.revision}</b>' if entry is not None else ""
            text = f"{name}{rev}"
            if chip.text() != text:
                chip.setText(text)
        # 상태 배지 (모드) + 스위치 (켜짐·꺼짐)
        mode = "TEST" if r.test_active else "BYPASS" if r.bypass else "REAL"
        if r.stopped:
            word, dot = "정지", theme.MUTED
        else:
            word = "검사 중" if r.inspecting else "운전 중"
            dot = theme.WARN if r.test_active else theme.NG if r.bypass else theme.OK
        self.state_badge.setText(f"{mode} · {word}")
        theme.restyle(
            self.state_badge,
            "QPushButton#pilltext { background: transparent; border: none; padding: 0 2px 0 8px;"
            f" color: {theme.TEXT}; font-weight: bold; font-size: 13px; }}",
        )
        if self.state_badge.property("dot") != dot:
            self.state_badge.setProperty("dot", dot)
            self.state_badge.setIcon(_dot_icon(dot))
            self.state_badge.setIconSize(QSize(7, 7))
        self.run_switch.setChecked(not r.stopped)
        self.run_switch.setToolTip(
            f"켜기: {mode} 시작" if r.stopped else f"끄기: {mode} 멈춤 (트리거에 검사 불가 3 응답)"
        )
        g = self.guard
        if g.admin:
            unlocked = " · 🔓" if g.open_key is not None else ""
            self.user_button.setText(f"관리자{unlocked} ▾")
        else:
            self.user_button.setText("작업자 ▾")
        self.bypass_banner.setVisible(r.bypass)
        border = f"2px solid {theme.NG}" if r.bypass else "none"
        theme.restyle(self.central, f"QWidget#central {{ border: {border}; }}")
        # 테스트 모드
        self.test_banner.setVisible(r.test_active)
        self.stop_banner.setVisible(r.stopped)
        if r.test_active and not self._was_test:
            self.test_page.begin()
            self.go(5)
        self._was_test = r.test_active

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self.title_bar.sync()
        super().changeEvent(event)

    def dispose(self) -> None:
        """테마를 바꿔 새 창으로 갈 때 옛 창 정리 (닫기·종료 처리 없이 신호만 끊고 지움)."""
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self.resizer)
        self.hide()
        self.deleteLater()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.runner.link is not None:
            answer = popup.ask(
                self,
                "ONE VISION 종료",
                "종료하면 PLC 하트비트가 끊겨 5초 후 PLC 알람이 발생합니다.\n종료할까요?",
                "종료",
                danger=True,
            )
            if not answer:
                event.ignore()
                return
        self.runner.shutdown()
        event.accept()
