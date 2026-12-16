"""파일 카메라: 사진 파일을 카메라처럼 한 장씩 내준다 (ACQ-003, D05).

- 영상 번호(frame_id)는 grab할 때마다 0, 1, 2 … 로 늘어난다. 읽기에 실패해도 번호는 늘어서 빠진 영상이 드러난다.
- 읽지 못한 파일은 건너뛰고 오류를 낸다. 바로 전 영상을 대신 돌려주지 않는다 (ACQ-005).
- 사진은 생긴 그대로 읽는다 (11/30): 흑백 파일은 흑백(MONO8), 컬러 파일은 컬러(BGR8). 전에는 흑백 PNG도 컬러로
  읽어서, 흑백 카메라 사진인데도 워크플로우에서 흑백 변환을 빼면 도구가 '컬러 영상은 못 받음'으로 멈췄음.
  흑백이 필요한 검사에 컬러가 들어오면 지금처럼 그 오류로 알린다 (흑백 변환을 넣는 것은 사용자가 정함).
"""

import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt

from onevision.devices.camera import AcquisitionError
from onevision.domain.errors import ErrorCode
from onevision.domain.frame import FrameRef, PixelFormat

READ_FLAGS = {PixelFormat.BGR8: cv2.IMREAD_COLOR, PixelFormat.MONO8: cv2.IMREAD_GRAYSCALE}
AS_IS = cv2.IMREAD_ANYCOLOR  # 흑백은 흑백, 컬러는 컬러 (투명 칸은 빼고, 16비트는 8비트로)


def now_utc() -> datetime:
    return datetime.now(UTC)


def image_format(image: npt.NDArray[np.uint8]) -> PixelFormat:
    """영상 모양으로 본 픽셀 형식: 2차원이면 흑백(MONO8), 아니면 컬러(BGR8)."""
    return PixelFormat.MONO8 if image.ndim == 2 else PixelFormat.BGR8


def read_image(path: Path, pixel_format: PixelFormat | None = None) -> npt.NDArray[np.uint8]:
    """사진 파일 한 장을 8비트 영상으로 읽는다. pixel_format이 없으면 생긴 그대로 (11/30), 있으면 그 형식으로 바꿔
    읽는다 (기준 영상 등록처럼 흑백이 꼭 필요할 때). 못 읽으면 AcquisitionError."""
    # cv2.imread는 Windows에서 한글 경로를 못 읽어서 바이트로 읽은 뒤 푼다
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError as e:
        raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{path.name}: 파일을 열 수 없음 ({e})") from e
    flag = AS_IS if pixel_format is None else READ_FLAGS[pixel_format]
    image = cv2.imdecode(data, flag) if data.size else None
    if image is None or image.dtype != np.uint8:
        raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{path.name}: 8비트 영상으로 읽을 수 없음")
    return image.astype(np.uint8, copy=False)


class FileCamera:
    def __init__(
        self,
        paths: Sequence[Path],
        camera_id: str = "file0",
        pixel_format: PixelFormat | None = None,
        loop: bool = False,
        sort_by_name: bool = True,
        clock: Callable[[], datetime] = now_utc,
        monotonic_ns: Callable[[], int] = time.monotonic_ns,
    ) -> None:
        if pixel_format is not None and pixel_format not in READ_FLAGS:
            raise AcquisitionError(ErrorCode.INVALID_CONFIG, f"파일 카메라는 BGR8·MONO8만 지원 ({pixel_format})")
        self._paths = sorted(paths, key=lambda p: p.name) if sort_by_name else list(paths)
        self._camera_id = camera_id
        self._pixel_format = pixel_format
        self._loop = loop
        self._clock = clock
        self._monotonic_ns = monotonic_ns
        self._opened = False
        self._index = 0
        self._next_frame_id = 0
        self._sources: dict[int, Path] = {}

    @property
    def camera_id(self) -> str:
        return self._camera_id

    @property
    def paths(self) -> list[Path]:
        return list(self._paths)

    def open(self) -> None:
        if not self._paths:
            raise AcquisitionError(ErrorCode.INPUT_MISSING, "재생할 사진이 없음")
        self._opened = True
        self._index = 0
        self._next_frame_id = 0
        self._sources.clear()

    def close(self) -> None:
        self._opened = False

    def seek(self, index: int) -> None:
        """다음 grab이 index번(0부터) 사진을 읽게 한다 (사진 목록에서 고른 사진·이전 사진, 11/12 키엔스 Filmstrip 비교).
        index = 장수면 목록 끝 (다음 grab은 끝 오류, loop면 처음부터)."""
        if not 0 <= index <= len(self._paths):
            raise AcquisitionError(
                ErrorCode.INVALID_CONFIG, f"{self._camera_id}: 사진 위치 {index}가 0~{len(self._paths)} 밖"
            )
        self._index = index

    def source(self, frame_id: int) -> Path:
        """영상 번호가 어느 파일에서 왔는지 (회귀 시험에서 정답과 대조할 때)."""
        return self._sources[frame_id]

    def grab(self, timeout_s: float) -> FrameRef:
        if not self._opened:
            raise AcquisitionError(ErrorCode.DEVICE_ERROR, f"{self._camera_id}: 열지 않은 카메라")
        if self._index >= len(self._paths):
            if not self._loop:
                raise AcquisitionError(ErrorCode.INPUT_MISSING, f"{self._camera_id}: 목록 끝 ({len(self._paths)}장)")
            self._index = 0
        path = self._paths[self._index]
        self._index += 1
        frame_id = self._next_frame_id
        self._next_frame_id += 1
        image = read_image(path, self._pixel_format)
        self._sources[frame_id] = path
        return FrameRef.from_array(
            frame_id,
            self._camera_id,
            self._clock(),
            self._monotonic_ns(),
            image_format(image),
            image,
        )
