"""오류 계약: 오류 코드와 공통 예외 (개발계획 5장, 18장 13번)."""

from enum import StrEnum


class ErrorCode(StrEnum):
    INPUT_MISSING = "INPUT_MISSING"  # 필요한 입력(영상 등)이 없음
    INVALID_CONFIG = "INVALID_CONFIG"  # 설정값이 잘못됨
    INVALID_VALUE = "INVALID_VALUE"  # 값이 범위 밖이거나 NaN
    UNIT_MISMATCH = "UNIT_MISMATCH"  # 단위·좌표계가 맞지 않음
    ROI_OUT_OF_IMAGE = "ROI_OUT_OF_IMAGE"  # ROI가 영상 밖으로 나감
    DEVICE_ERROR = "DEVICE_ERROR"  # 카메라 등 장치 오류
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"
    NOT_SUPPORTED = "NOT_SUPPORTED"  # 아직 구현하지 않은 기능
    INTERNAL = "INTERNAL"  # 예상하지 못한 내부 오류


class DomainError(ValueError):
    """공통 모델 규칙 위반. 오류 코드를 함께 담는다."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message  # 코드 없는 사유 (다른 사유 안에 넣어 보일 때 [코드]가 겹치지 않게)


class NotSupportedError(DomainError):
    """구현하지 않은 기능은 가짜 성공 대신 이 예외를 낸다."""

    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.NOT_SUPPORTED, message)
