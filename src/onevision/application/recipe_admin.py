"""레시피 관리 (12/15 사용자: 검사 설정 → [레시피] 탭).

- 목록: recipes 폴더의 레시피마다 마지막 리비전 (scan_programs).
- 복사해서 새로 만들기: 고른 레시피 내용 그대로 새 ID의 r1. 프로그램 번호는 비움 (만들자마자 운전에 쓰이지 않게).
  기준 이미지 파일은 같이 씀 (파일은 바뀌지 않고 sha256으로 확인). 카메라 노출도 원본 값을 복사.
- 이름 바꾸기 / 프로그램 번호 지정 / 옛 리비전으로 되돌리기: 모두 새 리비전 파일로 저장 (옛 파일은 그대로).
  번호 지정은 그 번호를 쓰던 다른 레시피의 번호를 비운 새 리비전도 같이 쓴다 (한 번호에 레시피 하나).
- 되돌리기는 옛 리비전의 라인·기준 이미지·기준값을 쓰고, 이름과 프로그램 번호는 지금 것을 유지한다.
"""

import json
import re
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from onevision.application.program_list import FILE_NAME, ProgramEntry, scan_programs
from onevision.domain.errors import DomainError, ErrorCode
from onevision.engine.recipe import Registry
from onevision.storage.camera_settings import RECIPE_EXPOSURE_FILE
from onevision.storage.recipe_file import (
    RECIPE_ID,
    RecipeFile,
    load_recipe,
    next_revision,
    recipe_files,
    recipe_folder,
    save_recipe,
)

DESCRIPTION_MAX = 400  # 설명 칸이 끝없이 길어지지 않게 (앞 설명은 잘라 붙임)


@dataclass(frozen=True)
class Revision:
    revision: int
    path: Path
    modified: datetime
    recipe: RecipeFile | None
    error: str = ""


def _bad(text: str) -> DomainError:
    return DomainError(ErrorCode.INVALID_VALUE, text)


def _describe(text: str, before: str = "") -> str:
    out = text  # 날짜는 파일 저장 시각으로 보임 (리비전 기록 '저장' 칸)
    if before:
        out += f" / 이전: {before}"
    out = " ".join(out.split())  # 한 줄
    return out[:DESCRIPTION_MAX].strip()


def revisions(folder: Path, recipe_id: str, registry: Registry) -> list[Revision]:
    """그 레시피의 모든 리비전 (최신이 위). folder = recipes 폴더."""
    pattern = re.compile(rf"{re.escape(recipe_id)}\.r([1-9][0-9]*)\.json")
    found: list[Revision] = []
    for path in recipe_files(folder):
        m = pattern.fullmatch(path.name)
        if m is None:
            continue
        modified = datetime.fromtimestamp(path.stat().st_mtime)
        try:
            found.append(Revision(int(m.group(1)), path, modified, load_recipe(path, registry)))
        except (DomainError, OSError, UnicodeDecodeError) as e:
            found.append(Revision(int(m.group(1)), path, modified, None, str(e)))
    return sorted(found, key=lambda r: -r.revision)


def _latest(folder: Path, recipe_id: str, registry: Registry) -> RecipeFile:
    for r in revisions(folder, recipe_id, registry):
        if r.recipe is None:
            raise _bad(f"{r.path.name}을(를) 읽을 수 없음: {r.error}")
        return r.recipe
    raise _bad(f"레시피 없음: {recipe_id}")


def _save(recipe: RecipeFile, folder: Path, registry: Registry) -> Path:
    own = recipe_folder(folder, recipe.recipe_id)
    own.mkdir(parents=True, exist_ok=True)
    return save_recipe(replace(recipe, revision=next_revision(own, recipe.recipe_id)), registry, own)


def suggest_id(folder: Path, base: str) -> str:
    """새 레시피 ID 제안: 원본 ID + _copy, 겹치면 _copy2…"""
    taken = {m.group("id") for p in recipe_files(folder) if (m := FILE_NAME.fullmatch(p.name))}
    stem = f"{base}_copy"
    n = 1
    while (f"{stem}{n}" if n > 1 else stem) in taken:
        n += 1
    return f"{stem}{n}" if n > 1 else stem


