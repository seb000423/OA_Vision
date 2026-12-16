"""수동 검사 작업: 레시피 파일 열기 → 사진 한 장 검사 → 화면에 넘길 결과 (D09, OPS-002 중 수동 검사).

입력은 사진 폴더(파일 카메라) 또는 실제 카메라(C1) 중 하나.
실제 카메라는 화면이 열고 닫는다 (레시피를 다시 열어도 연결 유지).

화면(ui)은 이 모듈만 부르고 결과를 보여 주기만 한다. 버튼 함수 안에서 영상 읽기·판정을 하지 않는다 (개발계획 3장).
Qt를 import하지 않으므로 화면 없이 시험·명령줄에서 같은 경로를 쓸 수 있다.
"""

import sqlite3
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import numpy.typing as npt

from onevision.application.cycle_log import Marks
from onevision.application.image_storage import ImageSaver, ProgramTag, Saved, result_picture
from onevision.application.judgment_text import poor_coating, reason_report
from onevision.devices.camera import Camera
from onevision.devices.fault_camera import Fault, FaultInjectingCamera
from onevision.devices.file_camera import FileCamera, read_image
from onevision.domain.calibration import calibration_versions
from onevision.domain.context import ExecutionContext
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.frame import FrameRef
from onevision.domain.geometry import RectROI
from onevision.domain.result import InspectionResult
from onevision.domain.status import Judgment
from onevision.engine.recipe import Recipe, Registry
from onevision.engine.runner import Engine
from onevision.storage.dataset import file_sha256
from onevision.storage.recipe_file import RecipeFile, load_recipe
from onevision.storage.results import ResultStore
from onevision.tools.blob import Blob

IMAGE_SUFFIXES = (".png", ".bmp", ".jpg", ".jpeg", ".tif", ".tiff")
# 이 도구들의 확인 그림(view)을 운전 화면에 영상 대신 보인다 (도포: 라인 번호·NG 구간, 캘리퍼: 에지·치수선 11/18).
# 둘 이상 있으면 레시피 뒤쪽 단계 그림
PICTURE_TOOLS = ("coating", "caliper")
# 이 도구들의 판정 그림(view_ng)은 화면에는 안 보이고 NG 사진을 저장할 때만 결과 그림으로 쓴다 (12/2)
SAVED_NG_TOOLS = ("coverage",)


@dataclass(frozen=True)
class Overlay:
    """영상 위에 그릴 것. 좌표는 모두 원본 영상 픽셀 (화면 배율과 무관)."""

    rois: tuple[RectROI, ...]
    blobs: tuple[Blob, ...]
    # 영상 대신 보일 검사 결과 그림 (도포 도구의 확인 그림: 정렬된 영상 위 띠·끊김·라인 번호·NG 구간, 11/16).
    # 이 그림은 정렬 뒤 좌표라 원본 좌표인 rois·blobs는 그 위에 그리지 않는다
    picture: npt.NDArray[np.uint8] | None = None
    # 운전 화면 '판정만' 그림 (도포 view_ng: 띠는 가는 선, 판정에 걸린 것만 칠함, 11/25). 없으면 picture를 씀
    judged: npt.NDArray[np.uint8] | None = None
    # NG 사진을 저장할 때만 쓰는 그림 (도포 덮임 비율 view_ng: 정렬된 영상 위 라인 상자·번호·덮이지 않은 구간, 칠 없음).
    # 운전 화면에는 보이지 않는다 (12/2 사용자: 화면은 사진만, NG 저장 그림에만 라인·불량 구간)
    saved_ng: npt.NDArray[np.uint8] | None = None
    # 운전 화면 '검사 영역' 켰을 때 그림 (도포 덮임 비율 view_area: saved_ng + OK 라인 초록 테두리, 12/14 사용자)
    area: npt.NDArray[np.uint8] | None = None


