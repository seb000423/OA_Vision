"""검사 영상 자동 저장: 설정과 규칙 (DATA-002·006, 11/16 대표님: 폴더 지정·폴더 자동 생성 방식·사진 자동 카운터·
파일 이름 형식을 고객마다 바꿀 수 있게·OK/NG 저장 선택·프로그램 번호별 폴더).

- 무엇을: 안 함 / NG·ERROR만 / OK만 / 전체 / 샘플(OK는 N장마다 1장, NG·ERROR는 전부). 원본(PNG 무손실)·결과 그림(JPG).
- 어디에: 저장 폴더 \\ 폴더 형식 \\ 이름 형식. 형식은 {항목}과 글자로 사용자가 짠다 (TOKENS).
  예) 폴더 `{프로그램번호}_{프로그램명}\\{연}\\{월}\\{일}\\{판정}`, 이름 `{날짜}_{시각}_{카운터}_{판정}_{바코드}`
  · 값이 빈 항목(바코드 없음·번호 없음)은 빠지고 겹친 _ 는 하나로. 폴더 한 단이 통째로 비면 그 단은 만들지 않는다.
  · 이름에 {카운터}가 없으면 끝에 _{카운터}를 자동으로 붙인다 (같은 이름으로 덮어쓰지 않게).
- 카운터: 프로그램(레시피 ID)마다 따로 센다. 매일 1부터 / 계속 이어서. 마지막 번호는 카운터 파일에 적어 두어
  프로그램을 다시 켜도 이어진다. 그래도 같은 이름 파일이 있으면 저장 일꾼이 덮어쓰지 않고 실패로 알린다.
- 보관: 기간·용량 한도·경고 비율·한도에서 할 일·디스크 남은 공간·이력·로그 보관 기간. 값은 저장만 하고 사용량 표시·
  경고·정리는 다음 작업. 수치는 명세서가 '임의 확정하지 않는다'고 해 전부 임시 값(TEMPORARY) — 대표님 확인 전.
- 판정 이유 (11/30): 사진을 저장할 때 왜 그 판정인지 글 파일(.txt)도 저장 폴더\\reasons\\ 아래 사진과 같은 폴더
  구조·같은 이름으로 남긴다 (사진 폴더와 따로 모아 관리).
- 검사를 멈추지 않는다: 파일 쓰기는 따로 도는 저장 일꾼(storage/image_writer.py)이 하고, 대기열이 차면 그 장만 건너뛴다.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, datetime
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np
import numpy.typing as npt

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.status import Judgment
from onevision.storage.image_writer import ImageJob, ImageWriter
from onevision.storage.recipe_file import RecipeFile

SAVE_MODES = {
    "none": "안 함",
    "ng": "NG·ERROR만",
    "ok": "OK만",
    "all": "전체",
    "sample": "샘플 (OK는 N장마다 1장)",
}
AT_LIMIT = {"stop": "저장 멈추고 경보 (사용자가 정리)", "delete": "오래된 것부터 자동 삭제 (OK 먼저)"}
COUNTER_RESETS = {"day": "매일 1부터", "never": "계속 이어서"}
# 형식에 쓸 수 있는 항목 → 설명 (화면 안내에 그대로 보임)
TOKENS = {
    "날짜": "연월일 8자리 (20261117)",
    "시각": "시분초 6자리 (132510)",
    "연": "4자리",
    "월": "2자리",
    "일": "2자리",
    "카운터": "자동 번호 (자릿수는 설정)",
    "판정": "OK·NG·ERROR",
    "바코드": "제품 ID (없으면 빠짐)",
    "프로그램번호": "검사 프로그램 정보의 번호 (없으면 빠짐)",
    "프로그램명": "검사 프로그램 이름",
    "레시피ID": "검사 설정 파일 이름의 ID",
    "모델": "모델명 (없으면 빠짐)",
    "품번": "품번 (없으면 빠짐)",
}
TOKEN = re.compile(r"\{([^{}]*)\}")
LITERAL = re.compile(r"[0-9A-Za-z가-힣 ._()\[\]-]*")  # 형식 안 직접 쓰는 글자로 허용 (윈도우 파일 이름에 안전)
SAFE = re.compile(r"[^0-9A-Za-z가-힣._-]+")  # 항목 값 안 못 쓰는 글자 → _
PATTERN_MAX = 200
RESULT_SUFFIX = "_result.jpg"
REASON_DIR = "reasons"  # 판정 이유 글을 모으는 폴더 (저장 폴더 바로 아래)
REASON_SUFFIX = ".txt"
JUDGMENT_COLORS = {Judgment.OK: (235, 99, 37), Judgment.NG: (38, 38, 220)}  # BGR: 파랑·빨강 (화면 판정 색)
OTHER_COLOR = (11, 158, 245)  # 주황 (ERROR 등)


def _bad(message: str) -> DomainError:
    return DomainError(ErrorCode.INVALID_CONFIG, message)


def check_pattern(pattern: str, label: str, folder: bool) -> None:
    """형식 확인: 아는 항목만, 허용 글자만, 이름에는 폴더 구분(\\ /) 없음, 폴더에는 '..' 없음."""
    if len(pattern) > PATTERN_MAX:
        raise _bad(f"{label}: {PATTERN_MAX}자 이하")
    for name in TOKEN.findall(pattern):
        if name not in TOKENS:
            raise _bad(f"{label}: 모르는 항목 {{{name}}} (쓸 수 있는 것: {', '.join(TOKENS)})")
    rest = TOKEN.sub("", pattern)
    parts = re.split(r"[\\/]", rest) if folder else [rest]
    if not folder and ("\\" in rest or "/" in rest):
        raise _bad(f"{label}: 파일 이름에는 \\ / 를 쓸 수 없음 (폴더는 폴더 형식에)")
    for part in parts:
        if not LITERAL.fullmatch(part):
            bad = sorted({c for c in part if not LITERAL.fullmatch(c)})
            raise _bad(f"{label}: 쓸 수 없는 글자 {' '.join(bad)} (한글·영문·숫자·공백·_ - . ( ) [ ]만)")
    if folder and any(p.strip() == ".." for p in re.split(r"[\\/]", pattern)):
        raise _bad(f"{label}: '..'는 쓸 수 없음 (저장 폴더 밖으로 나가지 않게)")


@dataclass(frozen=True)
class StorageSettings:
    mode: str = "ng"
    sample_every: int = 100
    save_original: bool = True
    save_result: bool = True
    folder: str = ""  # 비우면 결과 폴더\images
    folder_pattern: str = "{프로그램번호}_{프로그램명}\\{연}\\{월}\\{일}\\{판정}"
    name_pattern: str = "{날짜}_{시각}_{카운터}_{판정}_{바코드}"
    counter_digits: int = 4
    counter_reset: str = "day"
    image_days: int = 90
    image_limit_gb: float = 100.0
    warn_percent: int = 80
    at_limit: str = "stop"  # 대표님 답 전까지는 사용자 확인 없이 지우지 않음
    free_min_gb: float = 20.0
    history_days: int = 1095
    log_days: int = 365

    # 근거 없이 정한 임시 값 (11/17, 대표님·현장 확인 전). 화면에 '임시'로 표시한다
    TEMPORARY: ClassVar[tuple[str, ...]] = (
        "mode",
        "sample_every",
        "image_days",
        "image_limit_gb",
        "warn_percent",
        "at_limit",
        "free_min_gb",
        "history_days",
        "log_days",
    )
    RANGES: ClassVar[dict[str, tuple[float, float]]] = {
        "sample_every": (1, 10000),
        "counter_digits": (1, 9),
        "image_days": (1, 3650),
        "image_limit_gb": (1, 100000),
        "warn_percent": (50, 99),
        "free_min_gb": (1, 10000),
        "history_days": (1, 36500),
        "log_days": (1, 3650),
    }

    def __post_init__(self) -> None:
        if self.mode not in SAVE_MODES:
            raise _bad(f"저장 조건이 다름: {self.mode!r}")
        if self.at_limit not in AT_LIMIT:
            raise _bad(f"한도에서 할 일이 다름: {self.at_limit!r}")
        if self.counter_reset not in COUNTER_RESETS:
            raise _bad(f"카운터 다시 시작이 다름: {self.counter_reset!r}")
        for name, (low, high) in self.RANGES.items():
            value = getattr(self, name)
            if not low <= value <= high:
                raise _bad(f"{name} = {value}: {low:g}~{high:g} 밖")
        check_pattern(self.folder_pattern, "폴더 형식", folder=True)
        check_pattern(self.name_pattern, "파일 이름 형식", folder=False)

    @property
    def full_name_pattern(self) -> str:
        """{카운터}가 없으면 끝에 자동으로 붙인 이름 형식."""
        return self.name_pattern if "{카운터}" in self.name_pattern else f"{self.name_pattern}_{{카운터}}"

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @staticmethod
    def from_dict(data: Mapping[str, object]) -> StorageSettings:
        """저장 파일 값 → 설정. 없는 값은 기본값, 모르는 값은 무시, 모양이 다르면 INVALID_CONFIG."""
        base = StorageSettings()
        values: dict[str, object] = {}
        try:
            for f in fields(StorageSettings):
                default = getattr(base, f.name)
                raw = data.get(f.name, default)
                if isinstance(default, bool):
                    if not isinstance(raw, bool):
                        raise ValueError(f"{f.name}는 참/거짓")
                    values[f.name] = raw
                else:
                    values[f.name] = type(default)(str(raw))
        except ValueError as e:
            raise _bad(f"영상 저장 설정 형식이 다름: {e}") from e
        return replace(base, **values)  # type: ignore[arg-type]

    def wants(self, judgment: Judgment, ok_seen: int) -> bool:
        """이 판정을 저장할지. ok_seen: 지금까지 본 OK 수 (이번 것 포함, 샘플용)."""
        ok = judgment is Judgment.OK
        if self.mode == "none":
            return False
        if self.mode == "ok":
            return ok
        if self.mode == "all" or not ok:
            return True
        return self.mode == "sample" and ok_seen % self.sample_every == 1 % self.sample_every


@dataclass(frozen=True)
class ProgramTag:
    """저장 폴더·이름에 쓰는 검사 프로그램 정보."""

    recipe_id: str
    name: str
    program_no: str = ""
    model: str = ""
    part_number: str = ""

    @staticmethod
    def of(recipe: RecipeFile) -> ProgramTag:
        return ProgramTag(recipe.recipe_id, recipe.name, recipe.program_no, recipe.model, recipe.part_number)


def program_folder_name(program: ProgramTag) -> str:
    """프로그램별 폴더 이름 '{프로그램번호}_{프로그램명}' (예: 2_도포_끊김_검사_단면).
    운전 자동 저장 기본 폴더와 같은 모양. 번호·이름이 없으면 레시피 ID."""
    return fill("{프로그램번호}_{프로그램명}", {"프로그램번호": program.program_no, "프로그램명": program.name}) or (
        program.recipe_id
    )


EXAMPLE_PROGRAM = ProgramTag("coating_1113", "도포검사", "1", "A100", "P-01")  # 화면 예시용


def _values(
    program: ProgramTag, at: datetime, judgment: Judgment, barcode: str | None, number: int, digits: int
) -> dict[str, str]:
    return {
        "날짜": f"{at:%Y%m%d}",
        "시각": f"{at:%H%M%S}",
        "연": f"{at:%Y}",
        "월": f"{at:%m}",
        "일": f"{at:%d}",
        "카운터": f"{number:0{digits}d}",
        "판정": str(judgment),
        "바코드": barcode or "",
        "프로그램번호": program.program_no,
        "프로그램명": program.name,
        "레시피ID": program.recipe_id,
        "모델": program.model,
        "품번": program.part_number,
    }


def fill(pattern: str, values: Mapping[str, str]) -> str:
    """형식에 값을 넣는다. 값 안 못 쓰는 글자는 _, 빈 값은 빠지고 겹친 _ 는 하나, 앞뒤 _ - . 공백은 뗀다."""
    text = TOKEN.sub(lambda m: SAFE.sub("_", values[m.group(1)]).strip("._"), pattern)
    return re.sub(r"_{2,}", "_", text).strip("_-. ")


def relative_target(
    settings: StorageSettings,
    program: ProgramTag,
    at: datetime,
    judgment: Judgment,
    barcode: str | None,
    number: int,
) -> tuple[Path, str]:
    """(저장 폴더 아래 폴더, 확장자 뺀 파일 이름)."""
    values = _values(program, at, judgment, barcode, number, settings.counter_digits)
    parts = [fill(p, values) for p in re.split(r"[\\/]", settings.folder_pattern)]
    folder = Path(*[p for p in parts if p]) if any(parts) else Path()
    return folder, fill(settings.full_name_pattern, values) or "_"


def example_path(
    settings: StorageSettings, root: Path, at: datetime, program: ProgramTag | None = None, number: int = 1
) -> Path:
    """화면 예시: 그 프로그램(없으면 예시 프로그램)의 다음 NG 사진 (바코드 없음, number = 다음 카운터)."""
    folder, stem = relative_target(settings, program or EXAMPLE_PROGRAM, at, Judgment.NG, None, number)
    return root / folder / f"{stem}.png"


def result_picture(
    image: npt.NDArray[np.uint8],
    judgment: Judgment,
    boxes: tuple[tuple[float, float, float, float, float], ...] = (),
    picture: npt.NDArray[np.uint8] | None = None,
) -> npt.NDArray[np.uint8]:
    """결과 그림: 검사 결과 그림(도포 확인 그림 등)이 있으면 그것, 없으면 원본에 ROI 상자. 왼쪽 위에 판정.
    boxes: ROI (가운데 x, y, 폭, 높이, 각도°), 원본 픽셀."""
    base = picture if picture is not None else image
    out = cv2.cvtColor(base, cv2.COLOR_GRAY2BGR) if base.ndim == 2 else base.copy()
    color = JUDGMENT_COLORS.get(judgment, OTHER_COLOR)
    if picture is None:
        for cx, cy, w, h, angle in boxes:
            corners = cv2.boxPoints(((cx, cy), (w, h), angle)).astype(np.int32)
            cv2.polylines(out, [corners], True, color, 3)
    scale = max(out.shape[1] / 1000, 1.0)
    cv2.putText(out, str(judgment), (int(20 * scale), int(60 * scale)), cv2.FONT_HERSHEY_SIMPLEX, 2 * scale, color, 4)
    return out.astype(np.uint8)


@dataclass(frozen=True)
class Saved:
    original: Path | None  # 저장한 원본 (사진 폴더 입력이면 원본이 이미 있어 None)
    result: Path | None
    reason: Path | None = None  # 판정 이유 글 (저장 폴더\reasons\ 아래 사진과 같은 폴더 구조·같은 이름)


def reason_path(root: Path, folder: Path, stem: str) -> Path:
    """판정 이유 글 파일: 사진 폴더와 따로 모아 관리하도록 저장 폴더 바로 아래 reasons\\ 에,
    사진과 같은 하위 폴더(프로그램\\연\\월\\일\\판정)·같은 이름으로 (11/30 사용자: 다른 폴더에 저장해 관리)."""
    return root / REASON_DIR / folder / f"{stem}{REASON_SUFFIX}"


class Counters:
    """프로그램(레시피 ID)마다 카운터. data: {레시피 ID: {"day": "YYYY-MM-DD", "last": 번호}}.
    store: 바뀔 때마다 부름 (카운터 파일에 쓰기, 없으면 메모리에만)."""

    def __init__(
        self, data: Mapping[str, object] | None = None, store: Callable[[dict[str, object]], None] | None = None
    ) -> None:
        self._data: dict[str, dict[str, object]] = {}
        for key, value in (data or {}).items():
            if isinstance(value, dict) and isinstance(value.get("last"), int) and isinstance(value.get("day"), str):
                self._data[key] = {"day": value["day"], "last": value["last"]}
        self._store = store

    def peek(self, recipe_id: str, day: date, reset: str) -> int:
        """다음에 붙을 번호 (세지는 않음, 화면 예시용)."""
        entry = self._data.get(recipe_id, {"day": "", "last": 0})
        last = entry["last"] if isinstance(entry["last"], int) else 0
        return 1 if reset == "day" and entry["day"] != day.isoformat() else last + 1

    def next(self, recipe_id: str, day: date, reset: str) -> int:
        number = self.peek(recipe_id, day, reset)
        self._data[recipe_id] = {"day": day.isoformat(), "last": number}
        if self._store is not None:
            self._store(dict(self._data))
        return number


class ImageSaver:
    """검사마다 저장할지 정하고 파일 이름을 붙여 저장 일꾼에 넘긴다 (메인 스레드에서 부름)."""

    def __init__(
        self, settings: StorageSettings, root: Path, writer: ImageWriter, counters: Counters | None = None
    ) -> None:
        self.settings = settings
        self.root = root
        self.writer = writer
        self.counters = counters if counters is not None else Counters()
        self.paused = False  # 한도 도달·저장 멈춤 (정리 작업에서 켬)
        self._ok_seen = 0

    def update(self, settings: StorageSettings, root: Path) -> None:
        self.settings, self.root = settings, root

    def save(
        self,
        image: npt.NDArray[np.uint8],
        judgment: Judgment,
        program: ProgramTag,
        at: datetime,
        barcode: str | None,
        from_file: bool,
        picture: Callable[[], npt.NDArray[np.uint8]],
        reason: Callable[[Path | None], str] | None = None,
    ) -> Saved | None:
        """저장하지 않으면 None. 대기열이 찼으면 DomainError (검사는 계속, 부른 쪽이 알람).
        at: 이 PC 시각. from_file: 사진 폴더 입력 (원본이 이미 있어 결과 그림만). picture: 결과 그림 만들기.
        reason: 판정 이유 글 만들기 (받는 값 = 저장할 원본, 사진 폴더 입력이면 None). 사진을 저장할 때만 함께 저장."""
        s = self.settings
        if judgment is Judgment.OK:
            self._ok_seen += 1
        if self.paused or not s.wants(judgment, self._ok_seen):
            return None
        want_original = s.save_original and not from_file
        if not (want_original or s.save_result):
            return None
        number = self.counters.next(program.recipe_id, at.date(), s.counter_reset)
        folder, stem = relative_target(s, program, at, judgment, barcode, number)
        target = self.root / folder
        original = target / f"{stem}.png" if want_original else None
        result = target / f"{stem}{RESULT_SUFFIX}" if s.save_result else None
        items = []
        if original is not None:
            items.append((original, image))
        if result is not None:
            items.append((result, picture()))
        why = reason_path(self.root, folder, stem) if reason is not None else None
        texts = ((why, reason(original)),) if why is not None and reason is not None else ()
        if not self.writer.submit(ImageJob(tuple(items), texts)):
            raise DomainError(ErrorCode.INTERNAL, f"영상 저장 대기열이 가득 차 이번 검사 영상은 건너뜀 ({stem})")
        return Saved(original, result, why)
