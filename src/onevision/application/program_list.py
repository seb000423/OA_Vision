"""검사 프로그램 목록 (시안 02 '검사 프로그램 목록', 명세서 메뉴 02 검사 프로그램 > 목록·상세).

레시피 폴더의 <레시피 ID>.r<리비전>.json 파일을 읽어 한 줄씩 만든다.
- 같은 ID는 가장 큰 리비전 하나만 보인다. 앞 리비전은 이전 버전 보관용이라 고르면 헷갈림.
- 읽다가 실패한 파일도 숨기지 않고 상태 '오류'와 사유로 보인다 (있는데 안 보이면 왜 없는지 모름).
- 수정일은 파일을 마지막으로 쓴 시각 (레시피 안에는 날짜를 적지 않음).
- 한 번 읽은 파일은 기억한다 (11/29): PLC 신호마다 프로그램 번호를 찾느라 폴더 레시피를 전부 다시 읽어
  검사 한 번에 약 0.45 s가 더 걸렸다. 파일 크기·수정 시각이 그대로면 다시 읽지 않는다.
  편집기 저장은 늘 새 리비전 파일이라 바로 새로 읽히고, 손으로 고친 파일도 수정 시각이 바뀌어 다시 읽힌다.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from onevision.domain.errors import DomainError, ErrorCode
from onevision.engine.recipe import Registry
from onevision.storage.recipe_file import RecipeFile, load_recipe, recipe_files

# 파일 위치 → ((수정 시각 ns, 크기), 레지스트리, 읽은 레시피 또는 못 읽은 사유). 위 설명 마지막 줄
_READ: dict[Path, tuple[tuple[int, int], Registry, RecipeFile | str]] = {}

FILE_NAME = re.compile(r"(?P<id>[A-Za-z0-9_-]+)\.r(?P<rev>[1-9][0-9]*)\.json")
STATUS_OK = "사용"  # 시안 02 상태 칸 글자
STATUS_ERROR = "오류"


@dataclass(frozen=True)
class ProgramEntry:
    """목록 한 줄. recipe가 None이면 파일을 못 읽은 것이고 error에 사유가 있다."""

    path: Path
    recipe_id: str
    revision: int
    modified: datetime
    recipe: RecipeFile | None
    error: str = ""

    @property
    def name(self) -> str:
        return self.recipe.name if self.recipe is not None else self.recipe_id

    @property
    def model(self) -> str:
        return self.recipe.model if self.recipe is not None else ""

    @property
    def status(self) -> str:
        return STATUS_OK if self.recipe is not None else STATUS_ERROR

    def matches(self, text: str) -> bool:
        """검색 칸: 이름·ID·모델명·품번·프로그램 번호에 글자가 들어 있으면 (대소문자 무시). 빈 글자면 전부."""
        text = text.strip().casefold()
        part, number = (self.recipe.part_number, self.recipe.program_no) if self.recipe is not None else ("", "")
        values = (self.name, self.recipe_id, self.model, part, number)
        return not text or any(text in v.casefold() for v in values)


def find_program(folder: Path, registry: Registry, number: int) -> ProgramEntry:
    """프로그램 번호 → 그 번호의 레시피 (폴더에서 각 ID의 마지막 리비전). PLC가 번호로 프로그램을 고를 때 (11/25).
    없으면 DomainError (어느 레시피인지 모르는 채 검사해 OK를 보내지 않게)."""
    for e in scan_programs(folder, registry):
        if e.recipe is not None and e.recipe.program_no == str(number):
            return e
    raise DomainError(ErrorCode.INVALID_VALUE, f"프로그램 번호 {number}번 검사 설정이 없음 ({folder})")


def scan_programs(folder: Path, registry: Registry) -> list[ProgramEntry]:
    """폴더의 레시피 파일 → 목록 (최근 수정한 것이 위). 폴더가 없으면 빈 목록."""
    if not folder.is_dir():
        return []
    latest: dict[str, tuple[int, Path]] = {}
    for path in recipe_files(folder):  # 12/15: 레시피마다 폴더 (예전처럼 바로 아래 파일도 읽음)
        m = FILE_NAME.fullmatch(path.name)
        if m is None:
            continue
        revision = int(m.group("rev"))
        if revision > latest.get(m.group("id"), (0, path))[0]:
            latest[m.group("id")] = (revision, path)
    entries = []
    for recipe_id, (revision, path) in latest.items():
        stat = path.stat()
        modified = datetime.fromtimestamp(stat.st_mtime)
        read = _read_recipe(path, registry, (stat.st_mtime_ns, stat.st_size))
        if isinstance(read, str):
            entries.append(ProgramEntry(path, recipe_id, revision, modified, None, read))
        else:
            entries.append(ProgramEntry(path, recipe_id, revision, modified, read))
    return sorted(entries, key=lambda e: (-e.modified.timestamp(), e.recipe_id))


def _read_recipe(path: Path, registry: Registry, stamp: tuple[int, int]) -> RecipeFile | str:
    """레시피 파일 읽기, 크기·수정 시각이 같으면 전에 읽은 것 그대로 (RecipeFile은 바뀌지 않는 값). 못 읽으면 사유."""
    known = _READ.get(path)
    if known is not None and known[0] == stamp and known[1] is registry:
        return known[2]
    read: RecipeFile | str
    try:
        read = load_recipe(path, registry)
    except (DomainError, OSError, UnicodeDecodeError) as e:
        read = str(e)
    _READ[path] = (stamp, registry, read)
    return read
