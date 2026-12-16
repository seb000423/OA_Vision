"""설정 내보내기 · 가져오기 (12/15 사용자: 다른 PC에서도 레시피·기준 이미지·설정을 그대로 불러와 쓰게).

내보내기 = zip 하나:
- 01_데이터 전체 (레시피 모든 리비전, 기준 이미지, 보정, 카메라·PLC·노출 설정). 기준사진 폴더(시험용 사진)는 뺀다.
- 02_결과/system 의 화면·저장 설정 (display.json, storage.json, run_display.json).
  관리자 비밀번호(ui_password.json)는 고른 때만. 카운터처럼 그 PC 상태인 파일은 뺀다.
- 고르면 검사 기록 DB 사본 (SQLite 백업 기능: 실행 중에도 안전한 사본).
- manifest.json: 만든 시각·프로그램 버전·파일마다 크기와 SHA-256.

가져오기 = zip 확인(목록·해시·레시피 읽기) → 지금 01_데이터와 설정 파일을 '_가져오기전_시각' 폴더로
복사해 두고 → 덮어쓴다.
검사 기록 DB는 가져오지 않는다 (지금 PC 기록을 지우지 않게. 필요하면 zip에서 꺼내 봄). 적용은 프로그램을 다시 켠 뒤.
"""

import hashlib
import json
import shutil
import sqlite3
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

from onevision.domain.errors import DomainError, ErrorCode
from onevision.engine.recipe import Registry
from onevision.storage.recipe_file import load_recipe

FORMAT = "onevision.backup"
FORMAT_VERSION = 1
DATA = "01_데이터"
RESULTS = "02_결과"
SKIP_DATA_DIRS = ("기준사진",)
SYSTEM_FILES = ("display.json", "storage.json", "run_display.json")
PASSWORD_FILE = "ui_password.json"
DB_NAME = "results.sqlite"


