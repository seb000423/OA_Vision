"""운영 이벤트 한 건 (OPS-006 '사용자 조작·설정 변경·통신·시스템 로그', 개발계획 11장 '감사 기록').

검사 결과와 따로 남는다. 저장은 결과 DB의 event 표 (0004).
before·after: 바뀐 칸만 {이름: 값}. 바뀐 값이 없는 일(연결·시작 등)은 둘 다 비운다.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class EventKind(StrEnum):
    SYSTEM = "SYSTEM"  # 프로그램 시작·종료·비정상 종료
    OPERATION = "OPERATION"  # 사용자 조작 (운전 적용, 자동 운전 시작·정지, 프로그램 만들기·삭제 …)
    SETTING = "SETTING"  # 설정 변경 (이전 값 → 바뀐 값)
    COMM = "COMM"  # 장치 연결·끊김
    ALARM = "ALARM"  # 사용자에게 알린 오류

    @property
    def text(self) -> str:
        return KIND_TEXT[self]


KIND_TEXT = {
    EventKind.SYSTEM: "시스템",
    EventKind.OPERATION: "조작",
    EventKind.SETTING: "설정",
    EventKind.COMM: "통신",
    EventKind.ALARM: "알람",
}


@dataclass(frozen=True)
class Event:
    at: datetime  # 시간대가 있어야 함 (기록은 UTC)
    kind: EventKind
    source: str  # 어디서: 프로그램·운전·검사 프로그램·검사 편집기·카메라·PLC
    action: str  # 무엇을
    target: str = ""  # 대상 (레시피, 장치 주소 …)
    before: Mapping[str, str] = field(default_factory=dict)
    after: Mapping[str, str] = field(default_factory=dict)
    detail: str = ""  # 이유·오류 글
    operator: str = ""

    def line(self) -> str:
        """진단 기록 파일에 같이 남길 한 줄."""
        parts = [f"[{self.kind.text}] {self.source} {self.action}"]
        if self.target:
            parts.append(f"대상 {self.target}")
        if self.before or self.after:
            parts.append(f"{dict(self.before)} → {dict(self.after)}")
        if self.detail:
            parts.append(self.detail)
        return " · ".join(parts)
