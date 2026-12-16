-- 0001_init.sql — 검사 결과 기록 최초 표 (DATA-001, 개발계획 11장, D08)
-- 파일 번호 순서대로 적용하고, 적용한 마지막 번호를 PRAGMA user_version에 남긴다.
-- 이미 적용된 파일은 고치지 않고 새 번호로 추가한다.
-- 시각은 UTC ISO 8601 문자열(+00:00). 바코드(product_id)는 고유 키가 아니다. 영상 파일은 DB에 넣지 않는다.

CREATE TABLE inspection (
    inspection_id TEXT PRIMARY KEY,          -- 검사 한 번의 고유 ID
    request_id TEXT NOT NULL,                -- 검사 요청 ID (PLC 요청 등)
    station_id TEXT NOT NULL,
    product_id TEXT,                         -- 바코드 등. 없을 수 있고 중복될 수 있음
    recipe_version TEXT NOT NULL,            -- "레시피ID@리비전"
    recipe_sha256 TEXT NOT NULL,             -- 레시피 파일 해시 (같은 버전 이름의 다른 파일을 구분)
    calibration_versions TEXT NOT NULL,      -- JSON {좌표계 ID: 보정 버전}
    app_version TEXT NOT NULL,               -- 프로그램 버전
    frame_ids TEXT NOT NULL,                 -- JSON [영상 번호]
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    judgment TEXT NOT NULL                   -- OK·NG·ERROR·NOT_RUN·SKIP
);
CREATE INDEX inspection_request ON inspection (request_id);
CREATE INDEX inspection_product ON inspection (product_id);
CREATE INDEX inspection_started ON inspection (started_at);

CREATE TABLE tool_result (
    inspection_id TEXT NOT NULL REFERENCES inspection (inspection_id),
    seq INTEGER NOT NULL,                    -- 실행 순서 (0부터)
    tool_id TEXT NOT NULL,                   -- 레시피 안의 노드 ID
    tool_type_id TEXT NOT NULL,
    config_version TEXT NOT NULL,
    status TEXT NOT NULL,                    -- 실행 상태 SUCCESS·ERROR·CANCELLED·TIMEOUT
    judgment TEXT NOT NULL,                  -- 이 도구의 판정
    error_code TEXT,
    message TEXT NOT NULL,
    duration_s REAL NOT NULL,
    PRIMARY KEY (inspection_id, tool_id)
);

CREATE TABLE measurement (
    inspection_id TEXT NOT NULL,
    tool_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    value REAL,                              -- NULL = NaN·무한대 (판정은 ERROR)
    unit TEXT NOT NULL,
    lower REAL,                              -- 공차. 없으면 NULL
    upper REAL,
    include_lower INTEGER,                   -- 경계값 포함 여부 (1/0). 공차가 없으면 NULL
    include_upper INTEGER,
    valid INTEGER NOT NULL,                  -- 도구가 믿을 수 있다고 본 값인지 (1/0)
    judgment TEXT NOT NULL,
    PRIMARY KEY (inspection_id, tool_id, item_id),
    FOREIGN KEY (inspection_id, tool_id) REFERENCES tool_result (inspection_id, tool_id)
);
