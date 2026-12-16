"""놓인 면에 맞는 검사 설정 고르기 (12/14 사용자).

PLC ①·② 신호는 부품이 온 순서일 뿐이고, 그때 카메라 앞에 놓인 면(두 면 중 어느 쪽)은 아무도 모른다.
두 면은 같은 영역을 도포하지만 안쪽 생김새가 달라, 한 면의 설정으로 다른 면을 보면 정렬이 크게 어긋나고
(예: 위치 약 25·40 px, 크기 0.96배) 양품이 NG가 되기도 한다. 그래서 프로그램 ①·② 레시피에 서로 다른
기준 영상을 두면, 찍은 영상을 작게 줄여 두 기준 영상과 한 번씩 비교해 더 닮은 쪽 레시피로 한 번만 검사한다.

- 비교: 1/8로 줄인 영상에서 기준 영상 가운데 60 %를 정규화 상관으로 찾음 (컨테이너 약 5 ms).
  12/10 셋업 기준사진 16장에서 모두 맞음 (맞는 면 약 0.9, 다른 면 약 0.5).
- 두 레시피의 기준 영상이 같으면 (예전 r2처럼 둘 다 같은 사진) 고를 이유가 없어 쓰지 않는다.
- 노출은 PLC 번호 레시피 그대로 (다시 찍지 않음, 시간이 늘지 않게).
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt

from onevision.storage.recipe_file import ImageRef, RecipeFile

SHRINK = 8  # 줄이는 배수
KEEP = 0.6  # 기준 영상 가운데 남길 비율 (가장자리를 빼야 위치가 조금 달라도 찾음)

Template = npt.NDArray[np.float32]


def _small(image: npt.NDArray[np.uint8]) -> Template:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    h, w = gray.shape[:2]
    size = (max(1, w // SHRINK), max(1, h // SHRINK))
    return np.asarray(cv2.resize(gray, size, interpolation=cv2.INTER_AREA), np.float32)


def reference_of(recipe: RecipeFile) -> ImageRef | None:
    """정렬 단계(image_align)가 쓰는 기준 영상. 없으면 None."""
    for step in recipe.steps:
        if step.tool_type_id != "image_align":
            continue
        source = step.inputs.get("reference", "")
        if source.startswith("resource:"):
            ref = recipe.resources.get(source.removeprefix("resource:"))
            if isinstance(ref, ImageRef):
                return ref
    return None


class FacePick:
    """기준 영상은 (경로, sha256)마다 한 번만 읽어 줄여 둔다."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self._templates: dict[tuple[str, str], Template] = {}

    def template(self, recipe: RecipeFile) -> tuple[str, Template] | None:
        """(기준 영상 sha256, 줄인 가운데). 기준 영상이 없거나 못 읽으면 None."""
        ref = reference_of(recipe)
        if ref is None:
            return None
        key = (ref.path, ref.sha256)
        cached = self._templates.get(key)
        if cached is None:
            try:
                small = _small(np.asarray(ref.read(self.data_root), np.uint8))
            except Exception:  # noqa: BLE001 - 못 읽으면 고르지 않을 뿐 (검사 때 정렬 도구가 사유를 냄)
                return None
            h, w = small.shape
            m = (1.0 - KEEP) / 2.0
            cached = np.ascontiguousarray(small[int(h * m) : int(h * (1 - m)), int(w * m) : int(w * (1 - m))])
            self._templates[key] = cached
        return ref.sha256, cached

    def usable(self, recipes: Mapping[int, RecipeFile]) -> dict[int, Template]:
        """고를 수 있으면 번호 → 줄인 기준 영상. 레시피가 둘 미만이거나 기준 영상이 서로 같으면 빈 dict."""
        found: dict[int, Template] = {}
        shas: set[str] = set()
        for number, recipe in recipes.items():
            t = self.template(recipe)
            if t is None:
                return {}
            shas.add(t[0])
            found[number] = t[1]
        return found if len(found) >= 2 and len(shas) == len(found) else {}

    @staticmethod
    def scores(image: npt.NDArray[np.uint8], templates: Mapping[int, Template]) -> dict[int, float]:
        small = _small(image)
        out: dict[int, float] = {}
        for number, t in templates.items():
            if t.shape[0] > small.shape[0] or t.shape[1] > small.shape[1]:
                out[number] = -1.0
                continue
            out[number] = float(cv2.minMaxLoc(cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED))[1])
        return out

    @staticmethod
    def best(scores: Mapping[int, float], order: Sequence[int] = ()) -> int:
        """점수가 가장 높은 번호 (같으면 order 앞쪽)."""
        keys = [n for n in order if n in scores] + [n for n in scores if n not in order]
        return max(keys, key=lambda n: (scores[n], -keys.index(n)))
