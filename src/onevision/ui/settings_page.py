"""시스템 설정 화면 (12/14 사용자: 메뉴 이름 설정 → 시스템 설정). 바꾸는 것은 모두 비밀번호 두 단계.

- 사진 저장: 안 함 · NG만 · 전체 (바이패스 중에는 자동으로 전부 저장). 저장 폴더.
- 수량 초기화 (날짜가 바뀌면 자동), 비밀번호 바꾸기.
- 사진으로 시험 (사무실): 카메라 대신 사진 폴더를 입력으로.
- 오른쪽: 오늘 운영 기록, 프로그램 정보.
"""

import csv
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import onevision
from onevision.application.image_storage import StorageSettings
from onevision.domain.errors import DomainError
from onevision.domain.event import EventKind
from onevision.storage.results import EventWhere
from onevision.storage.storage_settings import save_storage_settings
from onevision.ui import popup, theme
from onevision.ui.display import DEFAULT_NAME, Display, load_display, save_display
from onevision.ui.password import Guard, LockButton
from onevision.ui.run_page import card
from onevision.ui.runner import Runner
from onevision.ui.theme import label
from onevision.ui.widgets import HelpButton, head_card, hline, moon_icon, sun_icon

SAVE_CHOICES = (("ok", "OK 저장"), ("ng", "NG 저장"), ("all", "전체 저장"), ("none", "저장 안 함"))  # 12/15 사용자 순서


