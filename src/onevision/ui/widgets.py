"""화면 부품: 토글 스위치, ①② 동그라미, 상태 배지·램프, 사진 칸 (NO IMAGE 포함)."""

import math

import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QIntValidator,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from onevision.domain.status import Judgment
from onevision.ui import theme
from onevision.ui.summary import Summary
from onevision.ui.theme import label

CIRCLED = {1: "①", 2: "②"}


def plus_icon(color: str = "#2fa6c8", size: int = 32) -> QIcon:
    """추가 버튼용 아이콘: 둥근 원 안의 ＋ (글자 ＋ 대신)."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    pen = QPen(QColor("white"), size / 9)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    m = size * 0.3
    p.drawLine(QPointF(size / 2, m), QPointF(size / 2, size - m))
    p.drawLine(QPointF(m, size / 2), QPointF(size - m, size / 2))
    p.end()
    return QIcon(pixmap)


class HelpButton(QPushButton):
    """[? 도움말] (12/15 사용자: 조작 안내 문구는 화면에 늘 띄우지 말고 도움말을 누르면 보이게).
    items = [(소제목, 설명), ...]. 누르면 버튼 밑에 작은 안내 카드가 펼쳐지고, 바깥을 누르면 닫힘."""

    def __init__(self, title: str, items: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__("?  도움말", parent)
        self.title, self.items = title, items
        self.setToolTip("이 화면 사용법")
        self.setFixedHeight(38)
        self.clicked.connect(self._open)

    def _open(self) -> None:
        card = QFrame(self.window(), Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        card.setObjectName("help")
        card.setStyleSheet(
            f"QFrame#help {{ background: {theme.PANEL}; border: 1px solid {theme.LINE};"
            f" border-top: 3px solid {theme.TEAL}; border-radius: 8px; }} QLabel {{ background: transparent; }}"
        )
        col = QVBoxLayout(card)
        col.setContentsMargins(18, 14, 18, 16)
        col.setSpacing(6)
        head = QLabel(self.title)
        head.setStyleSheet(f"color: {theme.TEXT}; font-size: 15px; font-weight: bold;")
        col.addWidget(head)
        # 12/15 사용자: 줄 정렬 — 왼쪽 항목 열 폭 고정·오른쪽 정렬 없이 위 맞춤, 줄마다 얇은 구분선
        grid = QGridLayout()
        grid.setContentsMargins(0, 6, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(0)
        for i, (k, v) in enumerate(self.items):
            key = QLabel(k)
            key.setFixedWidth(118)
            key.setStyleSheet(f"color: {theme.TEXT}; font-weight: bold; font-size: 13px; padding: 7px 0;")
            text = QLabel(v)
            text.setWordWrap(True)
            text.setFixedWidth(330)
            text.setStyleSheet(f"color: {theme.MUTED}; font-size: 13px; padding: 7px 0;")
            top = Qt.AlignmentFlag.AlignTop
            grid.addWidget(key, 2 * i, 0, top)
            grid.addWidget(text, 2 * i, 1, top)
            if i < len(self.items) - 1:
                line = QFrame()
                line.setFixedHeight(1)
                line.setStyleSheet(f"background: {theme.LINE};")
                grid.addWidget(line, 2 * i + 1, 0, 1, 2)
        col.addLayout(grid)
        card.adjustSize()
        corner = self.mapToGlobal(self.rect().bottomRight())
        card.move(corner.x() - card.width(), corner.y() + 6)
        card.show()


def _icon_canvas(size: int) -> tuple[QPixmap, QPainter]:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pixmap, p


def camcorder_icon(color: str, size: int = 32) -> QIcon:
    """라이브 버튼 아이콘: 캠코더 (몸통 + 오른쪽 렌즈 삼각형) (12/15 사용자)."""
    pixmap, p = _icon_canvas(size)
    s = size
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(s * 0.06, s * 0.28, s * 0.58, s * 0.44), s * 0.08, s * 0.08)
    lens = QPainterPath(QPointF(s * 0.68, s * 0.50))
    lens.lineTo(QPointF(s * 0.94, s * 0.30))
    lens.lineTo(QPointF(s * 0.94, s * 0.70))
    lens.closeSubpath()
    p.drawPath(lens)
    p.end()
    return QIcon(pixmap)


def camera_icon(color: str, size: int = 32) -> QIcon:
    """촬영 버튼 아이콘: 사진기 (몸통 + 윗 돌출부 + 렌즈 원) (12/15 사용자)."""
    pixmap, p = _icon_canvas(size)
    s = size
    body = QPainterPath()
    body.addRoundedRect(QRectF(s * 0.06, s * 0.30, s * 0.88, s * 0.56), s * 0.09, s * 0.09)
    body.addRect(QRectF(s * 0.32, s * 0.18, s * 0.36, s * 0.14))
    body.addEllipse(QPointF(s * 0.5, s * 0.58), s * 0.19, s * 0.19)  # 렌즈는 구멍 (홀짝 채우기)
    body.setFillRule(Qt.FillRule.OddEvenFill)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(body)
    p.drawEllipse(QPointF(s * 0.5, s * 0.58), s * 0.10, s * 0.10)
    p.end()
    return QIcon(pixmap)


def arrow_icon(color: str, redo: bool = False, size: int = 32) -> QIcon:
    """되돌리기(↶)·다시 하기(↷) 아이콘: 굽은 화살표 (12/15 사용자)."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if redo:  # 좌우 뒤집기
        p.translate(size, 0)
        p.scale(-1, 1)
    pen = QPen(QColor(color), size / 10)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    s = size
    arc = QPainterPath(QPointF(s * 0.28, s * 0.42))
    arc.cubicTo(QPointF(s * 0.45, s * 0.22), QPointF(s * 0.86, s * 0.26), QPointF(s * 0.84, s * 0.58))
    arc.cubicTo(QPointF(s * 0.82, s * 0.78), QPointF(s * 0.62, s * 0.84), QPointF(s * 0.46, s * 0.80))
    p.drawPath(arc)
    head = QPainterPath(QPointF(s * 0.16, s * 0.24))
    head.lineTo(QPointF(s * 0.26, s * 0.46))
    head.lineTo(QPointF(s * 0.48, s * 0.40))
    p.drawPath(head)
    p.end()
    return QIcon(pixmap)


