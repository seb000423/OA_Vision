"""검사·측정 도구: 도포 덮임 비율 (단순 판정, 11/29).

도포 도구(coating)의 판정 항목이 13가지로 늘어 설정이 약 65개가 되자, 사용자가 바로 이해하고 고칠 수 있는
단순 판정을 따로 둔다 (11/29 사용자 요청: '박스를 그리고 명암으로 이진화해서 라인마다 몇 % 이상이면 양호').
기존 도포 도구는 그대로 두고 레시피에서 고른다.

입력: 영상 정렬 뒤 영상, 도포 경로(띠 목록 = 라인 박스, 도포 도구와 같은 자원), 픽셀/mm 보정(선택, mm로도 표시).

계산 (라인마다):
1. 라인 박스를 똑바른 직사각형(가로 = 라인 길이, 세로 = 띠 폭, 1 px 간격)으로 편다 (warpAffine 한 번).
   흐림을 켜면 박스 둘레(3σ)까지 같이 펴서 흐린 뒤 잘라 낸다 (영상 전체를 흐리지 않음).
2. 이진화: 밝기가 도포 밝기 아래 ~ 위 안인 화소 = 페이스트.
3. 단면(라인을 가로지르는 한 줄, 1 px마다 하나)마다 페이스트 비율을 낸다 = 라인 프로필.
   비율이 최소 폭(기본 50 %) 이상이면 '덮임'. 도포 도구의 검사 점과 같은 뜻이지만 간격을 두지 않고
   모든 단면을 본다 (도포 도구는 간격이 크면 점 사이 짧은 끊김을 놓칠 수 있음).
4. 라인 덮임 비율 = 덮인 단면 수 ÷ 단면 수 × 100. 라인 커버리지 최소(기본 95 %) 밑이면 NG.
5. 가장 긴 끊김 = 덮이지 않은 단면이 이어진 가장 긴 길이(px). 켜면 최대 끊김 길이를 넘으면 NG.
   라인 % 만 보면 긴 라인의 짧은 끊김이 비율에 거의 안 드러나서 둔다 (1330 px 라인, 95 % 기준이면 66 px 끊김도 OK).
6. 구간 수가 0보다 크면 라인을 길이 순서로 고르게 나눈 구간마다 덮임 비율도 내고 라인 커버리지 최소로 판정한다.
7. 전체 덮임 비율 = 모든 라인 덮인 단면 합 ÷ 단면 합 (길이 가중). 켜면 전체 OK 기준 밑이면 NG.
참고값(판정 없음): 화소 덮임 비율 = 박스 안 페이스트 화소 ÷ 박스 화소 × 100.

판정 단위는 px (도포 도구와 같음). 보정을 이으면 끊김 길이를 mm로도 낸다 (참고값).

기준 사진으로 맞추기 (설정 2, 11/29 사용자 방향: '등록한 양품 사진이 기준이고 레시피에는 보정값만'):
- 기준 사진 = 정렬 기준과 같은 양품 사진 (편집기 [이 사진을 기준으로]가 두 입력에 같은 자원을 잇는다).
- 라인 박스 안(페이스트)과 박스 둘레(바닥)를 Otsu로 둘로 나눠 페이스트 밝기·바닥 밝기를 잰다.
  도포 밝기 범위 = 페이스트 밝기 ± 밝기 여유, 단 두 밝기의 가운데를 넘지 않음 (손으로 넣던 15~90 대신).
- 기준 사진의 라인마다 덮임 %를 재고, 라인 커버리지 최소 = 기준 사진 % − 허용 감소(%p).
  금지 영역 기준도 기준 사진 % + 허용.
- 기준 사진에서 잰 값은 참고값(ref_*)으로 같이 낸다. 기준 사진이 바뀌면(다른 영상 객체) 다시 잰다.
- 끄면(기본·설정 1 레시피) 예전처럼 손으로 넣은 밝기 범위·라인 커버리지 최소.

도포 금지 영역 (설정 2): 도포 경로의 금지 영역(사각형, 라인 사이처럼 페이스트가 있으면 안 되는 자리)마다
박스 안 페이스트 화소 %를 낸다 (같은 밝기 범위). 금지 영역 허용(%)을 넘으면 NG. 박스 안만 세므로 영역 하나에 1 ms 안팎.

밝기 확인 (설정 3, 11/29 사용자 방향: '보정으로 검출되는 범위까지를 허용치로, 그 밖은 사용자가 세팅을 맞춘다'):
- 기준 사진으로 맞출 때만. 밝기 수준 = 라인 박스 안 화소를 밝기 순으로 세워 가운데 절반의 평균.
  밝기 비율 = 지금 사진 수준 ÷ 기준 사진 수준. 재는 자리 4가지를 실제 사진으로 비교해 정함:
  박스 둘레(바닥)만 = 끊김 사진에서 비율이 올라가 끊김 1장을 놓침, 박스 안 어두운 절반 = 웨이브핀 양품이 NG,
  박스 안 + 둘레 = 틀린 판정은 없지만 20 % 끊김에 비율이 15 % 올라감, 박스 안 가운데 절반 = 틀린 판정 없음.
- 비율이 1 ± 허용 밝기 변화(기본 50 %, 설정 3에서는 20 %) 밖이면 NG가 아니라 검사 불가(ERROR):
  조명·노출이 기준 사진과 달라 밝기 범위가 안 맞는 사진이므로 판정하지 않는다. 0이면 확인 안 함.
- 11/29 실제 사진에 밝기를 곱해 봄 (기준과 35° 안으로 놓인 사진 14장): ×0.9~1.1은 판정 유지(단면은 ×0.8까지),
  ×1.25부터 양품이 NG, ×0.7부터 끊김을 놓침. 같은 날 찍은 사진끼리도 비율이 0.83~1.12로 흔들려 10 %로 두면
  정상 사진이 검사 불가가 된다 → 조명이 크게 바뀐 것만 거른다.

밝기 따라가기 (설정 4, 11/29 사용자 요청: '조명·노출이 조금 흔들려도 영향이 없게 자동으로 맞춘다'):
- 기준 사진으로 맞출 때만. 켜면 도포 밝기 범위(아래·위)에 위 밝기 비율을 곱해 지금 사진 밝기로 옮긴다.
  조명·노출이 바뀌면 페이스트와 바닥이 같은 배수로 밝아지므로 범위도 같은 배수로 옮기면 같은 화소가 뽑힌다.
  실제로 쓴 범위는 참고값 used_low·used_high.
- 같은 14장에 밝기를 곱해 다시 봄: 끄면 ×1.25부터 양품 NG(웨이브핀 3장, 단면 1장), ×0.7에서 끊김 1장 놓침.
  켜면 ×0.5~1.6에서 틀린 판정 0건 (×1.8에서 웨이브핀 양품 1장 NG).
  남는 것은 어두울 때 영상 정렬 점수가 모자라 검사 불가가 되는 사진
  (웨이브핀 ×0.9 이하 1~2장, 단면 ×0.6 이하: 정렬의 경계 세기 기준이 절대값이라 어두우면 윤곽이 약해짐).
- 그래서 허용 밝기 변화 기본값을 50 %로 넓힘 (틀린 판정이 없던 ×0.5~1.6 안쪽). 30 %로 두면 평소 비율이
  이미 1.05~1.1인 사진이 ×1.25에서 절반쯤 검사 불가가 됐다.
- 실제 41장(조명은 같고 놓은 각도가 다름)은 켜도 양품 OK 15/23 그대로 (2장이 서로 바뀜), 끊김은 모두 NG:
  돌려 놓아 생기는 밝기 무늬 차이는 한 배수로 설명되지 않아 따라가지 못한다.
"""

