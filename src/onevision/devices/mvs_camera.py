"""HIKROBOT 카메라 (MVS SDK): 시리얼로 찾아 열고, 한 장씩 받아 BGR로 바꾼다 (ACQ-001·002, C1).

- 두 층으로 나눈다. SdkDriver는 SDK를 그대로 부르는 얇은 층(실제 카메라 시험에서만 확인),
  MvsCamera는 카메라 고르기·색 변환·오류 분류·FrameRef 만들기(가짜 드라이버로 자동 시험).
- SDK는 카메라를 처음 찾거나 열 때 불러온다. MVS가 없는 PC에서도 프로그램과 시험은 돈다.
- 카메라 설정(시안 04): 지원하는 값과 범위를 읽어(ACQ-006) 화면에 보이고, 적용하면 카메라에 넣는다.
  넣은 값은 카메라 전원을 끄면 User Set 1 값으로 돌아간다 (User Set 저장은 하지 않음).
- 받기 정책은 '가장 새 영상만'(SDK 쪽 설정): 한 장 찍을 때 쌓여 있던 지난 영상이 나오지 않게 한다.
- 끊김 알림(ACQ-007): 열 때 SDK 예외 알림을 등록해, 케이블이 빠지면 영상을 받지 않아도 바로 안다
  (HIKROBOT 예제 Reconnect와 같은 방식). 알림은 SDK 스레드에서 오므로 받는 쪽이 화면 스레드로 넘긴다.
"""

import atexit
import importlib
import os
import sys
import time
from collections.abc import Callable
from ctypes import CFUNCTYPE, POINTER, byref, c_uint, c_void_p, cast, memset, sizeof, string_at
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from onevision.devices.camera import AcquisitionError
from onevision.devices.file_camera import now_utc
from onevision.domain.errors import ErrorCode
from onevision.domain.frame import FrameRef, PixelFormat

# SDK 상수 (MvErrorDefine_const.py·PixelType_header.py와 같은 값). 가짜 드라이버 시험에서도 쓰려고 옮겨 둠
MV_E_NODATA = 0x80000007  # 기다린 시간 안에 영상이 안 옴
MV_E_GC_TIMEOUT = 0x80000107
MV_E_ACCESS_DENIED = 0x80000203  # 다른 프로그램(MVS 등)이 이미 열고 있음
PIXEL_BAYER_RG8 = 17301513
PIXEL_MONO8 = 17301505
TIMEOUT_CODES = (MV_E_NODATA, MV_E_GC_TIMEOUT)
# 시안 04의 카메라 설정: SDK 이름 → 값 종류 (WidthMax·HeightMax는 해상도 고르기의 최대 크기)
SETTINGS = (
    ("ExposureTime", "float"),
    ("Gain", "float"),
    ("PixelFormat", "enum"),
    ("Width", "int"),
    ("Height", "int"),
    ("OffsetX", "int"),
    ("OffsetY", "int"),
    ("WidthMax", "int"),
    ("HeightMax", "int"),
    ("TriggerMode", "enum"),
    ("TriggerSource", "enum"),
    ("TriggerDelay", "float"),
    ("UserSetDefault", "enum"),
)
# 촬영 중에는 못 바꾸는 값 (영상 크기·형식): 적용할 때 촬영을 멈췄다가 다시 시작
STOP_TO_CHANGE = ("PixelFormat", "Width", "Height", "OffsetX", "OffsetY")
SENSOR_MAX = {"Width": "WidthMax", "Height": "HeightMax"}
APPLY_ORDER = (  # 크기는 위치를 0으로 둔 뒤 바꾼다 (위치 + 크기가 센서를 넘으면 카메라가 거부함)
    "PixelFormat",
    "Width",
    "Height",
    "OffsetX",
    "OffsetY",
    "ExposureTime",
    "Gain",
    "TriggerSource",
    "TriggerDelay",
    "TriggerMode",
)


@dataclass(frozen=True)
class CameraInfo:
    serial: str
    model: str
    maker: str
    interface: str  # USB3 · GigE

    def label(self) -> str:
        return f"{self.model} ({self.serial})"


@dataclass(frozen=True)
class RawFrame:
    """SDK 버퍼에서 복사해 온 원본 한 장 (색 변환 전)."""

    width: int
    height: int
    pixel_type: int
    frame_num: int  # 카메라가 붙인 번호. 촬영 시작마다 0부터
    data: bytes


