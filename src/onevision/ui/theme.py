"""화면 색·글꼴 (화면설계 v3, 12/14 사용자 결정).

- 바탕은 시작 화면과 같은 어두운 남색, 강조는 회사 파랑(#006282)을 밝힌 청록 하나만 쓴다.
- 빨강·초록은 NG·OK에만 쓴다. 노랑은 검사 불가·테스트 모드·관리자 잠금 풀림, 빨강 띠는 바이패스.
- 글꼴은 IBM Plex Sans KR (assets/fonts, SIL OFL 1.1). PC에 설치하지 않아도 프로그램이 직접 등록해 쓴다.
"""

import re
import tempfile
from pathlib import Path

from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QLabel, QWidget

from onevision.ui.splash import ui_family

# 12/14 사용자: 화면 밝기 DARK(기본) / LIGHT — 시스템 설정에서 해·달 버튼, 다시 켜면 적용
PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "BG": "#0e151c",
        "BAR": "#0a1016",
        "PANEL": "#151f29",
        "PANEL_2": "#1c2a36",
        "LINE": "#223140",
        "TEAL": "#1593b8",
        "TEXT": "#e6edf3",
        "MUTED": "#8b9aa8",
        "FAINT": "#566170",
        "OK": "#2fbf71",
        "NG": "#e5484d",
        "WARN": "#eab308",
        "IMAGE_BG": "#05080b",  # 12/15 사용자: 사진 옆 여백이 회색이면 잘린 것처럼 보임 → 사진 바탕과 같은 검정
        "NO_IMAGE_BG": "#1b242d",
        "SELECT": "#12313f",
    },
    "light": {
        "BG": "#eef2f5",
        "BAR": "#ffffff",
        "PANEL": "#ffffff",
        "PANEL_2": "#e8eef3",
        "LINE": "#d0d9e1",
        "TEAL": "#0f7fa4",
        "TEXT": "#15212c",
        "MUTED": "#5b6b7a",
        "FAINT": "#a0acb8",
        "OK": "#1e9e57",
        "NG": "#d63a40",
        "WARN": "#b98a06",
        "IMAGE_BG": "#05080b",  # 12/15 사용자: 밝은 화면에서도 사진 여백은 검정 (회색이면 덜 채워진 것처럼 보임)
        "NO_IMAGE_BG": "#e6ecf1",
        "SELECT": "#d5ebf4",
    },
}
MODE = "dark"
BRAND = "#006282"
BG = BAR = PANEL = PANEL_2 = LINE = TEAL = TEXT = MUTED = FAINT = OK = NG = WARN = ""
IMAGE_BG = NO_IMAGE_BG = SELECT = ""
JUDGMENT_COLORS: dict[str, str] = {}


def apply(mode: str) -> None:
    """색 묶음 바꾸기. 화면을 만들기 전에 부른다 (이미 만든 화면은 다시 켜야 바뀜)."""
    global MODE
    MODE = mode if mode in PALETTES else "dark"
    globals().update(PALETTES[MODE])
    JUDGMENT_COLORS.clear()
    JUDGMENT_COLORS.update({"OK": OK, "NG": NG, "ERROR": WARN, "NOT_RUN": MUTED, "SKIP": MUTED})


apply("dark")


def logo_svg(path: Path) -> bytes:
    """로고 SVG. LIGHT에서는 흰 글자·눈을 남색으로 (눈동자 반짝임만 흰색 그대로)."""
    text = path.read_text(encoding="utf-8")
    if MODE == "light":
        text = text.replace('fill="#ffffff"', 'fill="#0b1622"')
        text = re.sub(r'(r="3\.5\d*" fill=)"#0b1622"', r'\1"#ffffff"', text)
    return text.encode("utf-8")


def font(size: int, bold: bool = False) -> QFont:
    f = QFont(ui_family())
    f.setPixelSize(size)
    f.setBold(bold)
    return f


