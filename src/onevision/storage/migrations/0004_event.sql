-- 0004_event.sql — 사용자 조작·설정 변경·통신·시스템 이벤트 (OPS-006, 개발계획 11장 '감사 기록', 11/17)
-- 검사 결과는 inspection 표에 있으므로 여기 넣지 않는다. 오류 위치 같은 진단 기록은 파일(logs)에 남긴다.
-- 시각은 UTC ISO 8601. before·after는 바뀐 칸만 JSON {이름: 값}.

CREATE TABLE event (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,                      -- SYSTEM·OPERATION·SETTING·COMM·ALARM
    source TEXT NOT NULL,                    -- 어디서: 프로그램·운전·검사 프로그램·검사 편집기·카메라·PLC
    action TEXT NOT NULL,                    -- 무엇을: '운전 적용', '설정 저장', '통신 끊김' …
    target TEXT NOT NULL DEFAULT '',         -- 대상: 'coating_1113 r9', 'PLC 192.168.0.10:2004', 카메라 시리얼
    before TEXT,                             -- 이전 값 (JSON, 없으면 NULL)
    after TEXT,                              -- 바뀐 값 (JSON, 없으면 NULL)
    detail TEXT NOT NULL DEFAULT '',         -- 이유·오류 글
    operator TEXT NOT NULL DEFAULT '',       -- 작업자 (.env ONEVISION_OPERATOR, 로그인은 권한 기능에서)
    station_id TEXT NOT NULL,
    app_version TEXT NOT NULL
);
CREATE INDEX event_at ON event (at);
CREATE INDEX event_kind_at ON event (kind, at);