def copy_recipe(
    source: ProgramEntry,
    new_id: str,
    new_name: str,
    recipes_root: Path,
    data_root: Path,
    registry: Registry,
    author: str = "관리자",
) -> Path:
    """고른 레시피 → 새 ID r1 (번호 없음). 노출도 복사."""
    new_id, new_name = new_id.strip(), " ".join(new_name.split())
    if not RECIPE_ID.fullmatch(new_id):
        raise _bad("레시피 ID는 영문·숫자·_·-만 쓸 수 있습니다.")
    if not new_name:
        raise _bad("레시피 이름을 입력하세요.")
    folder = recipes_root
    if any(FILE_NAME.fullmatch(p.name) and p.name.startswith(f"{new_id}.r") for p in recipe_files(folder)):
        raise _bad(f"같은 ID의 레시피가 이미 있음: {new_id}")
    if source.recipe is None:
        raise _bad(f"원본 레시피를 읽을 수 없음: {source.error}")
    recipe = replace(
        source.recipe,
        recipe_id=new_id,
        revision=1,
        name=new_name,
        program_no="",
        author=author,
        description=_describe(f"{source.recipe_id} r{source.revision}에서 복사"),
    )
    own = recipe_folder(folder, new_id)
    own.mkdir(parents=True, exist_ok=True)
    path = save_recipe(recipe, registry, own)
    copy_exposure(data_root, source.recipe_id, new_id)
    return path


def copy_exposure(data_root: Path, source_id: str, new_id: str) -> None:
    """devices/recipe_exposure.json: 카메라마다 원본 레시피 노출을 새 ID에도 (없으면 그대로)."""
    path = data_root / RECIPE_EXPOSURE_FILE
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, ValueError:
        return
    changed = False
    for values in data.values():
        if isinstance(values, dict) and source_id in values and new_id not in values:
            values[new_id] = values[source_id]
            changed = True
    if changed:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)


def rename(folder: Path, recipe_id: str, name: str, registry: Registry, author: str = "관리자") -> Path:
    name = " ".join(name.split())
    if not name:
        raise _bad("레시피 이름을 입력하세요.")
    recipe = _latest(folder, recipe_id, registry)
    if name == recipe.name:
        raise _bad("이름이 그대로입니다.")
    text = _describe(f"이름 바꿈 {recipe.name} → {name}", recipe.description)
    return _save(replace(recipe, name=name, author=author, description=text), folder, registry)


def assign(folder: Path, recipe_id: str, number: int, registry: Registry, author: str = "관리자") -> list[Path]:
    """recipe_id를 프로그램 number번으로. 그 번호를 쓰던 레시피는 번호를 비운 새 리비전. 쓴 파일들."""
    recipe = _latest(folder, recipe_id, registry)
    if recipe.program_no == str(number):
        raise _bad(f"이미 {number}번 레시피입니다.")
    written: list[Path] = []
    for entry in scan_programs(folder, registry):
        other = entry.recipe
        if other is None or other.recipe_id == recipe_id or other.program_no != str(number):
            continue
        text = _describe(f"{number}번 해제 ({recipe_id}로 바뀜)", other.description)
        written.append(_save(replace(other, program_no="", author=author, description=text), folder, registry))
    before = f"{recipe.program_no}번 → " if recipe.program_no else ""
    text = _describe(f"프로그램 번호 {before}{number}번 지정", recipe.description)
    written.append(_save(replace(recipe, program_no=str(number), author=author, description=text), folder, registry))
    return written


def unassign(folder: Path, recipe_id: str, registry: Registry, author: str = "관리자") -> Path:
    recipe = _latest(folder, recipe_id, registry)
    if not recipe.program_no:
        raise _bad("프로그램 번호가 없는 레시피입니다.")
    text = _describe(f"{recipe.program_no}번 해제", recipe.description)
    return _save(replace(recipe, program_no="", author=author, description=text), folder, registry)


def restore(folder: Path, recipe_id: str, revision: int, registry: Registry, author: str = "관리자") -> Path:
    """옛 리비전 내용(라인·기준 이미지·기준값)으로 새 리비전. 이름·번호는 지금 것."""
    current = _latest(folder, recipe_id, registry)
    old = next((r for r in revisions(folder, recipe_id, registry) if r.revision == revision), None)
    if old is None or old.recipe is None:
        raise _bad(f"r{revision}을(를) 읽을 수 없음{': ' + old.error if old else ''}")
    if revision == current.revision:
        raise _bad("지금 쓰는 리비전입니다.")
    text = _describe(f"r{revision}(으)로 되돌림 (r{current.revision} 대신)", old.recipe.description)
    recipe = replace(old.recipe, name=current.name, program_no=current.program_no, author=author, description=text)
    return _save(recipe, folder, registry)