class StepBox(QWidget):
    """숫자 칸 + [−] [+] 버튼 (12/15 사용자: 위아래 화살표가 작고 잘 안 눌림). 누르고 있으면 계속."""

    valueChanged = Signal(int)

    def __init__(self, low: int, high: int, value: int = 1, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.low, self.high, self._value = low, high, value
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.minus, self.plus = QPushButton("−"), QPushButton("+")
        for button, step in ((self.minus, -1), (self.plus, 1)):
            button.setFixedSize(38, 36)
            button.setStyleSheet("font-size: 22px; font-weight: bold; padding: 0px;")
            button.setAutoRepeat(True)
            button.setAutoRepeatDelay(400)
            button.setAutoRepeatInterval(90)
            button.clicked.connect(lambda _c=False, step=step: self.setValue(self._value + step))
        self.edit = QLineEdit(str(value))
        self.edit.setFixedSize(52, 36)
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setValidator(QIntValidator(low, high, self))
        self.edit.editingFinished.connect(self._typed)
        row.addWidget(self.minus)
        row.addWidget(self.edit)
        row.addWidget(self.plus)
        self._show()

    def value(self) -> int:
        return self._value

    def setValue(self, value: int) -> None:
        value = max(self.low, min(self.high, int(value)))
        changed = value != self._value
        self._value = value
        self._show()
        if changed:
            self.valueChanged.emit(value)

    def _typed(self) -> None:
        text = self.edit.text().strip()
        self.setValue(int(text) if text.isdigit() else self._value)

    def _show(self) -> None:
        self.edit.setText(str(self._value))
        self.minus.setEnabled(self._value > self.low)
        self.plus.setEnabled(self._value < self.high)


def hline() -> QFrame:
    """카드 머리줄 아래 가는 구분선 (12/15 시안)."""
    line = QFrame()
    line.setObjectName("hline")
    line.setFixedHeight(1)
    return line


def head_card(title: str, sub: str = "") -> tuple[QFrame, QHBoxLayout, QVBoxLayout, QLabel]:
    """12/15 시안 카드: 머리줄 (제목 · 흐린 설명 · 오른쪽 버튼 자리) + 구분선 + 본문.

    돌려줌: (카드, 머리줄 오른쪽 버튼 줄, 본문, 설명 글자칸)."""
    frame = QFrame()
    frame.setObjectName("card")
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    head = QHBoxLayout()
    head.setContentsMargins(18, 12, 18, 12)
    head.setSpacing(8)
    head.addWidget(label(title, "title"))
    note = label(sub, "small")
    head.addWidget(note, 1)
    buttons = QHBoxLayout()
    buttons.setSpacing(8)
    head.addLayout(buttons)
    outer.addLayout(head)
    outer.addWidget(hline())
    body = QVBoxLayout()
    body.setContentsMargins(18, 16, 18, 18)
    body.setSpacing(10)
    outer.addLayout(body, 1)
    return frame, buttons, body, note


def judgment_text(judgment: Judgment | str) -> str:
    value = judgment.value if isinstance(judgment, Judgment) else judgment
    return {"OK": "OK", "NG": "NG", "ERROR": "ERROR", "NOT_RUN": "-", "SKIP": "-"}.get(value, value)


def judgment_color(judgment: Judgment | str) -> str:
    value = judgment.value if isinstance(judgment, Judgment) else judgment
    return {"OK": theme.OK, "NG": theme.NG, "ERROR": theme.WARN, "검사 불가": theme.WARN}.get(value, theme.MUTED)


def to_qimage(image: npt.NDArray[np.uint8]) -> QImage:
    """흑백(2차원) 또는 BGR(3채널) → QImage (복사본)."""
    data = np.ascontiguousarray(image)
    h, w = data.shape[:2]
    if data.ndim == 2:
        return QImage(data.data, w, h, data.strides[0], QImage.Format.Format_Grayscale8).copy()
    return QImage(data.data, w, h, data.strides[0], QImage.Format.Format_BGR888).copy()


class ToggleSwitch(QAbstractButton):
    """켜짐·꺼짐 스위치 (바이패스). 켜면 빨강."""

    def __init__(self, parent: QWidget | None = None, on_color: str = "") -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.on_color = on_color or theme.NG
        self.locked = True  # 자물쇠 표시 (비밀번호가 필요함)

    def sizeHint(self) -> QSize:
        return QSize(56, 30)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        on = self.isChecked()
        p.setPen(QPen(QColor(theme.LINE), 1))
        p.setBrush(QColor(self.on_color if on else theme.PANEL_2))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 6
        x = r.right() - d - 3 if on else r.left() + 3
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, r.top() + 3, d, d))


