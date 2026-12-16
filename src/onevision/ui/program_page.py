"""검사 설정 화면 (메뉴 이름 12/14 사용자: 프로그램 → 검사 설정) (보기 전용, 와이어프레임 v3_프로그램).

PLC가 보내는 번호로 레시피가 자동으로 정해진다 (화면에서 고르지 않음). 번호마다 레시피·리비전·노출·기준과 기준사진.
번호마다 "라인 편집" (관리자 로그인 필요) → 라인 편집 화면. 저장은 새 리비전 (원래 파일은 그대로).
"""

import json
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QHideEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from onevision.application.program_list import ProgramEntry
from onevision.ui import theme
from onevision.ui.password import Guard
from onevision.ui.recipe_tab import RecipeTab
from onevision.ui.reference_tab import ReferenceTab
from onevision.ui.run_page import card
from onevision.ui.runner import PROGRAMS, Runner
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, CircleNumber, HelpButton, ImageView, hline

COLUMNS = ("번호", "레시피", "리비전", "노출", "도포율 기준", "끊김 기준", "기준 이미지", "파일")


def recipe_facts(path: Path) -> dict[str, str]:
    """레시피 파일에서 화면에 보일 값 (덮임·끊김 기준, 기준사진)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    facts: dict[str, str] = {}
    for step in data.get("steps", []):
        if step.get("tool_type_id") == "coverage":
            c = step.get("config", {})
            ok_min = c.get("line_ok_min")
            drop = c.get("line_drop_max")
            if c.get("use_reference") and drop is not None:
                facts["cover"] = f"기준 대비 −{float(drop):g} %p"
            elif ok_min is not None:
                facts["cover"] = f"{float(ok_min):g} % 이상"
            if c.get("use_gap"):
                facts["gap"] = f"{c.get('gap_max')} px 이하"
    for name, res in data.get("resources", {}).items():
        if res.get("type") == "image" and "reference" in name:
            facts["reference"] = str(res.get("path", ""))
    return facts


PROGRAM_HELP = [
    ("검사 레시피", "PLC 프로그램 ①·②마다 recipes 폴더에 있는 그 레시피의 최신 리비전으로 검사"),
    ("레시피 편집", "라인·금지 영역·판정 기준을 고침. 저장하면 새 리비전이 되고 이전 파일은 그대로 남음"),
    ("기준 이미지 탭", "새 기준 이미지를 촬영하거나 불러와, 최근 이미지 30장으로 미리 비교한 뒤 등록"),
    ("레시피 탭", "레시피 만들기·이름 바꾸기·①②에 적용·이전 리비전으로 되돌리기"),
    ("새로 고침", "프로그램 밖에서 recipes 폴더에 파일을 넣거나 지웠을 때 다시 읽기"),
]


class ProgramPage(QWidget):
    edit_requested = Signal(int)  # 라인 편집할 프로그램 번호
    edit_entry = Signal(object)  # 라인 편집할 레시피 (레시피 탭, 번호 없어도 됨)

    def __init__(self, runner: Runner, guard: Guard, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner, self.guard = runner, guard
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)
        # 12/15 시안: 탭 = 한 묶음 선택 칸 (기록 화면 기간 칸과 같은 모양), 오른쪽에 다시 읽기 · 도움말
        tabs = QHBoxLayout()
        tabs.setSpacing(8)
        seg = QFrame()
        seg.setObjectName("seg")
        seg_row = QHBoxLayout(seg)
        seg_row.setContentsMargins(3, 3, 3, 3)
        seg_row.setSpacing(2)
        self.tab_group = QButtonGroup(self)
        for i, name in enumerate(("검사 설정", "기준 이미지", "레시피")):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setObjectName("segbtn")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tab_group.addButton(button, i)
            seg_row.addWidget(button)
        tabs.addWidget(seg)
        tabs.addStretch(1)
        self.note = label("", "muted")
        self.note.setStyleSheet(f"color: {theme.WARN};")
        self.reload_button = QPushButton("↻ 레시피 다시 읽기")
        self.reload_button.clicked.connect(runner.reload_programs)
        self.help_button = HelpButton("검사 설정 도움말", PROGRAM_HELP)
        tabs.addWidget(self.note)
        tabs.addWidget(self.reload_button)
        tabs.addWidget(self.help_button)
        outer.addLayout(tabs)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        overview = QWidget()
        root = QVBoxLayout(overview)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)
        self.stack.addWidget(overview)
        self.reference = ReferenceTab(runner, guard)
        self.stack.addWidget(self.reference)
        self.recipes = RecipeTab(runner, guard)
        self.stack.addWidget(self.recipes)
        self.recipes.edit_lines.connect(self.edit_entry)
        self.tab_group.idClicked.connect(self.show_tab)
        first_tab = self.tab_group.button(0)
        if first_tab is not None:
            first_tab.setChecked(True)
        # 12/15 사용자: 노출·기준 표는 빼고 (레시피 편집 안에서 봄) 레시피 이름과 기준 이미지만
        self.table = QTableWidget(len(PROGRAMS), len(COLUMNS))  # CSV·시험에서 쓰는 값 보관용 (화면에는 안 보임)
        self.table.hide()
        images = QHBoxLayout()
        images.setSpacing(14)
        self.views: dict[int, ImageView] = {}
        self.titles: dict[int, QLabel] = {}
        self.refs: dict[int, QLabel] = {}
        self.revs: dict[int, QLabel] = {}
        for n in PROGRAMS:
            frame, layout = card("")
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
            head = QHBoxLayout()
            head.setContentsMargins(18, 12, 18, 12)
            head.setSpacing(10)
            head.addWidget(CircleNumber(n, 24))
            title = label("", "title")
            self.titles[n] = title
            head.addWidget(title)
            rev = QLabel("")
            rev.setStyleSheet(
                f"background: {theme.PANEL_2}; color: {theme.MUTED}; border-radius: 6px; padding: 2px 8px;"
                " font-size: 12px; font-weight: bold;"
            )
            self.revs[n] = rev
            head.addWidget(rev)
            head.addStretch(1)
            edit = QPushButton("레시피 편집")
            edit.setObjectName("primary")
            edit.setToolTip("관리자 전용 · 저장 시 비밀번호 확인")
            edit.clicked.connect(lambda _c=False, n=n: self._edit(n))
            head.addWidget(edit)
            layout.addLayout(head)
            layout.addWidget(hline())
            body = QVBoxLayout()
            body.setContentsMargins(18, 14, 18, 18)
            body.setSpacing(10)
            ref = label("", "small")
            self.refs[n] = ref
            body.addWidget(ref)
            view = ImageView()
            body.addWidget(view, 1)
            layout.addLayout(body, 1)
            self.views[n] = view
            images.addWidget(frame, 1)
        root.addLayout(images, 1)
        runner.state_changed.connect(self._maybe_refresh)
        self._shown: tuple[object, ...] = ()
        self.refresh()

    def show_tab(self, index: int) -> None:
        if index != 1:
            self.reference.leave()
        else:
            self.reference._show_target()
            self.reference._show_current()
        if index == 2:
            self.recipes.refresh()
        button = self.tab_group.button(index)
        if button is not None:
            button.setChecked(True)
        for w in (self.note, self.reload_button, self.help_button):
            w.setVisible(index == 0)
        self.stack.setCurrentIndex(index)

    def _reference_for(self, entry: ProgramEntry) -> None:
        self.reference.use_recipe(entry)
        self.show_tab(1)

    def hideEvent(self, event: QHideEvent) -> None:
        self.reference.leave()  # 다른 메뉴로 가면 기준 이미지 라이브를 끔
        super().hideEvent(event)

    def _edit(self, number: int) -> None:
        if number not in self.runner.programs:
            return
        if self.guard.admin or self.guard.login_admin("관리자 로그인 — 레시피 편집"):
            self.edit_requested.emit(number)

    def _maybe_refresh(self) -> None:
        key: tuple[object, ...] = tuple((n, e.path, e.revision) for n, e in sorted(self.runner.programs.items()))
        key += (self.runner.program_error, self.runner.cameras.info)
        if key != self._shown:
            self._shown = key
            self.refresh()

    def refresh(self) -> None:
        r = self.runner
        for i, n in enumerate(PROGRAMS):
            entry: ProgramEntry | None = r.programs.get(n)
            facts = recipe_facts(entry.path) if entry is not None else {}
            values = (
                CIRCLED[n],
                entry.recipe_id if entry else "없음",
                f"r{entry.revision}" if entry else "-",
                r.exposure_of(entry.recipe_id) if entry else "-",
                facts.get("cover", "-"),
                facts.get("gap", "-"),
                Path(facts.get("reference", "-")).name,
                entry.status if entry else "-",
            )
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)  # 12/15 사용자: 제목과 칸 정렬 맞춤
                self.table.setItem(i, col, item)
            self.titles[n].setText(entry.recipe_id if entry else "레시피 없음")
            self.revs[n].setText(f"r{entry.revision}" if entry else "")
            self.revs[n].setVisible(entry is not None)
            ref_name = Path(facts.get("reference", "")).name
            self.refs[n].setText(f"기준 이미지 · {ref_name}" if ref_name else "")
            image = None
            reason = "레시피 없음"
            if entry is not None and r.data_root is not None and facts.get("reference"):
                path = r.data_root / facts["reference"]
                data = np.fromfile(path, np.uint8) if path.is_file() else None
                decoded = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data is not None else None
                image = np.asarray(decoded, np.uint8) if decoded is not None else None
                reason = f"기준 이미지 없음: {path}"
            self.views[n].show_image(image, reason)
        self.note.setText(r.program_error)  # 평소 설명은 [도움말] (12/15 사용자)