@dataclass(frozen=True)
class Param:
    """카메라 값 하나와 고를 수 있는 범위 (ACQ-006)."""

    kind: str  # float · int · enum
    value: str
    low: float | None = None
    high: float | None = None
    step: int = 1  # int 값의 간격
    options: tuple[str, ...] = ()  # enum에서 카메라가 지원하는 이름

    def check(self, key: str, value: str) -> None:
        """넣을 값이 카메라가 받는 범위인지. 아니면 AcquisitionError(INVALID_VALUE)."""
        if self.kind == "enum":
            if value not in self.options:
                raise AcquisitionError(ErrorCode.INVALID_VALUE, f"{key}: {value}는 지원하지 않음 {self.options}")
            return
        try:
            number = float(value)
        except ValueError as e:
            raise AcquisitionError(ErrorCode.INVALID_VALUE, f"{key}: 숫자가 아님 ({value!r})") from e
        low = self.low if self.low is not None else number
        high = self.high if self.high is not None else number
        if not low <= number <= high:
            raise AcquisitionError(ErrorCode.INVALID_VALUE, f"{key}: {value}는 범위 {low:g}~{high:g} 밖")
        if self.kind == "int" and (number != int(number) or (int(number) - int(low)) % self.step):
            raise AcquisitionError(ErrorCode.INVALID_VALUE, f"{key}: {value}는 {self.step} 간격이 아님")


class MvsError(Exception):
    """SDK 호출 실패. ret은 SDK 오류 코드 (0이면 SDK 밖의 문제)."""

    def __init__(self, step: str, ret: int = 0) -> None:
        super().__init__(f"{step} 실패" + (f" (ret=0x{ret:08X})" if ret else ""))
        self.step = step
        self.ret = ret


class MvsDriver(Protocol):
    def enumerate(self) -> list[CameraInfo]: ...

    def open(self, serial: str) -> None: ...

    def read(self, timeout_ms: int) -> RawFrame: ...

    def settings(self) -> dict[str, Param]: ...

    def apply(self, changes: dict[str, str]) -> None: ...

    def trigger(self) -> None: ...

    def watch(self, lost: Callable[[], None]) -> None:
        """연 카메라가 빠지면 lost를 부르게 한다 (SDK 스레드에서 불릴 수 있음)."""
        ...

    def close(self) -> None: ...


def to_bgr(raw: RawFrame) -> np.ndarray:
    """원본 → 영상. 컬러(Bayer)는 BGR (결정 0002), 흑백(Mono8)은 흑백 그대로 (11/30: 전에는 BGR로 늘려서
    워크플로우에서 흑백 변환을 빼면 도구가 '컬러 영상은 못 받음'으로 멈췄음).
    길이가 모자라면 덜 받은 영상이므로 오류."""
    if len(raw.data) < raw.width * raw.height or raw.width <= 0 or raw.height <= 0:
        raise MvsError(f"영상 크기 확인 ({len(raw.data)}바이트, {raw.width}x{raw.height})")
    image = np.frombuffer(raw.data, dtype=np.uint8, count=raw.width * raw.height).reshape(raw.height, raw.width)
    if raw.pixel_type == PIXEL_BAYER_RG8:
        # 카메라 이름 RG(왼쪽 위 화소가 R)는 OpenCV 이름으로 BG. OpenCV는 (1,1) 위치부터 이름을 붙임.
        # 10/28 확인: Reverse X/Y 꺼진 상태에서 BayerRG2BGR이면 R·B가 뒤바뀌어 파랗게 나옴
        return cv2.cvtColor(image, cv2.COLOR_BayerBG2BGR)
    if raw.pixel_type == PIXEL_MONO8:
        return image.copy()  # SDK 버퍼와 떼어 둠 (다음 영상이 덮어쓰지 않게)
    raise MvsError(f"픽셀 형식 0x{raw.pixel_type:08X} (BayerRG8·Mono8만 지원)")


