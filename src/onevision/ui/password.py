"""로그인과 비밀번호 잠금 (화면설계 3-7, 12/14 사용자 결정).

12/14 11:54 바뀜 (사용자): 프로그램을 켜면 먼저 로그인. 작업자는 비밀번호 없이 들어가 운전·기록 보기만,
관리자는 비밀번호로 들어감. 관리자로 들어와 있어도 생산에 영향 주는 동작은 아래처럼 그때마다 비밀번호를 한 번 더 묻는다.
관리자는 로그아웃을 누를 때까지 관리자 (12/15 사용자: 자동 로그아웃 없앰. 그 전 12/14: 1시간 무조작이면 작업자로).

아래는 그 전부터 있던 동작 잠금:

- 계정은 없다. 비밀번호 하나. 화면은 누구나 볼 수 있다.
- 생산에 영향 주는 동작(바이패스 켜기, 테스트 모드 시작, 노출 저장, 카메라·PLC 연결, 수량 초기화, 설정 저장)은
  매번 비밀번호를 묻는다. 끄기(바이패스·테스트 끝내기)는 묻지 않는다.
- 두 단계: 비밀번호가 맞으면 그 버튼 하나만 풀린다. 사용자가 그 버튼을 한 번 더 눌러야 실행된다.
  실행하거나 화면을 떠나거나 로그아웃하면 다시 잠긴다 (12/14: 30초 제한 없앰).
- 파일: 결과 폴더(이 PC의 로컬 디스크) system/ui_password.json. PBKDF2-SHA256 + 소금. 비밀번호 글자는 저장하지 않는다.
  파일이 없으면 처음 풀 때 새 비밀번호를 정한다.
"""

import hashlib
import hmac
import json
import logging
import os
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPaintEvent, QPen, QShowEvent
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from onevision.domain.errors import DomainError, ErrorCode
from onevision.ui import popup, theme
from onevision.ui.popup import Popup

PASSWORD_FILE = Path("system") / "ui_password.json"
ITERATIONS = 200_000
MIN_LENGTH = 4
log = logging.getLogger(__name__)  # 로그인·잠금 풀림을 로그에 남김 (12/14: 누가 언제 관리자였는지 추적)
OPERATOR, ADMIN = "작업자", "관리자"


def _hash(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


class PasswordFile:
    """비밀번호 해시 파일. root가 None이면(결과 폴더 없음) 저장할 수 없어 잠금을 풀 수 없다."""

    def __init__(self, root: Path | None) -> None:
        self.path = None if root is None else root / PASSWORD_FILE

    @property
    def exists(self) -> bool:
        return self.path is not None and self.path.is_file()

    def set(self, password: str) -> None:
        if self.path is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, "결과 폴더가 없어 비밀번호를 저장할 수 없음 (.env 확인)")
        if len(password) < MIN_LENGTH:
            raise DomainError(ErrorCode.INVALID_VALUE, f"비밀번호는 {MIN_LENGTH}자 이상")
        salt = os.urandom(16)
        data = {"salt": salt.hex(), "iterations": ITERATIONS, "hash": _hash(password, salt, ITERATIONS).hex()}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data), encoding="utf-8")
        temp.replace(self.path)

    def check(self, password: str) -> bool:
        if not self.exists:
            return False
        assert self.path is not None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            salt, iterations = bytes.fromhex(str(data["salt"])), int(data["iterations"])
            expected = bytes.fromhex(str(data["hash"]))
        except (OSError, ValueError, KeyError) as e:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"비밀번호 파일을 읽을 수 없음: {self.path} ({e})") from e
        return hmac.compare_digest(_hash(password, salt, iterations), expected)


