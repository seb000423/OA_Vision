"""작업자에게 보이는 오류 코드 (12/1 사용자 결정: 'E + 숫자 3자리', 큰 분류 한 자리 + 순번 두 자리).

E1xx 카메라 · E2xx PLC(연결·응답) · E3xx 검사를 못 함(NG는 오류가 아님) · E4xx 저장(DB·영상·디스크) ·
E5xx 설정(폴더·검사 설정·보정) · E9xx 그 밖.

- 화면 알람·이벤트 기록에는 'E302 …'처럼 글 앞에 붙는다 (DB 표는 그대로, action 글에 들어감).
- PLC에는 숫자만 보낸다 (E302 → 302). 오류 코드 주소를 정했을 때만 (PLC 탭, 비우면 안 씀).
- 내부 ErrorCode(INPUT_MISSING 등 약 10개)는 프로그램 안의 이유 구분이고, 이 코드는 현장에서 찾아볼 번호다.
  검사를 못 했을 때는 실패한 단계의 ErrorCode로 E3xx를 고른다 (from_error).
표는 docs/error_codes.md (이 파일과 같게 고친다, tests/unit/test_alarm_code.py가 맞는지 봄).
"""

import math
from enum import Enum

from onevision.domain.errors import ErrorCode
from onevision.domain.result import InspectionResult
from onevision.domain.status import ExecutionStatus, Judgment


class AlarmCode(Enum):
    """값 = (번호, 이름, 조치). 번호는 바꾸지 않는다 (현장 표·PLC가 번호로 앎). 없앤 번호는 다시 쓰지 않는다."""

    CAMERA_CONNECT = (101, "카메라 연결 실패", "USB·전원 확인, MVS 프로그램이 카메라를 잡고 있으면 닫기")
    CAMERA_LOST = (102, "카메라 끊김", "케이블 확인. 자동으로 다시 연결함")
    CAMERA_GRAB = (103, "영상 받기 실패", "카메라 연결·트리거 설정 확인 후 다시 찍기")
    CAMERA_SETTING = (104, "카메라 설정 적용 실패", "장치 및 통신 → 카메라에서 노출 등 값을 다시 넣기")
    PLC_CONNECT = (201, "PLC 연결 실패", "PLC 전원·랜선·IP·포트 확인")
    PLC_LOST = (202, "PLC 통신 끊김", "랜선 확인. 2초마다 자동으로 다시 연결함")
    PLC_SETTING = (203, "PLC 설정 오류", "장치 및 통신 → PLC에서 주소·코드 값 확인")
    CANNOT_INSPECT = (301, "검사할 수 없음 (검사 설정·입력 없음)", "운전 화면에서 검사 설정과 카메라(또는 사진)를 열기")
    NO_IMAGE = (302, "영상 없음", "카메라·사진 파일 확인 후 다시 찍기")
    TIMEOUT = (303, "검사 시간 초과", "다시 찍기. 계속되면 검사 설정의 단계 수·영상 크기 확인")
    LOCATE_FAILED = (304, "위치 찾기 실패 (다시 찍기)", "부품 자리·조명 확인 후 다시 찍기 (세팅 안내 참고)")
    BAD_VALUE = (305, "측정값 이상", "다시 찍기. 계속되면 검사 설정 확인")
    WRONG_FACE = (306, "다른 면 검사", "부품 면과 프로그램 번호가 맞는지 확인")
    STOPPED = (310, "비전 정지 중 (검사 안 함)", "운전 화면 상태 배지 → REAL로 운전 재개")
    RUN_FAILED = (309, "검사 실행 실패", "진단 기록을 보고 담당자에게 알림")
    RESULT_DB = (401, "결과 기록 실패", "결과 폴더(ONEVISION_RESULTS_DIR)·디스크 확인")
    IMAGE_SAVE = (402, "영상 저장 실패", "저장 폴더·디스크 확인. 검사는 계속됨")
    DISK_FULL = (403, "저장 공간 부족", "시스템 → 저장에서 오래된 영상 정리")
    CLEANUP = (404, "영상·이력 정리 실패", "파일이 열려 있지 않은지 확인 후 시스템 → 저장에서 다시 정리")
    BACKUP = (405, "백업·복원 실패", "백업 폴더·디스크 확인")
    FOLDER = (501, "데이터·결과 폴더 없음", ".env의 ONEVISION_DATA_DIR·ONEVISION_RESULTS_DIR 확인")
    RECIPE = (502, "검사 설정 오류", "검사 설정 파일을 다시 열거나 검사 편집기에서 확인")
    CALIBRATION = (503, "보정 오류", "검사 편집기에서 보정을 다시 하기")
    SETTINGS_FILE = (504, "설정 파일 읽기·쓰기 실패", "설정 폴더 권한·디스크 확인 (기본값으로 동작)")
    USER_FILE = (505, "사용자 파일 읽기 실패", "관리자가 시스템 → 사용자에서 확인 (작업자 권한으로 잠금)")
    INTERNAL = (901, "내부 오류", "진단 기록을 담당자에게 보내기")

    @property
    def number(self) -> int:
        """PLC로 보내는 숫자 (E302 → 302)."""
        return int(self.value[0])

    @property
    def label(self) -> str:
        return f"E{self.number}"

    @property
    def title(self) -> str:
        return str(self.value[1])

    @property
    def remedy(self) -> str:
        return str(self.value[2])

    @property
    def group(self) -> int:
        """큰 분류 (1 카메라 · 2 PLC · 3 검사 · 4 저장 · 5 설정 · 9 그 밖)."""
        return self.number // 100

    def tag(self, text: str) -> str:
        """'E302 사진 읽기 실패'처럼 글 앞에 코드."""
        return f"{self.label} {text}"


