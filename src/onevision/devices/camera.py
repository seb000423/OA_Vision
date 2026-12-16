"""카메라 공통 약속 (개발계획 8장). 실제 카메라 어댑터와 가상 카메라가 같은 약속을 지킨다.

지금은 D05에 필요한 열기·닫기·한 장 받기만 정한다. 파라미터·트리거·재연결은 실제 어댑터(D10)와 함께 정한다.
"""

from typing import Protocol

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.frame import FrameRef


class AcquisitionError(DomainError):
    """영상을 받지 못함. 지난 영상을 대신 돌려주지 않고 반드시 이 예외를 낸다 (ACQ-005).

    code: TIMEOUT(시간 초과) · DEVICE_ERROR(장치·파일 오류) · INPUT_MISSING(더 줄 영상이 없음)
    """

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(code, message)


class Camera(Protocol):
    @property
    def camera_id(self) -> str: ...

    def open(self) -> None: ...

    def close(self) -> None: ...

    def grab(self, timeout_s: float) -> FrameRef:
        """영상 한 장. 실패하면 AcquisitionError."""
        ...
