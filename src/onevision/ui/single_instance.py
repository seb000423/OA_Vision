"""한 PC에 ONE VISION 하나만 (11/27 사용자 지시: 모르고 다시 실행하면 창이 또 뜸).

두 개가 동시에 돌면 카메라·PLC 연결과 결과 기록을 서로 빼앗아 검사가 꼬인다. 그래서 켤 때 이름 붙은 통로
(QLocalServer, Windows에서는 이름 있는 파이프)로 이미 켜진 프로그램을 찾는다.
- 이미 켜져 있으면: 그 프로그램에 '앞으로' 신호를 보내고 새 창 없이 끝난다 (실행 기록도 건드리지 않음).
- 처음 켠 것이면: 통로를 열어 두고, 신호가 오면 창을 펼쳐 맨 앞으로 가져온다.
통로는 프로그램이 꺼지면(비정상 종료 포함) 운영체제가 닫으므로 다음 실행을 막지 않는다.
"""

import getpass

from PySide6.QtCore import QObject, Qt
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QWidget

SERVER_NAME = "ONE_VISION_OA1_single_instance"  # 새 프로그램 (v16과 이름을 달리 함: 켜면 v16 창이 뜨지 않게)
WAIT_MS = 500  # 켜진 프로그램을 찾거나 신호를 보낼 때 기다리는 시간
SHOW = b"show"


def server_name() -> str:
    """Windows 사용자마다 따로 (같은 사용자가 두 번 켜는 것만 막음)."""
    try:
        user = getpass.getuser()
    except OSError:
        user = ""
    return f"{SERVER_NAME}_{user}" if user else SERVER_NAME


def wake_running(name: str | None = None) -> bool:
    """이미 켜진 프로그램이 있으면 '앞으로' 신호를 보내고 True. 없으면 False."""
    socket = QLocalSocket()
    socket.connectToServer(name or server_name())
    if not socket.waitForConnected(WAIT_MS):
        return False
    socket.write(SHOW)
    socket.waitForBytesWritten(WAIT_MS)
    socket.disconnectFromServer()
    return True


class SingleInstance(QObject):
    """처음 켠 프로그램이 여는 통로. 다른 실행이 신호를 보내면 window를 앞으로 가져온다.

    통로는 창을 만들기 전에 바로 연다 (창 만드는 몇 초 사이에 다시 켜도 막히게). 창은 다 만든 뒤 window에 넣는다."""

    def __init__(self, name: str | None = None) -> None:
        super().__init__()
        self.window: QWidget | None = None
        self.woken = 0  # 받은 '앞으로' 신호 수 (시험·기록용)
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._accept)
        key = name or server_name()
        if not self.server.listen(key):  # 앞서 비정상으로 꺼져 남은 이름이면 지우고 한 번 더
            QLocalServer.removeServer(key)
            self.server.listen(key)

    @property
    def listening(self) -> bool:
        return self.server.isListening()

    def _accept(self) -> None:
        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            if socket.bytesAvailable():  # 연결을 받기 전에 이미 온 신호도 읽음
                self._read(socket)

    def _read(self, socket: QLocalSocket) -> None:
        if bytes(socket.readAll().data()).startswith(SHOW):
            self.woken += 1
            self.bring_to_front()

    def bring_to_front(self) -> None:
        """최소화돼 있으면 펼치고 맨 앞으로."""
        window = self.window
        if window is None:
            return
        if window.isMinimized():
            window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()
