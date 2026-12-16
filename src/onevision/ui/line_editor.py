"""라인 편집 (12/14 사용자: 다음 시험판에 바로 넣기). 검사 설정 화면 → [라인 편집] (비밀번호 두 단계).

기존 편집기(vision_개선 ui/editor.py · viewer.py · path_edit.py)의 라인 편집과 같은 조작을 작업자용으로 줄였다:
- 기준사진 위에 라인(띠)을 초록으로, 번호 L1… 을 가운데에. 누르면 고름 → 주황 테두리, 양 끝 점, 폭 손잡이(흰 네모).
- 끝 점을 끌면 시작·끝 이동, 흰 네모를 끌면 폭, 띠를 끌면 라인 전체 이동 (1 px 단위). 방향키 1 px, Shift+방향키 10 px.
- [새 라인]: 사진에서 시작점·끝점을 차례로 누름. [복제] · [지우기] · [▲][▼] 순서 (= 결과 L 번호).
- 라인별 판정 기준: 판정 켬/끔, 덮임 최소 %, 허용 감소 %p, 최대 끊김 px (비우면 공통 값).
- 휠 = 확대·축소, 빈 곳을 끌거나 오른쪽 버튼으로 끌면 화면 이동. [맞춤].
- [미리 검사]: 고친 라인으로 사진 한 장을 검사해 결과 그림·판정을 본다 (기록·저장·PLC 없음).
- [저장]: 비밀번호 두 단계 → 다음 리비전 파일 (예: r2 → r3)로 저장. 예전 리비전은 그대로 남는다.
  저장하면 다음 트리거부터 새 리비전으로 검사한다 (프로그램 번호마다 마지막 리비전, v16과 같음).
12/15 사용자: 이 화면이 레시피 편집 화면. 금지 영역(keep_out)도 라인처럼 그리기·옮기기·크기·회전·삭제
([+ 금지 영역 추가], [금지 영역 표시]). 오른쪽 [판정 설정] 탭: 검사 순서(고정, 보기만),
페이스트 밝기(기준 이미지에서 잰 값 + 밝기 여유,
[분류 표시]로 범위 안 화소를 색칠), 공통 판정 기준, 금지 영역 판정. 보정 파일(px→mm)은 참고값이라 넣지 않았다.
"""

import math
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QShortcut,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from onevision.application.events import EventLog
from onevision.application.program_list import ProgramEntry
from onevision.application.recipe_draft import RecipeDraft, spec_of
from onevision.devices.file_camera import image_format, read_image
from onevision.domain.calibration import calibration_versions
from onevision.domain.context import ExecutionContext
from onevision.domain.errors import DomainError
from onevision.domain.event import EventKind
from onevision.domain.frame import FrameRef
from onevision.domain.geometry import BeadPath, PartRegion, PathSegment, RectROI, line_groups, line_names
from onevision.domain.status import Judgment
from onevision.engine.recipe import Registry
from onevision.engine.runner import Engine
from onevision.storage.recipe_file import ImageRef, load_recipe
from onevision.tools.coverage import line_pixels, measure_baseline
from onevision.tools.locate import find_rim_outline
from onevision.ui import path_math, popup, theme
from onevision.ui.password import Guard, LockButton
from onevision.ui.run_page import card
from onevision.ui.summary import summarize
from onevision.ui.theme import label
from onevision.ui.widgets import (
    CIRCLED,
    CircleNumber,
    HelpButton,
    JudgmentTag,
    StepBox,
    arrow_icon,
    plus_icon,
    to_qimage,
)

COVER_TOOL = "coverage"
ALIGN_TOOL = "image_align"
# 위치 맞추기 탭 (12/16 사용자): 정렬 설정 값. 맞추는 방법에 따라 쓰는 값만 보임 (키는 image_align 설정)
# 12/16 사용자: 범용(부품 영역)이 기본 → 평소 보이는 값은 최소한. 나머지는 접힌 [고급] 칸
ALIGN_COMMON = ("min_score", "match_scale", "scale_change_max")
ALIGN_MORE = ("scale_nominal", "place_comp_x", "place_comp_y")
ALIGN_RIM = (
    "edge_strength",
    "max_angle",
    "border_width",
    "rim_outline",
    "rim_first",
    "wide_search",
    "fine_half",
    "skip_fine_score",
    "outline_ng",
)
ALIGN_REGION = ("region_turn",)
RIM_INSET = 90  # [테두리로 채우기]: 테두리 안쪽 이 폭(px)만 남기고 가운데는 제외 (면마다 다른 안쪽 무늬)
LIMITS = (
    ("line_ok_min", "최소 도포율 (%)"),
    ("line_drop_max", "기준 대비 허용 감소 (%p)"),
    ("gap_max", "최대 끊김 (px)"),
)
# 판정 설정 탭 (12/15 사용자): (키, 이름, 설명). 모두 레시피 도포율 단계 설정 값 (저장 = 새 리비전)
PASTE_KEYS = (
    (
        "range_margin",
        "밝기 여유",
        "기준 이미지 페이스트 밝기 ± 이 값까지 페이스트로 봄 (바닥과의 가운데는 넘지 않음)",
    ),
    ("cover_min", "단면 덮임 기준 (%)", "라인을 가로지른 한 줄(1 px)에서 페이스트가 이 % 이상이면 '덮임'"),
    (
        "bright_change_max",
        "허용 밝기 변화 (%)",
        "사진 밝기가 기준 이미지보다 이만큼 넘게 다르면 검사 불가",
    ),
)
MANUAL_RANGE_KEYS = (
    ("range_low", "페이스트 밝기 아래", "이 밝기 이상 ~ 위 밝기 이하인 화소를 페이스트로 봄 (그래프 경계를 끌어도 됨)"),
    ("range_high", "페이스트 밝기 위", "이 밝기 이하까지 페이스트 (그래프 경계를 끌어도 됨)"),
)
JUDGE_KEYS = (
    ("line_drop_max", "기준 대비 허용 감소 (%p)", "라인 도포율이 기준 이미지의 그 라인 도포율 − 이 값보다 낮으면 NG"),
    ("gap_max", "최대 끊김 (px)", "덮이지 않은 단면이 이 길이보다 길게 이어지면 NG"),
)
ZONE_KEYS = (("keep_out_max", "금지 영역 허용 (%)", "금지 영역 안 페이스트가 기준 이미지 + 이 %를 넘으면 NG"),)
# 검사 순서 표시 (12/15 사용자: 지금은 고정, 나중에 검사 설정에서 단계를 고를 수 있게 → 단계마다 칸으로 보여 줌)
STEP_NAMES = {
    "gray": ("흑백 변환", "컬러·흑백 사진을 흑백 밝기(0~255)로"),
    "image_align": ("위치 맞추기", "기준 이미지에 맞춰 이동·회전 (정렬)"),
    "coverage": ("도포율 판정", "라인별 도포율·끊김, 금지 영역"),
}
GRAB_PX = 9  # 손잡이를 잡는 거리 (화면 px)
ZONE_ROLE = int(Qt.ItemDataRole.UserRole) + 1  # 목록 줄이 금지 영역이면 번호
ZONE_COLOR = "#ef4444"  # 금지 영역 (빨강)
REGION_COLOR = "#f5a524"  # 부품 영역 (주황)
EDITOR_HELP = [  # 12/15 사용자: 화면 아래 안내 줄 → [도움말]
    ("클릭", "라인·금지 영역 고르기 (라인을 누르면 그 묶음 전체)"),
    ("■ 끌기", "변·모서리 늘이기 (반대쪽은 고정)"),
    ("● 끌기", "회전"),
    ("띠 끌기", "위치 옮기기"),
    ("방향키", "1 px 옮기기 (Shift 누르고 10 px)"),
    ("휠", "확대·축소 (끝까지 축소하면 전체 보기)"),
    ("빈 곳 끌기", "화면 옮기기"),
    ("Ctrl+Z / Ctrl+Y", "되돌리기 / 다시 하기"),
    ("표의 단위", "px = 이미지 화소(점) 수 · 위치 = 이미지 왼쪽 위 기준 · 기울기 0° = 가로, 90° = 세로"),
    ("분류 표시", "페이스트로 보는 밝기 범위 안 화소 = 하늘색, 라인 안인데 범위 밖 = 노랑"),
    ("저장", "값을 바꾸면 [시험 검사]로 확인한 뒤 저장. 저장하면 새 리비전이 되고 이전 파일은 남음"),
]
PASTE_RGBA = (56, 189, 248, 150)  # 분류 표시: 페이스트로 보는 화소 (하늘색)
FLOOR_RGBA = (250, 204, 21, 130)  # 분류 표시: 라인 안인데 페이스트가 아닌 화소 (노랑)


