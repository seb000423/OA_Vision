"""운전 흐름 (화면 없는 부분). PLC 신호 → 프로그램 번호 → 레시피·노출 → 촬영 → 검사 → 회신.

검사·카메라·PLC 코드는 vision_개선(현장에서 쓰는 v16 + 수정)에서 그대로 가져온 것을 쓴다:
- PLC 주고받기: application/plc_link.py PlcLink (D6000 검사 시작·11 검사 중, D6001 연결 상태, D6002 결과 1·2·3,
  D6003 프로그램 번호, D6004 오류 코드). 트리거가 오면 통신 스레드가 메인 스레드에 검사를 맡기고 10초까지 기다린다.
- 검사: application/manual.py ManualInspection (레시피 → 엔진 → DB 기록·영상 저장).
- 카메라: ui/camera_control.py CameraControl (레시피마다 노출, 끊기면 자동으로 다시 연결).
그래서 '프로그램 번호의 레시피로 바꾸기 → 노출 넣기 → 신호 전 영상 버리기 → 촬영 → 검사 → 회신' 순서는 v16과 같다.

새 동작 (12/14 사용자 결정, v16과 다름):
- 운전 시작·정지 버튼이 없다. 켜면 늘 트리거를 기다린다 (v16도 트리거는 늘 검사했음).
- 바이패스: 켜면 트리거마다 그대로 촬영·검사·기록하되, 영상을 모두 저장하고 PLC에는 늘 1(OK)을 보낸다.
  촬영·검사를 못 해도 1. 기록에는 요청 ID 앞머리 'bypass'로 남아 따로 센다. 프로그램을 다시 켜면 꺼져 있다.
- 테스트 모드: 라이브 + 화면에서 검사 (PLC 회신 없음, 기록 앞머리 'test'). 테스트 중 트리거가 오면 테스트를
  끝내고 보통 검사·회신 (v16과 같은 결과).
- 사진으로 시험 (사무실): 카메라 대신 사진 폴더를 입력으로 쓸 수 있다. 끝까지 가면 처음부터 다시.
"""

import csv
import json
import queue
import shutil
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt
from PySide6.QtCore import QObject, QTimer, Signal

from onevision.application.cycle_log import MAIN, TOTAL, Marks, write_cycle
from onevision.application.events import EventLog
from onevision.application.face_pick import FacePick, Template
from onevision.application.image_storage import Counters, ImageSaver, StorageSettings
from onevision.application.manual import ManualInspection, ManualResult, image_files
from onevision.application.plc_link import LinkState, PlcLink, PlcSettings
from onevision.application.program_list import ProgramEntry, find_program, scan_programs
from onevision.devices.mvs_camera import CameraInfo, MvsCamera, find_cameras
from onevision.devices.xgt import CPU_INFO, XgtClient
from onevision.devices.xgt_sim import XgtSimulator
from onevision.domain.alarm_code import AlarmCode, alarm_of
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.event import EventKind
from onevision.domain.frame import FrameRef
from onevision.domain.geometry import BeadPath, line_names
from onevision.domain.status import Judgment
from onevision.engine.recipe import Registry
from onevision.storage.camera_settings import load_recipe_exposure
from onevision.storage.plc_settings import load_plc_settings, save_plc_settings
from onevision.storage.recipe_file import find_revision_file, load_recipe, move_into_folders
from onevision.storage.results import ResultStore
from onevision.storage.runlog import log, log_folder
from onevision.storage.storage_settings import COUNTER_FILE, load_storage_settings, save_storage_settings
from onevision.ui.camera_control import CameraControl
from onevision.ui.summary import Summary, summarize

AUTO_INSPECT_TIMEOUT_S = 10.0  # v16과 같음: 넘으면 '이상'(3)
DATA_RECIPES = "recipes"
IMAGES_FOLDER = "images"
SHOW_WIDTH = 1000  # 화면·최근 기록에 남기는 사진 너비 (원본 2448보다 작게, 메모리 아끼기)
# 최근 검사 이력: 초기화 전까지 모든 세트를 번호대로 둠 (12/14 사용자). 메모리를 아끼려고 화면용 이미지는
# 마지막 IMAGE_SETS 세트만 들고 있고, 그 앞 세트는 판정만 (이미지는 [기록] 화면에서 봄)
IMAGE_SETS = 30
SET_PAIR_S = 120.0  # ①이 찍히고 이 시간 안에 ②가 오면 같은 부품(세트)으로 묶음
PROGRAMS = (1, 2)
# 면 자동 선택 (face_pick.py) 꺼 둠. 12/15 현장 기록: 면(단면·웨이브핀)은 ①② 모두 섞여 들어오지만 판정·정렬 차이는
# 면이 아니라 ①② 찍히는 자리 차이였음 → ①② 각자 자기 자리 기준 사진을 씀.
# 켜면 ①② 기준 사진이 다를 때 더 닮은 쪽 레시피로 검사
FACE_PICK = False
# 수량 기록 (12/14): 결과 폴더/수량기록/수량_기록.csv (엑셀로 바로 열림), 마지막 초기화 시각은 system/count_reset.json
COUNT_LOG = Path("수량기록") / "수량_기록.csv"
RESET_FILE = Path("system") / "count_reset.json"
COUNT_NAMES = {
    "sets": "세트",
    "ok": "OK",
    "ng": "NG",
    "error": "검사 불가",
    "bypass": "바이패스",
    # 바이패스 세트의 실제 판정 (12/14 사용자: 바이패스는 실제 값을 보려고 켜는 것)
    "bypass_ok": "바이패스 실제 OK",
    "bypass_ng": "바이패스 실제 NG",
    "bypass_error": "바이패스 실제 검사 불가",
}


