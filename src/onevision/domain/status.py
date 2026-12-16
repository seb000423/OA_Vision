"""실행 상태와 품질 판정 (개발계획 5장, FLOW-001).

실행 상태 = 도구·검사가 끝까지 돌았는지. 품질 판정 = 제품이 기준을 만족하는지. 둘을 섞지 않는다.
예) 물체 0개 검출: 실행 SUCCESS + 판정 NG.  알고리즘 실패: 실행 ERROR + 판정 ERROR.
"""

from enum import StrEnum


class ExecutionStatus(StrEnum):
    SUCCESS = "SUCCESS"
    ERROR = "ERROR"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


class Judgment(StrEnum):
    OK = "OK"
    NG = "NG"
    ERROR = "ERROR"  # 검사 불가: 입력 누락, 실행 실패, 무효 측정값
    NOT_RUN = "NOT_RUN"  # 판정할 항목이 없음 (아무것도 안 했는데 OK로 나가지 않게)
    SKIP = "SKIP"  # 조건 때문에 일부러 건너뜀
