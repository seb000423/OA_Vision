-- 0002_image_source.sql — 검사한 사진 파일 위치 (C1, 최근 결과를 눌러 그 영상을 다시 볼 때 씀)
-- 데이터 폴더 기준 상대 경로('/' 구분). 데이터 폴더 밖이면 절대 경로. 카메라 영상이면 NULL (영상 저장 정책은 DATA-002, P4).

ALTER TABLE inspection ADD COLUMN image_source TEXT;