def color(hex_text: str) -> QColor:
    return QColor(hex_text)


def _check_mark() -> str:
    """체크 표시 그림 (흰 ✓). 스타일시트는 파일 경로로만 그림을 받으므로 임시 폴더에 한 번 쓴다."""
    path = Path(tempfile.gettempdir()) / "onevision_check_v1.svg"
    if not path.exists():
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" fill="none"'
            ' stroke="#ffffff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
            encoding="utf-8",
        )
    return path.as_posix()


def stylesheet() -> str:
    family = ui_family()
    check = _check_mark()
    return f"""
    QWidget {{ background: {BG}; color: {TEXT}; font-family: "{family}"; font-size: 14px; }}
    QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {LINE}; }}
    QFrame#card {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 6px; }}
    QLabel {{ background: transparent; }}
    QLabel#muted {{ color: {MUTED}; }}
    QLabel#lamp {{ color: {MUTED}; font-size: 13px; }}
    QLabel#small {{ color: {MUTED}; font-size: 12px; background: transparent; }}
    QLabel#title {{ font-size: 16px; font-weight: bold; }}
    QPushButton {{ background: {PANEL_2}; border: 1px solid {LINE}; border-radius: 6px; padding: 8px 14px; }}
    QPushButton:hover {{ border-color: {TEAL}; }}
    QPushButton:disabled {{ color: {FAINT}; border-color: {LINE}; }}
    QPushButton#primary {{ background: {TEAL}; border-color: {TEAL}; color: white; font-weight: bold; }}
    QPushButton#primary:disabled {{ background: {PANEL_2}; color: {FAINT}; }}
    QMenu {{ background: {PANEL}; border: 1px solid {LINE}; padding: 4px; }}
    QMenu::item {{ padding: 8px 18px 8px 30px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {PANEL_2}; }}
    QMenu::item:checked {{ background: {TEAL}; color: white; font-weight: bold; }}
    QMenu::indicator {{ width: 14px; left: 8px; }}
    QMenu#drop {{ background: {PANEL}; border: 1px solid {LINE}; border-top: 2px solid {TEAL}; border-radius: 8px;
                  padding: 6px; }}
    QMenu#drop::separator {{ height: 1px; background: {LINE}; margin: 6px 8px; }}
    QFrame#droprow {{ background: transparent; border-radius: 6px; border-left: 3px solid transparent; }}
    QFrame#droprow:hover {{ background: {PANEL_2}; }}
    QFrame#droprow[checked="true"] {{ background: {SELECT}; border-left: 3px solid {TEAL}; }}
    QPushButton#add {{ background: transparent; border: 1px solid {TEAL}; color: {TEXT}; font-weight: bold;
                       padding: 8px 14px 8px 10px; }}
    QPushButton#add:hover {{ background: {SELECT}; }}
    QPushButton#add:checked {{ background: {TEAL}; color: white; }}
    QPushButton#danger {{ background: transparent; border: 1px solid {NG}; color: {NG}; }}
    QPushButton#warn {{ background: transparent; border: 1px solid {WARN}; color: {WARN}; font-weight: bold; }}
    QFrame#bar {{ background: {PANEL}; border-bottom: 1px solid {LINE}; }}
    QFrame#hline {{ background: {LINE}; border: none; }}
    QFrame#seg {{ background: {BG}; border: 1px solid {LINE}; border-radius: 9px; }}
    QPushButton#segbtn {{ background: transparent; border: none; border-radius: 6px; padding: 6px 14px; color: {MUTED};
                          font-weight: bold; font-size: 13px; min-width: 0; }}
    QPushButton#segbtn:checked {{ background: {PANEL_2}; color: {TEXT}; }}
    QPushButton#segbtn:hover {{ color: {TEXT}; }}
    QFrame#rcp {{ background: {PANEL_2}; border: 1px solid {LINE}; border-radius: 8px; }}
    QFrame#rcpitem {{ background: {BG}; border: none; border-radius: 6px; }}
    QFrame#pill {{ background: {PANEL_2}; border: 1px solid {LINE}; border-radius: 17px; }}
    QPushButton#user {{ background: transparent; border: none; color: {TEXT}; font-weight: bold; font-size: 14px;
                        padding: 0 2px; }}
    QPushButton#user:hover {{ color: {TEAL}; }}
    QTableWidget {{ background: {PANEL}; border: none; gridline-color: {LINE}; selection-background-color: {SELECT};
        selection-color: {TEXT}; }}
    QTableWidget::item {{ border-bottom: 1px solid {LINE}; padding: 2px 6px; }}
    QHeaderView::section {{ background: {PANEL}; color: {MUTED}; border: none; border-bottom: 1px solid {LINE};
        padding: 8px 6px; font-weight: bold; font-size: 12px; }}
    QTreeWidget {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 6px; outline: none;
        selection-background-color: {SELECT}; selection-color: {TEXT}; }}
    QTreeWidget::item {{ border-bottom: 1px solid {LINE}; padding: 5px 0; color: {TEXT}; }}
    QTreeWidget::item:hover {{ background: {PANEL_2}; }}
    QTreeWidget::item:selected {{ background: {SELECT}; color: {TEXT}; }}
    QTableCornerButton::section {{ background: {PANEL_2}; border: none; }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit {{ background: {BAR}; border: 1px solid {LINE};
        border-radius: 4px; padding: 5px 8px; }}
    QDateEdit::drop-down {{ border: none; width: 24px; }}
    QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {PANEL_2}; }}
    QCalendarWidget QToolButton {{ background: transparent; color: {TEXT}; font-weight: bold; padding: 4px 8px; }}
    QCalendarWidget QToolButton:hover {{ color: {TEAL}; }}
    QCalendarWidget {{ border: 1px solid {LINE}; border-top: 2px solid {TEAL}; }}
    QCalendarWidget QMenu {{ background: {PANEL}; color: {TEXT}; }}
    QCalendarWidget QSpinBox {{ background: {BAR}; color: {TEXT}; }}
    QCalendarWidget QAbstractItemView {{ background: {PANEL}; color: {TEXT}; selection-background-color: {TEAL};
        selection-color: white; outline: none; }}
    QCalendarWidget QAbstractItemView:disabled {{ color: {FAINT}; }}
    QPlainTextEdit {{ background: {BAR}; border: 1px solid {LINE}; border-radius: 4px; font-size: 12px; }}
    QCheckBox {{ background: transparent; spacing: 7px; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border: 1.5px solid {MUTED}; border-radius: 3px;
        background: {BAR}; }}
    QCheckBox::indicator:checked {{ background: {TEAL}; border-color: {TEAL}; image: url("{check}"); }}
    QCheckBox::indicator:disabled {{ border-color: {FAINT}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {FAINT}; border-radius: 4px; min-height: 30px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {FAINT}; border-radius: 4px; min-width: 30px; margin: 2px; }}
    QScrollBar::handle:hover {{ background: {MUTED}; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
    QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {TEAL}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: white; width: 16px; margin: -7px 0; border-radius: 8px; }}
    QStatusBar {{ background: {BAR}; color: {MUTED}; }}
    """


def label(text: str = "", name: str = "") -> QLabel:
    """이름(스타일)을 붙인 글자칸."""
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    return widget


def restyle(widget: QWidget, css: str) -> None:
    """스타일이 바뀔 때만 넣는다. setStyleSheet는 같은 값이어도 그 위젯과 자식 전체를 다시 그리는 비싼 작업
    (12/15 현장 PC: 트리거마다 화면 갱신에서 약 0.3초 → 신호→회신이 늦어짐)."""
    if widget.styleSheet() != css:
        widget.setStyleSheet(css)
