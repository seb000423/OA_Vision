"""실행 기록(로그)과 비정상 종료 기록 (OPS-006 일부, 11/16 시연 중 프로그램이 꺼졌는데 원인을 몰랐음).

- 폴더: 결과 폴더(로컬 디스크) 아래 logs. 결과 폴더 설정이 없으면 LOCALAPPDATA\\ONE_VISION\\logs.
  데이터 폴더는 공유 드라이브일 수 있어 쓰지 않는다 (계속 덧붙여 쓰는 파일은 동기화와 부딪힘).
- 하루 한 파일 onevision_YYYYMMDD.log (UTF-8). 보관 기간·지우기·화면에서 보기는 시스템 메뉴에서
  (개발계획 11장 '로그는 크기 제한과 정리 정책', 값은 설비별로 정함).
- 한 줄: 시각 등급 [스레드] 파일:줄 내용. 경고 한 줄만 보고도 어디서 났는지 알 수 있게 (11/17 사용자 요청).
- 사용자 조작·설정 변경·통신 같은 이벤트는 여기가 아니라 결과 DB에 (화면에서 찾아보기용, 시스템 메뉴).
- 남기는 것: 시작·종료, 처리 안 된 파이썬 예외(화면 이벤트·다른 스레드 포함, 전체 위치),
  파이썬 밖(카메라·Qt 라이브러리 안)에서 죽을 때 그 순간 돌던 파이썬 위치(faulthandler).
- 지난 실행이 정상으로 안 끝났는지: 시작 때 '실행 중' 표시 파일을 만들고 정상 종료 때 지운다.
  다음 시작 때 남아 있으면 비정상 종료.
  주의: Windows에서는 라이브러리가 스스로 처리한 접근 오류도 'Windows fatal exception' 줄이 남을 수 있다
  (11/17 확인: ctypes가 파이썬 오류로 바꿔 계속 돈 경우).
  진짜로 꺼졌는지는 다음 시작의 '정상으로 닫히지 않음' 줄로 본다.
  프로그램 두 개를 같이 켜면 잘못 알릴 수 있다(한 PC 한 프로그램 기준).
- 화면 멈춤 감시 (Watchdog, 11/26): 화면이 1초마다 살아 있음을 알리고(beat), 10초 넘게 소식이 없으면 그 순간 모든
  스레드가 실행 중인 파이썬 위치를 이 파일에 남긴다. 11/26 수동 검사 버튼을 누르다 '응답 없음'으로 멈춰 강제로 닫았는데
  오류가 아니라 멈춤이라 기록이 하나도 없어 원인을 못 찾았음. 판정·동작은 바꾸지 않고 기록만 한다.
"""

import faulthandler
import logging
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import TextIO

LOGGER_NAME = "onevision"
LOG_DIR = "logs"
RUNNING_FILE = "running.txt"
STAMP = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")  # 기록 한 줄의 시작 (그 밖은 앞 줄에 이어진 글)
FATAL = ("Fatal Python error", "Windows fatal exception")  # faulthandler가 쓰는 첫 줄
FORMAT = "%(asctime)s %(levelname)-8s [%(threadName)s] %(filename)s:%(lineno)d %(message)s"
STALL_S = 10.0  # 화면이 이만큼 넘게 응답이 없으면 멈춤으로 보고 위치를 남김 (Windows '응답 없음'은 약 5초)

log = logging.getLogger(LOGGER_NAME)


def log_folder(results: Path | None, environ: Mapping[str, str] | None = None) -> Path:
    if results is not None:
        return results / LOG_DIR
    env = os.environ if environ is None else environ
    base = env.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / "ONE_VISION" / LOG_DIR


def log_file(folder: Path, now: datetime) -> Path:
    return folder / f"onevision_{now:%Y%m%d}.log"


def old_log_files(folder: Path, before: datetime) -> list[Path]:
    """보관 기간 지난 진단 기록 파일: 파일 이름 날짜(onevision_YYYYMMDD.log)가 before 날짜보다 앞선 것."""
    cut = f"{before:%Y%m%d}"
    return sorted(f for f in folder.glob("onevision_*.log") if f.stem[-8:].isdigit() and f.stem[-8:] < cut)


