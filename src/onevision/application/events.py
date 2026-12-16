"""운영 이벤트 모으기·쓰기 (OPS-006, 개발계획 11장 '감사 기록'·'제한된 대기열로 DB 저장').

- 어느 스레드(PLC 통신 스레드 포함)에서든 add()로 넣기만 한다. 넣는 즉시 진단 기록 파일에도 한 줄 남긴다
  → 파일 하나로 시간 순서 전체를 볼 수 있고, DB에 못 써도 사라지지 않는다.
- DB 쓰기는 메인 스레드 한 곳(flush, 화면이 1초마다 부름)에서 모아서 한 번에. SQLite 연결을 스레드끼리 나눠 쓰지 않는다.
- 대기열은 LIMIT건까지. 넘치면 가장 오래된 것부터 버리고 버린 수를 진단 기록에 남긴다 (생산을 막지 않음).
- DB에 못 쓰면 대기열에 그대로 두고 다음에 다시 쓴다 (실패는 처음 한 번만 진단 기록에).
"""

import csv
import logging
import sqlite3
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from onevision.application.recipe_draft import Change
from onevision.domain.errors import DomainError
from onevision.domain.event import Event, EventKind
from onevision.storage.results import ResultStore
from onevision.storage.runlog import log

LIMIT = 1000  # 1초마다 쓰므로 DB가 멈춰도 이만큼은 버티게
STATION = "desk"  # 운전 검사와 같은 스테이션 (application/manual.py 기본값)


def changed(before: Mapping[str, object], after: Mapping[str, object]) -> tuple[dict[str, str], dict[str, str]]:
    """두 설정에서 값이 다른 칸만 (이전, 이후). 한쪽에만 있는 칸은 없는 쪽을 빈 글로."""
    keys = [k for k in dict.fromkeys([*before, *after]) if before.get(k) != after.get(k)]
    return (
        {k: "" if before.get(k) is None else str(before[k]) for k in keys},
        {k: "" if after.get(k) is None else str(after[k]) for k in keys},
    )


class EventLog:
    def __init__(
        self,
        operator: str = "",
        station_id: str = STATION,
        limit: int = LIMIT,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.operator = operator
        self.station_id = station_id
        self._queue: deque[Event] = deque()
        self._limit = limit
        self._lock = threading.Lock()
        self._clock = clock
        self.dropped = 0
        self._failing = False

    def add(
        self,
        kind: EventKind,
        source: str,
        action: str,
        target: str = "",
        before: Mapping[str, str] | None = None,
        after: Mapping[str, str] | None = None,
        detail: str = "",
    ) -> Event:
        event = Event(self._clock(), kind, source, action, target, before or {}, after or {}, detail, self.operator)
        log.log(
            logging.WARNING if kind is EventKind.ALARM else logging.INFO, "%s", event.line(), stacklevel=2
        )  # 부른 곳의 파일·줄
        with self._lock:
            if len(self._queue) >= self._limit:
                self._queue.popleft()
                self.dropped += 1
                if self.dropped == 1 or self.dropped % 100 == 0:
                    log.error(
                        "이벤트 대기열이 넘쳐 오래된 것을 버림 (지금까지 %d건, 진단 기록에는 남아 있음)", self.dropped
                    )
            self._queue.append(event)
        return event

    def pending(self) -> int:
        with self._lock:
            return len(self._queue)

    def flush(self, store: ResultStore | None) -> int:
        """모인 이벤트를 DB에 쓴다 (메인 스레드). 쓴 건수. DB가 없으면 비우기만 한다 (진단 기록에는 이미 있음)."""
        with self._lock:
            events = list(self._queue)
        if not events:
            return 0
        if store is not None:
            try:
                store.record_events(events, self.station_id)
            except (sqlite3.Error, DomainError, OSError) as e:
                if not self._failing:
                    log.error("이벤트를 결과 DB에 못 씀 — 대기열에 두고 다시 씀: %s", e)
                self._failing = True
                return 0
            if self._failing:
                log.info("이벤트 DB 쓰기 다시 됨")
            self._failing = False
        with self._lock:
            for written in events:  # 쓰는 동안 새로 들어온 것은 남긴다 (넘쳐 앞이 버려졌으면 남은 만큼만)
                if self._queue and self._queue[0] is written:
                    self._queue.popleft()
        return len(events) if store is not None else 0


def flat(values: Mapping[str, object], prefix: str = "") -> dict[str, object]:
    """한 단계 안쪽 묶음까지 펼침 (PLC 설정의 codes 등): {'codes': {'ok': 1}} → {'codes.ok': 1}."""
    out: dict[str, object] = {}
    for key, value in values.items():
        if isinstance(value, Mapping):
            out.update(flat(value, f"{prefix}{key}."))
        else:
            out[f"{prefix}{key}"] = value
    return out


def recipe_edits(edits: Sequence[Change]) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """편집기에서 바꾼 것 → (이전 값, 바뀐 값, 단계 넣기·빼기·이동). 같은 칸을 여러 번 바꿨으면 처음 값 → 마지막 값.
    칸 이름: '단계ID.항목' 또는 'ROI 이름.항목'."""
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    structure: list[str] = []
    for c in edits:
        if c.structure:
            structure.append(c.label)
            continue
        key = f"{c.node_id or c.roi or ''}.{c.label}"
        before.setdefault(key, str(c.old))
        after[key] = str(c.new)
    same = [k for k in after if before[k] == after[k]]  # 바꿨다가 원래 값으로 돌린 칸
    for k in same:
        del before[k], after[k]
    return before, after, structure


CSV_HEADERS = ("시각", "종류", "위치", "내용", "대상", "이전 값", "바뀐 값", "이유·내용", "작업자")


def values_text(values: Mapping[str, str]) -> str:
    return ", ".join(f"{k}={v}" for k, v in values.items())


def write_csv(path: Path, events: Sequence[Event]) -> None:
    """엑셀에서 한글이 깨지지 않게 UTF-8(BOM). 시각은 이 PC 시간대."""
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f)
        out.writerow(CSV_HEADERS)
        for e in events:
            out.writerow(
                (
                    e.at.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
                    e.kind.text,
                    e.source,
                    e.action,
                    e.target,
                    values_text(e.before),
                    values_text(e.after),
                    e.detail,
                    e.operator,
                )
            )
