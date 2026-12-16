"""저장한 영상 저장·보관 설정. 파일: 결과 폴더(.env ONEVISION_RESULTS_DIR, PC의 로컬 디스크) 아래 `system/storage.json`.
PC(설비)마다 따로 둔다. 데이터 폴더는 공유 드라이브일 수 있어 쓰지 않는다 (11/17).

PLC 설정(plc_settings.py)과 같이 임시 파일에 다 쓴 뒤 바꿔 끼운다. 값 확인·변환은 application/image_storage.py의
StorageSettings가 한다 (여기는 파일만).
"""

import json
from pathlib import Path

from onevision.domain.errors import DomainError, ErrorCode

SETTINGS_FILE = Path("system") / "storage.json"
COUNTER_FILE = Path("system") / "image_counter.json"  # 프로그램별 영상 카운터 마지막 번호 (다시 켜도 이어지게)
RUN_DISPLAY_FILE = Path("system") / "run_display.json"  # 운전 화면: PLC 신호 검사 뒤 라이브 (11/27)


def load_storage_settings(root: Path, name: Path = SETTINGS_FILE) -> dict[str, object]:
    """저장한 값. 저장한 적이 없으면 빈 dict."""
    path = root / name
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"설정 파일을 읽을 수 없음: {path} ({e})") from e
    if not isinstance(data, dict):
        raise DomainError(ErrorCode.INVALID_CONFIG, f"설정 파일 형식이 다름: {path}")
    return {str(k): v for k, v in data.items()}


def save_storage_settings(root: Path, values: dict[str, object], name: Path = SETTINGS_FILE) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(values, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return path