@dataclass
class Manifest:
    created: str
    version: str
    files: dict[str, tuple[int, str]]  # zip 안 이름 → (크기, sha256)
    recipes: list[str] = field(default_factory=list)
    has_db: bool = False
    has_password: bool = False

    def summary(self) -> str:
        data = sum(1 for n in self.files if n.startswith(DATA + "/"))
        parts = [
            f"만든 시각 {self.created} · 버전 {self.version}",
            f"데이터 파일 {data}개 · 레시피 {len(self.recipes)}개",
        ]
        if self.recipes:
            parts.append(", ".join(self.recipes[:8]) + (" …" if len(self.recipes) > 8 else ""))
        parts.append("검사 기록 DB 포함 (가져오지는 않음)" if self.has_db else "검사 기록 DB 없음")
        parts.append("관리자 비밀번호 포함" if self.has_password else "관리자 비밀번호 없음 (지금 비밀번호 유지)")
        return "\n".join(parts)


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _data_files(data_root: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(data_root.rglob("*")):
        rel = p.relative_to(data_root)
        if p.is_file() and rel.parts[0] not in SKIP_DATA_DIRS and not p.name.endswith((".tmp", ".lock")):
            out.append(p)
    return out


def _recipe_names(names: list[str]) -> list[str]:
    return sorted(PurePosixPath(n).name for n in names if n.startswith(f"{DATA}/recipes/") and n.endswith(".json"))


def export_zip(
    data_root: Path,
    results_root: Path | None,
    target: Path,
    version: str,
    include_db: bool = False,
    include_password: bool = False,
    progress: Callable[[str], None] | None = None,
) -> Manifest:
    """설정을 zip 하나로. 같은 이름 파일이 있으면 거절 (덮어쓰지 않음)."""
    if target.exists():
        raise DomainError(ErrorCode.INVALID_VALUE, f"같은 이름의 파일이 이미 있음: {target.name}")
    entries: list[tuple[Path, str]] = [
        (p, f"{DATA}/{p.relative_to(data_root).as_posix()}") for p in _data_files(data_root)
    ]
    if results_root is not None:
        names = SYSTEM_FILES + ((PASSWORD_FILE,) if include_password else ())
        for name in names:
            p = results_root / "system" / name
            if p.is_file():
                entries.append((p, f"{RESULTS}/system/{name}"))
    with tempfile.TemporaryDirectory(prefix="onevision_export_") as tmp:
        db_copy = Path(tmp) / DB_NAME
        has_db = False
        if include_db and results_root is not None and (results_root / DB_NAME).is_file():
            if progress is not None:
                progress("검사 기록 DB 복사 중…")
            source = sqlite3.connect(f"file:{(results_root / DB_NAME).as_posix()}?mode=ro", uri=True)
            dest = sqlite3.connect(db_copy)
            try:
                source.backup(dest)  # 실행 중(쓰는 중)에도 일관된 사본
            finally:
                dest.close()
                source.close()
            entries.append((db_copy, f"{RESULTS}/{DB_NAME}"))
            has_db = True
        files: dict[str, tuple[int, str]] = {}
        partial = target.with_name(target.name + ".part")
        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
                for i, (path, name) in enumerate(entries, start=1):
                    if progress is not None and i % 20 == 0:
                        progress(f"파일 {i}/{len(entries)}")
                    z.write(path, name)
                    files[name] = (path.stat().st_size, _sha(path))
                manifest = Manifest(
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    version,
                    files,
                    _recipe_names(list(files)),
                    has_db,
                    any(n.endswith(PASSWORD_FILE) for n in files),
                )
                body = {"format": FORMAT, "format_version": FORMAT_VERSION, **manifest.__dict__}
                z.writestr("manifest.json", json.dumps(body, ensure_ascii=False, indent=1))
            partial.replace(target)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    return manifest


def read_manifest(source: Path) -> Manifest:
    """zip 목록을 읽고 해시를 확인한다 (풀지 않고). 틀리면 DomainError."""
    try:
        with zipfile.ZipFile(source) as z:
            body = json.loads(z.read("manifest.json").decode("utf-8"))
            if body.get("format") != FORMAT:
                raise DomainError(ErrorCode.INVALID_VALUE, "ONE VISION 설정 파일이 아님")
            if int(body.get("format_version", 0)) > FORMAT_VERSION:
                raise DomainError(
                    ErrorCode.INVALID_VALUE, "더 새 프로그램에서 만든 설정 파일 (프로그램을 업데이트하세요)"
                )
            files = {str(k): (int(v[0]), str(v[1])) for k, v in body["files"].items()}
            for name, (size, sha) in files.items():
                _safe_name(name)
                info = z.getinfo(name)
                if info.file_size != size or hashlib.sha256(z.read(name)).hexdigest() != sha:
                    raise DomainError(ErrorCode.INVALID_VALUE, f"파일이 손상됨: {name}")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        raise DomainError(ErrorCode.INVALID_VALUE, f"설정 파일을 읽을 수 없음: {e}") from e
    return Manifest(
        str(body.get("created", "")),
        str(body.get("version", "")),
        files,
        list(body.get("recipes", [])),
        bool(body.get("has_db")),
        bool(body.get("has_password")),
    )


def _safe_name(name: str) -> PurePosixPath:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or not p.parts or p.parts[0] not in (DATA, RESULTS):
        raise DomainError(ErrorCode.INVALID_VALUE, f"허용되지 않는 경로: {name}")
    return p


def import_zip(source: Path, data_root: Path, results_root: Path | None, registry: Registry) -> Path:
    """zip을 확인하고 지금 설정을 백업한 뒤 덮어쓴다. 백업 폴더 경로를 돌려준다."""
    manifest = read_manifest(source)
    with tempfile.TemporaryDirectory(prefix="onevision_import_") as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(source) as z:
            for name in manifest.files:
                _safe_name(name)
                z.extract(name, root)
        staged = root / DATA
        for recipe in sorted((staged / "recipes").rglob("*.json")):
            try:
                load_recipe(recipe, registry).build(staged)  # 형식·자원 해시까지 확인
            except DomainError as e:
                raise DomainError(ErrorCode.INVALID_VALUE, f"레시피 확인 실패 {recipe.name}: {e}") from e
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = data_root.parent / f"_가져오기전_{stamp}"
        backup.mkdir()
        shutil.copytree(data_root, backup / DATA, ignore=shutil.ignore_patterns(*SKIP_DATA_DIRS))
        if results_root is not None and (results_root / "system").is_dir():
            shutil.copytree(results_root / "system", backup / RESULTS / "system")
        # 레시피는 통째로 바꾼다 (이 PC에만 있는 더 높은 리비전이 남으면 그것이 '최신'으로 쓰이므로). 백업에 있음
        for old in (data_root / "recipes").rglob("*.json"):
            old.unlink()
        for folder in sorted((data_root / "recipes").glob("*/"), reverse=True):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        for name in manifest.files:
            parts = PurePosixPath(name).parts
            if parts[0] == DATA:
                dst = data_root.joinpath(*parts[1:])
            elif results_root is not None and len(parts) == 3 and parts[1] == "system":
                dst = results_root / "system" / parts[2]
            else:
                continue  # DB 등은 가져오지 않음
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, dst)
    return backup
