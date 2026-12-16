"""작은 화면 자동 맞춤 (12/14 사용자: 다른 PC에서 창이 잘림 → 스케일 자동 조정).

화면은 최소 약 1544×820(논리 px, 윈도우 글꼴로는 1610 정도)이 필요하다. 작업 영역(작업표시줄 뺀 화면)이 이보다 작으면
QApplication을 만들기 전에 QT_SCALE_FACTOR를 줄여 전체 화면을 그 비율로 작게 그린다.
윈도우 배율(125%·150%)은 Qt가 따로 반영하므로 여기서는 배율을 뺀 논리 크기로 계산한다.
QT_SCALE_FACTOR를 이미 정해 두었으면(직접 조정) 건드리지 않는다.
"""

import os
import sys

# 12/14: 다른 PC(1280 폭)에서 0.80배로 줄였는데도 윈도우 글꼴로 최소 폭이 1610이라 창이 넘침 → 여유를 둠
DESIGN_W = 1700
DESIGN_H = 900
LOWEST = 0.6


def work_area() -> tuple[float, float] | None:
    """주 화면 작업 영역의 논리 크기 (윈도우만). 알 수 없으면 None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    rect = wintypes.RECT()
    if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
        return None
    try:
        dpi = int(user32.GetDpiForSystem())  # DPI를 모르는 상태면 96 (그때는 rect도 이미 논리 크기)
    except AttributeError:
        dpi = 96
    scale = max(dpi, 96) / 96
    return (rect.right - rect.left) / scale, (rect.bottom - rect.top) / scale


def factor_for(width: float, height: float) -> float | None:
    f = min(width / DESIGN_W, height / DESIGN_H)
    if f >= 1:
        return None
    return max(LOWEST, int(f * 20) / 20)  # 0.05 단위로 내림 (글자 흐림 줄이기)


def apply_fit() -> float | None:
    """필요하면 QT_SCALE_FACTOR를 정하고 그 값을 돌려준다 (QApplication 만들기 전에 불러야 함)."""
    if os.environ.get("QT_SCALE_FACTOR"):
        return None
    area = work_area()
    if area is None:
        return None
    f = factor_for(*area)
    if f is not None:
        os.environ["QT_SCALE_FACTOR"] = f"{f:.2f}"
    return f
