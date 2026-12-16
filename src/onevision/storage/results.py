"""검사 결과 기록: 로컬 SQLite (개발계획 2장·11장, DATA-001, D08).

표 정의 원본은 migrations/*.sql이다. 번호 순서대로 적용하고 적용한 마지막 번호를 PRAGMA user_version에 남긴다.
- 시각은 UTC로 적는다 (ISO 8601, +00:00). 시간대 없는 시각은 거절한다.
- 고유 키는 inspection_id다. 바코드(product_id)는 중복될 수 있다.
- 영상 파일은 DB에 넣지 않는다 (이미지와 메타데이터 분리). 영상 저장 정책은 DATA-002(P4).
- 검사 한 건(헤더·도구·측정)은 한 트랜잭션으로 쓴다 → 반만 기록되지 않는다.
- 운영 이벤트(조작·설정·통신·시스템·알람, 0004)도 같은 파일에 둔다 → 백업·복원이 한 번에 된다.
"""

import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from types import TracebackType
from typing import Self

import onevision
from onevision.domain.context import ExecutionContext
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.event import Event, EventKind
from onevision.domain.result import InspectionResult

SEARCH_LIMIT = 5000  # 이력 한 번 조회에 보일 최대 건수 (최근 것부터)


def _migrations() -> list[tuple[int, str]]:
    folder = files("onevision.storage") / "migrations"
    found = [
        (int(f.name.split("_", 1)[0]), f.read_text(encoding="utf-8"))
        for f in folder.iterdir()
        if f.name.endswith(".sql")
    ]
    return sorted(found)


def _utc(name: str, t: datetime) -> str:
    if t.tzinfo is None:
        raise DomainError(ErrorCode.INVALID_VALUE, f"{name}에 시간대가 없음 (UTC 시각이어야 함)")
    return t.astimezone(UTC).isoformat()


