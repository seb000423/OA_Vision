"""팝업 (12/14 사용자: 윈도우 기본 팝업 모양이 어색함 → 화면과 같은 어두운 카드, 가운데 정렬).

윈도우 제목줄(작은 아이콘 + 제목)은 쓰지 않는다. 카드 위쪽에 둥근 표시(🔒 · ! · ✓ · ?) → 제목 → 설명 → 입력 → 버튼,
모두 가운데. 카드 위쪽 끝에 브랜드 색 가는 선. 카드를 끌어서 옮길 수 있다. Esc = 취소.
확인·경고는 ask / notice (QMessageBox 대신). 시험에서는 이 모듈의 ask·notice를 바꿔 끼운다.
"""

from PySide6.QtCore import QByteArray, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QVBoxLayout, QWidget

from onevision.ui import theme
from onevision.ui.splash import LOGO_FILE

BADGES = {  # 종류 → (글자, theme 색 이름). 색은 쓸 때 읽음 (LIGHT 테마)
    "lock": ("🔒", "TEAL"),
    "warn": ("!", "WARN"),
    "error": ("!", "NG"),
    "info": ("✓", "OK"),
    "ok": ("✓", "OK"),
    "ask": ("?", "TEAL"),
}


class Badge(QWidget):
    """제목 위 둥근 표시."""

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.text, color_name = BADGES.get(kind, BADGES["ask"])
        self.color = str(getattr(theme, color_name))
        self.setFixedSize(56, 56)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = QColor(self.color)
        fill = QColor(self.color)
        fill.setAlpha(40)
        p.setBrush(fill)
        p.setPen(QPen(ring, 2))
        p.drawEllipse(QRectF(2, 2, 52, 52))
        p.setPen(ring)
        p.setFont(theme.font(20, bold=True))
        p.drawText(QRectF(0, 0, 56, 56), Qt.AlignmentFlag.AlignCenter, self.text)


class LogoMark(QWidget):
    """로그인 팝업 위 ONE VISION 로고."""

    def __init__(self, height: int = 34, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.renderer = QSvgRenderer(QByteArray(theme.logo_svg(LOGO_FILE)), self)
        size = self.renderer.defaultSize()
        self.setFixedSize(QSize(round(size.width() * height / max(size.height(), 1)), height))

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.renderer.render(p, QRectF(self.rect()))


class Popup(QDialog):
    """어두운 카드 팝업. body에 입력칸 등을 넣고, add_button으로 버튼을 단다."""

    def __init__(self, parent: QWidget | None, title: str, text: str = "", kind: str = "ask", width: int = 420) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setModal(True)
        self.setWindowTitle(title)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)  # 내용이 늘면 창도 같이 (로그인 비밀번호 칸)
        card = QFrame()
        card.setObjectName("popup")
        card.setFixedWidth(width)
        card.setStyleSheet(
            f"QFrame#popup {{ background: {theme.PANEL}; border: 1px solid {theme.LINE};"
            f" border-top: 3px solid {theme.TEAL}; border-radius: 10px; }}"
        )
        outer.addWidget(card)
        self.layout_ = QVBoxLayout(card)
        self.layout_.setContentsMargins(32, 26, 32, 24)
        self.layout_.setSpacing(10)
        badge_row = QHBoxLayout()
        badge_row.addStretch(1)
        badge_row.addWidget(LogoMark() if kind == "logo" else Badge(kind))
        badge_row.addStretch(1)
        self.layout_.addLayout(badge_row)
        head = QLabel(title)
        head.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.setWordWrap(True)
        head.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {theme.TEXT};")
        self.layout_.addWidget(head)
        self.head = head
        self.note = QLabel(text)
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {theme.MUTED};")
        self.note.setVisible(bool(text))
        self.layout_.addWidget(self.note)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        self.layout_.addLayout(self.body)
        self.layout_.addSpacing(8)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(10)
        self.layout_.addLayout(self.buttons)
        self._grab: QPoint | None = None

    def add_button(self, text: str, primary: bool = False, danger: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.setMinimumHeight(42)
        if primary:
            button.setObjectName("danger" if danger else "primary")
            button.setDefault(True)
        self.buttons.addWidget(button, 1)
        return button

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._grab = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._grab is not None:
            self.move(e.globalPosition().toPoint() - self._grab)

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._grab = None


def _ask(
    parent: QWidget | None, title: str, text: str, ok: str = "확인", cancel: str = "취소", danger: bool = False
) -> bool:
    dialog = Popup(parent, title, text, "warn" if danger else "ask")
    no = dialog.add_button(cancel)
    yes = dialog.add_button(ok, primary=True, danger=danger)
    no.clicked.connect(dialog.reject)
    yes.clicked.connect(dialog.accept)
    return dialog.exec() == QDialog.DialogCode.Accepted


def _notice(parent: QWidget | None, title: str, text: str, kind: str = "warn") -> None:
    """알림. 메인 창이 떠 있으면 오른쪽 위 카드 (12/15 사용자: 화면을 가리지 않고 3초 · 누르면 닫힘),
    메인 창이 아직 없을 때(시작·로그인 전)만 가운데 팝업."""
    window = parent.window() if parent is not None else None
    host = getattr(window, "toasts", None)
    if host is not None and window is not None and window.isVisible():
        host.show(kind, title, text)
        return
    dialog = Popup(parent, title, text, kind)
    dialog.add_button("확인", primary=True).clicked.connect(dialog.accept)
    dialog.exec()


# 시험에서 바꿔 끼울 수 있게 모듈 변수로 (호출은 popup.ask(...) · popup.notice(...))
ask = _ask
notice = _notice
