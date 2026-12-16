"""연결한 카메라 하나와 라이브를 맡는 부품 (C1). 운전 화면과 장치 및 통신 → 카메라 화면이 같이 쓴다.

- 카메라는 한 번에 한 곳에서만 열 수 있으므로(MVS와 같음) 창 하나에 이 부품 하나만 둔다.
- 라이브는 타이머로 한 장씩 받는다(화면 스레드). 받기가 끝난 뒤 다음 받기를 예약해서 밀려 쌓이지 않는다.
- 받기에 실패하면 라이브를 멈추고 알린다. 지난 영상을 계속 보이지 않는다 (ACQ-005).
- 트리거가 켜져 있으면 영상은 신호가 올 때만 온다. 외부 신호를 기다리는 동안은 오류가 아니라 '트리거 대기'로 알리고
  화면이 굳지 않게 짧게만 기다린다. 소스가 Software면 라이브 때마다 프로그램이 신호를 보낸다.
- 적용(저장)한 설정은 연결할 때 카메라에 다시 넣는다 (기능명세서 '재시작 후 노출·트리거 적용').
- 노출은 레시피마다 (11/26, 키엔스 프로그램마다 카메라 설정처럼): 운전 레시피가 바뀌면(use_recipe) 그 레시피에 저장한
  노출을 넣고, 쌓여 있던 예전 노출 영상을 버린다(flush). 적용(A)은 지금 레시피의 노출로도 저장한다.
  레시피에 저장한 노출이 없으면 카메라 저장값(cameras.json) 노출.
- 화면은 신호만 받아 보여 준다: connection_changed(연결·끊김·검색), live_changed(켜짐·꺼짐),
  frame_arrived(새 영상), failed(오류), reconnecting(다시 연결 시도 횟수, 0 = 끝).
- 자동 재연결 (ACQ-007, 개발계획 '재연결', 11/25): 카메라가 보내는 끊김 알림을 받거나(라이브를 안 켜도 바로),
  검사·라이브 중 영상을 못 받으면 카메라가 빠졌다고 보고 핸들을 닫은 뒤
  같은 시리얼을 찾아 다시 연다. 실패하면 1 → 2 → 4 … 초(최대 10초) 간격으로 계속. 다시 열면 저장한 설정을 다시 넣고
  한 장을 받아 보고(준비 검사) 그 영상은 버린 뒤 준비됨 (재연결 뒤 첫 검사에 이전 영상이 쓰이지 않게). 끊김·다시 연결은
  운영 기록에 남기고 창은 띄우지 않는다 (생산 중 창이 뜨면 화면이 멈춤). 사용자가 끊기를 누르면 다시 연결도 멈춘다.
"""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from onevision.application.events import EventLog, changed
from onevision.devices.mvs_camera import APPLY_ORDER, CameraInfo, MvsCamera, Param
from onevision.domain.alarm_code import AlarmCode
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.event import EventKind
from onevision.domain.frame import FrameRef
from onevision.storage.camera_settings import (
    load_camera_settings,
    load_recipe_exposure,
    save_camera_settings,
    save_recipe_exposure,
    saved_serials,
)

LIVE_INTERVAL_MS = 30  # 라이브: 받기를 마치고 다음 받기까지 쉬는 틈 (받기 자체는 카메라 속도만큼 기다림)
GRAB_TIMEOUT_S = 1.0
TRIGGER_WAIT_S = 0.05  # 외부 트리거를 기다릴 때 한 번에 기다리는 시간 (길면 화면이 굳음)
RETRY_FIRST_MS = 1000  # 다시 연결 첫 간격 (바로 한 번 해 본 뒤)
RETRY_MAX_MS = 10000  # 간격 상한 (개발계획 '간격 상한이 있는 재시도')
EXPOSURE = "ExposureTime"
SETTLE_MS = 300  # 노출을 바꾼 뒤 새 노출 영상이 나올 때까지 기다리는 시간 (쌓여 있던 예전 영상이 빠지게)
FLUSH_FRAMES = 4  # 기다린 뒤에도 남아 있을 수 있는 예전 노출 영상을 버리는 장수