def saved_picture(result: InspectionResult, overlay: Overlay) -> npt.NDArray[np.uint8] | None:
    """저장하는 결과 그림의 바탕: 화면용 결과 그림이 있으면 그것 (도포 끊김·캘리퍼, 전과 같음).
    없으면 NG일 때만 저장용 판정 그림 (도포 덮임 비율: 라인·불량 구간). None이면 원본 사진에 판정 글자만.

    도포 상태 불량(정렬 점수 미달)은 미세 맞춤이 안 된 영상이라 라인이 엉뚱한 자리에 그려지므로 표시 없이 저장한다."""
    if overlay.picture is not None:
        return overlay.picture
    if result.judgment is Judgment.NG and not poor_coating(result):
        return overlay.saved_ng
    return None


@dataclass(frozen=True)
class ManualResult:
    source: Path | None  # 검사한 사진 파일 (카메라로 찍었으면 None)
    frame: FrameRef
    result: InspectionResult
    overlay: Overlay
    record_error: str | None = None  # 결과 DB 기록 실패 사유 (기록했거나 기록하지 않는 설정이면 None)
    saved: Saved | None = None  # 자동 저장한 영상 (저장 안 했으면 None)
    save_error: str | None = None  # 영상 저장 실패 사유 (대기열 가득 등. 검사는 그대로)

    @property
    def label(self) -> str:
        """화면 표에 보일 이름: 사진 파일 이름 또는 카메라 영상 번호."""
        return self.source.name if self.source is not None else f"{self.frame.camera_id} #{self.frame.frame_id}"


def image_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)


def reread(source: Path) -> npt.NDArray[np.uint8]:
    """지난 검사의 사진을 파일에서 다시 읽는다 (최근 결과 보기). 검사 때와 같이 생긴 그대로. 못 읽으면 DomainError."""
    return read_image(source)