class PasswordDialog(Popup):
    def __init__(self, parent: QWidget | None, title: str, new: bool = False) -> None:
        login = title.startswith("관리자 로그인")
        note = (
            "관리자 비밀번호를 설정하세요 (4자 이상)."
            if new
            else "작업이 끝나면 로그아웃하세요 (자동 로그아웃 없음)."
            if login and title == "관리자 로그인"
            else "확인 후 버튼을 한 번 더 누르면 실행됩니다."
        )
        super().__init__(parent, title.replace("관리자 로그인 — ", "관리자 로그인\n"), note, "lock", 400)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setPlaceholderText("비밀번호")
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setMinimumHeight(42)
        self.body.addWidget(self.edit)
        self.again: QLineEdit | None = None
        if new:
            self.again = QLineEdit()
            self.again.setEchoMode(QLineEdit.EchoMode.Password)
            self.again.setPlaceholderText("비밀번호 확인")
            self.again.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.again.setMinimumHeight(42)
            self.body.addWidget(self.again)
        self.error = QLabel("")
        self.error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error.setStyleSheet(f"color: {theme.NG};")
        self.body.addWidget(self.error)
        self.add_button("취소").clicked.connect(self.reject)
        ok = self.add_button("설정" if new else "로그인" if login else "잠금 해제", primary=True)
        ok.clicked.connect(self.accept)
        self.edit.returnPressed.connect(self.accept if self.again is None else self.again.setFocus)
        if self.again is not None:
            self.again.returnPressed.connect(self.accept)

    def showEvent(self, event: QShowEvent) -> None:
        """창이 뜨면 바로 입력 (12/14 사용자: 관리자 고르면 바로 비밀번호가 쳐지지 않음)."""
        super().showEvent(event)
        self.activateWindow()
        self.raise_()
        QTimer.singleShot(0, self._focus_edit)

    def _focus_edit(self) -> None:
        self.activateWindow()
        self.edit.setFocus(Qt.FocusReason.ActiveWindowFocusReason)