class ResultStore:
    def __init__(self, path: Path) -> None:
        self._conn = sqlite3.connect(path)
        try:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._migrate()
        except BaseException:
            self._conn.close()
            raise

    def _migrate(self) -> None:
        current: int = self._conn.execute("PRAGMA user_version").fetchone()[0]
        steps = _migrations()
        latest = steps[-1][0]
        if current > latest:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"더 새 프로그램이 만든 결과 DB (버전 {current} > {latest})")
        for number, sql in steps:
            if number > current:  # SQL 파일 하나와 번호 기록을 한 트랜잭션으로
                self._conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {number};\nCOMMIT;")

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def record(
        self,
        result: InspectionResult,
        context: ExecutionContext,
        recipe_sha256: str,
        started_at: datetime,
        finished_at: datetime,
        image_source: str | None = None,
    ) -> None:
        """image_source: 검사한 사진 파일 (데이터 폴더 기준 상대 경로). 카메라 영상이면 None."""
        if (result.inspection_id, result.recipe_version) != (context.inspection_id, context.recipe_version):
            raise DomainError(
                ErrorCode.INVALID_VALUE,
                f"결과({result.inspection_id}, {result.recipe_version})와 요청"
                f"({context.inspection_id}, {context.recipe_version})이 다름",
            )
        header = (
            result.inspection_id,
            context.request_id,
            context.station_id,
            result.product_id,
            result.recipe_version,
            recipe_sha256,
            json.dumps(dict(context.calibration_versions), ensure_ascii=False, sort_keys=True),
            onevision.__version__,
            json.dumps(list(result.frame_ids)),
            _utc("started_at", started_at),
            _utc("finished_at", finished_at),
            str(result.judgment),
            image_source,  # 0002에서 맨 뒤에 붙은 칸
        )
        tools, items = [], []
        for seq, t in enumerate(result.tool_results):
            tools.append(
                (
                    result.inspection_id,
                    seq,
                    t.tool_id,
                    t.tool_type_id,
                    t.config_version,
                    str(t.status),
                    str(t.judgment()),
                    None if t.error_code is None else str(t.error_code),
                    t.message,
                    t.duration_s,
                )
            )
            for m in t.measurements:
                lim = m.limits
                items.append(
                    (
                        result.inspection_id,
                        t.tool_id,
                        m.item_id,
                        m.value if math.isfinite(m.value) else None,
                        str(m.unit),
                        None if lim is None else lim.lower,
                        None if lim is None else lim.upper,
                        None if lim is None else int(lim.include_lower),
                        None if lim is None else int(lim.include_upper),
                        int(m.valid),
                        str(m.judge()),
                        m.label or None,  # 0003에서 맨 뒤에 붙은 칸 (한국어 표시명)
                    )
                )
        try:
            with self._conn:  # 하나라도 실패하면 전부 되돌린다
                self._conn.execute(f"INSERT INTO inspection VALUES ({', '.join('?' * len(header))})", header)
                self._conn.executemany("INSERT INTO tool_result VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", tools)
                self._conn.executemany("INSERT INTO measurement VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", items)
        except sqlite3.IntegrityError as e:
            raise DomainError(ErrorCode.INVALID_VALUE, f"{result.inspection_id}: 기록 거절 ({e})") from e

    def header(self, inspection_id: str) -> dict[str, object] | None:
        cur = self._conn.execute("SELECT * FROM inspection WHERE inspection_id = ?", (inspection_id,))
        row = cur.fetchone()
        return None if row is None else dict(zip([c[0] for c in cur.description], row, strict=True))

    def tools(self, inspection_id: str) -> list[dict[str, object]]:
        return self._rows("SELECT * FROM tool_result WHERE inspection_id = ? ORDER BY seq", inspection_id)

    def measurements(self, inspection_id: str) -> list[dict[str, object]]:
        sql = (
            "SELECT m.* FROM measurement m JOIN tool_result t USING (inspection_id, tool_id)"
            " WHERE inspection_id = ? ORDER BY t.seq, m.rowid"
        )
        return self._rows(sql, inspection_id)

    def _rows(self, sql: str, inspection_id: str) -> list[dict[str, object]]:
        return self._query(sql, (inspection_id,))

    def _query(self, sql: str, params: Sequence[object]) -> list[dict[str, object]]:
        cur = self._conn.execute(sql, params)
        names = [c[0] for c in cur.description]
        return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]

    # ── 이력 조회 (이력 및 통계 화면, 명세서 7장 '이력 검색'·'통계와 출력') ──
    def search(self, where: HistoryWhere, limit: int = SEARCH_LIMIT) -> list[dict[str, object]]:
        """조건에 맞는 검사 헤더, 오래된 것부터. 너무 많으면 최근 limit건만 (화면이 멈추지 않게)."""
        clause, params = where.sql()
        sql = (
            f"SELECT * FROM (SELECT * FROM inspection WHERE {clause} ORDER BY started_at DESC LIMIT ?)"
            " ORDER BY started_at"
        )
        return self._query(sql, (*params, limit))

    def count(self, where: HistoryWhere) -> int:
        clause, params = where.sql()
        return int(self._conn.execute(f"SELECT COUNT(*) FROM inspection WHERE {clause}", params).fetchone()[0])

    def found_measurements(self, where: HistoryWhere) -> list[dict[str, object]]:
        """조건에 맞는 검사들의 측정값 전부 + 도구 종류 (표의 항목 열·불량 항목 집계용)."""
        clause, params = where.sql()
        sql = (
            "SELECT m.*, t.tool_type_id FROM measurement m JOIN tool_result t USING (inspection_id, tool_id)"
            f" WHERE m.inspection_id IN (SELECT inspection_id FROM inspection WHERE {clause})"
            " ORDER BY m.inspection_id, t.seq, m.rowid"
        )
        return self._query(sql, params)

    def found_tools(self, where: HistoryWhere) -> list[dict[str, object]]:
        """조건에 맞는 검사들의 도구 결과 (불량·에러 도구와 그 메시지)."""
        clause, params = where.sql()
        sql = (
            "SELECT * FROM tool_result"
            f" WHERE inspection_id IN (SELECT inspection_id FROM inspection WHERE {clause}) ORDER BY inspection_id, seq"
        )
        return self._query(sql, params)

    def recipe_ids(self) -> list[str]:
        """기록에 있는 레시피 ID (제품 모델 고르기 칸)."""
        rows = self._conn.execute("SELECT DISTINCT recipe_version FROM inspection").fetchall()
        return sorted({str(r[0]).split("@", 1)[0] for r in rows})

    # ── 운영 이벤트 (0004, OPS-006) ──
    def record_events(self, events: Sequence[Event], station_id: str) -> None:
        """한 번에 (한 트랜잭션). 메인 스레드 한 곳에서만 부른다 (application/events.py EventLog.flush)."""
        rows = [
            (
                _utc("at", e.at),
                str(e.kind),
                e.source,
                e.action,
                e.target,
                _json_or_none(e.before),
                _json_or_none(e.after),
                e.detail,
                e.operator,
                station_id,
                onevision.__version__,
            )
            for e in events
        ]
        with self._conn:
            self._conn.executemany(
                "INSERT INTO event (at, kind, source, action, target, before, after, detail, operator, station_id,"
                " app_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    def search_events(self, where: EventWhere, limit: int = SEARCH_LIMIT) -> list[Event]:
        """조건에 맞는 이벤트, 오래된 것부터. 너무 많으면 최근 limit건만."""
        clause, params = where.sql()
        sql = (
            "SELECT * FROM (SELECT * FROM event WHERE "
            f"{clause} ORDER BY at DESC, event_id DESC LIMIT ?) ORDER BY at, event_id"
        )
        return [
            Event(
                at=datetime.fromisoformat(str(r["at"])),
                kind=EventKind(str(r["kind"])),
                source=str(r["source"]),
                action=str(r["action"]),
                target=str(r["target"]),
                before=_json_map(r["before"]),
                after=_json_map(r["after"]),
                detail=str(r["detail"]),
                operator=str(r["operator"]),
            )
            for r in self._query(sql, (*params, limit))
        ]

    def older_than(self, history_before: datetime, events_before: datetime) -> tuple[int, int]:
        """보관 기간 지난 (검사 이력 수, 운영 이벤트 수). 시각은 UTC (둘 다 시각 색인이 있어 빠름)."""
        history = self._conn.execute(
            "SELECT COUNT(*) FROM inspection WHERE started_at < ?", (_utc("history_before", history_before),)
        ).fetchone()[0]
        events = self._conn.execute(
            "SELECT COUNT(*) FROM event WHERE at < ?", (_utc("events_before", events_before),)
        ).fetchone()[0]
        return int(history), int(events)

    def count_events(self, where: EventWhere) -> int:
        clause, params = where.sql()
        return int(self._conn.execute(f"SELECT COUNT(*) FROM event WHERE {clause}", params).fetchone()[0])


@dataclass(frozen=True)
class EventWhere:
    """이벤트 조회 조건. text는 대상·내용·이유 일부 (비면 조건 없음)."""

    start: datetime
    end: datetime
    kind: EventKind | None = None  # None = 전체
    text: str = ""

    def sql(self) -> tuple[str, tuple[object, ...]]:
        parts = ["at >= ?", "at <= ?"]
        params: list[object] = [_utc("start", self.start), _utc("end", self.end)]
        if self.kind is not None:
            parts.append("kind = ?")
            params.append(str(self.kind))
        if self.text.strip():
            like = "%" + _like(self.text.strip()) + "%"
            parts.append(
                "(action LIKE ? ESCAPE '!' OR target LIKE ? ESCAPE '!' OR detail LIKE ? ESCAPE '!'"
                " OR source LIKE ? ESCAPE '!')"
            )
            params.extend([like] * 4)
        return " AND ".join(parts), tuple(params)


def _json_or_none(values: Mapping[str, str]) -> str | None:
    return json.dumps(dict(values), ensure_ascii=False) if values else None


def _json_map(text: object) -> dict[str, str]:
    if text is None:
        return {}
    loaded = json.loads(str(text))
    return {str(k): str(v) for k, v in loaded.items()} if isinstance(loaded, dict) else {}


@dataclass(frozen=True)
class HistoryWhere:
    """이력 조회 조건. 시각은 시간대가 있어야 하고 UTC로 바꿔 비교한다 (기록이 UTC)."""

    start: datetime
    end: datetime
    recipe_id: str | None = None  # None = 전체
    judgment: str | None = None  # 'OK'·'NG'·'ERROR', None = 전체
    product: str = ""  # 바코드 일부 (비면 조건 없음)

    def sql(self) -> tuple[str, tuple[object, ...]]:
        parts = ["started_at >= ?", "started_at <= ?"]
        params: list[object] = [_utc("start", self.start), _utc("end", self.end)]
        if self.recipe_id:
            parts.append("recipe_version LIKE ? ESCAPE '!'")
            params.append(_like(self.recipe_id) + "@%")
        if self.judgment:
            parts.append("judgment = ?")
            params.append(self.judgment)
        if self.product.strip():
            parts.append("product_id LIKE ? ESCAPE '!'")
            params.append("%" + _like(self.product.strip()) + "%")
        return " AND ".join(parts), tuple(params)


def _like(text: str) -> str:
    """LIKE에 넣을 글자: %·_를 글자 그대로 찾게 (레시피 ID에 _가 많음, 'coating_1113'). 빼는 글자는 '!'."""
    return text.replace("!", "!!").replace("%", "!%").replace("_", "!_")
