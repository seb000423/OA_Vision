"""전처리 도구: 흑백 변환·블러·미디언 필터·밝기 보정 (TOOL-002, TOOL-005, TOOL-010, 개발계획 9장 영역 처리).

흑백·블러·밝기 보정 계산은 실습 blob_test.py의 preprocess·shading_gain과 같은 순서·같은 함수다
(QA-002: 옮기기 전후 숫자 일치). 미디언 필터는 C3에서 새로 넣음 (실습 프로그램에 없음).
블러 커널 기본 5: HALCON gauss_filter 기본 5와 같음 (11/3 비교).
블러·미디언은 컬러도 받아 채널마다 따로 계산한다 (HALCON 필터는 다채널 입력, OpenCV도 채널마다 계산, 11/3).
컬러는 흑백보다 약 3배 걸림 (2448×2048 한 장: 블러 5 = 4.5ms, 미디언 5 = 20ms, 미디언 7 이상 = 약 160~210ms).
밝기 보정은 흰 종이 기준 영상이 흑백이라 흑백만 받는다.
"""

from collections.abc import Mapping

import cv2
import numpy as np

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import Unit
from onevision.domain.measurement import Measurement
from onevision.domain.tool import ParamSpec, ParamValue, PortSpec, PortType, ToolCategory, ToolSpec
from onevision.tools.base import frozen, image_input

IMAGE_IN = PortSpec("image", PortType.IMAGE, "입력 영상")
IMAGE_OUT = PortSpec("image", PortType.IMAGE, "결과 영상")


class Gray:
    spec = ToolSpec("gray", "흑백 변환", ToolCategory.PREPROCESS, "1", "1", (IMAGE_IN,), (IMAGE_OUT,))

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]:
        image = image_input(inputs, "image", channels=None)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image.copy()
        return (), {"image": frozen(gray)}


class GaussianBlur:
    spec = ToolSpec(
        "gaussian_blur",
        "Gaussian",
        ToolCategory.PREPROCESS,
        "1",
        "1",
        (IMAGE_IN,),
        (IMAGE_OUT,),
        (
            ParamSpec(
                "ksize",
                "커널 크기",
                int,
                5,
                1,
                255,
                Unit.PX,
                "영상을 흐리게 하는 정도. 클수록 잡티가 더 지워짐",
                odd=True,
            ),
        ),
    )

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]:
        k = int(config["ksize"])
        if k % 2 == 0:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"커널 크기는 홀수여야 함 ({k})")
        image = image_input(inputs, "image", channels=None)
        return (), {"image": frozen(cv2.GaussianBlur(image, (k, k), 0))}


class MedianBlur:
    """주변 k×k 밝기의 가운데 값(중앙값)으로 바꾼다 (명세서 3장 필터, TOOL-010, C3).

    평균을 내는 가우시안 블러와 달리 튀는 점(먼지·반짝임)이 주변으로 번지지 않고 경계가 덜 흐려진다.
    10/30 명함 사진(2448×2048 흑백) 측정: 3 = 1ms, 5 = 5ms, 7~255 = 약 40~47ms로 크기와 상관없이 거의 같음
    (OpenCV가 7부터 크기에 덜 민감한 계산 방식으로 바꿈). 그래서 상한 255로 크게 넣어도 화면이 멈추지 않는다.
    기본 3: HALCON median_image 기본 반지름 1(= 3×3)·Matrox·Keyence 기본 3×3과 같음 (11/3 비교).
    """

    spec = ToolSpec(
        "median_blur",
        "Median",
        ToolCategory.PREPROCESS,
        "1",
        "1",
        (IMAGE_IN,),
        (IMAGE_OUT,),
        (
            ParamSpec(
                "ksize",
                "커널 크기",
                int,
                3,
                1,
                255,
                Unit.PX,
                "클수록 큰 점(먼지·잡티)까지 지워지지만 글자도 뭉개짐",
                odd=True,
            ),
        ),
    )

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]:
        k = int(config["ksize"])
        if k % 2 == 0:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"커널 크기는 홀수여야 함 ({k})")
        image = image_input(inputs, "image", channels=None)
        return (), {"image": frozen(cv2.medianBlur(image, k))}


class ShadingCorrection:
    """흰 종이 사진으로 위치별 곱할 값(gain)을 구해, 가운데보다 어두운 곳을 그만큼 밝힌다.

    gain은 흰 종이 사진과 설정으로만 정해지므로 한 번 구해 기억해 둔다 (D10 측정: 매번 구하면 한 장에 60~90ms).
    같은 흰 종이 영상 객체이고 잠긴 영상(레시피 자원처럼 내용이 안 바뀜)이며 설정도 같을 때만 재사용한다.
    """

    def __init__(self) -> None:
        self._cached: tuple[object, int, int, float, np.ndarray] | None = None  # (흰 영상, 블러, 크기, ref, gain)

    spec = ToolSpec(
        "shading",
        "조명 불균일 보정",
        ToolCategory.PREPROCESS,
        "1",
        "1",
        (IMAGE_IN, PortSpec("white", PortType.IMAGE, "흰 종이 기준 영상", resource_only=True)),
        (IMAGE_OUT,),
        (
            ParamSpec(
                "white_blur",
                "기준 영상 블러",
                int,
                101,
                1,
                1001,
                Unit.PX,
                "흰 종이 사진을 흐리게 하는 정도. 종이 결·먼지를 지워 밝기 흐름만 남김",
                odd=True,
            ),
            ParamSpec(
                "center_size",
                "기준 밝기 영역",
                int,
                400,
                2,
                10000,
                Unit.PX,
                "가운데 이 크기 정사각형의 밝기를 기준으로 삼음",
            ),
        ),
    )

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]:
        k, size = int(config["white_blur"]), int(config["center_size"])
        if k % 2 == 0:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"기준 영상 블러는 홀수여야 함 ({k})")
        image = image_input(inputs, "image")
        white = image_input(inputs, "white")
        if white.shape != image.shape:
            raise DomainError(ErrorCode.INVALID_VALUE, f"기준 영상 크기 {white.shape} ≠ 입력 {image.shape}")
        h, w = white.shape
        if size > min(h, w):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"center_size {size}가 영상보다 큼 ({w}×{h})")
        cached = self._cached
        if cached is not None and cached[0] is white and cached[1:3] == (k, size):
            ref, gain = cached[3], cached[4]
        else:
            blurred = cv2.GaussianBlur(white.astype(np.float32), (k, k), 0)
            half = size // 2
            ref = float(np.median(blurred[h // 2 - half : h // 2 + half, w // 2 - half : w // 2 + half]))
            gain = ref / np.maximum(blurred, 1.0)
            self._cached = None if white.flags.writeable else (white, k, size, ref, gain)
        corrected = np.clip(image * gain, 0, 255).astype(np.uint8)
        measurements = (
            Measurement("reference_brightness", ref, Unit.UNITLESS, label="기준 밝기"),
        )  # 기록용 (판정 안 함)
        return measurements, {"image": frozen(corrected)}