class CameraControl(QObject):
    connection_changed = Signal()
    live_changed = Signal(bool)
    frame_arrived = Signal(object)  # FrameRef (라이브·한 장 찍기)
    failed = Signal(str, object)  # 제목, 예외
    waiting = Signal(bool)  # 외부 트리거 신호를 기다리는 중
    reconnecting = Signal(int)  # 다시 연결 시도 횟수 (0 = 다시 연결됨·멈춤)
    _sdk_lost = Signal(object)  # 카메라 끊김 알림 (SDK 스레드 → 화면 스레드로 넘김). 값 = 알린 MvsCamera

    def __init__(
        self,
        find: Callable[[], list[CameraInfo]],
        make_camera: Callable[[str], MvsCamera],
        parent: QObject,
        data_root: Path | None = None,
        events: EventLog | None = None,
    ) -> None:
        """data_root: 카메라 설정을 저장·불러올 데이터 폴더 (없으면 저장 안 함). events: 운영 이벤트 (OPS-006).
        권한은 화면 쪽 비밀번호(새 프로그램 12/14: 생산에 영향 주는 동작은 매번 비밀번호)가 맡는다."""
        super().__init__(parent)
        self._events = events
        self._find = find
        self._make_camera = make_camera
        self._data_root = data_root
        self.found: list[CameraInfo] = []  # 마지막 검색 결과
        self.searched = False
        self.camera: MvsCamera | None = None
        self.info: CameraInfo | None = None
        self.settings: dict[str, Param] = {}  # 카메라 설정과 범위 (연결·적용할 때 읽음)
        self.saved: dict[str, str] = {}  # 이 카메라로 저장해 둔 설정 (적용 버튼)
        self.recipe_id = ""  # 운전 중인 레시피 ID (노출을 레시피마다 저장·넣기)
        self.last_frame: FrameRef | None = None  # 마지막으로 받은 카메라 영상 (저장용)
        self.live_on = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)
        self.lost: CameraInfo | None = None  # 끊겨서 다시 연결하는 중인 카메라
        self.tries = 0  # 이번 끊김에서 다시 연결해 본 횟수
        self._retry_ms = RETRY_FIRST_MS
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self._try_reconnect)
        self._sdk_lost.connect(self._on_sdk_lost)

    def search(self) -> list[CameraInfo] | None:
        """연결된 카메라를 찾는다 (ACQ-001). 실패하면 None과 failed (빈 목록 = 찾았지만 없음)."""
        result: list[CameraInfo] | None
        try:
            result = self._find()
        except DomainError as e:
            result = None
            self.failed.emit("카메라 찾기 실패", e)
        self.found = result or []
        self.searched = True
        self.connection_changed.emit()
        return result

    def connect_camera(self, info: CameraInfo) -> bool:
        if self.camera is not None:
            if self.info == info:
                return True
            self.disconnect_camera()
        self._stop_reconnect()
        camera = self._make_camera(info.serial)
        try:
            camera.open()
        except DomainError as e:
            self.failed.emit("카메라 연결 실패", e)
            return False
        self.camera, self.info = camera, info
        self._note(EventKind.COMM, "연결")
        self._watch(camera)
        self._read_settings(camera, info, quiet=False)
        self.connection_changed.emit()
        return True

    def connect_saved(self) -> bool:
        """프로그램을 켤 때: 설정을 저장해 둔 카메라가 꽂혀 있으면 바로 연결한다 (11/26, 켤 때마다 장치 화면에서
        더블클릭해야 했음). 저장한 카메라가 없거나 안 보이면 창을 띄우지 않고 기록만 남긴다."""
        if self._data_root is None or self.camera is not None:
            return False
        try:
            saved = saved_serials(self._data_root)
            if not saved:
                return False
            self.found = self._find()
        except DomainError as e:
            self._note(EventKind.COMM, AlarmCode.CAMERA_CONNECT.tag("시작 시 연결 실패"), detail=str(e))
            return False
        self.searched = True
        info = next((c for c in self.found if c.serial in saved), None)
        if info is None:
            self._note(
                EventKind.COMM,
                AlarmCode.CAMERA_CONNECT.tag("시작 시 연결 실패"),
                detail=f"저장한 카메라({', '.join(saved)})가 안 보임",
            )
            self.connection_changed.emit()
            return False
        return self.connect_camera(info)

    def _read_settings(self, camera: MvsCamera, info: CameraInfo, quiet: bool) -> None:
        try:
            self.settings = camera.settings()
        except DomainError:
            self.settings = {}  # 설정을 못 읽어도 영상은 받을 수 있음
        self._load_saved(camera, info, quiet)

    def _load_saved(self, camera: MvsCamera, info: CameraInfo, quiet: bool = False) -> None:
        """저장한 설정이 있으면 카메라에 넣는다. 못 넣으면 알리고(quiet면 기록만) 카메라 값 그대로 쓴다."""
        self.saved = {}
        if self._data_root is None:
            return
        try:
            self.saved = load_camera_settings(self._data_root, info.serial)
            wanted = self.expected
            changes = {k: v for k, v in wanted.items() if k in self.settings and self.settings[k].value != v}
            if changes:
                self.settings = camera.apply(changes)
        except DomainError as e:
            if quiet:
                self._note(EventKind.COMM, AlarmCode.CAMERA_SETTING.tag("저장한 설정 넣기 실패"), detail=str(e))
            else:
                self.failed.emit("저장된 카메라 설정 적용 실패 (현재 카메라 값 사용)", e)

    # ── 자동 재연결 ──
    def _watch(self, camera: MvsCamera) -> None:
        """끊김 알림 등록. 못 하면 기록만 하고 영상 받기 실패로 알아채는 방식만 쓴다."""
        try:
            camera.watch_lost(lambda: self._sdk_lost.emit(camera))
        except DomainError as e:
            self._note(EventKind.COMM, "끊김 알림 등록 실패", detail=str(e))

    def _on_sdk_lost(self, camera: object) -> None:
        if camera is self.camera:  # 이미 닫은 예전 카메라의 늦은 알림은 무시
            self._lose("카메라 연결 끊김 감지")

    def camera_failed(self, error: DomainError) -> bool:
        """검사·라이브 중 영상을 못 받음 → 끊겼다고 보고 다시 연결을 시작한다. 시작했으면 True (창 대신 상태줄).
        외부 트리거 신호를 기다리다 시간이 지난 것은 끊김이 아니라 False."""
        if self.camera is None or self.info is None:
            return False
        if self.external_trigger and error.code is ErrorCode.TIMEOUT:
            return False
        self._lose(str(error))
        return True

    def _lose(self, detail: str) -> None:
        info, camera = self.info, self.camera
        if info is None or camera is None:
            return
        self._note(EventKind.COMM, AlarmCode.CAMERA_LOST.tag("끊김 감지"), detail=detail)
        self.set_live(False)
        self.waiting.emit(False)
        self.camera, self.info, self.settings, self.saved = None, None, {}, {}
        self.last_frame = None  # 끊기기 전 영상을 저장·검사에 다시 쓰지 않게
        try:
            camera.close()  # 빠진 카메라의 핸들 정리 (실패해도 다시 열기는 해 봄)
        except Exception:  # noqa: BLE001
            pass
        self.lost, self.tries, self._retry_ms = info, 0, RETRY_FIRST_MS
        self.connection_changed.emit()
        self._try_reconnect()  # 잠깐 막힌 것이면 바로 붙음

    def _try_reconnect(self) -> None:
        info = self.lost
        if info is None:
            return
        self.tries += 1
        try:
            present = info.serial in [c.serial for c in self._find()]
        except DomainError:
            present = False
        if present and self._reopen(info):
            self.lost = None
            self._note(EventKind.COMM, "다시 연결", detail=f"{self.tries}번째 시도")
            self.reconnecting.emit(0)
            self.connection_changed.emit()
            return
        self.reconnecting.emit(self.tries)
        self._retry.start(self._retry_ms)
        self._retry_ms = min(self._retry_ms * 2, RETRY_MAX_MS)

    def _reopen(self, info: CameraInfo) -> bool:
        """같은 시리얼로 다시 열고, 저장한 설정을 넣고, 한 장 받아 보고 버린다 (준비 검사). 안 되면 닫고 False."""
        camera = self._make_camera(info.serial)
        try:
            camera.open()
        except DomainError:
            return False
        self.camera, self.info = camera, info
        self._watch(camera)
        self._read_settings(camera, info, quiet=True)
        if not self.external_trigger:  # 외부 트리거면 신호가 와야 영상이 오므로 준비 검사는 못 함
            try:
                if self.value("TriggerMode") == "On":
                    camera.trigger()
                camera.grab(GRAB_TIMEOUT_S)  # 받은 영상은 버림: 다시 연결 뒤 첫 검사가 새로 찍은 영상이게
            except DomainError:
                self.camera, self.info, self.settings, self.saved = None, None, {}, {}
                camera.close()
                return False
        return True

    def _stop_reconnect(self) -> None:
        if self.lost is not None:
            self.lost = None
            self._retry.stop()
            self.reconnecting.emit(0)

    def save_settings(self) -> Path | None:
        """지금 카메라 값을 저장한다 (시안 04 적용). 다음 연결 때 이 값으로 넣는다."""
        if self.info is None or not self.settings:
            return None
        if self._data_root is None:
            self.failed.emit(
                "카메라 설정 저장 실패",
                DomainError(ErrorCode.INVALID_CONFIG, "데이터 폴더가 정해지지 않음 (.env의 ONEVISION_DATA_DIR)"),
            )
            return None
        values = {k: self.settings[k].value for k in APPLY_ORDER if k in self.settings}
        before, after = changed(self.expected, values)
        try:
            path = save_camera_settings(self._data_root, self.info.serial, values)
            if self.recipe_id and EXPOSURE in values:
                save_recipe_exposure(self._data_root, self.info.serial, self.recipe_id, values[EXPOSURE])
        except (DomainError, OSError) as e:
            self.failed.emit("카메라 설정 저장 실패", e)
            return None
        where = f"{path.name}, 검사 설정 {self.recipe_id} 노출" if self.recipe_id else path.name
        self._note(EventKind.SETTING, "설정 저장", before, after, where)
        self.saved = values
        self.connection_changed.emit()
        return path

    @property
    def unsaved(self) -> bool:
        """지금 카메라 값이 저장한 값과 다름 (적용 버튼을 켤지)."""
        expected = self.expected
        return any(expected.get(k) != self.settings[k].value for k in APPLY_ORDER if k in self.settings)

    @property
    def expected(self) -> dict[str, str]:
        """지금 레시피에 맞는 저장값: 카메라 저장값에 레시피 노출을 덮어씀 (없으면 카메라 저장값 그대로)."""
        values = dict(self.saved)
        exposure = self._recipe_exposure()
        if exposure is not None:
            values[EXPOSURE] = exposure
        return values

    def _recipe_exposure(self) -> str | None:
        if self._data_root is None or self.info is None or not self.recipe_id:
            return None
        try:
            return load_recipe_exposure(self._data_root, self.info.serial, self.recipe_id)
        except DomainError as e:
            self._note(EventKind.SETTING, AlarmCode.CAMERA_SETTING.tag("검사 설정의 노출 읽기 실패"), detail=str(e))
            return None

    def use_recipe(self, recipe_id: str) -> bool:
        """운전 레시피가 바뀜: 그 레시피의 노출(없으면 카메라 저장값)을 카메라에 넣고 예전 노출 영상을 버린다.
        노출을 바꿨으면 True (그 전에 찍은 영상은 예전 노출이라 다시 찍어야 함). 권한을 묻지 않는다 (운전 동작)."""
        self.recipe_id = recipe_id
        exposure = self.expected.get(EXPOSURE)
        param = self.settings.get(EXPOSURE)
        if self.camera is None or exposure is None or param is None or float(param.value) == float(exposure):
            if self.camera is not None:
                self.connection_changed.emit()  # 적용 버튼(저장 안 함 표시)을 지금 레시피 기준으로 다시
            return False
        live = self.live_on
        self.set_live(False)
        try:
            self.settings = self.camera.apply({EXPOSURE: exposure})
        except DomainError as e:
            self.failed.emit("검사 설정 노출 적용 실패 (현재 노출 유지)", e)
            return False
        self._note(EventKind.SETTING, "검사 설정의 노출 넣기", {EXPOSURE: param.value}, {EXPOSURE: exposure}, recipe_id)
        self.flush()
        self.connection_changed.emit()
        self.set_live(live)
        return True

    def flush(self) -> None:
        """노출을 바꾼 뒤: 잠깐 기다리고 쌓여 있던 예전 노출 영상을 받아 버린다 (11/26 노출 맞추기에서 예전 노출 영상을
        재서 노출이 오르내리기만 했음). 외부 트리거면 신호가 와야 찍히므로 쌓인 영상이 없음."""
        camera = self.camera
        if camera is None or self.external_trigger:
            return
        QThread.msleep(SETTLE_MS)
        for _ in range(FLUSH_FRAMES):
            try:
                if self.value("TriggerMode") == "On":
                    camera.trigger()
                camera.grab(GRAB_TIMEOUT_S)
            except DomainError:
                return  # 다음 받기(검사)에서 같은 오류로 알림

    def drop_stale(self) -> None:
        """PLC 신호 검사 전: 신호 전에 받아 둔 영상을 한 장 버린다 (받기 정책이 '가장 최근 영상'이라 버퍼에 남은
        한 장은 신호 전에 찍힌 것일 수 있음 → 다음 받기가 신호 뒤 새 영상). 외부·소프트웨어 트리거면 신호가 와야
        찍히므로 버릴 것이 없음. 실패는 다음 받기(검사)에서 같은 오류로 알림."""
        camera = self.camera
        if camera is None or self.value("TriggerMode") == "On":
            return
        try:
            camera.grab(GRAB_TIMEOUT_S)
        except DomainError:
            return

    def disconnect_camera(self) -> None:
        was_lost = self.lost is not None
        self._stop_reconnect()  # 사용자가 끊음: 다시 연결도 멈춤
        self.set_live(False)
        self.waiting.emit(False)
        if self.camera is not None:
            self._note(EventKind.COMM, "끊기")
        camera, self.camera, self.info, self.settings, self.saved = self.camera, None, None, {}, {}
        self.last_frame = None  # 끊은 뒤 남은 영상을 저장하지 않게 (사진 폴더로 바꿔도 저장은 회색)
        if camera is not None:
            camera.close()
        if camera is not None or was_lost:  # 다시 연결 중에 끊어도 '카메라 없음'으로
            self.connection_changed.emit()

    def set_live(self, on: bool) -> None:
        on = on and self.camera is not None
        changed = on != self.live_on
        self.live_on = on
        if on and not self._timer.isActive():
            self._timer.start(0)
        elif not on:
            self._timer.stop()
        if changed:
            self.live_changed.emit(on)

    def value(self, key: str) -> str:
        param = self.settings.get(key)
        return param.value if param is not None else ""

    @property
    def external_trigger(self) -> bool:
        return self.value("TriggerMode") == "On" and self.value("TriggerSource") != "Software"

    def apply(self, changes: dict[str, str]) -> bool:
        """설정을 카메라에 넣는다 (시안 04 적용). 라이브 중이면 멈췄다가 다시 켠다."""
        if self.camera is None or not changes:
            return False
        live = self.live_on
        self.set_live(False)
        old = {k: p.value for k, p in self.settings.items()}
        try:
            self.settings = self.camera.apply(changes)
        except DomainError as e:
            self.failed.emit("카메라 설정 적용 실패", e)
            try:
                self.settings = self.camera.settings()  # 일부만 들어갔을 수 있으니 카메라 값으로 다시 보임
            except DomainError:
                pass
            self.connection_changed.emit()
            return False
        before, after = changed(old, {k: p.value for k, p in self.settings.items()})
        self._note(EventKind.SETTING, "설정 적용", before, after)
        self.connection_changed.emit()
        self.set_live(live)
        return True

    def _note(
        self,
        kind: EventKind,
        action: str,
        before: dict[str, str] | None = None,
        after: dict[str, str] | None = None,
        detail: str = "",
    ) -> None:
        if self._events is not None:
            target = self.info.label() if self.info is not None else ""
            self._events.add(kind, "카메라", action, target, before, after, detail)

    def snap(self) -> FrameRef | None:
        """한 장만 받는다 (검사 안 함). 라이브 중이면 라이브를 멈추고 그 영상을 남긴다."""
        self.set_live(False)
        return self._grab("단일 촬영 실패")

    def note(self, frame: FrameRef) -> None:
        """카메라로 검사한 영상도 저장할 수 있게 남긴다."""
        self.last_frame = frame

    def _grab(self, title: str) -> FrameRef | None:
        if self.camera is None:
            return None
        external = self.external_trigger
        try:
            if self.value("TriggerMode") == "On" and not external:
                self.camera.trigger()  # 소스가 Software: 프로그램이 신호를 보내 한 장 찍게 함
            frame = self.camera.grab(TRIGGER_WAIT_S if external else GRAB_TIMEOUT_S)
        except DomainError as e:
            if external and e.code is ErrorCode.TIMEOUT and self.live_on:
                self.waiting.emit(True)  # 외부 신호가 아직 안 옴: 오류가 아님
                return None
            self.set_live(False)
            if not self.camera_failed(e):  # 다시 연결을 시작했으면 창 대신 상태줄
                self.failed.emit(title, e)
            return None
        self.waiting.emit(False)
        self.last_frame = frame
        self.frame_arrived.emit(frame)
        return frame

    def _tick(self) -> None:
        if not self.live_on:
            return
        self._grab("라이브 영상 수신 실패")
        if self.live_on:
            self._timer.start(LIVE_INTERVAL_MS)
