-- 0003_measurement_label.sql — 측정 항목의 한국어 표시명 (이력 및 통계 화면, 11/16)
-- 예전 기록은 NULL → 화면은 item_id를 보인다.

ALTER TABLE measurement ADD COLUMN label TEXT;
