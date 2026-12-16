"""창 제목줄 (12/14 사용자: 윈도우 기본 제목줄이 옛날 프로그램 같음 → 아이콘 + 이름만).

창 테두리를 없애고 (FramelessWindowHint) 이 줄을 위에 둔다.
- 끌어서 창 옮기기, 두 번 누르면 최대화/복원 (윈도우 기능 startSystemMove 사용).
- 오른쪽 최소화 · 최대화 · 닫기 (닫기는 빨강).
- 최대화가 아닐 때 창 가장자리 6 px을 끌면 크기 조절 (EdgeResizer, 앱 이벤트 필터).
"""

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QWidget

from onevision.ui import theme

HEIGHT = 34
EDGE = 6


class WindowButton(QAbstractButton):
    """선으로 그린 창 버튼 (min · max · close)."""

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.maximized = False
        self.setFixedSize(46, HEIGHT)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip({"min": "최소화", "max": "최대화", "close": "닫기"}[kind])

    def enterEvent(self, event: QEvent) -> None:
        self.update()
        super().enterEvent(event)  # type: ignore[arg-type]

    def leaveEvent(self, event: QEvent) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self.underMouse()
        if hover:
            p.fillRect(self.rect(), theme.color("#c42b1c" if self.kind == "close" else theme.LINE))
        pen = QPen(theme.color("#ffffff" if hover and self.kind == "close" else theme.TEXT))
        pen.setWidthF(1.1)
        p.setPen(pen)
        c = QPointF(self.width() / 2, self.height() / 2)
        s = 5.0
        if self.kind == "min":
            p.drawLine(QPointF(c.x() - s, c.y()), QPointF(c.x() + s, c.y()))
        elif self.kind == "close":
            p.drawLine(QPointF(c.x() - s, c.y() - s), QPointF(c.x() + s, c.y() + s))
            p.drawLine(QPointF(c.x() - s, c.y() + s), QPointF(c.x() + s, c.y() - s))
        elif self.maximized:  # 복원: 겹친 네모 두 개
            p.drawRect(QRectF(c.x() - s, c.y() - s + 2, 2 * s - 2, 2 * s - 2))
            p.drawLine(QPointF(c.x() - s + 2, c.y() - s), QPointF(c.x() + s, c.y() - s))
            p.drawLine(QPointF(c.x() + s, c.y() - s), QPointF(c.x() + s, c.y() + s - 2))
        else:
            p.drawRect(QRectF(c.x() - s, c.y() - s, 2 * s, 2 * s))


class TitleBar(QFrame):
    def __init__(self, window: QWidget, name: str) -> None:
        super().__init__(window)
        self.win = window
        self.setObjectName("titlebar")
        self.setFixedHeight(HEIGHT)
        self.setStyleSheet(
            f"QFrame#titlebar {{ background: {theme.BAR}; border-bottom: none; }}"
            f" QLabel {{ background: transparent; border: none; color: {theme.TEXT}; }}"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 0, 0, 0)
        row.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(QApplication.windowIcon().pixmap(18, 18))
        row.addWidget(icon)
        self.name = QLabel(name)
        self.name.setFont(theme.font(10, True))
        row.addWidget(self.name)
        row.addStretch(1)
        self.min_button = WindowButton("min")
        self.max_button = WindowButton("max")
        self.close_button = WindowButton("close")
        self.min_button.clicked.connect(window.showMinimized)
        self.max_button.clicked.connect(self.toggle_max)
        self.close_button.clicked.connect(window.close)
        for b in (self.min_button, self.max_button, self.close_button):
            row.addWidget(b)

    def set_name(self, name: str) -> None:
        self.name.setText(name)

    def toggle_max(self) -> None:
        if self.win.isMaximized():
            self.win.showNormal()
        else:
            self.win.showMaximized()

    def sync(self) -> None:
        """창 상태가 바뀌면 최대화 버튼 모양 맞춤."""
        self.max_button.maximized = self.win.isMaximized()
        self.max_button.setToolTip("이전 크기로" if self.max_button.maximized else "최대화")
        self.max_button.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.win.windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_max()
            event.accept()


class EdgeResizer(QObject):
    """테두리 없는 창의 가장자리 크기 조절. 앱 전체 이벤트를 보고 창 가장자리 EDGE px 안이면 처리."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.win = window
        self.cursor_set = False

    def _edges(self, global_pos: QPoint) -> Qt.Edge:
        edges = Qt.Edge(0)
        if self.win.isMaximized() or self.win.isFullScreen():
            return edges
        pos = self.win.mapFromGlobal(global_pos)
        w, h = self.win.width(), self.win.height()
        if not (-1 <= pos.x() <= w and -1 <= pos.y() <= h):
            return edges
        if pos.x() < EDGE:
            edges |= Qt.Edge.LeftEdge
        if pos.x() >= w - EDGE:
            edges |= Qt.Edge.RightEdge
        if pos.y() < EDGE:
            edges |= Qt.Edge.TopEdge
        if pos.y() >= h - EDGE:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor(edges: Qt.Edge) -> Qt.CursorShape:
        left_top = Qt.Edge.LeftEdge | Qt.Edge.TopEdge
        right_bottom = Qt.Edge.RightEdge | Qt.Edge.BottomEdge
        right_top = Qt.Edge.RightEdge | Qt.Edge.TopEdge
        left_bottom = Qt.Edge.LeftEdge | Qt.Edge.BottomEdge
        if edges in (left_top, right_bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if edges in (right_top, left_bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge):
            return Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.SizeVerCursor

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind not in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress) or not isinstance(event, QMouseEvent):
            return False
        if not isinstance(watched, QWidget) or watched.window() is not self.win:
            return False
        edges = self._edges(event.globalPosition().toPoint())
        if kind == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
            if edges != Qt.Edge(0):
                if self.cursor_set:
                    QApplication.changeOverrideCursor(self._cursor(edges))
                else:
                    QApplication.setOverrideCursor(self._cursor(edges))
                    self.cursor_set = True
            elif self.cursor_set:
                QApplication.restoreOverrideCursor()
                self.cursor_set = False
            return False
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton and edges != Qt.Edge(0):
            handle = self.win.windowHandle()
            if handle is not None and handle.startSystemResize(edges):
                return True
        return False
