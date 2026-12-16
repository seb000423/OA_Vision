"""이미지 테스트 창 (12/15 사용자: 폴더를 골라도 아무 일이 없었음 → 그 자리에서 바로 검사).

폴더의 이미지를 프로그램 ①/② 최신 레시피로 검사해 표로 보인다. 기록·이미지 저장·PLC 회신 없음.
저장된 검사 이미지 폴더(1_…, 2_… 아래)는 폴더 이름으로 프로그램을 정하고, 그 밖은 고른 번호로 검사.
줄을 누르면 왼쪽에 결과 이미지 (NG 위치 빨강, 검사 영역 초록).
"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from onevision.application.manual import IMAGE_SUFFIXES
from onevision.ui import theme
from onevision.ui.run_page import card
from onevision.ui.runner import PROGRAMS, Runner, Shot
from onevision.ui.theme import label
from onevision.ui.widgets import CIRCLED, ImageView, JudgmentTag

COLUMNS = ("이미지", "번호", "판정", "도포율", "끊김", "NG 위치")
MAX_FILES = 500


def program_of(path: Path, chosen: int) -> int:
    """저장 폴더 이름(1_도포…, 2_도포…)으로 번호. 없으면 고른 번호."""
    for part in reversed(path.parts[:-1]):
        head = part.split("_", 1)[0]
        if head.isdigit() and int(head) in PROGRAMS and "_" in part:
            return int(head)
    return chosen


def find_images(folder: Path) -> list[Path]:
    """폴더 아래 원본 이미지 (결과 그림 _result 는 뺌), 이름순."""
    found = [
        p
        for p in folder.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES and not p.stem.endswith("_result")
    ]
    return sorted(found, key=lambda p: p.name)[:MAX_FILES]


class ImageTestDialog(QDialog):
    def __init__(self, runner: Runner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.runner = runner
        self.files: list[Path] = []
        self.shots: dict[int, Shot] = {}
        self._stop = False
        self.setWindowTitle("이미지 테스트")
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)
        left, left_layout = card("")
        head = QHBoxLayout()
        self.tag = JudgmentTag()
        self.head = label("폴더를 고르고 [전체 검사]를 누르세요", "muted")
        head.addWidget(self.tag)
        head.addWidget(self.head, 1)
        left_layout.addLayout(head)
        self.view = ImageView()
        left_layout.addWidget(self.view, 1)
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        left_layout.addWidget(self.note)
        root.addWidget(left, 3)
        side, side_layout = card("")
        top = QHBoxLayout()
        pick = QPushButton("폴더 선택")
        pick.clicked.connect(self._pick)
        top.addWidget(pick)
        top.addWidget(label("번호", "muted"))
        self.program_group = QButtonGroup(self)
        for n in PROGRAMS:
            b = QPushButton(CIRCLED[n])
            b.setCheckable(True)
            b.setToolTip("저장 폴더(1_…, 2_…)가 아닌 이미지에 쓸 번호")
            b.setStyleSheet(f"QPushButton:checked {{ background: {theme.SELECT}; border: 2px solid {theme.TEAL}; }}")
            self.program_group.addButton(b, n)
            top.addWidget(b)
        first = self.program_group.button(1)
        if first is not None:
            first.setChecked(True)
        top.addStretch(1)
        side_layout.addLayout(top)
        self.folder_text = label("폴더 없음", "muted")
        self.folder_text.setWordWrap(True)
        side_layout.addWidget(self.folder_text)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.currentCellChanged.connect(lambda row, _c, _r, _p: self._show(row))
        side_layout.addWidget(self.table, 1)
        self.summary = label("", "muted")
        side_layout.addWidget(self.summary)
        buttons = QHBoxLayout()
        self.run_button = QPushButton("전체 검사")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.run_all)
        self.stop_button = QPushButton("멈춤")
        self.stop_button.clicked.connect(self._halt)
        close = QPushButton("닫기")
        close.clicked.connect(self.reject)
        for b in (self.run_button, self.stop_button, close):
            buttons.addWidget(b)
        side_layout.addLayout(buttons)
        root.addWidget(side, 2)
        self._buttons(False)
        host = parent.window() if parent is not None else None
        if host is not None:
            r = host.geometry()
            w, h = round(r.width() * 0.92), round(r.height() * 0.9)
            self.setGeometry(r.x() + (r.width() - w) // 2, r.y() + (r.height() - h) // 2, w, h)
        else:
            self.resize(1400, 820)

    @property
    def chosen(self) -> int:
        n = self.program_group.checkedId()
        return n if n in PROGRAMS else 1

    def _buttons(self, running: bool) -> None:
        self.run_button.setEnabled(bool(self.files) and not running)
        self.stop_button.setEnabled(running)

    def _pick(self) -> None:
        start = self.runner.image_root() or self.runner.data_root or Path.home()
        folder = QFileDialog.getExistingDirectory(self, "이미지 폴더", str(start))
        if folder:
            self.open_folder(Path(folder))

    def open_folder(self, folder: Path) -> None:
        self.files = find_images(folder)
        self.shots = {}
        self.folder_text.setText(
            f"{folder}\n이미지 {len(self.files)}장" + (f" (처음 {MAX_FILES}장)" if len(self.files) >= MAX_FILES else "")
        )
        self.table.setRowCount(len(self.files))
        for row, path in enumerate(self.files):
            self._row(row, path, None)
        self.summary.setText("")
        self._buttons(False)

    def _row(self, row: int, path: Path, shot: Shot | None) -> None:
        n = shot.program if shot is not None else program_of(path, self.chosen)
        s = shot.summary if shot is not None else None
        values = (
            path.name,
            CIRCLED.get(n, "-"),
            shot.judgment.value if shot is not None else "-",
            s.cover if s is not None else "",
            s.gap if s is not None else "",
            s.ng_area if s is not None else "",
        )
        for col, text in enumerate(values):
            item = QTableWidgetItem(text)
            if col:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if col == 2 and shot is not None:
                item.setForeground(QColor(theme.OK if text == "OK" else theme.NG))
            self.table.setItem(row, col, item)

    def _halt(self) -> None:
        self._stop = True

    def run_all(self) -> None:
        self._stop = False
        self._buttons(True)
        ng = err = 0
        for row, path in enumerate(self.files):
            if self._stop:
                break
            shot = self.runner.inspect_file(program_of(path, self.chosen), path)
            self.shots[row] = shot
            self._row(row, path, shot)
            ng += shot.judgment.value == "NG"
            err += shot.judgment.value == "ERROR"
            self.summary.setText(f"{len(self.shots)}/{len(self.files)}장 · NG {ng} · 검사 불가 {err}")
            if row == 0:
                self.table.selectRow(0)
            QApplication.processEvents()  # 트리거가 오면 그사이 정상 검사·회신
        self._buttons(False)

    def _show(self, row: int) -> None:
        shot = self.shots.get(row)
        if shot is None:
            return
        image = shot.area_image if shot.area_image is not None else shot.image
        self.view.show_image(image, shot.no_image_reason)
        self.tag.show_judgment(shot.judgment)
        self.head.setText(f"{CIRCLED.get(shot.program, '')} {shot.recipe_label} · {self.files[row].name}")
        s = shot.summary
        self.note.setText(s.cover_note or s.gap_note or s.result_note or "")
