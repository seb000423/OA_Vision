"""ONE VISION 시작 화면 (스플래시).

프로그램을 켜면 바로 뜨고, 초기화 단계마다 진행 막대와 상태 글을 바꾼 뒤 메인 창이 뜨면 서서히 사라진다.

    app = QApplication(sys.argv)
    splash = SplashScreen(version="1.0.0")
    splash.start()
    splash.step(20, "설정 불러오는 중…")
    ...
    window = MainWindow(...)
    splash.step(100, "준비 완료")
    splash.finish(window)   # 메인 창을 띄우고 시작 화면을 닫음 (닫힐 때까지 기다림)

- 모든 호출은 메인 스레드에서 한다. step()은 화면을 바로 다시 그린다 (초기화가 메인 스레드를 막고 있어도 보임).
- 로고는 같은 폴더의 one_vision_logo.svg (벡터라 화면 배율이 높아도 흐리지 않음). 12/14: one의 o를 눈으로 바꾼 로고.
- 글자는 fonts/ 폴더의 IBM Plex Sans KR (SIL OFL 1.1, 프로그램에 넣어 배포 가능. 12/14 사용자 결정).
  PC에 설치하지 않아도 되도록 처음 만들 때 이 파일을 프로그램에 등록한다. 못 읽으면 맑은 고딕으로 그린다.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QEventLoop,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

LOGO_FILE = Path(__file__).parent / "assets" / "one_vision_logo.svg"
FONT_DIR = Path(__file__).parent / "assets" / "fonts"
FONT_FILES = ("IBMPlexSansKR-Regular.ttf", "IBMPlexSansKR-Bold.ttf")
FALLBACK_FAMILY = "Malgun Gothic"
_family: str | None = None


def ui_family() -> str:
    """화면 글꼴 이름. 처음 부를 때 fonts/의 IBM Plex Sans KR을 등록한다 (QApplication이 만들어진 뒤에 부를 것)."""
    global _family
    if _family is None:
        _family = FALLBACK_FAMILY
        for name in FONT_FILES:
            font_id = QFontDatabase.addApplicationFont(str(FONT_DIR / name))
            families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
            if families:
                _family = families[0]
    return _family


WIDTH = 680
HEIGHT = 400
RADIUS = 14.0
SHADOW = 0  # 창 둘레 그림자 여백 (px). 12/14 사용자: 로고 둘레에 투명 테두리처럼 보여서 뺌

BG_TOP = QColor("#121820")
BG_BOTTOM = QColor("#0b0f14")
BORDER = QColor(255, 255, 255, 18)
BRAND_BLUE = QColor("#006282")  # 로고의 "1"과 같은 색
ACCENT = QColor("#1592c0")  # 어두운 바탕에서 보이도록 조금 밝힌 파랑
TEXT = QColor("#e6eaef")
TEXT_DIM = QColor("#8a94a3")
TEXT_FAINT = QColor("#566170")
TRACK = QColor(255, 255, 255, 22)


STATUS_TEXT = "Initializing system"  # 12/15 사용자: 진행 막대 밑 문구 하나 (단계별 내용 표시 안 함)


class SplashScreen(QWidget):
    """테두리 없는 시작 화면. 화면 가운데에 뜨고 다른 창보다 위에 있다."""

    def __init__(
        self,
        version: str,
        company: str = "© ONE AUTOMATION",
        min_show_ms: int | None = None,
    ) -> None:
        super().__init__(
            None,
            Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedSize(WIDTH + 2 * SHADOW, HEIGHT + 2 * SHADOW)
        self._version = version
        self._company = company
        # 12/15 사용자: 시작 화면은 무조건 3~4초 (무작위) 보이고, 그다음 프로그램 창을 띄움
        self._min_show_ms = min_show_ms if min_show_ms is not None else random.randint(3000, 4000)
        self._progress = 0.0  # 0..100, 화면에 그리는 값 (목표값을 부드럽게 따라감)
        self._target = 0.0
        self._message = STATUS_TEXT  # 12/15 사용자: 단계별 문구 없이 한 문구만
        self._facts: list[str] = []  # note()로 받은 확인 결과 (지어낸 문구는 쓰지 않음)
        self._phase = 0.0  # 진행 막대 빛 애니메이션 위치 0..1
        self._logo = QSvgRenderer(str(LOGO_FILE))
        if not self._logo.isValid():
            raise FileNotFoundError(f"시작 화면 로고를 읽을 수 없음: {LOGO_FILE}")
        self._clock = QElapsedTimer()
        self._tick = QTimer(self)
        self._tick.setInterval(16)
        self._tick.timeout.connect(self._animate)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)

    # ---- 바깥에서 부르는 것 ----

    def start(self) -> None:
        """화면 가운데에 띄우고 서서히 나타낸다."""
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center() - self.rect().center())
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self._clock.start()
        self._tick.start()
        self._run_fade(0.0, 1.0, 900, QEasingCurve.Type.InOutSine)
        self._pump()

    def step(self, percent: float, message: str) -> None:
        """진행률(0~100)과 지금 하는 일을 바꾼다. 초기화 사이사이에 부른다."""
        self._target = max(self._target, min(100.0, max(0.0, percent)))  # 뒤로 가지 않음 (문구는 바꾸지 않음)
        self._pump()

    def note(self, fact: str) -> None:
        """시작하면서 실제로 확인한 사실 한 줄 (예: "검사 설정 ①② 불러옴"). 남은 표시 시간 동안 차례로 보여 준다."""
        self._facts.append(fact)

    def finish(self, window: QWidget | None = None) -> None:
        """최소 표시 시간을 채우고, 메인 창을 띄운 뒤 시작 화면을 서서히 닫는다. 닫힐 때까지 돌아오지 않는다."""
        self._target = 100.0
        remaining = self._min_show_ms - self._clock.elapsed() if self._clock.isValid() else 0
        if remaining > 0:
            self._wait(int(remaining))  # 초기화는 끝났고 정한 표시 시간(3~4초)만 채움
        else:
            self._wait(200)  # 막대가 100%까지 차는 것을 보여 줌
        if window is not None:
            window.show()
            window.raise_()
            window.activateWindow()
        loop = QEventLoop()
        self._fade.finished.connect(loop.quit)
        self._run_fade(self.windowOpacity(), 0.0, 320)
        loop.exec()
        self._tick.stop()
        self.close()

    # ---- 내부 ----

    def _run_fade(
        self, start: float, end: float, ms: int, curve: QEasingCurve.Type = QEasingCurve.Type.OutCubic
    ) -> None:
        self._fade.stop()
        self._fade.setDuration(ms)
        self._fade.setStartValue(start)
        self._fade.setEndValue(end)
        self._fade.setEasingCurve(curve)
        self._fade.start()

    def _pump(self) -> None:
        """초기화가 메인 스레드를 잡고 있어도 화면이 갱신되게 한 번 돌려 준다."""
        self.repaint()
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def _wait(self, ms: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def _animate(self) -> None:
        self._progress += (self._target - self._progress) * 0.18
        if abs(self._target - self._progress) < 0.05:
            self._progress = self._target
        self._phase = (self._phase + 0.006) % 1.0
        self.update()

    # ---- 그리기 ----

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        card = QRectF(SHADOW, SHADOW, WIDTH, HEIGHT)
        self._paint_background(p, card)
        self._paint_logo(p, card)
        self._paint_texts(p, card)
        self._paint_progress(p, card)
        p.end()

    def _paint_background(self, p: QPainter, card: QRectF) -> None:
        path = QPainterPath()
        path.addRoundedRect(card, RADIUS, RADIUS)
        grad = QLinearGradient(card.topLeft(), card.bottomLeft())
        grad.setColorAt(0.0, BG_TOP)
        grad.setColorAt(1.0, BG_BOTTOM)
        p.fillPath(path, grad)
        # 로고 뒤 은은한 파란 빛
        glow = QRadialGradient(QPointF(card.center().x(), card.top() + 150), 300)
        glow.setColorAt(0.0, QColor(21, 146, 192, 38))
        glow.setColorAt(1.0, QColor(21, 146, 192, 0))
        p.fillPath(path, glow)
        p.setPen(QPen(BORDER, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        # 위쪽 브랜드 색 가는 선
        top = QLinearGradient(card.left(), 0, card.right(), 0)
        top.setColorAt(0.0, QColor(0, 98, 130, 0))
        top.setColorAt(0.5, ACCENT)
        top.setColorAt(1.0, QColor(0, 98, 130, 0))
        p.setPen(QPen(top, 2))
        p.drawLine(QPointF(card.left() + RADIUS, card.top() + 1), QPointF(card.right() - RADIUS, card.top() + 1))

    def _paint_logo(self, p: QPainter, card: QRectF) -> None:
        size = self._logo.defaultSize()
        w = 380.0
        h = w * size.height() / size.width()
        self._logo.render(p, QRectF(card.center().x() - w / 2, card.top() + 118, w, h))

    def _paint_texts(self, p: QPainter, card: QRectF) -> None:
        small = QFont(ui_family())
        small.setPixelSize(11)
        p.setFont(small)
        p.setPen(TEXT_FAINT)
        bottom = QRectF(card.left() + 36, card.bottom() - 34, card.width() - 72, 18)
        p.drawText(bottom, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._company)
        p.drawText(bottom, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"Version {self._version}")

        status = QFont(ui_family())
        status.setPixelSize(13)
        p.setFont(status)
        p.setPen(TEXT_DIM)
        bar = self._bar_rect(card)
        row = QRectF(card.left() + 36, bar.bottom() + 12, card.width() - 72, 20)
        p.drawText(
            row,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            f"{self._message}{self._dots()}   {round(self._progress):d}%",
        )

    def _dots(self) -> str:
        """멈춘 것처럼 보이지 않게 점이 . .. ... 로 천천히 바뀜 (폭은 고정해 글자가 흔들리지 않게)."""
        n = 1 + (self._clock.elapsed() // 400) % 3 if self._clock.isValid() else 3
        return ("." * n).ljust(3, "\u2007")

    @staticmethod
    def _bar_rect(card: QRectF) -> QRectF:
        """진행 막대: 로고 밑 가운데, 폭은 카드의 일부만 (12/14 사용자: 꽉 채우지 말 것)."""
        width = 300.0
        return QRectF(card.center().x() - width / 2, card.top() + 232, width, 4)

    def _paint_progress(self, p: QPainter, card: QRectF) -> None:
        bar = self._bar_rect(card)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(TRACK)
        p.drawRoundedRect(bar, 2, 2)
        done = QRectF(bar.left(), bar.top(), bar.width() * self._progress / 100.0, bar.height())
        if done.width() > 0.5:
            grad = QLinearGradient(done.left(), 0, done.right(), 0)
            grad.setColorAt(0.0, BRAND_BLUE)
            grad.setColorAt(1.0, ACCENT)
            p.setBrush(grad)
            p.drawRoundedRect(done, 2, 2)
            # 막대 끝에서 빛이 지나가는 효과
            x = done.left() + done.width() * self._phase * 1.6 % max(done.width(), 1.0)
            shine = QLinearGradient(x - 40, 0, x + 40, 0)
            shine.setColorAt(0.0, QColor(255, 255, 255, 0))
            shine.setColorAt(0.5, QColor(255, 255, 255, int(90 * (0.5 + 0.5 * math.sin(self._phase * 6.283)))))
            shine.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.setBrush(shine)
            p.drawRoundedRect(done, 2, 2)
