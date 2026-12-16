"""도구 명세: 도구가 무엇을 받고 내는지, 어떤 설정을 갖는지 (개발계획 5장·6장, TOOL-001 명세 부분).

명세는 화면과 따로 있다. 속성 편집기는 나중에 이 명세를 보고 만든다.
설정은 실행 전에 validate로 확인한다: 모르는 키·형식·범위·NaN은 INVALID_CONFIG로 거절하고, 빠진 키는 기본값으로 채운다.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from onevision.domain.errors import DomainError, ErrorCode
from onevision.domain.geometry import Unit


class PortType(StrEnum):
    IMAGE = "Image"  # 흑백·컬러 영상
    MASK = "Mask"  # 이진 영상 (0 또는 255)
    REGION = "Region"  # ROI
    PATH = "Path"  # 도포 경로 (띠 목록)
    OBJECT_LIST = "ObjectList"  # 블롭 목록 등
    MODEL = "Model"  # AI 모델 (레시피 기준 데이터)
    CALIBRATION = "Calibration"  # 픽셀/mm 보정 (레시피와 따로 버전, 11/19)


class ToolCategory(StrEnum):
    """기본 도구 분류 10개 (개발계획 2장). 편집기 도구 상자가 이 순서로 묶어 보인다."""

    ACQUISITION = "영상 취득"
    PREPROCESS = "전처리"
    LOCATE = "위치 찾기"
    REGION = "영역 설정"
    INSPECT = "검사·측정"
    CODE = "코드·문자"
    CALIBRATION = "좌표·보정"
    GUIDANCE = "로봇 가이던스"
    LOGIC = "판정·연산"
    OUTPUT = "결과 출력"


@dataclass(frozen=True)
class PortSpec:
    key: str
    port_type: PortType
    label: str  # 한국어 표시명
    # 확인용 그림의 색 뜻 ((색 #rrggbb, 뜻), ...). 편집기가 이 영상을 보일 때 영상 아래에 다 보인다 (11/4)
    legend: tuple[tuple[str, str], ...] = ()
    # 레시피 기준 데이터(자원)만 받는 입력: 기준 영상·경로·ROI. 앞 단계 결과·검사 영상에는 잇지 않는다
    # (11/9: 기준 사진이 없는 레시피에 도포·영상 정렬을 넣자 '기준 영상'이 앞 단계 결과에 자동으로 이어졌음)
    resource_only: bool = False
    # 연결하지 않아도 되는 입력 (예: 패턴 찾기 검색 영역, 없으면 영상 전체). 연결 안 하면 도구는 이 키를 받지 않는다
    optional: bool = False
    # ROI 입력이 어느 영상 입력 위 좌표인지 (빈칸 = 검사 영상). 예: 패턴 찾기 학습 영역은 기준 영상 위 →
    # 편집기는 이 ROI를 기준 영상 위에서 고치게 한다 (11/10: 학습 영역이 지금 사진 위 엉뚱한 자리에 그려졌음)
    drawn_on: str = ""


ParamValue = int | float | bool

# 판정 기준 칸 (기능명세서 6장 항목 정의 '상하한·목표±공차', 11/18): 판정 기준(0 상하한 / 1 목표 ± 공차),
# 목표값, 공차. 이 칸을 쓰는 도구는 ToolSpec.target_items에 이 기준으로 판정하는 측정 항목을 적는다
# (검증 탭 '기준 채우기'가 정상 사진 측정값으로 이 칸을 채움)
JUDGE_MODE, TARGET, TOLERANCE = "judge_mode", "target", "tolerance"
RANGE, TARGET_TOLERANCE = 0, 1

# 네 꼭짓점 설정 키: 왼쪽 위 → 오른쪽 위 → 오른쪽 아래 → 왼쪽 아래 순서 (x, y)
CORNER_KEYS = ("x1", "y1", "x2", "y2", "x3", "y3", "x4", "y4")


@dataclass(frozen=True)
class ParamSpec:
    key: str  # 영문 키 (레시피에 저장되는 이름)
    label: str  # 한국어 표시명
    kind: type[int] | type[float] | type[bool]
    default: ParamValue
    minimum: float | None = None
    maximum: float | None = None
    unit: Unit = Unit.UNITLESS
    help: str = ""
    # 홀수만 (커널 크기 등): 화면 칸이 2씩 움직이고 짝수는 다음 홀수로 맞춘다.
    # 레시피 읽기는 막지 않는다 (예전 짝수 값도 열리고, 실행할 때 도구가 사유를 알림)
    odd: bool = False
    # 화면 ▲▼ 한 번에 움직이는 값 (실수만). 없으면 값 자릿수에 맞춰 움직임. 다른 비전 프로그램 권장 단위를 따름
    step: float | None = None
    # 화면 묶음 이름 (칸이 많은 도구, 11/16 피드백). 처음엔 접혀 있고 제목을 눌러 편다. 없으면 안 묶음
    group: str = ""
    # 목록에서 고르는 칸 (예: 극성 무관 / 어두운 → 밝은 / 밝은 → 어두운, 11/18 캘리퍼). 정수만.
    # 레시피에는 고른 번호(0부터)를 저장하고, 화면은 이 이름을 목록으로 보인다. 범위는 0 ~ 개수-1로 정해진다
    choices: tuple[str, ...] = ()
    # 스위치(켬/끔 칸)에 따라 화면에서 숨기는 칸 (12/10: 꺼진 판정의 기준 칸이 그대로 보여 쓰이는 값인 줄 앎).
    # shown_when_on = 이 키의 스위치가 켜져 있을 때만 보임, shown_when_off = 꺼져 있을 때만 보임.
    # 숨겨도 값은 레시피에 그대로 남고 판정은 바뀌지 않는다 (화면만)
    shown_when_on: str = ""
    shown_when_off: str = ""

    def __post_init__(self) -> None:
        if self.choices:
            if self.kind is not int or len(self.choices) < 2:
                raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.key}: 고르는 칸은 정수이고 2개 이상이어야 함")
            object.__setattr__(self, "minimum", 0)
            object.__setattr__(self, "maximum", len(self.choices) - 1)
        self.check(self.default)

    def choice_text(self, value: object) -> str | None:
        """고르는 칸이면 번호에 맞는 이름, 아니면 None."""
        if self.choices and isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(self.choices):
            return self.choices[value]
        return None

    def check(self, value: object) -> ParamValue:
        """형식·범위를 확인하고 정해진 형식으로 바꾼 값을 돌려준다 (float 파라미터에 int를 넣으면 float로)."""
        # bool은 int의 하위 형식이라 따로 막는다 (True를 개수 1로 받지 않게)
        if self.kind is bool:
            if not isinstance(value, bool):
                raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.key}: 참/거짓이어야 함 ({value!r})")
            return value
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or (self.kind is int and isinstance(value, float))
        ):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.key}: {self.kind.__name__}이어야 함 ({value!r})")
        number: int | float = self.kind(value)
        if not math.isfinite(number):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.key}={number} (NaN·무한대 불가)")
        if (self.minimum is not None and number < self.minimum) or (self.maximum is not None and number > self.maximum):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.key}={number}: 범위 {self.minimum}~{self.maximum} 밖")
        return number


NG_AT_OR_ABOVE, NG_ABOVE, NG_BELOW = ">=", ">", "<"  # 값이 기준 이상이면 / 넘으면 / 밑이면 NG


@dataclass(frozen=True)
class TuneItem:
    """검증 탭 '기준 맞추기' (11/26, 키엔스 IV 자동 튜닝처럼): 이 측정 항목 값으로 이 설정 칸의 기준을 추천한다.

    측정 값은 기준 칸과 상관없이 늘 나와야 한다 (예: '가장 큰 덩어리 크기'는 최소 면적보다 작은 것까지 봄).
    그래야 기준을 바꿔도 값이 그대로라 양품·불량 값 사이 가운데를 미리 계산할 수 있다."""

    item: str  # 측정 항목 ID. 끝이 '_'이면 그 이름으로 시작하는 항목(띠마다 등) 중 가장 나쁜 값
    param: str  # 기준 설정 키
    ng_when: str  # NG_AT_OR_ABOVE / NG_ABOVE / NG_BELOW
    switch: str = ""  # 이 판정을 켜는 설정 키 (없으면 늘 판정)
    label: str = ""  # 표시 이름 (없으면 측정 항목 이름)
    # 이 기준 칸으로 판정이 바뀌는 측정 항목 ID (item과 다를 때만). 예: 값은 '가장 큰 구멍 크기'(hole_largest),
    # NG가 붙는 것은 '구멍 개수'(holes). 과검 비고에서 걸린 항목 옆에 풀 방법을 붙이는 데 씀 (11/27)
    judged: str = ""


@dataclass(frozen=True)
class ToolSpec:
    tool_type_id: str  # 도구 종류 ID (예: "blob")
    display_name: str  # 한국어 표시명
    category: ToolCategory  # 도구 상자 분류
    api_version: str  # 도구 계약(입출력 뜻) 버전
    config_version: str  # 설정 형식 버전. 파라미터 뜻이 바뀌면 올린다
    inputs: tuple[PortSpec, ...]
    outputs: tuple[PortSpec, ...]
    params: tuple[ParamSpec, ...] = ()
    # 결과 영상의 좌표가 입력과 다름 (자르기·크기 변경·회전). 편집기는 이 결과와 뒤 단계 영상에 ROI(원본 좌표)를
    # 겹쳐 그리지 않는다 (11/10: 자르기 결과 위에 ROI가 엉뚱한 자리에 그려졌음)
    moves_pixels: bool = False
    # 설정 CORNER_KEYS(네 꼭짓점 x·y)를 편집기에서 사진 위 클릭으로 찍는 도구 (원근 변환, 11/10)
    picks_corners: bool = False
    # 판정 기준 칸(JUDGE_MODE·TARGET·TOLERANCE)으로 판정하는 측정 항목 ID (예: 캘리퍼 width·position)
    target_items: tuple[str, ...] = ()
    # 검증 탭 '기준 맞추기'(11/26): 측정 항목 값과 그 항목을 판정하는 설정 칸의 짝
    tune_items: tuple[TuneItem, ...] = ()

    def __post_init__(self) -> None:
        keys = [p.key for p in self.params]
        if len(keys) != len(set(keys)):
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.tool_type_id}: 파라미터 키 중복 {keys}")

    def validate(self, config: Mapping[str, object]) -> dict[str, ParamValue]:
        unknown = set(config) - {p.key for p in self.params}
        if unknown:
            raise DomainError(ErrorCode.INVALID_CONFIG, f"{self.tool_type_id}: 모르는 설정 {sorted(unknown)}")
        return {p.key: p.check(config[p.key]) if p.key in config else p.default for p in self.params}
