"""빌드한 실행 파일(dist/ONE_VISION)을 시험판 폴더에 넣는다 (build_test_exe.bat 마지막 단계).

OA_Vision_1/
  코드/            ← 이 코드
  시험판/
    ONE_VISION/    ← 여기에 dist/ONE_VISION을 복사 (.env는 데이터 ..\\01_데이터, 결과 ..\\02_결과)
    01_데이터/      recipes · references · calibrations · devices · 기준사진 (미리 넣어 둠)
    02_결과/        결과 DB·사진·실행 기록 (처음엔 비어 있음)
"""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT.parent / "시험판"


def main() -> int:
    dist = ROOT / "dist" / "ONE_VISION"
    if not (dist / "ONE_VISION.exe").is_file():
        print(f"실행 파일이 없음: {dist}")
        return 1
    if not (OUT / "01_데이터").is_dir():
        print(f"데이터 폴더가 없음: {OUT / '01_데이터'}")
        return 1
    app = OUT / "ONE_VISION"
    if app.exists():
        shutil.rmtree(app)
    shutil.copytree(dist, app)
    (app / ".env").write_text("ONEVISION_DATA_DIR=..\\01_데이터\nONEVISION_RESULTS_DIR=..\\02_결과\n", encoding="utf-8")
    (OUT / "02_결과").mkdir(exist_ok=True)
    print(f"완료: {app / 'ONE_VISION.exe'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