class CircleNumber(QWidget):
    """① ② 표시. filled = 채운 동그라미 (사진 칸 제목)."""

    def __init__(self, number: int, size: int = 26, filled: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.number, self.filled = number, filled
        self.fill = theme.PANEL_2
        self.setFixedSize(size, size)

    def set_fill(self, color: str) -> None:
        self.fill = color
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        if self.filled:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.fill))
        else:
            p.setPen(QPen(QColor(theme.TEXT), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(r)
        on_plain = not self.filled or self.fill == theme.PANEL_2  # 기본 회색 칸은 글자색, 색 칸은 흰 글자
        p.setPen(QColor(theme.TEXT if on_plain else "white"))
        p.setFont(theme.font(int(self.height() * 0.58), bold=True))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(self.number))


class Badge(QLabel):
    """둥근 테두리 글자 (대기_REAL, TEST mode, 관리자 mode)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_style(theme.TEAL)

    def set_style(self, color: str, fill: bool = False) -> None:
        background = color if fill else "transparent"
        text = "white" if fill else color
        self.setStyleSheet(
            f"QLabel {{ border: 2px solid {color}; border-radius: 15px; padding: 3px 12px; color: {text};"
            f" background: {background}; font-weight: bold; }}"
        )


class Lamp(QWidget):
    """● PLC  ● 카메라."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.dot = QLabel("●")  # 12/15 시안: 작은 점 + 흐린 글자, 테두리 없음
        self.text = label(text, "lamp")
        layout.addWidget(self.dot)
        layout.addWidget(self.text)
        self.set_on(False)

    def set_on(self, on: bool, warn: bool = False) -> None:
        color = theme.WARN if warn else theme.OK if on else theme.NG
        theme.restyle(self.dot, f"color: {color}; font-size: 9px;")


class JudgmentTag(QLabel):
    """사진 칸 오른쪽 위 OK / NG / 검사 불가."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(80)
        self.show_judgment(None)

    def show_judgment(self, judgment: Judgment | None) -> None:
        if judgment is None:
            self.setText("")
            theme.restyle(self, "background: transparent;")
            return
        self.setText(judgment_text(judgment))
        color = judgment_color(judgment)
        text_color = "#1b1b1b" if judgment is Judgment.ERROR else "white"
        theme.restyle(
            self,
            f"background: {color}; color: {text_color}; border-radius: 6px; padding: 3px 16px;"
            " font-size: 20px; font-weight: bold;",
        )


class ImageView(QWidget):
    """사진을 비율대로 맞춰 보인다. 사진이 없으면 NO IMAGE와 이유."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(200, 150)
        self._pixmap: QPixmap | None = None
        self.reason = ""
        self.corner_number = 0  # 12/15 시안: 사진 왼쪽 위 ①/② 동그라미 (0 = 없음)
        self.show_zoom = False  # 사진 오른쪽 위 크게 보기 표시
        # True = 칸을 빈틈없이 채움 (가운데 기준, 남는 가장자리 배경만 잘림 · 12/15 사용자 '시안처럼 꽉').
        #   전체 사진은 [크게 보기]에서 봄
        self.fill = False

    def show_image(self, image: npt.NDArray[np.uint8] | None, reason: str = "") -> None:
        self._pixmap = QPixmap.fromImage(to_qimage(image)) if image is not None else None
        self.reason = reason
        self.update()

    @property
    def has_image(self) -> bool:
        return self._pixmap is not None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect())
        if self._pixmap is None:
            p.fillRect(r, QColor(theme.NO_IMAGE_BG))
            p.setPen(QPen(QColor(theme.LINE), 1, Qt.PenStyle.DashLine))
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
            p.setPen(QColor(theme.FAINT))
            p.setFont(theme.font(30, bold=True))
            p.drawText(r.adjusted(0, -30, 0, -30), Qt.AlignmentFlag.AlignCenter, "NO IMAGE")
            if self.reason:
                p.setFont(theme.font(14))
                p.setPen(QColor(theme.MUTED))
                p.drawText(
                    r.adjusted(20, 30, -20, 30), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.reason
                )
            self._paint_marks(p)
            return
        p.fillRect(r, QColor(theme.IMAGE_BG))
        if self.fill and self.width() > 0 and self.height() > 0:
            pw, ph = self._pixmap.width(), self._pixmap.height()
            box = self.width() / self.height()
            if pw / ph > box:  # 사진이 더 넓음 → 좌우를 잘라 높이를 맞춤
                cw, ch = ph * box, float(ph)
            else:  # 사진이 더 높음 → 위아래를 잘라 너비를 맞춤
                cw, ch = float(pw), pw / box
            # 부품이 잘리지 않게 자르는 양 제한: 좌우는 절반까지 (양옆은 배경), 위아래는 15 %까지
            cw, ch = max(cw, pw * 0.5), max(ch, ph * 0.85)
            source = QRectF((pw - cw) / 2, (ph - ch) / 2, cw, ch)
            fit = QSizeF(cw, ch).scaled(QSizeF(self.size()), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(QPointF((self.width() - fit.width()) / 2, (self.height() - fit.height()) / 2), fit)
            p.drawPixmap(target, self._pixmap, source)
            self._paint_marks(p)
            return
        size = self._pixmap.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x = (self.width() - size.width()) / 2
        y = (self.height() - size.height()) / 2
        target = QRectF(QPointF(x, y), QSizeF(size))
        p.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
        self._paint_marks(p)

    def _paint_marks(self, p: QPainter) -> None:
        """사진 위 표시: 왼쪽 위 번호 동그라미, 오른쪽 위 크게 보기 (12/15 시안)."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.corner_number:
            box = QRectF(10, 10, 34, 34)
            p.setPen(QPen(QColor(255, 255, 255, 140), 1.5))
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawEllipse(box)
            p.setPen(QColor("white"))
            p.setFont(theme.font(15, bold=True))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, str(self.corner_number))
        if self.show_zoom and self._pixmap is not None:
            box = QRectF(self.width() - 40, 10, 30, 30)
            p.setPen(QPen(QColor(theme.LINE), 1))
            p.setBrush(QColor(0, 0, 0, 140))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QPen(QColor(theme.TEXT), 1.6))
            c = box.center()
            a, b = QPointF(c.x() - 6, c.y() + 6), QPointF(c.x() + 6, c.y() - 6)
            p.drawLine(a, b)
            p.drawLine(b, QPointF(b.x() - 5, b.y()))
            p.drawLine(b, QPointF(b.x(), b.y() + 5))
            p.drawLine(a, QPointF(a.x() + 5, a.y()))
            p.drawLine(a, QPointF(a.x(), a.y() - 5))


class StatStrip(QFrame):
    """사진 아래 수치 줄 (12/15 시안): 도포율 · 끊김 · NG 라인. 세 칸 같은 폭, 칸 사이 선, 가운데 정렬."""

    NAMES = ("도포율", "끊김", "NG 라인")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("strip")
        theme.restyle(self, f"QFrame#strip {{ background: {theme.BG}; border-radius: 8px; }}")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(0)
        self.values: list[QLabel] = []
        self.subs: list[QLabel] = []
        self._parts: list[QWidget] = []
        self._cols: list[int] = []
        self._row = row
        for i, name in enumerate(self.NAMES):
            if i:
                line = QFrame()
                line.setFixedWidth(1)
                line.setStyleSheet(f"background: {theme.LINE};")
                row.addWidget(line)
                self._parts.append(line)
            col = QVBoxLayout()
            col.setSpacing(2)
            head = QLabel(name)
            head.setAlignment(Qt.AlignmentFlag.AlignCenter)
            head.setStyleSheet(f"color: {theme.MUTED}; font-size: 13px; background: transparent;")
            value = QLabel("-")
            value.setAlignment(Qt.AlignmentFlag.AlignCenter)
            value.setTextFormat(Qt.TextFormat.RichText)
            sub = QLabel("")
            sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sub.setTextFormat(Qt.TextFormat.RichText)
            sub.setMinimumHeight(20)
            for w in (head, value, sub):  # 글이 길어도 세 칸 폭은 같게
                w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            sub.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; background: transparent;")
            col.addWidget(head)
            col.addWidget(value)
            col.addWidget(sub)
            row.addLayout(col, 1)
            self._cols.append(row.count() - 1)
            self._parts += [head, value, sub]
            self.values.append(value)
            self.subs.append(sub)
        self.note = QLabel("")
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.note.setWordWrap(True)
        self.note.hide()
        row.addWidget(self.note, 3)
        self.setFixedHeight(92)  # 12/15 사용자: 오류 칸도 같은 높이 (사진 크기가 칸마다 달라지지 않게)
        self.clear()

    def _value(self, i: int, number: str, unit: str, bad: bool) -> None:
        color = theme.NG if bad else theme.TEXT
        self.values[i].setText(
            f'<span style="color:{color}; font-size:26px; font-weight:700;">{number}</span>'
            f'<span style="color:{theme.MUTED}; font-size:12px;"> {unit}</span>'
        )
        self.values[i].setStyleSheet("background: transparent;")

    def _columns(self, visible: bool) -> None:
        for widget in self._parts:
            widget.setVisible(visible)
        for index in self._cols:
            self._row.setStretch(index, 1 if visible else 0)
        self.note.setVisible(not visible)

    def clear(self) -> None:
        self._columns(True)
        for i in range(3):
            self.values[i].setText(f'<span style="color:{theme.FAINT}; font-size:26px; font-weight:700;">-</span>')
            self.subs[i].setText("")

    def show_error(self, text: str) -> None:
        """ERROR (12/15 사용자): 세 칸 틀은 그대로 두고 값은 —, 이유는 칸 아래 노란 줄 (①·② 모양·높이 같게)."""
        self.clear()
        for i in range(3):
            self.values[i].setText(f'<span style="color:{theme.FAINT}; font-size:26px; font-weight:700;">—</span>')
        self.subs[0].setText("")
        self.subs[2].setText("")
        self.subs[1].setText(f'<span style="color:{theme.WARN}; font-weight:700;">{text or "ERROR"}</span>')

    def show_summary(self, summary: Summary) -> None:
        if summary.cover_value is None:
            if summary.result_note:
                self.show_error(summary.result_note)
            else:
                self.clear()
            return
        self._columns(True)
        self._value(0, f"{summary.cover_value:.0f}", "%", bool(summary.cover_note))
        self.subs[0].setText(f"최저 {summary.cover_line}" if summary.cover_line else "")
        self._value(1, str(summary.gap_count), "곳", summary.gap_count > 0)
        self.subs[1].setText(f"최대 {summary.gap_max:.0f} px" if summary.gap_max is not None else "")
        names = summary.ng_names
        self._value(2, str(len(names)), "개", bool(names))
        if names:
            style = f"background:{_tint(theme.NG)}; color:{theme.NG}; font-weight:700;"
            chip = f'<span style="{style}">&nbsp;{{}}&nbsp;</span>'
            shown = [chip.format(n) for n in names[:3]]
            if len(names) > 3:
                shown.append(f"+{len(names) - 3}")
            self.subs[2].setText(" ".join(shown))
        else:
            self.subs[2].setText("없음")


def _tint(color: str, alpha: float = 0.18) -> str:
    """색을 어두운 바탕 위 옅은 칠로 (리치 텍스트용 rgba)."""
    c = QColor(color)
    return f"rgba({c.red()},{c.green()},{c.blue()},{int(alpha * 255)})"


class ImagePanel(QFrame):
    """운전 화면 사진 칸 하나 (12/15 시안).

    위 줄: 가운데 OK / NG 배지 · 오른쪽 찍은 시각. 칸 테두리가 판정 색 (OK 초록 · NG 빨강 · 검사 불가 노랑).
    사진: 왼쪽 위 번호 동그라미, 오른쪽 위 크게 보기. 아래: 도포율 · 끊김 · NG 라인 수치 줄.
    레시피 이름은 칸에 쓰지 않는다 (위쪽 바 '적용 레시피'에 있음).
    """

    def __init__(self, number: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.number = number
        self.setObjectName("card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 12)
        layout.setSpacing(10)
        head = QGridLayout()
        head.setContentsMargins(4, 0, 4, 0)
        self.tag = JudgmentTag()
        self.tag.setMinimumWidth(76)
        self.time = label("", "muted")
        self.time.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.info = self.time  # 예전 이름 (크게 보기 팝업 제목에 씀)
        self._info_text = ""
        head.addWidget(self.tag, 0, 1, Qt.AlignmentFlag.AlignCenter)
        head.addWidget(self.time, 0, 2)
        head.setColumnStretch(0, 1)
        head.setColumnStretch(2, 1)
        head.setColumnMinimumWidth(0, 10)
        holder = QWidget()
        holder.setObjectName("panelhead")
        holder.setStyleSheet("QWidget#panelhead { background: transparent; }")
        holder.setFixedHeight(40)
        holder.setLayout(head)
        layout.addWidget(holder)
        self.view = ImageView()
        self.view.fill = True
        self.view.corner_number = number
        self.view.clicked.connect(self.open_zoom)
        layout.addWidget(self.view, 1)
        self.strip = StatStrip()
        layout.addWidget(self.strip)
        self._judgment: Judgment | None = None
        self.zoom: QDialog | None = None
        self._border = ""
        self.clear("아직 검사 없음")

    def set_latest(self, latest: bool) -> None:
        """예전 이름 유지 (방금 검사한 칸 표시는 판정 테두리로 바뀜)."""

    def _set_border(self, judgment: Judgment | None) -> None:
        color = judgment_color(judgment) if judgment is not None else theme.LINE
        width = 2 if judgment is not None else 1
        css = f"QFrame#card {{ background: {theme.PANEL}; border: {width}px solid {color}; border-radius: 10px; }}"
        if css != self._border:
            self._border = css
            self.setStyleSheet(css)

    def clear(self, reason: str) -> None:
        self.time.setText("")
        self._info_text = ""
        self.tag.show_judgment(None)
        self._set_border(None)
        self.view.show_zoom = False
        self.view.show_image(None, reason)
        self.view.setCursor(Qt.CursorShape.ArrowCursor)
        self.view.setToolTip("")
        self.strip.clear()

    def show_shot(
        self,
        info: str,
        judgment: Judgment | None,
        image: npt.NDArray[np.uint8] | None,
        reason: str = "",
        summary: Summary | None = None,
        at: str = "",
    ) -> None:
        self._info_text = info
        self.time.setText(at)
        self._judgment = judgment
        self.tag.show_judgment(judgment)
        self._set_border(judgment)
        self.view.show_image(image, reason)
        zoomable = self.view.has_image
        self.view.show_zoom = zoomable
        self.view.update()
        self.view.setCursor(Qt.CursorShape.PointingHandCursor if zoomable else Qt.CursorShape.ArrowCursor)
        self.view.setToolTip("누르면 크게 보기" if zoomable else "")
        if summary is None:
            self.strip.clear()
        elif judgment is Judgment.ERROR:
            self.strip.show_error(summary.result_note or reason or "ERROR")
        else:
            self.strip.show_summary(summary)

    def open_zoom(self) -> None:
        """사진을 누르면 크게 보기 팝업 (12/15 사용자). 사진이 없으면 아무것도 안 함."""
        pixmap = self.view._pixmap
        if pixmap is None:
            return
        from onevision.ui.image_zoom import ImageZoomDialog

        self.zoom = ImageZoomDialog(self, pixmap, self.number, self._info_text, self._judgment)
        self.zoom.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.zoom.finished.connect(self._zoom_closed)
        self.zoom.open()

    def _zoom_closed(self, _result: int) -> None:
        self.zoom = None


class _DropRow(QFrame):
    """드롭다운 한 칸: [✓] 제목 / 설명 · 오른쪽 🔒. 모든 칸 같은 높이·같은 여백."""

    def __init__(self, menu: DropMenu, title: str, note: str, lock: bool, checked: bool, danger: bool) -> None:
        super().__init__()
        self.menu = menu
        self.setObjectName("droprow")
        self.setProperty("checked", checked)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 14, 6)
        row.setSpacing(10)
        mark = QLabel("✓" if checked else "")
        mark.setFixedWidth(16)
        mark.setStyleSheet(f"color: {theme.TEAL}; font-weight: bold; font-size: 15px; background: transparent;")
        row.addWidget(mark)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        head = QLabel(title)
        color = theme.NG if danger else theme.TEXT
        head.setStyleSheet(f"color: {color}; font-weight: bold; font-size: 14px; background: transparent;")
        texts.addWidget(head)
        if note:
            sub = QLabel(note)
            sub.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; background: transparent;")
            texts.addWidget(sub)
        row.addLayout(texts, 1)
        tail = QLabel("🔒" if lock else "")
        tail.setFixedWidth(20)
        tail.setStyleSheet("background: transparent;")
        row.addWidget(tail)
        self.key = ""

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.menu.chosen = self.key
            self.menu.close()


class DropMenu(QMenu):
    """위 막대 드롭다운 (12/14 사용자: 크기·칸이 제멋대로) — 모드·로그인 메뉴가 같은 모양.

    pop()은 고른 칸의 key (안 고르면 None).
    """

    WIDTH = 330

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.chosen: str | None = None
        self.setObjectName("drop")
        self.setFixedWidth(self.WIDTH)

    def add_row(
        self, key: str, title: str, note: str = "", *, lock: bool = False, checked: bool = False, danger: bool = False
    ) -> None:
        row = _DropRow(self, title, note, lock, checked, danger)
        row.key = key
        action = QWidgetAction(self)
        action.setDefaultWidget(row)
        self.addAction(action)

    def pop(self, anchor: QWidget) -> str | None:
        """anchor 버튼 바로 아래, 오른쪽 끝을 맞춰서 띄움."""
        corner = anchor.mapToGlobal(anchor.rect().bottomRight())
        self.exec(QPoint(corner.x() - self.WIDTH + 1, corner.y() + 6))
        return self.chosen


def sun_icon(color: str, size: int = 40) -> QIcon:
    """해 (LIGHT 테마 버튼)."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = size / 2
    pen = QPen(QColor(color), size / 14)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    for i in range(8):
        a = math.radians(i * 45)
        p.drawLine(
            QPointF(c + math.cos(a) * size * 0.32, c + math.sin(a) * size * 0.32),
            QPointF(c + math.cos(a) * size * 0.45, c + math.sin(a) * size * 0.45),
        )
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(c, c), size * 0.2, size * 0.2)
    p.end()
    return QIcon(pixmap)


def moon_icon(color: str, size: int = 40) -> QIcon:
    """달 (DARK 테마 버튼): 원에서 옆 원을 뺀 초승달."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    full = QPainterPath()
    full.addEllipse(QPointF(size * 0.48, size * 0.52), size * 0.36, size * 0.36)
    bite = QPainterPath()
    bite.addEllipse(QPointF(size * 0.68, size * 0.36), size * 0.3, size * 0.3)
    p.fillPath(full.subtracted(bite), QColor(color))
    p.end()
    return QIcon(pixmap)
