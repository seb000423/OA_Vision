"""사진 크게 보기 (12/15 사용자: 운전 화면 사진을 누르면 팝업, 휠로 확대·축소, 처음 크기보다 작게는 안 됨).

처음 크기 = 창에 꽉 맞춘 크기. 휠 = 마우스 자리를 중심으로 확대·축소 (맞춘 크기 ~ 화소 1개가 12배).
확대한 뒤에는 끌어서 옮기고, 두 번 누르면 맞춘 크기로 돌아간다. Esc 또는 ✕ = 닫기.
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPixmap, QResizeEvent, QWheelEvent
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from onevision.domain.status import Judgment
from onevision.ui import theme
from onevision.ui.theme import label
from onevision.ui.widgets import HelpButton

MAX_PIXEL = 12.0  # 사진 화소 1개가 화면에서 최대 몇 화소까지 커지나
STEP = 1.25  # 휠 한 칸에 몇 배


class ZoomView(QWidget):
    """맞춘 크기 아래로는 줄지 않는 확대 보기."""

    def __init__(self, pixmap: QPixmap, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pixmap = pixmap
        self.zoom = 1.0  # 맞춘 크기 대비 배율 (1 = 처음 크기)
        self.center = QPointF(pixmap.width() / 2, pixmap.height() / 2)  # 화면 가운데에 오는 사진 좌표
        self._drag: QPointF | None = None
        self.on_zoom: list[object] = []
        self.setMouseTracking(True)
        self.setMinimumSize(320, 240)

    # ── 좌표 ──
    def fit_scale(self) -> float:
        w, h = max(self.pixmap.width(), 1), max(self.pixmap.height(), 1)
        return min(self.width() / w, self.height() / h)

    def scale(self) -> float:
        return self.fit_scale() * self.zoom

    def max_zoom(self) -> float:
        return max(MAX_PIXEL / max(self.fit_scale(), 1e-6), 1.0)

    def to_image(self, at: QPointF) -> QPointF:
        s = self.scale()
        dx, dy = (at.x() - self.width() / 2) / s, (at.y() - self.height() / 2) / s
        return QPointF(self.center.x() + dx, self.center.y() + dy)

    def _clamp(self) -> None:
        """사진이 화면보다 작은 쪽은 가운데, 큰 쪽은 가장자리 밖이 보이지 않게."""
        s = self.scale()
        half_w, half_h = self.width() / 2 / s, self.height() / 2 / s
        w, h = self.pixmap.width(), self.pixmap.height()
        x = w / 2 if 2 * half_w >= w else min(max(self.center.x(), half_w), w - half_w)
        y = h / 2 if 2 * half_h >= h else min(max(self.center.y(), half_h), h - half_h)
        self.center = QPointF(x, y)

    def set_zoom(self, zoom: float, anchor: QPointF | None = None) -> None:
        zoom = min(max(zoom, 1.0), self.max_zoom())
        at = anchor if anchor is not None else QPointF(self.width() / 2, self.height() / 2)
        fixed = self.to_image(at)  # 마우스 아래 사진 점은 그 자리에 그대로
        self.zoom = zoom
        s = self.scale()
        self.center = QPointF(fixed.x() - (at.x() - self.width() / 2) / s, fixed.y() - (at.y() - self.height() / 2) / s)
        self._clamp()
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.zoom > 1.0 else Qt.CursorShape.ArrowCursor)
        for call in self.on_zoom:
            if callable(call):
                call(self.zoom)
        self.update()

    def reset(self) -> None:
        self.center = QPointF(self.pixmap.width() / 2, self.pixmap.height() / 2)
        self.set_zoom(1.0)

    # ── 이벤트 ──
    def wheelEvent(self, event: QWheelEvent) -> None:
        steps = event.angleDelta().y() / 120.0
        if steps:
            self.set_zoom(self.zoom * STEP**steps, event.position())
        event.accept()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() is Qt.MouseButton.LeftButton and self.zoom > 1.0:
            self._drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag is not None:
            s = self.scale()
            d = event.position() - self._drag
            self._drag = event.position()
            self.center = QPointF(self.center.x() - d.x() / s, self.center.y() - d.y() / s)
            self._clamp()
            self.update()

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:
        self._drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.zoom > 1.0 else Qt.CursorShape.ArrowCursor)

    def mouseDoubleClickEvent(self, _event: QMouseEvent) -> None:
        self.reset()

    def resizeEvent(self, _event: QResizeEvent) -> None:
        self.zoom = min(self.zoom, self.max_zoom())
        self._clamp()

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.IMAGE_BG))
        s = self.scale()
        # 크게 키우면 화소가 보이게 (흐리게 번지지 않음), 맞춘 크기 근처는 부드럽게
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, s < 2.0)
        x = self.width() / 2 - self.center.x() * s
        y = self.height() / 2 - self.center.y() * s
        target = QRectF(x, y, self.pixmap.width() * s, self.pixmap.height() * s)
        p.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))


class ImageZoomDialog(QDialog):
    """사진 크게 보기 팝업: 위 줄 (번호 · 정보 · 판정 · 배율 · 맞춤 · ✕) + 확대 보기."""

    def __init__(
        self, parent: QWidget | None, pixmap: QPixmap, number: int, info: str, judgment: Judgment | None
    ) -> None:
        super().__init__(parent)
        from onevision.ui.widgets import CircleNumber, JudgmentTag  # widgets가 이 모듈을 부름 (순환 막기)

        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.setWindowTitle("사진 크게 보기")
        frame = QFrame(self)
        frame.setObjectName("zoomcard")
        frame.setStyleSheet(
            f"QFrame#zoomcard {{ background: {theme.PANEL}; border: 1px solid {theme.LINE};"
            f" border-top: 3px solid {theme.TEAL}; }}"
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 10, 14, 14)
        layout.setSpacing(8)
        head = QHBoxLayout()
        circle = CircleNumber(number, 30)
        circle.set_fill(theme.TEAL)
        head.addWidget(circle)
        head.addSpacing(6)
        head.addWidget(label(info, "muted"), 1)
        self.zoom_text = label("100 %", "muted")
        head.addWidget(self.zoom_text)
        fit = QPushButton("맞춤")
        fit.setToolTip("처음 크기로 (사진을 두 번 눌러도 됨)")
        head.addWidget(fit)
        tag = JudgmentTag()
        tag.show_judgment(judgment)
        head.addWidget(tag)
        head.addWidget(
            HelpButton(
                "사진 크게 보기",
                [("휠", "확대·축소"), ("끌기", "옮기기"), ("두 번 누르기", "화면 맞춤"), ("Esc", "닫기")],
            )
        )
        close = QPushButton("✕")
        close.setFixedWidth(40)
        close.setToolTip("닫기 (Esc)")
        close.clicked.connect(self.reject)
        head.addWidget(close)
        layout.addLayout(head)
        self.view = ZoomView(pixmap)
        self.view.on_zoom.append(lambda z: self.zoom_text.setText(f"{z * 100:.0f} %"))
        fit.clicked.connect(self.view.reset)
        layout.addWidget(self.view, 1)
        # 크기: 큰 창(메인 창) 안쪽 90 %
        host = parent.window() if parent is not None else None
        if host is not None:
            r = host.geometry()
            w, h = round(r.width() * 0.9), round(r.height() * 0.9)
            self.setGeometry(r.x() + (r.width() - w) // 2, r.y() + (r.height() - h) // 2, w, h)
        else:
            self.resize(1200, 860)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)
