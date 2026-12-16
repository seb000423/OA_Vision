"""자동 검사 한 번(PLC 신호 → 결과 회신)의 단계별 시간 기록 (11/27).

왜: 설비 패널 PC에서 한 번에 약 10초가 걸렸는데, 기록에는 도구별 계산 시간(결과 DB)만 있고 통신·촬영·레시피 바꾸기·
화면 표시 시간이 없어 어디서 걸리는지 알 수 없었음. 검사 순서·판정·회신은 바꾸지 않고 시간만 잰다.

파일: 진단 기록 폴더의 cycle_YYYYMMDD.csv (엑셀에서 열리게 UTF-8 BOM). 단계마다 한 줄:
시각, 검사 번호(그날 프로그램을 켠 뒤 순서), 프로그램 번호, 판정, 어디(PLC 통신 / 화면·검사), 단계, 시간(ms).
검사마다 마지막 줄은 '전체' (신호를 읽은 때부터 결과를 쓴 때까지).
"""

import csv
import threading
import time
from datetime import datetime
from pathlib import Path

HEADER = ("시각", "검사 번호", "프로그램 번호", "판정", "어디", "단계", "시간 (ms)")
PLC, MAIN, TOTAL = "PLC 통신", "화면·검사", "전체"
_lock = threading.Lock()


class Marks:
    """단계 이름과 걸린 시간(ms)을 순서대로 모은다. mark = 앞 mark(또는 만든 때)부터 지금까지."""

    def __init__(self) -> None:
        self.items: list[tuple[str, float]] = []
        self._last = time.perf_counter()

    def mark(self, name: str) -> None:
        now = time.perf_counter()
        self.items.append((name, (now - self._last) * 1000.0))
        self._last = now

    def add(self, name: str, ms: float) -> None:
        """다른 곳에서 잰 시간을 넣는다 (도구별 계산 시간 등). 다음 mark의 시작은 바꾸지 않는다."""
        self.items.append((name, ms))

    def restart(self) -> None:
        """다음 mark가 지금부터 재게 (add로 넣은 구간을 다시 세지 않게)."""
        self._last = time.perf_counter()


def cycle_file(folder: Path, now: datetime) -> Path:
    return folder / f"cycle_{now:%Y%m%d}.csv"


def write_cycle(
    folder: Path,
    now: datetime,
    number: int,
    program: int | None,
    judgment: str,
    rows: list[tuple[str, str, float]],
) -> None:
    """rows: (어디, 단계, ms). 못 쓰면 OSError (부른 쪽이 화면 기록에만 남기고 검사는 그대로)."""
    path = cycle_file(folder, now)
    stamp = now.strftime("%Y-%m-%d %H:%M:%S.") + f"{now.microsecond // 1000:03d}"
    with _lock:
        folder.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            writer = csv.writer(f)
            if new:
                writer.writerow(HEADER)
            for where, name, ms in rows:
                writer.writerow((stamp, number, "" if program is None else program, judgment, where, name, f"{ms:.1f}"))
