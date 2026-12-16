"""블롭(붙어 있는 흰 픽셀 덩어리) 찾기·세기·판정 (TOOL-004, ROI-002).

계산은 실습 blob_test.py의 find_blobs·judge와 같다 (QA-002):
- 영상 전체에서 바깥 윤곽을 찾고, 노이즈 면적보다 작은 덩어리(먼지)는 버린다.
- ROI는 자르지 않고 거르는 데만 쓴다: 경계 상자가 ROI에 조금이라도 걸친 덩어리만 남긴다.
- 대상 면적 범위 안 덩어리 = 대상 (예: 명함). 그 외 덩어리 = 가장 큰 덩어리를 뺀 나머지.
측정값 (판정에 씀):
- count: 블롭 개수(시안 03, 대상 면적 범위 안 덩어리 수) → [count_min, count_max]
- convexity: 대상 중 가장 낮은 볼록도(면적 ÷ 볼록 껍질 면적) → convexity_min 이상.
  대상이 없으면 내지 않음 (count가 이미 NG)
- others: 그 외 덩어리 개수 → others_max 이하
노이즈 면적 기본 10px²: VisionPro CogBlob ConnectivityMinPixels 기본 10과 같음 (OpenCV SimpleBlobDetector 25,
HALCON select_shape 150, 11/3 비교). 작은 영역 제거 기본 10과도 맞춤.
"""

from collections.abc import Mapping
from dataclasses import dataclass

import cv2
import numpy as np

from onevision.domain.errors import DomainError, ErrorCode, NotSupportedError
from onevision.domain.geometry import RectROI, Unit
from onevision.domain.measurement import Limits, Measurement
from onevision.domain.tool import ParamSpec, ParamValue, PortSpec, PortType, ToolCategory, ToolSpec
from onevision.tools.base import image_input

NO_LIMIT = 1e12  # 면적 상한을 두지 않을 때
AREA_STEP = 1.0  # 면적 칸 ▲▼ 1px² (HALCON select_shape 권장 단위 1.0). 볼록도는 단위 자료가 없어 자릿수에 맞춤


@dataclass(frozen=True)
class Blob:
    area: float  # px² (윤곽 안쪽 면적, cv2.contourArea)
    cx: int  # 무게 중심 px (실습과 같이 정수로 버림)
    cy: int
    bbox: tuple[int, int, int, int]  # 경계 상자 (x, y, 너비, 높이)
    convexity: float
    is_target: bool  # 대상 면적 범위 안인지


class BlobCount:
    spec = ToolSpec(
        "blob",
        "블롭",
        ToolCategory.INSPECT,
        "1",
        "1",
        (
            PortSpec("mask", PortType.MASK, "이진 영상"),
            PortSpec("roi", PortType.REGION, "검사 영역", resource_only=True),
        ),
        (PortSpec("blobs", PortType.OBJECT_LIST, "블롭 목록 (면적 큰 순)"),),
        (
            ParamSpec(
                "min_area",
                "노이즈 면적",
                float,
                10.0,
                0,
                NO_LIMIT,
                Unit.PX,
                "이보다 작은 덩어리는 노이즈로 보고 버림",
                step=AREA_STEP,
            ),
            ParamSpec(
                "target_area_min",
                "최소 면적",
                float,
                0.0,
                0,
                NO_LIMIT,
                Unit.PX,
                "이 면적 이상인 덩어리만 대상으로 셈",
                step=AREA_STEP,
            ),
            ParamSpec(
                "target_area_max",
                "최대 면적",
                float,
                NO_LIMIT,
                0,
                NO_LIMIT,
                Unit.PX,
                "이 면적 이하인 덩어리만 대상으로 셈",
                step=AREA_STEP,
            ),
            ParamSpec("count_min", "최소 개수", int, 1, 0, 100000, Unit.COUNT, "대상이 이보다 적으면 NG"),
            ParamSpec("count_max", "최대 개수", int, 1, 0, 100000, Unit.COUNT, "대상이 이보다 많으면 NG"),
            ParamSpec(
                "convexity_min",
                "볼록도 하한",
                float,
                0.0,
                0,
                1,
                help="파이거나 접히면 낮아짐. 대상 중 가장 낮은 값이 이보다 낮으면 NG, 0이면 검사 안 함",
            ),
            ParamSpec(
                "others_max",
                "그 외 덩어리 상한",
                int,
                100000,
                0,
                100000,
                Unit.COUNT,
                "가장 큰 덩어리 말고 다른 덩어리가 이보다 많으면 NG",
            ),
        ),
    )

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]:
        if config["target_area_min"] > config["target_area_max"] or config["count_min"] > config["count_max"]:
            raise DomainError(ErrorCode.INVALID_CONFIG, "하한이 상한보다 큼 (대상 면적 또는 개수)")
        mask = image_input(inputs, "mask")
        roi = inputs.get("roi")
        if not isinstance(roi, RectROI):
            raise DomainError(ErrorCode.INPUT_MISSING, "입력 roi(RectROI)가 없음")
        if roi.angle_deg != 0:
            raise NotSupportedError("회전 ROI는 블롭 도구에서 아직 지원하지 않음")
        height, width = mask.shape
        if not roi.fits_in(width, height):
            raise DomainError(ErrorCode.ROI_OUT_OF_IMAGE, f"ROI가 영상({width}×{height}) 밖으로 나감: {roi.corners()}")

        x1, y1 = roi.cx - roi.width / 2, roi.cy - roi.height / 2
        x2, y2 = x1 + roi.width, y1 + roi.height
        area_lo, area_hi = float(config["target_area_min"]), float(config["target_area_max"])
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        blobs = []
        for cnt in contours:
            area = float(cv2.contourArea(cnt))
            if area < config["min_area"]:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            if x + w <= x1 or x >= x2 or y + h <= y1 or y >= y2:
                continue
            hull_area = float(cv2.contourArea(cv2.convexHull(cnt)))
            m = cv2.moments(cnt)
            cx = int(m["m10"] / m["m00"]) if m["m00"] else x + w // 2
            cy = int(m["m01"] / m["m00"]) if m["m00"] else y + h // 2
            convexity = area / hull_area if hull_area else 0.0
            blobs.append(Blob(area, cx, cy, (x, y, w, h), convexity, area_lo <= area <= area_hi))
        blobs.sort(key=lambda b: b.area, reverse=True)

        targets = [b for b in blobs if b.is_target]
        measurements = [
            Measurement(
                "count", len(targets), Unit.COUNT, Limits(config["count_min"], config["count_max"]), label="블롭 개수"
            ),
            Measurement(
                "others", max(len(blobs) - 1, 0), Unit.COUNT, Limits(upper=config["others_max"]), label="그 밖의 덩어리"
            ),
        ]
        if targets:
            lowest = float(np.min([b.convexity for b in targets]))
            lowest_item = Measurement(
                "convexity", lowest, Unit.UNITLESS, Limits(config["convexity_min"]), label="볼록도"
            )
            measurements.insert(1, lowest_item)
        return tuple(measurements), {"blobs": tuple(blobs)}
