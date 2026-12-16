"""검사 한 번의 실행 정보 (개발계획 5장 ExecutionContext, 4장 취소와 타임아웃)."""

import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from onevision.domain.errors import DomainError, ErrorCode


class CancelToken:
    """취소 신호. 화면·통신 쪽에서 cancel()하고, 엔진은 도구 사이에서 cancelled를 확인한다."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True)
class ExecutionContext:
    inspection_id: str  # 검사 한 번의 고유 ID (결과·영상·로그를 잇는 열쇠)
    request_id: str  # 검사 요청 ID (PLC 요청 등). 이전 요청의 결과가 섞이지 않게 대조
    station_id: str
    recipe_version: str
    calibration_versions: Mapping[str, str] = field(default_factory=dict)  # 좌표계 ID → 보정 버전
    deadline_ns: int | None = None  # time.monotonic_ns 기준 마감. None = 제한 없음
    cancel_token: CancelToken = field(default_factory=CancelToken)

    def __post_init__(self) -> None:
        for name in ("inspection_id", "request_id", "station_id", "recipe_version"):
            if not getattr(self, name):
                raise DomainError(ErrorCode.INVALID_VALUE, f"{name}가 비어 있음")
        # 바깥에서 dict를 고쳐도 실행 중 버전이 바뀌지 않게 복사본을 읽기 전용으로 둔다
        object.__setattr__(self, "calibration_versions", MappingProxyType(dict(self.calibration_versions)))

    def expired(self, now_ns: int | None = None) -> bool:
        if self.deadline_ns is None:
            return False
        return (time.monotonic_ns() if now_ns is None else now_ns) >= self.deadline_ns
