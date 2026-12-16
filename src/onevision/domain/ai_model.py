"""AI 이상 탐지 모델 (기능명세서 레시피 '패턴·AI 모델' 연결, 개발계획 2장 'AI 실행: ONNX Runtime 추론 어댑터를
기본 후보로, 학습 환경은 운전 프로그램과 분리', 결정 0003).

학습은 ONE VISION 밖 AI 환경에서 정상 사진만으로 한다(PatchCore). 여기에는 검사에 필요한 것만 둔다:
- 어느 자리를 보는지(crop): 영상 정렬 뒤 영상(= 기준 영상 좌표)의 사각형 (x0, y0, x1, y1), 끝 미포함
- 모델 입력 크기(높이·너비): 자른 영상을 이 크기로 줄여 넣는다 (학습 때와 같은 cv2 INTER_AREA)
- 학습 때 확인용 정상 사진 점수 범위와 기준 점수: 화면에서 '정상은 이 범위, 이 사진은 몇 점'을 보이려고
- infer: 줄인 영상(RGB, 0~1 실수, 높이×너비×3) → (이상 점수, 이상 지도 높이×너비). 실행기는 바깥 계층이 넣는다
  (domain은 onnxruntime을 import하지 않음). 같은 모델인지는 model_id(모델 정보 파일 해시)로 본다.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

from onevision.domain.errors import DomainError, ErrorCode

Floats = npt.NDArray[np.float32]
Infer = Callable[[Floats], tuple[float, Floats]]


@dataclass(frozen=True)
class AnomalyModel:
    model_id: str
    input_height: int
    input_width: int
    crop: tuple[int, int, int, int]
    normal_min: float  # 학습 때 확인용 정상 사진 점수 중 가장 낮은 값
    normal_max: float  # 〃 가장 높은 값
    threshold: float  # 기준 점수: 이보다 크면 이상
    infer: Infer = field(compare=False, repr=False)

    def __post_init__(self) -> None:
        if not self.model_id:
            raise DomainError(ErrorCode.INVALID_VALUE, "model_id가 비어 있음")
        if self.input_height < 1 or self.input_width < 1:
            raise DomainError(
                ErrorCode.INVALID_VALUE, f"모델 입력 크기가 잘못됨 ({self.input_height}×{self.input_width})"
            )
        object.__setattr__(self, "crop", tuple(self.crop))
        x0, y0, x1, y1 = self.crop
        if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"모델이 보는 자리가 잘못됨 {self.crop}")
        for name in ("normal_min", "normal_max", "threshold"):
            if not math.isfinite(getattr(self, name)):
                raise DomainError(ErrorCode.INVALID_VALUE, f"{name}={getattr(self, name)} (NaN·무한대 불가)")
        if self.normal_min > self.normal_max:
            raise DomainError(ErrorCode.INVALID_VALUE, f"정상 점수 범위 {self.normal_min} > {self.normal_max}")
        if self.threshold <= 0:
            raise DomainError(ErrorCode.INVALID_VALUE, f"기준 점수는 0보다 커야 함 ({self.threshold})")
