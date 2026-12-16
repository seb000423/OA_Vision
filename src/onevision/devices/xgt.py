"""LS PLC XGT 전용 프로토콜 (이더넷 TCP) 클라이언트 (IO-001·003, 11/16 대표님: LS PLC·이더넷 소켓·XGT 전용 프로토콜).

근거: LS ELECTRIC XGL-EFMTB 사용설명서 V3.62(2025.05) 7장 '서버 서비스' 7.1 XGT 전용 프로토콜,
XBL-EMTA 사용설명서 5.2(포트·머리말·읽기 예시 프레임). 바이트 순서는 모두 낮은 바이트 먼저(리틀 엔디언).

프레임 = 머리말 20바이트 + 명령부.
- 머리말: 회사 ID "LSIS-XGT"+00 00(10) · PLC 정보(2, 요청은 0) · CPU 정보(1, CPU 종류별: XGK 0xA0·XGB(MK) 0xB0 등) ·
  방향(1, 요청 0x33 / 응답 0x11) · 순번(2, 응답에 그대로 돌아옴) · 길이(2, 명령부 바이트 수) · 이더넷 모듈 위치(1) ·
  검사 합계(1, 앞 19바이트 합의 아래 바이트). 매뉴얼 예시 두 프레임(검사 합계 0x3C·0x3F)과 같게 나오는 것을 확인.
- 명령: 읽기 요청 0x0054 / 응답 0x0055, 쓰기 요청 0x0058 / 응답 0x0059.
- 자료형: 비트 0x0000, 바이트 1, 워드 2, 더블 워드 3, 롱 워드 4, 연속(바이트) 0x0014.
- 개별 읽기 요청: 명령·자료형·예약(0)·블록 수(최대 16)·[이름 길이·이름] × 블록.
  응답(정상): 명령·자료형·예약·오류 상태(0)·블록 수·[자료 크기·자료] × 블록.
- 개별 쓰기 요청: 명령·자료형·예약·블록 수·[이름 길이·이름] × 블록 · [자료 크기·자료] × 블록
  (매뉴얼 7.1.2 (3) 표 순서: 이름을 다 적은 뒤 자료). 응답(정상): …·오류 상태(0)·블록 수.
- 오류 응답(NAK): 오류 상태가 0이 아니고(0xFFFF 등) 그 뒤 2바이트가 오류 코드.
- 변수 이름: '%' + 장치(P·M·L·K·F·D 등) + 크기(X·B·W·D·L) + 번호, 16자 이내. 비트 주소는 장치의 비트 번호
  (예: M172 워드의 12번 비트 = %MX2764 = 172×16+12, 매뉴얼 주의 (5)). 비트 값은 1바이트(0x00/0x01).
- 포트: TCP 2004 (UDP 2005는 쓰지 않음).

실제 PLC에 붙여 확인한 것은 아직 없음 (11/16 기준: 같은 형식으로 답하는 가짜 PLC로만 시험).
"""

import re
import socket
import struct
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum

from onevision.domain.errors import DomainError, ErrorCode

DEFAULT_PORT = 2004
COMPANY_ID = b"LSIS-XGT\x00\x00"
HEADER_SIZE = 20
TO_PLC = 0x33
FROM_PLC = 0x11
READ_REQUEST, READ_RESPONSE = 0x0054, 0x0055
WRITE_REQUEST, WRITE_RESPONSE = 0x0058, 0x0059
MAX_BLOCKS = 16
MAX_NAME = 16
_NAME = re.compile(r"^%[A-Z][XBWDL][0-9]+$")


class DataType(IntEnum):
    BIT = 0x0000
    BYTE = 0x0001
    WORD = 0x0002
    DWORD = 0x0003
    LWORD = 0x0004
    CONTINUOUS = 0x0014


FrameLog = Callable[[str, bytes], None]  # (방향 '보냄'/'받음', 원문)
_SIZE_LETTER = {"X": DataType.BIT, "B": DataType.BYTE, "W": DataType.WORD, "D": DataType.DWORD, "L": DataType.LWORD}
VALUE_BYTES = {DataType.BIT: 1, DataType.BYTE: 1, DataType.WORD: 2, DataType.DWORD: 4, DataType.LWORD: 8}


class PlcError(DomainError):
    """PLC와 주고받기 실패. code: DEVICE_ERROR(연결·응답 형식·PLC 오류 응답) · TIMEOUT · INVALID_CONFIG(주소)."""

    def __init__(self, code: ErrorCode, message: str, plc_code: int | None = None) -> None:
        super().__init__(code, message)
        self.plc_code = plc_code  # PLC가 보낸 오류 코드 (NAK일 때)


@dataclass(frozen=True)
class Variable:
    """'%MX100' 같은 직접 변수. device = 장치 글자(M), data_type = 크기 글자로 정한 자료형, index = 번호."""

    name: str
    device: str
    data_type: DataType
    index: int


