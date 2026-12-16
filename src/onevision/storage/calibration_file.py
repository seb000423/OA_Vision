"""픽셀/mm 보정 저장 (CAL-001·003, 개발계획 '보정 버전의 독립성'). 파일: 데이터 폴더 아래 `calibrations/`.

- 보정은 레시피와 따로 버전을 매긴다: `coating_cam.v1.json`, 다시 보정하면 `v2` (앞 파일은 덮어쓰지 않음).
- 보정 버전 이름 = `coating_cam@2` — 검사 기록(calibration_versions)에 이 이름을 남긴다.
- 쓰다가 꺼져도 앞 파일이 깨지지 않게 임시 파일에 다 쓴 뒤 바꿔 끼운다 (plc_settings.py와 같음).
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from onevision.domain.calibration import Calibration, PixelScale
from onevision.domain.errors import DomainError, ErrorCode
from onevision.storage.dataset import file_sha256, is_relative_data_path

CALIBRATION_DIR = Path("calibrations")
NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")
FILE = re.compile(r"(?P<name>[A-Za-z0-9_-]{1,40})\.v(?P<version>\d+)\.json")


@dataclass(frozen=True)
class SavedCalibration:
    name: str
    version: int
    created: str  # UTC ISO
    scale: PixelScale
    path: Path

    @property
    def calibration_version(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def calibration(self) -> Calibration:
        return Calibration(self.calibration_version, self.scale)

    def ref(self, data_root: Path) -> CalibrationRef:
        """레시피에 넣을 참조 (데이터 폴더 기준 경로 + 해시)."""
        return CalibrationRef(self.path.relative_to(data_root).as_posix(), file_sha256(self.path))


@dataclass(frozen=True)
class CalibrationRef:
    """레시피가 쓰는 보정 (AI 모델 ModelRef와 같은 방식). path = 데이터 폴더 기준 calibrations/이름.v번호.json.

    해시로 파일이 바뀌지 않았는지 확인한다 (같은 버전 파일을 손으로 고치면 거절)."""

    path: str
    sha256: str

    def __post_init__(self) -> None:
        name = self.path.rsplit("/", 1)[-1]
        if not is_relative_data_path(self.path) or not self.path.startswith(f"{CALIBRATION_DIR.as_posix()}/"):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"보정 경로는 데이터 폴더 기준 calibrations/…: {self.path}")
        if not FILE.fullmatch(name) or "/" in self.path.removeprefix(f"{CALIBRATION_DIR.as_posix()}/"):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"보정 파일 이름은 이름.v번호.json: {self.path}")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.path}: sha256이 64자리 소문자 16진수가 아님")

    def read(self, data_root: Path) -> Calibration:
        match = FILE.fullmatch(self.path.rsplit("/", 1)[-1])
        assert match is not None  # __post_init__에서 확인함
        path = data_root / self.path
        if not path.is_file():
            raise DomainError(ErrorCode.INPUT_MISSING, f"보정 파일이 없음: {self.path}")
        if file_sha256(path) != self.sha256:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"보정 파일 해시가 다름 (파일이 바뀜): {self.path}")
        return load_calibration(data_root, match["name"], int(match["version"])).calibration


def _check_name(name: str) -> None:
    if not NAME.fullmatch(name):
        raise DomainError(ErrorCode.INVALID_VALUE, f"보정 이름은 영문·숫자·-·_ 40자 이내: {name!r}")


def versions(data_root: Path, name: str) -> list[int]:
    _check_name(name)
    folder = data_root / CALIBRATION_DIR
    if not folder.is_dir():
        return []
    found = (FILE.fullmatch(p.name) for p in folder.glob(f"{name}.v*.json"))
    return sorted(int(m["version"]) for m in found if m is not None and m["name"] == name)


def save_calibration(data_root: Path, name: str, scale: PixelScale, now: datetime | None = None) -> SavedCalibration:
    """새 버전으로 저장 (앞 버전은 그대로)."""
    version = max(versions(data_root, name), default=0) + 1
    created = (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")
    folder = data_root / CALIBRATION_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.v{version}.json"
    temp = path.with_suffix(".tmp")
    data = {"name": name, "version": version, "created": created, "scale": scale.to_dict()}
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)
    return SavedCalibration(name, version, created, scale, path)


def load_calibration(data_root: Path, name: str, version: int | None = None) -> SavedCalibration:
    """version이 없으면 마지막 버전."""
    known = versions(data_root, name)
    if not known:
        raise DomainError(ErrorCode.INPUT_MISSING, f"저장한 보정 없음: {name}")
    chosen = known[-1] if version is None else version
    if chosen not in known:
        raise DomainError(ErrorCode.INPUT_MISSING, f"보정 {name}@{chosen} 없음 (있는 버전: {known})")
    path = data_root / CALIBRATION_DIR / f"{name}.v{chosen}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        scale = data["scale"]
        if not isinstance(scale, dict) or data.get("name") != name or data.get("version") != chosen:
            raise ValueError("이름·버전·값이 파일 이름과 다름")
        return SavedCalibration(name, chosen, str(data["created"]), PixelScale.from_dict(scale), path)
    except (OSError, ValueError, KeyError) as e:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"보정 파일을 읽을 수 없음: {path} ({e})") from e
