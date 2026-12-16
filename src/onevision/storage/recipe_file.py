"""레시피 파일 저장·불러오기 (개발계획 7장, FLOW-006, D08).

형식은 JSON이다 (pickle 금지). 맨 위 schema·schema_version으로 형식을 알아본다.
- 저장할 때 모든 파라미터를 기본값까지 빠짐없이 적는다 → 나중에 도구 기본값이 바뀌어도 예전 레시피는 그대로 돈다.
- 불러올 때 엄격하게 확인한다. 모르는(미래) 스키마, 빠지거나 모르는 필드, 빠진 파라미터, 도구 설정 버전 불일치,
  자원 영상 해시 불일치는 거절한다. 빠진 값을 기본값으로 채우지 않는다.
- 리비전마다 파일을 따로 둔다 (<레시피 ID>.r<리비전>.json). 있는 파일은 덮어쓰지 않는다 = 이전 버전 보관.
- 임시 파일에 다 쓰고 디스크에 내린 뒤 이름을 바꾼다 → 쓰다가 꺼져도 반쯤 쓴 레시피 파일이 남지 않는다.

자원 영상(흰 종이 기준 영상 등)은 파일에 넣지 않고 데이터 폴더 기준 경로와 sha256만 적는다.
"""

import json
import os
import re
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import cv2
import numpy as np

from onevision.domain.ai_model import AnomalyModel
from onevision.domain.calibration import Calibration, Method, PixelScale
from onevision.domain.errors import DomainError, ErrorCode, NotSupportedError
from onevision.domain.frame import PixelFormat
from onevision.domain.geometry import IMAGE_FRAME, BeadPath, PartRegion, PathSegment, RectROI
from onevision.domain.tool import PortType
from onevision.engine.recipe import Recipe, Registry, Step, compile_recipe, resource_port_type
from onevision.storage.ai_model_file import ModelRef
from onevision.storage.calibration_file import CalibrationRef
from onevision.storage.dataset import file_sha256, is_relative_data_path

SCHEMA = "onevision.recipe"
# 2: 이름(name) 추가, 3: 모델명·품번·설명·작성자 추가 (11/11, 기능명세서 레시피 '이름·설명·모델·품번 등록'
#    + 시안 02 목록의 모델명 칸). 1·2도 읽음 (없는 칸은 빈 글자)
# 4: 자원 종류 AI 모델(ai_model) 추가 (11/12, 결정 0003). 1~3도 읽음 (AI 모델 자원은 4부터만)
# 5: 프로그램 번호(program_no) 추가 (11/17, 11/16 대표님: 영상 저장 경로를 프로그램 번호별 폴더로). 1~4도 읽음 (빈 글자)
# 6: 자원 종류 픽셀/mm 보정(calibration) 추가 (11/19, CAL-001). 1~5도 읽음 (보정 자원은 6부터만)
# 7: 도포 경로 띠의 구간별 최소 폭 (11/23). 8: 도포 경로의 도포 금지 영역 (11/23).
#    예전 파일도 읽음 (그 칸은 그 버전부터만)
# 9: 도포 경로 띠(라인)별 판정 기준 (12/12, vision_개선). 1~8도 읽음 (라인 기준 칸은 9부터만)
SCHEMA_VERSION = 10
CALIBRATION_SINCE = 6
MIN_WIDTHS_SINCE = 7  # 도포 경로 띠의 구간별 최소 폭 (11/23). 없는 띠는 예전처럼 안 적음
KEEP_OUT_SINCE = 8  # 도포 경로의 도포 금지 영역 (11/23). 없는 경로는 예전처럼 안 적음
LINE_CRITERIA_SINCE = 9  # 띠(라인)별 판정 기준 (12/12). 정하지 않은 띠는 예전처럼 안 적음
PART_REGION_SINCE = 10  # 정렬 부품 영역 (12/16). 없는 레시피는 예전처럼 안 적음
AI_MODEL_SINCE = 4
PROGRAM_NO_SINCE = 5
INFO_FIELDS = {"model": "모델명", "part_number": "품번", "description": "설명", "author": "작성자"}  # 레시피 정보 칸
PROGRAM_NO_LABEL = "프로그램 번호"
PROGRAM_NO = re.compile(r"[1-9][0-9]{0,3}")  # 비우거나 1~9999 (앞자리 0 없이: '01'과 '1'이 다른 번호가 되지 않게)
RECIPE_ID = re.compile(r"[A-Za-z0-9_-]+")  # 파일 이름에 그대로 쓰므로 영문·숫자·_·-만
_SEGMENT_KEYS = ("x1", "y1", "x2", "y2", "width")  # 도포 경로 띠 하나의 필드 (PathSegment 순서)
_LINE_LIMIT_KEYS = ("line_ok_min", "line_drop_max", "gap_max")  # 띠별 판정 기준 (없으면 도구 공통 값)
_RECT_KEYS = ("cx", "cy", "width", "height", "angle_deg")  # 사각형 하나의 필드 (RectROI 순서)
READ_FLAGS = {PixelFormat.MONO8: cv2.IMREAD_GRAYSCALE, PixelFormat.BGR8: cv2.IMREAD_COLOR}
REFERENCE_DIR = "references"  # 편집기에서 '기준 영상 등록'으로 저장하는 데이터 폴더 안 폴더


def _bad(message: str) -> DomainError:
    return DomainError(ErrorCode.INVALID_CONFIG, message)


@dataclass(frozen=True)
class ImageRef:
    """레시피가 쓰는 영상 파일. 경로는 데이터 폴더 기준 상대 경로 (/ 구분)."""

    path: str
    sha256: str
    pixel_format: PixelFormat

    def __post_init__(self) -> None:
        if not is_relative_data_path(self.path):
            raise _bad(f"영상 경로는 데이터 폴더 기준 상대 경로여야 함: {self.path}")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise _bad(f"{self.path}: sha256이 64자리 소문자 16진수가 아님")
        if self.pixel_format not in READ_FLAGS:
            raise _bad(f"{self.path}: 자원 영상은 MONO8·BGR8만 가능 ({self.pixel_format})")

    def read(self, data_root: Path) -> np.ndarray:
        path = data_root / self.path
        if not path.is_file():
            raise DomainError(ErrorCode.INPUT_MISSING, f"검사 설정이 쓰는 영상이 없음: {self.path}")
        if file_sha256(path) != self.sha256:
            raise _bad(f"검사 설정이 쓰는 영상의 해시가 다름 (파일이 바뀜): {self.path}")
        # cv2.imread는 Windows에서 한글 경로를 못 읽어서 바이트로 읽은 뒤 푼다 (FileCamera와 같은 방법)
        image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), READ_FLAGS[self.pixel_format])
        if image is None:
            raise _bad(f"검사 설정이 쓰는 영상을 풀 수 없음: {self.path}")
        return image