import math
from collections.abc import Mapping
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt

from onevision.domain.calibration import Calibration
from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import BeadPath, PathSegment, RectROI, Unit, line_names
from onevision.domain.measurement import Limits, Measurement
from onevision.domain.tool import (
    NG_ABOVE,
    NG_BELOW,
    ParamSpec,
    ParamValue,
    PortSpec,
    PortType,
    ToolCategory,
    ToolSpec,
    TuneItem,
)
from onevision.tools.base import Image, frozen, image_input

Matrix = npt.NDArray[np.float64]

VIEW_LEGEND = (
    ("#00ff00", "초록 테두리 = OK 라인"),
    ("#ff0000", "빨간 테두리 = NG 라인, 빨간 상자 = NG 구간"),
    ("#00c8ff", "하늘색 칠 = 페이스트로 본 화소 (이진화 결과)"),
    ("#ff0000", "굵은 빨간 줄 = 덮이지 않은 단면 (끊김)"),
    ("#a0a0a0", "회색 테두리 = 판정에서 뺀 라인"),
)
JUDGED_LEGEND = (("#ff0000", "빨간 테두리 = NG 라인, 반투명 빨강 = 실제로 안 덮인 자리"),)
AREA_LEGEND = (("#00ff00", "초록 테두리 = OK 라인"), *JUDGED_LEGEND)
MM_SUFFIX = "_mm"
PASTE_COLOR = (255, 200, 0)  # BGR 하늘색
OK_COLOR = (0, 255, 0)
NG_COLOR = (0, 0, 255)
SKIP_COLOR = (160, 160, 160)  # 판정에서 뺀 라인 (12/12)
KEEP_OK_COLOR = (0, 200, 255)  # BGR 주황: 금지 영역 OK
MIN_CONTRAST = 15  # 기준 사진 페이스트·바닥 밝기 차이가 이보다 작으면 밝기로 가를 수 없음
RING = 6  # 기준 사진에서 바닥 밝기를 잴 라인 박스 둘레 폭 최소 (px)


def cover_id(line: int, section: int | None = None) -> str:
    """라인(1부터) 덮임 비율 항목 ID. 구간(1부터)이면 cover_{라인}_{구간}."""
    return f"cover_{line}" if section is None else f"cover_{line}_{section}"


def gap_id(line: int) -> str:
    return f"gap_{line}"


def keep_id(zone: int) -> str:
    return f"keep_{zone}"


class Baseline:
    """기준 사진에서 잰 값: 페이스트·바닥 밝기, 그로 정한 밝기 범위, 라인마다 덮임 %, 금지 영역마다 페이스트 %."""

    def __init__(
        self, paste: float, metal: float, low: int, high: int, lines: list[float], zones: list[float], level: float
    ) -> None:
        self.paste, self.metal, self.low, self.high = paste, metal, low, high
        self.lines, self.zones = lines, zones
        self.level = level  # 밝기 수준 (brightness_level)


