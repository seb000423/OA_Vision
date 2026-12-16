# ONE VISION 실행 파일 (PyInstaller 폴더 방식, 결정 0001). 만들기: pyinstaller packaging/onevision.spec --noconfirm
# 결과: dist/ONE_VISION/ONE_VISION.exe. 카메라 SDK는 넣지 않고 PC에 설치된 것을 씀 (결정 0001).
from pathlib import Path

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src" / "onevision"

a = Analysis(
    [str(ROOT / "packaging" / "onevision_app.py")],
    pathex=[str(ROOT / "src")],
    datas=[
        (str(SRC / "ui" / "assets"), "onevision/ui/assets"),
        (str(SRC / "storage" / "migrations"), "onevision/storage/migrations"),
    ],
    hiddenimports=[],
    excludes=["torch", "anomalib", "onnxruntime", "matplotlib", "tkinter", "pytest", "mypy"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ONE_VISION",
    console=False,
    icon=str(SRC / "ui" / "assets" / "app_icon.ico"),  # 12/14 사용자: 회사 로고 + 비전 프로그램 아이콘
)
coll = COLLECT(exe, a.binaries, a.datas, name="ONE_VISION")
