"""영상 한 장과 그 정보 (개발계획 4장·5장, ACQ-004).

영상 배열은 읽기 전용으로만 담는다. 카메라 버퍼는 다음 촬영 때 재사용되므로 from_array로 복사해서 만든다.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

import numpy as np
import numpy.typing as npt

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import IMAGE_FRAME, CoordinateFrame, Unit


class PixelFormat(StrEnum):
    MONO8 = "MONO8"  # 흑백 (높이, 너비)
    BGR8 = "BGR8"  # 컬러 (높이, 너비, 3), OpenCV 순서
    BAYER_RG8 = "BAYER_RG8"  # 카메라 원본 (높이, 너비), 색 변환 전


CHANNELS = {PixelFormat.MONO8: 1, PixelFormat.BGR8: 3, PixelFormat.BAYER_RG8: 1}


@dataclass(frozen=True, eq=False)
class FrameRef:
    frame_id: int  # 카메라별로 늘어나는 영상 번호
    camera_id: str
    acquired_at: datetime  # 달력 시각 (기록용, 시간대 포함)
    monotonic_ns: int  # 순서·간격 계산용 시계 (time.monotonic_ns)
    pixel_format: PixelFormat
    image: npt.NDArray[np.uint8]
    frame: CoordinateFrame = IMAGE_FRAME

    def __post_init__(self) -> None:
        if self.frame_id < 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"frame_id는 0 이상 ({self.frame_id})")
        if not self.camera_id:
            raise DomainError(ErrorCode.INVALID_VALUE, "camera_id가 비어 있음")
        if self.acquired_at.tzinfo is None:
            raise DomainError(ErrorCode.INVALID_VALUE, "acquired_at에 시간대가 없음")
        if self.frame.unit is not Unit.PX:
            raise DomainError(ErrorCode.UNIT_MISMATCH, f"영상 좌표계는 px여야 함 ({self.frame.frame_id})")
        if self.image.dtype != np.uint8:
            raise DomainError(ErrorCode.INVALID_VALUE, f"영상 dtype은 uint8 ({self.image.dtype})")
        if self.image.flags.writeable:
            raise DomainError(ErrorCode.INVALID_VALUE, "영상 배열은 읽기 전용이어야 함 (from_array 사용)")
        channels = 1 if self.image.ndim == 2 else (self.image.shape[2] if self.image.ndim == 3 else 0)
        if channels != CHANNELS[self.pixel_format] or self.image.size == 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"{self.pixel_format}에 맞지 않는 영상 모양 {self.image.shape}")

    @classmethod
    def from_array(
        cls,
        frame_id: int,
        camera_id: str,
        acquired_at: datetime,
        monotonic_ns: int,
        pixel_format: PixelFormat,
        image: npt.NDArray[np.uint8],
        frame: CoordinateFrame = IMAGE_FRAME,
    ) -> FrameRef:
        """배열을 복사해 읽기 전용으로 담는다. 원본(카메라 버퍼 등)을 나중에 바꿔도 영향 없음."""
        owned = np.array(image, copy=True)
        owned.flags.writeable = False
        return cls(frame_id, camera_id, acquired_at, monotonic_ns, pixel_format, owned, frame)

    @property
    def width(self) -> int:
        return int(self.image.shape[1])

    @property
    def height(self) -> int:
        return int(self.image.shape[0])

    @property
    def stride(self) -> int:
        """한 줄의 바이트 수."""
        return int(self.image.strides[0])