class MvsCamera:
    def __init__(
        self,
        serial: str,
        camera_id: str = "cam0",
        driver: MvsDriver | None = None,
        clock: Callable[[], datetime] = now_utc,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        if not serial:
            raise AcquisitionError(ErrorCode.INVALID_CONFIG, "카메라 시리얼이 비어 있음")
        self._serial = serial
        self._camera_id = camera_id
        self._driver = driver if driver is not None else SdkDriver()
        self._clock = clock
        self._monotonic_ns = monotonic_ns
        self._opened = False

    @property
    def camera_id(self) -> str:
        return self._camera_id

    @property
    def serial(self) -> str:
        return self._serial

    @property
    def is_open(self) -> bool:
        return self._opened

    def open(self) -> None:
        if self._opened:
            return
        try:
            found = self._driver.enumerate()
            if self._serial not in [c.serial for c in found]:
                names = ", ".join(c.label() for c in found) or "없음"
                raise AcquisitionError(
                    ErrorCode.DEVICE_ERROR, f"시리얼 {self._serial} 카메라가 없음 (찾은 카메라: {names})"
                )
            self._driver.open(self._serial)
        except MvsError as e:
            hint = ". MVS 등 다른 프로그램이 카메라를 쓰고 있는지 확인" if e.ret == MV_E_ACCESS_DENIED else ""
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._serial}: {e}{hint}") from e
        self._opened = True

    def close(self) -> None:
        if self._opened:
            self._opened = False
            self._driver.close()

    def settings(self) -> dict[str, Param]:
        """지금 카메라 설정과 범위 (SDK 이름 → Param). 카메라에 없는 값은 빠진다."""
        self._need_open()
        try:
            return self._driver.settings()
        except MvsError as e:
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._camera_id}: {e}") from e

    def apply(self, changes: dict[str, str]) -> dict[str, Param]:
        """값을 카메라에 넣고 다시 읽은 설정을 돌려준다. 범위 밖 값이 하나라도 있으면 하나도 넣지 않는다."""
        params = self.settings()
        for key, value in changes.items():
            if key not in params:
                raise AcquisitionError(ErrorCode.INVALID_CONFIG, f"{key}: 이 카메라에 없는 설정")
            if key in ("OffsetX", "OffsetY"):
                continue  # 위치 범위는 새 크기에 따라 달라짐: 카메라가 확인 (거부하면 DEVICE_ERROR)
            param = params[key]
            if key in SENSOR_MAX and SENSOR_MAX[key] in params:  # 크기는 위치를 0으로 둔 뒤 넣으므로 센서 최대까지
                param = replace(param, high=float(params[SENSOR_MAX[key]].value))
            param.check(key, value)
        try:
            self._driver.apply(changes)
        except MvsError as e:
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._camera_id}: {e}") from e
        return self.settings()

    def trigger(self) -> None:
        """소프트웨어 트리거 한 번 (트리거 소스가 Software일 때 영상 한 장을 찍게 함)."""
        self._need_open()
        try:
            self._driver.trigger()
        except MvsError as e:
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._camera_id}: {e}") from e

    def watch_lost(self, lost: Callable[[], None]) -> None:
        """카메라가 빠지면 lost를 부르게 한다 (SDK 스레드에서 불림). 열린 뒤에만."""
        self._need_open()
        try:
            self._driver.watch(lost)
        except MvsError as e:
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._camera_id}: {e}") from e

    def _need_open(self) -> None:
        if not self._opened:
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._camera_id}: 열지 않은 카메라")

    def grab(self, timeout_s: float) -> FrameRef:
        if not self._opened:
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._camera_id}: 열지 않은 카메라")
        try:
            raw = self._driver.read(max(1, round(timeout_s * 1000)))
            stamp_ns = self._monotonic_ns()
            image = to_bgr(raw)
        except MvsError as e:
            code = ErrorCode.TIMEOUT if e.ret in TIMEOUT_CODES else ErrorCode.DEVICE_ERROR
            raise AcquisitionError(code, f"{self._camera_id}: {e}") from e
        kind = PixelFormat.MONO8 if image.ndim == 2 else PixelFormat.BGR8
        return FrameRef.from_array(raw.frame_num, self._camera_id, self._clock(), stamp_ns, kind, image)


def find_cameras(driver: MvsDriver | None = None) -> list[CameraInfo]:
    """연결된 카메라 목록. SDK가 없거나 검색이 실패하면 AcquisitionError."""
    try:
        return (driver if driver is not None else SdkDriver()).enumerate()
    except MvsError as e:
        raise AcquisitionError(ErrorCode.DEVICE_ERROR, str(e)) from e


# ---- 아래는 실제 SDK를 부르는 층 (tests/hardware에서 확인) ----

_sdk: Any = None


