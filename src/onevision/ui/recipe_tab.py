"""검사 설정 → [레시피] 탭 (12/15 사용자).

왼쪽: 레시피 목록 (레시피마다 마지막 리비전, ①/② 표시) + 복사해서 새로 만들기 · 이름 바꾸기 · ①/②에 적용.
오른쪽: 고른 레시피 (기준 이미지 + 라인) · [레시피 편집] (기준 이미지 바꾸기는 편집 화면 안) · 리비전 기록과 되돌리기.
모든 저장은 새 리비전 파일 (recipes/<ID>/<ID>.r<n>.json). 운전에 바로 영향 있는 것(번호 적용·되돌리기)은 비밀번호.
"""

import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from onevision.application import recipe_admin as ra
from onevision.application import reference_change as rc
from onevision.application.program_list import ProgramEntry, scan_programs
from onevision.domain.errors import DomainError
from onevision.domain.event import EventKind
from onevision.ui import popup, theme
from onevision.ui.password import Guard, LockButton
from onevision.ui.reference_tab import draw_lines
from onevision.ui.run_page import card
from onevision.ui.runner import PROGRAMS, Runner
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, ImageView

LIST_COLUMNS = ("번호", "레시피 이름", "ID (폴더)", "리비전", "라인", "수정")
REV_COLUMNS = ("리비전", "저장", "내용")


