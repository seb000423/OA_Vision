"""저장한 카메라 설정 (시안 04 적용 버튼, 기능명세서 '재시작 후 노출·트리거 적용', C1).

- 파일: 데이터 폴더 아래 `devices/cameras.json`. 카메라 시리얼마다 {SDK 이름: 값}.
- 카메라 안의 User Set 1은 건드리지 않는다. 카메라를 바꿔 끼워도 프로그램이 같은 값을 넣어 주게 하려는 것.
- 쓰다가 꺼져도 앞 파일이 깨지지 않게 임시 파일에 다 쓴 뒤 바꿔 끼운다.
- 레시피마다 노출 (11/26): `devices/recipe_exposure.json`에 카메라 시리얼마다 {레시피 ID: 노출}.
  같은 부품도 면(레시피)마다 맞는 밝기가 달라서 (웨이브핀 기준 영상 밝기 39.9, 단면 48.5)
  레시피가 바뀌면 그 레시피의 노출로 바꿔 찍는다.
  리비전이 아니라 레시피 ID로 저장해 기준값을 고쳐 새 리비전을 만들어도 노출은 따라간다.
"""

import json
from pathlib import Path

from onevision.domain.errors import DomainError, ErrorCode

SETTINGS_FILE = Path("devices") / "cameras.json"
RECIPE_EXPOSURE_FILE = Path("devices") / "recipe_exposure.json"


def _read_all(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"카메라 설정 파일을 읽을 수 없음: {path} ({e})") from e
    if not isinstance(data, dict):
        raise DomainError(ErrorCode.INVALID_CONFIG, f"카메라 설정 파일 형식이 다름: {path}")
    return {str(k): {str(n): str(v) for n, v in v.items()} for k, v in data.items() if isinstance(v, dict)}


def load_camera_settings(data_root: Path, serial: str) -> dict[str, str]:
    """저장한 값. 저장한 적이 없으면 빈 dict."""
    return _read_all(data_root / SETTINGS_FILE).get(serial, {})


def saved_serials(data_root: Path) -> list[str]:
    """설정을 저장해 둔(= 세팅을 마친) 카메라 시리얼. 프로그램을 켤 때 이 카메라를 바로 연결한다 (11/26)."""
    return list(_read_all(data_root / SETTINGS_FILE))


def save_camera_settings(data_root: Path, serial: str, values: dict[str, str]) -> Path:
    path = data_root / SETTINGS_FILE
    data = _read_all(path)
    data[serial] = dict(values)
    return _write_all(path, data)


def load_recipe_exposure(data_root: Path, serial: str, recipe_id: str) -> str | None:
    """그 카메라로 그 레시피에 저장해 둔 노출. 없으면 None."""
    return _read_all(data_root / RECIPE_EXPOSURE_FILE).get(serial, {}).get(recipe_id)


def save_recipe_exposure(data_root: Path, serial: str, recipe_id: str, exposure: str) -> Path:
    path = data_root / RECIPE_EXPOSURE_FILE
    data = _read_all(path)
    data.setdefault(serial, {})[recipe_id] = exposure
    return _write_all(path, data)


def _write_all(path: Path, data: dict[str, dict[str, str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return path