class GroupCard(QFrame):
    """12/15 시안: 묶음 카드 (머리 제목 + 구분선) 안에 [제목·설명 | 오른쪽 조작] 줄들, 줄 사이 구분선."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 4)
        self.box.setSpacing(0)
        head = label(title, "title")
        head.setContentsMargins(18, 14, 18, 14)
        self.box.addWidget(head)
        self.rows = 0

    def add_row(self, title: str, note: str = "") -> tuple[QHBoxLayout, QLabel]:
        line = hline()
        if self.rows:
            line.setContentsMargins(18, 0, 18, 0)
            holder = QHBoxLayout()
            holder.setContentsMargins(18, 0, 18, 0)
            holder.addWidget(line)
            self.box.addLayout(holder)
        else:
            self.box.addWidget(line)
        self.rows += 1
        row = QHBoxLayout()
        row.setContentsMargins(18, 12, 18, 12)
        row.setSpacing(8)
        text = QVBoxLayout()
        text.setSpacing(2)
        name = label(title)
        name.setStyleSheet("font-weight: bold; font-size: 14px;")
        text.addWidget(name)
        sub = label(note, "small")
        sub.setWordWrap(True)
        sub.setVisible(bool(note))
        text.addWidget(sub)
        row.addLayout(text, 1)
        self.box.addLayout(row)
        return row, sub


def seg_box(names: list[tuple[str, QIcon | None]], group: QButtonGroup) -> QFrame:
    """한 묶음 선택 칸 (고른 것만 밝게)."""
    seg = QFrame()
    seg.setObjectName("seg")
    row = QHBoxLayout(seg)
    row.setContentsMargins(3, 3, 3, 3)
    row.setSpacing(2)
    for i, (text, icon) in enumerate(names):
        b = QPushButton(text)
        b.setObjectName("segbtn")
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if icon is not None:
            b.setIcon(icon)
            b.setIconSize(QSize(15, 15))
        group.addButton(b, i)
        row.addWidget(b)
    return seg


def row_card(title: str, note: str) -> tuple[QFrame, QHBoxLayout, QLabel]:
    frame, layout = card("")
    row = QHBoxLayout()
    text = QVBoxLayout()
    text.addWidget(label(title, "title"))
    sub = label(note, "muted")
    sub.setWordWrap(True)
    text.addWidget(sub)
    row.addLayout(text, 1)
    layout.addLayout(row)
    return frame, row, sub


class SettingsPage(QWidget):
    theme_changed = Signal(str)

    def __init__(self, runner: Runner, guard: Guard, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner, self.guard = runner, guard
        self.display = load_display(runner._settings_root())
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(16)
        # ── 화면 (12/15 시안) ──
        screen = GroupCard("화면")
        row, _ = screen.add_row("프로그램 이름", "창 제목에 표시")
        self.name_edit = QLineEdit(self.display.name)
        self.name_edit.setMaxLength(60)
        self.name_edit.setFixedWidth(260)
        row.addWidget(self.name_edit)
        self.name_button = LockButton("적용", guard, "display_name", "프로그램 이름 변경", admin_ok=True)
        self.name_button.triggered.connect(self._save_name)
        row.addWidget(self.name_button)
        row, self.theme_note = screen.add_row("화면 테마")
        self.theme_group = QButtonGroup(self)
        row.addWidget(
            seg_box(
                [(" Dark", moon_icon(theme.TEAL, 48)), (" Light", sun_icon(theme.WARN, 48))],  # 12/15 사용자
                self.theme_group,
            )
        )
        self.theme_group.idClicked.connect(lambda i: self._save_theme(("dark", "light")[i]))
        left.addWidget(screen)
        # ── 저장 ──
        store = GroupCard("저장")
        row, _ = store.add_row("이미지 저장", "바이패스 중에는 판정과 관계없이 모두 저장")
        self.save_group = QButtonGroup(self)
        row.addWidget(seg_box([(text, None) for _key, text in SAVE_CHOICES], self.save_group))
        # 12/14 사용자 '저장 누르면 안 먹음': 1초마다 오는 화면 새로 고침이 고른 칸을 저장된 값으로 되돌려,
        # [저장]을 누를 때는 예전 값을 다시 저장하고 있었음 → 고르고 저장하기 전까지는 되돌리지 않음
        self._mode_picked = False
        self.save_group.idClicked.connect(self._pick_mode)
        # 관리자 로그인 중이면 칸을 누르는 즉시 저장 (시안: [저장] 버튼 없음). 작업자면 🔒 저장으로 비밀번호 확인
        self.save_mode = LockButton("저장", guard, "storage_mode", "이미지 저장 설정 변경", admin_ok=True)
        self.save_mode.triggered.connect(self._save_mode)
        row.addWidget(self.save_mode)
        row, self.folder_text = store.add_row("저장 폴더", "-")
        self.folder_button = LockButton("변경", guard, "storage_folder", "이미지 저장 폴더 변경", admin_ok=True)
        self.folder_button.triggered.connect(self._choose_folder)
        row.addWidget(self.folder_button)
        row, _ = store.add_row("수량 초기화", "수량·최근 이력을 비움 (날짜가 바뀌면 자동 0)")
        reset = LockButton("초기화", guard, "reset_counts", "생산 수량·최근 이력 초기화")
        reset.triggered.connect(runner.reset_counts)
        row.addWidget(reset)
        left.addWidget(store)
        # ── 관리 ──
        admin = GroupCard("관리")
        row, _ = admin.add_row("비밀번호", "관리자 비밀번호 바꾸기")
        change = LockButton("변경", guard, "password", "비밀번호 변경 (현재 비밀번호)")
        change.triggered.connect(self._change_password)
        row.addWidget(change)
        row, _ = admin.add_row("이미지 테스트", "폴더 이미지를 바로 검사해 표로 봄 (기록·PLC 없음)")
        open_test = QPushButton("열기")
        open_test.clicked.connect(self._image_test)
        row.addWidget(open_test)
        # 12/15 사용자: 다른 PC에서도 불러와 쓰게 설정 저장·불러오기
        row, _ = admin.add_row("설정 저장·불러오기", "설정 전체를 zip 하나로 (다른 PC로 옮길 때)")
        self.export_db = QCheckBox("검사 기록 DB 포함")  # 화면에는 안 보이고 [내보내기] 메뉴에서 고름
        self.export_password = QCheckBox("관리자 비밀번호 포함")
        export = QPushButton("내보내기")
        export.clicked.connect(lambda: self._export_menu(export))
        self.import_button = LockButton("가져오기", guard, "import", "설정 가져오기 (지금 설정을 바꿈)")
        self.import_button.triggered.connect(self._import)
        row.addWidget(export)
        row.addWidget(self.import_button)
        help_button = HelpButton(
            "설정 저장·불러오기",
            [
                ("담기는 것", "레시피(모든 리비전)·기준 이미지·보정·카메라·PLC·노출·화면 설정"),
                ("내보내기", "누르면 검사 기록 DB · 관리자 비밀번호를 함께 넣을지 고름"),
                ("불러오기", "지금 설정은 '_가져오기전_시각' 폴더에 남기고, 프로그램을 다시 켜면 적용"),
                ("검사 기록 DB", "보관용으로만 넣음 (불러올 때는 쓰지 않음)"),
            ],
        )
        help_button.setText("?")
        help_button.setFixedWidth(38)
        row.addWidget(help_button)
        left.addWidget(admin)
        left.addStretch(1)
        root.addLayout(left, 3)
        # ── 오른쪽: 시스템 로그 · 프로그램 정보 ──
        right = QVBoxLayout()
        right.setSpacing(16)
        events, buttons, events_layout, _note = head_card("시스템 로그")
        save_log = QPushButton("저장 (CSV)")
        save_log.setToolTip("오늘 시스템 로그 전체를 CSV 파일로 저장 (엑셀에서 열림)")
        save_log.clicked.connect(self._save_events)
        clear_log = QPushButton("지우기")
        clear_log.setToolTip("화면의 로그를 비웁니다. 기록 자체는 결과 DB에 그대로 남아 [저장]에는 들어갑니다.")
        clear_log.clicked.connect(self._clear_events)
        buttons.addWidget(save_log)
        buttons.addWidget(clear_log)
        self.events = QListWidget()
        self.events.setStyleSheet(
            f"QListWidget {{ background: {theme.IMAGE_BG}; border: none; border-radius: 8px; padding: 10px 6px;"
            f" color: {theme.MUTED}; font-size: 13px; }}"
        )
        events_layout.addWidget(self.events, 1)
        right.addWidget(events, 1)
        info, _buttons, info_layout, _note = head_card("프로그램 정보")
        info_layout.setSpacing(0)
        self.info_rows: dict[str, QLabel] = {}
        for k, name in enumerate(("버전", "레시피", "데이터 폴더", "결과 폴더")):
            if k:
                info_layout.addWidget(hline())
            line = QHBoxLayout()
            line.setContentsMargins(0, 12, 0, 12)
            line.addWidget(label(name, "small"))
            value = label("-")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(value, 1)
            self.info_rows[name] = value
            info_layout.addLayout(line)
        right.addWidget(info)
        root.addLayout(right, 2)
        runner.state_changed.connect(self.refresh)
        self._show_theme()
        self.refresh()

    def refresh(self) -> None:
        r = self.runner
        mode = r.storage_settings.mode
        for i, (key, _text) in enumerate(SAVE_CHOICES):
            b = self.save_group.button(i)
            if b is not None and not self._mode_picked and not self.guard.is_open("storage_mode"):
                b.setChecked(key == mode)
        self.folder_text.setText(str(r.image_root() or "결과 폴더 없음 (저장 불가)"))
        recipes = " · ".join(f"{e.recipe_id} r{e.revision}" for _n, e in sorted(r.programs.items())) or "없음"
        values = {
            "버전": f"ONE VISION {onevision.__version__}",
            "레시피": recipes,
            "데이터 폴더": str(r.data_root or "없음"),
            "결과 폴더": str(r.results_path.parent if r.results_path else "없음"),
        }
        for name, text in values.items():
            if self.info_rows[name].text() != text:
                self.info_rows[name].setText(text)
        self.save_mode.setVisible(not self.guard.admin)  # 관리자면 칸을 누르는 즉시 저장

    def refresh_events(self) -> None:
        self.events.clear()
        store = self.runner.store
        if store is None:
            return
        self.runner._every_second()
        now = datetime.now().astimezone()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        cleared = self.runner.log_cleared_at
        if cleared is not None and cleared > start:
            start = cleared  # [지우기] 뒤 것만 보임
        for e in reversed(store.search_events(EventWhere(start, now), limit=300)):
            text = f"{e.at.astimezone():%H:%M:%S}  {e.source} {e.action}"
            if e.detail:
                text += f" — {e.detail[:80]}"
            item = QListWidgetItem(text)
            if e.kind is EventKind.ALARM or "바이패스 켬" in e.action:
                item.setForeground(QColor(theme.NG))
            self.events.addItem(item)

    def _clear_events(self) -> None:
        self.runner.log_cleared_at = datetime.now().astimezone()
        self.refresh_events()

    def _save_events(self) -> None:
        store = self.runner.store
        if store is None:
            popup.notice(self, "로그 저장", "결과 DB가 없어 로그를 저장할 수 없습니다.")
            return
        self.runner._every_second()  # 남은 로그를 먼저 씀
        now = datetime.now().astimezone()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        rows = store.search_events(EventWhere(start, now), limit=100000)
        name = f"시스템로그_{now:%Y%m%d_%H%M}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "로그 저장", str(Path.home() / name), "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["시각", "종류", "어디", "무엇", "대상", "이전", "이후", "내용", "작업자"])
                for e in rows:
                    w.writerow(
                        [
                            f"{e.at.astimezone():%Y-%m-%d %H:%M:%S}",
                            e.kind.text,
                            e.source,
                            e.action,
                            e.target,
                            ", ".join(f"{k}={v}" for k, v in e.before.items()),
                            ", ".join(f"{k}={v}" for k, v in e.after.items()),
                            e.detail,
                            e.operator,
                        ]
                    )
        except OSError as e:
            popup.notice(self, "로그 저장 실패", f"파일을 쓸 수 없습니다 (엑셀에서 열려 있으면 닫아 주세요).\n{e}")
            return
        popup.notice(self, "로그 저장", f"{len(rows)}건 저장\n{path}", "ok")

    def showEvent(self, event: QShowEvent) -> None:
        self.refresh_events()
        super().showEvent(event)

    # ── 동작 ──
    def _save_storage(self, settings: StorageSettings) -> bool:
        r = self.runner
        root = r._settings_root()
        if root is None:
            return False
        try:
            save_storage_settings(root, settings.to_dict())
        except (DomainError, OSError) as e:
            r.events.add(EventKind.ALARM, "시스템 설정", "사진 저장 설정 저장 실패", detail=str(e))
            return False
        before = r.storage_settings
        r.storage_settings = settings
        if r.saver is not None:
            r.saver.update(r.storage_settings, r.image_root() or r.saver.root)
        r.events.add(
            EventKind.SETTING, "시스템 설정", "사진 저장 설정", detail=f"{before.mode}→{r.storage_settings.mode}"
        )
        self.refresh()
        return True

    def _pick_mode(self, _index: int) -> None:
        self._mode_picked = True
        if self.guard.admin:  # 12/15 시안: 관리자는 고르는 즉시 저장
            self._save_mode()

    def _export_menu(self, button: QPushButton) -> None:
        """[내보내기] → 무엇을 함께 넣을지 고르는 작은 메뉴 (12/15 시안: 체크칸을 화면에 늘 두지 않음)."""
        menu = QMenu(self)
        for text, db, pw in (
            ("설정만", False, False),
            ("설정 + 검사 기록 DB", True, False),
            ("설정 + 관리자 비밀번호", False, True),
            ("설정 + 검사 기록 DB + 관리자 비밀번호", True, True),
        ):
            action = menu.addAction(text)
            action.triggered.connect(lambda _c=False, db=db, pw=pw: self._export_with(db, pw))
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def _export_with(self, db: bool, password: bool) -> None:
        self.export_db.setChecked(db)
        self.export_password.setChecked(password)
        self._export()

    def _save_mode(self) -> None:
        index = self.save_group.checkedId()
        if index < 0:
            return
        key = SAVE_CHOICES[index][0]
        self._mode_picked = False
        if self._save_storage(replace(self.runner.storage_settings, mode=key)):
            popup.notice(self, "이미지 저장", f"'{SAVE_CHOICES[index][1]}'(으)로 저장했습니다.", "ok")
        else:
            popup.notice(self, "저장 실패", "이미지 저장 설정을 저장하지 못했습니다. 시스템 로그를 확인해 주세요.")
            self.refresh()

    def _choose_folder(self) -> None:
        start = str(self.runner.image_root() or Path.home())
        folder = QFileDialog.getExistingDirectory(self, "이미지 저장 폴더", start)
        if folder:
            self._save_storage(replace(self.runner.storage_settings, folder=folder))

    def _change_password(self) -> None:
        new = self.guard.ask_text("새 비밀번호 설정", True)
        if new is None:
            return
        try:
            self.guard.file.set(new)
        except DomainError as e:
            self.guard._show_error(e.message)
            return
        self.runner.events.add(EventKind.SETTING, "시스템 설정", "비밀번호 바꿈")

    def _export(self) -> None:
        from onevision.application import backup

        data_root = self.runner.data_root
        if data_root is None:
            popup.notice(self, "설정 내보내기", "데이터 폴더가 없습니다.")
            return
        name = f"ONE_VISION_설정_{datetime.now():%Y%m%d_%H%M}.zip"
        path, _ = QFileDialog.getSaveFileName(self, "설정 내보내기", str(Path.home() / "Desktop" / name), "zip (*.zip)")
        if not path:
            return
        try:
            manifest = backup.export_zip(
                data_root,
                self.runner._settings_root(),
                Path(path),
                onevision.__version__,
                self.export_db.isChecked(),
                self.export_password.isChecked(),
            )
        except (DomainError, OSError, ValueError) as e:
            popup.notice(self, "내보내기 실패", str(e), "error")
            return
        self.runner.events.add(EventKind.SETTING, "시스템 설정", "설정 내보내기", Path(path).name)
        popup.notice(self, "내보내기 완료", f"{Path(path).name}\n\n{manifest.summary()}", "info")

    def _import(self) -> None:
        from onevision.application import backup

        data_root = self.runner.data_root
        if data_root is None:
            popup.notice(self, "설정 가져오기", "데이터 폴더가 없습니다.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "설정 가져오기", str(Path.home() / "Desktop"), "zip (*.zip)")
        if not path:
            return
        try:
            manifest = backup.read_manifest(Path(path))
        except DomainError as e:
            popup.notice(self, "가져오기 실패", str(e), "error")
            return
        if not popup.ask(
            self,
            "설정 가져오기",
            f"{Path(path).name}\n\n{manifest.summary()}\n\n"
            "지금 설정을 백업한 뒤 바꿉니다. 프로그램을 다시 켜면 적용됩니다.",
            "가져오기",
            danger=True,
        ):
            return
        self.runner.set_stopped(True)  # 바뀐 설정으로 검사하지 않게 (다시 켜면 정지로 시작)
        try:
            saved = backup.import_zip(Path(path), data_root, self.runner._settings_root(), self.runner.registry)
        except (DomainError, OSError, ValueError) as e:
            popup.notice(self, "가져오기 실패", f"{e}\n지금 설정은 바뀌지 않았습니다.", "error")
            return
        self.runner.events.add(EventKind.SETTING, "시스템 설정", "설정 가져오기", Path(path).name, detail=str(saved))
        popup.notice(
            self,
            "가져오기 완료",
            f"이전 설정 백업: {saved}\n\n운전을 정지했습니다. 프로그램을 다시 켜면 가져온 설정으로 시작합니다.",
            "info",
        )

    def _image_test(self) -> None:
        from onevision.ui.image_test import ImageTestDialog

        dialog = ImageTestDialog(self.runner, self)
        self.image_test = dialog
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    # ── 화면 ──
    def _store_display(self, display: Display) -> bool:
        root = self.runner._settings_root()
        if root is None:
            popup.notice(self, "저장 불가", "결과 폴더가 없어 화면 설정을 저장할 수 없습니다.")
            return False
        try:
            save_display(root, display)
        except (DomainError, OSError) as e:
            self.runner.events.add(EventKind.ALARM, "시스템 설정", "화면 설정 저장 실패", detail=str(e))
            return False
        self.display = display
        return True

    def _save_name(self) -> None:
        name = self.name_edit.text().strip() or DEFAULT_NAME
        if self._store_display(replace(self.display, name=name)):
            self.name_edit.setText(name)
            window = self.window()
            window.setWindowTitle(self.display.window_title())
            self.runner.events.add(EventKind.SETTING, "시스템 설정", "프로그램 이름", detail=name)

    def _save_theme(self, key: str) -> None:
        if key == self.display.theme:
            self._show_theme()
            return
        if self._store_display(replace(self.display, theme=key)):
            self.runner.events.add(EventKind.SETTING, "시스템 설정", "화면 테마", detail=key)
            self._show_theme()
            self.theme_changed.emit(key)  # 12/14 사용자: 바로 바뀌게 → 메인 창이 화면을 다시 만듦
            return
        self._show_theme()

    def _show_theme(self) -> None:
        for i, key in enumerate(("dark", "light")):
            b = self.theme_group.button(i)
            if b is not None:
                b.setChecked(key == self.display.theme)
        self.theme_note.setText("")