def _line_count(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return "-"
    for res in data.get("resources", {}).values():
        if isinstance(res, dict) and res.get("type") == "bead_path":
            return str(len(res.get("segments", [])))
    return "-"


def _table(columns: tuple[str, ...]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setShowGrid(False)
    return table


class RecipeTab(QWidget):
    edit_lines = Signal(object)  # ProgramEntry → 라인 편집

    def __init__(self, runner: Runner, guard: Guard, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner, self.guard = runner, guard
        self.entries: list[ProgramEntry] = []
        self.revs: list[ra.Revision] = []
        self.selected_id = ""
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        # ── 왼쪽: 목록 ──
        left, left_layout = card("레시피 목록")
        self.table = _table(LIST_COLUMNS)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._picked)
        left_layout.addWidget(self.table, 1)
        self.list_note = label("", "muted")
        self.list_note.setWordWrap(True)
        left_layout.addWidget(self.list_note)
        row1 = QHBoxLayout()
        self.copy_button = QPushButton("복사해서 새로 만들기")
        self.copy_button.setObjectName("primary")
        self.copy_button.clicked.connect(self._copy)
        self.rename_button = QPushButton("이름 바꾸기")
        self.rename_button.clicked.connect(self._rename)
        row1.addWidget(self.copy_button, 1)
        row1.addWidget(self.rename_button)
        left_layout.addLayout(row1)
        row2 = QHBoxLayout()
        self.assign_buttons: dict[int, LockButton] = {}
        for n in PROGRAMS:
            button = LockButton(f"{CIRCLED[n]}에 적용", guard, f"recipe_assign_{n}", f"{CIRCLED[n]} 레시피 바꾸기")
            button.triggered.connect(lambda n=n: self._assign(n))
            self.assign_buttons[n] = button
            row2.addWidget(button, 1)
        left_layout.addLayout(row2)
        root.addWidget(left, 3)
        # ── 오른쪽: 고른 레시피 ──
        side, side_layout = card("")
        self.title = label("레시피를 고르세요", "title")
        self.title.setWordWrap(True)
        side_layout.addWidget(self.title)
        self.view = ImageView()
        self.view.setMinimumHeight(200)
        side_layout.addWidget(self.view, 2)
        self.facts = label("", "muted")
        self.facts.setWordWrap(True)
        side_layout.addWidget(self.facts)
        edit_row = QHBoxLayout()
        self.lines_button = QPushButton("레시피 편집")
        self.lines_button.clicked.connect(self._edit_lines)
        edit_row.addWidget(self.lines_button, 1)  # 12/15 사용자: 기준 이미지 바꾸기는 레시피 편집 화면 안으로
        side_layout.addLayout(edit_row)
        side_layout.addWidget(label("리비전 기록", "muted"))
        self.rev_table = _table(REV_COLUMNS)
        rh = self.rev_table.horizontalHeader()
        rh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.rev_table.setWordWrap(False)
        self.rev_table.itemSelectionChanged.connect(self._rev_picked)
        side_layout.addWidget(self.rev_table, 2)
        self.restore_button = LockButton("이 리비전으로 되돌리기", guard, "recipe_restore", "레시피 되돌리기")
        self.restore_button.triggered.connect(self._restore)
        side_layout.addWidget(self.restore_button)
        root.addWidget(side, 2)
        runner.state_changed.connect(self._maybe_refresh)
        self._shown: tuple[object, ...] = ()
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:
        self.refresh()  # 라인 편집·기준 이미지 저장 뒤 돌아오면 새 리비전
        super().showEvent(event)

    # ── 목록 ──
    def _folder(self) -> Path | None:
        return self.runner.recipe_dir

    def _maybe_refresh(self) -> None:
        key: tuple[object, ...] = tuple((n, e.path, e.revision) for n, e in sorted(self.runner.programs.items()))
        if key != self._shown:
            self._shown = key
            self.refresh()

    def refresh(self) -> None:
        folder = self._folder()
        entries = scan_programs(folder, self.runner.registry) if folder is not None else []

        def order(e: ProgramEntry) -> tuple[int, str]:
            number = e.recipe.program_no if e.recipe is not None else ""
            return (int(number) if number.isdigit() else 99, e.name)

        self.entries = sorted(entries, key=order)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.entries))
        chosen = -1
        for row, e in enumerate(self.entries):
            number = e.recipe.program_no if e.recipe is not None else ""
            mark = CIRCLED.get(int(number), number) if number.isdigit() else "-"
            values = (mark, e.name, e.recipe_id, f"r{e.revision}", _line_count(e.path), f"{e.modified:%m/%d %H:%M}")
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if col != 1:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == 0 and mark != "-":
                    item.setForeground(QColor(theme.TEAL))
                if e.recipe is None:
                    item.setForeground(QColor(theme.NG))
                    item.setToolTip(e.error)
                self.table.setItem(row, col, item)
            if e.recipe_id == self.selected_id:
                chosen = row
        if chosen < 0 and self.entries:
            chosen = 0
        if chosen >= 0:
            self.table.selectRow(chosen)
        self.table.blockSignals(False)
        used = sum(1 for e in self.entries if e.recipe is not None and e.recipe.program_no)
        self.list_note.setText(
            f"레시피 {len(self.entries)}개 · 운전에 쓰는 것 {used}개 (① ② 표시)."
            " 번호 없는 레시피는 검사에 쓰이지 않습니다."
        )
        self._picked()

    def current(self) -> ProgramEntry | None:
        row = self.table.currentRow()
        selected = self.table.selectionModel().selectedRows()
        if selected:
            row = selected[0].row()
        return self.entries[row] if 0 <= row < len(self.entries) else None

    def _picked(self) -> None:
        e = self.current()
        self.selected_id = e.recipe_id if e is not None else ""
        ok = e is not None and e.recipe is not None
        self.copy_button.setEnabled(ok)
        self.rename_button.setEnabled(ok)
        self.lines_button.setEnabled(ok)
        for n, button in self.assign_buttons.items():
            button.setEnabled(ok and e is not None and e.recipe is not None and e.recipe.program_no != str(n))
        self._show_detail(e)
        self._load_revisions(e)

    def _show_detail(self, e: ProgramEntry | None) -> None:
        if e is None:
            self.title.setText("레시피를 고르세요")
            self.view.show_image(None, "레시피 없음")
            self.facts.setText("")
            return
        number = e.recipe.program_no if e.recipe is not None else ""
        mark = f"{CIRCLED[int(number)]} " if number.isdigit() and int(number) in CIRCLED else ""
        self.title.setText(f"{mark}{e.name}  ·  {e.recipe_id} r{e.revision}")
        root = self.runner.data_root or Path()
        try:
            data = json.loads(e.path.read_text(encoding="utf-8"))
            _name, res = rc._reference_resource(data)
            image = rc.read_gray(root / str(res["path"]))
            self.view.show_image(draw_lines(image, data, (80, 200, 80)))
            ref_name = Path(str(res["path"])).name
        except (DomainError, OSError, ValueError, KeyError) as err:
            self.view.show_image(None, str(err))
            ref_name = "-"
        use = f"{CIRCLED[int(number)]} 운전에 사용 중" if mark else "운전에 쓰지 않음 (번호 없음)"
        self.facts.setText(
            f"{use} · 노출 {self.runner.exposure_of(e.recipe_id)} · 기준 이미지 {ref_name}\n폴더 recipes\\{e.recipe_id}"
        )

    # ── 리비전 ──
    def _load_revisions(self, e: ProgramEntry | None) -> None:
        folder = self._folder()
        self.revs = ra.revisions(folder, e.recipe_id, self.runner.registry) if e is not None and folder else []
        self.rev_table.blockSignals(True)
        self.rev_table.setRowCount(len(self.revs))
        for row, r in enumerate(self.revs):
            text = r.recipe.description if r.recipe is not None else f"읽기 실패: {r.error}"
            now = " (지금)" if row == 0 else ""
            for col, value in enumerate((f"r{r.revision}{now}", f"{r.modified:%m/%d %H:%M}", text)):
                item = QTableWidgetItem(value)
                item.setToolTip(text)
                if col < 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if row == 0:
                    item.setForeground(QColor(theme.TEAL))
                self.rev_table.setItem(row, col, item)
        self.rev_table.clearSelection()
        self.rev_table.blockSignals(False)
        self._rev_picked()

    def _rev_picked(self) -> None:
        rows = self.rev_table.selectionModel().selectedRows()
        row = rows[0].row() if rows else -1
        self.restore_button.setEnabled(0 < row < len(self.revs) and self.revs[row].recipe is not None)

    # ── 동작 ──
    def _admin(self, why: str) -> bool:
        return self.guard.admin or self.guard.login_admin(f"관리자 로그인 — {why}")

    def _done(self, what: str, paths: list[Path], recipe_id: str) -> None:
        names = ", ".join(p.name for p in paths)
        self.runner.events.add(EventKind.SETTING, "검사 설정", what, recipe_id, detail=names)
        self.selected_id = recipe_id
        self.runner.reload_programs()
        self.refresh()

    def _copy(self) -> None:
        e, folder, root = self.current(), self._folder(), self.runner.data_root
        if e is None or e.recipe is None or folder is None or root is None or not self._admin("레시피 만들기"):
            return
        dialog = popup.Popup(self, "새 레시피", f"{e.name} ({e.recipe_id} r{e.revision})를 복사합니다.", "ask", 460)
        name = QLineEdit(f"{e.name} 복사")
        ident = QLineEdit(ra.suggest_id(folder, e.recipe_id))
        dialog.body.addWidget(label("레시피 이름 (화면에 보이는 이름)", "muted"))
        dialog.body.addWidget(name)
        dialog.body.addWidget(label("ID (폴더·파일 이름 · 영문·숫자·_·-)", "muted"))
        dialog.body.addWidget(ident)
        dialog.body.addWidget(label("번호 없이 만들어져 운전에는 아직 쓰이지 않습니다.", "muted"))
        no = dialog.add_button("취소")
        yes = dialog.add_button("만들기", primary=True)
        no.clicked.connect(dialog.reject)
        yes.clicked.connect(dialog.accept)
        name.selectAll()
        name.setFocus()
        if not dialog.exec():
            return
        try:
            path = ra.copy_recipe(e, ident.text(), name.text(), folder, root, self.runner.registry)
        except (DomainError, OSError) as err:
            popup.notice(self, "만들기 실패", str(err))
            return
        self._done(f"레시피 만듦 {path.stem} ({e.recipe_id} r{e.revision} 복사)", [path], ident.text().strip())
        popup.notice(
            self,
            "만들기 완료",
            f"{path.parent.name}\\{path.name}\n[레시피 편집]에서 고친 뒤 ①/②에 적용하세요.",
            "info",
        )

    def _rename(self) -> None:
        e, folder = self.current(), self._folder()
        if e is None or folder is None or not self._admin("레시피 이름 바꾸기"):
            return
        dialog = popup.Popup(self, "이름 바꾸기", f"{e.recipe_id} · 새 리비전으로 저장 (폴더·ID는 그대로)", "ask", 420)
        name = QLineEdit(e.name)
        dialog.body.addWidget(name)
        no = dialog.add_button("취소")
        yes = dialog.add_button("저장", primary=True)
        no.clicked.connect(dialog.reject)
        yes.clicked.connect(dialog.accept)
        name.selectAll()
        name.setFocus()
        if not dialog.exec():
            return
        try:
            path = ra.rename(folder, e.recipe_id, name.text(), self.runner.registry)
        except (DomainError, OSError) as err:
            popup.notice(self, "이름 바꾸기 실패", str(err))
            return
        self._done(f"레시피 이름 바꿈 {e.name} → {name.text().strip()}", [path], e.recipe_id)

    def _assign(self, number: int) -> None:
        e, folder = self.current(), self._folder()
        if e is None or folder is None:
            return
        old = self.runner.programs.get(number)
        before = f"{old.name} ({old.recipe_id} r{old.revision})" if old is not None else "없음"
        moved = ""
        if e.recipe is not None and e.recipe.program_no.isdigit():
            moved = f"\n⚠ 이 레시피는 지금 {CIRCLED[int(e.recipe.program_no)]}에서 쓰고 있어 그 번호는 비게 됩니다."
        if not popup.ask(
            self,
            f"{CIRCLED[number]} 레시피 바꾸기",
            f"{CIRCLED[number]}: {before}\n→ {e.name} ({e.recipe_id} r{e.revision})\n다음 검사부터 적용됩니다.{moved}",
            "적용",
            danger=bool(moved),
        ):
            return
        try:
            paths = ra.assign(folder, e.recipe_id, number, self.runner.registry)
        except (DomainError, OSError) as err:
            popup.notice(self, "적용 실패", str(err))
            return
        self._done(f"{CIRCLED[number]} 레시피 바꿈 {before} → {e.recipe_id}", paths, e.recipe_id)
        popup.notice(self, "적용 완료", f"{CIRCLED[number]} = {e.name}\n다음 검사부터 적용됩니다.", "info")

    def _restore(self) -> None:
        e, folder = self.current(), self._folder()
        rows = self.rev_table.selectionModel().selectedRows()
        if e is None or folder is None or not rows:
            return
        rev = self.revs[rows[0].row()]
        use = (
            "다음 검사부터 적용됩니다."
            if e.recipe is not None and e.recipe.program_no
            else "운전에는 쓰지 않는 레시피입니다."
        )
        if not popup.ask(
            self,
            "레시피 되돌리기",
            f"{e.recipe_id}: r{rev.revision}의 라인·기준 이미지·기준값을 새 리비전 r{e.revision + 1}로 저장합니다.\n"
            f"(이름·번호는 그대로 · 지금 r{e.revision} 파일도 남습니다)\n{use}",
            "되돌리기",
        ):
            return
        try:
            path = ra.restore(folder, e.recipe_id, rev.revision, self.runner.registry)
        except (DomainError, OSError) as err:
            popup.notice(self, "되돌리기 실패", str(err))
            return
        self._done(f"레시피 되돌림 {e.recipe_id} r{rev.revision} → {path.stem.split('.')[-1]}", [path], e.recipe_id)
        popup.notice(self, "되돌리기 완료", f"{path.name}\n{use}", "info")

    def _edit_lines(self) -> None:
        e = self.current()
        if e is not None and self._admin("레시피 편집"):
            self.edit_lines.emit(e)