class ManualInspection:
    def __init__(
        self,
        recipe_path: Path,
        registry: Registry,
        data_root: Path,
        station_id: str = "desk",
        store: ResultStore | None = None,
        saver: ImageSaver | None = None,
    ) -> None:
        """store: 검사마다 결과를 기록할 DB (없으면 기록 안 함). 열고 닫는 것은 부른 쪽이 한다.
        saver: 검사 영상 자동 저장 (없으면 저장 안 함, 시스템 → 저장 설정)."""
        self.recipe_path = recipe_path
        self._data_root = data_root
        self._registry = registry
        self._store = store
        self.saver = saver
        self.recipe_sha256 = file_sha256(recipe_path)
        self.recipe_file = load_recipe(recipe_path, registry)  # 파일에 적힌 그대로 (편집기의 편집본이 여기서 시작)
        self._engine = Engine(self.recipe_file.build(data_root), registry)
        # 한 번 연 레시피 (PLC 프로그램 번호로 오갈 때 다시 읽지 않음). 키 = (파일 위치, 파일 고유값)
        self._opened: dict[tuple[Path, str], tuple[RecipeFile, Engine]] = {
            (recipe_path.resolve(), self.recipe_sha256): (self.recipe_file, self._engine)
        }
        self._station_id = station_id
        self._files: FileCamera | None = None  # 사진 폴더 입력일 때만
        self._grabber: Camera | None = None  # 실제로 grab을 부르는 카메라 (장애 재현 때는 실패 주입 카메라로 감쌈)
        self._grabbed = 0  # 지금 연 사진 중 꺼낸 수 (읽기 실패 포함)
        self._count = 0  # 이 작업에서 한 검사 수 (요청 ID에 씀)
        # 요청 ID 앞머리 (새 프로그램 12/14): "plc" 생산 · "bypass" 바이패스 · "test" 테스트 모드.
        # 기록 화면이 이 앞머리로 바이패스·시험 검사를 따로 세고 거른다 (DB 표는 그대로)
        self.request_prefix = "manual"
        # 판정 이유 글에 쓸 도구 이름 (도구 종류 ID → 한국어 이름). 검사마다 도구를 만들지 않게 한 번만
        self._tool_names = {
            spec.tool_type_id: spec.display_name for spec in (make().spec for make in registry.values())
        }

    def switch_recipe(self, recipe_path: Path) -> bool:
        """지금 검사할 레시피를 바꾼다 (PLC 프로그램 번호, 키엔스 프로그램 전환처럼, 11/25). 입력(사진·카메라)·
        기록·저장 설정은 그대로. 바뀌었으면 True. 못 열면 DomainError·OSError이고 지금 레시피 그대로."""
        sha = file_sha256(recipe_path)
        if recipe_path.resolve() == self.recipe_path.resolve() and sha == self.recipe_sha256:
            return False
        key = (recipe_path.resolve(), sha)
        opened = self._opened.get(key)
        if opened is None:
            recipe_file = load_recipe(recipe_path, self._registry)
            opened = (recipe_file, Engine(recipe_file.build(self._data_root), self._registry))
            self._opened[key] = opened
        self.recipe_path, self.recipe_sha256 = recipe_path, sha
        self.recipe_file, self._engine = opened
        return True

    @property
    def recipe_version(self) -> str:
        return self._engine.recipe.version

    @property
    def recipe(self) -> Recipe:
        """실행 중인 레시피 (읽기 전용 스냅샷). 편집기가 단계·설정·자원을 보여 줄 때 쓴다."""
        return self._engine.recipe

    @property
    def steps(self) -> list[tuple[str, str]]:
        """실행 순서대로 (노드 ID, 도구 종류)."""
        return [(step.node_id, step.tool_type_id) for step in self._engine.recipe.steps]

    def open_images(self, paths: Sequence[Path], faults: Mapping[int, Fault] | None = None, start: int = 0) -> None:
        """faults: 장애 재현 (D10). 검사 순번(0부터) → 그 사진을 받을 때 일부러 낼 고장.
        start: 처음 꺼낼 사진 번호 (사진을 더하거나 뺀 뒤 보던 자리를 이어 갈 때)."""
        camera = FileCamera(paths)
        grabber: Camera = FaultInjectingCamera(camera, faults) if faults else camera
        grabber.open()  # 사진이 없으면 여기서 INPUT_MISSING
        self.clear_input()
        self._files, self._grabber = camera, grabber
        self._grabbed = 0
        if start:
            camera.seek(start)  # 장수와 같으면 목록 끝 (남은 사진 0)
            self._grabbed = start

    def go_to(self, index: int) -> None:
        """다음에 꺼낼 사진을 index번(0부터)으로 옮긴다 (사진 목록에서 누름·이전 사진·번호로 가기).
        뒤로 가도 그 사진을 다시 검사할 뿐 이전 결과를 다시 쓰지 않는다. 사진 입력이 아니면 거절."""
        if self._files is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, "사진 입력일 때만 사진을 골라 검사할 수 있음")
        if not 0 <= index < len(self._files.paths):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"사진 번호 {index + 1}이 1~{len(self._files.paths)} 밖")
        self._files.seek(index)
        self._grabbed = index

    def add_images(self, paths: Sequence[Path]) -> int:
        """사진을 목록에 더한다 (이미 있는 사진은 빼고, 이름 순서로 다시 정렬). 보던 사진에서 이어 간다.
        사진 입력이 없으면 새로 연다. 더한 장수를 돌려준다."""
        old = self.paths
        new = [p for p in dict.fromkeys(paths) if p not in old]
        if not new:
            return 0
        current = self.position
        merged = sorted([*old, *new], key=lambda p: p.name)
        after = 0 if current is None else merged.index(old[current]) + 1
        self.open_images(merged, start=after)
        return len(new)

    def remove_image(self, index: int) -> None:
        """index번 사진을 목록에서 뺀다 (파일은 그대로). 마지막 한 장은 뺄 수 없음."""
        paths = self.paths
        if not 0 <= index < len(paths):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"사진 번호 {index + 1}이 1~{len(paths)} 밖")
        if len(paths) == 1:
            raise DomainError(ErrorCode.INVALID_CONFIG, "마지막 한 장은 뺄 수 없음 (다른 사진을 먼저 여세요)")
        nxt = self._grabbed - (1 if index < self._grabbed else 0)
        rest = paths[:index] + paths[index + 1 :]
        self.open_images(rest, start=nxt)

    @property
    def position(self) -> int | None:
        """마지막으로 꺼낸 사진 번호 (0부터). 아직 안 꺼냈거나 사진 입력이 아니면 None."""
        return None if self._files is None or self._grabbed == 0 else self._grabbed - 1

    def use_camera(self, camera: Camera) -> None:
        """이미 연 실제 카메라를 입력으로 쓴다. 카메라를 열고 닫는 것은 부른 쪽(화면)이 한다."""
        self.clear_input()
        self._grabber = camera

    def clear_input(self) -> None:
        """입력을 뗀다. 사진 폴더는 여기서 닫고, 실제 카메라는 닫지 않는다."""
        if self._files is not None and self._grabber is not None:
            self._grabber.close()
        self._files, self._grabber = None, None
        self._grabbed = 0

    @property
    def uses_camera(self) -> bool:
        return self._grabber is not None and self._files is None

    @property
    def can_inspect(self) -> bool:
        """사진 폴더면 남은 사진이 있을 때, 카메라면 연결되어 있는 동안."""
        return self.uses_camera or self.remaining > 0

    @property
    def paths(self) -> list[Path]:
        """검사할 순서대로 연 사진 (파일 카메라가 이름순으로 정렬함). 사진을 열지 않았으면 빈 목록."""
        return [] if self._files is None else list(self._files.paths)

    @property
    def remaining(self) -> int:
        """아직 검사하지 않은 사진 수. 사진을 열지 않았거나 카메라 입력이면 0."""
        return 0 if self._files is None else len(self._files.paths) - self._grabbed

    def next_frame(self) -> tuple[FrameRef, Path | None]:
        """다음 사진(카메라면 한 장)을 꺼내기만 한다. 저장된 레시피로 검사하지 않고 결과 DB에도 남기지 않는다.
        11/10: 편집기에서 사진을 넘기며 편집본을 시험하려고 운전 화면을 오가야 했음 (시험 사진이 생산 기록에
        섞이지 않게 기록은 안 함). 운전 F8과 같은 순서를 써서, 운전으로 돌아가 F8을 누르면 그다음 사진이다."""
        if self._grabber is None:
            raise RuntimeError("입력(사진·카메라)을 열기 전에 사진을 꺼냄")
        self._grabbed += 1  # 읽기에 실패해도 그 사진은 지나간다 (inspect_next와 같음)
        frame = self._grabber.grab(1.0)
        source = self._files.source(frame.frame_id) if self._files is not None else None
        return frame, source

    def inspect_next(
        self, choose: Callable[[FrameRef], bool] | None = None, marks: Marks | None = None
    ) -> ManualResult:
        """choose: 찍은 영상을 보고 검사 전에 레시피를 바꿀 기회 (자동 운전에서 놓인 면에 맞는 레시피로, 11/26).
        그 안에서 switch_recipe를 부르면 이 영상부터 바뀐 레시피로 검사·기록한다. True를 돌려주면(레시피 노출로 바꿔
        이 영상은 예전 노출) 한 장 다시 찍어 그것을 검사한다.
        marks: 단계별 시간을 적을 곳 (자동 운전 시간 기록, 11/27). 없으면 안 잼."""
        if self._grabber is None:
            raise RuntimeError("입력(사진·카메라)을 열기 전에 검사를 부름")
        self._grabbed += 1  # 읽기에 실패해도 그 사진은 지나간다 (FileCamera와 같음)
        frame = self._grabber.grab(1.0)
        if marks is not None:
            marks.mark("촬영 (영상 받기)")
        if choose is not None:
            again = choose(frame)
            if marks is not None:
                marks.mark("놓인 면 확인 (다르면 검사 설정·노출 바꾸기까지)")
            if again:
                frame = self._grabber.grab(1.0)
                if marks is not None:
                    marks.mark("노출 바꾼 뒤 다시 촬영")
        self._count += 1
        context = ExecutionContext(
            uuid.uuid4().hex,
            f"{self.request_prefix}-{self._count}",
            self._station_id,
            self.recipe_version,
            calibration_versions(self._engine.recipe.resources),
        )
        started = datetime.now(UTC)
        run = self._engine.run(frame, context)
        finished = datetime.now(UTC)
        if marks is not None:
            marks.mark("검사 계산 전체")
            for tool in run.result.tool_results:  # 위 '검사 계산 전체' 안의 도구별 시간 (합에 다시 더하지 않음)
                marks.add(f"  └ 도구 {tool.tool_id} ({tool.tool_type_id})", tool.duration_s * 1000.0)
            marks.restart()
        rois = tuple(r for r in self._engine.recipe.resources.values() if isinstance(r, RectROI))
        blobs = tuple(b for v in run.outputs.values() if isinstance(v, (list, tuple)) for b in v if isinstance(b, Blob))
        source = self._files.source(frame.frame_id) if self._files is not None else None
        picture: npt.NDArray[np.uint8] | None = None
        judged: npt.NDArray[np.uint8] | None = None
        for step in reversed(self._engine.recipe.steps):  # 뒤쪽 단계 그림, 판정만 그림도 같은 단계 것
            view = run.outputs.get(f"{step.node_id}.view")
            if step.tool_type_id in PICTURE_TOOLS and isinstance(view, np.ndarray):
                picture = view
                ng_view = run.outputs.get(f"{step.node_id}.view_ng")
                judged = ng_view if isinstance(ng_view, np.ndarray) else None
                break
        saved_ng: npt.NDArray[np.uint8] | None = None
        area: npt.NDArray[np.uint8] | None = None
        for step in reversed(self._engine.recipe.steps):
            ng_view = run.outputs.get(f"{step.node_id}.view_ng")
            if step.tool_type_id in SAVED_NG_TOOLS and isinstance(ng_view, np.ndarray):
                saved_ng = ng_view
                area_view = run.outputs.get(f"{step.node_id}.view_area")
                area = area_view if isinstance(area_view, np.ndarray) else None
                break
        overlay = Overlay(rois, blobs, picture, judged, saved_ng, area)
        saved, save_error = self._save(run.result, frame, overlay, source)
        if marks is not None:
            marks.mark("영상 저장 넘기기")
        recorded = source if source is not None else (saved.original if saved is not None else None)
        error = self._record(run.result, context, recorded, started, finished)
        if marks is not None:
            marks.mark("결과 DB 기록")
        return ManualResult(source, frame, run.result, overlay, error, saved, save_error)

    def _save(
        self, result: InspectionResult, frame: FrameRef, overlay: Overlay, source: Path | None
    ) -> tuple[Saved | None, str | None]:
        """시스템 → 저장 설정대로 영상과 판정 이유 글을 저장 일꾼에 넘긴다. 실패해도 검사는 그대로 (사유만 돌려줌).
        source: 사진 폴더 입력이면 그 사진 (원본을 따로 저장하지 않고 글에 이 경로를 적음)."""
        if self.saver is None:
            return None, None
        boxes = tuple((r.cx, r.cy, r.width, r.height, r.angle_deg) for r in overlay.rois)
        at = frame.acquired_at.astimezone()
        recipe = self.recipe_file
        program = f"{recipe.name} ({recipe.recipe_id} r{recipe.revision})"

        def reason(original: Path | None) -> str:
            image = original or source
            return reason_report(result, at, program, str(image) if image is not None else "", self._tool_names)

        picture = saved_picture(result, overlay)

        try:
            saved = self.saver.save(
                frame.image,
                result.judgment,
                ProgramTag.of(recipe),
                at,
                result.product_id,
                source is not None,
                lambda: result_picture(frame.image, result.judgment, boxes, picture),
                reason,
            )
        except (DomainError, OSError) as e:
            return None, str(e)
        return saved, None

    def _record(
        self,
        result: InspectionResult,
        context: ExecutionContext,
        source: Path | None,
        started: datetime,
        finished: datetime,
    ) -> str | None:
        """결과를 DB에 남긴다. 실패해도 검사는 멈추지 않고 사유만 돌려준다 (멈출지는 설비별 정책, P4)."""
        if self._store is None:
            return None
        try:
            self._store.record(result, context, self.recipe_sha256, started, finished, self._source_text(source))
        except (DomainError, sqlite3.Error, OSError) as e:
            return str(e)
        return None

    def _source_text(self, source: Path | None) -> str | None:
        """사진 위치를 데이터 폴더 기준 상대 경로로 (PC마다 드라이브 문자가 달라도 찾게). 밖이면 절대 경로."""
        if source is None:
            return None
        try:
            return source.resolve().relative_to(self._data_root.resolve()).as_posix()
        except ValueError:
            return str(source.resolve())