class Coverage:
    def __init__(self) -> None:
        self._cached: tuple[tuple[object, ...], Baseline] | None = None

    spec = ToolSpec(
        "coverage",
        "도포 덮임 비율",
        ToolCategory.INSPECT,
        "1",
        # 설정 2: 기준 사진으로 맞추기·금지 영역 판정 (11/29). 설정 1 레시피는 둘 다 끈 채로 열림
        # 설정 3: 밝기 확인 (11/29). 설정 2 레시피는 확인 없이(0) 열림
        # 설정 4: 밝기 따라가기 (11/29). 설정 3 레시피는 끈 채로 열림
        # 설정 5: 전체 덮임 판정 없앰 (12/12 vision_개선). 최종 판정은 라인별 판정만, 전체 덮임은 참고값
        # 설정 6: 페이스트 밝기 자동/직접 (12/15). 설정 5 레시피는 자동(예전과 같음)으로 열림
        "6",
        (
            PortSpec("image", PortType.IMAGE, "입력 영상 (정렬 뒤)"),
            PortSpec("path", PortType.PATH, "도포 경로 (라인 박스)", resource_only=True),
            PortSpec("calibration", PortType.CALIBRATION, "픽셀/mm 보정 (mm로도 표시)", optional=True),
            PortSpec(
                "reference",
                PortType.IMAGE,
                "기준 사진 (양품, 정렬 기준과 같은 사진)",
                resource_only=True,
                optional=True,
            ),
        ),
        (
            PortSpec("view", PortType.IMAGE, "덮임 보기", VIEW_LEGEND),
            PortSpec("view_ng", PortType.IMAGE, "덮임 보기 (판정만)", JUDGED_LEGEND),
            PortSpec("view_area", PortType.IMAGE, "덮임 보기 (검사 영역: OK 초록·NG 빨강)", AREA_LEGEND),
            PortSpec("mask", PortType.MASK, "페이스트 마스크 (라인 박스 안)"),
        ),
        (
            ParamSpec(
                "range_low",
                "도포 밝기 아래",
                int,
                15,
                0,
                255,
                help="이 밝기 이상 ~ '도포 밝기 위' 이하인 화소를 페이스트로 봄 (이진화)",
                shown_when_off="use_reference",
            ),
            ParamSpec(
                "range_high",
                "도포 밝기 위",
                int,
                90,
                0,
                255,
                help="페이스트가 바닥보다 어두우면 바닥 금속 밝기보다 낮게 둠",
                shown_when_off="use_reference",
            ),
            ParamSpec(
                "line_ok_min",
                "라인 커버리지 최소 (%)",
                float,
                95.0,
                0.0,
                100.0,
                help="라인(띠)마다 덮인 단면 비율이 이 값 밑이면 NG. 구간을 나누면 구간마다 같은 기준",
                step=0.5,
                shown_when_off="use_reference",  # 기준 사진으로 맞추면 안 쓰는 값 (기준 사진 % − 라인 허용 감소)
            ),
            ParamSpec(
                "use_gap",
                "끊김 길이 판정",
                bool,
                True,
                help="켜면 덮이지 않은 단면이 '최대 끊김 길이'보다 길게 이어진 라인을 NG",
            ),
            ParamSpec(
                "gap_max",
                "최대 끊김 길이",
                int,
                15,
                0,
                5000,
                Unit.PX,
                help="이 길이(px)까지 이어진 빈 곳은 허용. 0이면 빈 단면 하나도 NG",
                shown_when_on="use_gap",
            ),
            ParamSpec(
                "sections",
                "구간 수",
                int,
                0,
                0,
                50,
                Unit.COUNT,
                help="0보다 크면 라인을 길이 순서로 고르게 나눠 구간마다 덮임 비율을 내고 라인 커버리지 최소로 판정",
            ),
            ParamSpec(
                "cover_min",
                "최소 폭 (%)",
                float,
                50.0,
                1.0,
                100.0,
                help="라인을 가로지르는 한 줄에서 페이스트 화소가 이 비율 이상이면 그 단면은 덮임",
                step=5.0,
                group="고급",
            ),
            ParamSpec(
                "blur_sigma",
                "흐림 σ",
                float,
                0.0,
                0.0,
                10.0,
                help="0보다 크면 이진화 전에 가우스 흐림 (작은 반사·잡음 줄이기). 라인 박스 둘레만 계산",
                step=0.5,
                group="고급",
            ),
            ParamSpec(
                "use_reference",
                "기준 사진으로 맞추기",
                bool,
                False,
                help="켜면 기준 사진(양품)에서 페이스트·바닥 밝기와 라인 덮임 %를 재서 밝기 범위와 라인 기준을 정함. "
                "이때 '도포 밝기 아래·위'와 '라인 커버리지 최소'는 쓰지 않음",
                group="기준 사진",
            ),
            ParamSpec(
                "range_auto",
                "페이스트 밝기 자동",
                bool,
                True,
                help="켜면 기준 사진에서 페이스트·바닥 밝기를 재서 범위를 정함 (페이스트 ± 밝기 여유). "
                "끄면 '도포 밝기 아래·위'로 직접 정한 범위를 씀 (라인 기준은 그대로 기준 사진 % − 허용 감소)",
                group="기준 사진",
                shown_when_on="use_reference",
            ),
            ParamSpec(
                "range_margin",
                "밝기 여유",
                int,
                60,
                1,
                128,
                help="기준 사진 페이스트 밝기 ± 이 값을 페이스트로 봄 (바닥 쪽은 두 밝기의 가운데까지만). "
                "기본 60 = 실제 사진에서 바닥 쪽은 가운데까지, 반대쪽은 거의 끝까지 (11/29 24장 손 설정과 판정 같음)",
                group="기준 사진",
                shown_when_on="use_reference",
            ),
            ParamSpec(
                "line_drop_max",
                "라인 허용 감소 (%p)",
                float,
                5.0,
                0.0,
                100.0,
                help="라인 덮임이 기준 사진의 그 라인보다 이만큼 넘게 낮으면 NG (예: 기준 99.5 %, 5 → 94.5 % 밑 NG)",
                step=0.5,
                group="기준 사진",
                shown_when_on="use_reference",
            ),
            ParamSpec(
                "use_keep_out",
                "금지 영역 판정",
                bool,
                True,
                help="도포 경로에 금지 영역이 있으면 영역마다 페이스트 화소 %를 재서 '금지 영역 허용'을 넘으면 NG",
            ),
            ParamSpec(
                "keep_out_max",
                "금지 영역 허용 (%)",
                float,
                5.0,
                0.0,
                100.0,
                help="금지 영역 안 페이스트 화소 비율 상한. 기준 사진으로 맞추면 기준 사진 값 + 이 값",
                step=0.5,
                shown_when_on="use_keep_out",
            ),
            ParamSpec(
                "bright_change_max",
                "허용 밝기 변화 (%)",
                float,
                50.0,
                0.0,
                100.0,
                help="기준 사진으로 맞출 때만 씀. 라인 둘레 밝기가 기준 사진보다 이만큼 넘게 밝거나 어두우면 "
                "판정하지 않고 검사 불가 (조명·노출을 기준 사진 찍을 때와 맞춰야 함). 0이면 확인 안 함",
                step=1.0,
                shown_when_on="use_reference",
            ),
            ParamSpec(
                "bright_follow",
                "밝기 따라가기",
                bool,
                True,
                help="기준 사진으로 맞출 때만 씀. 켜면 지금 사진의 라인 둘레 밝기가 기준 사진의 몇 배인지 재서 "
                "도포 밝기 범위를 그만큼 옮김 (조명·노출이 조금 흔들려도 같은 판정)",
                shown_when_on="use_reference",
            ),
        ),
        tune_items=(
            TuneItem("cover_", "line_ok_min", NG_BELOW, label="덮임 비율 (%) (가장 나쁜 라인·구간)"),
            TuneItem("gap_", "gap_max", NG_ABOVE, "use_gap", label="가장 긴 끊김 (가장 나쁜 라인)"),
            TuneItem(
                "keep_", "keep_out_max", NG_ABOVE, "use_keep_out", label="금지 영역 페이스트 (%) (가장 나쁜 영역)"
            ),
        ),
    )

    def execute(
        self, inputs: Mapping[str, object], config: Mapping[str, ParamValue]
    ) -> tuple[tuple[Measurement, ...], dict[str, object]]:
        image = image_input(inputs, "image")
        path = inputs.get("path")
        if not isinstance(path, BeadPath):
            raise DomainError(ErrorCode.INPUT_MISSING, "입력 path(도포 경로)가 없음")
        h, w = image.shape
        if not path.fits_in(w, h):
            raise DomainError(ErrorCode.ROI_OUT_OF_IMAGE, f"도포 경로가 영상({w}×{h}) 밖으로 나감")
        calibration = inputs.get("calibration")
        if calibration is not None:
            if not isinstance(calibration, Calibration):
                raise DomainError(ErrorCode.INVALID_VALUE, "입력 calibration이 픽셀/mm 보정이 아님")
            calibration.scale.to_mm(1.0, (w, h))  # 보정과 해상도가 다르면 여기서 UNIT_MISMATCH (검사 불가)
        low, high = int(config["range_low"]), int(config["range_high"])
        if low > high:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"도포 밝기 아래 {low} > 위 {high}")
        sigma = float(config["blur_sigma"])
        cover = float(config["cover_min"]) / 100.0
        sections = int(config["sections"])
        keep_max = float(config["keep_out_max"])
        zones = path.keep_out if config["use_keep_out"] else ()

        measurements: list[Measurement] = []
        base: Baseline | None = None
        if config["use_reference"]:
            reference = inputs.get("reference")
            if reference is None:
                raise DomainError(ErrorCode.INPUT_MISSING, "'기준 사진으로 맞추기'를 켰는데 기준 사진 입력이 없음")
            reference = image_input(inputs, "reference")
            if reference.shape != image.shape:
                raise DomainError(ErrorCode.INVALID_VALUE, f"기준 사진 크기 {reference.shape} ≠ 입력 {image.shape}")
            fixed = None if config["range_auto"] else (low, high)
            base = self._baseline(reference, path, zones, sigma, cover, int(config["range_margin"]), fixed)
            low, high = base.low, base.high
            measurements += [
                Measurement("ref_paste", base.paste, Unit.UNITLESS, label="기준 사진 페이스트 밝기 (참고)"),
                Measurement("ref_metal", base.metal, Unit.UNITLESS, label="기준 사진 바닥 밝기 (참고)"),
                Measurement("ref_low", float(low), Unit.UNITLESS, label="쓴 도포 밝기 아래 (참고)"),
                Measurement("ref_high", float(high), Unit.UNITLESS, label="쓴 도포 밝기 위 (참고)"),
            ]
            change = float(config["bright_change_max"]) / 100.0
            follow = bool(config["bright_follow"])
            ratio = brightness_level(image, path) / base.level if change > 0 or follow else 1.0
            if follow:
                # 밝기 따라가기: 지금 사진이 기준 사진보다 ratio배 밝으면 도포 밝기 범위도 ratio배로 옮긴다
                low, high = min(round(low * ratio), 255), min(round(high * ratio), 255)
                measurements += [
                    Measurement("used_low", float(low), Unit.UNITLESS, label="밝기를 따라간 도포 밝기 아래 (참고)"),
                    Measurement("used_high", float(high), Unit.UNITLESS, label="밝기를 따라간 도포 밝기 위 (참고)"),
                ]
            if change > 0:
                allowed = Limits(1.0 - change, 1.0 + change)
                measurements.append(
                    Measurement(
                        "bright",
                        ratio,
                        Unit.UNITLESS,
                        allowed,
                        valid=allowed.contains(ratio),
                        label="밝기 비율 (기준 사진 대비)",
                    )
                )

        lines: list[LineResult] = []
        for i, segment in enumerate(path.segments, start=1):
            line_limit, line_gap = line_limits(segment, config, None if base is None else base.lines[i - 1])
            if base is not None:
                measurements.append(
                    Measurement(
                        f"ref_cover_{i}", base.lines[i - 1], Unit.UNITLESS, label=f"기준 사진 라인 {i} 덮임 (%)"
                    )
                )
            note = "" if segment.inspect else " (판정 제외)"
            line = measure_line(image, segment, sigma, low, high, cover)
            lines.append(line)
            covered = line.covered
            pct = 100.0 * float(covered.mean())
            measurements.append(
                Measurement(cover_id(i), pct, Unit.UNITLESS, line_limit, label=f"라인 {i} 덮임 (%){note}")
            )
            measurements.append(
                Measurement(gap_id(i), float(line.longest_gap), Unit.PX, line_gap, label=f"라인 {i} 가장 긴 끊김{note}")
            )
            for k, (a, b) in enumerate(section_bounds(covered.size, sections), start=1):
                part = 100.0 * float(covered[a:b].mean())
                line.sections.append((a, b, line_limit is None or line_limit.contains(part)))
                measurements.append(
                    Measurement(cover_id(i, k), part, Unit.UNITLESS, line_limit, label=f"라인 {i}-{k} 덮임 (%){note}")
                )
            line.inspect = segment.inspect
            line.ok = (
                (line_limit is None or line_limit.contains(pct))
                and (line_gap is None or line_gap.contains(line.longest_gap))
                and all(ok for _, _, ok in line.sections)
            )

        keeps: list[tuple[RectROI, bool]] = []
        for k, zone in enumerate(zones, start=1):
            pct = zone_paste(image, zone, low, high)
            limit = Limits(upper=min(keep_max + (base.zones[k - 1] if base else 0.0), 100.0))
            keeps.append((zone, limit.contains(pct)))
            measurements.append(Measurement(keep_id(k), pct, Unit.UNITLESS, limit, label=f"금지 영역 {k} 페이스트 (%)"))

        total_columns = sum(line.covered.size for line in lines)
        total = 100.0 * sum(int(line.covered.sum()) for line in lines) / total_columns
        # 12/12: 전체 덮임은 판정하지 않음 (라인마다 기준이 달라 하나의 전체 기준은 근거가 없음). 참고값만
        measurements.append(Measurement("total_cover", total, Unit.UNITLESS, label="전체 덮임 (%) (참고)"))
        pixels = sum(line.paste.size for line in lines)
        pixel_pct = 100.0 * sum(int(line.paste.sum()) for line in lines) / pixels
        measurements.append(Measurement("pixel_cover", pixel_pct, Unit.UNITLESS, label="화소 덮임 (%) (참고)"))
        if isinstance(calibration, Calibration):
            scale = calibration.scale.mm_per_px
            measurements += [
                Measurement(
                    m.item_id + MM_SUFFIX,
                    m.value * scale,
                    Unit.MM,
                    frame=calibration.frame,
                    label=f"{m.name} (mm)",
                )
                for m in list(measurements)
                if m.unit is Unit.PX
            ]

        mask = paste_mask(lines, (h, w))
        return tuple(measurements), {
            "view": frozen(coverage_view(image, lines, mask, judged_only=False, keeps=keeps)),
            "view_ng": frozen(coverage_view(image, lines, mask, judged_only=True, keeps=keeps)),
            "view_area": frozen(coverage_view(image, lines, mask, judged_only=True, keeps=keeps, ok_lines=True)),
            "mask": frozen(mask),
        }

    def _baseline(
        self,
        reference: Image,
        path: BeadPath,
        zones: tuple[RectROI, ...],
        sigma: float,
        cover: float,
        margin: int,
        fixed: tuple[int, int] | None = None,
    ) -> Baseline:
        """기준 사진에서 잰 값. 같은 잠긴 영상·경로·설정이면 전에 잰 것 (영상 정렬의 기준 윤곽과 같은 방식)."""
        key = (reference, path, zones, sigma, cover, margin, fixed)
        cached = self._cached
        if cached is not None and cached[0][0] is reference and cached[0][1:] == key[1:]:
            return cached[1]
        base = measure_baseline(reference, path, zones, sigma, cover, margin, fixed)
        self._cached = None if reference.flags.writeable else (key, base)
        return base