Resource = RectROI | BeadPath | PartRegion | ImageRef | ModelRef | CalibrationRef
FILE_REFS = (ImageRef, ModelRef, CalibrationRef)  # 파일에서 읽어 오는 자원 (레시피에는 경로·해시만)


def resource_type(r: Resource) -> PortType:
    """파일에 적힌 자원의 입력 형식 (편집기 입력 후보·연결 확인용). 영상 파일 → Image, AI 모델 → Model."""
    if isinstance(r, ModelRef):
        return PortType.MODEL
    if isinstance(r, CalibrationRef):
        return PortType.CALIBRATION
    return PortType.IMAGE if isinstance(r, ImageRef) else resource_port_type(r)


def _placeholder_model(ref: ModelRef) -> AnomalyModel:
    """연결 확인용 모델 자리 (파일을 읽지 않음). 실행하면 미지원 오류."""

    def never(_image: object) -> tuple[float, object]:
        raise NotSupportedError("연결 확인용 AI 모델 자리는 실행할 수 없음")

    return AnomalyModel(ref.sha256, 1, 1, (0, 0, 1, 1), 0.0, 0.0, 1.0, never)  # type: ignore[arg-type]


def _one_line(value: object) -> bool:
    return isinstance(value, str) and not any(c in value for c in "\r\n\t")


@dataclass(frozen=True)
class RecipeFile:
    """파일에 적힌 그대로의 레시피. build()로 영상을 읽어 실행용 Recipe를 만든다."""

    recipe_id: str
    revision: int
    steps: tuple[Step, ...]
    resources: Mapping[str, Resource]
    name: str  # 화면에 보이는 이름 (한글 가능). ID는 파일 이름이라 영문만
    # 레시피 정보 (비어도 됨). 작성자 = 이 리비전을 저장한 작업자 (.env의 작업자 이름)
    model: str = ""
    part_number: str = ""
    description: str = ""
    author: str = ""
    program_no: str = ""  # 프로그램 번호 (비어도 됨). PLC가 번호로 프로그램을 고를 때·영상 저장 폴더에 씀

    def __post_init__(self) -> None:
        if not RECIPE_ID.fullmatch(self.recipe_id):
            raise _bad(f"검사 설정 ID는 영문·숫자·_·-만 가능: {self.recipe_id!r}")
        if not _one_line(self.name) or not self.name.strip():
            raise _bad(f"검사 설정 이름은 비어 있지 않은 한 줄 글자여야 함: {self.name!r}")
        for key, label in INFO_FIELDS.items():
            value = getattr(self, key)
            if not _one_line(value) or value != value.strip():
                raise _bad(f"{label}: 앞뒤 빈칸 없는 한 줄 글자여야 함 ({value!r})")
        if self.program_no and not PROGRAM_NO.fullmatch(self.program_no):
            raise _bad(f"{PROGRAM_NO_LABEL}: 비우거나 1~9999 숫자 ({self.program_no!r})")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 1:
            raise _bad(f"버전은 1 이상 정수: {self.revision!r}")
        object.__setattr__(self, "steps", tuple(self.steps))
        for name, r in self.resources.items():
            if not isinstance(r, (RectROI, PartRegion, BeadPath, *FILE_REFS)):
                raise _bad(f"자원 {name}: ROI·부품 영역·도포 경로·영상 파일·AI 모델·보정만 가능 ({type(r).__name__})")
        object.__setattr__(self, "resources", MappingProxyType(dict(self.resources)))

    @property
    def file_name(self) -> str:
        return f"{self.recipe_id}.r{self.revision}.json"

    def build(self, data_root: Path) -> Recipe:
        resources = {n: r.read(data_root) if isinstance(r, FILE_REFS) else r for n, r in self.resources.items()}
        return Recipe(self.recipe_id, self.revision, self.steps, resources)


# ---------- 저장 ----------


def _resource_doc(r: Resource) -> dict[str, object]:
    if isinstance(r, ImageRef):
        return {"type": "image", "path": r.path, "sha256": r.sha256, "pixel_format": str(r.pixel_format)}
    if isinstance(r, ModelRef):
        return {"type": "ai_model", "path": r.path, "sha256": r.sha256}
    if isinstance(r, CalibrationRef):
        return {"type": "calibration", "path": r.path, "sha256": r.sha256}
    if r.frame != IMAGE_FRAME:
        raise DomainError(ErrorCode.NOT_SUPPORTED, f"영상 좌표계가 아닌 ROI 저장은 아직 미지원 ({r.frame.frame_id})")
    if isinstance(r, PartRegion):
        return {
            "type": "part_region",
            "frame": IMAGE_FRAME.frame_id,
            "outer": [[float(x), float(y)] for x, y in r.outer],
            "holes": [[[float(x), float(y)] for x, y in h] for h in r.holes],
        }
    if isinstance(r, BeadPath):
        # ROI와 같이 실수로 적는다 (저장 전 왕복 확인이 같게 나오도록)
        segments: list[dict[str, object]] = []
        for s in r.segments:
            item: dict[str, object] = {k: float(getattr(s, k)) for k in _SEGMENT_KEYS}
            if s.min_widths:
                item["min_widths"] = [float(v) for v in s.min_widths]
            for k in _LINE_LIMIT_KEYS:
                value = getattr(s, k)
                if value is not None:
                    item[k] = float(value)
            if not s.inspect:
                item["inspect"] = False
            segments.append(item)
        path: dict[str, object] = {"type": "bead_path", "frame": IMAGE_FRAME.frame_id, "segments": segments}
        if r.keep_out:
            path["keep_out"] = [_rect_numbers(k) for k in r.keep_out]
        return path
    return {"type": "rect_roi", "frame": IMAGE_FRAME.frame_id, **_rect_numbers(r)}


def _rect_numbers(r: RectROI) -> dict[str, object]:
    # 정수로 만든 ROI도 실수로 적는다 (다시 읽으면 실수가 되므로, 저장 전 왕복 확인이 같게 나오도록)
    return {k: float(getattr(r, k)) for k in _RECT_KEYS}


