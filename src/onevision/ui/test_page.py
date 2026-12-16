"""테스트 모드 화면 (와이어프레임 v3_테스트모드). 장치 화면에서 비밀번호로 시작한다.

- 왼쪽 라이브. 검사하면 결과 사진에서 멈추고 [라이브로]로 돌아간다.
- 오른쪽: 검사할 프로그램 ①/②, 노출·게인 (카메라에 바로 넣음, 저장은 비밀번호), 검사(F8), 결과, 이번 테스트 기록.
- PLC에는 회신하지 않는다. 기록 화면에는 '시험'으로 남는다 (요청 ID 앞머리 test).
- 트리거가 오면 테스트를 끝내고 정상 검사·회신 (Runner._run_requests).
"""

from datetime import datetime
from pathlib import Path

import cv2
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSlider,
    QWidget,
)

from onevision.domain.frame import FrameRef
from onevision.ui import theme
from onevision.ui.camera_control import EXPOSURE
from onevision.ui.password import Guard, LockButton
from onevision.ui.run_page import card
from onevision.ui.runner import PROGRAMS, Runner, Shot
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, ImageView, JudgmentTag

GAIN = "Gain"


class TestPage(QWidget):
    def __init__(self, runner: Runner, guard: Guard, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner = runner
        self.last: Shot | None = None
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(14)
        live, live_layout = card("")
        head = QHBoxLayout()
        head.addWidget(label("라이브", "title"))
        self.live_state = label("", "muted")
        head.addWidget(self.live_state, 1)
        live_layout.addLayout(head)
        self.view = ImageView()
        live_layout.addWidget(self.view, 1)
        root.addWidget(live, 2)
        side, side_layout = card("")
        side_layout.addWidget(label("검사 프로그램", "muted"))
        choose = QHBoxLayout()
        self.program_group = QButtonGroup(self)
        for n in PROGRAMS:
            button = QPushButton(CIRCLED[n])
            button.setCheckable(True)
            button.setFont(theme.font(20, bold=True))
            button.setStyleSheet(
                f"QPushButton:checked {{ background: {theme.SELECT}; border: 2px solid {theme.TEAL}; }}"
            )
            self.program_group.addButton(button, n)
            choose.addWidget(button)
        first = self.program_group.button(1)
        if first is not None:
            first.setChecked(True)
        side_layout.addLayout(choose)
        grid = QGridLayout()
        self.exposure = QSlider(Qt.Orientation.Horizontal)
        self.exposure_text = label("-")
        self.gain = QSlider(Qt.Orientation.Horizontal)
        self.gain_text = label("-")
        grid.addWidget(label("노출", "muted"), 0, 0)
        grid.addWidget(self.exposure, 0, 1)
        grid.addWidget(self.exposure_text, 0, 2)
        grid.addWidget(label("게인", "muted"), 1, 0)
        grid.addWidget(self.gain, 1, 1)
        grid.addWidget(self.gain_text, 1, 2)
        side_layout.addLayout(grid)
        self.exposure.sliderReleased.connect(lambda: self._apply(EXPOSURE, self.exposure.value()))
        self.exposure.valueChanged.connect(lambda v: self.exposure_text.setText(str(v)))
        self.gain.sliderReleased.connect(lambda: self._apply(GAIN, self.gain.value()))
        self.gain.valueChanged.connect(lambda v: self.gain_text.setText(str(v)))
        self.inspect_button = QPushButton("검사 (F8)")
        self.inspect_button.setObjectName("primary")
        self.inspect_button.setMinimumHeight(64)
        self.inspect_button.setFont(theme.font(22, bold=True))
        self.inspect_button.clicked.connect(self.inspect)
        side_layout.addWidget(self.inspect_button)
        QShortcut(QKeySequence("F8"), self, self.inspect)
        # 결과
        result, result_layout = card("")
        top = QHBoxLayout()
        self.tag = JudgmentTag()
        self.result_head = label("검사 전", "muted")
        top.addWidget(self.tag)
        top.addWidget(self.result_head, 1)
        result_layout.addLayout(top)
        rows = QGridLayout()
        self.values: dict[str, QLabel] = {}
        for i, name in enumerate(("도포율", "끊김", "NG 위치", "내용")):
            rows.addWidget(label(name, "muted"), i, 0)
            value = label("-")
            value.setWordWrap(True)
            rows.addWidget(value, i, 1)
            self.values[name] = value
        rows.setColumnStretch(1, 1)
        result_layout.addLayout(rows)
        side_layout.addWidget(result)
        buttons = QHBoxLayout()
        self.live_button = QPushButton("라이브 재개")
        self.live_button.clicked.connect(lambda: self.runner.cameras.set_live(True))
        self.save_button = QPushButton("이미지 저장")
        self.save_button.clicked.connect(self._save_photo)
        self.save_exposure = LockButton("노출 저장", guard, "exposure", "노출 저장")
        self.save_exposure.triggered.connect(self._save_exposure)
        for b in (self.live_button, self.save_button, self.save_exposure):
            buttons.addWidget(b)
        side_layout.addLayout(buttons)
        side_layout.addWidget(label("테스트 이력 (기록 화면 구분: 시험)", "muted"))
        self.history = QListWidget()
        self.history.setStyleSheet(f"QListWidget {{ background: {theme.PANEL}; border: none; }}")
        side_layout.addWidget(self.history, 1)
        root.addWidget(side, 1)
        cams = runner.cameras
        cams.frame_arrived.connect(self._frame)
        cams.live_changed.connect(lambda _on: self.refresh())
        cams.connection_changed.connect(self.refresh)
        runner.state_changed.connect(self.refresh)

    # ── 시작 ──
    def begin(self) -> None:
        """테스트 모드를 켤 때: 기록을 비우고 지금 레시피 번호를 고른다."""
        self.history.clear()
        self.last = None
        self.tag.show_judgment(None)
        self.result_head.setText("검사 전")
        for v in self.values.values():
            v.setText("-")
        if self.runner.cameras.camera is None:
            self.view.show_image(None, "카메라 미연결 · 이미지 테스트 중이면 [검사]를 누르세요")
        self.refresh()

    def refresh(self) -> None:
        cams = self.runner.cameras
        connected = cams.camera is not None
        if connected:
            self.live_state.setText("● 라이브" if cams.live_on else "● 정지 · 검사 결과 표시")
            theme.restyle(self.live_state, f"color: {theme.NG if cams.live_on else theme.MUTED};")
        else:
            self.live_state.setText(f"입력: {self.runner.input_text}")
            theme.restyle(self.live_state, f"color: {theme.MUTED};")
        self.live_button.setEnabled(connected and not cams.live_on)
        self.inspect_button.setEnabled(self.runner.input_ready and not self.runner.inspecting)
        self.save_button.setEnabled(cams.last_frame is not None)
        self.save_exposure.setEnabled(connected)
        for slider, key, text in ((self.exposure, EXPOSURE, self.exposure_text), (self.gain, GAIN, self.gain_text)):
            param = cams.settings.get(key)
            slider.setEnabled(param is not None)
            if param is None or slider.isSliderDown():
                continue
            slider.blockSignals(True)
            slider.setRange(int(param.low or 0), int(min(param.high or 100000, 100000)))
            slider.setValue(int(float(param.value)))
            slider.blockSignals(False)
            text.setText(f"{float(param.value):g}")

    def _frame(self, frame: FrameRef) -> None:
        if self.runner.test_active:
            self.view.show_image(frame.image)

    def _apply(self, key: str, value: int) -> None:
        self.runner.cameras.apply({key: str(value)})

    # ── 검사 ──
    def inspect(self) -> None:
        if not self.runner.test_active or not self.inspect_button.isEnabled():
            return
        program = self.program_group.checkedId()
        self.runner.cameras.set_live(False)
        shot = self.runner.inspect(program if program in PROGRAMS else None, "test")
        self.last = shot
        self.runner.shot_ready.emit(shot)
        self.view.show_image(shot.image, shot.no_image_reason)
        self.tag.show_judgment(shot.judgment)
        self.result_head.setText(f"{CIRCLED.get(shot.program, '')} · {shot.at:%H:%M:%S} · {shot.took_ms:.0f} ms")
        s = shot.summary
        note = s.cover_note or s.gap_note or s.result_note or ""
        texts = {"도포율": s.cover, "끊김": s.gap, "NG 위치": s.ng_area, "내용": note or "-"}
        for name, text in texts.items():
            widget = self.values[name]
            widget.setText(text)
            bad = (
                (name == "도포율" and s.cover_note)
                or (name == "끊김" and s.gap_note)
                or (name in ("NG 위치", "내용") and bool(note))
            )
            theme.restyle(widget, f"color: {theme.NG if bad else theme.TEXT};")
        item = QListWidgetItem(
            f"{shot.at:%H:%M:%S}   {CIRCLED.get(shot.program, '-')}   {shot.judgment.value}   {note}"
        )
        item.setForeground(QColor(theme.OK if shot.judgment.value == "OK" else theme.NG))
        self.history.insertItem(0, item)
        self.refresh()

    def _save_photo(self) -> None:
        frame = self.runner.cameras.last_frame
        if frame is None:
            return
        name = f"test_{datetime.now():%Y%m%d_%H%M%S}.png"
        start = self.runner.image_root() or Path.home()
        path, _ = QFileDialog.getSaveFileName(self, "이미지 저장", str(start / name), "PNG (*.png)")
        if path:
            cv2.imwrite(path, frame.image)

    def _save_exposure(self) -> None:
        """지금 카메라 노출을 지금 레시피(검사할 프로그램)의 노출로 저장 (cameras.json + recipe_exposure.json)."""
        program = self.program_group.checkedId()
        entry = self.runner.programs.get(program)
        if entry is not None:
            self.runner.cameras.recipe_id = entry.recipe_id
        self.runner.cameras.save_settings()
        self.refresh()