def line_limits(
    segment: PathSegment, config: Mapping[str, object], reference: float | None
) -> tuple[Limits | None, Limits | None]:
    """라인 하나의 덮임 기준·끊김 기준 (12/12 라인별 기준). 라인에 안 정한 값은 도구 공통 값을 씀.

    덮임: 라인 최소 % 가 있으면 그대로, 없으면 기준 사진 % - (라인 허용 감소 또는 공통 허용 감소),
    기준 사진이 없으면 공통 최소 %. 끊김: 라인 최대 끊김이 있으면 (공통 끊김 판정이 꺼져 있어도) 그것,
    없으면 공통 끊김 판정이 켜졌을 때만 공통 값. 검사 안 하는 라인은 둘 다 None (재기만 함).
    """
    if not segment.inspect:
        return None, None
    if segment.line_ok_min is not None:
        cover = Limits(lower=segment.line_ok_min)
    elif reference is not None:
        drop = segment.line_drop_max if segment.line_drop_max is not None else float(config["line_drop_max"])  # type: ignore[arg-type]
        cover = Limits(lower=max(reference - drop, 0.0))
    else:
        cover = Limits(lower=float(config["line_ok_min"]))  # type: ignore[arg-type]
    if segment.gap_max is not None:
        gap: Limits | None = Limits(upper=segment.gap_max)
    elif config["use_gap"]:
        gap = Limits(upper=float(config["gap_max"]))  # type: ignore[arg-type]
    else:
        gap = None
    return cover, gap


