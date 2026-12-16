"""검사 설정 → 기준 이미지 탭 (12/15 사용자).

새 기준 이미지를 (1) 카메라 라이브로 검사 위치에서 촬영하거나 (2) 이미지 파일로 가져온다.
가져오면 지금 기준에 정렬해 라인을 자동으로 옮겨 겹쳐 보이고, 판정 기준이 바뀌는 라인은 지금 값으로 고정한다
(application/reference_change). [미리 비교]로 최근 저장 이미지의 판정을 지금/새 기준으로 나란히 보고,
[등록](비밀번호)하면 새 기준 이미지 + 다음 리비전이 저장된다. 예전 리비전·이미지는 그대로 남는다.

라이브는 관리자만. 라이브 중 트리거가 오면 라이브를 끄고 정상 검사 (테스트 모드와 같음).
"""

import json
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from onevision.application import reference_change as rc
from onevision.application.program_list import ProgramEntry, scan_programs
from onevision.domain.errors import DomainError
from onevision.domain.event import EventKind
from onevision.domain.frame import FrameRef
from onevision.ui import popup, theme
from onevision.ui.password import Guard, LockButton
from onevision.ui.run_page import card
from onevision.ui.runner import PROGRAMS, Runner
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, ImageView, camcorder_icon, camera_icon

COMPARE_MAX = 30  # 미리 비교할 최근 이미지 수 (한 장 약 0.6초)


def draw_lines(
    image: npt.NDArray[np.uint8], data: dict[str, Any], color: tuple[int, int, int]
) -> npt.NDArray[np.uint8]:
    """레시피 JSON의 라인(띠)을 사각형으로 그린 컬러 영상."""
    view = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if image.ndim == 2 else image.copy()
    for res in data.get("resources", {}).values():
        if not isinstance(res, dict) or res.get("type") != "bead_path":
            continue
        for seg in res.get("segments", []):
            x1, y1, x2, y2, w = (float(seg[k]) for k in ("x1", "y1", "x2", "y2", "width"))
            length = math.hypot(x2 - x1, y2 - y1) or 1.0
            nx, ny = -(y2 - y1) / length * w / 2, (x2 - x1) / length * w / 2
            pts = np.array([[x1 + nx, y1 + ny], [x2 + nx, y2 + ny], [x2 - nx, y2 - ny], [x1 - nx, y1 - ny]])
            cv2.polylines(view, [np.round(pts).astype(np.int32)], True, color, 2, cv2.LINE_AA)
    return np.asarray(view, np.uint8)