class LineCanvas(QWidget):
    """사진 + 라인. 좌표는 사진 픽셀. 고른 것 = 띠 범위 (a, b): 라인 전체(묶음) 또는 분할 하나."""

    picked = Signal(int)  # 누른 띠 번호 (-1 = 없음)
    edited = Signal(int, int, object)  # 끌기를 끝냄 (a, b, 범위 전체 직사각형 PathSegment)
    drawn = Signal(object)  # 새 라인 (PathSegment)
    zone_picked = Signal(int)  # 누른 금지 영역 번호
    zone_edited = Signal(int, object)  # 금지 영역 끌기를 끝냄 (번호, RectROI)
    zone_drawn = Signal(object)  # 새 금지 영역 (RectROI)
    region_edited = Signal(object)  # 부품 영역 꼭짓점을 끌어 고침 (PartRegion)
    region_drawn = Signal(str, object)  # 새로 그린 다각형 ("outer" | "hole", 점 목록)
    hole_picked = Signal(int)  # 누른 제외 영역 번호 (-1 = 없음)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(400, 300)
        self.pixmap: QPixmap | None = None
        self.path: BeadPath | None = None
        self.sel: tuple[int, int] | None = None
        self.show_lines = True
        self.show_zones = True
        self.zone_sel: int | None = None  # 고른 금지 영역 (라인 sel과 동시에 고르지 않음)
        self.draw_kind = "line"  # 그리기: line | zone
        self.overlay: QPixmap | None = None  # 분류 표시 (범위 안 화소 색칠)
        self.scale = 1.0
        self.offset = QPointF(0, 0)
        self.draw_mode = False
        self._start: tuple[float, float] | None = None  # 새 라인 드래그 시작점
        self._drag: tuple[path_math.Grip, PathSegment, float, float] | None = None
        self._pan: tuple[QPointF, QPointF] | None = None
        self._preview: PathSegment | None = None
        self._mouse = QPointF()
        self._auto_fit = True  # 확대·이동 전까지는 창 크기에 맞춤
        # 위치 맞추기 탭 (12/16): 부품 영역만 보이고 고침. 점을 하나씩 찍어 다각형으로 그림
        self.region: PartRegion | None = None
        self.region_mode = False
        self.show_region = True  # 시험 검사 결과를 보일 때는 영역을 겹쳐 그리지 않음
        self.region_draw = ""  # 그리는 중: "" | outer | hole
        self.hole_sel: int | None = None
        self._points: list[tuple[float, float]] = []
        self._vertex: tuple[int, int] | None = None  # 끄는 꼭짓점 (-1 = 바깥, 0.. = 제외 영역, 점 번호)
        self._region_preview: PartRegion | None = None

    def set_image(self, image: npt.NDArray[np.uint8] | None, fit: bool = False) -> None:
        self.pixmap = QPixmap.fromImage(to_qimage(image)) if image is not None else None
        if fit:
            self.fit()
        self.update()

    def resizeEvent(self, e: QResizeEvent) -> None:
        super().resizeEvent(e)
        if self._auto_fit:
            self.fit()

    def fit(self) -> None:
        self._auto_fit = True
        if self.pixmap is None or self.width() <= 0:
            return
        self.scale = min(self.width() / self.pixmap.width(), self.height() / self.pixmap.height())
        self.offset = QPointF(
            (self.width() - self.pixmap.width() * self.scale) / 2,
            (self.height() - self.pixmap.height() * self.scale) / 2,
        )
        self.update()

    def fit_scale(self) -> float:
        if self.pixmap is None or self.pixmap.width() <= 0 or self.pixmap.height() <= 0:
            return 1.0
        return min(self.width() / self.pixmap.width(), self.height() / self.pixmap.height())

    def _clamp_view(self) -> None:
        """12/15 사용자: 사진이 통째로 밀려나지 않게. 맞춤 크기보다 작게 못 줄이고, 화면보다 작은 쪽은 가운데,
        큰 쪽은 사진 가장자리 밖(빈 곳)이 보이지 않게 이동을 막는다."""
        if self.pixmap is None:
            return
        self.scale = max(self.scale, self.fit_scale())
        w, h = self.pixmap.width() * self.scale, self.pixmap.height() * self.scale
        x = (self.width() - w) / 2 if w <= self.width() else min(0.0, max(self.offset.x(), self.width() - w))
        y = (self.height() - h) / 2 if h <= self.height() else min(0.0, max(self.offset.y(), self.height() - h))
        self.offset = QPointF(x, y)

    def to_image(self, p: QPointF) -> tuple[float, float]:
        return (p.x() - self.offset.x()) / self.scale, (p.y() - self.offset.y()) / self.scale

    def to_screen(self, x: float, y: float) -> QPointF:
        return QPointF(x * self.scale + self.offset.x(), y * self.scale + self.offset.y())

    def unit(self) -> PathSegment | None:
        """고른 범위 전체 직사각형 (손잡이 기준). 금지 영역을 골랐으면 그 사각형을 띠로."""
        if self.path is not None and self.zone_sel is not None and self.zone_sel < len(self.path.keep_out):
            return path_math.zone_band(self.path.keep_out[self.zone_sel])
        if self.path is None or self.sel is None or self.sel[1] > len(self.path.segments):
            return None
        return path_math.unit(self.path, *self.sel)

    def _shown_path(self) -> BeadPath | None:
        if self.path is not None and self.zone_sel is not None and self._preview is not None:
            zone = self.path.keep_out[self.zone_sel]
            return path_math.set_zone(self.path, self.zone_sel, path_math.band_zone(self._preview, zone))
        if self.path is not None and self.sel is not None and self._preview is not None:
            return path_math.set_unit(self.path, *self.sel, self._preview)
        return self.path

    # ── 그리기 ──
    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.IMAGE_BG))
        if self.pixmap is None:
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "기준 이미지 없음")
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.scale < 1)
        target = QRectF(
            self.offset,
            QPointF(
                self.offset.x() + self.pixmap.width() * self.scale, self.offset.y() + self.pixmap.height() * self.scale
            ),
        )
        p.drawPixmap(target, self.pixmap, QRectF(self.pixmap.rect()))
        if self.overlay is not None:
            p.drawPixmap(target, self.overlay, QRectF(self.overlay.rect()))
        if self.region_mode:
            self._paint_region(p)
            return
        path = self._shown_path()
        if self.show_lines and path is not None:
            names = line_names(path.segments)
            for i, seg in enumerate(path.segments):
                chosen = self.sel is not None and self.sel[0] <= i < self.sel[1]
                self._draw_segment(p, seg, names[i], chosen)
            if self.sel is not None and self.sel[1] <= len(path.segments):
                self._draw_handles(p, path_math.unit(path, *self.sel))
        if self.show_zones and path is not None:
            for k, zone in enumerate(path.keep_out):
                self._draw_zone(p, zone, k, k == self.zone_sel)
            if self.zone_sel is not None and self.zone_sel < len(path.keep_out):
                self._draw_handles(p, path_math.zone_band(path.keep_out[self.zone_sel]))
        if self.draw_mode and self._start is not None:
            self._draw_new(p)

    def _draw_new(self, p: QPainter) -> None:
        """드래그 중인 새 라인: 직사각형(= 검사 영역)을 그대로 보여줌. 긴 쪽이 라인 방향."""
        assert self._start is not None
        a = self.to_screen(*self._start)
        bx, by = self.to_image(self._mouse)
        if self.draw_kind == "zone":
            self._draw_new_zone(p, a, bx, by)
            return
        band = path_math.from_box(self._start[0], self._start[1], bx, by)
        fill = QColor(theme.WARN)
        fill.setAlpha(60)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(QColor(theme.WARN), 2))
        p.drawRect(QRectF(a, self._mouse).normalized())
        if band is not None:
            p.setPen(QPen(QColor(theme.WARN), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(self.to_screen(band.x1, band.y1), self.to_screen(band.x2, band.y2))
            p.setPen(QColor("white"))
            p.setFont(theme.font(11, bold=True))
            p.drawText(
                QRectF(self._mouse.x() + 12, self._mouse.y() + 8, 220, 20),
                Qt.AlignmentFlag.AlignLeft,
                f"길이 {band.length:.0f} · 폭 {band.width:.0f} px",
            )

    def _draw_new_zone(self, p: QPainter, a: QPointF, bx: float, by: float) -> None:
        assert self._start is not None
        fill = QColor(ZONE_COLOR)
        fill.setAlpha(60)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(QColor(ZONE_COLOR), 2, Qt.PenStyle.DashLine))
        p.drawRect(QRectF(a, self._mouse).normalized())
        p.setPen(QColor("white"))
        p.setFont(theme.font(11, bold=True))
        w, h = abs(bx - self._start[0]), abs(by - self._start[1])
        p.drawText(
            QRectF(self._mouse.x() + 12, self._mouse.y() + 8, 220, 20),
            Qt.AlignmentFlag.AlignLeft,
            f"가로 {w:.0f} · 세로 {h:.0f} px",
        )

    def _draw_zone(self, p: QPainter, zone: RectROI, k: int, chosen: bool) -> None:
        """금지 영역: 빨간 점선 + 빗금 (라인과 구별). 고르면 주황."""
        poly = QPolygonF([self.to_screen(x, y) for x, y in zone.corners()])
        color = QColor("#f59e0b" if chosen else ZONE_COLOR)
        fill = QColor(color)
        fill.setAlpha(0 if self.overlay is not None else 55)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(color, 2 if chosen else 1.5, Qt.PenStyle.DashLine))
        p.drawPolygon(poly)
        if self.overlay is not None:
            self._zone_label(p, zone, k)
            return
        hatch = QColor(color)
        hatch.setAlpha(140)
        p.setBrush(QBrush(hatch, Qt.BrushStyle.BDiagPattern))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(poly)
        self._zone_label(p, zone, k)

    def _zone_label(self, p: QPainter, zone: RectROI, k: int) -> None:
        mid = self.to_screen(zone.cx, zone.cy)
        p.setPen(QColor("white"))
        p.setFont(theme.font(max(9, min(15, int(11 * self.scale + 5))), bold=True))
        p.drawText(QRectF(mid.x() - 40, mid.y() - 10, 80, 20), Qt.AlignmentFlag.AlignCenter, f"금지{k + 1}")

    def _draw_segment(self, p: QPainter, s: PathSegment, name: str, chosen: bool) -> None:
        poly = QPolygonF([self.to_screen(x, y) for x, y in s.corners()])
        off = not s.inspect
        fill = QColor("#f59e0b" if chosen else (theme.MUTED if off else "#2fbf71"))
        fill.setAlpha(0 if self.overlay is not None else (60 if chosen else 70))
        p.setBrush(QBrush(fill))
        p.setPen(QPen(QColor("#f59e0b" if chosen else (theme.MUTED if off else "#2fbf71")), 2 if chosen else 1))
        p.drawPolygon(poly)
        mid = self.to_screen((s.x1 + s.x2) / 2, (s.y1 + s.y2) / 2)
        p.setPen(QColor("white"))
        p.setFont(theme.font(max(9, min(15, int(11 * self.scale + 5))), bold=True))
        p.drawText(QRectF(mid.x() - 30, mid.y() - 10, 60, 20), Qt.AlignmentFlag.AlignCenter, name)

    def _draw_handles(self, p: QPainter, whole: PathSegment) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#f59e0b"), 2.5))
        p.drawPolygon(QPolygonF([self.to_screen(x, y) for x, y in whole.corners()]))
        p.setBrush(QColor("white"))
        p.setPen(QPen(QColor("#f59e0b"), 1.5))
        for x, y in path_math.handles(whole).values():  # 네 변 가운데 + 네 모서리 = 흰 네모
            h = self.to_screen(x, y)
            p.drawRect(QRectF(h.x() - 5, h.y() - 5, 10, 10))
        # 회전 손잡이: 옆변 가운데에서 바깥으로 막대 + 둥근 손잡이 (끌면 가운데 기준으로 돌아감)
        side = self.to_screen(*path_math.handles(whole)[path_math.Grip.SIDE_A])
        knob = self.to_screen(*path_math.rotate_handle(whole))
        p.setPen(QPen(QColor("#f59e0b"), 1.5))
        p.drawLine(side, knob)
        p.setBrush(QColor("#f59e0b"))
        p.setPen(QPen(QColor("white"), 1.5))
        p.drawEllipse(knob, 7, 7)
        p.setPen(QPen(QColor("white"), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(knob.x() - 4, knob.y() - 4, 8, 8), 30 * 16, 270 * 16)

    # ── 부품 영역 (위치 맞추기 탭) ──
    def _paint_region(self, p: QPainter) -> None:
        """부품 영역 = 주황 테두리 + 옅은 채움, 제외 영역 = 빨간 점선 + 빗금. 꼭짓점 = 흰 네모."""
        region = (self._region_preview or self.region) if self.show_region else None
        if self.path is not None and self.show_lines and self.show_region:  # 라인은 흐리게 (자리 참고용)
            for seg in self.path.segments:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(47, 191, 113, 110), 1))
                p.drawPolygon(QPolygonF([self.to_screen(x, y) for x, y in seg.corners()]))
        if region is not None:
            area = QPainterPath()
            area.setFillRule(Qt.FillRule.OddEvenFill)
            area.addPolygon(QPolygonF([self.to_screen(x, y) for x, y in region.outer]))
            area.closeSubpath()
            for hole in region.holes:
                area.addPolygon(QPolygonF([self.to_screen(x, y) for x, y in hole]))
                area.closeSubpath()
            fill = QColor(REGION_COLOR)
            fill.setAlpha(55)
            p.fillPath(area, fill)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(REGION_COLOR), 2.5))
            p.drawPolygon(QPolygonF([self.to_screen(x, y) for x, y in region.outer]))
            for k, hole in enumerate(region.holes):
                poly = QPolygonF([self.to_screen(x, y) for x, y in hole])
                chosen = k == self.hole_sel
                color = QColor("#f59e0b" if chosen else ZONE_COLOR)
                hatch = QColor(color)
                hatch.setAlpha(120)
                p.setBrush(QBrush(hatch, Qt.BrushStyle.BDiagPattern))
                p.setPen(QPen(color, 2.5 if chosen else 1.8, Qt.PenStyle.DashLine))
                p.drawPolygon(poly)
                mid = poly.boundingRect().center()
                p.setPen(QColor("white"))
                p.setFont(theme.font(12, bold=True))
                p.drawText(QRectF(mid.x() - 50, mid.y() - 10, 100, 20), Qt.AlignmentFlag.AlignCenter, f"제외{k + 1}")
            if not self.region_draw:
                p.setBrush(QColor("white"))
                p.setPen(QPen(QColor(REGION_COLOR), 1.5))
                for poly_points in (region.outer, *region.holes):
                    for x, y in poly_points:
                        h = self.to_screen(x, y)
                        p.drawRect(QRectF(h.x() - 5, h.y() - 5, 10, 10))
        if self.region_draw:
            color = QColor(REGION_COLOR if self.region_draw == "outer" else ZONE_COLOR)
            points = [self.to_screen(x, y) for x, y in self._points] + [self._mouse]
            p.setPen(QPen(color, 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(QPolygonF(points))
            p.setBrush(QColor("white"))
            p.setPen(QPen(color, 1.5))
            for k, pt in enumerate(points[:-1]):
                r = 7 if k == 0 else 5  # 첫 점은 크게 (누르면 닫힘)
                p.drawEllipse(pt, r, r)

    def _vertex_at(self, x: float, y: float) -> tuple[int, int] | None:
        region = self.region
        if region is None:
            return None
        tol = GRAB_PX / self.scale
        best: tuple[float, tuple[int, int]] | None = None
        for k, poly in enumerate((region.outer, *region.holes)):
            for i, (vx, vy) in enumerate(poly):
                d = math.hypot(x - vx, y - vy)
                if d <= tol and (best is None or d < best[0]):
                    best = (d, (k - 1, i))
        return best[1] if best is not None else None

    def _hole_at(self, x: float, y: float) -> int | None:
        if self.region is None:
            return None
        for k, hole in enumerate(self.region.holes):
            poly = np.array(hole, np.float32)
            if cv2.pointPolygonTest(poly, (float(x), float(y)), False) >= 0:
                return k
        return None

    def start_region_draw(self, kind: str) -> None:
        self.region_draw = kind
        self._points = []
        self.setCursor(Qt.CursorShape.CrossCursor if kind else Qt.CursorShape.ArrowCursor)
        self.update()

    def _finish_region_draw(self) -> None:
        kind, points = self.region_draw, list(self._points)
        self.start_region_draw("")
        if len(points) >= 3:
            self.region_drawn.emit(kind, points)

    def _region_press(self, x: float, y: float) -> bool:
        """위치 맞추기 탭에서 왼쪽 누름. 처리했으면 True (아니면 화면 이동)."""
        if self.region_draw:
            if len(self._points) >= 3:
                fx, fy = self._points[0]
                if math.hypot(x - fx, y - fy) <= GRAB_PX * 1.5 / self.scale:
                    self._finish_region_draw()
                    return True
            self._points.append((round(x, 1), round(y, 1)))
            self.update()
            return True
        vertex = self._vertex_at(x, y)
        if vertex is not None:
            self._vertex = vertex
            self._region_preview = None
            return True
        hole = self._hole_at(x, y)
        self.hole_sel = hole
        self.hole_picked.emit(-1 if hole is None else hole)
        self.update()
        return False

    def _region_drag(self, x: float, y: float) -> None:
        if self._vertex is None or self.region is None or self.pixmap is None:
            return
        k, i = self._vertex
        x = min(max(x, 0.0), float(self.pixmap.width()))
        y = min(max(y, 0.0), float(self.pixmap.height()))
        polys = [list(self.region.outer), *(list(h) for h in self.region.holes)]
        polys[k + 1][i] = (round(x, 1), round(y, 1))
        self._region_preview = PartRegion(tuple(polys[0]), tuple(tuple(h) for h in polys[1:]))
        self.update()

    def _region_release(self) -> None:
        preview, self._region_preview, self._vertex = self._region_preview, None, None
        if preview is not None and preview != self.region:
            self.region_edited.emit(preview)
        self.update()

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if self.region_mode and self.region_draw and len(self._points) >= 3:
            self._finish_region_draw()
            return
        super().mouseDoubleClickEvent(e)

    # ── 마우스 ──
    def _grip_at(self, x: float, y: float) -> path_math.Grip | None:
        whole = self.unit()
        if whole is None:
            return None
        rx, ry = path_math.rotate_handle(whole)
        if math.hypot(x - rx, y - ry) <= GRAB_PX * 1.4 / self.scale:
            return path_math.Grip.ROTATE
        tol = min(GRAB_PX / self.scale, whole.width * 0.4)  # 좁은 라인은 가운데를 잡으면 이동이 되게
        grip, (hx, hy) = min(path_math.handles(whole).items(), key=lambda g: math.hypot(x - g[1][0], y - g[1][1]))
        if math.hypot(x - hx, y - hy) <= tol:
            return grip
        d, _t = path_math.distance_to_line(whole, x, y)
        return path_math.Grip.BODY if d <= whole.width / 2 else None

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.setFocus()
        pos = e.position()
        if e.button() == Qt.MouseButton.RightButton and self.region_mode and self.region_draw:
            if self._points:
                self._points.pop()  # 오른쪽 버튼 = 마지막 점 취소
            else:
                self.start_region_draw("")
            self.update()
            return
        if e.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            if self.draw_mode and self._start is not None:
                self._start = None  # 그리던 것 취소
                self.update()
                return
            self._pan = (pos, QPointF(self.offset))
            return
        if e.button() != Qt.MouseButton.LeftButton or self.pixmap is None:
            return
        x, y = self.to_image(pos)
        if self.region_mode:
            if not self._region_press(x, y):
                self._pan = (pos, QPointF(self.offset))
            return
        if self.draw_mode:  # 누른 채 끌어서 직사각형
            self._start = (round(x), round(y))
            self._mouse = pos
            self.update()
            return
        grip = self._grip_at(x, y)
        if grip is None:
            zone = path_math.hit_zone(self.path, x, y) if self.show_zones else None
            found = path_math.hit(self.path, x, y, GRAB_PX / self.scale, None) if self.show_lines else None
            if zone is not None:  # 금지 영역은 라인 사이에 놓이므로 먼저 (사각형 안을 눌렀을 때만)
                self.zone_picked.emit(zone)
            elif found is not None:
                self.picked.emit(found[0])  # 페이지가 sel을 정함 (라인 전체)
            else:
                self.picked.emit(-1)
                self._pan = (pos, QPointF(self.offset))
                return
            grip = path_math.Grip.BODY
        whole = self.unit()
        if whole is not None:
            self._drag = (grip, whole, x, y)
            self._preview = None
        self.update()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        pos = e.position()
        self._mouse = pos
        if self._pan is not None:
            start, offset = self._pan
            self.offset = offset + (pos - start)
            self._auto_fit = False
            self._clamp_view()
            self.update()
            return
        if self.region_mode:
            x, y = self.to_image(pos)
            if self._vertex is not None:
                self._region_drag(x, y)
                return
            if self.region_draw:
                self.update()
                return
            self.setCursor(
                Qt.CursorShape.CrossCursor if self._vertex_at(x, y) is not None else Qt.CursorShape.ArrowCursor
            )
            return
        if self._drag is not None:
            grip, whole, x0, y0 = self._drag
            x, y = self.to_image(pos)
            free = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
            self._preview = path_math.drag(whole, grip, x - x0, y - y0, free)
            self.update()
            return
        if self.draw_mode:
            self.setCursor(Qt.CursorShape.CrossCursor)
            self.update()
            return
        x, y = self.to_image(pos)
        near = self._grip_at(x, y)
        shape = Qt.CursorShape.ArrowCursor
        if near is path_math.Grip.BODY:
            shape = Qt.CursorShape.SizeAllCursor
        elif near is path_math.Grip.ROTATE:
            shape = Qt.CursorShape.OpenHandCursor
        elif near is not None:
            shape = Qt.CursorShape.CrossCursor
        elif (self.show_lines and path_math.hit(self.path, x, y, GRAB_PX / self.scale, None) is not None) or (
            self.show_zones and path_math.hit_zone(self.path, x, y) is not None
        ):
            shape = Qt.CursorShape.PointingHandCursor
        self.setCursor(shape)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        self._pan = None
        if self.region_mode:
            if self._vertex is not None:
                self._region_release()
            return
        if self.draw_mode and self._start is not None and e.button() == Qt.MouseButton.LeftButton:
            x, y = self.to_image(e.position())
            start, self._start = self._start, None
            if self.draw_kind == "zone":
                zone = path_math.zone_from_box(start[0], start[1], x, y)
                if zone is not None:
                    self.zone_drawn.emit(zone)
                self.update()
                return
            band = path_math.from_box(start[0], start[1], x, y)
            if band is not None:
                self.drawn.emit(band)
            self.update()
            return
        if self._drag is not None:
            whole = self._drag[1]
            preview, self._preview, self._drag = self._preview, None, None
            if preview is not None and preview != whole:
                self._emit_edit(preview)
            self.update()

    def _emit_edit(self, band: PathSegment) -> None:
        if self.zone_sel is not None and self.path is not None and self.zone_sel < len(self.path.keep_out):
            self.zone_edited.emit(self.zone_sel, path_math.band_zone(band, self.path.keep_out[self.zone_sel]))
        elif self.sel is not None:
            self.edited.emit(self.sel[0], self.sel[1], band)

    def wheelEvent(self, e: QWheelEvent) -> None:
        factor = 1.25 if e.angleDelta().y() > 0 else 0.8
        new = min(20.0, max(self.fit_scale(), self.scale * factor))  # 맞춤 크기보다 작게는 안 줄어듦
        pos = e.position()
        x, y = self.to_image(pos)
        self.scale = new
        self._auto_fit = False
        self.offset = QPointF(pos.x() - x * new, pos.y() - y * new)
        self._clamp_view()
        self.update()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        step = 10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        moves = {
            Qt.Key.Key_Left: (-step, 0),
            Qt.Key.Key_Right: (step, 0),
            Qt.Key.Key_Up: (0, -step),
            Qt.Key.Key_Down: (0, step),
        }
        key = Qt.Key(e.key())
        if self.region_mode:
            if key == Qt.Key.Key_Escape and self.region_draw:
                self.start_region_draw("")
            elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.region_draw and len(self._points) >= 3:
                self._finish_region_draw()
            elif key == Qt.Key.Key_Backspace and self._points:
                self._points.pop()
                self.update()
            else:
                super().keyPressEvent(e)
            return
        whole = self.unit()
        if key in moves and whole is not None:
            dx, dy = moves[key]
            self._emit_edit(path_math.drag(whole, path_math.Grip.BODY, dx, dy))
            return
        if key == Qt.Key.Key_Escape and self.draw_mode:
            self._start = None
            self.update()
            return
        super().keyPressEvent(e)


class PasteHistogram(QWidget):
    """기준 이미지 라인 안 화소 밝기 분포 (0~255). 하늘색 = 페이스트로 보는 범위, 점선 = 자동으로 잰 페이스트·바닥.
    직접 입력일 때는 범위 경계를 끌어서 바꿈 (놓을 때 range_dragged)."""

    range_dragged = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(110)
        self.hist: npt.NDArray[np.int64] | None = None
        self.rng: tuple[int, int] | None = None
        self.marks: tuple[float, float] | None = None
        self.editable = False
        self._drag: int | None = None  # 0 = 아래 경계, 1 = 위 경계
        self.setMouseTracking(True)

    def set_data(
        self, hist: npt.NDArray[np.int64] | None, rng: tuple[int, int] | None, base: Any, editable: bool
    ) -> None:
        self.hist, self.rng, self.editable = hist, rng, editable
        self.marks = (float(base.paste), float(base.metal)) if base is not None else None
        self.update()

    def _plot(self) -> QRectF:
        return QRectF(18, 6, self.width() - 36, self.height() - 26)  # 양끝 눈금 숫자(0·255)가 잘리지 않게

    def _x(self, v: float) -> float:
        r = self._plot()
        return r.left() + r.width() * v / 255.0

    def _value(self, x: float) -> int:
        r = self._plot()
        return int(round(min(255.0, max(0.0, (x - r.left()) / r.width() * 255.0))))

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        r = self._plot()
        p.fillRect(r, QColor(theme.IMAGE_BG))
        if self.hist is None or self.hist.max() <= 0:
            p.setPen(QColor(theme.MUTED))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "밝기 분포 없음")
            return
        if self.rng is not None:
            band = QColor(*PASTE_RGBA[:3])
            band.setAlpha(60)
            p.fillRect(
                QRectF(QPointF(self._x(self.rng[0]), r.top()), QPointF(self._x(self.rng[1] + 1), r.bottom())), band
            )
        peak = float(np.sqrt(self.hist.max()))  # 제곱근 눈금: 작은 봉우리도 보이게
        w = r.width() / 256.0
        for v in range(256):
            h = r.height() * float(np.sqrt(self.hist[v])) / peak
            inside = self.rng is not None and self.rng[0] <= v <= self.rng[1]
            p.fillRect(
                QRectF(r.left() + v * w, r.bottom() - h, max(w, 1.0), h),
                QColor(56, 189, 248) if inside else QColor(250, 204, 21),
            )
        p.setFont(theme.font(11))
        if self.marks is not None:
            for value, name in zip(self.marks, ("페이스트", "바닥"), strict=True):
                p.setPen(QPen(QColor("white"), 1, Qt.PenStyle.DashLine))
                p.drawLine(QPointF(self._x(value), r.top()), QPointF(self._x(value), r.bottom()))
                text = f"{name} {value:.0f}"
                box = QRectF(self._x(value) + 4, r.top() + 2, p.fontMetrics().horizontalAdvance(text) + 8, 16)
                p.fillRect(box, QColor(0, 0, 0, 150))  # 막대 위에서도 읽히게
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        if self.rng is not None:
            p.setPen(QPen(QColor(theme.TEAL if not self.editable else "#f59e0b"), 2))
            for edge in (self.rng[0], self.rng[1] + 1):
                p.drawLine(QPointF(self._x(edge), r.top()), QPointF(self._x(edge), r.bottom()))
        p.setPen(QColor(theme.MUTED))
        for v in (0, 64, 128, 192, 255):
            p.drawText(QRectF(self._x(v) - 15, r.bottom() + 2, 30, 16), Qt.AlignmentFlag.AlignCenter, str(v))

    def _edge_at(self, x: float) -> int | None:
        if not self.editable or self.rng is None:
            return None
        d = [abs(x - self._x(self.rng[0])), abs(x - self._x(self.rng[1] + 1))]
        k = 0 if d[0] <= d[1] else 1
        return k if d[k] <= 8 else None

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self._drag = self._edge_at(e.position().x())

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        x = e.position().x()
        if self._drag is not None and self.rng is not None:
            v = self._value(x)
            low, high = self.rng
            self.rng = (min(v, high), high) if self._drag == 0 else (low, max(v - 1, low))
            self.update()
            return
        near = self._edge_at(x) is not None
        self.setCursor(Qt.CursorShape.SizeHorCursor if near else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self._drag is not None and self.rng is not None:
            self._drag = None
            self.range_dragged.emit(*self.rng)


class LineEditorPage(QWidget):
    closed = Signal()
    saved = Signal(str)  # 저장한 파일 이름
    change_reference = Signal(object)  # ProgramEntry → 기준 이미지 바꾸기 화면 (12/15: 레시피 탭에서 옮김)

    def __init__(self, registry: Registry, guard: Guard, events: EventLog, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.registry, self.guard, self.events = registry, guard, events
        self.draft: RecipeDraft | None = None
        self.entry: ProgramEntry | None = None
        self.number = 0
        self.data_root: Path | None = None
        self.node = ""
        self.align_node = ""
        self.reference: npt.NDArray[np.uint8] | None = None
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(14)
        left, left_layout = card("")
        tools = QHBoxLayout()
        self.title_badge = CircleNumber(1, 26)  # 12/15 사용자: 제목 번호 표시 통일 (사진 칸 제목과 같은 배지)
        tools.addWidget(self.title_badge)
        self.title = label("", "title")
        tools.addWidget(self.title, 1)
        self.show_lines = QCheckBox("라인 표시")
        self.show_lines.setChecked(True)
        self.show_lines.toggled.connect(self._toggle_lines)
        self.show_zones = QCheckBox("금지 영역 표시")
        self.show_zones.setChecked(True)
        self.show_zones.toggled.connect(self._toggle_zones)
        self.show_paste = QCheckBox("분류 표시")
        self.show_paste.setToolTip("페이스트로 보는 밝기 범위 안의 화소를 하늘색으로 칠합니다 (기준 이미지)")
        self.show_paste.toggled.connect(self._toggle_paste)
        # 12/15 사용자: 되돌리기·다시 하기는 화살표 버튼 (Ctrl+Z · Ctrl+Y). 화면 맞춤은 뺌 (휠로 축소하면 맞춤 크기)
        self.undo_button = QPushButton()
        self.undo_button.setIcon(arrow_icon(theme.TEXT))
        self.undo_button.setToolTip("되돌리기 (Ctrl+Z)")
        self.undo_button.clicked.connect(self._undo)
        self.redo_button = QPushButton()
        self.redo_button.setIcon(arrow_icon(theme.TEXT, redo=True))
        self.redo_button.setToolTip("다시 하기 (Ctrl+Y)")
        self.redo_button.clicked.connect(self._redo)
        for button in (self.undo_button, self.redo_button):
            button.setIconSize(QSize(22, 22))
            button.setFixedSize(44, 38)
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, self._redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, self._redo)
        self.back_to_ref = QPushButton("기준 이미지")
        self.back_to_ref.clicked.connect(self._show_reference)
        self.change_ref = QPushButton("기준 이미지 바꾸기")
        self.change_ref.setToolTip("새 이미지로 기준 이미지를 바꾸고 라인·금지 영역을 따라 옮깁니다 (비교 후 등록)")
        self.change_ref.clicked.connect(self._change_reference)
        for w in (
            self.undo_button,
            self.redo_button,
            self.show_lines,
            self.show_zones,
            self.show_paste,
            self.back_to_ref,
            self.change_ref,
            HelpButton("레시피 편집 도움말", EDITOR_HELP),
        ):
            tools.addWidget(w)
        left_layout.addLayout(tools)
        self.canvas = LineCanvas()
        self.canvas.picked.connect(self._picked)
        self.canvas.edited.connect(self._edited)
        self.canvas.drawn.connect(self._drawn)
        self.canvas.zone_picked.connect(self._zone_picked)
        self.canvas.zone_edited.connect(self._zone_edited)
        self.canvas.zone_drawn.connect(self._zone_drawn)
        self.canvas.region_drawn.connect(self._region_drawn)
        self.canvas.region_edited.connect(self._region_edited)
        self.canvas.hole_picked.connect(self._hole_picked)
        left_layout.addWidget(self.canvas, 1)
        root.addWidget(left, 3)
        side, side_layout = card("")
        # 12/15 사용자: 오른쪽 위 탭 [라인·금지 영역] [판정 설정]. 시험 검사·저장은 두 탭 공통 (아래)
        side_tabs = QHBoxLayout()
        self.side_group = QButtonGroup(self)
        for i, name in enumerate(("라인·금지 영역", "판정 설정", "위치 맞추기")):
            button = QPushButton(name)
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setStyleSheet(
                "QPushButton#tab { font-size: 15px; font-weight: bold; padding: 6px 16px; }"
                f" QPushButton#tab:checked {{ background: {theme.TEAL}; color: white; border-color: {theme.TEAL}; }}"
            )
            self.side_group.addButton(button, i)
            side_tabs.addWidget(button)
        side_tabs.addStretch(1)
        side_layout.addLayout(side_tabs)
        self.side_stack = QStackedWidget()
        edit_page = QWidget()
        edit_layout = QVBoxLayout(edit_page)
        edit_layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.new_button = QPushButton("라인 추가")
        self.new_button.setObjectName("add")
        self.new_button.setIcon(plus_icon(theme.TEAL))
        self.new_button.setIconSize(QSize(18, 18))
        self.new_button.setCheckable(True)
        self.new_button.toggled.connect(lambda on: self._draw_mode(on, "line"))
        self.zone_button = QPushButton("금지 영역 추가")
        self.zone_button.setObjectName("add")
        self.zone_button.setIcon(plus_icon(ZONE_COLOR))
        self.zone_button.setIconSize(QSize(18, 18))
        self.zone_button.setCheckable(True)
        self.zone_button.toggled.connect(lambda on: self._draw_mode(on, "zone"))
        copy = QPushButton("복제")
        copy.clicked.connect(self._copy)
        remove = QPushButton("삭제")
        remove.setObjectName("danger")
        remove.clicked.connect(self._remove)
        up, down = QPushButton("▲"), QPushButton("▼")
        up.clicked.connect(lambda: self._move(-1))
        down.clicked.connect(lambda: self._move(1))
        for w in (self.new_button, self.zone_button, copy, remove, up, down):
            row.addWidget(w)
        edit_layout.addLayout(row)
        self.draw_note = label("", "muted")
        edit_layout.addWidget(self.draw_note)
        tree = QTreeWidget()
        tree.setColumnCount(6)
        # 12/14 사용자: 중심 X·Y와 단위가 무슨 뜻인지 모름 → 칸 이름에 단위, 아래에 한 줄 설명
        tree.setHeaderLabels(["라인", "가로 위치 (px)", "세로 위치 (px)", "길이 (px)", "폭 (px)", "기울기 (°)"])
        tips = (
            "",
            "라인 가운데 점이 이미지 왼쪽 끝에서 떨어진 거리",
            "라인 가운데 점이 이미지 위쪽 끝에서 떨어진 거리",
            "라인 진행 방향 길이",
            "검사하는 띠의 두께",
            "0° = 가로(→), 90° = 세로(↓), -90° = 세로(↑), 180° = 가로(←)",
        )
        for i, tip in enumerate(tips):
            tree.headerItem().setToolTip(i, tip)
        tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        tree.setRootIsDecorated(True)
        tree.itemSelectionChanged.connect(self._tree_picked)
        tree.itemChanged.connect(self._cell_edited)
        self.tree = tree
        edit_layout.addWidget(tree, 2)
        split_row = QHBoxLayout()
        split_row.addWidget(label("분할 수", "muted"))
        self.split_count = StepBox(1, 50)
        split_row.addWidget(self.split_count)
        self.split_button = QPushButton("같은 길이로 분할")
        self.split_button.clicked.connect(self._split)
        split_row.addWidget(self.split_button)
        self.split_note = label("", "muted")
        split_row.addWidget(self.split_note, 1)
        edit_layout.addLayout(split_row)
        # 라인별 기준
        limits, limits_layout = card("")
        self.limit_title = label("라인 판정 기준", "title")
        limits_layout.addWidget(self.limit_title)
        self.inspect = QCheckBox("판정 사용 (해제 시 측정만)")
        self.inspect.clicked.connect(self._inspect_changed)
        limits_layout.addWidget(self.inspect)
        grid = QGridLayout()
        self.limit_edits: dict[str, QLineEdit] = {}
        for i, (key, name) in enumerate(LIMITS):
            grid.addWidget(label(name, "muted"), i, 0)
            edit = QLineEdit()
            edit.editingFinished.connect(lambda key=key: self._limit_edited(key))
            grid.addWidget(edit, i, 1)
            self.limit_edits[key] = edit
        limits_layout.addLayout(grid)
        edit_layout.addWidget(limits)
        self.side_stack.addWidget(edit_page)
        scroll = QScrollArea()  # 시험 검사 결과 글이 길어져도 판정 설정 칸이 잘리지 않게
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._build_settings())
        self.side_stack.addWidget(scroll)
        align_scroll = QScrollArea()  # 12/16 사용자: 위치 맞추기(정렬) 값도 화면에서 바꿀 수 있게
        align_scroll.setWidgetResizable(True)
        align_scroll.setFrameShape(QFrame.Shape.NoFrame)
        align_scroll.setWidget(self._build_align())
        self.side_stack.addWidget(align_scroll)
        side_layout.addWidget(self.side_stack, 1)
        self.side_group.idClicked.connect(self._side_picked)
        first = self.side_group.button(0)
        if first is not None:
            first.setChecked(True)
        # 미리 검사
        check, check_layout = card("")
        head = QHBoxLayout()
        head.addWidget(label("시험 검사 (기록·PLC 전송 없음)", "title"), 1)
        self.tag = JudgmentTag()
        head.addWidget(self.tag)
        check_layout.addLayout(head)
        buttons = QHBoxLayout()
        on_ref = QPushButton("기준 이미지로 검사")
        on_ref.clicked.connect(lambda: self._try(None))
        on_file = QPushButton("이미지 불러와 검사…")
        on_file.clicked.connect(self._try_file)
        self.clear_button = QPushButton("초기화")
        self.clear_button.setToolTip("시험 검사 결과를 지우고 편집 화면(기준 이미지 + 라인)으로 돌아갑니다")
        self.clear_button.setEnabled(False)
        self.clear_button.clicked.connect(self._clear_try)
        buttons.addWidget(on_ref)
        buttons.addWidget(on_file)
        buttons.addWidget(self.clear_button)
        check_layout.addLayout(buttons)
        self.result_text = label("", "muted")
        self.result_text.setWordWrap(True)
        check_layout.addWidget(self.result_text)
        side_layout.addWidget(check)
        # 12/15 사용자: 닫기가 눈에 안 띔 → 저장 밑에 같은 크기
        self.save_button = LockButton("저장 (새 리비전)", guard, "line_save", "라인 저장")
        self.save_button.setObjectName("primary")
        self.save_button.triggered.connect(self._save)
        close = QPushButton("닫기 (검사 설정으로)")
        close.clicked.connect(self.leave)
        for button in (self.save_button, close):
            button.setMinimumHeight(42)
            side_layout.addWidget(button)
        root.addWidget(side, 2)
        self._filling = False
        self._base: Any = None
        self._base_key: object = None
        self._base_error = ""
        self._range: tuple[int, int] | None = None
        self._hist: npt.NDArray[np.int64] | None = None
        self._showing_try = False

    # ── 판정 설정 탭 ──
    def _build_settings(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)
        self.setting_edits: dict[str, QLineEdit] = {}
        self.setting_labels: dict[str, QWidget] = {}

        def section(title: str) -> QGridLayout:
            box, box_layout = card("")
            box_layout.addWidget(label(title, "title"))
            grid = QGridLayout()
            grid.setColumnStretch(1, 1)
            box_layout.addLayout(grid)
            lay.addWidget(box)
            return grid

        def add_row(grid: QGridLayout, row: int, key: str, name: str, tip: str) -> None:
            name_label = label(name, "muted")
            name_label.setToolTip(tip)
            edit = QLineEdit()
            edit.setToolTip(tip)
            edit.editingFinished.connect(lambda key=key: self._setting_edited(key))
            grid.addWidget(name_label, row, 0)
            grid.addWidget(edit, row, 1)
            self.setting_edits[key] = edit
            self.setting_labels[key] = name_label

        self.steps_grid = section("검사 순서 (지금은 고정 · 나중에 단계 선택 추가)")
        paste = section("페이스트 밝기 범위 (흑백 0 = 검정 ~ 255 = 흰색)")
        # 12/15 사용자: 무엇을 페이스트로 보는지 보이고 직접 정할 수 있게 → 분포 그래프 + 자동/직접
        self.histogram = PasteHistogram()
        self.histogram.range_dragged.connect(self._range_dragged)
        paste.addWidget(self.histogram, 0, 0, 1, 2)
        self.paste_info = label("", "muted")
        self.paste_info.setWordWrap(True)
        paste.addWidget(self.paste_info, 1, 0, 1, 2)
        mode_row = QHBoxLayout()
        self.range_mode = QButtonGroup(self)
        for i, name in enumerate(("자동 (기준 이미지에서 잼)", "직접 입력")):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setObjectName("tab")
            button.setStyleSheet(
                "QPushButton#tab { padding: 5px 12px; }"
                f" QPushButton#tab:checked {{ background: {theme.TEAL}; color: white; border-color: {theme.TEAL}; }}"
            )
            self.range_mode.addButton(button, i)
            mode_row.addWidget(button)
        mode_row.addStretch(1)
        self.range_mode.idClicked.connect(self._range_mode_picked)
        paste.addLayout(mode_row, 2, 0, 1, 2)
        for i, (key, name, tip) in enumerate(MANUAL_RANGE_KEYS + PASTE_KEYS, start=3):
            add_row(paste, i, key, name, tip)
        judge = section("판정 기준 (라인에 따로 정하지 않은 값)")
        for i, (key, name, tip) in enumerate(JUDGE_KEYS):
            add_row(judge, i, key, name, tip)
        zone = section("금지 영역")
        self.use_zone = QCheckBox("금지 영역 판정 사용 (끄면 표시만, 판정 안 함)")
        self.use_zone.clicked.connect(self._use_zone_changed)
        zone.addWidget(self.use_zone, 0, 0, 1, 2)
        for i, (key, name, tip) in enumerate(ZONE_KEYS, start=1):
            add_row(zone, i, key, name, tip)
        lay.addStretch(1)
        return page

    # ── 위치 맞추기 탭 (12/16) ──
    def _build_align(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(10)
        how, how_layout = card("")
        how_layout.addWidget(label("맞추는 방법", "title"))
        row = QHBoxLayout()
        self.align_mode = QButtonGroup(self)
        for i, name in enumerate(("부품 테두리 (자동)", "부품 영역 (직접 지정)")):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setObjectName("tab")
            button.setStyleSheet(
                "QPushButton#tab { padding: 5px 12px; }"
                f" QPushButton#tab:checked {{ background: {theme.TEAL}; color: white; border-color: {theme.TEAL}; }}"
            )
            self.align_mode.addButton(button, i)
            row.addWidget(button)
        row.addStretch(1)
        self.align_mode.idClicked.connect(self._align_mode_picked)
        how_layout.addLayout(row)
        self.align_note = label("", "muted")
        self.align_note.setWordWrap(True)
        how_layout.addWidget(self.align_note)
        lay.addWidget(how)
        region, region_layout = card("")
        self.region_card = region
        region_layout.addWidget(label("부품 영역", "title"))
        buttons = QGridLayout()
        fill = QPushButton("테두리로 채우기")
        fill.setToolTip(f"기준 이미지의 부품 테두리를 찾아 영역으로 넣고, 안쪽 {RIM_INSET} px 밖 가운데는 제외합니다")
        fill.clicked.connect(self._region_from_rim)
        self.redraw_button = QPushButton("영역 다시 그리기")
        self.redraw_button.setCheckable(True)
        self.redraw_button.toggled.connect(lambda on: self._region_draw(on, "outer"))
        self.hole_button = QPushButton("제외 영역 추가")
        self.hole_button.setObjectName("add")
        self.hole_button.setIcon(plus_icon(ZONE_COLOR))
        self.hole_button.setIconSize(QSize(18, 18))
        self.hole_button.setCheckable(True)
        self.hole_button.toggled.connect(lambda on: self._region_draw(on, "hole"))
        self.hole_remove = QPushButton("제외 영역 삭제")
        self.hole_remove.setObjectName("danger")
        self.hole_remove.clicked.connect(self._remove_hole)
        buttons.addWidget(fill, 0, 0)
        buttons.addWidget(self.redraw_button, 0, 1)
        buttons.addWidget(self.hole_button, 1, 0)
        buttons.addWidget(self.hole_remove, 1, 1)
        region_layout.addLayout(buttons)
        self.region_info = label("", "muted")
        self.region_info.setWordWrap(True)
        region_layout.addWidget(self.region_info)
        lay.addWidget(region)
        values, values_layout = card("")
        values_layout.addWidget(label("위치 맞추기 설정", "title"))
        basic = QGridLayout()
        basic.setColumnStretch(1, 1)
        values_layout.addLayout(basic)
        self.more_button = QPushButton("▸ 고급")
        self.more_button.setCheckable(True)
        self.more_button.setStyleSheet("QPushButton { text-align: left; padding: 5px 10px; }")
        self.more_button.toggled.connect(self._toggle_more)
        values_layout.addWidget(self.more_button)
        self.more_box = QWidget()
        more = QGridLayout(self.more_box)
        more.setContentsMargins(0, 0, 0, 0)
        more.setColumnStretch(1, 1)
        self.more_box.setVisible(False)
        values_layout.addWidget(self.more_box)
        self.align_edits: dict[str, QLineEdit] = {}
        self.align_checks: dict[str, QCheckBox] = {}
        self.align_rows: dict[str, tuple[QWidget, ...]] = {}
        try:
            specs = {p.key: p for p in spec_of(self.registry, ALIGN_TOOL).params}
        except DomainError:
            specs = {}
        rows = {"basic": 0, "more": 0}
        for key in (k for k in ALIGN_COMMON + ALIGN_REGION + ALIGN_MORE + ALIGN_RIM if k in specs):
            spec = specs[key]
            where = "basic" if key in ALIGN_COMMON + ALIGN_REGION else "more"
            grid = basic if where == "basic" else more
            r = rows[where]
            rows[where] += 1
            tip = spec.help
            if spec.kind is bool:
                check = QCheckBox(spec.label)
                check.setToolTip(tip)
                check.clicked.connect(lambda on, key=key: self._align_edited(key, on))
                grid.addWidget(check, r, 0, 1, 2)
                self.align_checks[key] = check
                self.align_rows[key] = (check,)
                continue
            unit = {"deg": " (°)", "px": " (px)"}.get(str(getattr(spec.unit, "value", "")), "")
            title = label(spec.label + ("" if "(" in spec.label else unit), "muted")
            title.setToolTip(tip)
            edit = QLineEdit()
            edit.setToolTip(tip)
            edit.setPlaceholderText(f"{spec.minimum:g} ~ {spec.maximum:g}" if spec.minimum is not None else "")
            edit.editingFinished.connect(lambda key=key: self._align_edited(key, None))
            grid.addWidget(title, r, 0)
            grid.addWidget(edit, r, 1)
            self.align_edits[key] = edit
            self.align_rows[key] = (title, edit)
        values_layout.addWidget(label("항목에 마우스를 올리면 설명이 나옵니다", "muted"))
        lay.addWidget(values)
        lay.addStretch(1)
        return page

    def _toggle_more(self, on: bool) -> None:
        self.more_box.setVisible(on)
        self._show_align()

    def _align_config(self) -> dict[str, Any]:
        if self.draft is None or not self.align_node:
            return {}
        step = next(s for s in self.draft.current.steps if s.node_id == self.align_node)
        specs = {p.key: p.default for p in spec_of(self.registry, ALIGN_TOOL).params}
        return specs | dict(step.config)

    def _show_align(self) -> None:
        if self.draft is None:
            return
        button = self.side_group.button(2)
        if button is not None:
            button.setEnabled(bool(self.align_node))
        if not self.align_node:
            return
        c = self._align_config()
        region = self.draft.region_of(self.align_node)
        mode = self.align_mode.button(1 if region is not None else 0)
        if mode is not None:
            mode.setChecked(True)
        if region is None:
            self.align_note.setText(
                "부품의 밝은 테두리(윤곽)를 자동으로 찾아 기준 이미지에 맞춥니다. 테두리가 없거나 다른 모양의 부품은"
                " [부품 영역]으로 바꾸세요."
            )
        else:
            self.align_note.setText(
                "그린 영역 안만 기준 이미지와 비교해 맞춥니다. 바로 전 검사 자리에서 출발하고, 맞지 않으면 넓게"
                " 다시 찾습니다. 지그·배경처럼 부품과 같이 움직이지 않는 곳은 영역에서 빼세요."
            )
        self.region_card.setVisible(region is not None or bool(self.canvas.region_draw))
        if region is None:
            self.region_info.setText("[부품 영역 (직접 지정)]을 고르면 그릴 수 있습니다.")
        elif self.canvas.region_draw:
            what = "부품 영역" if self.canvas.region_draw == "outer" else "제외 영역"
            self.region_info.setText(
                f"{what} 그리기: 꼭짓점을 차례로 클릭 · 첫 점 클릭(또는 더블클릭·Enter) = 완료 ·"
                " 오른쪽 클릭 = 한 점 취소 · Esc = 취소"
            )
        else:
            self.region_info.setText(
                f"꼭짓점 {len(region.outer)}개 · 제외 영역 {len(region.holes)}개."
                " 흰 네모를 끌면 꼭짓점 이동 · 제외 영역을 클릭하면 선택"
            )
        self.hole_remove.setVisible(region is not None and self.canvas.hole_sel is not None)
        shown = ALIGN_COMMON + ALIGN_MORE + (ALIGN_REGION if region is not None else ALIGN_RIM)
        what = "크기 기준 · 놓은 자리 보정" + ("" if region is not None else " · 부품 테두리 방식 값")
        self.more_button.setText(("▾ 고급 (" if self.more_button.isChecked() else "▸ 고급 (") + what + ")")
        for key, widgets in self.align_rows.items():
            for w in widgets:
                w.setVisible(key in shown)
        for key, edit in self.align_edits.items():
            if not edit.hasFocus():
                edit.setText(f"{c.get(key):g}")
        for key, check in self.align_checks.items():
            check.setChecked(bool(c.get(key)))

    def _side_picked(self, index: int) -> None:
        self.side_stack.setCurrentIndex(index)
        on = index == 2
        if not on:
            self.redraw_button.setChecked(False)
            self.hole_button.setChecked(False)
        if on:
            self.new_button.setChecked(False)
            self.zone_button.setChecked(False)
            if self._showing_try:
                self._clear_try()
        self.canvas.region_mode = on
        self.canvas.hole_sel = None
        self._show_align()
        self.canvas.update()

    def _align_edited(self, key: str, on: bool | None) -> None:
        if self.draft is None or not self.align_node:
            return
        spec = next(p for p in spec_of(self.registry, ALIGN_TOOL).params if p.key == key)
        old = self._align_config().get(key)
        try:
            if on is not None:
                value: object = on
            else:
                text = self.align_edits[key].text().strip()
                value = int(float(text)) if spec.kind is int else float(text)
            changed = self.draft.set_params(self.align_node, {spec: value}, f"{spec.label} 변경")
        except (ValueError, DomainError) as e:
            popup.notice(self, "위치 맞추기", f"입력값을 확인하세요.\n{e}")
            self._show_align()
            return
        if changed:
            self.events.add(EventKind.SETTING, "검사 설정", f"레시피 편집: {spec.label} {old} → {value}", "")
            if self.clear_button.isEnabled():
                self._clear_try()
        self._refresh()

    def _rim_region(self) -> PartRegion | None:
        """기준 이미지의 부품 테두리 → 바깥 사각형 + 안쪽 RIM_INSET 밖 가운데 제외."""
        if self.reference is None:
            return None
        gray = np.asarray(
            self.reference if self.reference.ndim == 2 else cv2.cvtColor(self.reference, cv2.COLOR_BGR2GRAY), np.uint8
        )
        found = find_rim_outline(gray, float(self._align_config().get("edge_strength", 120.0)))
        if found is None:
            return None
        cx, cy, w, h, a = found[1]
        outer = cv2.boxPoints(((cx, cy), (w, h), a))
        holes: tuple[tuple[tuple[float, float], ...], ...] = ()
        if w > 3 * RIM_INSET and h > 3 * RIM_INSET:
            inner = cv2.boxPoints(((cx, cy), (w - 2 * RIM_INSET, h - 2 * RIM_INSET), a))
            holes = (tuple((round(float(x), 1), round(float(y), 1)) for x, y in inner),)
        return PartRegion(tuple((round(float(x), 1), round(float(y), 1)) for x, y in outer), holes)

    def _align_mode_picked(self, index: int) -> None:
        if self.draft is None or not self.align_node:
            return
        if index == 0:
            self.canvas.start_region_draw("")
            self.draft.set_region(self.align_node, None, "위치 맞추기: 부품 테두리")
        elif self.draft.region_of(self.align_node) is None:
            region = self._rim_region()
            if region is None:  # 테두리를 못 찾음 → 바로 직접 그리기
                self._refresh()
                self.redraw_button.setChecked(True)
                popup.notice(self, "부품 영역", "부품 테두리를 찾지 못했습니다. 기준 이미지에 영역을 직접 그리세요.")
                return
            self.draft.set_region(self.align_node, region, "위치 맞추기: 부품 영역")
        if self.clear_button.isEnabled():
            self._clear_try()
        self._refresh()

    def _region_from_rim(self) -> None:
        if self.draft is None or not self.align_node:
            return
        region = self._rim_region()
        if region is None:
            popup.notice(self, "부품 영역", "부품 테두리를 찾지 못했습니다. [영역 다시 그리기]로 직접 그리세요.")
            return
        self.draft.set_region(self.align_node, region, "부품 영역: 테두리로 채우기")
        self._refresh()

    def _region_draw(self, on: bool, kind: str) -> None:
        other = self.hole_button if kind == "outer" else self.redraw_button
        if on:
            other.setChecked(False)
            self.canvas.start_region_draw(kind)
        elif self.canvas.region_draw == kind:
            self.canvas.start_region_draw("")
        self._show_align()

    def _region_drawn(self, kind: str, points: object) -> None:
        if self.draft is None or not self.align_node or not isinstance(points, list):
            return
        old = self.draft.region_of(self.align_node)
        polygon = tuple((float(x), float(y)) for x, y in points)
        try:
            if kind == "outer":
                region = PartRegion(polygon, old.holes if old is not None else ())
            elif old is not None:
                region = PartRegion(old.outer, (*old.holes, polygon))
            else:
                return
        except DomainError as e:
            popup.notice(self, "부품 영역", f"영역을 만들 수 없습니다.\n{e}")
            return
        label_text = "부품 영역 다시 그리기" if kind == "outer" else "제외 영역 추가"
        self.draft.set_region(self.align_node, region, label_text)
        self.redraw_button.setChecked(False)
        self.hole_button.setChecked(False)
        self._refresh()

    def _region_edited(self, region: object) -> None:
        if self.draft is None or not self.align_node or not isinstance(region, PartRegion):
            return
        self.draft.set_region(self.align_node, region, "부품 영역 꼭짓점 이동")
        self._refresh()

    def _hole_picked(self, _k: int) -> None:
        self._show_align()

    def _remove_hole(self) -> None:
        k = self.canvas.hole_sel
        if self.draft is None or not self.align_node or k is None:
            return
        old = self.draft.region_of(self.align_node)
        if old is None or k >= len(old.holes):
            return
        region = PartRegion(old.outer, old.holes[:k] + old.holes[k + 1 :])
        self.canvas.hole_sel = None
        self.draft.set_region(self.align_node, region, f"제외{k + 1} 삭제")
        self._refresh()

    def _config(self) -> dict[str, Any]:
        if self.draft is None:
            return {}
        step = next(s for s in self.draft.current.steps if s.node_id == self.node)
        specs = {p.key: p.default for p in spec_of(self.registry, COVER_TOOL).params}
        return specs | dict(step.config)

    def _baseline_range(self) -> tuple[str, tuple[int, int] | None]:
        """(설명 글, 쓰는 페이스트 밝기 범위). 기준 이미지에서 잼 (기준 사진으로 맞추기 켜짐) 또는 손으로 넣은 범위."""
        c, path = self._config(), self.path
        if not c or path is None:
            return "", None
        if not c.get("use_reference"):
            low, high = int(c["range_low"]), int(c["range_high"])
            return f"손으로 정한 범위 {low} ~ {high} 를 페이스트로 봅니다.", (low, high)
        if self.reference is None:
            return "기준 이미지를 읽을 수 없어 밝기를 잴 수 없습니다.", None
        zones = path.keep_out if c.get("use_keep_out") else ()
        fixed = None if c.get("range_auto", True) else (int(c["range_low"]), int(c["range_high"]))
        key = (
            path,
            c.get("range_margin"),
            c.get("blur_sigma"),
            c.get("cover_min"),
            bool(c.get("use_keep_out")),
            fixed,
        )
        if self._base_key != key:
            try:
                self._base = measure_baseline(
                    self.reference,
                    path,
                    zones,
                    float(c["blur_sigma"]),
                    float(c["cover_min"]) / 100.0,
                    int(c["range_margin"]),
                    fixed,
                )
                self._base_error = ""
                inside, _outside = line_pixels(self.reference, path, float(c["blur_sigma"]))
                self._hist = np.bincount(inside.ravel(), minlength=256)[:256]
            except DomainError as e:
                self._base, self._base_error, self._hist = None, str(e), None
            self._base_key = key
        if self._base is None:
            return f"기준 이미지에서 밝기를 잴 수 없습니다: {self._base_error}", None
        b = self._base
        dark = b.paste < b.metal
        if fixed is None:
            how = (
                f"자동: 기준 이미지 라인 안팎 밝기를 둘로 나눔 → 페이스트 {b.paste:.0f}"
                f" ({'어두움' if dark else '밝음'}), 바닥 {b.metal:.0f}."
                f" 페이스트 ± 밝기 여유 {int(c['range_margin'])}, 가운데"
                f" {(b.paste + b.metal) / 2:.0f} 안 넘음"
            )
        else:
            how = f"직접 입력: {b.low} ~ {b.high} (참고: 자동으로 잰 페이스트 {b.paste:.0f}, 바닥 {b.metal:.0f})"
        text = f"밝기 {b.low} ~ {b.high} = 페이스트 (그래프 하늘색 구간)\n{how}" + (
            "\n검사 때는 사진 전체 밝기 비율만큼 범위를 옮김 (밝기 따라가기)" if c.get("bright_follow") else ""
        )
        return text, (b.low, b.high)

    def _show_settings(self) -> None:
        c = self._config()
        if not c:
            return
        self._show_steps()
        use_ref = bool(c.get("use_reference"))
        auto = use_ref and bool(c.get("range_auto", True))
        for key, edit in self.setting_edits.items():
            value = c.get(key)
            edit.setText("" if value is None else f"{value:g}")
            manual = key in ("range_low", "range_high")
            only_ref = key in ("bright_change_max", "line_drop_max")
            if key == "range_margin":
                visible = auto
            elif manual:
                visible = not auto
            else:
                visible = (only_ref and use_ref) or not only_ref
            edit.setVisible(visible)
            self.setting_labels[key].setVisible(visible)
        if not c.get("use_gap"):
            self.setting_edits["gap_max"].setPlaceholderText("끊김 판정 꺼짐")
        self.use_zone.setChecked(bool(c.get("use_keep_out")))
        n = len(self.path.keep_out) if self.path is not None else 0
        self.use_zone.setText(f"금지 영역 판정 사용 (금지 영역 {n}개 · 끄면 표시만, 판정 안 함)")
        text, rng = self._baseline_range()
        self.paste_info.setText(text)
        self._range = rng
        mode = self.range_mode.button(0 if auto else 1)
        if mode is not None:
            mode.setChecked(True)
        for i in (0, 1):
            b = self.range_mode.button(i)
            if b is not None:
                b.setEnabled(use_ref)
        self.histogram.set_data(self._hist, rng, self._base, editable=not auto)
        if self.show_paste.isChecked():
            self._paint_paste()

    def _show_steps(self) -> None:
        """레시피의 검사 단계를 순서대로 한 줄씩: 번호 · 단계 (고르는 칸, 지금은 잠김) · 설명."""
        if self.draft is None:
            return
        steps = [(s.tool_type_id, s.node_id) for s in self.draft.current.steps]
        if getattr(self, "_steps_shown", None) == steps:
            return
        self._steps_shown = steps
        grid = self.steps_grid
        while grid.count():
            item = grid.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.deleteLater()
        for i, (tool, _node) in enumerate(steps):
            name, note = STEP_NAMES.get(tool, (tool, ""))
            badge = CircleNumber(i + 1, 24)
            pick = QComboBox()
            pick.addItem(name)
            pick.setEnabled(False)
            pick.setToolTip("지금은 고정입니다. 나중에 다른 검사 단계를 고를 수 있게 됩니다.")
            grid.addWidget(badge, i, 0)
            grid.addWidget(pick, i, 1)
            grid.addWidget(label(note, "muted"), i, 2)
        grid.setColumnStretch(1, 0)
        grid.setColumnStretch(2, 1)
        add = QPushButton("🔒 단계 추가")  # 12/15 사용자: 잠금 + 자물쇠 표시 (LockButton과 같은 모양)
        add.setEnabled(False)
        add.setToolTip("잠김: 나중에 다른 검사 단계를 넣을 때 풀립니다")
        grid.addWidget(add, len(steps), 1)

    def _setting_edited(self, key: str) -> None:
        if self.draft is None:
            return
        spec = next(p for p in spec_of(self.registry, COVER_TOOL).params if p.key == key)
        text = self.setting_edits[key].text().strip()
        old = self._config().get(key)
        try:
            value: object = int(float(text)) if spec.kind is int else float(text)
            changed = self.draft.set_params(self.node, {spec: value}, f"{spec.label} 변경")
        except (ValueError, DomainError) as e:
            popup.notice(self, "판정 설정", f"입력값을 확인하세요.\n{e}")
            self._show_settings()
            return
        if changed:
            self.events.add(EventKind.SETTING, "검사 설정", f"레시피 편집: {spec.label} {old} → {value}", "")
            if self.clear_button.isEnabled():
                self._clear_try()
        self._refresh()

    def _use_zone_changed(self, on: bool) -> None:
        if self.draft is None:
            return
        spec = next(p for p in spec_of(self.registry, COVER_TOOL).params if p.key == "use_keep_out")
        if self.draft.set_params(self.node, {spec: on}, "금지 영역 판정 사용 변경") and self.clear_button.isEnabled():
            self._clear_try()
        self._refresh()

    def _range_mode_picked(self, index: int) -> None:
        """자동 ↔ 직접 입력. 직접으로 바꿀 때는 지금 자동 범위를 그대로 옮겨 넣어 판정이 바로 바뀌지 않게."""
        if self.draft is None:
            return
        specs = {p.key: p for p in spec_of(self.registry, COVER_TOOL).params}
        values: dict[Any, object] = {specs["range_auto"]: index == 0}
        if index == 1 and self._range is not None:
            values[specs["range_low"]], values[specs["range_high"]] = self._range
        label_text = "페이스트 밝기 자동" if index == 0 else "페이스트 밝기 직접 입력"
        if self.draft.set_params(self.node, values, label_text) and self.clear_button.isEnabled():
            self._clear_try()
        self._refresh()

    def _range_dragged(self, low: int, high: int) -> None:
        if self.draft is None:
            return
        specs = {p.key: p for p in spec_of(self.registry, COVER_TOOL).params}
        values: dict[Any, object] = {specs["range_low"]: low, specs["range_high"]: high}
        if self.draft.set_params(self.node, values, "페이스트 밝기 범위 변경") and self.clear_button.isEnabled():
            self._clear_try()
        self._refresh()

    def _toggle_zones(self, on: bool) -> None:
        self.canvas.show_zones = on
        if not on:
            self.canvas.zone_sel = None
        self.canvas.update()

    def _toggle_paste(self, on: bool) -> None:
        if on:
            self._paint_paste()
        else:
            self.canvas.overlay = None
            self.canvas.update()

    def _paint_paste(self) -> None:
        """분류 표시: 기준 이미지에서 쓰는 밝기 범위 안 화소를 하늘색 반투명으로 (흐림 전 화소 그대로)."""
        if self.reference is None or self._range is None or self.canvas.pixmap is None or self._showing_try:
            self.canvas.overlay = None
            self.canvas.update()
            return
        low, high = self._range
        # 바닥도 어두운 곳이 많아 사진 전체를 칠하면 알아보기 어려움 → 검사하는 곳(라인·금지 영역 안)만 칠함
        area = np.zeros(self.reference.shape, np.uint8)
        path = self.path
        if path is not None:
            shapes = [s.corners() for s in path.segments] + [z.corners() for z in path.keep_out]
            polys = [np.round(np.array(c, np.float64)).astype(np.int32) for c in shapes]
            cv2.fillPoly(area, polys, 1)
        inside = area > 0
        paste = (self.reference >= low) & (self.reference <= high)
        rgba = np.zeros((*paste.shape, 4), np.uint8)
        rgba[inside & paste] = PASTE_RGBA
        rgba[inside & ~paste] = FLOOR_RGBA
        image = QImage(rgba.data, rgba.shape[1], rgba.shape[0], rgba.shape[1] * 4, QImage.Format.Format_RGBA8888)
        self.canvas.overlay = QPixmap.fromImage(image.copy())
        self.canvas.update()

    # ── 열기 ──
    def open(self, number: int, entry: ProgramEntry, data_root: Path) -> bool:
        try:
            recipe = load_recipe(entry.path, self.registry)
        except (DomainError, OSError) as e:
            popup.notice(self, "라인 편집", f"레시피를 열 수 없습니다.\n{e}")
            return False
        node = next((s.node_id for s in recipe.steps if s.tool_type_id == COVER_TOOL), "")
        self.align_node = next((s.node_id for s in recipe.steps if s.tool_type_id == ALIGN_TOOL), "")
        if not node:
            popup.notice(self, "라인 편집", "이 레시피에는 도포율 검사 단계가 없습니다.")
            return False
        self.draft, self.entry, self.number, self.data_root, self.node = (
            RecipeDraft(recipe),
            entry,
            number,
            data_root,
            node,
        )
        self.reference = self._reference_image()
        self._base_key = None
        self.canvas.sel = None
        self.canvas.zone_sel = None
        self.canvas.set_image(self.reference)
        self._clear_try()
        self.new_button.setChecked(False)
        self.zone_button.setChecked(False)
        self._refresh()
        self.canvas.fit()
        return True

    def _reference_image(self) -> npt.NDArray[np.uint8] | None:
        assert self.draft is not None and self.data_root is not None
        step = next(s for s in self.draft.current.steps if s.node_id == self.node)
        source = step.inputs.get("reference", "")
        ref = self.draft.current.resources.get(source.removeprefix("resource:"))
        if not isinstance(ref, ImageRef):
            return None
        try:
            return read_image(self.data_root / ref.path)
        except DomainError:
            return None

    @property
    def path(self) -> BeadPath | None:
        return self.draft.path_of(self.node) if self.draft is not None else None

    def _common(self) -> dict[str, str]:
        if self.draft is None:
            return {}
        step = next(s for s in self.draft.current.steps if s.node_id == self.node)
        c = step.config
        return {
            "line_ok_min": f"{c.get('line_ok_min')}",
            "line_drop_max": f"{c.get('line_drop_max')}" if c.get("use_reference") else "미사용",
            "gap_max": f"{c.get('gap_max')}" if c.get("use_gap") else "미사용",
        }

    # ── 보이기 ──
    def _groups(self) -> list[tuple[int, int]]:
        path = self.path
        return line_groups(path.segments) if path is not None else []

    def _group_of(self, index: int) -> int:
        return next(g for g, (a, b) in enumerate(self._groups()) if a <= index < b)

    def _sel_name(self) -> str:
        sel, path = self.canvas.sel, self.path
        if sel is None or path is None:
            return ""
        names = line_names(path.segments)
        g = self._group_of(sel[0])
        a, b = self._groups()[g]
        if (a, b) == sel:
            return f"라인{g + 1}" + (f" (분할 {b - a}개 전체)" if b - a > 1 else "")
        return f"라인{names[sel[0]]}"

    def _refresh(self) -> None:
        draft, entry = self.draft, self.entry
        if draft is None or entry is None:
            return
        path = self.path
        self.canvas.path = path
        self.canvas.region = draft.region_of(self.align_node) if self.align_node else None
        if path is not None and self.canvas.sel is not None and self.canvas.sel[1] > len(path.segments):
            self.canvas.sel = None
        if self.canvas.zone_sel is not None and (path is None or self.canvas.zone_sel >= len(path.keep_out)):
            self.canvas.zone_sel = None
        changed = " · 수정됨" if draft.modified else ""
        self.title_badge.setVisible(self.number in CIRCLED)
        self.title_badge.number = self.number
        self.title_badge.update()
        self.title.setText(f"{entry.recipe_id} r{entry.revision} 레시피 편집{changed}")
        self._filling = True
        tops = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        expanded = {t.text(0) for t in tops if t is not None and t.isExpanded()}
        self.tree.clear()
        chosen: QTreeWidgetItem | None = None
        if path is not None:
            names = line_names(path.segments)
            for g, (a, b) in enumerate(line_groups(path.segments)):
                whole = path_math.unit(path, a, b)
                top = self._row(f"라인{g + 1}", whole, (a, b), all(not s.inspect for s in path.segments[a:b]))
                bold = top.font(0)
                bold.setBold(True)
                for col in range(top.columnCount()):
                    top.setFont(col, bold)  # 12/14 사용자: 가시성 — 라인 묶음 줄은 굵게
                self.tree.addTopLevelItem(top)
                if self.canvas.sel == (a, b):
                    chosen = top
                if b - a > 1:
                    for i in range(a, b):
                        child = self._row(f"라인{names[i]}", path.segments[i], (i, i + 1), not path.segments[i].inspect)
                        top.addChild(child)
                        if self.canvas.sel == (i, i + 1):
                            chosen = child
                    top.setExpanded(top.text(0) in expanded or (chosen is not None and chosen.parent() is top))
            for k, zone in enumerate(path.keep_out):
                band = path_math.zone_band(zone)
                row = self._row(f"금지{k + 1}", band, (0, 0), False)
                row.setData(0, Qt.ItemDataRole.UserRole, None)
                row.setData(0, ZONE_ROLE, k)
                for col in range(row.columnCount()):
                    row.setForeground(col, QColor(ZONE_COLOR))
                self.tree.addTopLevelItem(row)
                if self.canvas.zone_sel == k:
                    chosen = row
        if chosen is not None:
            chosen.setSelected(True)
            self.tree.scrollToItem(chosen)
        self._filling = False
        self._show_limits()
        self._show_settings()
        self._show_align()
        self.undo_button.setEnabled(draft.can_undo)
        self.redo_button.setEnabled(draft.can_redo)
        self.save_button.setEnabled(draft.modified)
        self.canvas.update()

    @staticmethod
    def _row(name: str, s: PathSegment, rng: tuple[int, int], off: bool) -> QTreeWidgetItem:
        d = path_math.describe(s)
        item = QTreeWidgetItem([name, *(f"{d[k]:g}" for k in path_math.FIELDS)])
        item.setData(0, Qt.ItemDataRole.UserRole, rng)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        if off:
            item.setForeground(0, QColor(theme.MUTED))
        return item

    def _show_limits(self) -> None:
        sel, path = self.canvas.sel, self.path
        has = sel is not None and path is not None
        self.inspect.setEnabled(has)
        common = self._common()
        for key, edit in self.limit_edits.items():
            edit.setEnabled(has)
            edit.setPlaceholderText(f"기본값 {common.get(key, '-')}")
            edit.setText("")
        group = None
        if has:
            assert sel is not None
            group = self._groups()[self._group_of(sel[0])]
        is_group = has and group == sel
        self.split_button.setEnabled(bool(is_group))
        self.split_count.setEnabled(bool(is_group))
        if is_group and group is not None:
            self.split_count.setValue(group[1] - group[0])
            self.split_note.setText("")
        else:
            self.split_note.setText("라인을 고르면 분할할 수 있음" if not has else "분할은 라인 전체에서")
        if self.canvas.zone_sel is not None:
            k = self.canvas.zone_sel
            self.limit_title.setText(f"금지{k + 1} · 기준은 [판정 설정] 탭의 금지 영역 판정")
            self.inspect.setChecked(False)
            self.split_note.setText("금지 영역은 분할하지 않음")
            return
        if not has:
            self.limit_title.setText("라인 판정 기준 · 선택된 라인 없음")
            self.inspect.setChecked(False)
            return
        assert path is not None and sel is not None
        segs = path.segments[sel[0] : sel[1]]
        self.limit_title.setText(f"라인 판정 기준 · {self._sel_name()}")
        self.inspect.setChecked(any(x.inspect for x in segs))
        for key, edit in self.limit_edits.items():
            values = {getattr(x, key) for x in segs}
            if len(values) == 1:
                value = values.pop()
                edit.setText("" if value is None else f"{value:g}")
            else:
                edit.setPlaceholderText("분할마다 다름 (입력하면 모두 같게)")

    def _toggle_lines(self, on: bool) -> None:
        self.canvas.show_lines = on
        self.canvas.update()

    def _show_reference(self) -> None:
        self._showing_try = False
        self.canvas.show_region = True
        self.canvas.set_image(self.reference)
        self.canvas.show_lines = self.show_lines.isChecked()
        self.canvas.show_zones = self.show_zones.isChecked()
        if self.show_paste.isChecked():
            self._paint_paste()

    def _clear_try(self) -> None:
        """시험 검사 결과 지우기 → 기준 이미지 + 라인 편집 화면으로 (12/14 사용자)."""
        self.tag.show_judgment(None)
        self.result_text.setText("")
        self.clear_button.setEnabled(False)
        self._show_reference()
        self.canvas.update()

    # ── 편집 ──
    def _set(
        self, path: BeadPath | None, text: str, select: tuple[int, int] | None = None, zone: int | None = None
    ) -> None:
        if self.draft is None:
            return
        if path is None:
            popup.notice(self, "라인 편집", "라인은 최소 1개가 필요합니다.")
            return
        if self.draft.set_path(self.node, self.registry, path, text):
            self.canvas.sel = select
            self.canvas.zone_sel = zone
            if self.clear_button.isEnabled():
                self._clear_try()  # 라인이 바뀌면 이전 시험 결과는 맞지 않으므로 지움
        self._refresh()

    def _picked(self, index: int) -> None:
        """사진에서 누르면 그 라인 전체 (분할 하나는 목록에서 고름). 이미 고른 분할 안을 누르면 그대로."""
        self.canvas.zone_sel = None
        if index < 0:
            self.canvas.sel = None
        elif not (self.canvas.sel is not None and self.canvas.sel[0] <= index < self.canvas.sel[1]):
            self.canvas.sel = self._groups()[self._group_of(index)]
        self._refresh()

    def _zone_picked(self, k: int) -> None:
        self.canvas.sel = None
        self.canvas.zone_sel = k
        self._refresh()

    def _zone_edited(self, k: int, zone: object) -> None:
        path = self.path
        if path is None or not isinstance(zone, RectROI):
            return
        self._set(path_math.set_zone(path, k, zone), f"금지{k + 1} 이동·크기", zone=k)

    def _zone_drawn(self, zone: object) -> None:
        path = self.path
        if path is None or not isinstance(zone, RectROI):
            return
        new = path_math.add_zone(path, zone)
        self._set(new, "금지 영역 추가", zone=len(new.keep_out) - 1)
        self.zone_button.setChecked(False)

    def _tree_picked(self) -> None:
        if self._filling:
            return
        items = self.tree.selectedItems()
        zone = items[0].data(0, ZONE_ROLE) if items else None
        rng = items[0].data(0, Qt.ItemDataRole.UserRole) if items and zone is None else None
        self.canvas.zone_sel = int(zone) if zone is not None else None
        self.canvas.sel = (int(rng[0]), int(rng[1])) if rng else None
        self._show_limits()
        self.canvas.update()

    def _edited(self, a: int, b: int, whole: object) -> None:
        path = self.path
        if path is None or not isinstance(whole, PathSegment):
            return
        self._set(path_math.set_unit(path, a, b, whole), f"{self._sel_name()} 이동·크기", (a, b))

    def _drawn(self, segment: object) -> None:
        if not isinstance(segment, PathSegment):
            return
        path = path_math.add_line(self.path, segment)
        n = len(path.segments)
        self._set(path, "라인 추가", (n - 1, n))
        self.new_button.setChecked(False)  # 하나 그리면 그리기 끝 → 바로 손잡이로 다듬기

    def _draw_mode(self, on: bool, kind: str) -> None:
        other = self.zone_button if kind == "line" else self.new_button
        if on and other.isChecked():
            other.blockSignals(True)
            other.setChecked(False)
            other.blockSignals(False)
        if not on and self.canvas.draw_kind != kind:
            return  # 다른 쪽 버튼으로 넘어가며 꺼진 것
        self.canvas.draw_mode = on
        self.canvas.draw_kind = kind
        self.canvas._start = None
        if not on:
            self.draw_note.setText("")
        elif kind == "zone":
            self.draw_note.setText("이미지에서 금지 영역을 직사각형으로 드래그 (우클릭·Esc: 취소)")
        else:
            self.draw_note.setText("이미지에서 직사각형으로 드래그 (긴 쪽 = 라인 방향 · 우클릭·Esc: 취소)")
        self.canvas.update()

    def _split(self) -> None:
        sel, path = self.canvas.sel, self.path
        if sel is None or path is None:
            return
        count = self.split_count.value()
        name = self._sel_name()
        self._set(path_math.split(path, *sel, count), f"{name} {count}개로 분할", (sel[0], sel[0] + count))

    def _copy(self) -> None:
        sel, path, k = self.canvas.sel, self.path, self.canvas.zone_sel
        if path is not None and k is not None:
            self._set(path_math.copy_zone(path, k), f"금지{k + 1} 복제", zone=k + 1)
            return
        if sel is None or path is None:
            return
        a, b = sel
        self._set(path_math.copy_range(path, a, b), f"{self._sel_name()} 복제", (b, b + (b - a)))

    def _remove(self) -> None:
        sel, path, k = self.canvas.sel, self.path, self.canvas.zone_sel
        if path is not None and k is not None:
            self._set(path_math.remove_zone(path, k), f"금지{k + 1} 삭제")
            return
        if sel is None or path is None:
            return
        name = self._sel_name()
        self._set(path_math.remove_range(path, *sel), f"{name} 삭제")

    def _move(self, offset: int) -> None:
        sel, path, k = self.canvas.sel, self.path, self.canvas.zone_sel
        if path is not None and k is not None:
            moved_zones = path_math.move_zone(path, k, offset)
            if moved_zones is not None:
                self._set(moved_zones, f"금지{k + 1} 순서 변경", zone=k + offset)
            return
        if sel is None or path is None:
            return
        groups = self._groups()
        g = self._group_of(sel[0])
        moved = path_math.move_range(path, groups, g, offset)
        if moved is None:
            return
        size = groups[g][1] - groups[g][0]
        h = g + offset
        start = groups[h][0] if offset < 0 else groups[h][1] - size
        self._set(moved, f"라인{g + 1} 순서 변경", (start, start + size))

    def _cell_edited(self, item: QTreeWidgetItem, column: int) -> None:
        path = self.path
        if self._filling or path is None or column == 0:
            return
        key = path_math.FIELDS[column - 1]
        zone = item.data(0, ZONE_ROLE)
        if zone is not None:
            k = int(zone)
            try:
                band = path_math.with_field(path_math.zone_band(path.keep_out[k]), key, float(item.text(column)))
                new_zone = path_math.band_zone(band, path.keep_out[k])
            except ValueError, DomainError:
                self._refresh()
                return
            self._set(path_math.set_zone(path, k, new_zone), f"금지{k + 1} 좌표·크기 수정", zone=k)
            return
        a, b = item.data(0, Qt.ItemDataRole.UserRole)
        try:
            value = float(item.text(column))
            whole = path_math.with_field(path_math.unit(path, a, b), key, value)
        except ValueError, DomainError:
            self._refresh()  # 잘못된 값은 되돌림
            return
        self._set(path_math.set_unit(path, a, b, whole), f"{item.text(0)} 좌표·폭 수정", (a, b))

    def _inspect_changed(self, on: bool) -> None:
        sel, path = self.canvas.sel, self.path
        if sel is None or path is None:
            return
        self._set(path_math.set_all(path, *sel, inspect=on), f"{self._sel_name()} 판정 사용 변경", sel)

    def _limit_edited(self, key: str) -> None:
        sel, path = self.canvas.sel, self.path
        if sel is None or path is None:
            return
        text = self.limit_edits[key].text().strip()
        segs = path.segments[sel[0] : sel[1]]
        if not text and len({getattr(x, key) for x in segs}) > 1:
            return  # '분할마다 다름'을 그냥 지나감
        try:
            value = None if not text else float(text)
            new = path_math.set_all(path, *sel, **cast(dict[str, Any], {key: value}))
        except (ValueError, DomainError) as e:
            popup.notice(self, "라인 기준", f"입력값을 확인하세요.\n{e}")
            self._show_limits()
            return
        if new != path:
            self._set(new, f"{self._sel_name()} 판정 기준 변경", sel)

    def _undo(self) -> None:
        if self.draft is not None and self.draft.undo() is not None:
            self._refresh()

    def _redo(self) -> None:
        if self.draft is not None and self.draft.redo() is not None:
            self._refresh()

    # ── 미리 검사 ──
    def _try_file(self) -> None:
        start = str(self.data_root or Path.home())
        name, _ = QFileDialog.getOpenFileName(
            self, "검사할 이미지 선택", start, "이미지 (*.png *.bmp *.jpg *.jpeg *.tif *.tiff)"
        )
        if name:
            self._try(Path(name))

    def _try(self, photo: Path | None) -> None:
        if self.draft is None or self.data_root is None:
            return
        try:
            image = read_image(photo) if photo is not None else self.reference
            if image is None:
                popup.notice(self, "미리 검사", "기준 이미지를 읽을 수 없습니다.")
                return
            recipe = self.draft.current.build(self.data_root)
            engine = Engine(recipe, self.registry)
            frame = FrameRef.from_array(0, "edit", datetime.now(UTC), 0, image_format(image), image)
            context = ExecutionContext(
                uuid.uuid4().hex, "edit-1", "edit", recipe.version, calibration_versions(recipe.resources)
            )
            run = engine.run(frame, context)
        except Exception as e:  # noqa: BLE001  미리 검사 실패는 창으로만 (편집은 그대로)
            popup.notice(self, "미리 검사", f"검사에 실패했습니다.\n{e}")
            return
        on_align = self.side_stack.currentIndex() == 2 and bool(self.align_node)
        view = run.outputs.get(f"{self.align_node if on_align else self.node}.view")
        if isinstance(view, np.ndarray):
            self.canvas.show_region = False
            self.canvas.set_image(np.asarray(view, np.uint8))
            self.canvas.show_lines = False  # 결과 그림에 라인이 이미 그려져 있음
            self.canvas.show_zones = False
            self._showing_try = True
            self.canvas.overlay = None
        result = run.result
        summary = summarize(result, line_names(self.path.segments) if self.path is not None else None)
        self.tag.show_judgment(result.judgment)
        where = photo.name if photo is not None else "기준 이미지"
        notes = [n for n in (summary.cover_note, summary.gap_note, summary.result_note) if n]
        text = f"{where} · 최저 도포율 {summary.cover} · 최대 끊김 {summary.gap} · NG 위치 {summary.ng_area}"
        if notes:
            text += "\n" + " / ".join(notes)
        align = next((t for t in result.tool_results if t.tool_id == self.align_node), None)
        if align is not None:  # 12/16: 위치 맞추기 결과 (점수·이동·회전·크기·걸린 시간)
            got = {m.item_id: m.value for m in align.measurements}
            text += (
                f"\n위치 맞추기 · 점수 {got.get('score', 0.0):.2f} · 이동 {got.get('shift_x', 0.0):+.1f},"
                f" {got.get('shift_y', 0.0):+.1f} px · 회전 {got.get('angle', 0.0):+.2f}°"
                + (f" · 크기 {got['scale']:.3f}" if "scale" in got else "")
                + f" · {align.duration_s * 1000:.0f} ms"
            )
        self.result_text.setText(text + "\n([초기화]를 누르면 편집 화면으로 돌아갑니다)")
        self.clear_button.setEnabled(True)
        self.result_text.setStyleSheet(f"color: {theme.NG if result.judgment is not Judgment.OK else theme.MUTED};")

    # ── 저장·닫기 ──
    def _save(self) -> None:
        draft, entry = self.draft, self.entry
        if draft is None or entry is None or not draft.modified:
            return
        old = f"{entry.recipe_id} r{entry.revision}"
        try:
            path = draft.save(self.registry, entry.path.parent, "관리자")
        except (DomainError, OSError) as e:
            popup.notice(self, "저장 실패", str(e))
            return
        new = f"{draft.current.recipe_id} r{draft.current.revision}"
        self.events.add(EventKind.SETTING, "검사 설정", f"라인 편집 저장 {old} → {new}", new, detail=path.name)
        self.entry = replace(entry, path=path, revision=draft.current.revision)
        self._refresh()
        popup.notice(self, "저장 완료", f"{path.name}\n다음 검사부터 {new}이(가) 적용됩니다.", "info")
        self.saved.emit(path.name)

    def confirm_discard(self) -> bool:
        """저장하지 않은 수정이 있으면 버릴지 묻는다. 닫아도 되면 True."""
        if self.draft is not None and self.draft.modified:
            answer = popup.ask(
                self,
                "라인 편집",
                "저장하지 않은 변경 사항이 있습니다.\n저장하지 않고 닫을까요?",
                "저장 안 하고 닫기",
                danger=True,
            )
            if not answer:
                return False
        self.draft = None
        return True

    def leave_unsaved(self) -> None:
        """작업자로 바뀜 (로그아웃): 묻지 않고 닫음. 저장 안 한 수정은 버림."""
        self.draft = None
        self.closed.emit()

    def _change_reference(self) -> None:
        entry = self.entry
        if entry is not None and self.confirm_discard():
            self.change_reference.emit(entry)

    def leave(self) -> None:
        if self.confirm_discard():
            self.closed.emit()