def measure_line(image: Image, segment: PathSegment, sigma: float, low: int, high: int, cover: float) -> LineResult:
    """라인 하나를 펴서 이진화하고 단면마다 덮임을 본다."""
    strip, matrix = straighten(image, segment, sigma)
    paste = (strip >= low) & (strip <= high)
    covered = paste.mean(axis=0) >= cover  # 단면(열)마다 페이스트 비율
    return LineResult(segment, matrix, paste, covered, longest_run(~covered))


def zone_paste(image: Image, zone: RectROI, low: int, high: int) -> float:
    """금지 영역(회전 사각형) 안 화소 중 도포 밝기 범위인 화소 %. 화소 중심(x+0.5, y+0.5)이 영역 안인 화소만 세고,
    영역을 둘러싼 네모만 잘라 계산한다."""
    h, w = image.shape
    corners = np.array(zone.corners(), np.float64)
    x0, y0 = max(int(np.floor(corners[:, 0].min())), 0), max(int(np.floor(corners[:, 1].min())), 0)
    x1, y1 = min(int(np.ceil(corners[:, 0].max())), w), min(int(np.ceil(corners[:, 1].max())), h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    ys, xs = np.mgrid[y0:y1, x0:x1]
    a = math.radians(zone.angle_deg)
    dx, dy = xs + 0.5 - zone.cx, ys + 0.5 - zone.cy
    u, v = dx * math.cos(a) + dy * math.sin(a), -dx * math.sin(a) + dy * math.cos(a)
    inside = (np.abs(u) < zone.width / 2.0) & (np.abs(v) < zone.height / 2.0)
    total = int(inside.sum())
    if total == 0:
        return 0.0
    crop = image[y0:y1, x0:x1]
    return 100.0 * int(((crop >= low) & (crop <= high) & inside).sum()) / total


def measure_baseline(
    reference: Image,
    path: BeadPath,
    zones: tuple[RectROI, ...],
    sigma: float,
    cover: float,
    margin: int,
    fixed: tuple[int, int] | None = None,
) -> Baseline:
    """기준 사진(양품)에서 페이스트·바닥 밝기를 재고 밝기 범위를 정한 뒤, 그 범위로 라인 덮임 %·금지 영역 %를 잰다.

    라인 박스 안 화소와 박스 둘레(폭의 절반, 최소 RING px) 화소를 합쳐 Otsu로 둘로 나눈다. 박스 안 가운데값이 있는 쪽이
    페이스트, 반대쪽 둘레 화소 가운데값이 바닥. 양품이라 박스 안은 대부분 페이스트라는 가정 (등록할 때 값을 보여 줌).
    """
    inside, outside = line_pixels(reference, path, sigma)
    both = np.concatenate([inside, outside]).reshape(1, -1)
    split, _ = cv2.threshold(both, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    dark_paste = float(np.median(inside)) <= split
    paste_side = inside[inside <= split] if dark_paste else inside[inside > split]
    metal_side = outside[outside > split] if dark_paste else outside[outside <= split]
    if fixed is not None:
        # 12/15 사용자: 페이스트 밝기 범위를 직접 정함 (자동 끔). 페이스트·바닥 밝기는 참고로만 잼
        paste = float(np.median(paste_side)) if paste_side.size else float(np.median(inside))
        metal = float(np.median(metal_side)) if metal_side.size else float(np.median(outside))
        low, high = fixed
        lines = [
            100.0 * float(measure_line(reference, s, sigma, low, high, cover).covered.mean()) for s in path.segments
        ]
        zone_values = [zone_paste(reference, z, low, high) for z in zones]
        return Baseline(paste, metal, low, high, lines, zone_values, brightness_level(reference, path))
    if paste_side.size == 0 or metal_side.size == 0:
        raise DomainError(ErrorCode.INVALID_VALUE, "기준 사진에서 페이스트와 바닥을 밝기로 가를 수 없음")
    paste, metal = float(np.median(paste_side)), float(np.median(metal_side))
    if abs(metal - paste) < MIN_CONTRAST:
        raise DomainError(
            ErrorCode.INVALID_VALUE,
            f"기준 사진 페이스트({paste:.0f})·바닥({metal:.0f}) 밝기 차이가 {MIN_CONTRAST} 밑이라 밝기로 가를 수 없음",
        )
    middle = (paste + metal) / 2.0
    if dark_paste:
        low, high = max(round(paste - margin), 0), min(round(paste + margin), math.floor(middle))
    else:
        low, high = max(round(paste - margin), math.ceil(middle)), min(round(paste + margin), 255)
    lines = [100.0 * float(measure_line(reference, s, sigma, low, high, cover).covered.mean()) for s in path.segments]
    zone_values = [zone_paste(reference, z, low, high) for z in zones]
    return Baseline(paste, metal, low, high, lines, zone_values, brightness_level(reference, path))


def line_pixels(image: Image, path: BeadPath, sigma: float) -> tuple[Image, Image]:
    """모든 라인 박스 안 화소와 박스 둘레(폭의 절반, 최소 RING px) 화소."""
    inner: list[Image] = []
    ring: list[Image] = []
    for segment in path.segments:
        strip, _ = straighten(image, segment, sigma)
        length, width = strip_size(segment)
        pad = max(RING, width // 2)
        around = cv2.warpAffine(
            image,
            strip_matrix(segment, pad),
            (length + 2 * pad, width + 2 * pad),
            flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_REPLICATE,
        )
        keep = np.ones(around.shape, bool)
        keep[pad:-pad, pad:-pad] = False
        inner.append(strip.ravel())
        ring.append(np.asarray(around, np.uint8)[keep])
    return np.concatenate(inner), np.concatenate(ring)


def brightness_level(image: Image, path: BeadPath) -> float:
    """밝기 수준: 라인 박스 안 화소를 밝기 순으로 세운 가운데 절반의 평균. 0이 되지 않게 최소 1.
    라인의 1/4까지 끊기거나 반사가 있어도 양 끝 화소라 빠진다."""
    values = np.sort(line_pixels(image, path, 0.0)[0])
    quarter = values.size // 4
    return max(float(values[quarter : values.size - quarter].mean()), 1.0)


class LineResult:
    """라인 하나의 계산 결과 (그림 그리기용)."""

    def __init__(
        self,
        segment: PathSegment,
        matrix: Matrix,
        paste: npt.NDArray[np.bool_],
        covered: npt.NDArray[np.bool_],
        longest_gap: int,
    ) -> None:
        self.segment = segment
        self.matrix = matrix  # 편 좌표(가로 u, 세로 v) → 영상 좌표
        self.paste = paste  # (폭, 길이) 페이스트 여부
        self.covered = covered  # (길이,) 단면 덮임 여부
        self.longest_gap = longest_gap
        self.sections: list[tuple[int, int, bool]] = []  # (첫 단면, 끝 단면+1, OK)
        self.ok = True
        self.inspect = True  # 판정에 넣는 라인 (12/12 '이 라인 판정'을 끄면 False: 그림에서 회색, 끊김 표시 없음)


def strip_size(segment: PathSegment) -> tuple[int, int]:
    """편 직사각형 크기 (길이, 폭) px. 최소 1."""
    return max(round(segment.length), 1), max(round(segment.width), 1)


def strip_matrix(segment: PathSegment, pad: int = 0) -> Matrix:
    """편 좌표 → 영상 좌표 2×3 변환. 편 좌표 (u, v) 화소 중심 = 띠 시작점에서 길이 방향 u+0.5, 폭 방향 v+0.5 자리
    (pad만큼 둘레를 넓히면 그만큼 앞에서 시작). OpenCV 화소 중심은 정수 좌표라 0.5를 뺀다."""
    length, width = strip_size(segment)
    dx, dy = (segment.x2 - segment.x1) / segment.length, (segment.y2 - segment.y1) / segment.length
    sx, sy = segment.length / length, segment.width / width  # 반올림한 크기에 길이·폭을 고르게 맞춤
    ux, uy = dx * sx, dy * sx  # u 1칸 = 길이 방향
    nx, ny = -dy * sy, dx * sy  # v 1칸 = 폭 방향 (PathSegment.corners와 같은 쪽)
    ox = segment.x1 + (0.5 - pad) * ux + (0.5 - pad) * nx - width / 2.0 * nx - 0.5
    oy = segment.y1 + (0.5 - pad) * uy + (0.5 - pad) * ny - width / 2.0 * ny - 0.5
    return np.array([[ux, nx, ox], [uy, ny, oy]], np.float64)


def straighten(image: Image, segment: PathSegment, sigma: float) -> tuple[Image, Matrix]:
    """라인 박스를 똑바로 편 영상 (폭 × 길이)과 편 좌표 → 영상 좌표 변환. 흐림은 둘레 3σ까지 펴서 흐린 뒤 자른다."""
    length, width = strip_size(segment)
    pad = math.ceil(3 * sigma) if sigma > 0 else 0
    padded = strip_matrix(segment, pad)
    strip = cv2.warpAffine(
        image,
        padded,
        (length + 2 * pad, width + 2 * pad),
        flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if pad:
        strip = cv2.GaussianBlur(strip, (0, 0), sigma)[pad:-pad, pad:-pad]
    return np.asarray(strip, np.uint8), strip_matrix(segment)


def longest_run(flags: npt.NDArray[np.bool_]) -> int:
    """True가 가장 길게 이어진 개수."""
    if not flags.any():
        return 0
    padded = np.concatenate(([False], flags, [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return int((edges[1::2] - edges[0::2]).max())


def runs(flags: npt.NDArray[np.bool_]) -> list[tuple[int, int]]:
    """True가 이어진 구간 (시작, 끝+1) 목록."""
    padded = np.concatenate(([False], flags, [False])).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return [(int(a), int(b)) for a, b in zip(edges[0::2], edges[1::2], strict=True)]


def section_bounds(columns: int, sections: int) -> list[tuple[int, int]]:
    """단면 columns개를 sections구간으로 고르게 나눈 (첫 단면, 끝+1). 0이면 없음, 단면보다 많으면 단면 수만큼."""
    if sections <= 0:
        return []
    n = min(sections, columns)
    cuts = [round(columns * k / n) for k in range(n + 1)]
    return list(zip(cuts[:-1], cuts[1:], strict=True))


def paste_mask(lines: list[LineResult], shape: tuple[int, int]) -> Image:
    """라인 박스 안 페이스트 화소를 영상 좌표로 되돌린 마스크 (0/255)."""
    h, w = shape
    mask = np.zeros((h, w), np.uint8)
    for line in lines:
        back = cv2.warpAffine(
            line.paste.astype(np.uint8) * 255, line.matrix, (w, h), flags=cv2.INTER_NEAREST, borderValue=0
        )
        np.maximum(mask, back, out=mask)
    return mask


def _to_image(matrix: Matrix, u: float, v: float) -> tuple[int, int]:
    x, y = matrix @ np.array([u, v, 1.0])
    return round(float(x)), round(float(y))


def _box(matrix: Matrix, u0: float, u1: float, width: int) -> npt.NDArray[np.int32]:
    """편 좌표 가로 u0~u1, 폭 전체 상자의 영상 좌표 네 꼭짓점 (화소 가장자리 기준)."""
    corners = [(u0 - 0.5, -0.5), (u1 - 0.5, -0.5), (u1 - 0.5, width - 0.5), (u0 - 0.5, width - 0.5)]
    return np.array([_to_image(matrix, u, v) for u, v in corners], np.int32)


def coverage_view(
    image: Image,
    lines: list[LineResult],
    mask: Image,
    judged_only: bool,
    keeps: list[tuple[RectROI, bool]] | None = None,
    ok_lines: bool = False,
) -> Image:
    """확인 그림: 페이스트(하늘색 반투명), 라인 박스(OK 초록·NG 빨강·판정 제외 회색), 덮이지 않은 단면(굵은 빨간 줄),
    NG 구간(빨간 상자), 라인 번호, 금지 영역(OK 주황·NG 두꺼운 빨강). judged_only면 페이스트 칠은 빼고
    NG 라인·NG 금지 영역만 그린다 (12/12·12/14: 운전 화면·NG 저장 그림에서 NG 자리만 보이게).
    ok_lines면 OK 라인도 초록 테두리 (12/14: 운전 화면 '검사 영역' 켜기용 view_area)."""
    view = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if not judged_only:
        tint = view.copy()
        tint[mask > 0] = PASTE_COLOR
        view = cv2.addWeighted(view, 0.6, tint, 0.4, 0)
    for zone, ok in keeps or []:
        if judged_only and ok:  # 12/14 사용자: 운전 화면엔 NG 자리만
            continue
        box = np.round(np.array(zone.corners())).astype(np.int32)
        cv2.polylines(view, [box], True, KEEP_OK_COLOR if ok else NG_COLOR, 2 if ok else 4)
    names = line_names([line.segment for line in lines])
    if judged_only:
        out = np.asarray(view, np.uint8)
        _judged_marks(out, lines, names, ok_lines)
        return out
    for i, line in enumerate(lines, start=1):
        width = line.paste.shape[0]
        color = (OK_COLOR if line.ok else NG_COLOR) if line.inspect else SKIP_COLOR
        cv2.polylines(view, [_box(line.matrix, 0, line.covered.size, width)], True, color, 2 if line.ok else 4)
        for a, b in runs(~line.covered):
            p, q = _to_image(line.matrix, a, width / 2.0), _to_image(line.matrix, b - 1, width / 2.0)
            cv2.line(view, p, q, NG_COLOR, max(4, width // 3))
        for a, b, ok in line.sections:
            if not ok:
                cv2.polylines(view, [_box(line.matrix, a, b, width)], True, NG_COLOR, 3)
        center = _to_image(line.matrix, line.covered.size / 2.0, width / 2.0)
        _tag(view, center, names[i - 1], (0, 0, 0), (255, 255, 255))
    return np.asarray(view, np.uint8)


Color = tuple[int, int, int]
AnyImage = npt.NDArray[np.integer[Any] | np.floating[Any]]


def _tag(view: AnyImage, at: tuple[int, int], text: str, fg: Color, bg: Color) -> None:
    """라인 이름표 (예: 5_3): 글자 크기에 맞춘 둥근 바탕 + 글자, at이 가운데."""
    font, scale, thick = cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2
    (w, h), _ = cv2.getTextSize(text, font, scale, thick)
    cx, cy = at
    pad = 8
    cv2.rectangle(view, (cx - w // 2 - pad, cy - h // 2 - pad), (cx + w // 2 + pad, cy + h // 2 + pad), bg, -1)
    cv2.putText(view, text, (cx - w // 2, cy + h // 2), font, scale, fg, thick)


NG_FILL_ALPHA = 0.45  # 실제 NG 자리 채움 투명도 (밑의 사진이 비쳐 보이게)


def _judged_marks(view: Image, lines: list[LineResult], names: list[str], ok_lines: bool = False) -> None:
    """(ok_lines면 OK 라인 초록 테두리) NG 라인은 빨간 테두리 + 실제로 안 덮인 자리는 반투명 빨강 채움 (12/14 사용자).
    번호는 라인 바깥쪽에 두어 NG 자리를 가리지 않음."""
    fill = view.copy()
    for line in lines:
        if line.ok or not line.inspect:
            continue
        width = line.paste.shape[0]
        for a, b in runs(~line.covered):
            cv2.fillPoly(fill, [_box(line.matrix, a, b, width)], NG_COLOR)
    cv2.addWeighted(fill, NG_FILL_ALPHA, view, 1 - NG_FILL_ALPHA, 0, dst=view)
    for line in lines:  # 12/14 사용자: 운전 화면 '검사 영역' 켜면 OK 라인도 초록 테두리 (번호는 NG만, 가리지 않게)
        if ok_lines and line.ok and line.inspect:
            cv2.polylines(view, [_box(line.matrix, 0, line.covered.size, line.paste.shape[0])], True, OK_COLOR, 2)
    for i, line in enumerate(lines, start=1):
        if line.ok or not line.inspect:
            continue
        width = line.paste.shape[0]
        cv2.polylines(view, [_box(line.matrix, 0, line.covered.size, width)], True, NG_COLOR, 3)
        for a, b, ok in line.sections:
            if not ok:
                cv2.polylines(view, [_box(line.matrix, a, b, width)], True, NG_COLOR, 2)
        _tag(view, _to_image(line.matrix, line.covered.size / 2.0, -30.0), names[i - 1], (255, 255, 255), NG_COLOR)
