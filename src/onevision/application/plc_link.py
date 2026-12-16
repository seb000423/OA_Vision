"""PLC 신호 주고받기 (IO-001·002·006, OPS-008. 11/16 대표님: PLC가 트리거 → PC가 OK/NG 회신).

과장님 확정표(11/18 '비전 확정', PLC XBM-DN32H2. IP는 11/25 과장님 답으로 192.168.1.30)대로 **워드 세 개**를 쓴다:
  D6000 검사 시작: PLC가 1 = 비전 검사 시작, PC가 같은 칸에 11 = 검사 중(BUSY)
  D6001 비전 연결 상태: PC가 0.5초마다 0·1을 번갈아 씀. 5초 넘게 그대로면 PLC 알람 (PC가 꺼져도 마지막 값이
        남는 문제 때문)
  D6002 검사 결과: 1 = OK, 2 = NG, 3 = 검사 실패(PLC가 한 번 더 찍음). 검사 시작 때 PC가 0으로 지움
        (과장님 11/18 답: 3·지우기 둘 다 좋음)
순서:
  PLC D6000 = 1 → PC D6002 = 0, D6000 = 11 → 검사 → D6002 = 1·2·3 → PLC가 결과를 읽고 다음에 D6000 = 1
- PC가 D6000에 11을 쓰므로 트리거를 누가 지우나가 풀림. '검사 시작'이 아니던 값에서 '검사 시작'으로 바뀌는 순간만
  검사한다. 붙는 순간 이미 '검사 시작'이던 명령(지난 요청)은 검사하지 않는다 (내 판단: 언제 온 요청인지 모름).
- 검사가 ERROR(입력 없음·실행 실패 등)면 OK로 보내지 않고 검사 실패(3) (개발계획 18장 7번).
- 검사할 수 없을 때(레시피·입력 없음·사진 끝) 온 트리거는 검사 실패(3 = 재촬영 요구, 과장님 11/25: 촬영·검사가
  안 됐을 때만 3). 비전 운전 시작(F5) 여부로는 3을 주지 않는다 (설비가 수동이어도 촬영해야 함). (전 판단: 답이
  없으면 PLC가 계속 기다림).
- 연결이 끊겼다 붙으면 처음부터 (지난 결과를 새 결과처럼 다시 보내지 않음, IO-006).
- 드라이런(PLC 출력 끔, 기본): PLC를 읽기만 하고 PC 값은 화면·기록에만 보임 (개발계획 18장 9번).

Qt를 쓰지 않는다. step()을 정해진 간격으로 부르면 한 바퀴 돈다 (start()는 그 일을 하는 스레드를 띄움).
start()는 연결 상태만 바꾸는 스레드도 따로 띄운다 — 검사하는 동안에도 0.5초마다 바뀐다 (11/24 오래 돌리기에서
같은 스레드일 때 검사 중 최대 1.6초 멈춤 발견 → 검사가 5초 넘으면 PLC가 가짜 '비전 끊김' 알람). 두 스레드가 같은
연결을 쓰지만 XgtClient가 요청 하나씩 잠가 보내므로 섞이지 않는다.
"""

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from enum import StrEnum
from typing import Protocol

from onevision.devices.xgt import CPU_INFO, DataType, PlcError, parse_variable
from onevision.domain.alarm_code import AlarmCode
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.status import Judgment


class PlcIo(Protocol):
    """PLC 읽기·쓰기 (XgtClient가 이 약속을 지킴)."""

    @property
    def connected(self) -> bool: ...

    def connect(self) -> None: ...

    def close(self) -> None: ...

    def read(self, names: Sequence[str]) -> list[int]: ...

    def write(self, values: Mapping[str, int]) -> None: ...


WORD_MAX = 0xFFFF
CLEARED = 0  # 검사 결과를 지운 값 (검사 시작 때, 과장님 11/18 답)