@dataclass
class Shot:
    """검사 한 번 (한 면)."""

    program: int  # 1·2 (번호를 모르면 0)
    judgment: Judgment
    at: datetime
    recipe_label: str  # 예: coverage_uni_1 r2
    exposure: str
    image: npt.NDArray[np.uint8] | None  # 화면용 (줄인 것). 촬영 못 했으면 None
    summary: Summary
    took_ms: float
    mode: str  # plc · bypass · test
    no_image_reason: str = ""
    inspection_id: str = ""
    area_image: npt.NDArray[np.uint8] | None = None  # '검사 영역' 켰을 때 (OK 라인 초록·NG 빨강). 없으면 image
    plain_image: npt.NDArray[np.uint8] | None = None  # 'NG 위치' 껐을 때 표시 없는 원본 (NG일 때만, 아니면 image)


@dataclass
class ShotSet:
    """부품 하나 = ①과 ②. 한쪽이 없으면 None (화면에 NO IMAGE)."""

    number: int
    at: datetime
    shots: dict[int, Shot | None] = field(default_factory=lambda: {1: None, 2: None})
    bypass: bool = False

    @property
    def judgment(self) -> str:
        found = [s.judgment for s in self.shots.values() if s is not None]
        if any(j is Judgment.ERROR for j in found):
            return "검사 불가"
        if any(j is Judgment.NG for j in found):
            return "NG"
        if len(found) == len(PROGRAMS) and all(j is Judgment.OK for j in found):
            return "OK"
        return "-"  # 아직 다른 면을 기다림


def small(image: npt.NDArray[np.uint8]) -> npt.NDArray[np.uint8]:
    h, w = image.shape[:2]
    if w <= SHOW_WIDTH:
        return image.copy()
    scale = SHOW_WIDTH / w
    return np.asarray(cv2.resize(image, (SHOW_WIDTH, round(h * scale)), interpolation=cv2.INTER_AREA), np.uint8)


