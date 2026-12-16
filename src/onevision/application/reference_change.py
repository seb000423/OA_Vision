"""기준 이미지 바꾸기 (12/15 사용자: 검사 설정 → 기준 이미지 탭, 파일 또는 카메라 라이브 촬영으로 등록).

순서 (12/15 ② 자리 기준 r3을 만든 방법을 그대로 화면 기능으로):
1. 새 이미지를 지금 기준 이미지에 정렬 (레시피의 정렬 설정 그대로) → 지금 기준 좌표 → 새 이미지 좌표 변환.
2. 라인(띠)과 금지 영역을 그 변환으로 옮긴다 (폭·크기는 배율만큼, 금지 영역 각도는 회전만큼).
3. 덮임 기준이 '기준 이미지 % − 허용 감소'인 라인은 새 기준 이미지의 %가 달라지면 판정 기준이 바뀐다.
   그런 라인만 지금 실제 기준 %를 line_ok_min 으로 고정한다 (판정 기준은 그대로, 기준 이미지만 바뀜).
4. 미리 비교: 저장된 최근 이미지로 지금 레시피와 새 레시피 판정을 나란히.
5. 등록: references 폴더에 새 PNG (파일 내용 해시 기록), recipes 폴더에 다음 리비전. 예전 파일은 지우지 않는다.

계산 코드(정렬·도포율)는 바꾸지 않는다. 시험 검사는 임시 폴더에서 하고 기록·PLC와 상관없다.
"""

import hashlib
import json
import math
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt

from onevision.application.manual import ManualInspection
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import PartRegion
from onevision.engine.recipe import Registry
from onevision.storage.recipe_file import dumps, load_recipe, next_revision

REFERENCE_DIR = "references"
PIN_TOLERANCE = 0.05  # 새 기준 이미지 %가 이만큼 넘게 다르면 그 라인 기준을 고정 (%p)


@dataclass
class Verdict:
    name: str
    old: str  # OK · NG · ERROR
    new: str
    old_detail: str = ""
    new_detail: str = ""


@dataclass
class Proposal:
    """새 기준 이미지 후보. commit 전까지는 아무 파일도 바꾸지 않는다."""

    program: int
    recipe_path: Path
    recipe_id: str
    revision: int
    image: npt.NDArray[np.uint8]
    source: str  # "카메라 촬영" · 파일 이름
    data: dict[str, Any]  # 새 레시피 JSON (리비전·기준 이미지 경로는 commit 때 정함)
    score: float
    scale: float
    shift: tuple[float, float]
    angle: float
    old_reference: list[float] = field(default_factory=list)
    new_reference: list[float] = field(default_factory=list)
    pinned: list[tuple[int, float]] = field(default_factory=list)  # (라인 번호 1부터, 고정한 기준 %)
    warnings: list[str] = field(default_factory=list)


def to_gray(image: npt.NDArray[np.uint8]) -> npt.NDArray[np.uint8]:
    if image.ndim == 3:
        code = cv2.COLOR_BGRA2GRAY if image.shape[2] == 4 else cv2.COLOR_BGR2GRAY
        return np.asarray(cv2.cvtColor(image, code), np.uint8)
    return np.ascontiguousarray(image, np.uint8)


def read_gray(path: Path) -> npt.NDArray[np.uint8]:
    data = np.fromfile(path, np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED) if data.size else None
    if image is None:
        raise DomainError(ErrorCode.INVALID_VALUE, f"이미지를 읽을 수 없음: {path.name}")
    return to_gray(np.asarray(image, np.uint8))


def png_bytes(image: npt.NDArray[np.uint8]) -> bytes:
    ok, buf = cv2.imencode(".png", image)
    if not ok:
        raise DomainError(ErrorCode.INTERNAL, "PNG 만들기 실패")
    return bytes(buf.tobytes())