@dataclass(frozen=True)
class PlcCodes:
    """주소(워드)와 코드 값. 기본값은 과장님 확정표(11/18)."""

    command: str = "%DW6000"  # 검사 시작 (PLC 1 ↔ PC 11)
    alive: str = "%DW6001"  # 비전 연결 상태 (PC가 0·1 번갈아)
    result: str = "%DW6002"  # 검사 결과 (PC → PLC)
    # 프로그램 번호 (PLC → PC). 트리거 때 읽어 그 번호의 레시피로 검사 (키엔스 프로그램 전환처럼, 11/25).
    # 비우면 안 읽음 = 운전 화면에서 연 레시피 하나로 검사. 과장님 확인 전
    program: str = ""
    # 오류 코드 (PC → PLC, 12/1 사용자 결정 'E + 3자리'의 숫자: E302 → 302). 검사 실패(3)를 보낼 때 그 이유 번호,
    # OK·NG면 0. 결과 칸보다 먼저 쓴다 (PLC가 결과 3을 볼 때 번호가 이미 있음). 비우면 안 씀. 설비 설정은 D6004 (12/2)
    error_code: str = ""  # 이름: 11/16 표 파일의 codes.error(에러 2, 숫자)와 겹치지 않게
    start: int = 1  # PLC: 비전 검사 시작
    busy: int = 11  # PC: 검사 중
    ok: int = 1
    ng: int = 2
    fail: int = 3  # 검사 실패 → PLC가 한 번 더 찍음

    ADDRESSES = ("command", "alive", "result")
    OPTIONAL_ADDRESSES = ("program", "error_code")  # 비워 둘 수 있는 주소
    STATUS_CODES = ("busy", "ok", "ng", "fail")
    LABELS = {
        # 화면 이름: 과장님 확정표 말 (괄호 영어는 기능명세서 Trigger·Busy·Error)
        "command": "검사 시작 주소 (PLC↔PC)",
        "alive": "비전 연결 상태 (HEARTBEAT) 주소 (PC→PLC)",
        "result": "검사 결과 주소 (PC→PLC)",
        "program": "프로그램 번호 주소 (PLC→PC, 비우면 안 씀)",
        "error_code": "오류 코드 주소 (PC→PLC, 비우면 안 씀)",
        "start": "비전 검사 시작 (TRIGGER)",
        "busy": "검사 중 (BUSY)",
        "ok": "OK",
        "ng": "NG",
        "fail": "재촬영 요구 (ERROR)",  # 과장님 11/25 말
    }

    def check(self) -> None:
        for key in self.ADDRESSES:
            if parse_variable(getattr(self, key)).data_type is not DataType.WORD:
                raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.LABELS[key]}는 워드(%?W…, 예: %DW6000)여야 함")
        keys = [*self.ADDRESSES, *(k for k in self.OPTIONAL_ADDRESSES if getattr(self, k).strip())]
        for key in keys[len(self.ADDRESSES) :]:
            if parse_variable(getattr(self, key)).data_type is not DataType.WORD:
                raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.LABELS[key]}는 워드(%?W…, 예: %DW6003)여야 함")
        names = [getattr(self, key).strip().upper() for key in keys]
        for i, a in enumerate(keys):
            for j in range(i + 1, len(names)):
                if names[i] == names[j]:
                    b = keys[j]
                    raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.LABELS[a]}와 {self.LABELS[b]}가 같음")
        for key in ("start", *self.STATUS_CODES):
            value = getattr(self, key)
            if not 0 <= value <= WORD_MAX:
                raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.LABELS[key]} 코드 {value}가 0~{WORD_MAX} 밖")
        if self.start == self.busy:
            raise DomainError(
                ErrorCode.INVALID_CONFIG, f"검사 시작·검사 중 코드가 둘 다 {self.start} (같은 칸이라 달라야)"
            )
        if self.start == CLEARED:
            raise DomainError(ErrorCode.INVALID_CONFIG, "검사 시작 코드는 0이 아니어야 함")
        results = ("ok", "ng", "fail")
        for i, a in enumerate(results):
            if getattr(self, a) == CLEARED:
                raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.LABELS[a]} 코드는 0이 아니어야 함 (0 = 결과 지움)")
            for b in results[i + 1 :]:
                if getattr(self, a) == getattr(self, b):
                    raise DomainError(
                        ErrorCode.INVALID_CONFIG,
                        f"{self.LABELS[a]}·{self.LABELS[b]} 코드가 둘 다 {getattr(self, a)} (결과 코드는 서로 달라야)",
                    )

    def result_meaning(self, value: int) -> str:
        """검사 결과 값 → 이름 (화면 표시용)."""
        if value == CLEARED:
            return "지움"
        for key in ("ok", "ng", "fail"):
            if getattr(self, key) == value:
                return self.LABELS[key]
        return "?"

    def command_meaning(self, value: int) -> str:
        if value == self.start:
            return self.LABELS["start"]
        if value == self.busy:
            return self.LABELS["busy"]
        return ""