class Runner(QObject):
    shot_ready = Signal(object)  # Shot (운전·테스트 둘 다)
    sets_changed = Signal()  # 최근 세트·수량
    state_changed = Signal()  # 배지·램프 (검사 중, 바이패스, 테스트, PLC, 카메라)
    plc_log = Signal(str)
    test_stopped = Signal(str)  # 테스트 모드가 꺼짐 (이유)
    capture_stopped = Signal(str)  # 기준 이미지 촬영 라이브가 꺼짐 (이유)
    _requested = Signal()  # 통신 스레드 → 메인 스레드

    def __init__(
        self,
        registry: Registry,
        data_root: Path | None,
        results_path: Path | None,
        events: EventLog,
        find: Callable[[], list[CameraInfo]] = find_cameras,
        make_camera: Callable[[str], MvsCamera] = MvsCamera,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.registry = registry
        self.data_root = data_root
        self.results_path = results_path
        self.events = events
        self.recipe_dir = data_root / DATA_RECIPES if data_root is not None else None
        self._names_cache: dict[str, list[str] | None] = {}
        self.store = self._open_store()
        self.storage_settings = self._load_storage()
        from onevision.storage.image_writer import ImageWriter

        self.image_writer = ImageWriter()
        self.saver = self._make_saver()
        self.cameras = CameraControl(find, make_camera, self, data_root, events)
        self.cameras.connection_changed.connect(self.state_changed)
        self.programs: dict[int, ProgramEntry] = {}
        self.program_error = ""
        self.session: ManualInspection | None = None
        self.photo_paths: list[Path] = []  # 사진으로 시험 (카메라 대신)
        self.face_pick = FacePick(data_root if data_root is not None else Path())
        self._logged_versions: set[str] = set()  # 프로그램 바꿈을 운영 기록에 남긴 레시피 버전
        self.last_face: tuple[int, dict[int, float]] | None = None  # 마지막 면 고르기 (고른 번호, 점수)
        self._move_recipes()
        self.reload_programs()
        # PLC
        self.link: PlcLink | None = None
        self.sim: XgtSimulator | None = None
        self.plc_settings = self._load_plc()
        self.plc_auto = bool(load_plc_settings(data_root).get("auto_connect", True)) if data_root else False
        self.last_alarm: AlarmCode | None = None
        self._requests: queue.Queue[tuple[threading.Event, list[Judgment], int | None, float]] = queue.Queue()
        self.last_marks: Marks | None = None  # 마지막 검사의 단계별 시간 (사이클 기록용)
        self._cycle_no = 0
        self.log_cleared_at: datetime | None = None  # 시스템 로그 [지우기] 시각 (화면만, 기록은 DB에 남음)
        self._requested.connect(self._run_requests)
        # 상태
        self.bypass = False  # 켤 때마다 꺼짐 (12/14 결정)
        self.test_active = False
        self.capture_active = False  # 검사 설정 → 기준 이미지 탭의 라이브 (12/15)
        self._file_sessions: dict[Path, ManualInspection] = {}  # 이미지 테스트용 검사기
        self.stopped = False  # 정지 (켤 때는 항상 운전)
        self.inspecting = False
        self.sets: deque[ShotSet] = deque()
        self._set_no = 0
        self.counts = dict.fromkeys(COUNT_NAMES, 0)
        self._count_offset = dict(self.counts)
        self._counted: set[int] = set()
        self._day = datetime.now().date()
        self._count_since = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)  # 지금 수량을 센 시작
        self._last_since = self._count_since
        self._load_today()
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._every_second)
        self._clock.start(1000)

    # ── 준비 ──
    def _open_store(self) -> ResultStore | None:
        if self.results_path is None:
            return None
        try:
            return ResultStore(self.results_path)
        except Exception as e:  # noqa: BLE001  결과 DB를 못 열어도 검사는 함 (기록만 안 함)
            self.events.add(EventKind.ALARM, "시스템", AlarmCode.RESULT_DB.tag("결과 DB 열기 실패"), detail=str(e))
            return None

    def _settings_root(self) -> Path | None:
        return None if self.results_path is None else self.results_path.parent

    def _load_storage(self) -> StorageSettings:
        root = self._settings_root()
        if root is None:
            return StorageSettings()
        try:
            return StorageSettings.from_dict(load_storage_settings(root))
        except DomainError as e:
            self.events.add(
                EventKind.ALARM, "시스템", AlarmCode.SETTINGS_FILE.tag("영상 저장 설정 읽기 실패"), detail=str(e)
            )
            return StorageSettings()

    def image_root(self) -> Path | None:
        if self.storage_settings.folder:
            return Path(self.storage_settings.folder)
        root = self._settings_root()
        return None if root is None else root / IMAGES_FOLDER

    def _make_saver(self) -> ImageSaver | None:
        root, settings_root = self.image_root(), self._settings_root()
        if root is None or settings_root is None:
            return None
        try:
            data = load_storage_settings(settings_root, COUNTER_FILE)
        except DomainError:
            data = {}

        def keep(values: dict[str, object]) -> None:
            try:
                save_storage_settings(settings_root, values, COUNTER_FILE)
            except OSError:
                pass  # 카운터 파일을 못 써도 저장 일꾼은 같은 이름을 덮어쓰지 않음

        return ImageSaver(self.storage_settings, root, self.image_writer, Counters(data, keep))

    def line_names_of(self, recipe_version: str) -> list[str] | None:
        """기록의 'coverage_uni_1@2' → 그 리비전 라인 이름 (라인3_2 …). 파일이 없으면 None (L 번호로 보임)."""
        if recipe_version in self._names_cache:
            return self._names_cache[recipe_version]
        names: list[str] | None = None
        recipe_id, _, revision = recipe_version.partition("@")
        if self.recipe_dir is not None and revision.isdigit():
            try:
                recipe = load_recipe(find_revision_file(self.recipe_dir, recipe_id, int(revision)), self.registry)
                path = next((r for r in recipe.resources.values() if isinstance(r, BeadPath)), None)
                names = line_names(path.segments) if path is not None else None
            except DomainError, OSError:
                names = None
        self._names_cache[recipe_version] = names
        return names

    def _move_recipes(self) -> None:
        """12/15: recipes 바로 아래 레시피 파일을 레시피 이름 폴더로 (한 번만, 내용 그대로)."""
        if self.recipe_dir is None:
            return
        try:
            moved = move_into_folders(self.recipe_dir)
        except OSError as e:
            self.events.add(EventKind.ALARM, "검사 설정", f"레시피 폴더 정리 실패: {e}", "")
            return
        if moved:
            self.events.add(
                EventKind.SETTING,
                "검사 설정",
                f"레시피 파일 {len(moved)}개를 레시피별 폴더로 옮김",
                "",
                detail=", ".join(moved),
            )

    def reload_programs(self) -> None:
        """레시피 폴더에서 프로그램 1·2 (각 ID의 마지막 리비전). 운전 레시피는 ①로 시작한다."""
        self.programs = {}
        self.program_error = ""
        if self.recipe_dir is None:
            self.program_error = "데이터 폴더(.env ONEVISION_DATA_DIR)가 없음"
            self.state_changed.emit()
            return
        for entry in scan_programs(self.recipe_dir, self.registry):
            number = entry.recipe.program_no.strip() if entry.recipe is not None else ""
            if number.isdigit() and int(number) in PROGRAMS and int(number) not in self.programs:
                self.programs[int(number)] = entry
        missing = [n for n in PROGRAMS if n not in self.programs]
        if missing:
            self.program_error = f"프로그램 {', '.join(map(str, missing))}번 레시피가 없음 ({self.recipe_dir})"
        first = self.programs.get(1) or next(iter(self.programs.values()), None)
        if first is not None and self.data_root is not None:
            try:
                self.session = ManualInspection(
                    first.path, self.registry, self.data_root, store=self.store, saver=self.saver
                )
            except (DomainError, OSError) as e:
                self.session = None
                self.program_error = f"레시피를 열 수 없음: {e}"
        self.state_changed.emit()

    def exposure_of(self, recipe_id: str) -> str:
        if self.data_root is None or self.cameras.info is None:
            info_serial = ""
        else:
            info_serial = self.cameras.info.serial
        if self.data_root is None:
            return "-"
        serial = info_serial or self._only_saved_serial()
        if not serial:
            return "-"
        try:
            return load_recipe_exposure(self.data_root, serial, recipe_id) or "-"
        except DomainError:
            return "-"

    def _only_saved_serial(self) -> str:
        from onevision.storage.camera_settings import saved_serials

        try:
            serials = saved_serials(self.data_root) if self.data_root is not None else []
        except DomainError:
            return ""
        return serials[0] if serials else ""

    # ── 입력 ──
    @property
    def input_ready(self) -> bool:
        return self.session is not None and (self.cameras.camera is not None or bool(self.photo_paths))

    @property
    def input_text(self) -> str:
        if self.cameras.camera is not None:
            return "카메라"
        if self.photo_paths:
            return f"이미지 {len(self.photo_paths)}장 (시험)"
        return "없음"

    def use_photos(self, folder: Path | None) -> int:
        """사진으로 시험: 카메라 대신 이 폴더의 사진을 차례로 쓴다 (None = 그만)."""
        self.photo_paths = image_files(folder) if folder is not None else []
        if self.session is not None and self.cameras.camera is None and self.photo_paths:
            self.session.open_images(self.photo_paths)
        self.state_changed.emit()
        return len(self.photo_paths)

    def _prepare_input(self) -> None:
        session = self.session
        if session is None:
            return
        camera = self.cameras.camera
        if camera is not None:
            if not session.uses_camera:
                session.use_camera(camera)
        elif self.photo_paths and session.remaining == 0:
            session.open_images(self.photo_paths)  # 끝까지 갔으면 처음부터 (시험용)

    # ── 검사 한 번 (메인 스레드) ──
    def inspect(self, program: int | None, mode: str) -> Shot:
        """mode: plc · bypass · test. 실패해도 예외를 내지 않고 검사 불가 Shot (PLC에는 3, 바이패스면 1)."""
        started = time.perf_counter()
        self.inspecting = True
        self.state_changed.emit()
        try:
            return self._inspect(program, mode, started)
        finally:
            self.inspecting = False
            self.state_changed.emit()

    def _inspect(self, program: int | None, mode: str, started: float) -> Shot:
        session = self.session
        self.last_alarm = AlarmCode.CANNOT_INSPECT
        number = program or 0
        if session is None:
            return self._failed(number, mode, started, AlarmCode.CANNOT_INSPECT, self.program_error or "레시피 없음")
        marks = Marks()
        self.last_marks = marks
        choose: Callable[[FrameRef], bool] | None = None
        if program is not None:
            try:
                # v16과 같음: 트리거마다 레시피 폴더에서 그 번호의 마지막 리비전을 찾음 (파일이 바뀌면 바로 반영)
                assert self.recipe_dir is not None
                entry = find_program(self.recipe_dir, self.registry, program)
                templates = {}
                if FACE_PICK:
                    entries = self._face_entries(entry, program)
                    templates = self.face_pick.usable({n: e.recipe for n, e in entries.items() if e.recipe is not None})
                switched = False if templates else session.switch_recipe(entry.path)
            except (DomainError, OSError) as e:
                self.last_alarm = AlarmCode.RECIPE
                return self._failed(number, mode, started, AlarmCode.RECIPE, str(e))
            if switched and session.recipe_version not in self._logged_versions:
                # 12/14: ①② 신호마다 번갈아 바뀌어 운영 기록이 이 줄로 가득 찼음 → 레시피 버전마다 처음 한 번만 남김
                # (바꾸는 비용은 거의 없음: 연 레시피는 기억해 두고, 노출이 같으면 카메라에 다시 넣지 않음)
                self._logged_versions.add(session.recipe_version)
                self.events.add(EventKind.OPERATION, "운전", f"프로그램 {program}번으로 바꿈", session.recipe_version)
            if switched or self.cameras.recipe_id != entry.recipe_id:
                # v16과 같음: 레시피가 바뀌면 그 레시피 노출. 같은 레시피면 그대로 (테스트 모드에서 맞추던 노출 유지)
                # 면 고르기를 써도 노출은 PLC 번호 레시피 것 (찍은 뒤 다시 찍지 않음, face_pick.py)
                self.cameras.use_recipe(entry.recipe_id)
            if templates:
                choose = self._chooser(session, entries, templates, program)
            marks.mark("프로그램 번호의 검사 설정 찾기·바꾸기 (노출 바꾸기 포함)")
        else:
            number = int(session.recipe_file.program_no) if session.recipe_file.program_no.isdigit() else 0
        self._prepare_input()
        if not session.can_inspect:
            return self._failed(number, mode, started, AlarmCode.CANNOT_INSPECT, "카메라·이미지 입력 없음")
        uses_camera = session.uses_camera
        self.cameras.set_live(False)  # v16 inspect_next와 같음 (라이브 받기와 검사 받기가 겹치지 않게)
        if uses_camera and mode != "test":
            self.cameras.drop_stale()  # 신호 전 영상으로 판정하지 않게 (v16과 같음)
        saver = session.saver
        if mode == "bypass" and saver is not None:
            # 바이패스: 값을 보려고 켜는 것이라 판정과 상관없이 모두 저장 (12/14 사용자)
            saver.update(replace(self.storage_settings, mode="all", save_original=True, save_result=True), saver.root)
        session.request_prefix = mode
        try:
            shown = session.inspect_next(choose, marks)
        except DomainError as e:
            if uses_camera and self.cameras.camera_failed(e):
                self.events.add(
                    EventKind.ALARM, "운전", AlarmCode.CAMERA_LOST.tag("검사 중 카메라 끊김"), detail=str(e)
                )
            self.last_alarm = AlarmCode.NO_IMAGE
            return self._failed(number, mode, started, AlarmCode.NO_IMAGE, str(e))
        finally:
            if mode == "bypass" and saver is not None:
                saver.update(self.storage_settings, saver.root)
        self.last_alarm = alarm_of(shown.result)
        if uses_camera:
            self.cameras.note(shown.frame)
        return self._shot(number, mode, started, shown)

    def _face_entries(self, entry: ProgramEntry, program: int) -> dict[int, ProgramEntry]:
        """면 고르기 후보 = 프로그램 ①·② 레시피 (각 번호의 마지막 리비전). 없는 번호는 뺀다."""
        assert self.recipe_dir is not None
        found = {program: entry}
        for n in PROGRAMS:
            if n not in found:
                try:
                    found[n] = find_program(self.recipe_dir, self.registry, n)
                except DomainError:
                    pass
        return found

    def _chooser(
        self, session: ManualInspection, entries: dict[int, ProgramEntry], templates: dict[int, Template], program: int
    ) -> Callable[[FrameRef], bool]:
        def choose(frame: FrameRef) -> bool:
            scores = self.face_pick.scores(frame.image, templates)
            best = self.face_pick.best(scores, (program,))
            self.last_face = (best, scores)
            session.switch_recipe(entries[best].path)
            return False  # 다시 찍지 않음

        return choose

    def inspect_file(self, program: int, image: Path) -> Shot:
        """이미지 테스트 (12/15): 파일 한 장을 그 프로그램의 최신 레시피로 검사. 기록·저장·PLC·카메라와 상관없음
        (운전 작업과 따로 연 검사기를 씀)."""
        started = time.perf_counter()
        if self.recipe_dir is None or self.data_root is None:
            return self._failed(program, "test", started, AlarmCode.CANNOT_INSPECT, "데이터 폴더 없음")
        try:
            entry = find_program(self.recipe_dir, self.registry, program)
            key = entry.path.resolve()
            session = self._file_sessions.get(key)
            if session is None:
                session = ManualInspection(entry.path, self.registry, self.data_root)
                if len(self._file_sessions) >= 4:
                    self._file_sessions.clear()  # 리비전이 바뀌면 새 파일 → 오래된 것은 버림
                self._file_sessions[key] = session
            session.open_images([image])
            shown = session.inspect_next()
        except (DomainError, OSError) as e:
            return self._failed(program, "test", started, AlarmCode.CANNOT_INSPECT, str(e))
        return self._shot(program, "test", started, shown, session)

    def _shot(
        self, number: int, mode: str, started: float, shown: ManualResult, use: ManualInspection | None = None
    ) -> Shot:
        session = use or self.session
        assert session is not None
        recipe = session.recipe_file
        result = shown.result
        picture = shown.overlay.saved_ng if result.judgment is Judgment.NG else None
        image = picture if picture is not None else shown.frame.image
        path = next((r for r in recipe.resources.values() if isinstance(r, BeadPath)), None)
        # 12/15 시안대로: 운전 화면도 카메라 사진 전체를 보여줌 (부품만 잘라내지 않음)
        area = shown.overlay.area if result.judgment is not Judgment.ERROR else None
        area_image = small(area) if area is not None else None
        shot = Shot(
            number,
            result.judgment,
            datetime.now(),
            f"{recipe.recipe_id} r{recipe.revision}",
            self.exposure_of(self.cameras.recipe_id or recipe.recipe_id),  # 노출은 PLC 번호 레시피 것
            small(image),
            summarize(result, line_names(path.segments) if path is not None else None),
            (time.perf_counter() - started) * 1000.0,
            mode,
            inspection_id=result.inspection_id,
            area_image=area_image,
            plain_image=small(shown.frame.image) if picture is not None else None,
        )
        if shown.record_error is not None:
            self.events.add(
                EventKind.ALARM, "운전", AlarmCode.RESULT_DB.tag("결과 기록 실패"), detail=shown.record_error
            )
        if shown.save_error is not None:
            self.events.add(
                EventKind.ALARM, "운전", AlarmCode.IMAGE_SAVE.tag("영상 저장 실패"), detail=shown.save_error
            )
        return shot

    def _failed(self, number: int, mode: str, started: float, alarm: AlarmCode, detail: str) -> Shot:
        self.last_alarm = alarm
        self.events.add(EventKind.ALARM, "운전", alarm.tag("검사 못 함"), detail=detail)
        recipe = self.programs.get(number)
        label = f"{recipe.recipe_id} r{recipe.revision}" if recipe is not None else "-"
        return Shot(
            number,
            Judgment.ERROR,
            datetime.now(),
            label,
            self.exposure_of(recipe.recipe_id) if recipe is not None else "-",
            None,
            Summary(Judgment.ERROR, result_note=alarm.title),
            (time.perf_counter() - started) * 1000.0,
            mode,
            no_image_reason=f"{alarm.title} — {detail}",
        )

    # ── 세트·수량 ──
    def add_shot(self, shot: Shot) -> None:
        if shot.mode == "test":
            return
        program = shot.program if shot.program in PROGRAMS else 1
        last = self.sets[-1] if self.sets else None
        # ①·② 중 어느 쪽이 먼저 와도 됨 (12/14 사용자: 들어오는 순서를 모름): 빈 자리면 같은 부품으로 묶음
        if last is not None and last.shots.get(program) is None and (shot.at - last.at).total_seconds() <= SET_PAIR_S:
            last.shots[program] = shot
            last.bypass = last.bypass or shot.mode == "bypass"
            target = last
        else:
            self._set_no += 1
            target = ShotSet(self._set_no, shot.at, bypass=shot.mode == "bypass")
            target.shots[program] = shot
            self.sets.append(target)
            if len(self.sets) > IMAGE_SETS:
                self._drop_images(self.sets[-IMAGE_SETS - 1])
        self._recount(target)
        self.sets_changed.emit()

    @staticmethod
    def _drop_images(old: ShotSet) -> None:
        for shot in old.shots.values():
            if shot is not None and (shot.image is not None or shot.area_image is not None):
                shot.image = shot.area_image = None
                shot.no_image_reason = shot.no_image_reason or "이미지는 기록 화면에서 확인"

    def _recount(self, target: ShotSet) -> None:
        """세트가 다 차거나(①②) 한쪽이 NG·검사 불가로 정해지면 센다. 한 세트는 한 번만."""
        if target.number in self._counted:
            return
        judgment = target.judgment
        done = judgment != "-" and (
            all(s is not None for s in target.shots.values()) or judgment in ("NG", "검사 불가")
        )
        if not done:
            return
        if all(s is not None for s in target.shots.values()) or judgment != "-":
            self._counted.add(target.number)
            key = {"OK": "ok", "NG": "ng", "검사 불가": "error"}[judgment]
            if target.bypass:
                self.counts["bypass"] += 1
                self.counts[f"bypass_{key}"] += 1
                return
            self.counts["sets"] += 1
            self.counts[key] += 1

    def shown_counts(self) -> dict[str, int]:
        return {k: v - self._count_offset.get(k, 0) for k, v in self.counts.items()}

    def reset_counts(self) -> None:
        """수량 초기화 (12/14 사용자: 초기화 전 데이터는 다 남김).
        초기화 직전 수량을 수량 기록 CSV와 운영 기록에 남기고, 초기화 시각을 저장해
        프로그램을 다시 켜도 초기화 뒤 수량부터 센다. 검사 기록(DB·사진)은 지우지 않는다."""
        before = self.shown_counts()
        now = datetime.now()
        self._save_count_record("수동 초기화", before, now)
        # 12/14 사용자: 초기화하면 운전 화면의 최근 검사 이력도 비움 (검사 기록 DB·이미지는 그대로, [기록]에서 봄)
        self.counts = dict.fromkeys(self.counts, 0)
        self._count_offset = dict(self.counts)
        self._counted.clear()
        self.sets.clear()
        self._set_no = 0
        self._count_since = now
        self._save_reset_time(now)
        self.events.add(
            EventKind.OPERATION,
            "운전",
            "생산 수량 초기화",
            before={COUNT_NAMES[k]: str(v) for k, v in before.items()},
            after={COUNT_NAMES[k]: "0" for k in before},
            detail=f"집계 {self._count_since_text(before_since=True)}",
        )
        self.sets_changed.emit()

    # 수량 기록 (12/14): 초기화·날짜 바뀜 때마다 그때까지의 수량을 한 줄씩 남긴다 (지우지 않고 계속 덧붙임)
    def _count_file(self) -> Path | None:
        root = self._settings_root()
        return None if root is None else root / COUNT_LOG

    def _save_count_record(self, reason: str, counts: dict[str, int], at: datetime) -> None:
        path = self._count_file()
        self._last_since = self._count_since
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            new = not path.is_file()
            with path.open("a", encoding="utf-8-sig", newline="") as f:
                out = csv.writer(f)
                if new:
                    out.writerow(["기록 시각", "이유", "집계 시작", "집계 끝", *[COUNT_NAMES[k] for k in COUNT_NAMES]])
                out.writerow(
                    [
                        f"{at:%Y-%m-%d %H:%M:%S}",
                        reason,
                        f"{self._count_since:%Y-%m-%d %H:%M:%S}",
                        f"{at:%Y-%m-%d %H:%M:%S}",
                        *[counts.get(k, 0) for k in COUNT_NAMES],
                    ]
                )
        except OSError as e:  # 기록을 못 남겨도 운전은 함 (알람으로 알림)
            self.events.add(EventKind.ALARM, "운전", "수량 기록 저장 실패", detail=f"{path}: {e}")

    def _count_since_text(self, before_since: bool = False) -> str:
        since = self._last_since if before_since else self._count_since
        return f"{since:%Y-%m-%d %H:%M:%S} ~ {datetime.now():%H:%M:%S}"

    def _reset_file(self) -> Path | None:
        root = self._settings_root()
        return None if root is None else root / RESET_FILE

    def _save_reset_time(self, at: datetime) -> None:
        path = self._reset_file()
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"reset_at": at.isoformat(timespec="milliseconds")}), encoding="utf-8")
        except OSError:
            pass

    def _load_reset_time(self) -> datetime | None:
        path = self._reset_file()
        if path is None or not path.is_file():
            return None
        try:
            return datetime.fromisoformat(str(json.loads(path.read_text(encoding="utf-8"))["reset_at"]))
        except OSError, ValueError, KeyError, TypeError:
            return None

    def _load_today(self) -> None:
        """켤 때 오늘 수량을 결과 DB에서 다시 센다 (세트는 ①·② 차례로 묶음). 사진은 다시 읽지 않는다.
        오늘 수량 초기화를 했으면 그 뒤 검사만 센다 (수량·최근 이력 모두)."""
        if self.store is None:
            return
        from onevision.storage.results import HistoryWhere

        today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        reset_at = self._load_reset_time()
        if reset_at is not None and reset_at.date() != today.date():
            reset_at = None
        if reset_at is not None:
            self._count_since = reset_at
        try:
            rows = self.store.search(HistoryWhere(today, datetime.now().astimezone()), limit=100000)
        except Exception:  # noqa: BLE001  수량을 못 세도 운전은 함
            return
        ids = {e.recipe_id: n for n, e in self.programs.items()}
        for row in rows:
            started = datetime.fromisoformat(str(row["started_at"])).astimezone().replace(tzinfo=None)
            if reset_at is not None and started < reset_at:
                continue  # 초기화 전 검사는 수량·최근 이력에 넣지 않음 (기록 화면에는 남아 있음)
            request = str(row.get("request_id", ""))
            mode = request.split("-", 1)[0]
            if mode not in ("plc", "bypass"):
                continue
            recipe_id = str(row.get("recipe_version", "")).split("@", 1)[0]
            at = started
            shot = Shot(
                ids.get(recipe_id, 0),
                Judgment(str(row["judgment"])),
                at,
                recipe_id,
                "-",
                None,
                Summary(Judgment(str(row["judgment"]))),
                0.0,
                mode,
                no_image_reason="이전 실행 기록 (이미지는 기록 화면에서 확인)",
                inspection_id=str(row["inspection_id"]),
            )
            self.add_shot(shot)
        self._count_offset = dict.fromkeys(self.counts, 0)

    def _every_second(self) -> None:
        today = datetime.now().date()
        if today != self._day:  # 날이 바뀌면 오늘 수량을 0부터 (정할 것: 수량 초기화 시각, 임시로 자정)
            now = datetime.now()
            self._save_count_record("날짜 바뀜", self.shown_counts(), now)  # 어제 수량을 남기고 0부터
            self._count_since = now.replace(hour=0, minute=0, second=0, microsecond=0)
            self._day = today
            self.counts = dict.fromkeys(self.counts, 0)
            self._count_offset = dict(self.counts)
            self._counted.clear()
            self.sets_changed.emit()
        if self.events.pending() and self.store is not None:
            try:
                self.events.flush(self.store)
            except Exception:  # noqa: BLE001  이벤트 기록 실패가 운전을 막지 않게
                pass

    # ── 바이패스·테스트 ──
    def set_bypass(self, on: bool, reason: str = "") -> None:
        if on == self.bypass:
            return
        self.bypass = on
        text = "바이패스 켬" if on else "바이패스 끔"
        self.events.add(EventKind.OPERATION, "운전", text + (f" ({reason})" if reason else ""))
        self.state_changed.emit()

    def set_stopped(self, on: bool) -> None:
        """정지 (12/14 사용자: 비전에서도 운전 시작·정지). 정지 중 트리거 → 검사 없이 PLC에 3 (오류 310)."""
        if on == self.stopped:
            return
        self.stopped = on
        self.events.add(EventKind.OPERATION, "운전", "운전 정지" if on else "운전 재개")
        self.state_changed.emit()

    def start_test(self) -> None:
        self.test_active = True
        self.events.add(EventKind.OPERATION, "운전", "테스트 모드 시작")
        self.cameras.set_live(True)
        self.state_changed.emit()

    def start_capture(self, recipe_id: str) -> bool:
        """기준 이미지 촬영 라이브 (12/15 사용자: 로봇이 검사 위치에 오면 찍기). 그 레시피 노출로 라이브.
        테스트 모드 중이면 시작하지 않는다. 트리거가 오면 끄고 정상 검사 (테스트 모드와 같음)."""
        if self.test_active or self.cameras.camera is None:
            return False
        self.cameras.use_recipe(recipe_id)
        self.capture_active = True
        self.events.add(EventKind.OPERATION, "검사 설정", "기준 이미지 라이브 시작", recipe_id)
        self.cameras.set_live(True)
        self.state_changed.emit()
        return True

    def stop_capture(self, reason: str = "") -> None:
        if not self.capture_active:
            return
        self.capture_active = False
        self.cameras.set_live(False)
        if reason:
            self.events.add(EventKind.OPERATION, "검사 설정", "기준 이미지 라이브 끝", detail=reason)
        self.capture_stopped.emit(reason)
        self.state_changed.emit()

    def stop_test(self, reason: str = "") -> None:
        if not self.test_active:
            return
        self.test_active = False
        self.cameras.set_live(False)
        self.events.add(EventKind.OPERATION, "운전", "테스트 모드 끝", detail=reason)
        self.test_stopped.emit(reason)
        self.state_changed.emit()

    # ── PLC ──
    def _load_plc(self) -> PlcSettings:
        if self.data_root is None:
            return PlcSettings(write_enabled=True)
        try:
            data = load_plc_settings(self.data_root)
            return replace(PlcSettings.from_dict(data), write_enabled=True)
        except DomainError as e:
            self.events.add(EventKind.ALARM, "PLC", AlarmCode.PLC_SETTING.tag("PLC 설정 읽기 실패"), detail=str(e))
            return PlcSettings(write_enabled=True)

    def save_plc(self, settings: PlcSettings, auto_connect: bool) -> None:
        if self.data_root is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, "데이터 폴더가 없어 PLC 설정을 저장할 수 없음")
        values = settings.to_dict()
        values["auto_connect"] = auto_connect
        save_plc_settings(self.data_root, values)
        self.plc_settings, self.plc_auto = settings, auto_connect
        self.events.add(EventKind.SETTING, "PLC", "설정 저장")

    def replace_plc_file(self, source: Path) -> PlcSettings:
        """PLC 설정 파일 교체 (12/15 사용자): 고른 json을 확인 → 예전 plc.json 백업 → 바꿔 씀 → 연결돼 있으면 다시 연결.

        확인: json 객체, host·port·codes(주소 5개) 모두 있음, 값 모양은 PlcSettings.from_dict (틀리면 안 바꿈).
        백업: devices/_교체전/plc_YYYYMMDD_HHMMSS.json (지우지 않음)."""
        if self.data_root is None:
            raise DomainError(ErrorCode.INVALID_CONFIG, "데이터 폴더가 없어 PLC 설정을 바꿀 수 없음")
        try:
            data = json.loads(source.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"파일을 읽을 수 없음 ({e})") from e
        if not isinstance(data, dict):
            raise DomainError(ErrorCode.INVALID_CONFIG, "PLC 설정 파일 형식이 다름 (json 객체가 아님)")
        codes = data.get("codes")
        missing = [k for k in ("host", "port", "codes") if k not in data]
        if isinstance(codes, dict):
            missing += [f"codes.{k}" for k in ("command", "alive", "result", "program", "error_code") if k not in codes]
        if missing:
            raise DomainError(ErrorCode.INVALID_CONFIG, "빠진 값: " + ", ".join(missing))
        settings = replace(PlcSettings.from_dict(data), write_enabled=True)
        target = self.data_root / "devices" / "plc.json"
        if target.is_file():
            backup = target.parent / "_교체전" / f"plc_{datetime.now():%Y%m%d_%H%M%S}.json"
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, backup)
        auto = bool(data.get("auto_connect", self.plc_auto))
        values = settings.to_dict()
        values["auto_connect"] = auto
        save_plc_settings(self.data_root, values)
        was_connected = self.link is not None and self.sim is None
        self.plc_settings, self.plc_auto = settings, auto
        self.events.add(
            EventKind.SETTING, "PLC", "PLC 설정 파일 교체", detail=f"{source.name} → {settings.host}:{settings.port}"
        )
        if was_connected:
            self.restart_plc()
        self.state_changed.emit()
        return settings

    @property
    def plc_state(self) -> str:
        return self.link.state.value if self.link is not None else "미연결"

    @property
    def plc_connected(self) -> bool:
        return self.link is not None and self.link.state is not LinkState.DISCONNECTED

    def start_plc(self) -> None:
        if self.link is not None:
            return
        s = self.plc_settings
        client = XgtClient(s.host, s.port, s.timeout_s, cpu_info=CPU_INFO[s.cpu])
        target = f"PLC {s.host}:{s.port}"
        self.link = PlcLink(
            client,
            s,
            self._plc_inspect,
            lambda: self.input_ready,
            self.plc_log.emit,
            on_link=lambda action, detail: self._link_event(action, target, detail),
            alarm=lambda: 0 if self.last_alarm is None else self.last_alarm.number,
        )
        self.link.start()
        mode = "결과 전송" if s.write_enabled else "읽기 전용 (시험)"
        self.plc_log.emit(f"연결 시작 {s.host}:{s.port} · {mode}")
        self.events.add(EventKind.OPERATION, "PLC", "연결 시작", target, detail=mode)
        self.state_changed.emit()

    def _link_event(self, action: str, target: str, detail: str) -> None:
        self.events.add(EventKind.COMM, "PLC", action, target, detail=detail)
        self.state_changed.emit()  # 통신 스레드에서 부름: Qt가 메인 스레드로 넘김

    def restart_plc(self) -> None:
        """PLC 재연결 (12/14 사용자): 같은 설정으로 끊고 다시 연결. 설정은 바꾸지 않으므로 비밀번호 없이."""
        if self.link is None:
            return
        self.stop_plc()
        self.events.add(EventKind.OPERATION, "PLC", "재연결")
        self.start_plc()

    def stop_plc(self) -> None:
        if self.link is None:
            return
        self.link.stop()
        self.events.add(EventKind.OPERATION, "PLC", "연결 멈춤")
        self.link = None
        self.state_changed.emit()

    def start_sim(self) -> str:
        """가짜 PLC (사무실 시험). PLC 주소를 127.0.0.1로 바꿔 연결해야 이것과 이야기함."""
        if self.sim is not None:
            return "이미 실행 중"
        sim = XgtSimulator("127.0.0.1", self.plc_settings.port)
        sim.start()
        self.sim = sim
        return f"PLC 시뮬레이터 시작 127.0.0.1:{sim.port}"

    def stop_sim(self) -> None:
        if self.sim is not None:
            self.sim.stop()
            self.sim = None

    def sim_trigger(self, program: int) -> None:
        """가짜 PLC가 프로그램 번호를 쓰고 검사 시작(1)을 쓴다 (v16 PLC 화면의 '신호 보내기'와 같은 순서)."""
        sim, c = self.sim, self.plc_settings.codes
        if sim is None:
            return
        if c.program.strip():
            sim.set(c.program, program)
        if sim.get(c.command) != c.start:
            sim.set(c.command, c.start)
            return
        sim.set(c.command, 0)
        QTimer.singleShot(2 * self.plc_settings.poll_ms + 50, lambda: sim.set(c.command, c.start))

    def _plc_inspect(self) -> Judgment:
        """통신 스레드: 메인 스레드에 검사를 맡기고 기다린다 (v16 plc_page._inspect와 같은 방법)."""
        done, answer = threading.Event(), list[Judgment]()
        program = self.link.program if self.link is not None else None
        self._requests.put((done, answer, program, time.perf_counter()))
        self._requested.emit()
        if not done.wait(AUTO_INSPECT_TIMEOUT_S):
            self.last_alarm = AlarmCode.TIMEOUT
            self.plc_log.emit(f"검사 시간 초과 ({AUTO_INSPECT_TIMEOUT_S:.0f}초) · 이상(3) 전송")
            return Judgment.OK if self.bypass else Judgment.ERROR
        return answer[0] if answer else Judgment.ERROR

    def _run_requests(self) -> None:
        while not self._requests.empty():
            done, answer, program, queued = self._requests.get()
            if self.stopped:  # 정지 중: 검사하지 않고 '검사 불가(3)' (OK로 지나가지 않게)
                self.last_alarm = AlarmCode.STOPPED
                self.plc_log.emit(f"정지 중 트리거 (프로그램 {program}) · 검사 안 함 · 3 응답")
                answer.append(Judgment.ERROR)
                done.set()
                continue
            if self.test_active:
                self.stop_test("PLC 트리거 수신 · 테스트 종료 후 검사")
            if self.capture_active:
                self.stop_capture("PLC 트리거 수신 · 기준 이미지 라이브 종료 후 검사")
            bypass = self.bypass
            judgment = Judgment.ERROR
            shot: Shot | None = None
            self.last_marks = None
            begun = time.perf_counter()
            try:
                shot = self.inspect(program, "bypass" if bypass else "plc")
                judgment = shot.judgment
            except Exception as e:  # noqa: BLE001  어떤 실패도 OK로 보내지 않음 (바이패스는 아래에서 1)
                self.last_alarm = AlarmCode.RUN_FAILED
                self.plc_log.emit(f"검사 실패: {e}")
            if bypass:
                # 바이패스: 실제 판정은 기록·화면에만, PLC에는 늘 OK(1). 오류 코드는 0 (OK로 보냈으므로)
                judgment = Judgment.OK
                self.last_alarm = None
            # 12/14: 회신을 먼저 보내고 화면을 그린다 (예전에는 화면 그리기가 끝나야 회신 → 사이클이 그만큼 길어짐)
            answer.append(judgment)
            done.set()
            replied = time.perf_counter()
            if shot is not None:
                self.add_shot(shot)
                self.shot_ready.emit(shot)
            drawn = time.perf_counter()
            self._write_cycle(program, shot, queued, begun, replied, drawn)

    def _write_cycle(
        self, program: int | None, shot: Shot | None, queued: float, begun: float, replied: float, drawn: float
    ) -> None:
        """단계별 시간 → 결과 폴더 logs/cycle_YYYYMMDD.csv (12/14 사용자: 비전 시간이 4초대, 원인 찾기)."""
        root = self._settings_root()
        if root is None:
            return
        rows: list[tuple[str, str, float]] = [(MAIN, "신호 받고 검사 시작까지 대기", (begun - queued) * 1000.0)]
        if self.last_marks is not None:
            rows += [(MAIN, name, ms) for name, ms in self.last_marks.items]
        if shot is not None:
            rows.append((MAIN, "검사 전체 (화면용 작은 그림 포함)", shot.took_ms))
        rows.append((MAIN, "회신 뒤 화면 그리기", (drawn - replied) * 1000.0))
        rows.append((TOTAL, "신호 → 회신", (replied - queued) * 1000.0))
        self._cycle_no += 1
        judgment = shot.judgment.value if shot is not None else "실패"
        try:
            write_cycle(log_folder(root), datetime.now(), self._cycle_no, program, judgment, rows)
        except OSError as e:
            log.warning("사이클 시간 기록 실패: %s", e)

    # ── 끝 ──
    def shutdown(self) -> None:
        self.stop_plc()
        self.stop_sim()
        self.image_writer.close()
        self.cameras.disconnect_camera()
        self.events.add(EventKind.SYSTEM, "프로그램", "정상 종료")
        if self.store is not None:
            try:
                self.events.flush(self.store)
            finally:
                self.store.close()
                self.store = None
