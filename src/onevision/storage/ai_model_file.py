"""AI 모델 폴더 (결정 0003): 데이터 폴더 models/<이름>/ 안에 모델 파일과 모델 정보 파일(meta.json).

- 모델 파일(model.onnx, 가중치가 크면 model.onnx.data)은 학습 프로그램(별도 AI 환경)이 만든다. 레포에 넣지 않는다.
- meta.json은 ONE VISION이 쓴다(형식을 한 곳에서 정하려고). 모델 파일마다 sha256, 입력 크기, 보는 자리,
  학습 때 확인용 정상 사진 점수 범위, 기준 점수를 적는다.
- 레시피에는 meta.json 경로와 sha256만 적는다 (ModelRef). 읽을 때 meta.json과 모델 파일 해시를 모두 확인한다
  → 모델 파일을 바꿔치기하면 열리지 않는다 (기준 영상 ImageRef와 같은 방식).
"""

import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from onevision.domain.ai_model import AnomalyModel, Floats, Infer
from onevision.domain.errors import DomainError, ErrorCode
from onevision.storage.dataset import file_sha256, is_relative_data_path

MODEL_SCHEMA = "onevision.ai_model"
MODEL_SCHEMA_VERSION = 1
MODEL_DIR = "models"  # 데이터 폴더 안 AI 모델 폴더
META_NAME = "meta.json"
METHODS = ("patchcore",)  # 학습 방식. 지금은 정상 사진만 배우는 PatchCore 하나 (11/12 결정)
_FIELDS = (
    "schema",
    "schema_version",
    "method",
    "model_file",
    "files",
    "input_size",
    "crop",
    "normal_min",
    "normal_max",
    "threshold",
    "trained_count",
    "created",
)
OpenModel = Callable[[Path, int, int], Infer]  # (모델 파일, 입력 높이, 입력 너비) → 실행 함수


def _bad(message: str) -> DomainError:
    return DomainError(ErrorCode.INVALID_CONFIG, message)


