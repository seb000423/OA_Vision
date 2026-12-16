"""실패 주입 카메라: 다른 카메라를 감싸서 정해 둔 순번에 고장을 일부러 낸다 (D05, ACQ-005 시험용).

고장 난 순번의 영상은 안쪽 카메라에서 받아 버린다 (실제로 그 영상을 잃어버린 것과 같게).
그래서 다음 grab은 다음 새 영상을 주고, 잃어버린 영상이 나중에 섞여 나오지 않는다.
"""

from collections.abc import Mapping
from enum import StrEnum

from onevision.devices.camera import AcquisitionError, Camera
from onevision.domain.errors import ErrorCode
from onevision.domain.frame import FrameRef


class Fault(StrEnum):
    TIMEOUT = "TIMEOUT"
    DEVICE_ERROR = "DEVICE_ERROR"


FAULT_CODES = {Fault.TIMEOUT: ErrorCode.TIMEOUT, Fault.DEVICE_ERROR: ErrorCode.DEVICE_ERROR}


class FaultInjectingCamera:
    def __init__(self, inner: Camera, faults: Mapping[int, Fault]) -> None:
        """faults: grab 순번(0부터) → 낼 고장."""
        self._inner = inner
        self._faults = dict(faults)
        self._calls = 0

    @property
    def camera_id(self) -> str:
        return self._inner.camera_id

    def open(self) -> None:
        self._inner.open()
        self._calls = 0

    def close(self) -> None:
        self._inner.close()

    def grab(self, timeout_s: float) -> FrameRef:
        n = self._calls
        self._calls += 1
        frame = self._inner.grab(timeout_s)
        fault = self._faults.get(n)
        if fault is not None:
            raise AcquisitionError(FAULT_CODES[fault], f"{self.camera_id}: 주입한 고장 {fault} ({n + 1}번째 grab)")
        return frame
