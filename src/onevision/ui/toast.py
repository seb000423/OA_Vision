"""알림 카드 + 메시지 기록 (12/15 사용자).

- 화면을 가리는 팝업 대신, 메인 창 오른쪽 위(메뉴 바 밑)에 작은 카드로 띄운다.
- 카드는 3초 뒤 저절로 사라지고, 카드 아무 곳이나 누르면 바로 사라진다 (✕를 누르지 않아도 됨).
- 띄운 알림은 모두 메시지 기록에 남는다. 위쪽 바의 말풍선 버튼을 누르면 기록이 펼쳐진다 (안 읽은 개수 표시).
- 왼쪽 색 띠로 종류를 나눈다: 빨강 = 오류, 노랑 = 확인 필요, 초록·청록 = 완료·안내.
"""

from dataclasses import dataclass
from datetime import datetime

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from onevision.ui import theme

SHOW_MS = 3000  # 12/15 사용자: 3초 뒤 저절로 사라짐
MAX_ON_SCREEN = 4  # 한 번에 보이는 카드 수 (넘으면 오래된 것부터 닫음)
KEEP = 200  # 메시지 기록에 남기는 개수
TOP = 112  # 메인 창 위에서 이만큼 내려온 곳 (제목줄 + 메뉴 바 밑)
MARKS = {"error": "!", "warn": "!", "info": "✓", "ok": "✓"}


def kind_color(kind: str) -> str:
    return {"error": theme.NG, "warn": theme.WARN, "ok": theme.OK, "info": theme.TEAL}.get(kind, theme.WARN)


@dataclass(frozen=True)
class Message:
    at: datetime
    kind: str
    title: str
    text: str