def load_sdk() -> Any:
    """MVS 설치 폴더의 예제 모듈(MvImport)을 불러온다. 한 번만 초기화하고 프로그램이 끝날 때 정리한다."""
    global _sdk
    if _sdk is not None:
        return _sdk
    folder = Path(os.getenv("MVCAM_COMMON_RUNENV", "")) / "Samples" / "Python" / "MvImport"
    if not (folder / "MvCameraControl_class.py").is_file():
        raise MvsError("MVS SDK 찾기 (MVS 설치 확인)")
    # 패키징한 .exe는 DLL을 찾을 때 PATH를 보지 않음 → MVS 설치가 만든 환경 변수로 DLL 폴더를 알려 줌
    for dll_dir in os.getenv("GENICAM_GENTL64_PATH", "").split(os.pathsep):
        if dll_dir and os.path.isdir(dll_dir):
            os.add_dll_directory(dll_dir)
    if str(folder) not in sys.path:
        sys.path.append(str(folder))
    sdk = importlib.import_module("MvCameraControl_class")
    check(sdk.MvCamera.MV_CC_Initialize(), "MVS SDK 초기화")
    atexit.register(sdk.MvCamera.MV_CC_Finalize)
    _sdk = sdk
    return sdk


def check(ret: int, step: str) -> None:
    if ret != 0:
        raise MvsError(step, ret)


def _text(arr: Any) -> str:
    """SDK 구조체의 바이트 배열 → 문자열 (뒤쪽 0 바이트 제거)."""
    return bytes(arr).split(b"\0", 1)[0].decode("ascii", "replace")


MV_EXCEPTION_DEV_DISCONNECT = 0x00008001  # SDK 예외 알림 종류: 장치 끊김 (CameraParams_const.py)
ExceptionCallback = CFUNCTYPE(None, c_uint, c_void_p)  # 64비트 SDK 예외 알림 함수 모양 (msg_type, user)


