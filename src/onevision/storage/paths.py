"""데이터 폴더 위치 (개발계획 3장: 설치 경로와 데이터 경로 분리).

ONEVISION_DATA_DIR 환경 변수 → 없으면 .env 파일 (KEY=VALUE 줄) 순서로 찾는다.
.env는 현재 폴더에 있으면 그것, 없으면 프로젝트 폴더(one_vision)의 것을 쓴다 (default_dotenv).
실행 파일(PyInstaller)로 돌 때는 프로젝트 폴더 대신 실행 파일이 있는 폴더 (11/27 납품).
.env의 폴더 값이 상대 경로면 .env가 있는 폴더 기준 (납품 폴더를 통째로 옮겨도 그대로 돌게, 11/27).
.env는 PC마다 다르고 커밋하지 않는다. 항목 이름은 .env.example에 있다.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from onevision.domain.errors import DomainError, ErrorCode

DATA_DIR_KEY = "ONEVISION_DATA_DIR"
OPERATOR_KEY = "ONEVISION_OPERATOR"  # 찍은 영상 폴더 이름에 붙일 작업자 (없으면 안 붙임)
RESULTS_DIR_KEY = "ONEVISION_RESULTS_DIR"  # 검사 결과 DB 폴더 (로컬 디스크, 개발계획 11장 '로컬 SQLite 우선')
PROJECT_DIR = (  # src/onevision/storage/paths.py → one_vision, 실행 파일이면 실행 파일 폴더
    Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]
)
# AI 학습 (결정 0003): 학습 라이브러리가 든 별도 AI 환경의 python.exe,
# 학습 작업 폴더 (영문 경로, anomalib이 한글 경로를 못 씀)
AI_PYTHON_KEY = "ONEVISION_AI_PYTHON"
AI_WORK_DIR_KEY = "ONEVISION_AI_WORK_DIR"


def default_dotenv(cwd: Path | None = None, project: Path = PROJECT_DIR) -> Path:
    """현재 폴더에 .env가 있으면 그것, 없으면 프로젝트 폴더의 .env.

    터미널이 one_vision 위 폴더(vision_test)에 있으면 현재 폴더만 봐서는 .env를 못 찾아
    데이터 폴더 없음·결과 기록 안 함으로 돌았다 (11/3). 현재 폴더를 먼저 보는 것은 그대로 둔다.
    """
    here = (Path.cwd() if cwd is None else cwd) / ".env"
    return here if here.is_file() else project / ".env"


def read_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"')
    return values


def _folder_value(key: str, environ: Mapping[str, str] | None, dotenv: Path | None) -> str:
    """환경 변수 → .env 값. .env의 상대 경로는 .env가 있는 폴더 기준 절대 경로로 바꾼다."""
    env = os.environ if environ is None else environ
    if env.get(key):
        return env[key]
    file = dotenv or default_dotenv()
    value = read_dotenv(file).get(key, "")
    if value and not Path(value).is_absolute():
        return str((file.parent / value).resolve())
    return value


def data_dir(environ: Mapping[str, str] | None = None, dotenv: Path | None = None) -> Path:
    value = _folder_value(DATA_DIR_KEY, environ, dotenv)
    if not value:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"{DATA_DIR_KEY}가 설정되지 않음 (.env.example 참고)")
    path = Path(value)
    if not path.is_dir():
        raise DomainError(ErrorCode.INVALID_CONFIG, f"{DATA_DIR_KEY} 폴더가 없음: {path}")
    return path


def results_dir(environ: Mapping[str, str] | None = None, dotenv: Path | None = None) -> Path | None:
    """결과 DB 폴더. 설정이 없으면 None (검사는 하고 기록만 안 함).

    폴더가 없으면 만들고, 실제로 파일을 써 보아 쓰기 권한을 확인한다 (개발계획 '쓰기 권한·용량 확인').
    공유 드라이브처럼 동기화되는 폴더는 SQLite 파일이 깨질 수 있어 로컬 디스크를 쓴다 (데이터 폴더와 따로).
    """
    value = _folder_value(RESULTS_DIR_KEY, environ, dotenv)
    if not value:
        return None
    path = Path(value)
    probe = path / ".write_test"
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as e:
        raise DomainError(ErrorCode.INVALID_CONFIG, f"{RESULTS_DIR_KEY} 폴더에 쓸 수 없음: {path} ({e})") from e
    return path


def operator_name(environ: Mapping[str, str] | None = None, dotenv: Path | None = None) -> str:
    env = os.environ if environ is None else environ
    return env.get(OPERATOR_KEY) or read_dotenv(dotenv or default_dotenv()).get(OPERATOR_KEY, "")


def setting(key: str, environ: Mapping[str, str] | None = None, dotenv: Path | None = None) -> str:
    """환경 변수 → .env 순서로 찾은 값 (없으면 빈 글자)."""
    env = os.environ if environ is None else environ
    return env.get(key) or read_dotenv(dotenv or default_dotenv()).get(key, "")