class RunLog:
    """start_run_log가 만든다. close()를 정상 종료 때 부른다 (부르지 못하고 꺼지면 다음 시작 때 비정상 종료로 알림)."""

    def __init__(self, folder: Path, now: datetime, fault: bool) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.file = log_file(folder, now)
        self._marker = folder / RUNNING_FILE
        self.previous_start = self._marker.read_text(encoding="utf-8").strip() if self._marker.is_file() else None
        # 이번 실행이 쓰기 전에 읽는다 (지난 실행의 마지막 오류 = 꺼진 이유 후보)
        self.previous_reason = last_problem(folder, self.previous_start) if self.previous_start else ""
        self._handler = logging.FileHandler(self.file, encoding="utf-8")
        self._handler.setFormatter(logging.Formatter(FORMAT))
        log.addHandler(self._handler)
        log.setLevel(logging.INFO)
        self._marker.write_text(f"{now:%Y-%m-%d %H:%M:%S} (pid {os.getpid()})", encoding="utf-8")
        self._old_excepthook = sys.excepthook
        self._old_thread_hook = threading.excepthook
        sys.excepthook = self.excepthook
        threading.excepthook = self.thread_excepthook
        self._fault_file: TextIO | None = None
        if fault:
            # 같은 파일에 덧붙임. 파이썬 밖에서 죽어도 파일 핸들은 열려 있어야 하므로 끝날 때까지 연다
            self._fault_file = self.file.open("a", encoding="utf-8")
            faulthandler.enable(self._fault_file, all_threads=True)
        if self.previous_start is not None:
            log.warning(
                "지난 실행이 정상으로 닫히지 않음 (그 실행 시작: %s, 마지막 오류: %s)",
                self.previous_start,
                self.previous_reason or "없음 — 강제 종료·전원 꺼짐일 수 있음",
            )

    def watchdog(self, stall_s: float = STALL_S, check_s: float = 1.0) -> Watchdog:
        """화면 멈춤 감시. 위치는 이 기록 파일에 쓴다."""
        stream = self._fault_file or self._handler.stream  # 시험(fault 끔)에서는 기록 처리기의 파일
        if stream is None:
            raise RuntimeError("진단 기록 파일이 닫혀 있음")
        return Watchdog(stream, stall_s, check_s)

    @property
    def previous_crash(self) -> bool:
        return self.previous_start is not None

    def excepthook(self, kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
        if not issubclass(kind, KeyboardInterrupt):
            log.critical("처리 안 된 오류", exc_info=(kind, error, trace))
        self._old_excepthook(kind, error, trace)  # 원래처럼 터미널에도

    def thread_excepthook(self, args: threading.ExceptHookArgs) -> None:
        name = args.thread.name if args.thread is not None else "?"
        error = args.exc_value
        if error is None:
            log.critical("스레드 %s 처리 안 된 오류: %s", name, args.exc_type.__name__)
        else:
            log.critical("스레드 %s 처리 안 된 오류", name, exc_info=(args.exc_type, error, args.exc_traceback))
        self._old_thread_hook(args)

    def close(self, code: int = 0) -> None:
        log.info("정상 종료 (종료 코드 %d)", code)
        sys.excepthook = self._old_excepthook
        threading.excepthook = self._old_thread_hook
        if self._fault_file is not None:
            faulthandler.disable()
            self._fault_file.close()
            self._fault_file = None
        log.removeHandler(self._handler)
        self._handler.close()
        self._marker.unlink(missing_ok=True)


def last_problem(folder: Path, since: str) -> str:
    """since(지난 실행 시작, 'YYYY-MM-DD HH:MM:SS ...') 뒤 기록에서 마지막 오류 한 줄. 없으면 빈 글.

    - 처리 안 된 오류(CRITICAL): 그 묶음의 마지막 줄 (예 'ValueError: …')
    - 파이썬 밖에서 죽음: 'Fatal Python error: Segmentation fault' 같은 첫 줄
    """
    start = since[:19]
    files = sorted(f for f in folder.glob("onevision_*.log") if f.stem[-8:] >= start[:10].replace("-", ""))
    found, in_range, critical = "", False, False
    block: list[str] = []

    def close_block() -> str:
        lines = [b.strip() for b in block if b.strip()]
        return lines[-1] if critical and lines else ""

    for f in files:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            stamp = STAMP.match(line)
            if stamp:
                found = close_block() or found
                in_range = stamp.group(1) >= start
                critical = in_range and " CRITICAL " in line
                block = [line]
            elif in_range and line.startswith(FATAL):
                found = close_block() or found
                found, block, critical = line.strip(), [], False
            else:
                block.append(line)
    return close_block() or found


def start_run_log(folder: Path, now: datetime | None = None, fault: bool = True) -> RunLog:
    """fault: 파이썬 밖 비정상 종료도 기록 (시험에서는 pytest의 것을 덮지 않게 끔)."""
    return RunLog(folder, now or datetime.now(), fault)


class Watchdog:
    """화면 스레드가 beat()를 부르지 않은 채 stall_s초가 지나면, 그때 실행 중인 위치를 out에 한 번 남긴다.
    다시 beat()가 오면 몇 초 멈췄는지 남긴다. 감시는 따로 도는 스레드라 화면이 멈춰도 돈다."""

    def __init__(
        self, out: TextIO, stall_s: float = STALL_S, check_s: float = 1.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._out = out
        self._stall_s = stall_s
        self._check_s = check_s
        self._clock = clock
        self._last = clock()
        self._stalled_at: float | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._watch, name="화면멈춤감시", daemon=True)

    def start(self) -> None:
        self._last = self._clock()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(self._check_s * 2)

    def beat(self) -> None:
        now = self._clock()
        if self._stalled_at is not None:
            log.warning("화면 다시 응답함 (약 %.0f초 멈췄음)", now - self._last)
            self._stalled_at = None
        self._last = now

    def _watch(self) -> None:
        while not self._stop.wait(self._check_s):
            waited = self._clock() - self._last
            if self._stalled_at is None and waited > self._stall_s:
                self._stalled_at = waited
                log.warning(
                    "화면이 %.0f초 넘게 응답 없음 — 지금 실행 중인 위치를 아래에 남김 (MainThread가 멈춘 곳)", waited
                )
                for handler in log.handlers:
                    handler.flush()
                faulthandler.dump_traceback(self._out, all_threads=True)
                self._out.flush()
