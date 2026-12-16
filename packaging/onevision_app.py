"""실행 파일(PyInstaller) 시작점: python -m onevision.ui 와 같다."""

import sys

from onevision.ui.__main__ import main

if __name__ == "__main__":
    sys.exit(main(sys.argv))
