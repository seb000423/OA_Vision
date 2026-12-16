"""화면 설정 (12/14 사용자): 창 제목에 들어갈 프로그램 이름 · 화면 테마(DARK 기본 / LIGHT) ·
운전 화면 '검사 영역' 켜기 (OK 라인도 초록 테두리) · NG 경고음 켜기.

결과 폴더 system/display.json. 테마는 다시 켜면 적용 (화면을 만들 때 색을 정하므로).
"""

from dataclasses import dataclass
from pathlib import Path

from onevision.domain.errors import DomainError
from onevision.storage.storage_settings import load_storage_settings, save_storage_settings

DISPLAY_FILE = Path("system") / "display.json"
DEFAULT_NAME = "ONE VISION"


@dataclass(frozen=True)
class Display:
    name: str = DEFAULT_NAME
    theme: str = "dark"
    area: bool = False  # 운전 화면 검사 영역 보기
    alarm: bool = False  # 운전 화면 NG 경고음 (12/15)
    ng: bool = True  # 운전 화면 NG 위치 표시 (12/15 사용자: 껐다 켰다)

    def window_title(self) -> str:
        """창 제목 = 이름만 (12/14 사용자: 버전·시험판 표시 빼기). 버전은 시작 화면에 나옴."""
        return self.name or DEFAULT_NAME


def load_display(root: Path | None) -> Display:
    if root is None:
        return Display()
    try:
        data = load_storage_settings(root, DISPLAY_FILE)
    except DomainError:
        return Display()
    name = str(data.get("name") or DEFAULT_NAME).strip()[:60]
    theme = "light" if data.get("theme") == "light" else "dark"
    return Display(name, theme, data.get("area") is True, data.get("alarm") is True, data.get("ng") is not False)


def _saved(root: Path) -> dict[str, object]:
    try:
        return dict(load_storage_settings(root, DISPLAY_FILE))
    except DomainError:
        return {}


def save_display(root: Path, display: Display) -> None:
    """이름·테마만 바꾼다 (검사 영역 켜기는 운전 화면이 save_area로 따로 저장)."""
    save_storage_settings(root, {**_saved(root), "name": display.name, "theme": display.theme}, DISPLAY_FILE)


def save_area(root: Path, on: bool) -> None:
    save_storage_settings(root, {**_saved(root), "area": on}, DISPLAY_FILE)


def save_alarm(root: Path, on: bool) -> None:
    save_storage_settings(root, {**_saved(root), "alarm": on}, DISPLAY_FILE)


def save_ng(root: Path, on: bool) -> None:
    save_storage_settings(root, {**_saved(root), "ng": on}, DISPLAY_FILE)