def _reference_resource(data: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    for step in data.get("steps", []):
        if step.get("tool_type_id") == "image_align":
            ref = str(step.get("inputs", {}).get("reference", ""))
            if ref.startswith("resource:"):
                name = ref.split(":", 1)[1]
                return name, data["resources"][name]
    raise DomainError(ErrorCode.INVALID_CONFIG, "레시피에 정렬 기준 이미지가 없음")


def _step(data: dict[str, Any], tool: str) -> dict[str, Any]:
    for step in data.get("steps", []):
        if step.get("tool_type_id") == tool:
            return dict(step)
    raise DomainError(ErrorCode.INVALID_CONFIG, f"레시피에 {tool} 단계가 없음")


def _region_resource(data: dict[str, Any], align: dict[str, Any]) -> dict[str, Any] | None:
    """정렬 단계 '부품 영역' 입력에 이어진 자원 (없으면 None)."""
    source = str(align.get("inputs", {}).get("region", ""))
    if not source.startswith("resource:"):
        return None
    doc = data["resources"].get(source.removeprefix("resource:"))
    return doc if isinstance(doc, dict) and doc.get("type") == "part_region" else None


def _measure(recipe: Path, registry: Registry, root: Path, image_path: Path) -> dict[str, float]:
    session = ManualInspection(recipe, registry, root)
    session.open_images([image_path])
    result = session.inspect_next().result
    return {m.item_id: m.value for t in result.tool_results for m in t.measurements}


def _judge(session: ManualInspection, image_path: Path) -> tuple[str, str]:
    session.open_images([image_path])
    result = session.inspect_next().result
    bad = [
        m.item_id
        for t in result.tool_results
        for m in t.measurements
        if m.item_id.startswith(("cover_", "gap_")) and m.judge().value == "NG" and m.item_id.count("_") == 1
    ]
    return result.judgment.value, ", ".join(bad[:4])


class Workspace:
    """시험 검사용 임시 데이터 폴더 (레시피·기준 이미지·보정 파일 복사). with 로 쓰면 끝에 지운다."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root
        self.root = Path(tempfile.mkdtemp(prefix="onevision_ref_"))

    def __enter__(self) -> Workspace:
        return self

    def __exit__(self, *_exc: object) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def copy_resource(self, rel: str) -> None:
        src, dst = self.data_root / rel, self.root / rel
        if src.is_file() and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    def write_recipe(self, data: dict[str, Any], registry: Registry) -> Path:
        """JSON → 임시 폴더 recipes/<id>.r<rev>.json (검사기가 읽는 형식으로 확인까지)."""
        for res in data.get("resources", {}).values():
            if isinstance(res, dict) and "path" in res:
                self.copy_resource(str(res["path"]))
        path = self.root / "recipes" / f"{data['recipe_id']}.r{data['revision']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        recipe = load_recipe(path, registry)  # 형식·해시 확인 (틀리면 DomainError)
        path.write_text(dumps(recipe, registry), encoding="utf-8")
        return path

    def write_image(self, rel: str, raw: bytes) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return path


def _warp_point(m: npt.NDArray[np.float64], x: float, y: float) -> tuple[float, float]:
    p = m @ np.array([x, y, 1.0])
    return round(float(p[0]), 1), round(float(p[1]), 1)


def propose(
    program: int,
    recipe_path: Path,
    data_root: Path,
    registry: Registry,
    image: npt.NDArray[np.uint8],
    source: str,
) -> Proposal:
    """새 이미지로 바꿨을 때의 레시피 후보 (라인 옮김 + 기준 고정)를 만든다. 파일은 바꾸지 않는다."""
    gray = to_gray(image)
    data: dict[str, Any] = json.loads(recipe_path.read_text(encoding="utf-8"))
    ref_name, ref_res = _reference_resource(data)
    old_ref = read_gray(data_root / str(ref_res["path"]))
    if old_ref.shape != gray.shape:
        raise DomainError(
            ErrorCode.INVALID_VALUE,
            f"이미지 크기가 기준과 다름: {gray.shape[1]}×{gray.shape[0]} (기준 {old_ref.shape[1]}×{old_ref.shape[0]})",
        )
    align = _step(data, "image_align")
    tool: Any = registry["image_align"]()
    config = {p.key: p.default for p in tool.spec.params} | dict(align["config"])
    region_doc = _region_resource(data, align)
    region = None
    if region_doc is not None:
        holes = tuple(tuple((float(x), float(y)) for x, y in h) for h in region_doc["holes"])
        region = PartRegion(tuple((float(x), float(y)) for x, y in region_doc["outer"]), holes)
    score, _matrix, _zoom, _sharp, _found, _ref, warp = tool._solve(gray, old_ref, config, region)
    warp = np.asarray(warp, np.float64)
    k = math.sqrt(abs(float(np.linalg.det(warp[:, :2]))))
    angle = math.degrees(math.atan2(float(warp[1, 0]), float(warp[0, 0])))
    h, w = gray.shape
    cx, cy = _warp_point(warp, w / 2, h / 2)
    new = json.loads(json.dumps(data))
    path_name = next(n for n, r in new["resources"].items() if r.get("type") == "bead_path")
    path = new["resources"][path_name]
    for seg in path["segments"]:
        seg["x1"], seg["y1"] = _warp_point(warp, seg["x1"], seg["y1"])
        seg["x2"], seg["y2"] = _warp_point(warp, seg["x2"], seg["y2"])
        seg["width"] = round(float(seg["width"]) * k, 1)
    for zone in path.get("keep_out", []):
        zone["cx"], zone["cy"] = _warp_point(warp, zone["cx"], zone["cy"])
        zone["width"] = round(float(zone["width"]) * k, 1)
        zone["height"] = round(float(zone["height"]) * k, 1)
        zone["angle_deg"] = round(float(zone.get("angle_deg", 0.0)) + angle, 2)
    new_region = _region_resource(new, _step(new, "image_align"))
    if new_region is not None:  # 부품 영역도 라인처럼 새 기준 자리로 옮김
        new_region["outer"] = [list(_warp_point(warp, x, y)) for x, y in new_region["outer"]]
        new_region["holes"] = [[list(_warp_point(warp, x, y)) for x, y in h] for h in new_region["holes"]]
    proposal = Proposal(
        program,
        recipe_path,
        str(data["recipe_id"]),
        int(data["revision"]),
        gray,
        source,
        new,
        float(score),
        k,
        (cx - w / 2, cy - h / 2),
        angle,
    )
    min_score = float(align["config"].get("min_score", 0.0))
    if score < min_score:
        proposal.warnings.append(f"정렬 점수 {score:.2f} < 기준 {min_score:.2f}: 다른 부품·위치일 수 있음")
    if abs(k - 1.0) > 0.05:
        proposal.warnings.append(f"크기 {k * 100:.0f} %: 카메라·부품 위치가 지금 기준과 많이 다름")
    # 기준 고정: 지금·새 기준 이미지에서 잰 라인 %
    raw = png_bytes(gray)
    with Workspace(data_root) as ws:
        image_path = ws.write_image("_new.png", raw)
        old_m = _measure(ws.write_recipe(data, registry), registry, ws.root, image_path)
        trial = json.loads(json.dumps(new))
        rel = f"{REFERENCE_DIR}/_candidate.png"
        ws.write_image(rel, raw)
        trial["resources"][ref_name] = {**trial["resources"][ref_name], "path": rel, "sha256": _sha(raw)}
        trial["revision"] = int(data["revision"]) + 1
        new_m = _measure(ws.write_recipe(trial, registry), registry, ws.root, image_path)
    cover_cfg = _step(data, "coverage")["config"]
    use_reference = bool(cover_cfg.get("use_reference"))
    drop_all = float(cover_cfg.get("line_drop_max", 0.0))
    for i, seg in enumerate(path["segments"], start=1):
        old_ref_pct, new_ref_pct = old_m.get(f"ref_cover_{i}"), new_m.get(f"ref_cover_{i}")
        if old_ref_pct is not None:
            proposal.old_reference.append(old_ref_pct)
        if new_ref_pct is not None:
            proposal.new_reference.append(new_ref_pct)
        if not use_reference or seg.get("line_ok_min") is not None or not seg.get("inspect", True):
            continue
        if old_ref_pct is None or new_ref_pct is None or abs(old_ref_pct - new_ref_pct) <= PIN_TOLERANCE:
            continue
        drop = float(seg["line_drop_max"]) if seg.get("line_drop_max") is not None else drop_all
        value = round(max(old_ref_pct - drop, 0.0), 3)
        seg["line_ok_min"] = value
        proposal.pinned.append((i, value))
    return proposal


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def recent_images(images_root: Path | None, program: int, limit: int = 40) -> list[Path]:
    """저장된 검사 원본 이미지 중 그 프로그램 최근 것 (결과 그림 _result 는 뺌)."""
    if images_root is None or not images_root.is_dir():
        return []
    found: list[Path] = []
    for folder in images_root.iterdir():
        if folder.is_dir() and folder.name.startswith(f"{program}_"):
            found += [p for p in folder.rglob("*.png") if not p.stem.endswith("_result")]
    found.sort(key=lambda p: p.name, reverse=True)
    return found[:limit]


def compare(
    proposal: Proposal,
    data_root: Path,
    registry: Registry,
    images: list[Path],
    progress: Callable[[int, int], None] | None = None,
) -> list[Verdict]:
    """지금 레시피와 새 레시피로 같은 이미지를 검사해 판정을 나란히 (기록·PLC 없음)."""
    old_data = json.loads(proposal.recipe_path.read_text(encoding="utf-8"))
    ref_name, _ = _reference_resource(old_data)
    raw = png_bytes(proposal.image)
    out: list[Verdict] = []
    with Workspace(data_root) as ws:
        old_session = ManualInspection(ws.write_recipe(old_data, registry), registry, ws.root)
        rel = f"{REFERENCE_DIR}/_candidate.png"
        ws.write_image(rel, raw)
        trial = json.loads(json.dumps(proposal.data))
        trial["resources"][ref_name] = {**trial["resources"][ref_name], "path": rel, "sha256": _sha(raw)}
        trial["revision"] = proposal.revision + 1
        new_session = ManualInspection(ws.write_recipe(trial, registry), registry, ws.root)
        for n, image in enumerate(images, start=1):
            try:
                old, old_detail = _judge(old_session, image)
                new, new_detail = _judge(new_session, image)
            except DomainError as e:
                old = new = "ERROR"
                old_detail = new_detail = str(e)
            out.append(Verdict(image.name, old, new, old_detail, new_detail))
            if progress is not None:
                progress(n, len(images))
    return out


def commit(proposal: Proposal, data_root: Path, registry: Registry, author: str = "관리자") -> Path:
    """새 기준 이미지와 다음 리비전을 저장한다 (예전 파일은 그대로). 저장한 레시피 경로."""
    raw = png_bytes(proposal.image)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    folder = proposal.recipe_path.parent
    revision = next_revision(folder, proposal.recipe_id)
    rel = f"{REFERENCE_DIR}/{proposal.recipe_id}_r{revision}_{stamp}.png"
    target = data_root / rel
    if target.exists():
        raise DomainError(ErrorCode.INVALID_VALUE, f"같은 이름의 기준 이미지가 이미 있음: {target.name}")
    data = json.loads(json.dumps(proposal.data))
    ref_name, _ = _reference_resource(data)
    data["resources"][ref_name] = {**data["resources"][ref_name], "path": rel, "sha256": _sha(raw)}
    data["revision"] = revision
    data["author"] = author
    pins = ", ".join(f"{i}번 {v:g}%" for i, v in proposal.pinned) or "없음"
    data["description"] = (
        f"{datetime.now():%m/%d %H:%M} 기준 이미지 바꿈 ({proposal.source})."
        f" 라인은 r{proposal.revision} 정렬 결과로 옮김"
        f" (정렬 점수 {proposal.score:.2f}, 크기 {proposal.scale * 100:.1f} %, 회전 {proposal.angle:.2f}°)."
        f" 판정 기준 유지 위해 고정한 라인: {pins} / r{proposal.revision}: " + str(data.get("description", ""))
    )
    out = folder / f"{proposal.recipe_id}.r{revision}.json"
    if out.exists():
        raise DomainError(ErrorCode.INVALID_VALUE, f"같은 이름의 레시피가 이미 있음: {out.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    try:
        if _sha(target.read_bytes()) != data["resources"][ref_name]["sha256"]:
            raise DomainError(ErrorCode.INTERNAL, "기준 이미지를 저장한 뒤 다시 읽은 내용이 다름")
        tmp = out.with_name(out.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        try:
            check = tmp.with_name(out.name)
            tmp.replace(check)
            recipe = load_recipe(check, registry)  # 형식·해시 확인
            check.write_text(dumps(recipe, registry), encoding="utf-8")
        except Exception:
            out.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
            raise
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return out