@dataclass(frozen=True)
class PlcSettings:
    host: str = "127.0.0.1"  # 실제 PLC는 192.168.1.30 (11/25 과장님, 전에는 192.168.30.10). 기본은 같은 PC의 가짜 PLC
    port: int = 2004  # XGT 전용 TCP (매뉴얼)
    cpu: str = "XGB(MK)"  # XBM-DN32H2 = XGB MK형 → 머리말 CPU 정보 0xB0 (XBL-EMTA 매뉴얼 표)
    timeout_s: float = 1.0
    poll_ms: int = 50  # 명령 읽는 간격
    alive_ms: int = 500  # 비전 연결 상태를 0·1로 바꾸는 간격 (과장님 표 0.5초, 5초 그대로면 PLC 알람)
    # 드라이런(끔) = PLC에 쓰지 않음. 시험 기본은 끔 (18장 9번). PLC 탭은 '읽기만 (시험용)'을 안 켜면 켬 (11/27)
    write_enabled: bool = False
    codes: PlcCodes = field(default_factory=PlcCodes)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @staticmethod
    def from_dict(data: Mapping[str, object]) -> PlcSettings:
        """저장 파일 값 → 설정. 없는 값은 기본값, 모양이 다르면 INVALID_CONFIG.

        11/16 표로 저장한 파일: 결과 주소는 예전 이름(status)에서 가져오고, 없어진 값(운전 준비·운전 준비 OFF·
        에러 2·clear_command)은 버린다. 11/16 오전 비트 방식 파일(signals·heartbeat_ms)도 그 값은 버림."""
        base = PlcSettings()
        raw = data.get("codes", {})
        if not isinstance(raw, Mapping):
            raise DomainError(ErrorCode.INVALID_CONFIG, "PLC 설정의 codes 형식이 다름")
        if "result" not in raw and "status" in raw:
            raw = {**raw, "result": raw["status"]}
        try:
            values: dict[str, object] = {}
            for f in fields(PlcCodes):
                value = raw.get(f.name, getattr(base.codes, f.name))
                address = f.name in (*PlcCodes.ADDRESSES, *PlcCodes.OPTIONAL_ADDRESSES)
                values[f.name] = str(value) if address else int(str(value))
            codes = PlcCodes(**values)  # type: ignore[arg-type]
            cpu = str(data.get("cpu", base.cpu))
            if cpu not in CPU_INFO:
                raise DomainError(ErrorCode.INVALID_CONFIG, f"CPU 종류 {cpu!r}는 {list(CPU_INFO)} 중 하나여야 함")
            settings = PlcSettings(
                host=str(data.get("host", base.host)),
                port=int(str(data.get("port", base.port))),
                cpu=cpu,
                timeout_s=float(str(data.get("timeout_s", base.timeout_s))),
                poll_ms=int(str(data.get("poll_ms", base.poll_ms))),
                alive_ms=int(str(data.get("alive_ms", base.alive_ms))),
                write_enabled=bool(data.get("write_enabled", base.write_enabled)),
                codes=codes,
            )
        except ValueError as e:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"PLC 설정 값이 다름 ({e})") from e
        codes.check()
        if not 100 <= settings.alive_ms <= 2000:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"연결 상태 간격 {settings.alive_ms} ms가 100~2000 밖")
        return settings


