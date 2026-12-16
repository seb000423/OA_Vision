"""장치 화면 (와이어프레임 v3_장치): 카메라 · 테스트 모드 시작 | PLC 주소 값 · 신호 기록 · 가짜 PLC(사무실 시험).

카메라 형식·해상도, PLC IP·주소는 화면에서 바꾸지 않는다 (cameras.json · plc.json 그대로, v16 현장 설정).
연결과 테스트 모드 시작은 비밀번호 두 단계. 끊기는 비밀번호 없이 바로 (12/14 사용자).
"""

from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from onevision.domain.errors import DomainError
from onevision.ui import popup, theme
from onevision.ui.password import Guard, LockButton
from onevision.ui.runner import PROGRAMS, Runner
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, HelpButton, head_card

LOG_LINES = 300


DEVICE_HELP = [
    ("카메라 설정", "영상 형식·해상도는 cameras.json을 그대로 씀 (화면에서 바꾸지 않음)"),
    ("PLC 설정", "IP·주소는 plc.json을 씀. [PLC 설정 파일 교체]로 새 파일을 고르면 바뀜 (예전 파일은 백업)"),
    ("연결", "관리자 확인 후 연결. 끊기·재연결은 확인 없이 바로"),
    ("PLC 시뮬레이터", "PLC 없이 사무실에서 트리거 ①·②를 눌러 검사 흐름 시험"),
    ("테스트 모드", "라이브 영상으로 한 장씩 검사 (PLC 응답 없음). PLC 트리거가 오면 멈추고 정상 검사"),
]