def _ints(value: object, count: int, where: str) -> tuple[int, ...]:
    if (
        not isinstance(value, list)
        or len(value) != count
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        raise _bad(f"{where}: 정수 {count}개 목록이어야 함 ({value!r})")
    return tuple(value)


def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise _bad(f"{where}: 숫자여야 함 ({value!r})")
    return float(value)


def _default_open(model_file: Path, height: int, width: int) -> Infer:
    """새 프로그램(OA_Vision_1)은 AI 검사를 쓰지 않는다 (12/14 사용자 결정, AI 실행 코드는 지움)."""
    raise DomainError(ErrorCode.INVALID_CONFIG, f"AI 검사는 이 프로그램에서 쓰지 않음 ({model_file.name})")


@dataclass(frozen=True)
class ModelRef:
    """레시피가 쓰는 AI 모델. path = 데이터 폴더 기준 meta.json 경로 (/ 구분)."""

    path: str
    sha256: str

    def __post_init__(self) -> None:
        if not is_relative_data_path(self.path) or not self.path.endswith("/" + META_NAME):
            raise _bad(f"AI 모델 경로는 데이터 폴더 기준 .../{META_NAME}여야 함: {self.path}")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise _bad(f"{self.path}: sha256이 64자리 소문자 16진수가 아님")

    def read(self, data_root: Path, open_model: OpenModel = _default_open) -> AnomalyModel:
        meta_path = data_root / self.path
        if not meta_path.is_file():
            raise DomainError(ErrorCode.INPUT_MISSING, f"AI 모델 정보 파일이 없음: {self.path}")
        if file_sha256(meta_path) != self.sha256:
            raise _bad(f"AI 모델 정보 파일 해시가 다름 (파일이 바뀜): {self.path}")
        try:
            doc = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise _bad(f"{self.path}: JSON 형식 오류 {e}") from e
        if not isinstance(doc, dict) or doc.get("schema") != MODEL_SCHEMA:
            raise _bad(f"{self.path}: AI 모델 정보 파일이 아님")
        if doc.get("schema_version") != MODEL_SCHEMA_VERSION:
            raise _bad(f"{self.path}: 모르는 schema_version {doc.get('schema_version')!r}")
        missing, unknown = [k for k in _FIELDS if k not in doc], sorted(set(doc) - set(_FIELDS))
        if missing or unknown:
            raise _bad(f"{self.path}: 빠진 필드 {missing}, 모르는 필드 {unknown}")
        if doc["method"] not in METHODS:
            raise _bad(f"{self.path}: 모르는 학습 방식 {doc['method']!r}")
        files = doc["files"]
        if not isinstance(files, dict) or doc["model_file"] not in files:
            raise _bad(f"{self.path}: files에 모델 파일 {doc['model_file']!r}의 해시가 없음")
        folder = meta_path.parent
        for name, sha in files.items():
            if not isinstance(name, str) or "/" in name or "\\" in name or name in ("", ".", ".."):
                raise _bad(f"{self.path}: 모델 파일 이름이 잘못됨 {name!r}")
            path = folder / name
            if not path.is_file():
                raise DomainError(ErrorCode.INPUT_MISSING, f"AI 모델 파일이 없음: {name}")
            if file_sha256(path) != sha:
                raise _bad(f"AI 모델 파일 해시가 다름 (파일이 바뀜): {name}")
        height, width = _ints(doc["input_size"], 2, "input_size")
        crop = _ints(doc["crop"], 4, "crop")
        normal_min, normal_max, threshold = (_number(doc[k], k) for k in ("normal_min", "normal_max", "threshold"))
        infer = open_model(folder / doc["model_file"], height, width)
        return AnomalyModel(
            self.sha256, height, width, (crop[0], crop[1], crop[2], crop[3]), normal_min, normal_max, threshold, infer
        )


def save_model_info(
    data_root: Path,
    folder: Path,
    model_file: str,
    input_size: tuple[int, int],
    crop: tuple[int, int, int, int],
    normal_scores: Sequence[float],
    threshold: float,
    trained_count: int,
    created: str,
) -> ModelRef:
    """학습이 끝난 모델 폴더에 meta.json을 쓰고 레시피에 넣을 ModelRef를 돌려준다.
    folder 안 파일(meta.json 빼고)을 모두 모델 파일로 보고 해시를 적는다. meta.json이 이미 있으면 덮어쓰지 않는다."""
    meta_path = folder / META_NAME
    if meta_path.exists():
        raise _bad(f"{meta_path}가 이미 있음 (덮어쓰지 않음)")
    relative = meta_path.resolve().relative_to(data_root.resolve()).as_posix()  # 데이터 폴더 밖이면 ValueError
    if not normal_scores:
        raise _bad("확인용 정상 사진 점수가 없음")
    files: Mapping[str, str] = {
        p.name: file_sha256(p) for p in sorted(folder.iterdir()) if p.is_file() and p.name != META_NAME
    }
    if model_file not in files:
        raise _bad(f"모델 파일 {model_file}이 {folder}에 없음")
    doc = {
        "schema": MODEL_SCHEMA,
        "schema_version": MODEL_SCHEMA_VERSION,
        "method": METHODS[0],
        "model_file": model_file,
        "files": dict(files),
        "input_size": list(input_size),
        "crop": list(crop),
        "normal_min": float(min(normal_scores)),
        "normal_max": float(max(normal_scores)),
        "threshold": float(threshold),
        "trained_count": trained_count,
        "created": created,
    }
    text = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with meta_path.open("x", encoding="utf-8", newline="\n") as f:  # x = 있으면 실패 (덮어쓰지 않음)
        f.write(text)
    return ModelRef(relative, file_sha256(meta_path))


def _not_opened(_model_file: Path, _height: int, _width: int) -> Infer:
    def infer(_image: Floats) -> tuple[float, Floats]:
        raise DomainError(ErrorCode.INTERNAL, "고르기 확인용으로 읽은 모델은 실행하지 않음")

    return infer


def find_model(data_root: Path, meta_path: Path) -> tuple[ModelRef, AnomalyModel]:
    """이미 학습해 둔 모델 고르기 (11/12: 레시피를 저장하지 않고 다시 열자 넣은 모델이 빠졌고, 다시 넣을 방법이
    학습뿐이었음). 데이터 폴더 models/<이름>/meta.json만 받는다. meta.json·모델 파일 해시와 내용을 모두 확인한다
    (모델 실행은 검사할 때 다시 읽으며 함)."""
    root = data_root.resolve()
    meta = meta_path.resolve()
    models = root / MODEL_DIR
    if meta.name != META_NAME or meta.parent.parent != models:
        raise _bad(f"데이터 폴더 {MODEL_DIR}/<이름>/{META_NAME}을 골라야 함: {meta_path}")
    if not meta.is_file():
        raise DomainError(ErrorCode.INPUT_MISSING, f"AI 모델 정보 파일이 없음: {meta_path}")
    ref = ModelRef(meta.relative_to(root).as_posix(), file_sha256(meta))
    return ref, ref.read(data_root, open_model=_not_opened)