class SdkDriver:
    def __init__(self) -> None:
        self._cam: Any = None
        self._watch: Any = None  # 등록한 알림 함수 (SDK가 부르는 동안 지워지지 않게 붙잡아 둠)

    def _devices(self) -> list[tuple[Any, CameraInfo]]:
        sdk = load_sdk()
        devices = sdk.MV_CC_DEVICE_INFO_LIST()
        check(sdk.MvCamera.MV_CC_EnumDevices(sdk.MV_GIGE_DEVICE | sdk.MV_USB_DEVICE, devices), "카메라 검색")
        found = []
        for i in range(devices.nDeviceNum):
            info = cast(devices.pDeviceInfo[i], POINTER(sdk.MV_CC_DEVICE_INFO)).contents
            kinds = {sdk.MV_USB_DEVICE: ("USB3", "stUsb3VInfo"), sdk.MV_GIGE_DEVICE: ("GigE", "stGigEInfo")}
            if info.nTLayerType in kinds:
                interface, field = kinds[info.nTLayerType]
                d = getattr(info.SpecialInfo, field)
                maker = _text(d.chManufacturerName)
                camera = CameraInfo(_text(d.chSerialNumber), _text(d.chModelName), maker, interface)
                found.append((info, camera))
        return found

    def enumerate(self) -> list[CameraInfo]:
        return [c for _, c in self._devices()]

    def open(self, serial: str) -> None:
        sdk = load_sdk()
        info = next((i for i, c in self._devices() if c.serial == serial), None)
        if info is None:
            raise MvsError(f"시리얼 {serial} 찾기")
        cam = sdk.MvCamera()
        check(cam.MV_CC_CreateHandle(info), "핸들 만들기")
        try:
            check(cam.MV_CC_OpenDevice(sdk.MV_ACCESS_Exclusive, 0), "카메라 열기")
            try:
                check(cam.MV_CC_SetGrabStrategy(sdk.MV_GrabStrategy_LatestImagesOnly), "받기 정책 설정")
                check(cam.MV_CC_StartGrabbing(), "촬영 시작")
            except MvsError:
                cam.MV_CC_CloseDevice()
                raise
        except MvsError:
            cam.MV_CC_DestroyHandle()
            raise
        self._cam = cam

    def read(self, timeout_ms: int) -> RawFrame:
        if self._cam is None:
            raise MvsError("영상 받기 (열린 카메라 없음)")
        frame = load_sdk().MV_FRAME_OUT()
        memset(byref(frame), 0, sizeof(frame))
        check(self._cam.MV_CC_GetImageBuffer(frame, timeout_ms), "영상 받기")
        try:
            info = frame.stFrameInfo
            data = string_at(frame.pBufAddr, info.nFrameLen)  # SDK 버퍼 → 새 bytes (복사)
            return RawFrame(int(info.nWidth), int(info.nHeight), int(info.enPixelType), int(info.nFrameNum), data)
        finally:
            self._cam.MV_CC_FreeImageBuffer(frame)  # 버퍼는 바로 SDK에 돌려줌

    def settings(self) -> dict[str, Param]:
        if self._cam is None:
            raise MvsError("설정 읽기 (열린 카메라 없음)")
        values = {}
        for key, kind in SETTINGS:
            param = self._read(key, kind)
            if param is not None:
                values[key] = param
        return values

    def _read(self, key: str, kind: str) -> Param | None:
        """카메라 값 하나와 범위. 카메라가 지원하지 않으면 None."""
        sdk, cam = load_sdk(), self._cam
        if kind == "float":
            number = sdk.MVCC_FLOATVALUE()
            if cam.MV_CC_GetFloatValue(key, number) != 0:
                return None
            return Param("float", f"{number.fCurValue:g}", float(number.fMin), float(number.fMax))
        if kind == "int":
            whole = sdk.MVCC_INTVALUE()
            if cam.MV_CC_GetIntValue(key, whole) != 0:
                return None
            return Param("int", str(whole.nCurValue), whole.nMin, whole.nMax, max(1, whole.nInc))
        enum = sdk.MVCC_ENUMVALUE()
        if cam.MV_CC_GetEnumValue(key, enum) != 0:
            return None
        names = [self._symbol(key, enum.nSupportValue[i]) for i in range(enum.nSupportedNum)]
        return Param("enum", self._symbol(key, enum.nCurValue), options=tuple(names))

    def _symbol(self, key: str, value: int) -> str:
        """enum 숫자 값 → 이름 (예: 17301513 → BayerRG8)."""
        entry = load_sdk().MVCC_ENUMENTRY()
        entry.nValue = value
        if self._cam.MV_CC_GetEnumEntrySymbolic(key, entry) != 0:
            return str(value)
        return str(entry.chSymbolic.decode("ascii", "replace"))

    def apply(self, changes: dict[str, str]) -> None:
        if self._cam is None:
            raise MvsError("설정 적용 (열린 카메라 없음)")
        cam = self._cam
        kinds = dict(SETTINGS)
        stop = any(k in changes for k in STOP_TO_CHANGE)
        if stop:
            check(cam.MV_CC_StopGrabbing(), "촬영 멈춤")
        try:
            if "Width" in changes or "Height" in changes:
                for key in ("OffsetX", "OffsetY"):
                    check(cam.MV_CC_SetIntValue(key, 0), f"{key} 설정")
            for key in APPLY_ORDER:
                if key not in changes:
                    continue
                value = changes[key]
                if kinds[key] == "float":
                    ret = cam.MV_CC_SetFloatValue(key, float(value))
                elif kinds[key] == "int":
                    ret = cam.MV_CC_SetIntValue(key, int(value))
                else:
                    ret = cam.MV_CC_SetEnumValueByString(key, value)
                check(ret, f"{key}={value} 설정")
        finally:
            if stop:
                check(cam.MV_CC_StartGrabbing(), "촬영 다시 시작")

    def trigger(self) -> None:
        if self._cam is None:
            raise MvsError("소프트웨어 트리거 (열린 카메라 없음)")
        check(self._cam.MV_CC_SetCommandValue("TriggerSoftware"), "소프트웨어 트리거")

    def watch(self, lost: Callable[[], None]) -> None:
        if self._cam is None:
            raise MvsError("끊김 알림 등록 (열린 카메라 없음)")

        def on_exception(msg_type: int, _user: Any) -> None:
            if msg_type == MV_EXCEPTION_DEV_DISCONNECT:
                lost()

        callback = ExceptionCallback(on_exception)
        check(self._cam.MV_CC_RegisterExceptionCallBack(callback, None), "끊김 알림 등록")
        self._watch = callback

    def close(self) -> None:
        cam, self._cam = self._cam, None
        if cam is not None:  # 닫기는 실패해도 끝까지 진행
            cam.MV_CC_StopGrabbing()
            cam.MV_CC_CloseDevice()
            cam.MV_CC_DestroyHandle()