def parse_variable(name: str) -> Variable:
    text = name.strip().upper()
    if len(text) > MAX_NAME or not _NAME.match(text):
        raise PlcError(ErrorCode.INVALID_CONFIG, f"PLC 주소 형식이 다름: {name!r} (예: %MX100, %MW10, %DW200)")
    return Variable(text, text[1], _SIZE_LETTER[text[2]], int(text[3:]))


def checksum(head: bytes) -> int:
    return sum(head[:19]) & 0xFF


CPU_XGK = 0xA0
# 머리말 CPU 정보 (XBL-EMTA 매뉴얼 머리말 표). 과장님 PLC XBM-DN32H2 = XGB MK형 → 0xB0.
# 실제 PLC가 이 값을 따지는지는 실물 시험 전이라 모름 (매뉴얼 예시 프레임은 0xA0)
CPU_INFO = {"XGK": CPU_XGK, "XGI": 0xA4, "XGR": 0xA8, "XGB(MK)": 0xB0, "XGB(IEC)": 0xB4}


def header(invoke_id: int, body_length: int, source: int = TO_PLC, plc_info: int = 0, cpu_info: int = CPU_XGK) -> bytes:
    head = COMPANY_ID + struct.pack("<HBBHHB", plc_info, cpu_info, source, invoke_id & 0xFFFF, body_length, 0)
    return head + bytes([checksum(head)])


def read_request(invoke_id: int, names: Sequence[str], cpu_info: int = CPU_XGK) -> bytes:
    """개별 읽기 요청 (같은 자료형만, 최대 16개)."""
    variables = _same_type(names)
    body = struct.pack("<HHHH", READ_REQUEST, variables[0].data_type, 0, len(variables))
    for v in variables:
        body += struct.pack("<H", len(v.name)) + v.name.encode("ascii")
    return header(invoke_id, len(body), cpu_info=cpu_info) + body


def write_request(invoke_id: int, values: Mapping[str, int], cpu_info: int = CPU_XGK) -> bytes:
    """개별 쓰기 요청 (같은 자료형만, 최대 16개). 비트는 0/1."""
    variables = _same_type(list(values))
    size = VALUE_BYTES[variables[0].data_type]
    body = struct.pack("<HHHH", WRITE_REQUEST, variables[0].data_type, 0, len(variables))
    for v in variables:
        body += struct.pack("<H", len(v.name)) + v.name.encode("ascii")
    for v, value in zip(variables, values.values(), strict=True):
        if v.data_type is DataType.BIT and value not in (0, 1):
            raise PlcError(ErrorCode.INVALID_VALUE, f"{v.name}: 비트 값은 0 또는 1 (받은 값 {value})")
        if not 0 <= value < 1 << (8 * size):
            raise PlcError(ErrorCode.INVALID_VALUE, f"{v.name}: {size}바이트에 안 들어가는 값 {value}")
        body += struct.pack("<H", size) + value.to_bytes(size, "little")
    return header(invoke_id, len(body), cpu_info=cpu_info) + body


def _same_type(names: Sequence[str]) -> list[Variable]:
    if not 1 <= len(names) <= MAX_BLOCKS:
        raise PlcError(ErrorCode.INVALID_VALUE, f"한 번에 1~{MAX_BLOCKS}개만 (받은 개수 {len(names)})")
    variables = [parse_variable(n) for n in names]
    kinds = {v.data_type for v in variables}
    if len(kinds) != 1:
        raise PlcError(ErrorCode.INVALID_VALUE, f"한 번에 같은 크기 주소만 (매뉴얼 7.1.2 주의): {list(names)}")
    return variables


def parse_response(frame: bytes, command: int, invoke_id: int) -> bytes:
    """응답 프레임을 확인하고 '오류 상태' 뒤 바이트(블록 수부터)를 돌려준다. NAK면 PlcError(오류 코드 포함)."""
    if len(frame) < HEADER_SIZE + 10 or frame[:8] != COMPANY_ID[:8]:
        raise PlcError(ErrorCode.DEVICE_ERROR, f"PLC 응답 형식이 다름 ({len(frame)}바이트)")
    source, got_id, length = frame[13], *struct.unpack_from("<HH", frame, 14)
    if source != FROM_PLC or got_id != invoke_id & 0xFFFF or length != len(frame) - HEADER_SIZE:
        raise PlcError(
            ErrorCode.DEVICE_ERROR,
            f"PLC 응답 머리말이 다름 (방향 {source:#x}, 순번 {got_id}≠{invoke_id}, 길이 {length})",
        )
    got_command, _, _, status = struct.unpack_from("<HHHH", frame, HEADER_SIZE)
    if got_command != command:
        raise PlcError(ErrorCode.DEVICE_ERROR, f"PLC 응답 명령이 다름 ({got_command:#06x}, 기대 {command:#06x})")
    rest = frame[HEADER_SIZE + 8 :]
    if status != 0:
        code = struct.unpack_from("<H", rest)[0] if len(rest) >= 2 else None
        text = f"{code:#06x}" if code is not None else "없음"
        raise PlcError(ErrorCode.DEVICE_ERROR, f"PLC 오류 응답 (오류 상태 {status:#06x}, 오류 코드 {text})", code)
    return rest


