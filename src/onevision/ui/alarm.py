"""NG 경고음 (12/15 사용자: 운전 화면 토글, NG면 경고음).

소리 파일은 프로그램에 넣지 않고 처음 울릴 때 결과 폴더 system/ng_alarm.wav 로 만든다 ('삐빅' 3번, 약 1.2초).
소리를 바꾸면 ALARM_FILE 이름도 바꾼다 (예전 파일이 남아 있으면 그대로 쓰므로).
윈도우에서만 울리고 (winsound, 기다리지 않음), 다른 곳에서는 아무것도 안 한다. PLC 회신은 이미 나간 뒤에 부른다.
"""

import math
import struct
import sys
import tempfile
import wave
from pathlib import Path

ALARM_FILE = Path("system") / "ng_alarm_v2.wav"
RATE = 22050


def _beep(freq: float, seconds: float) -> bytes:
    n = int(RATE * seconds)
    out = bytearray()
    for i in range(n):
        fade = min(1.0, i / 120, (n - i) / 120)  # 끝을 부드럽게 ('틱' 소리 없앰)
        out += struct.pack("<h", int(0.8 * 32767 * fade * math.sin(2 * math.pi * freq * i / RATE)))
    return bytes(out)


def make_wav(path: Path) -> None:
    """12/15 사용자 선택: '삐빅' 3번 (1400 Hz 0.07초 ×2, 사이 0.04초, 묶음 사이 0.25초) 약 1.2초."""
    silence = b"\x00\x00"
    frames = bytearray()
    for _ in range(3):
        frames += _beep(1400.0, 0.07) + silence * int(RATE * 0.04) + _beep(1400.0, 0.07) + silence * int(RATE * 0.25)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(frames))


def alarm_path(root: Path | None) -> Path:
    path = (root / ALARM_FILE) if root is not None else Path(tempfile.gettempdir()) / "onevision_ng_alarm.wav"
    if not path.exists():
        make_wav(path)
    return path


def play_ng(root: Path | None) -> bool:
    """경고음 한 번. 울렸으면 True (소리 장치가 없거나 실패해도 검사에는 영향 없음)."""
    if sys.platform != "win32":
        return False
    import winsound

    try:
        winsound.PlaySound(str(alarm_path(root)), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except OSError, RuntimeError:
        return False
    return True