class Guard(QObject):
    """버튼마다 잠금. key = 버튼 이름. 한 번에 하나만 풀린다 (다른 것을 풀면 앞의 것은 잠김)."""

    changed = Signal()  # 풀림·잠김이 바뀜 (관리자 mode 배지)
    logged_out = Signal()  # 관리자 → 작업자 (12/15: 켜 둔 기능은 유지, 편집 화면만 닫음)

    def __init__(self, file: PasswordFile, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.file = file
        self.open_key: str | None = None
        # 시험에서 창 없이 답을 넣으려고 바꿔 끼움: (제목, 새 비밀번호인지) → 입력한 비밀번호(취소면 None)
        self.ask_text = self._ask_dialog
        self.parent_widget: QWidget | None = None
        self.role = OPERATOR
        self._clock = QTimer(self)  # 1초마다 (화면 갱신용. 12/15 자동 로그아웃 없앰)
        self._clock.setInterval(1000)
        self._clock.start()

    # ── 로그인 ──
    @property
    def admin(self) -> bool:
        return self.role == ADMIN

    def login_admin(self, title: str = "관리자 로그인") -> bool:
        """관리자 비밀번호를 묻고 맞으면 관리자. 처음 쓰는 PC면 비밀번호를 정한다."""
        if not self._check_password(title):
            log.info("[조작] 관리자 로그인 취소·실패 · %s", title)
            return False
        self._become_admin(title)
        return True

    def login_with(self, typed: str) -> str:
        """로그인 창 안에서 바로 입력한 비밀번호로 관리자 로그인. 성공이면 "", 아니면 오류 문구."""
        try:
            ok = self.file.check(typed)
        except DomainError as e:
            return e.message
        if not ok:
            log.info("[조작] 관리자 로그인 실패 · 비밀번호 틀림")
            return "비밀번호가 맞지 않습니다."
        self._become_admin("관리자 로그인")
        return ""

    def _become_admin(self, title: str) -> None:
        log.info("[조작] 관리자 로그인 · %s", title)
        self.role = ADMIN
        self.changed.emit()

    def logout(self) -> None:
        if self.role == OPERATOR:
            return
        log.info("[조작] 작업자로 전환 (로그아웃)")
        self.role = OPERATOR
        self.close()
        self.logged_out.emit()
        self.changed.emit()

    def is_open(self, key: str) -> bool:
        return self.open_key == key

    def ask(self, key: str, title: str) -> bool:
        """비밀번호를 묻고 맞으면 key를 푼다 (실행은 하지 않음, 한 번 더 눌러야 실행). 풀었으면 True.
        12/14 사용자: 30초 제한 없앰 → 실행하거나 화면을 떠나거나 로그아웃할 때까지 풀린 채.
        작업자면 먼저 관리자 로그인 (그 비밀번호 입력이 이번 잠금 풀기를 겸함)."""
        if not self.admin:
            if not self.login_admin(f"관리자 로그인 — {title}"):
                return False
        elif not self._check_password(title):
            return False
        log.info("[조작] 잠금 해제 · %s", title)
        self.open_key = key
        self.changed.emit()
        return True

    def _check_password(self, title: str) -> bool:
        if not self.file.exists:
            first = self.ask_text(title, True)
            if first is None:
                return False
            try:
                self.file.set(first)
            except DomainError as e:
                self._show_error(e.message)
                return False
        else:
            typed = self.ask_text(title, False)
            if typed is None:
                return False
            try:
                ok = self.file.check(typed)
            except DomainError as e:
                self._show_error(e.message)
                return False
            if not ok:
                self._show_error("비밀번호가 맞지 않습니다.")
                return False
        return True

    def close(self) -> None:
        """실행했거나 화면을 떠남: 다시 잠금."""
        if self.open_key is None:
            return
        self.open_key = None
        self.changed.emit()

    def _ask_dialog(self, title: str, new: bool) -> str | None:
        while True:
            dialog = PasswordDialog(self.parent_widget, title, new)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            text = dialog.edit.text()
            if dialog.again is not None and dialog.again.text() != text:
                self._show_error("비밀번호가 서로 다릅니다.")
                continue
            return text

    def _show_error(self, text: str) -> None:

        popup.notice(self.parent_widget, "비밀번호", text, "error")


class LockButton(QPushButton):
    """비밀번호 두 단계 버튼: 처음 누르면 비밀번호 → 맞으면 이 버튼만 풀림(노랑) → 한 번 더 눌러야 실행."""

    triggered = Signal()

    def __init__(
        self,
        text: str,
        guard: Guard,
        key: str,
        title: str = "",
        parent: QWidget | None = None,
        admin_ok: bool = False,
    ) -> None:
        super().__init__(parent)
        self.base, self.guard, self.key, self.title = text, guard, key, title or text
        self.free = False  # True면 비밀번호 없이 바로 실행 (예: 시험을 끄고 현장으로 돌아가기)
        # True면 관리자 로그인 중에는 바로 실행 (12/14 사용자: 생산에 바로 영향 없는 설정까지 매번 묻지 않음)
        self.admin_ok = admin_ok
        self.role = ""  # 잠겨 있지 않을 때 스타일 이름 (예: "primary" = 파란 버튼, 12/15 시안)
        self.clicked.connect(self._click)
        guard.changed.connect(self._show)
        self._show()

    def set_base(self, text: str) -> None:
        self.base = text
        self._show()

    def set_role(self, role: str) -> None:
        self.role = role
        self._show()

    def set_free(self, free: bool) -> None:
        self.free = free
        self._show()

    def _direct(self) -> bool:
        return self.free or (self.admin_ok and self.guard.admin)

    def _click(self) -> None:
        if self._direct():
            self.triggered.emit()
            return
        if self.guard.is_open(self.key):
            self.guard.close()
            self.triggered.emit()
            return
        self.guard.ask(self.key, self.title)

    def _show(self) -> None:
        if self._direct():
            self.setText(self.base)
            self.setObjectName(self.role)
        elif self.guard.is_open(self.key):
            self.setText(f"🔓 {self.base} · 눌러서 실행")
            self.setObjectName("warn")
        else:
            self.setText(f"🔒 {self.base}")
            self.setObjectName(self.role)
        self.style().unpolish(self)
        self.style().polish(self)


class RoleButton(QAbstractButton):
    """로그인 칸 (12/14 사용자: 색 채운 큰 버튼이 유치해 보임) — 선 아이콘 · 제목 · 설명 · ›, 테두리만."""

    def __init__(self, role: str, title: str, note: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.role, self.title, self.note = role, title, note
        self.selected = False  # 로그인 창에서 관리자 비밀번호 칸이 열려 있음
        self.setFixedHeight(68)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = self.underMouse() or self.hasFocus() or self.selected
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(theme.TEAL if hot else theme.LINE), 1.2))
        p.setBrush(QColor(theme.PANEL_2 if hot else theme.PANEL))
        p.drawRoundedRect(box, 8, 8)
        # 아이콘 (선)
        c = QPointF(36, box.center().y())
        line = QColor(theme.TEAL)
        p.setPen(QPen(line, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, 18, 18)
        if self.role == "operator":  # 사람: 머리 + 어깨
            p.drawEllipse(QPointF(c.x(), c.y() - 4), 4.5, 4.5)
            p.drawArc(QRectF(c.x() - 9, c.y() + 2, 18, 14), 0, 180 * 16)
        else:  # 방패 + 열쇠 구멍
            shield = QPainterPath()
            shield.moveTo(c.x(), c.y() - 10)
            shield.lineTo(c.x() + 8, c.y() - 6.5)
            shield.lineTo(c.x() + 8, c.y() + 0.5)
            shield.quadTo(c.x() + 7, c.y() + 7, c.x(), c.y() + 10.5)
            shield.quadTo(c.x() - 7, c.y() + 7, c.x() - 8, c.y() + 0.5)
            shield.lineTo(c.x() - 8, c.y() - 6.5)
            shield.closeSubpath()
            p.drawPath(shield)
            p.setBrush(line)
            p.drawEllipse(QPointF(c.x(), c.y() - 1), 2.2, 2.2)
            p.drawLine(QPointF(c.x(), c.y()), QPointF(c.x(), c.y() + 4.5))
        # 글자
        x = 70
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.font(15, bold=True))
        p.drawText(QRectF(x, box.top() + 13, box.width() - x - 40, 22), Qt.AlignmentFlag.AlignLeft, self.title)
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font(12))
        p.drawText(QRectF(x, box.top() + 37, box.width() - x - 40, 18), Qt.AlignmentFlag.AlignLeft, self.note)
        # ›
        p.setPen(QPen(QColor(theme.TEAL if hot else theme.FAINT), 1.8))
        r = box.right() - 22
        y = box.center().y()
        p.drawLine(QPointF(r - 4, y - 6), QPointF(r + 2, y))
        p.drawLine(QPointF(r + 2, y), QPointF(r - 4, y + 6))
        p.end()