def to_document(recipe: RecipeFile, registry: Registry) -> dict[str, object]:
    steps = []
    for step in recipe.steps:
        factory = registry.get(step.tool_type_id)
        if factory is None:
            raise _bad(f"{step.node_id}: 등록되지 않은 도구 {step.tool_type_id}")
        spec = factory().spec
        steps.append(
            {
                "node_id": step.node_id,
                "tool_type_id": step.tool_type_id,
                "api_version": spec.api_version,
                "config_version": spec.config_version,
                "config": spec.validate(step.config),  # 기본값까지 모두 적는다
                "inputs": dict(step.inputs),
            }
        )
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "recipe_id": recipe.recipe_id,
        "name": recipe.name,
        **{key: getattr(recipe, key) for key in INFO_FIELDS},
        "program_no": recipe.program_no,
        "revision": recipe.revision,
        "steps": steps,
        "resources": {name: _resource_doc(r) for name, r in recipe.resources.items()},
    }


def dumps(recipe: RecipeFile, registry: Registry) -> str:
    return json.dumps(to_document(recipe, registry), ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def check_connections(recipe: RecipeFile, registry: Registry, allow_empty: bool = False) -> None:
    """영상·모델을 읽지 않고 실행 전 검증(도구·설정·입력 연결)을 한다. 영상 자리에는 1×1 영상, 모델 자리에는
    실행할 수 없는 모델 자리를 둔다. allow_empty: 단계 없는 검사 설정도 통과 (새 검사 설정 r1만)."""
    placeholder = np.zeros((1, 1), np.uint8)
    resources: dict[str, object] = {}
    for n, r in recipe.resources.items():
        if isinstance(r, ImageRef):
            resources[n] = placeholder
        elif isinstance(r, ModelRef):
            resources[n] = _placeholder_model(r)
        elif isinstance(r, CalibrationRef):  # 연결 확인만 (값은 실행 때 파일에서)
            resources[n] = Calibration("확인용@0", PixelScale(1.0, Method.MANUAL, (1, 1)))
        else:
            resources[n] = r
    compile_recipe(Recipe(recipe.recipe_id, recipe.revision, recipe.steps, resources), registry, allow_empty)


def recipe_folder(recipes_root: Path, recipe_id: str) -> Path:
    """레시피마다 폴더 (12/15 사용자): recipes/<ID>/<ID>.r1.json, r2…"""
    return recipes_root / recipe_id


def recipe_files(recipes_root: Path) -> list[Path]:
    """recipes 폴더의 레시피 파일: 레시피 폴더 안 + (옮기기 전) 바로 아래 파일."""
    if not recipes_root.is_dir():
        return []
    found: list[Path] = []
    for item in recipes_root.iterdir():
        if item.is_dir() and not item.name.startswith(("_", ".")):
            found += [p for p in item.iterdir() if p.is_file() and p.suffix == ".json"]
        elif item.is_file() and item.suffix == ".json":
            found.append(item)
    return found


def find_revision_file(recipes_root: Path, recipe_id: str, revision: int) -> Path:
    """<ID>.r<n>.json 위치 (레시피 폴더 안, 없으면 예전처럼 바로 아래)."""
    name = f"{recipe_id}.r{revision}.json"
    inside = recipe_folder(recipes_root, recipe_id) / name
    return inside if inside.is_file() or not (recipes_root / name).is_file() else recipes_root / name


def move_into_folders(recipes_root: Path) -> list[str]:
    """recipes 바로 아래 <ID>.r<n>.json → recipes/<ID>/ 로 옮김 (내용 그대로). 옮긴 파일 이름들.
    같은 이름이 이미 폴더에 있으면 옮기지 않는다 (덮어쓰지 않음)."""
    pattern = re.compile(r"([A-Za-z0-9_-]+)\.r[1-9][0-9]*\.json")
    moved: list[str] = []
    if not recipes_root.is_dir():
        return moved
    for path in sorted(recipes_root.iterdir()):
        m = pattern.fullmatch(path.name)
        if m is None or not path.is_file():
            continue
        target = recipe_folder(recipes_root, m.group(1)) / path.name
        if target.exists():
            continue
        target.parent.mkdir(exist_ok=True)
        os.replace(path, target)
        moved.append(path.name)
    return moved


def next_revision(folder: Path, recipe_id: str) -> int:
    """폴더에 있는 <레시피 ID>.r<n>.json 중 가장 큰 n + 1 (없으면 1). 앞서 저장한 리비전을 건너뛰어 덮어쓰지 않게.
    folder가 recipes 전체여도 레시피 폴더 안까지 본다 (어느 쪽을 줘도 같은 번호)."""
    pattern = re.compile(rf"{re.escape(recipe_id)}\.r([1-9][0-9]*)\.json")
    places = [folder, folder / recipe_id, folder.parent] if folder.name == recipe_id else [folder, folder / recipe_id]
    files = [p for place in places if place.is_dir() for p in place.iterdir()]
    found = [int(m.group(1)) for p in files if (m := pattern.fullmatch(p.name))]
    return max(found, default=0) + 1


def save_recipe(recipe: RecipeFile, registry: Registry, folder: Path, allow_empty: bool = False) -> Path:
    """새 리비전 파일로 저장한다. 같은 리비전 파일이 있으면 덮어쓰지 않고 거절한다.
    allow_empty: 단계 없이 저장 (검사 프로그램 [신규]만. 편집기 저장은 도구가 하나 이상 있어야 함)."""
    check_connections(recipe, registry, allow_empty)
    text = dumps(recipe, registry)
    if dumps(loads(text, registry), registry) != text:  # 다시 읽어 같은 내용이 되는지 확인한 뒤에 쓴다
        raise DomainError(ErrorCode.INTERNAL, f"{recipe.file_name}: 저장할 내용을 다시 읽은 결과가 다름")
    target = folder / recipe.file_name
    if target.exists():
        raise _bad(f"{target.name}가 이미 있음 (이전 버전은 덮어쓰지 않음, 버전을 올려 저장)")
    fd, tmp_name = tempfile.mkstemp(dir=folder, prefix=f".{recipe.file_name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


# ---------- 불러오기 ----------


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise _bad(f"같은 키가 두 번 있음: {sorted({k for k in keys if keys.count(k) > 1})}")
    return dict(pairs)


def _reject_constant(name: str) -> object:
    raise _bad(f"JSON에 {name} 값이 있음 (NaN·무한대 불가)")


def _fields(obj: object, keys: tuple[str, ...], where: str) -> dict[str, object]:
    """필드가 정확히 keys만 있는지. 빠진 필드를 기본값으로 채우지 않는다."""
    if not isinstance(obj, dict):
        raise _bad(f"{where}: 객체여야 함")
    missing, unknown = [k for k in keys if k not in obj], sorted(set(obj) - set(keys))
    if missing:
        raise _bad(f"{where}: 빠진 필드 {missing}")
    if unknown:
        raise _bad(f"{where}: 모르는 필드 {unknown}")
    return obj


def _str(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise _bad(f"{where}: 문자열이어야 함 ({value!r})")
    return value


def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad(f"{where}: 숫자여야 함 ({value!r})")
    return float(value)


def _align_v1_to_v2(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 1 → 2: 비교 테두리 폭(border_width) 추가 (11/13). 0 = 예전과 같은 윤곽 안 전체 비교."""
    if "border_width" in config:
        raise _bad("image_align 설정 1에 border_width가 있음 (설정 2부터 있는 파라미터)")
    return {**config, "border_width": 0}


def _align_v2_to_v3(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 2 → 3: 회전 허용 범위(max_angle) 추가 (11/16). 180 = 예전처럼 뒤집힌 맞춤도 봄."""
    if "max_angle" in config:
        raise _bad("image_align 설정 2에 max_angle이 있음 (설정 3부터 있는 파라미터)")
    return {**config, "max_angle": 180.0}


def _align_v3_to_v4(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 3 → 4: 크기 맞춤 추가 (11/23). 끈 채로 = 예전처럼 이동·회전만 맞춤."""
    if "match_scale" in config or "scale_change_max" in config:
        raise _bad("image_align 설정 3에 크기 맞춤이 있음 (설정 4부터 있는 파라미터)")
    return {**config, "match_scale": False, "scale_change_max": 10.0}


def _align_v4_to_v5(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 4 → 5: 놓은 자리 보정 추가 (11/23). 0 = 예전처럼 테두리에 맞춘 영상 그대로."""
    if "place_comp_x" in config or "place_comp_y" in config:
        raise _bad("image_align 설정 4에 놓은 자리 보정이 있음 (설정 5부터 있는 파라미터)")
    return {**config, "place_comp_x": 0.0, "place_comp_y": 0.0}


def _align_v5_to_v6(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 5 → 6: 세팅 크기 비율 추가 (11/26). 1 = 예전처럼 기준 영상 크기를 가운데로 허용 범위를 봄."""
    if "scale_nominal" in config:
        raise _bad("image_align 설정 5에 세팅 크기 비율이 있음 (설정 6부터 있는 파라미터)")
    return {**config, "scale_nominal": 1.0}


def _align_v6_to_v7(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 6 → 7: 윤곽만 맞으면 NG 추가 (11/27). 끈 채로 = 예전처럼 정렬 점수 밑은 검사 불가."""
    if "outline_ng" in config:
        raise _bad("image_align 설정 6에 윤곽만 맞으면 NG가 있음 (설정 7부터 있는 파라미터)")
    return {**config, "outline_ng": False}


def _align_v7_to_v8(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 7 → 8: 정밀 맞춤 1/2 배율 추가 (11/29). 끈 채로 = 예전처럼 원래 크기에서 다듬음."""
    if "fine_half" in config:
        raise _bad("image_align 설정 7에 정밀 맞춤 1/2 배율이 있음 (설정 8부터 있는 파라미터)")
    return {**config, "fine_half": False}


def _align_v8_to_v9(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 8 → 9: 넓게 찾기(끔 = 예전과 같음)를 더한다 (11/29)."""
    if "wide_search" in config:
        raise _bad("image_align 설정 8에 넓게 찾기가 있음 (설정 9부터 있는 파라미터)")
    return {**config, "wide_search": False}


def _align_v9_to_v10(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 9 → 10: 정밀 맞춤 생략 점수(0 = 안 씀 = 예전과 같음)를 더한다 (12/10)."""
    if "skip_fine_score" in config:
        raise _bad("image_align 설정 9에 정밀 맞춤 생략 점수가 있음 (설정 10부터 있는 파라미터)")
    return {**config, "skip_fine_score": 0.0}


def _align_v10_to_v11(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 10 → 11: 부품 테두리로 윤곽 잡기(끔 = 예전과 같음)를 더한다 (12/10)."""
    if "rim_outline" in config:
        raise _bad("image_align 설정 10에 부품 테두리로 윤곽 잡기가 있음 (설정 11부터 있는 파라미터)")
    return {**config, "rim_outline": False}


def _align_v12_to_v13(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 12 → 13: 부품 영역 회전 찾는 범위(10°)를 더한다 (12/16). 부품 영역이 없으면 쓰지 않음."""
    if "region_turn" in config:
        raise _bad("image_align 설정 12에 부품 영역 회전 찾는 범위가 있음 (설정 13부터 있는 파라미터)")
    return {**config, "region_turn": 10.0}


def _align_v11_to_v12(config: dict[str, object]) -> dict[str, object]:
    """영상 정렬 설정 11 → 12: 테두리 먼저 맞춤(끔 = 예전과 같음)을 더한다 (12/11)."""
    if "rim_first" in config:
        raise _bad("image_align 설정 11에 테두리 먼저 맞춤이 있음 (설정 12부터 있는 파라미터)")
    return {**config, "rim_first": False}


_COVERAGE_V2 = {
    "use_reference": False,
    "range_margin": 60,
    "line_drop_max": 5.0,
    "use_keep_out": False,
    "keep_out_max": 5.0,
}


def _coverage_v1_to_v2(config: dict[str, object]) -> dict[str, object]:
    """도포 덮임 비율 설정 1 → 2: 기준 사진으로 맞추기·금지 영역 판정 (11/29). 둘 다 끈 채로 = 예전 판정 그대로."""
    if set(_COVERAGE_V2) & set(config):
        raise _bad(f"coverage 설정 1에 {sorted(set(_COVERAGE_V2) & set(config))}가 있음 (설정 2부터 있는 파라미터)")
    return {**config, **_COVERAGE_V2}


def _coverage_v2_to_v3(config: dict[str, object]) -> dict[str, object]:
    """도포 덮임 비율 설정 2 → 3: 허용 밝기 변화 (11/29). 0 = 확인 안 함 = 예전 판정 그대로."""
    if "bright_change_max" in config:
        raise _bad("coverage 설정 2에 허용 밝기 변화가 있음 (설정 3부터 있는 파라미터)")
    return {**config, "bright_change_max": 0.0}


def _coverage_v3_to_v4(config: dict[str, object]) -> dict[str, object]:
    """도포 덮임 비율 설정 3 → 4: 밝기 따라가기 (11/29). 끈 채로 = 예전처럼 기준 사진 범위 그대로."""
    if "bright_follow" in config:
        raise _bad("coverage 설정 3에 밝기 따라가기가 있음 (설정 4부터 있는 파라미터)")
    return {**config, "bright_follow": False}


def _coverage_v4_to_v5(config: dict[str, object]) -> dict[str, object]:
    """도포 덮임 비율 설정 4 → 5: 전체 덮임 판정을 없앰 (12/12 vision_개선). 최종 판정은 라인별 판정만.
    켜 두었던 레시피도 전체 덮임으로는 NG를 내지 않게 된다 (전체 덮임은 결과에 참고값으로 남음)."""
    return {k: v for k, v in config.items() if k not in ("use_total", "total_ok_min")}


def _coverage_v5_to_v6(config: dict[str, object]) -> dict[str, object]:
    """도포 덮임 비율 설정 5 → 6: 페이스트 밝기 자동/직접 (12/15). 예전 레시피는 자동 (기준 사진에서 잼) 그대로."""
    return {**config, "range_auto": True}


_COATING_V2 = {"use_range": False, "range_low": 15, "range_high": 70}


def _coating_v1_to_v2(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 1 → 2: 밝기 범위 판정 추가 (11/13). 끈 채로 넣음 = 예전처럼 기준 영상과 빼서 판정."""
    if set(_COATING_V2) & set(config):
        raise _bad(f"coating 설정 1에 {sorted(set(_COATING_V2) & set(config))}가 있음 (설정 2부터 있는 파라미터)")
    return {**config, **_COATING_V2}


_COATING_V3 = {"use_dent": False, "dent_ratio": 70.0, "dent_min_points": 3}


def _coating_v2_to_v3(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 2 → 3: 파임 판정 추가 (11/16). 끈 채로 넣음 = 예전처럼 끊김만 판정."""
    if set(_COATING_V3) & set(config):
        raise _bad(f"coating 설정 2에 {sorted(set(_COATING_V3) & set(config))}가 있음 (설정 3부터 있는 파라미터)")
    return {**config, **_COATING_V3}


def _coating_v3_to_v4(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 3 → 4: 결과표 구간 수 추가 (11/16). 0 = 예전처럼 구간 결과 없음."""
    if "sections" in config:
        raise _bad("coating 설정 3에 sections가 있음 (설정 4부터 있는 파라미터)")
    return {**config, "sections": 0}


def _coating_v4_to_v5(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 4 → 5: 라인 빈 점 비율 판정 추가 (11/18). 끈 채로 = 예전 판정 그대로."""
    if "use_line_empty" in config or "line_empty_max" in config:
        raise _bad("coating 설정 4에 라인 빈 점 비율이 있음 (설정 5부터 있는 파라미터)")
    return {**config, "use_line_empty": False, "line_empty_max": 2.0}


def _coating_v5_to_v6(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 5 → 6: 범위 판정 전 밝기 맞추기 추가 (11/23). 끈 채로 = 예전 판정 그대로."""
    if "range_match" in config or "light_ratio_max" in config:
        raise _bad("coating 설정 5에 밝기 맞추기가 있음 (설정 6부터 있는 파라미터)")
    return {**config, "range_match": False, "light_ratio_max": 2.5}


def _coating_v6_to_v7(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 6 → 7: 반사광 무시 추가 (11/23). 끈 채로 = 예전 판정 그대로."""
    if "glare_ignore" in config or "glare_level" in config:
        raise _bad("coating 설정 6에 반사광 무시가 있음 (설정 7부터 있는 파라미터)")
    return {**config, "glare_ignore": False, "glare_level": 250}


def _coating_v7_to_v8(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 7 → 8: 밝은 사진 한도 추가 (11/23). 10배(설정 최대) = 예전처럼 밝기와 상관없이 반사 빼기."""
    if "glare_gain_max" in config:
        raise _bad("coating 설정 7에 glare_gain_max가 있음 (설정 8부터 있는 파라미터)")
    return {**config, "glare_gain_max": 10.0}


def _coating_v8_to_v9(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 8 → 9: 구간 최소 폭 판정 추가 (11/23). 끈 채로 = 예전처럼 파임은 정상 사진 비교."""
    if "use_section_width" in config:
        raise _bad("coating 설정 8에 use_section_width가 있음 (설정 9부터 있는 파라미터)")
    return {**config, "use_section_width": False}


def _coating_v9_to_v10(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 9 → 10: 도포 금지 영역 판정 추가 (11/23). 끈 채로 = 예전 판정 그대로."""
    if any(k in config for k in ("use_keep_out", "keep_out_high", "keep_out_min_area")):
        raise _bad("coating 설정 9에 도포 금지 영역 판정이 있음 (설정 10부터 있는 파라미터)")
    return {**config, "use_keep_out": False, "keep_out_high": 75, "keep_out_min_area": 1600}


def _coating_v10_to_v11(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 10 → 11: 반사광 주변 금속 한도 추가 (11/23). 100 = 예전처럼 둘레를 보지 않고 반사 빼기."""
    if "glare_metal_max" in config:
        raise _bad("coating 설정 10에 glare_metal_max가 있음 (설정 11부터 있는 파라미터)")
    return {**config, "glare_metal_max": 100.0}


def _coating_v11_to_v12(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 11 → 12: 밝기 맞추기 바깥 테두리만 쓰기 추가 (11/23). 끈 채로 = 예전 자리(띠 둘레 전체)."""
    if "light_fit_rim" in config:
        raise _bad("coating 설정 11에 light_fit_rim이 있음 (설정 12부터 있는 파라미터)")
    return {**config, "light_fit_rim": False}


def _coating_v12_to_v13(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 12 → 13: 구멍 판정 추가 (11/23). 끈 채로 = 예전 판정 그대로 (값은 새 도구 기본값)."""
    keys = ("use_hole", "hole_contrast", "hole_size", "hole_core", "hole_min_area", "hole_max_elong")
    if any(k in config for k in keys):
        raise _bad("coating 설정 12에 구멍 판정이 있음 (설정 13부터 있는 파라미터)")
    return {
        **config,
        "use_hole": False,
        "hole_contrast": 15,
        "hole_size": 41,
        "hole_core": 50.0,
        "hole_min_area": 300,
        "hole_max_elong": 4.0,
    }


def _coating_v13_to_v14(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 13 → 14: 반사광 속 금속 임계값 추가 (11/23). 255 = 끔 (예전처럼 반사 자리를 전부 채움)."""
    if "glare_raw_metal" in config:
        raise _bad("coating 설정 13에 glare_raw_metal이 있음 (설정 14부터 있는 파라미터)")
    return {**config, "glare_raw_metal": 255}


def _coating_v14_to_v15(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 14 → 15: 드러난 금속 판정 추가 (11/24). 끈 채로 = 예전 판정 그대로 (값은 새 도구 기본값)."""
    keys = ("use_metal_spot", "metal_ratio", "metal_window", "metal_min_area", "metal_zone_scale", "metal_margin")
    if any(k in config for k in keys):
        raise _bad("coating 설정 14에 드러난 금속 판정이 있음 (설정 15부터 있는 파라미터)")
    return {
        **config,
        "use_metal_spot": False,
        "metal_ratio": 1.5,
        "metal_window": 61,
        "metal_min_area": 500,
        "metal_zone_scale": 1.5,
        "metal_margin": 100,
    }


def _coating_v15_to_v16(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 15 → 16: 금지 영역 맨 금속 거르기 추가 (11/25). 끈 채로 = 예전 판정 그대로 (값은 새 도구 기본값)."""
    keys = ("use_keep_out_metal", "keep_out_line_max", "keep_out_lip_min")
    if any(k in config for k in keys):
        raise _bad("coating 설정 15에 금지 영역 맨 금속 거르기가 있음 (설정 16부터 있는 파라미터)")
    return {**config, "use_keep_out_metal": False, "keep_out_line_max": 2.5, "keep_out_lip_min": 85}


def _coating_v16_to_v17(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 16 → 17: 밝기 맞추기를 띠 안 페이스트로 (11/25). 끈 채로 = 예전 판정 그대로."""
    if "light_fit_paste" in config:
        raise _bad("coating 설정 16에 띠 안 페이스트 밝기 맞추기가 있음 (설정 17부터 있는 파라미터)")
    return {**config, "light_fit_paste": False}


def _coating_v17_to_v18(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 17 → 18: 어두운 파임·뚫림, 둘러싸인 빈 곳 판정 추가 (11/26). 끈 채로 = 예전 판정 그대로
    (값은 새 도구 기본값)."""
    keys = (
        "use_dark_spot",
        "dark_ratio",
        "dark_thickness",
        "dark_min_area",
        "dark_window",
        "dark_end_margin",
        "use_enclosed_gap",
        "enclosed_min_length",
    )
    if any(k in config for k in keys):
        raise _bad("coating 설정 17에 어두운 파임·둘러싸인 빈 곳 판정이 있음 (설정 18부터 있는 파라미터)")
    return {
        **config,
        "use_dark_spot": False,
        "dark_ratio": 0.70,
        "dark_thickness": 17,
        "dark_min_area": 350,
        "dark_window": 61,
        "dark_end_margin": 100,
        "use_enclosed_gap": False,
        "enclosed_min_length": 50,
    }


def _coating_v18_to_v19(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 18 → 19: 금속 가운데 밝기 배수 판정 추가 (11/26). 끈 채로 = 예전 판정 그대로."""
    if "use_metal_peak" in config or "metal_peak_min" in config:
        raise _bad("coating 설정 18에 금속 가운데 밝기 판정이 있음 (설정 19부터 있는 파라미터)")
    return {**config, "use_metal_peak": False, "metal_peak_min": 2.0}


def _coating_v19_to_v20(config: dict[str, object]) -> dict[str, object]:
    """도포 설정 19 → 20: 도포 안 됨 판정 추가 (11/27). 끈 채로 = 예전 판정 그대로."""
    if "use_uncoated" in config or "uncoated_max" in config:
        raise _bad("coating 설정 19에 도포 안 됨 판정이 있음 (설정 20부터 있는 파라미터)")
    return {**config, "use_uncoated": False, "uncoated_max": 1.0}


def _caliper_v1_to_v2(config: dict[str, object]) -> dict[str, object]:
    """캘리퍼 설정 1 → 2: 표시 색상 추가 (11/18). 초록(0) = 예전 그림 그대로."""
    if "color" in config:
        raise _bad("caliper 설정 1에 표시 색상이 있음 (설정 2부터 있는 파라미터)")
    return {**config, "color": 0}


# 도구 설정 변환기: (도구, 파일의 설정 버전) → (바뀐 설정 버전, 변환 함수). 프로그램 버전이 될 때까지 차례로 적용한다.
# 변환은 예전 레시피가 예전과 똑같이 돌도록 값을 넣는다 (예전 동작을 바꾸는 기본값 금지)
_CONFIG_UPGRADES: dict[tuple[str, str], tuple[str, Callable[[dict[str, object]], dict[str, object]]]] = {
    ("image_align", "1"): ("2", _align_v1_to_v2),
    ("image_align", "2"): ("3", _align_v2_to_v3),
    ("image_align", "3"): ("4", _align_v3_to_v4),
    ("image_align", "4"): ("5", _align_v4_to_v5),
    ("image_align", "5"): ("6", _align_v5_to_v6),
    ("image_align", "6"): ("7", _align_v6_to_v7),
    ("image_align", "7"): ("8", _align_v7_to_v8),
    ("image_align", "8"): ("9", _align_v8_to_v9),
    ("image_align", "9"): ("10", _align_v9_to_v10),
    ("image_align", "10"): ("11", _align_v10_to_v11),
    ("image_align", "11"): ("12", _align_v11_to_v12),
    ("image_align", "12"): ("13", _align_v12_to_v13),
    ("coverage", "1"): ("2", _coverage_v1_to_v2),
    ("coverage", "2"): ("3", _coverage_v2_to_v3),
    ("coverage", "3"): ("4", _coverage_v3_to_v4),
    ("coverage", "4"): ("5", _coverage_v4_to_v5),
    ("coverage", "5"): ("6", _coverage_v5_to_v6),
    ("coating", "1"): ("2", _coating_v1_to_v2),
    ("coating", "2"): ("3", _coating_v2_to_v3),
    ("coating", "3"): ("4", _coating_v3_to_v4),
    ("coating", "4"): ("5", _coating_v4_to_v5),
    ("coating", "5"): ("6", _coating_v5_to_v6),
    ("coating", "6"): ("7", _coating_v6_to_v7),
    ("coating", "7"): ("8", _coating_v7_to_v8),
    ("coating", "8"): ("9", _coating_v8_to_v9),
    ("coating", "9"): ("10", _coating_v9_to_v10),
    ("coating", "10"): ("11", _coating_v10_to_v11),
    ("coating", "11"): ("12", _coating_v11_to_v12),
    ("coating", "12"): ("13", _coating_v12_to_v13),
    ("coating", "13"): ("14", _coating_v13_to_v14),
    ("coating", "14"): ("15", _coating_v14_to_v15),
    ("coating", "15"): ("16", _coating_v15_to_v16),
    ("coating", "16"): ("17", _coating_v16_to_v17),
    ("coating", "17"): ("18", _coating_v17_to_v18),
    ("coating", "18"): ("19", _coating_v18_to_v19),
    ("coating", "19"): ("20", _coating_v19_to_v20),
    ("caliper", "1"): ("2", _caliper_v1_to_v2),
}


def _step(doc: object, registry: Registry, where: str) -> Step:
    keys = ("node_id", "tool_type_id", "api_version", "config_version", "config", "inputs")
    d = _fields(doc, keys, where)
    tool_type_id = _str(d["tool_type_id"], f"{where}.tool_type_id")
    factory = registry.get(tool_type_id)
    if factory is None:
        raise _bad(f"{where}: 등록되지 않은 도구 {tool_type_id}")
    spec = factory().spec
    config = d["config"]
    if not isinstance(config, dict):
        raise _bad(f"{where}.config: 객체여야 함")
    version = d["config_version"]
    while isinstance(version, str) and version != spec.config_version and (tool_type_id, version) in _CONFIG_UPGRADES:
        version, upgrade = _CONFIG_UPGRADES[(tool_type_id, version)]
        config = upgrade(config)
    for key, found in (("api_version", d["api_version"]), ("config_version", version)):
        expected = getattr(spec, key)
        if found != expected:
            raise _bad(f"{where}: {tool_type_id} {key} {found!r} ≠ 프로그램 {expected!r} (변환기 없음)")
    missing = [p.key for p in spec.params if p.key not in config]
    if missing:
        raise _bad(f"{where}.config: 빠진 파라미터 {missing} (기본값으로 채우지 않음)")
    inputs = d["inputs"]
    if not isinstance(inputs, dict) or not all(isinstance(v, str) for v in inputs.values()):
        raise _bad(f"{where}.inputs: 포트 → 출처 문자열 객체여야 함")
    return Step(_str(d["node_id"], f"{where}.node_id"), tool_type_id, spec.validate(config), inputs)


def _resource(doc: object, where: str, version: int) -> Resource:
    if not isinstance(doc, dict):
        raise _bad(f"{where}: 객체여야 함")
    kind = doc.get("type")
    if kind == "ai_model":
        if version < AI_MODEL_SINCE:
            raise _bad(f"{where}: AI 모델 자원은 schema_version {AI_MODEL_SINCE}부터 (이 파일 {version})")
        d = _fields(doc, ("type", "path", "sha256"), where)
        return ModelRef(_str(d["path"], f"{where}.path"), _str(d["sha256"], f"{where}.sha256"))
    if kind == "calibration":
        if version < CALIBRATION_SINCE:
            raise _bad(f"{where}: 보정 자원은 schema_version {CALIBRATION_SINCE}부터 (이 파일 {version})")
        d = _fields(doc, ("type", "path", "sha256"), where)
        return CalibrationRef(_str(d["path"], f"{where}.path"), _str(d["sha256"], f"{where}.sha256"))
    if kind == "image":
        d = _fields(doc, ("type", "path", "sha256", "pixel_format"), where)
        fmt = _str(d["pixel_format"], f"{where}.pixel_format")
        if fmt not in PixelFormat.__members__:
            raise _bad(f"{where}: 모르는 pixel_format {fmt}")
        return ImageRef(_str(d["path"], f"{where}.path"), _str(d["sha256"], f"{where}.sha256"), PixelFormat(fmt))
    if kind == "rect_roi":
        d = _fields(doc, ("type", "frame", *_RECT_KEYS), where)
        if d["frame"] != IMAGE_FRAME.frame_id:
            raise DomainError(ErrorCode.NOT_SUPPORTED, f"{where}: 영상 좌표계가 아닌 ROI는 미지원 ({d['frame']!r})")
        return _rect(d, where)
    if kind == "part_region":
        if version < PART_REGION_SINCE:
            raise _bad(f"{where}: 부품 영역은 schema_version {PART_REGION_SINCE}부터 (이 파일 {version})")
        d = _fields(doc, ("type", "frame", "outer", "holes"), where)
        if d["frame"] != IMAGE_FRAME.frame_id:
            raise DomainError(
                ErrorCode.NOT_SUPPORTED, f"{where}: 영상 좌표계가 아닌 부품 영역은 미지원 ({d['frame']!r})"
            )

        def points(v: object, at: str) -> tuple[tuple[float, float], ...]:
            if not isinstance(v, list) or not all(isinstance(p, list) and len(p) == 2 for p in v):
                raise _bad(f"{at}: [x, y] 목록이어야 함")
            return tuple((_number(p[0], f"{at}.x"), _number(p[1], f"{at}.y")) for p in v)

        holes = d["holes"]
        if not isinstance(holes, list):
            raise _bad(f"{where}.holes: 목록이어야 함")
        return PartRegion(
            points(d["outer"], f"{where}.outer"),
            tuple(points(h, f"{where}.holes[{j}]") for j, h in enumerate(holes)),
        )
    if kind == "bead_path":
        path_keys: tuple[str, ...] = ("type", "frame", "segments")
        if "keep_out" in doc:
            if version < KEEP_OUT_SINCE:
                raise _bad(f"{where}: 도포 금지 영역은 schema_version {KEEP_OUT_SINCE}부터 (이 파일 {version})")
            path_keys = (*path_keys, "keep_out")
        d = _fields(doc, path_keys, where)
        if d["frame"] != IMAGE_FRAME.frame_id:
            raise DomainError(
                ErrorCode.NOT_SUPPORTED, f"{where}: 영상 좌표계가 아닌 도포 경로는 미지원 ({d['frame']!r})"
            )
        items = d["segments"]
        if not isinstance(items, list):
            raise _bad(f"{where}.segments: 목록이어야 함")
        segments = []
        for i, item in enumerate(items):
            at = f"{where}.segments[{i}]"
            if not isinstance(item, dict):
                raise _bad(f"{at}: 객체여야 함")
            keys: tuple[str, ...] = _SEGMENT_KEYS
            if "min_widths" in item:
                if version < MIN_WIDTHS_SINCE:
                    raise _bad(f"{at}: 구간 최소 폭은 schema_version {MIN_WIDTHS_SINCE}부터 (이 파일 {version})")
                keys = (*keys, "min_widths")
            extra = tuple(k for k in (*_LINE_LIMIT_KEYS, "inspect") if k in item)
            if extra:
                if version < LINE_CRITERIA_SINCE:
                    raise _bad(f"{at}: 라인별 판정 기준은 schema_version {LINE_CRITERIA_SINCE}부터 (이 파일 {version})")
                keys = (*keys, *extra)
            s = _fields(item, keys, at)
            x1, y1, x2, y2, width = (_number(s[k], f"{at}.{k}") for k in _SEGMENT_KEYS)
            mins = s.get("min_widths", [])
            if not isinstance(mins, list):
                raise _bad(f"{at}.min_widths: 목록이어야 함")
            widths = tuple(_number(v, f"{at}.min_widths[{j}]") for j, v in enumerate(mins))
            limits = {k: _number(s[k], f"{at}.{k}") for k in _LINE_LIMIT_KEYS if k in s}
            inspect = s.get("inspect", True)
            if not isinstance(inspect, bool):
                raise _bad(f"{at}.inspect: 참/거짓이어야 함 ({inspect!r})")
            segments.append(PathSegment(x1, y1, x2, y2, width, widths, inspect=inspect, **limits))
        rects = d.get("keep_out", [])
        if not isinstance(rects, list):
            raise _bad(f"{where}.keep_out: 목록이어야 함")
        zones = ((f"{where}.keep_out[{j}]", k) for j, k in enumerate(rects))
        keep_out = tuple(_rect(_fields(k, _RECT_KEYS, at), at) for at, k in zones)
        return BeadPath(tuple(segments), keep_out=keep_out)
    raise _bad(f"{where}: 모르는 자원 종류 {kind!r}")


def _rect(d: dict[str, object], where: str) -> RectROI:
    cx, cy, w, h, angle = (_number(d[k], f"{where}.{k}") for k in _RECT_KEYS)
    return RectROI(cx, cy, w, h, angle)


def loads(text: str, registry: Registry) -> RecipeFile:
    try:
        doc = json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)
    except json.JSONDecodeError as e:
        raise _bad(f"JSON 형식 오류: {e}") from e
    if not isinstance(doc, dict):
        raise _bad("검사 설정 파일 맨 위가 객체가 아님")
    if doc.get("schema") != SCHEMA:
        raise _bad(f"검사 설정 파일이 아님 (schema={doc.get('schema')!r})")
    version = doc.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise _bad(f"schema_version이 정수가 아님 ({version!r})")
    if version > SCHEMA_VERSION:
        raise _bad(f"더 새 프로그램이 만든 검사 설정 (schema_version {version} > {SCHEMA_VERSION})")
    if version < 1:
        raise _bad(f"지원하지 않는 schema_version {version}")
    base = ("schema", "schema_version", "recipe_id", "revision", "steps", "resources")
    keys = {1: base, 2: (*base, "name")}.get(version, (*base, "name", *INFO_FIELDS))
    if version >= PROGRAM_NO_SINCE:
        keys = (*keys, "program_no")
    d = _fields(doc, keys, "검사 설정")
    steps, resources = d["steps"], d["resources"]
    if not isinstance(steps, list):
        raise _bad("steps: 목록이어야 함")
    if not isinstance(resources, dict):
        raise _bad("resources: 객체여야 함")
    revision = d["revision"]
    if isinstance(revision, bool) or not isinstance(revision, int):
        raise _bad(f"revision이 정수가 아님 ({revision!r})")
    recipe_id = _str(d["recipe_id"], "recipe_id")
    return RecipeFile(
        recipe_id,
        revision,
        tuple(_step(s, registry, f"steps[{i}]") for i, s in enumerate(steps)),
        {name: _resource(r, f"resources.{name}", version) for name, r in resources.items()},
        # 1에는 이름이 없어 ID를 이름으로 보인다 (저장하면 2로 적힘)
        recipe_id if version == 1 else _str(d["name"], "name"),
        **{key: _str(d[key], key) if key in d else "" for key in INFO_FIELDS},  # 1·2에는 없음 → 빈 글자
        program_no=_str(d["program_no"], "program_no") if "program_no" in d else "",  # 1~4에는 없음 → 빈 글자
    )


def save_reference_image(data_root: Path, image: np.ndarray, stem: str) -> ImageRef:
    """기준 영상을 흑백(MONO8) PNG로 데이터 폴더 references/에 새 파일로 저장한다 (있는 파일은 안 덮어씀).
    예제 레시피의 기준 영상(흰 종이·도포 전)이 모두 흑백이고 도포·정렬·조명 보정이 흑백끼리 비교하기 때문."""
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    folder = data_root / REFERENCE_DIR
    folder.mkdir(exist_ok=True)
    path = folder / f"{stem}.png"
    number = 2
    while path.exists():
        path = folder / f"{stem}_{number}.png"
        number += 1
    ok, data = cv2.imencode(".png", gray)
    if not ok:
        raise _bad(f"기준 영상을 PNG로 만들 수 없음: {path.name}")
    data.tofile(str(path))  # 한글 경로 (cv2.imwrite는 Windows 한글 경로를 못 씀)
    return ImageRef(f"{REFERENCE_DIR}/{path.name}", file_sha256(path), PixelFormat.MONO8)


def load_recipe(path: Path, registry: Registry) -> RecipeFile:
    """파일을 읽어 확인한다. 파일 이름이 안의 ID·리비전과 다르면 거절 (이름만 바꾼 복사본을 다른 버전으로 쓰지 않게)."""
    recipe = loads(path.read_text(encoding="utf-8"), registry)
    if path.name != recipe.file_name:
        raise _bad(f"파일 이름 {path.name} ≠ 내용의 {recipe.file_name}")
    return recipe