GROUPS = {1: "카메라", 2: "PLC", 3: "검사 못 함", 4: "저장", 5: "설정", 9: "그 밖"}

# 검사를 못 했을 때 실패한 단계의 내부 오류 → 작업자 코드
_FROM_ERROR = {
    ErrorCode.INPUT_MISSING: AlarmCode.NO_IMAGE,
    ErrorCode.TIMEOUT: AlarmCode.TIMEOUT,
    ErrorCode.ROI_OUT_OF_IMAGE: AlarmCode.LOCATE_FAILED,
    ErrorCode.INVALID_VALUE: AlarmCode.BAD_VALUE,
    ErrorCode.DEVICE_ERROR: AlarmCode.CAMERA_GRAB,
    ErrorCode.INVALID_CONFIG: AlarmCode.RECIPE,
    ErrorCode.NOT_SUPPORTED: AlarmCode.RECIPE,
    ErrorCode.UNIT_MISMATCH: AlarmCode.CALIBRATION,
    ErrorCode.CANCELLED: AlarmCode.RUN_FAILED,
    ErrorCode.INTERNAL: AlarmCode.INTERNAL,
}


def from_error(code: ErrorCode | None) -> AlarmCode:
    """검사 단계 실패의 내부 오류 → E3xx 등. 모르면 검사 실행 실패(E309)."""
    if code is None:
        return AlarmCode.RUN_FAILED
    return _FROM_ERROR.get(code, AlarmCode.RUN_FAILED)


def by_number(number: int) -> AlarmCode | None:
    """PLC에서 읽은 숫자 등 → 코드 (없으면 None)."""
    return next((c for c in AlarmCode if c.number == number), None)


def alarm_of(result: InspectionResult) -> AlarmCode | None:
    """검사 한 건의 오류 코드. OK·NG(검사는 됨)면 None (NG는 오류가 아님).
    처음 실패한 단계의 내부 오류로 고르고, 단계는 됐는데 값을 믿을 수 없으면(정렬 크기 범위 밖 등) 위치 찾기 실패,
    값이 NaN이면 측정값 이상."""
    if result.judgment not in (Judgment.ERROR, Judgment.NOT_RUN):
        return None
    for tool in result.tool_results:
        if tool.status is not ExecutionStatus.SUCCESS:
            return from_error(tool.error_code)
    for tool in result.tool_results:
        for m in tool.measurements:
            if m.judge() is Judgment.ERROR:
                return AlarmCode.BAD_VALUE if not math.isfinite(m.value) else AlarmCode.LOCATE_FAILED
    return AlarmCode.RUN_FAILED