class LoginDialog(Popup):
    """프로그램을 켤 때: 작업자(비밀번호 없음) 또는 관리자(비밀번호). 창을 닫으면 작업자."""

    def __init__(self, guard: Guard, parent: QWidget | None = None) -> None:
        super().__init__(parent, "로그인", "", "logo", 440)
        self.guard = guard
        self.head.hide()
        self.layout_.setSpacing(14)
        pick = QLabel("사용자 선택")
        pick.setStyleSheet(f"color: {theme.MUTED}; font-size: 12px; font-weight: bold; letter-spacing: 1px;")
        self.body.addWidget(pick)
        operator = RoleButton("operator", "작업자", "운전 모니터링 · 이력 조회")
        operator.clicked.connect(self.accept)
        admin = RoleButton("admin", "관리자", "검사 설정 · 장치 · 시스템 설정 · 비밀번호 필요")
        admin.clicked.connect(self._admin)
        self.admin_role = admin
        self.body.addWidget(operator)
        self.body.addWidget(admin)
        # 관리자 비밀번호는 이 창 안에서 바로 입력 (12/14 사용자: 관리자를 골라도 비밀번호 창이 안 뜨고
        # 메인 화면으로 넘어감 — 창 위에 창을 또 띄우지 않음)
        self.admin_box = QWidget()
        self.admin_box.setObjectName("adminbox")
        self.admin_box.setStyleSheet("QWidget#adminbox { background: transparent; }")
        box = QVBoxLayout(self.admin_box)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(8)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText("관리자 비밀번호")
        self.password.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.password.setMinimumHeight(42)
        self.password.returnPressed.connect(self._login)
        box.addWidget(self.password)
        self.error = QLabel("")
        self.error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error.setStyleSheet(f"color: {theme.NG}; background: transparent;")
        self.error.hide()
        box.addWidget(self.error)
        row = QHBoxLayout()
        row.setSpacing(10)
        back = QPushButton("취소")
        back.setMinimumHeight(40)
        back.clicked.connect(self._back)
        go = QPushButton("로그인")
        go.setObjectName("primary")
        go.setMinimumHeight(40)
        go.clicked.connect(self._login)
        for button in (back, go):  # Enter가 '취소'를 누르지 않게 (Enter는 비밀번호 칸이 받음)
            button.setAutoDefault(False)
            button.setDefault(False)
        row.addWidget(back, 1)
        row.addWidget(go, 1)
        box.addLayout(row)
        self.admin_box.hide()
        self.body.addWidget(self.admin_box)

    def _admin(self) -> None:
        if not self.guard.file.exists:  # 처음 쓰는 PC: 비밀번호 정하기 창
            if self.guard.login_admin():
                self.accept()
            return
        self.admin_box.show()
        self.admin_role.selected = True
        self.admin_role.update()
        self.error.hide()
        self.password.clear()
        self.activateWindow()
        self.password.setFocus(Qt.FocusReason.OtherFocusReason)

    def _back(self) -> None:
        self.admin_box.hide()
        self.admin_role.selected = False
        self.admin_role.update()

    def _login(self) -> None:
        problem = self.guard.login_with(self.password.text())
        if problem:
            self.error.setText(problem)
            self.error.show()
            self.password.selectAll()
            self.password.setFocus()
            return
        self.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Esc로 창이 닫혀 작업자로 넘어가지 않게: 비밀번호 칸이 열려 있으면 칸만 닫음."""
        if event.key() == Qt.Key.Key_Escape and self.admin_box.isVisible():
            self._back()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return  # Enter는 비밀번호 칸에서만 (창 기본 버튼이 눌려 작업자로 넘어가거나 칸이 닫히지 않게)
        super().keyPressEvent(event)