class MessageCenter(QObject):
    """이번 실행에서 띄운 알림 기록 (프로그램을 끄면 비워짐 · 시스템 로그는 따로)."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.items: list[Message] = []
        self.unread = 0

    def add(self, kind: str, title: str, text: str) -> Message:
        message = Message(datetime.now(), kind, title, text)
        self.items.append(message)
        del self.items[:-KEEP]
        self.unread += 1
        self.changed.emit()
        return message

    def mark_read(self) -> None:
        if self.unread:
            self.unread = 0
            self.changed.emit()

    def clear(self) -> None:
        self.items.clear()
        self.unread = 0
        self.changed.emit()


CENTER = MessageCenter()  # 프로그램 하나에 기록 하나 (테마를 바꿔 창을 새로 만들어도 기록은 남음)


class Mark(QWidget):
    """카드 왼쪽 둥근 표시 (! · ✓)."""

    def __init__(self, kind: str, size: int = 22, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(size, size)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(kind_color(self.kind)))
        p.drawEllipse(QRectF(0, 0, self.width(), self.height()))
        p.setPen(QColor(theme.BAR))
        p.setFont(theme.font(int(self.height() * 0.62), bold=True))
        p.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, MARKS.get(self.kind, "!"))


class Toast(QFrame):
    """알림 카드 하나. 누르면 닫힘, 3초 뒤 저절로 닫힘."""

    closed = Signal(object)

    def __init__(self, parent: QWidget, message: Message) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("누르면 닫힘")
        color = kind_color(message.kind)
        self.setStyleSheet(
            f"QFrame#toast {{ background: {theme.PANEL_2}; border: 1px solid {theme.LINE};"
            f" border-left: 4px solid {color}; border-radius: 6px; }}"
            " QLabel { background: transparent; border: none; }"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 8, 10)
        row.setSpacing(10)
        row.addWidget(Mark(message.kind), 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        title = QLabel(message.title)
        title.setStyleSheet(f"color: {theme.TEXT}; font-weight: bold; font-size: 14px;")
        col.addWidget(title)
        if message.text:
            body = QLabel(message.text)
            body.setWordWrap(True)
            body.setStyleSheet(f"color: {theme.MUTED}; font-size: 13px;")
            col.addWidget(body)
        row.addLayout(col, 1)
        x = QPushButton("✕")
        x.setFixedSize(24, 24)
        x.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; color: {theme.MUTED}; font-size: 13px; }}"
        )
        x.clicked.connect(self.dismiss)
        row.addWidget(x, 0, Qt.AlignmentFlag.AlignTop)
        self.setFixedWidth(380)
        self.adjustSize()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._timer.start(SHOW_MS)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.dismiss()

    def dismiss(self) -> None:
        if self.isVisible():
            self.hide()
            self.closed.emit(self)
            self.deleteLater()


class ToastHost(QObject):
    """메인 창 위에 카드를 쌓아 띄움 (창 크기가 바뀌면 다시 놓음)."""

    def __init__(self, window: QWidget, center: MessageCenter) -> None:
        super().__init__(window)
        self.window, self.center = window, center
        self.cards: list[Toast] = []
        window.installEventFilter(self)

    def show(self, kind: str, title: str, text: str) -> None:
        message = self.center.add(kind, title, text)
        card = Toast(self.window, message)
        card.closed.connect(self._closed)
        self.cards.append(card)
        while len(self.cards) > MAX_ON_SCREEN:
            self.cards[0].dismiss()
        card.show()
        card.raise_()
        self._place()

    def _closed(self, card: Toast) -> None:
        if card in self.cards:
            self.cards.remove(card)
        self._place()

    def _place(self) -> None:
        y = TOP
        for card in reversed(self.cards):  # 새 카드가 맨 위
            card.move(self.window.width() - card.width() - 20, y)
            card.raise_()
            y += card.height() + 8

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.window and event.type() == QEvent.Type.Resize:
            self._place()
        return False


def bubble_icon_path(r: QRectF) -> QPainterPath:
    """말풍선 모양 (둥근 사각형 + 왼쪽 아래 꼬리)."""
    path = QPainterPath()
    body = QRectF(r.left(), r.top(), r.width(), r.height() * 0.74)
    path.addRoundedRect(body, r.width() * 0.2, r.width() * 0.2)
    tail = QPainterPath(QPointF(r.left() + r.width() * 0.22, body.bottom() - 1))
    tail.lineTo(QPointF(r.left() + r.width() * 0.16, r.bottom()))
    tail.lineTo(QPointF(r.left() + r.width() * 0.46, body.bottom() - 1))
    tail.closeSubpath()
    return path.united(tail)


class MessageButton(QAbstractButton):
    """위쪽 바의 말풍선 버튼 + 안 읽은 개수. 누르면 메시지 기록이 펼쳐짐."""

    def __init__(self, center: MessageCenter, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.center = center
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("메시지 기록")
        self.setFixedSize(44, 40)
        center.changed.connect(self.update)
        self.panel: MessageLog | None = None
        self.plain = False  # 12/15 시안: 위 막대에서는 테두리 없이 아이콘만
        self.clicked.connect(self._toggle)

    def sizeHint(self) -> QSize:
        return QSize(44, 40)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if not self.plain or self.underMouse():
            p.setPen(QPen(QColor(theme.LINE), 1) if not self.plain else Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.PANEL_2 if self.underMouse() else theme.PANEL))
            p.drawRoundedRect(frame, 6, 6)
        icon = QRectF(self.width() / 2 - 10, self.height() / 2 - 9, 20, 18)
        p.setPen(QPen(QColor(theme.TEXT), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(bubble_icon_path(icon))
        for k in range(3):  # 말풍선 안 점 세 개
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.TEXT))
            p.drawEllipse(QPointF(icon.left() + 5.5 + k * 4.5, icon.top() + 6.5), 1.2, 1.2)
        n = self.center.unread
        if n:
            text = str(n) if n < 100 else "99+"
            p.setFont(theme.font(10, bold=True))
            w = max(16.0, p.fontMetrics().horizontalAdvance(text) + 8.0)
            dot = QRectF(self.width() - w - 2, 2, w, 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.NG))
            p.drawRoundedRect(dot, 8, 8)
            p.setPen(QColor("white"))
            p.drawText(dot, Qt.AlignmentFlag.AlignCenter, text)

    def _toggle(self) -> None:
        if self.panel is not None and self.panel.isVisible():
            self.panel.close()
            return
        self.panel = MessageLog(self.center, self.window())
        self.panel.open_under(self)
        self.center.mark_read()


class MessageLog(QFrame):
    """메시지 기록 (대화창처럼 시간 순, 새 메시지가 아래). 바깥을 누르면 닫힘."""

    def __init__(self, center: MessageCenter, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.center = center
        self.setObjectName("msglog")
        self.setStyleSheet(
            f"QFrame#msglog {{ background: {theme.PANEL}; border: 1px solid {theme.LINE}; border-radius: 8px; }}"
            " QLabel { background: transparent; }"
        )
        self.setFixedSize(420, 480)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel("메시지 기록")
        title.setStyleSheet(f"color: {theme.TEXT}; font-size: 15px; font-weight: bold;")
        head.addWidget(title, 1)
        clear = QPushButton("지우기")
        clear.clicked.connect(self._clear)
        head.addWidget(clear)
        root.addLayout(head)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        root.addWidget(self.area, 1)
        self._fill()

    def _fill(self) -> None:
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 6, 0)
        col.setSpacing(8)
        col.addStretch(1)
        if not self.center.items:
            empty = QLabel("메시지 없음")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {theme.MUTED};")
            col.addWidget(empty)
            col.addStretch(1)
        for m in self.center.items:
            col.addWidget(self._bubble(m))
        self.area.setWidget(inner)
        QTimer.singleShot(0, lambda: self.area.verticalScrollBar().setValue(self.area.verticalScrollBar().maximum()))

    @staticmethod
    def _bubble(m: Message) -> QFrame:
        box = QFrame()
        box.setObjectName("bubble")
        box.setStyleSheet(
            f"QFrame#bubble {{ background: {theme.PANEL_2}; border: none; border-left: 3px solid {kind_color(m.kind)};"
            " border-radius: 6px; }"
        )
        row = QVBoxLayout(box)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(2)
        head = QLabel(f"<b>{m.title}</b> &nbsp;<span style='color:{theme.FAINT}'>{m.at:%H:%M:%S}</span>")
        head.setStyleSheet(f"color: {theme.TEXT}; font-size: 13px;")
        row.addWidget(head)
        if m.text:
            body = QLabel(m.text)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px;")
            row.addWidget(body)
        return box

    def _clear(self) -> None:
        self.center.clear()
        self._fill()

    def open_under(self, button: QWidget) -> None:
        corner = button.mapToGlobal(button.rect().bottomRight())
        self.move(corner.x() - self.width(), corner.y() + 6)
        self.show()