class LinkState(StrEnum):
    DISCONNECTED = "끊김"
    IDLE = "대기"
    INSPECTING = "검사 중"
    HOLDING = "결과 보냄 (다음 트리거 기다림)"


RECONNECT_S = 2.0


class PlcLink:
    def __init__(
        self,
        io: PlcIo,
        settings: PlcSettings,
        inspect: Callable[[], Judgment],
        can_inspect: Callable[[], bool],
        on_event: Callable[[str], None] = lambda _: None,
        clock: Callable[[], float] = time.monotonic,
        on_link: Callable[[str, str], None] = lambda _action, _detail: None,
        on_cycle: Callable[[list[tuple[str, float]], Judgment, int | None], None] | None = None,
        alarm: Callable[[], int] = lambda: 0,
    ) -> None:
        """alarm: 방금 검사의 오류 코드 숫자 (E302 → 302, 검사가 됐으면 0). 검사 실패를 보낼 때 오류 코드 주소에 씀.
        on_event: 화면 기록 칸에 보일 모든 메시지. on_link: 연결이 바뀔 때만 (일, 이유) — 운영 이벤트 기록용.
        끊긴 동안 2초마다 도는 재연결 실패는 on_link로 매번 보내지 않는다 (첫 이유만, 다시 붙으면 걸린 시간·횟수)."""
        settings.codes.check()
        self.io, self.settings = io, settings
        self._inspect, self._can_inspect, self._event, self._clock = inspect, can_inspect, on_event, clock
        self.state = LinkState.DISCONNECTED
        self.command = 0  # 검사 시작 칸의 마지막 값 (읽은 값, 또는 PC가 쓴 11)
        self.result: int | None = None  # PC가 낸 검사 결과 (None = 이번 연결에서 아직 없음). 드라이런도
        self.alive = 0  # PC가 내보내는 연결 상태 값 (0·1)
        self.last_judgment: Judgment | None = None
        self.program: int | None = None  # 이번 트리거 때 읽은 프로그램 번호 (주소가 비었으면 None)
        self.count = 0  # 트리거로 검사한 횟수
        self._armed = False  # 명령이 '검사 시작'이 아닌 것을 한 번 봤음 (붙는 순간의 지난 요청은 검사 안 함)
        self._last_alive = 0.0
        self._last_try = -RECONNECT_S
        self._on_link = on_link
        self._alarm = alarm
        self.error: int | None = None  # PC가 낸 오류 코드 숫자 (None = 아직 없음, 0 = 오류 없음)
        # 검사 한 번의 통신 단계별 시간 (이름, ms)을 결과를 쓴 뒤 넘김 (11/27 단계별 시간 기록, 동작은 그대로)
        self._on_cycle = on_cycle
        self._read_ms = 0.0  # 이번 트리거를 알아챈 '검사 시작 칸 읽기'에 걸린 시간
        self._ever_up = False  # 한 번이라도 붙었는지 ('연결됨'과 '다시 연결됨' 구분)
        self._down_since: float | None = None  # 끊김을 알린 때 (알린 뒤에는 재시도 실패를 다시 알리지 않음)
        self._retries = 0
        self._thread: threading.Thread | None = None
        self._beat_thread: threading.Thread | None = None
        self._beat_lock = threading.Lock()  # 연결 상태 값·바꾼 시각 (두 스레드가 _beat을 부름)
        self._stop = threading.Event()

    # ── 한 바퀴 ──
    def step(self) -> None:
        now = self._clock()
        if not self.io.connected and self.state is not LinkState.DISCONNECTED:
            # 연결 상태 스레드가 쓰다가 끊긴 경우 (XgtClient가 연결을 닫음): 여기서 끊김을 알림
            self._set_state(LinkState.DISCONNECTED, "통신 끊김: 연결 상태 쓰기 실패")
            self._down_since, self._retries = now, 0
            self._on_link("통신 끊김", "연결 상태 쓰기 실패")
        if not self.io.connected:
            if now - self._last_try < RECONNECT_S:
                return
            self._last_try = now
            try:
                self.io.connect()
            except PlcError as e:
                self._set_state(LinkState.DISCONNECTED, f"연결 실패: {e.message}")
                self._retries += 1
                if self._down_since is None:
                    self._down_since = now
                    self._on_link("연결 실패", e.message)
                return
            self.result, self._armed = None, False
            self._set_state(LinkState.IDLE, f"연결됨 {self.settings.host}:{self.settings.port}")
            self._link_up(now)
            self._beat(now, force=True)
        try:
            self._cycle()
        except PlcError as e:
            self.io.close()
            self._set_state(LinkState.DISCONNECTED, f"통신 끊김: {e.message}")
            self._down_since, self._retries = now, 0
            self._on_link("통신 끊김", e.message)

    def _link_up(self, now: float) -> None:
        if self._down_since is None:
            self._on_link("연결됨", "")
        else:
            took = now - self._down_since
            action = "다시 연결됨" if self._ever_up else "연결됨"
            self._on_link(action, f"끊겨 있던 시간 {took:.0f}초, 재시도 {self._retries}회")
        self._ever_up, self._down_since, self._retries = True, None, 0

    def _beat(self, now: float, force: bool = False) -> None:
        """비전 연결 상태: 간격마다 0·1을 바꿔 쓴다 (force = 연결 직후 바로 씀).
        통신 스레드·연결 상태 스레드 둘 다 부름."""
        with self._beat_lock:
            if not force and now - self._last_alive < self.settings.alive_ms / 1000.0:
                return
            self._last_alive = now
            self.alive = 1 - self.alive if not force else 1
            self._write({self.settings.codes.alive: self.alive})

    def _cycle(self) -> None:
        c = self.settings.codes
        self._beat(self._clock())
        asked = time.perf_counter()
        command = self.io.read([c.command])[0]
        self._read_ms = (time.perf_counter() - asked) * 1000.0
        started = command == c.start
        rising = started and self.command != c.start and self._armed
        if not started:
            self._armed = True
        self.command = command
        if rising:
            self._run_inspection()

    def _run_inspection(self) -> None:
        c = self.settings.codes
        steps: list[tuple[str, float]] = [("검사 시작 칸 읽기 (신호 알아챔)", self._read_ms)]
        at = time.perf_counter()

        def lap(name: str) -> None:
            nonlocal at
            now = time.perf_counter()
            steps.append((name, (now - at) * 1000.0))
            at = now

        self.result = CLEARED
        self._write({c.result: CLEARED})  # 지난 결과를 먼저 지움 → PLC가 11을 볼 때 결과 칸은 0
        lap("지난 결과 지우기 쓰기")
        self._write({c.command: c.busy})
        lap("검사 중(11) 쓰기")
        self.command = c.busy
        # 출력 켬: PC가 11을 썼으니 다음 1은 곧바로 새 트리거 (PLC가 읽는 간격보다 빨리 1을 다시 써도 놓치지 않음).
        # 드라이런: PC가 11을 안 써 칸이 1로 남음 → 1이 아닌 값을 읽은 뒤에야 다음 트리거
        self._armed = self.settings.write_enabled
        if not self._can_inspect():
            self._finish(
                Judgment.ERROR,
                "트리거 받음 — 검사할 수 없음(검사 설정·입력 없음) → 검사 실패(재촬영 요구)",
                0.0,
                AlarmCode.CANNOT_INSPECT.number,
            )
            lap("결과 쓰기")
            self._tell_cycle(steps, Judgment.ERROR)
            return
        self.program = self.io.read([c.program])[0] if c.program.strip() else None
        lap("프로그램 번호 읽기")
        note = "" if self.program is None else f" (프로그램 {self.program}번)"
        self._set_state(LinkState.INSPECTING, f"트리거 받음{note} → 검사 중")
        started = self._clock()
        try:
            judgment = self._inspect()
            error = self._alarm_number(judgment)
        except Exception as e:  # noqa: BLE001  검사 중 어떤 실패도 OK로 보내지 않고 '검사 실패'로 알림 (기록 남김)
            judgment, error = Judgment.ERROR, AlarmCode.RUN_FAILED.number
            self._event(f"검사 실패: {e}")
        at = time.perf_counter()  # 검사 시간은 검사 쪽(화면)이 단계별로 따로 적음
        self._finish(judgment, "", (self._clock() - started) * 1000.0, error)
        lap("결과 쓰기")
        self._tell_cycle(steps, judgment)

    def _tell_cycle(self, steps: list[tuple[str, float]], judgment: Judgment) -> None:
        if self._on_cycle is None:
            return
        try:
            self._on_cycle(steps, judgment, self.program)
        except Exception as e:  # noqa: BLE001  시간 기록 실패가 검사·회신을 막지 않게 (화면 기록에만 남김)
            self._event(f"단계별 시간 기록 실패: {e}")

    def _alarm_number(self, judgment: Judgment) -> int:
        """검사가 됐으면(OK·NG) 0, 못 했으면 검사 쪽이 알려 준 번호 (없으면 검사 실행 실패 E309)."""
        if judgment in (Judgment.OK, Judgment.NG):
            return 0
        return self._alarm() or AlarmCode.RUN_FAILED.number

    def _finish(self, judgment: Judgment, note: str, took_ms: float, error: int) -> None:
        c = self.settings.codes
        self.last_judgment = judgment
        self.count += 1
        self.result = {Judgment.OK: c.ok, Judgment.NG: c.ng}.get(judgment, c.fail)
        if c.error_code.strip():  # 결과보다 먼저: PLC가 검사 실패(3)를 볼 때 이유 번호가 이미 있음
            self.error = error
            self._write({c.error_code: error})
        self._write({c.result: self.result})
        if error:
            note = f"{note} · 오류 코드 E{error}" if note else f"오류 코드 E{error}"
        if note:
            self._event(note)
        self._set_state(LinkState.HOLDING, f"결과 {judgment.value} 보냄 (결과 {self.result}, {took_ms:.0f} ms)")

    def _write(self, values: Mapping[str, int]) -> None:
        """드라이런이면 쓰지 않는다 (값은 화면에만)."""
        if self.settings.write_enabled:
            self.io.write(values)

    def _set_state(self, state: LinkState, message: str) -> None:
        self.state = state
        self._event(message)

    # ── 스레드 ──
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="plc-link", daemon=True)
        self._beat_thread = threading.Thread(target=self._beat_loop, name="plc-alive", daemon=True)
        self._thread.start()
        self._beat_thread.start()

    def stop(self) -> None:
        """멈추고 연결을 닫는다. 연결 상태를 더 바꾸지 않으므로 5초 뒤 PLC가 알람 (과장님 표)."""
        self._stop.set()
        for thread in (self._beat_thread, self._thread):
            if thread is not None:
                thread.join(timeout=3.0)
        self._thread = self._beat_thread = None
        if self.io.connected:
            self.io.close()
        self._set_state(LinkState.DISCONNECTED, "멈춤 — 비전 연결 상태를 더 바꾸지 않음 (5초 뒤 PLC 알람)")

    @property
    def running(self) -> bool:
        return self._thread is not None

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.step()
            self._stop.wait(self.settings.poll_ms / 1000.0)

    def _beat_loop(self) -> None:
        """연결 상태만 바꾸는 스레드: 통신 스레드가 검사를 기다리는 동안에도 간격마다 0·1.
        붙어 있을 때만 쓴다. 쓰다 끊기면 XgtClient가 연결을 닫고, 끊김 알림·다시 붙기는 통신 스레드(step)가 한다."""
        while not self._stop.is_set():
            if self.io.connected and self.state is not LinkState.DISCONNECTED:
                try:
                    self._beat(self._clock())
                except PlcError as e:
                    self._event(f"연결 상태 쓰기 실패: {e.message}")
            self._stop.wait(self.settings.poll_ms / 1000.0)
