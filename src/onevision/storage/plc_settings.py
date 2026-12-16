"""저장한 PLC 설정 (IP·포트·신호 주소·간격). 파일: 데이터 폴더 아래 `devices/plc.json`.

카메라 설정(camera_settings.py)과 같이, 쓰다가 꺼져도 앞 파일이 깨지지 않게 임시 파일에 다 쓴 뒤 바꿔 끼운다.
'읽기만 (시험용)'(write_enabled = 끔)은 저장하지 않는다 (시험용이라 다시 켜면 늘 결과를 보내는 상태로).
'켤 때 자동 연결'(auto_connect)은 저장한다.
값 모양 확인·변환은 application/plc_link.py의 PlcSettings가 한다 (여기는 파일만).
"""

import json
from pathlib import Path

from onevision.domain.errors import DomainError, ErrorCode

SETTINGS_FILE = Path("devices") / "plc.json"
NOT_SAVED = ("write_enabled",)


def load_plc_settings(data_root: Path) -> dict[str, object]:
    """저장한 값. 저장한 적이 없으면 빈 dict."""
    path = data_root / SETTINGS_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"PLC 설정 파일을 읽을 수 없음: {path} ({e})") from e
    if not isinstance(data, dict):
        raise DomainError(ErrorCode.INVALID_CONFIG, f"PLC 설정 파일 형식이 다름: {path}")
    return {str(k): v for k, v in data.items() if k not in NOT_SAVED}


def save_plc_settings(data_root: Path, values: dict[str, object]) -> Path:
    path = data_root / SETTINGS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    data = {k: v for k, v in values.items() if k not in NOT_SAVED}
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return path