class DevicePage(QWidget):
    def __init__(self, runner: Runner, guard: Guard, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner = runner
        # 12/15 시안: 2 × 2 카드 — 카메라 | PLC / 테스트 모드 | 통신 기록
        root = QGridLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setHorizontalSpacing(16)
        root.setVerticalSpacing(16)
        root.addWidget(self._camera_card(guard), 0, 0)
        root.addWidget(self._plc_card(guard), 0, 1)
        root.addWidget(self._test_card(guard), 1, 0)
        root.addWidget(self._log_card(guard), 1, 1)
        root.setColumnStretch(0, 1)
        root.setColumnStretch(1, 1)
        root.setRowStretch(1, 1)
        runner.state_changed.connect(self.refresh)
        runner.cameras.connection_changed.connect(self.refresh)
        runner.cameras.reconnecting.connect(self._camera_reconnecting)
        runner.cameras.failed.connect(self._camera_failed)
        runner.plc_log.connect(self.add_log)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_values)
        self._timer.start(300)
        self.refresh()

    # ── 카메라 ──
    def _camera_card(self, guard: Guard) -> QFrame:
        frame, buttons, layout, _note = head_card("카메라")
        self.camera_button = LockButton("연결", guard, "camera", "카메라 연결")
        self.camera_button.triggered.connect(self._camera_toggle)
        buttons.addWidget(self.camera_button)
        buttons.addWidget(HelpButton("장치 도움말", DEVICE_HELP))
        self.camera_state = label("")
        self.camera_state.setTextFormat(Qt.TextFormat.RichText)
        self.camera_state.setFont(theme.font(16, bold=True))
        layout.addWidget(self.camera_state)
        grid = QGridLayout()
        grid.setHorizontalSpacing(40)
        grid.setVerticalSpacing(12)
        self.camera_rows: dict[str, QLabel] = {}
        for i, name in enumerate(("영상 형식", "트리거", "노출", "게인", "자동 재연결")):
            grid.addWidget(label(name, "small"), i, 0)
            value = label("-")
            grid.addWidget(value, i, 1)
            self.camera_rows[name] = value
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addStretch(1)
        return frame

    # ── 테스트 모드 ──
    def _test_card(self, guard: Guard) -> QFrame:
        frame, _buttons, layout, _note = head_card("테스트 모드", "라이브 영상으로 한 장씩 검사 · PLC 응답 없음")
        screen = QLabel(
            "테스트 모드를 시작하면 라이브 영상 화면으로 바뀝니다\n"
            "PLC 트리거가 들어오면 테스트를 멈추고 정상 검사합니다"
        )
        screen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        screen.setStyleSheet(
            f"background: {theme.IMAGE_BG}; color: {theme.FAINT}; border-radius: 8px; font-size: 14px;"
        )
        screen.setMinimumHeight(120)
        layout.addWidget(screen, 1)
        self.test_button = LockButton("테스트 모드 시작", guard, "test", "테스트 모드 시작")
        self.test_button.set_role("primary")
        self.test_button.setMinimumHeight(44)
        self.test_button.setFont(theme.font(14, bold=True))
        self.test_button.triggered.connect(self.runner.start_test)
        layout.addWidget(self.test_button)
        return frame

    def _camera_toggle(self) -> None:
        cameras = self.runner.cameras
        if cameras.camera is not None or cameras.lost is not None:
            cameras.disconnect_camera()
            return
        found = cameras.search()
        if not found:
            self.add_log("카메라: 연결된 카메라 없음", bad=True)
            return
        if not cameras.connect_saved():
            cameras.connect_camera(found[0])

    # ── PLC ──
    def _plc_card(self, guard: Guard) -> QFrame:
        frame, buttons, layout, self.plc_state = head_card("PLC")
        self.plc_state.setTextFormat(Qt.TextFormat.RichText)
        # 12/14 사용자: 재연결 (같은 설정으로 끊고 다시 연결, 비밀번호 없이)
        self.plc_retry = QPushButton("재연결")
        self.plc_retry.setToolTip("같은 IP·설정으로 연결을 끊었다가 다시 연결합니다")
        self.plc_retry.clicked.connect(self._plc_restart)
        buttons.addWidget(self.plc_retry)
        self.plc_button = LockButton("연결", guard, "plc", "PLC 연결")
        self.plc_button.triggered.connect(self._plc_toggle)
        buttons.addWidget(self.plc_button)
        # 12/15 사용자: 칸마다 고치지 않고 PLC 설정 파일(plc.json)을 통째로 교체 (관리자 비밀번호)
        self.plc_file = LockButton("설정 파일 교체", guard, "plc_file", "PLC 설정 파일 교체")
        self.plc_file.setToolTip("새 plc.json을 골라 바꿉니다 (예전 파일은 devices\\_교체전에 백업)")
        self.plc_file.triggered.connect(self._plc_file)
        buttons.addWidget(self.plc_file)
        table = QTableWidget(5, 4)
        table.setHorizontalHeaderLabels(["주소", "항목", "값의 뜻", "현재 값"])
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(38)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        table.setShowGrid(False)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        table.setColumnWidth(0, 110)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        table.setFixedHeight(5 * 38 + 48)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.plc_table = table
        layout.addWidget(table)
        layout.addStretch(1)
        return frame

    # ── 통신 기록 · PLC 시뮬레이터 ──
    def _log_card(self, guard: Guard) -> QFrame:
        frame, buttons, layout, _note = head_card("통신 기록")
        self.sim_button = LockButton("PLC 시뮬레이터", guard, "sim", "PLC 시뮬레이터 시작 (현장 PLC 연결 해제)")
        self.sim_button.setToolTip(
            "가짜 PLC 신호(트리거 ①·②)를 보내 검사·응답 흐름을 확인합니다. 현장 PLC 연결은 해제됩니다."
        )
        self.sim_button.triggered.connect(self._sim_toggle)
        self.trigger_buttons: list[QPushButton] = []
        for n in PROGRAMS:
            button = QPushButton(f"트리거 {CIRCLED[n]}")
            button.clicked.connect(lambda _c=False, n=n: self.runner.sim_trigger(n))
            buttons.addWidget(button)
            self.trigger_buttons.append(button)
        buttons.addWidget(self.sim_button)
        clear = QPushButton("지우기")
        clear.setToolTip("화면의 통신 기록만 비웁니다 (운영 기록은 그대로)")
        clear.clicked.connect(self._clear_log)
        buttons.addWidget(clear)
        self.log = QListWidget()
        self.log.setStyleSheet(
            f"QListWidget {{ background: {theme.IMAGE_BG}; border: none; border-radius: 8px; padding: 10px 6px;"
            f" color: {theme.MUTED}; font-family: Consolas, 'D2Coding', monospace; font-size: 13px; }}"
        )
        layout.addWidget(self.log, 1)
        return frame

    def _plc_toggle(self) -> None:
        if self.runner.link is not None:
            self.runner.stop_plc()
        else:
            self.runner.start_plc()

    def _clear_log(self) -> None:
        self.log.clear()

    def _plc_file(self) -> None:
        start = str(self.runner.data_root / "devices") if self.runner.data_root is not None else ""
        path, _ = QFileDialog.getOpenFileName(self, "PLC 설정 파일 고르기", start, "PLC 설정 (*.json)")
        if not path:
            return
        try:
            s = self.runner.replace_plc_file(Path(path))
        except DomainError as e:
            popup.notice(self, "PLC 설정 파일 교체 안 됨", str(e), "error")
            return
        self.add_log(f"PLC 설정 파일 교체 · {s.host}:{s.port}")
        popup.notice(self, "PLC 설정 파일 교체", f"{s.host}:{s.port} · 주소 {s.codes.command}~ 로 바꿨습니다", "ok")
        self.refresh()

    def _plc_restart(self) -> None:
        self.add_log("재연결: 끊고 다시 연결")
        self.runner.restart_plc()
        self.refresh()

    def _sim_toggle(self) -> None:
        runner = self.runner
        if runner.sim is not None:
            runner.stop_plc()
            runner.stop_sim()
            runner.plc_settings = runner._load_plc()  # 현장 설정으로 되돌림 (연결은 사용자가 다시)
            self.add_log("PLC 시뮬레이터 종료 · 현장 PLC는 [연결]로 접속")
        else:
            runner.stop_plc()
            self.add_log(runner.start_sim())
            runner.plc_settings = replace(runner.plc_settings, host="127.0.0.1")
            runner.start_plc()
        self.refresh()

    def add_log(self, text: str, bad: bool = False) -> None:
        bad = bad or any(w in text for w in ("끊김", "실패", "오류"))
        item = QListWidgetItem(f"{datetime.now():%H:%M:%S}  {text}")
        if bad:
            item.setForeground(QColor(theme.NG))
        self.log.insertItem(0, item)
        while self.log.count() > LOG_LINES:
            self.log.takeItem(self.log.count() - 1)

    # ── 보이기 ──
    def _camera_reconnecting(self, _n: int) -> None:
        self.refresh()

    def _camera_failed(self, title: str, e: str) -> None:
        self.add_log(f"카메라: {title} — {e}", bad=True)

    def refresh(self) -> None:
        r = self.runner
        cam = r.cameras
        if cam.camera is not None and cam.info is not None:
            dot, text = theme.OK, f"연결됨 · {cam.info.serial}"
        elif cam.lost is not None:
            dot, text = theme.WARN, f"끊김 · 재연결 시도 {cam.tries}회"
        else:
            photos = f" · 이미지 {len(r.photo_paths)}장으로 시험 중" if r.photo_paths else ""
            dot, text = theme.NG, f"연결 안 됨{photos}"
        self.camera_state.setText(f'<span style="color:{dot}; font-size:11px;">●</span>&nbsp;&nbsp;{text}')
        rows = self.camera_rows
        size = f"{cam.value('Width') or '-'} × {cam.value('Height') or '-'}"
        rows["영상 형식"].setText(f"{cam.value('PixelFormat') or '-'} · {size}")
        trigger = cam.value("TriggerMode") or "-"
        note = " (트리거 수신 시 촬영)" if trigger == "Off" else ""
        rows["트리거"].setText(trigger + note)
        exposures = " · ".join(f"{CIRCLED[n]} {r.exposure_of(e.recipe_id)}" for n, e in sorted(r.programs.items()))
        rows["노출"].setText(f"{exposures} (프로그램별)" if exposures else "-")
        rows["게인"].setText(cam.value("Gain") or "-")
        rows["자동 재연결"].setText("끊김 시 1~10초 간격으로 자동 재연결")
        connected = cam.camera is not None or cam.lost is not None
        self.camera_button.set_base("끊기" if connected else "연결")
        self.camera_button.set_free(connected)  # 12/14 사용자: 끊기는 필요할 때 바로 (비밀번호 없음)
        self.test_button.setEnabled(not r.test_active and r.session is not None)
        # PLC
        s = r.plc_settings
        if r.link is None:
            color, state = theme.NG, "미연결"
        else:
            color = theme.OK if r.plc_connected else theme.WARN
            state = r.plc_state + (" · 시뮬레이터" if r.sim is not None else "")
        self.plc_state.setText(f'{s.host} : {s.port}&nbsp;&nbsp;<span style="color:{color};">● {state}</span>')
        self.plc_button.set_base("끊기" if r.link is not None else "연결")
        self.plc_button.set_free(r.link is not None)  # 12/14 사용자: 끊기는 바로 (연결만 비밀번호)
        self.plc_retry.setEnabled(r.link is not None)
        self.sim_button.set_base("시뮬레이터 종료" if r.sim is not None else "PLC 시뮬레이터")
        self.sim_button.set_free(r.sim is not None)  # 끄기(현장으로 돌아가기)는 비밀번호 없이
        for b in self.trigger_buttons:
            b.setVisible(r.sim is not None)
        self._refresh_values()

    def _refresh_values(self) -> None:
        r = self.runner
        c = r.plc_settings.codes
        link = r.link

        def show(value: int | None) -> str:
            return "-" if value is None or link is None else str(value)

        rows = (
            (c.command, "명령", "1 시작 · 11 검사 중", show(link.command if link else None)),
            (c.alive, "하트비트", "0↔1", show(link.alive if link else None)),
            (c.result, "결과", "1 OK · 2 NG · 3 ERROR", show(link.result if link else None)),
            (c.program, "프로그램 번호", "1 · 2", show(link.program if link else None)),
            (c.error_code, "오류 코드", "", show(link.error if link else None)),
        )
        for i, (address, name, meaning, value) in enumerate(rows):
            for col, text in enumerate((address.replace("%DW", "D"), name, meaning, value)):
                item = self.plc_table.item(i, col)
                if item is None:
                    item = QTableWidgetItem()
                    align = Qt.AlignmentFlag.AlignCenter if col in (0, 3) else Qt.AlignmentFlag.AlignLeft
                    item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    if col in (1, 3):
                        bold = item.font()
                        bold.setBold(True)
                        item.setFont(bold)
                    if col == 2:
                        item.setForeground(QColor(theme.MUTED))
                    self.plc_table.setItem(i, col, item)
                if item.text() != text:
                    item.setText(text)
