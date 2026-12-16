"""가짜 PLC: XGT 전용 프로토콜 서버 (IO-005 모의 시험, QA-006). 실제 PLC 없이 연결·트리거·결과 주고받기를 시험한다.

- 같은 PC에서 TCP로 기다린다 (기본 127.0.0.1:2004). 개별 읽기·쓰기(비트·바이트·워드·더블·롱)만 답한다.
- 메모리: 장치 글자(M·D·P …)마다 64KB 바이트 배열. 비트 n = 바이트 n//8의 n%8번 비트, 워드 n = 바이트 2n~2n+1
  (낮은 바이트 먼저). XGK에서 M172 워드 12번 비트 = %MX2764 (매뉴얼 7.1.1 주의)와 같은 배치.
- 못 알아듣는 요청은 오류 응답(오류 상태 0xFFFF, 오류 코드 0x0021 — 코드 값은 매뉴얼 예시를 따온 것, 뜻은 정하지 않음).
- 화면·시험은 get/set으로 PLC 쪽 값을 바꾸고 본다 (예: 트리거 켜기).

실제 PLC 동작(응답 시간·오류 코드·연결 수 제한)을 흉내 내지 않는다. 실물 확인은 따로 해야 함.
"""

import socket
import struct
import threading

from onevision.devices.xgt import (
    COMPANY_ID,
    CPU_XGK,
    FROM_PLC,
    HEADER_SIZE,
    READ_REQUEST,
    READ_RESPONSE,
    VALUE_BYTES,
    WRITE_REQUEST,
    WRITE_RESPONSE,
    DataType,
    PlcError,
    Variable,
    checksum,
    parse_variable,
    recv_frame,
)

AREA_BYTES = 65536
NAK_CODE = 0x0021


class XgtSimulator:
    def __init__(self, host: str = "127.0.0.1", port: int = 2004) -> None:
        self.host = host
        self._requested_port = port
        self.port = port
        self._memory: dict[str, bytearray] = {}
        self._lock = threading.Lock()
        self._server: socket.socket | None = None
        self._clients: list[socket.socket] = []
        self._stop = threading.Event()
        self.requests = 0  # 받은 요청 수 (시험·화면 표시용)

    # ── PLC 메모리 ──
    def get(self, name: str) -> int:
        v = parse_variable(name)
        with self._lock:
            return self._read(v)

    def set(self, name: str, value: int) -> None:
        v = parse_variable(name)
        with self._lock:
            self._write(v, value)

    def _area(self, device: str) -> bytearray:
        return self._memory.setdefault(device, bytearray(AREA_BYTES))

    def _check(self, v: Variable) -> None:
        size = 1 if v.data_type is DataType.BIT else VALUE_BYTES[v.data_type]
        last = v.index // 8 if v.data_type is DataType.BIT else v.index * size + size - 1
        if last >= AREA_BYTES:
            raise ValueError(f"{v.name}: 가짜 PLC 메모리 밖")

    def _read(self, v: Variable) -> int:
        self._check(v)
        area = self._area(v.device)
        if v.data_type is DataType.BIT:
            return (area[v.index // 8] >> (v.index % 8)) & 1
        size = VALUE_BYTES[v.data_type]
        return int.from_bytes(area[v.index * size : v.index * size + size], "little")

    def _write(self, v: Variable, value: int) -> None:
        self._check(v)
        area = self._area(v.device)
        if v.data_type is DataType.BIT:
            mask = 1 << (v.index % 8)
            area[v.index // 8] = (area[v.index // 8] | mask) if value else (area[v.index // 8] & ~mask)
            return
        size = VALUE_BYTES[v.data_type]
        area[v.index * size : v.index * size + size] = int(value).to_bytes(size, "little")

    # ── 서버 ──
    def start(self) -> None:
        """기다리기 시작. port=0이면 빈 포트를 골라 self.port에 넣는다 (시험용)."""
        if self._server is not None:
            return
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind((self.host, self._requested_port))
        except OSError:
            server.close()
            raise
        server.listen(4)
        server.settimeout(0.2)
        self.port = server.getsockname()[1]
        self._requested_port = self.port  # 껐다 켜도 같은 포트 (실제 PLC처럼)
        self._server = server
        self._stop.clear()
        threading.Thread(target=self._accept_loop, name="xgt-sim", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        if self._server is not None:
            self._server.close()
            self._server = None
        for c in list(self._clients):
            try:
                c.close()
            except OSError:
                pass
        self._clients.clear()

    @property
    def running(self) -> bool:
        return self._server is not None

    def _accept_loop(self) -> None:
        server = self._server
        while not self._stop.is_set() and server is not None:
            try:
                conn, _ = server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            conn.settimeout(None)
            self._clients.append(conn)
            threading.Thread(target=self._serve, args=(conn,), name="xgt-sim-client", daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        try:
            while not self._stop.is_set():
                try:
                    request = recv_frame(conn)
                except PlcError, OSError:
                    return
                conn.sendall(self.answer(request))
        finally:
            if conn in self._clients:
                self._clients.remove(conn)
            conn.close()

    def answer(self, request: bytes) -> bytes:
        """요청 프레임 하나에 대한 응답 프레임."""
        self.requests += 1
        invoke = struct.unpack_from("<H", request, 14)[0] if len(request) >= 16 else 0
        command = struct.unpack_from("<H", request, HEADER_SIZE)[0] if len(request) >= HEADER_SIZE + 2 else 0
        reply_command = READ_RESPONSE if command == READ_REQUEST else WRITE_RESPONSE
        try:
            if request[:8] != COMPANY_ID[:8] or command not in (READ_REQUEST, WRITE_REQUEST):
                raise ValueError("모르는 요청")
            data_type, _, blocks = struct.unpack_from("<HHH", request, HEADER_SIZE + 2)
            at = HEADER_SIZE + 8
            names: list[Variable] = []
            for _ in range(blocks):
                (n,) = struct.unpack_from("<H", request, at)
                names.append(parse_variable(request[at + 2 : at + 2 + n].decode("ascii")))
                at += 2 + n
            if any(v.data_type != data_type for v in names):
                raise ValueError("자료형이 주소와 다름")
            with self._lock:
                if command == READ_REQUEST:
                    body = struct.pack("<HHHHH", reply_command, data_type, 0, 0, blocks)
                    for v in names:
                        size = VALUE_BYTES[v.data_type]
                        body += struct.pack("<H", size) + self._read(v).to_bytes(size, "little")
                else:
                    for v in names:
                        (size,) = struct.unpack_from("<H", request, at)
                        self._write(v, int.from_bytes(request[at + 2 : at + 2 + size], "little"))
                        at += 2 + size
                    body = struct.pack("<HHHHH", reply_command, data_type, 0, 0, blocks)
        except ValueError, PlcError, struct.error, UnicodeDecodeError:
            body = struct.pack("<HHHHH", reply_command, 0, 0, 0xFFFF, NAK_CODE)
        head = COMPANY_ID + struct.pack("<HBBHHB", 0, CPU_XGK, FROM_PLC, invoke, len(body), 0)
        return head + bytes([checksum(head)]) + body