def parse_read(rest: bytes, count: int) -> list[int]:
    (blocks,) = struct.unpack_from("<H", rest)
    if blocks != count:
        raise PlcError(ErrorCode.DEVICE_ERROR, f"PLC가 읽은 개수 {blocks} ≠ 요청 {count}")
    values, at = [], 2
    for _ in range(count):
        (size,) = struct.unpack_from("<H", rest, at)
        at += 2
        if at + size > len(rest):
            raise PlcError(ErrorCode.DEVICE_ERROR, "PLC 읽기 응답이 잘림")
        values.append(int.from_bytes(rest[at : at + size], "little"))
        at += size
    return values


def recv_frame(sock: socket.socket) -> bytes:
    """머리말을 받고 길이만큼 명령부를 더 받는다 (TCP는 한 번에 다 안 올 수 있음)."""
    head = _recv_exact(sock, HEADER_SIZE)
    (length,) = struct.unpack_from("<H", head, 16)
    return head + _recv_exact(sock, length)


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise PlcError(ErrorCode.DEVICE_ERROR, "PLC가 연결을 끊음")
        data += chunk
    return data


class XgtClient:
    """XGT 전용 프로토콜 TCP 클라이언트. 요청 하나 보내고 응답 하나 받기 (여러 스레드에서 불러도 차례로).

    on_frame(방향 '보냄'/'받음', 바이트)는 송수신 원문 기록용 (IO-005). 연결이 끊기면 닫은 상태로 두고 PlcError를 낸다.
    """

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        timeout_s: float = 1.0,
        on_frame: FrameLog | None = None,
        cpu_info: int = CPU_XGK,
    ) -> None:
        self.host, self.port, self.timeout_s = host, port, timeout_s
        self.cpu_info = cpu_info
        self._sock: socket.socket | None = None
        self._invoke = 0
        self._lock = threading.Lock()
        self._on_frame = on_frame

    @property
    def connected(self) -> bool:
        return self._sock is not None

    def connect(self) -> None:
        with self._lock:
            self._close()
            try:
                self._sock = socket.create_connection((self.host, self.port), self.timeout_s)
            except TimeoutError as e:
                raise PlcError(ErrorCode.TIMEOUT, f"PLC {self.host}:{self.port} 연결 시간 초과") from e
            except OSError as e:
                raise PlcError(ErrorCode.DEVICE_ERROR, f"PLC {self.host}:{self.port} 연결 실패 ({e})") from e
            self._sock.settimeout(self.timeout_s)

    def close(self) -> None:
        with self._lock:
            self._close()

    def _close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def read(self, names: Sequence[str]) -> list[int]:
        """같은 크기 주소 여러 개 읽기 (비트는 0/1)."""
        invoke, request = self._next(lambda i: read_request(i, names, self.cpu_info))
        return parse_read(parse_response(self._exchange(request), READ_RESPONSE, invoke), len(names))

    def write(self, values: Mapping[str, int]) -> None:
        invoke, request = self._next(lambda i: write_request(i, values, self.cpu_info))
        rest = parse_response(self._exchange(request), WRITE_RESPONSE, invoke)
        (blocks,) = struct.unpack_from("<H", rest) if len(rest) >= 2 else (-1,)
        if blocks != len(values):
            raise PlcError(ErrorCode.DEVICE_ERROR, f"PLC가 쓴 개수 {blocks} ≠ 요청 {len(values)}")

    def _next(self, build: Callable[[int], bytes]) -> tuple[int, bytes]:
        with self._lock:
            self._invoke = (self._invoke + 1) & 0xFFFF
            invoke = self._invoke
        return invoke, build(invoke)

    def _exchange(self, request: bytes) -> bytes:
        with self._lock:
            if self._sock is None:
                raise PlcError(ErrorCode.DEVICE_ERROR, "PLC에 연결 안 됨")
            try:
                self._log("보냄", request)
                self._sock.sendall(request)
                response = recv_frame(self._sock)
                self._log("받음", response)
                return response
            except TimeoutError as e:
                self._close()
                raise PlcError(ErrorCode.TIMEOUT, f"PLC 응답 시간 초과 ({self.timeout_s}초)") from e
            except PlcError:
                self._close()
                raise
            except OSError as e:
                self._close()
                raise PlcError(ErrorCode.DEVICE_ERROR, f"PLC 통신 실패 ({e})") from e

    def _log(self, direction: str, data: bytes) -> None:
        if self._on_frame is not None:
            self._on_frame(direction, data)
