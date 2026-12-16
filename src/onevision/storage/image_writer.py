"""검사 영상 파일 쓰기 일꾼 (개발계획: 제한된 대기열로 이미지 저장, 임시 파일 → 이름 바꾸기).

- 검사 스레드(메인)는 submit으로 넣기만 하고, 따로 도는 스레드 하나가 순서대로 쓴다. 대기열이 차면 넣지 않고 False.
- 파일은 `이름.tmp`에 다 쓴 뒤 진짜 이름으로 바꾼다 (쓰다 꺼져도 반쯤 쓴 사진이 진짜 이름으로 남지 않음).
- 같은 이름 파일이 이미 있으면 덮어쓰지 않고 실패로 알린다.
- PNG(원본, 무손실) · JPG(결과 그림, 품질 90). 한글 경로도 되게 imencode + 파일 쓰기.
- 판정 이유 글(.txt, UTF-8)도 같은 일꾼이 쓴다 (11/30). 검사 스레드는 글을 넘기기만 해 사이클 시간에 영향 없음.
- 실패(디스크 가득·권한 등)는 모아 두었다가 메인 스레드가 failures()로 가져가 알람으로 남긴다.
"""

from __future__ import annotations

import os
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt

LIMIT = 8  # 검사 8번 분 (원본 2448×2048 컬러 약 15MB → 최대 약 120MB + 결과 그림)
JPG_QUALITY = 90


TEXT_ENCODING = "utf-8-sig"  # 판정 이유 글: 메모장·엑셀에서 한글이 안 깨지게 BOM 붙임


@dataclass(frozen=True)
class ImageJob:
    items: tuple[tuple[Path, npt.NDArray[np.uint8]], ...]  # (저장할 파일, 영상)
    texts: tuple[tuple[Path, str], ...] = ()  # (저장할 파일, 글) — 판정 이유 (11/30)


def _write_bytes(path: Path, data: bytes) -> None:
    if path.exists():  # 카운터 파일을 지웠거나 형식에 카운터·시각이 없어 이름이 겹침 → 예전 파일을 지키고 실패로 알림
        raise FileExistsError(f"같은 이름 파일이 있어 덮어쓰지 않음: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, path)


def write_image(path: Path, image: npt.NDArray[np.uint8]) -> None:
    suffix = path.suffix.lower()
    params = [cv2.IMWRITE_JPEG_QUALITY, JPG_QUALITY] if suffix in (".jpg", ".jpeg") else []
    ok, buffer = cv2.imencode(suffix, image, params)
    if not ok:
        raise OSError(f"{suffix} 변환 실패 {image.shape}")
    _write_bytes(path, buffer.tobytes())


def write_text(path: Path, text: str) -> None:
    _write_bytes(path, text.encode(TEXT_ENCODING))


class ImageWriter:
    def __init__(self, limit: int = LIMIT) -> None:
        self._queue: queue.Queue[ImageJob | None] = queue.Queue(maxsize=limit)
        self._lock = threading.Lock()
        self._failures: list[str] = []
        self.written = 0
        self._thread = threading.Thread(target=self._run, name="영상 저장", daemon=True)
        self._thread.start()

    def submit(self, job: ImageJob) -> bool:
        try:
            self._queue.put_nowait(job)
        except queue.Full:
            return False
        return True

    def _run(self) -> None:
        while (job := self._queue.get()) is not None:
            writes: list[tuple[Path, Callable[[], None]]] = [(p, partial(write_image, p, i)) for p, i in job.items]
            writes += [(p, partial(write_text, p, t)) for p, t in job.texts]
            for path, write in writes:
                try:
                    write()
                except OSError as e:
                    with self._lock:
                        self._failures.append(f"{path.name}: {e}")
                else:
                    with self._lock:
                        self.written += 1
            self._queue.task_done()
        self._queue.task_done()

    def failures(self) -> list[str]:
        with self._lock:
            out, self._failures = self._failures, []
        return out

    def wait(self) -> None:
        """넣은 것을 다 쓸 때까지 (시험·종료용)."""
        self._queue.join()

    def close(self, timeout: float = 5.0) -> None:
        """남은 것을 다 쓰고 일꾼을 끝낸다 (창을 닫을 때). 두 번 불러도 됨."""
        if self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout)