class ReferenceTab(QWidget):
    def __init__(self, runner: Runner, guard: Guard, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner, self.guard = runner, guard
        self.proposal: rc.Proposal | None = None
        self.verdicts: list[rc.Verdict] = []
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        # 왼쪽: 새 이미지 (라이브 / 가져온 이미지 + 옮긴 라인)
        left, left_layout = card("")
        head = QHBoxLayout()
        head.addWidget(label("새 기준 이미지", "title"))
        self.state = label("이미지를 촬영하거나 불러오세요", "muted")
        head.addWidget(self.state, 1)
        self.show_lines = QCheckBox("라인 표시")
        self.show_lines.setChecked(True)
        self.show_lines.toggled.connect(lambda _on: self._show_new())
        head.addWidget(self.show_lines)
        left_layout.addLayout(head)
        self.view = ImageView()
        left_layout.addWidget(self.view, 1)
        root.addWidget(left, 3)
        # 오른쪽: 프로그램 · 지금 기준 · 가져오기 · 결과 · 비교 · 등록
        side, side_layout = card("")
        self.target_id: str | None = None  # 번호 없는 레시피 (레시피 탭에서 고름). None이면 ①/② 레시피
        target_row = QHBoxLayout()
        self.target_text = label("", "title")
        self.target_text.setWordWrap(True)
        self.target_clear = QPushButton("①/② 레시피로")
        self.target_clear.clicked.connect(lambda: self.use_recipe(None))
        target_row.addWidget(self.target_text, 1)
        target_row.addWidget(self.target_clear)
        side_layout.addLayout(target_row)
        self.program_title = label("프로그램", "muted")
        side_layout.addWidget(self.program_title)
        choose = QHBoxLayout()
        self.program_group = QButtonGroup(self)
        for n in PROGRAMS:
            button = QPushButton(CIRCLED[n])
            button.setCheckable(True)
            button.setFont(theme.font(18, bold=True))
            button.setStyleSheet(
                f"QPushButton:checked {{ background: {theme.SELECT}; border: 2px solid {theme.TEAL}; }}"
            )
            self.program_group.addButton(button, n)
            choose.addWidget(button)
        first = self.program_group.button(1)
        if first is not None:
            first.setChecked(True)
        self.program_group.idClicked.connect(lambda _n: self._program_changed())
        side_layout.addLayout(choose)
        current = QHBoxLayout()
        self.current_view = ImageView()
        self.current_view.setMinimumSize(150, 110)
        self.current_view.setMaximumHeight(150)
        current.addWidget(self.current_view, 1)
        self.current_text = label("", "muted")
        self.current_text.setWordWrap(True)
        current.addWidget(self.current_text, 1)
        side_layout.addWidget(label("지금 기준 이미지", "muted"))
        side_layout.addLayout(current)
        side_layout.addWidget(label("가져오기", "muted"))
        get = QGridLayout()
        # 12/15 사용자: 라이브 = 캠코더 아이콘 + "Live" 켜고 끄기, 촬영 = 사진기 아이콘
        self.live_button = QPushButton("Live")
        self.live_button.setIcon(camcorder_icon(theme.TEXT))
        self.live_button.setIconSize(QSize(22, 22))
        self.live_button.setToolTip("관리자 · 눌러서 라이브 켜기·끄기. 트리거가 오면 꺼지고 정상 검사")
        self.live_button.clicked.connect(self._live)
        self.capture_button = QPushButton("촬영")
        self.capture_button.setIcon(camera_icon("white"))
        self.capture_button.setIconSize(QSize(22, 22))
        self.capture_button.setToolTip("라이브 중 로봇이 검사 위치에 오면 눌러서 한 장 촬영")
        self.capture_button.setObjectName("primary")
        self.capture_button.clicked.connect(self._capture)
        self.file_button = QPushButton("이미지 파일 불러오기")
        self.file_button.clicked.connect(self._open_file)
        get.addWidget(self.live_button, 0, 0)
        get.addWidget(self.capture_button, 0, 1)
        get.addWidget(self.file_button, 1, 0, 1, 2)
        side_layout.addLayout(get)
        self.info = label("-", "muted")
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.RichText)
        side_layout.addWidget(self.info)
        self.compare_button = QPushButton(f"미리 비교 (최근 이미지 {COMPARE_MAX}장)")
        self.compare_button.clicked.connect(self._compare)
        side_layout.addWidget(self.compare_button)
        self.compare_text = label("", "muted")
        self.compare_text.setWordWrap(True)
        side_layout.addWidget(self.compare_text)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(("판정 바뀐 이미지", "지금", "새 기준"))
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellClicked.connect(self._show_compared)
        side_layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        self.clear_button = QPushButton("취소")
        self.clear_button.clicked.connect(self.clear)
        self.register_button = LockButton("등록 (새 리비전)", guard, "reference", "기준 이미지 등록")
        self.register_button.triggered.connect(self._register)
        buttons.addWidget(self.clear_button)
        buttons.addWidget(self.register_button, 1)
        side_layout.addLayout(buttons)
        root.addWidget(side, 2)
        runner.cameras.frame_arrived.connect(self._frame)
        runner.capture_stopped.connect(self._capture_stopped)
        runner.state_changed.connect(self.refresh)
        self._program_changed()

    # ── 상태 ──
    @property
    def program(self) -> int:
        n = self.program_group.checkedId()
        return n if n in PROGRAMS else 1

    def use_recipe(self, entry: ProgramEntry | None) -> None:
        """레시피 탭에서 고른 레시피. 번호가 ①/②면 그 버튼, 번호 없으면 그 레시피를 직접 (①/② = 비교 이미지)."""
        number = entry.recipe.program_no if entry is not None and entry.recipe is not None else ""
        if entry is None or (number.isdigit() and int(number) in PROGRAMS):
            self.target_id = None
            button = self.program_group.button(int(number)) if number.isdigit() else None
            if button is not None:
                button.setChecked(True)
        else:
            self.target_id = entry.recipe_id
        self._program_changed()

    def _entry(self) -> ProgramEntry | None:
        if self.target_id is None:
            return self.runner.programs.get(self.program)
        folder = self.runner.recipe_dir
        if folder is None:
            return None
        return next((e for e in scan_programs(folder, self.runner.registry) if e.recipe_id == self.target_id), None)

    def _show_target(self) -> None:
        entry = self._entry()
        if self.target_id is None:
            self.target_text.setText("")
            self.target_text.hide()
            self.target_clear.hide()
            self.program_title.setText("프로그램")
            return
        name = entry.name if entry is not None else self.target_id
        self.target_text.setText(f"레시피: {name} (번호 없음)")
        self.target_text.show()
        self.target_clear.show()
        self.program_title.setText("비교 이미지 (최근 이미지를 가져올 번호)")

    def _program_changed(self) -> None:
        if self.runner.capture_active:
            self._start_live()  # 다른 프로그램 노출로 다시
        self.clear()
        self._show_target()
        self._show_current()

    def _show_current(self) -> None:
        entry = self._entry()
        root = self.runner.data_root
        if entry is None or root is None:
            self.current_view.show_image(None, "레시피 없음")
            self.current_text.setText("")
            return
        try:
            data = json.loads(entry.path.read_text(encoding="utf-8"))
            _name, res = rc._reference_resource(data)
            image = rc.read_gray(root / str(res["path"]))
            self.current_view.show_image(draw_lines(image, data, (80, 200, 80)))
            self.current_text.setText(f"{entry.recipe_id} r{entry.revision}\n{Path(str(res['path'])).name}")
        except (DomainError, OSError, ValueError, KeyError) as e:
            self.current_view.show_image(None, str(e))

    def refresh(self) -> None:
        cams = self.runner.cameras
        connected = cams.camera is not None
        live = self.runner.capture_active
        self.live_button.setText("Live 켜짐" if live else "Live")
        theme.restyle(self.live_button, f"color: {theme.NG}; border: 1px solid {theme.NG};" if live else "")
        if self.live_button.property("live") != live:  # 아이콘은 바뀔 때만 (1초마다 다시 그리지 않음)
            self.live_button.setProperty("live", live)
            self.live_button.setIcon(camcorder_icon(theme.NG if live else theme.TEXT))
        self.live_button.setEnabled(connected and not self.runner.test_active)
        self.capture_button.setEnabled(live)
        busy = self.runner.inspecting
        self.file_button.setEnabled(not busy)
        ready = self.proposal is not None
        self.compare_button.setEnabled(ready and not busy)
        self.register_button.setEnabled(ready and not busy)
        self.clear_button.setEnabled(ready)
        if not connected and not ready:
            self.state.setText("카메라 미연결 · 이미지 파일로 불러올 수 있음")
        elif live:
            self.state.setText("● 라이브 · 로봇이 검사 위치에 오면 [촬영]")
        theme.restyle(self.state, f"color: {theme.NG if live else theme.MUTED};")

    def clear(self) -> None:
        self.proposal = None
        self.verdicts = []
        self.table.setRowCount(0)
        self.compare_text.setText("")
        self.info.setText("-")
        if not self.runner.capture_active:
            self.view.show_image(None, "새 기준 이미지 없음")
            self.state.setText("이미지를 촬영하거나 불러오세요")
        self.refresh()

    def leave(self) -> None:
        """다른 화면으로 가면 라이브를 끈다."""
        self.runner.stop_capture()

    # ── 가져오기 ──
    def _admin(self, why: str) -> bool:
        return self.guard.admin or self.guard.login_admin(f"관리자 로그인 — {why}")

    def _start_live(self) -> None:
        entry = self._entry()
        if entry is None:
            return
        self.runner.stop_capture()
        if not self.runner.start_capture(entry.recipe_id):
            popup.notice(self, "라이브", "카메라가 연결되어 있지 않거나 테스트 모드 중입니다.")

    def _live(self) -> None:
        if self.runner.capture_active:
            self.runner.stop_capture("사용자 정지")
            return
        if not self._admin("기준 이미지 라이브"):
            return
        self.clear()
        self._start_live()
        self.refresh()

    def _frame(self, frame: FrameRef) -> None:
        if self.runner.capture_active and self.isVisible():
            self.view.show_image(frame.image)

    def _capture_stopped(self, reason: str) -> None:
        if reason:
            self.state.setText(f"라이브 끝 · {reason}")
        self.refresh()

    def _capture(self) -> None:
        frame = self.runner.cameras.snap()  # 라이브를 멈추고 한 장
        self.runner.stop_capture()
        if frame is None:
            popup.notice(self, "촬영", "이미지를 받지 못했습니다. 카메라 상태를 확인하세요.")
            return
        self._propose(np.asarray(frame.image, np.uint8), "카메라 촬영")

    def _open_file(self) -> None:
        if not self._admin("기준 이미지 불러오기"):
            return
        start = self.runner.image_root() or self.runner.data_root or Path.home()
        path, _ = QFileDialog.getOpenFileName(
            self, "기준 이미지", str(start), "이미지 (*.png *.bmp *.jpg *.tif *.tiff)"
        )
        if not path:
            return
        try:
            image = rc.read_gray(Path(path))
        except DomainError as e:
            popup.notice(self, "불러오기 실패", str(e))
            return
        self._propose(image, Path(path).name)

    def _propose(self, image: npt.NDArray[np.uint8], source: str) -> None:
        entry = self._entry()
        root = self.runner.data_root
        if entry is None or root is None:
            popup.notice(self, "기준 이미지", "이 프로그램의 레시피가 없습니다.")
            return
        self.state.setText("정렬하고 라인을 옮기는 중…")
        QApplication.processEvents()
        try:
            self.proposal = rc.propose(self.program, entry.path, root, self.runner.registry, image, source)
        except (DomainError, OSError, ValueError) as e:
            self.proposal = None
            self.view.show_image(rc.to_gray(image))
            self.state.setText("라인을 옮기지 못함")
            popup.notice(self, "기준 이미지", f"지금 기준에 맞출 수 없습니다.\n{e}")
            self.refresh()
            return
        self.verdicts = []
        self.table.setRowCount(0)
        self.compare_text.setText("")
        self._show_new()
        self._show_info()
        self.refresh()

    def _show_new(self) -> None:
        p = self.proposal
        if p is None:
            return
        image = draw_lines(p.image, p.data, (80, 200, 80)) if self.show_lines.isChecked() else p.image
        self.view.show_image(image)
        mark = CIRCLED[p.program] if self.target_id is None else ""
        self.state.setText(f"{mark} {p.recipe_id} r{p.revision} → 새 리비전 후보 · {p.source}".strip())

    def _show_info(self) -> None:
        p = self.proposal
        if p is None:
            self.info.setText("-")
            return
        pins = ", ".join(f"라인 {i} → {v:g} %" for i, v in p.pinned) or "없음"
        rows = [
            f"정렬 점수 <b>{p.score:.2f}</b> · 크기 {p.scale * 100:.1f} % · 회전 {p.angle:+.2f}°"
            f" · 이동 ({p.shift[0]:+.0f}, {p.shift[1]:+.0f}) px",
            f"판정 기준 고정: {pins}",
        ]
        rows += [f"<span style='color:{theme.NG}'>⚠ {w}</span>" for w in p.warnings]
        self.info.setText("<br>".join(rows))

    # ── 비교 · 등록 ──
    def _compare(self) -> None:
        p = self.proposal
        root = self.runner.data_root
        if p is None or root is None:
            return
        images = rc.recent_images(self.runner.image_root(), p.program, COMPARE_MAX)
        if not images:
            self.compare_text.setText("저장된 최근 이미지가 없습니다 (시스템 설정 → 이미지 저장).")
            return
        self.compare_button.setEnabled(False)

        def progress(done: int, total: int) -> None:
            self.compare_text.setText(f"비교 중 {done}/{total}…")
            QApplication.processEvents()  # 트리거가 오면 그사이 정상 검사·회신

        try:
            self.verdicts = rc.compare(p, root, self.runner.registry, images, progress)
        except (DomainError, OSError, ValueError) as e:
            self.compare_text.setText(f"비교 실패: {e}")
            self.refresh()
            return
        changed = [v for v in self.verdicts if v.old != v.new]
        old_ng = sum(v.old != "OK" for v in self.verdicts)
        new_ng = sum(v.new != "OK" for v in self.verdicts)
        self.compare_text.setText(
            f"{len(self.verdicts)}장: 지금 NG {old_ng} → 새 기준 NG {new_ng} · 판정 바뀜 {len(changed)}장"
        )
        self.table.setRowCount(len(changed))
        for row, v in enumerate(changed):
            for col, text in enumerate((v.name, v.old, v.new)):
                item = QTableWidgetItem(text)
                if col:
                    item.setForeground(QColor(theme.OK if text == "OK" else theme.NG))
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)
        self.refresh()

    def _show_compared(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        p = self.proposal
        if item is None or p is None:
            return
        found = [x for x in rc.recent_images(self.runner.image_root(), p.program, COMPARE_MAX) if x.name == item.text()]
        if found:
            try:
                self.view.show_image(draw_lines(rc.read_gray(found[0]), p.data, (80, 200, 80)))
                self.state.setText(f"비교 이미지: {item.text()} (새 기준 라인 위치)")
            except DomainError:
                pass

    def _register(self) -> None:
        p = self.proposal
        root = self.runner.data_root
        if p is None or root is None:
            return
        compared = f"미리 비교 {len(self.verdicts)}장" if self.verdicts else "미리 비교 안 함"
        when = (
            "다음 검사부터 적용됩니다."
            if self.target_id is None
            else "번호가 없는 레시피라 운전에는 아직 쓰이지 않습니다."
        )
        if not popup.ask(
            self,
            "기준 이미지 등록",
            f"{CIRCLED[p.program] if self.target_id is None else ''} {p.recipe_id} r{p.revision}".strip()
            + " → 새 리비전으로 등록합니다.\n"
            f"({compared} · 예전 리비전과 이미지는 그대로 남습니다)\n{when}",
            "등록",
        ):
            return
        try:
            path = rc.commit(p, root, self.runner.registry)
        except (DomainError, OSError, ValueError) as e:
            popup.notice(self, "등록 실패", str(e), "error")
            return
        self.runner.events.add(
            EventKind.SETTING,
            "검사 설정",
            f"기준 이미지 바꿈 {p.recipe_id} r{p.revision} → {path.stem.split('.')[-1]}",
            p.recipe_id,
            detail=f"{path.name} · {p.source} · 정렬 {p.score:.2f}",
        )
        self.runner.reload_programs()
        popup.notice(self, "등록 완료", f"{path.name}\n{when}", "info")
        self.clear()
        self._show_current()
