"""시험 사진 목록(manifest) 읽기와 확인 (개발계획 3장, QA-001).

사진은 공유 드라이브(데이터 폴더)에, 목록은 레포 datasets/manifest/에 둔다.
목록 열: path(데이터 폴더 기준 상대 경로, / 구분) · sha256 · label · source(원래 이름) · note
"""

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from onevision.domain.errors import DomainError, ErrorCode

LABELS = ("ok", "ng", "empty", "white")
COLUMNS = ("path", "sha256", "label", "source", "note")


def is_relative_data_path(path: str) -> bool:
    """데이터 폴더 기준 상대 경로인지 (/ 구분, 폴더 밖으로 나가는 .. 금지)."""
    # Windows의 Path는 "/abs"를 절대 경로로 보지 않으므로 / 시작·드라이브 문자를 따로 막는다
    p = PurePosixPath(path)
    return bool(path) and not p.is_absolute() and not PureWindowsPath(path).anchor and ".." not in p.parts


@dataclass(frozen=True)
class DatasetItem:
    path: str
    sha256: str
    label: str
    source: str = ""
    note: str = ""

    def __post_init__(self) -> None:
        if not is_relative_data_path(self.path):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"목록 경로는 데이터 폴더 기준 상대 경로여야 함: {self.path}")
        if len(self.sha256) != 64:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.path}: sha256 길이가 64가 아님")
        if self.label not in LABELS:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.path}: 알 수 없는 label {self.label}")


def load_manifest(csv_path: Path) -> list[DatasetItem]:
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{csv_path.name}: 열이 {COLUMNS}가 아님 ({reader.fieldnames})")
        items = [DatasetItem(**{k: row[k] for k in COLUMNS}) for row in reader]
    paths = [i.path for i in items]
    if len(paths) != len(set(paths)):
        raise DomainError(ErrorCode.INVALID_CONFIG, f"{csv_path.name}: 같은 경로가 두 번 있음")
    return items


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(items: list[DatasetItem], root: Path) -> list[str]:
    """데이터 폴더에 사진이 다 있고 해시가 같은지. 문제 목록을 돌려준다 (비어 있으면 이상 없음)."""
    problems = []
    for item in items:
        path = root / item.path
        if not path.is_file():
            problems.append(f"없음: {item.path}")
        elif file_sha256(path) != item.sha256:
            problems.append(f"해시 다름: {item.path}")
    return problems
