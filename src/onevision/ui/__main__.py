"""ONE VISION 새 프로그램 (OA_Vision_1) 실행: python -m onevision.ui

데이터 폴더(레시피·기준사진·카메라/PLC 설정)는 .env의 ONEVISION_DATA_DIR, 결과(DB·사진·로그)는 ONEVISION_RESULTS_DIR.
켜면: 시작 화면 → 카메라 자동 연결(저장한 카메라) → PLC 자동 연결(plc.json auto_connect) → 운전 화면에서 트리거 대기.
켜면 정지 상태로 시작 (▶ 운전을 눌러야 검사, 12/14 사용자). 바이패스는 켤 때마다 꺼져 있다.
"""

import logging
import platform
import sys
from pathlib import Path

from PySide6.QtCore import QMessageLogContext, QTimer, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

import onevision
from onevision.application.events import EventLog
from onevision.domain.errors import DomainError
from onevision.domain.event import EventKind
from onevision.plugins.builtin import BUILTIN
from onevision.storage.paths import data_dir, operator_name, results_dir
from onevision.storage.runlog import log, log_folder, start_run_log
from onevision.ui import theme
from onevision.ui.display import load_display
from onevision.ui.main_window import MainWindow
from onevision.ui.password import Guard, LoginDialog, PasswordFile
from onevision.ui.runner import Runner
from onevision.ui.screen_fit import apply_fit
from onevision.ui.single_instance import SingleInstance, wake_running
from onevision.ui.splash import SplashScreen
from onevision.ui.widgets import CIRCLED

RESULTS_FILE = "results.sqlite"
QT_LEVELS = {
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}


def qt_message(kind: QtMsgType, context: QMessageLogContext, message: str) -> None:
    level = QT_LEVELS.get(kind)
    if level is not None:
        where = f" ({context.file}:{context.line})" if context.file else ""
        log.log(level, "Qt: %s%s", message, where)
    print(message, file=sys.stderr)


ICON_FILE = Path(__file__).parent / "assets" / "app_icon.ico"
APP_ID = "OneAutomation.OneVision.OA1"  # 작업표시줄이 python 아이콘 대신 이 프로그램 아이콘을 쓰게


def _taskbar_id() -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def main(argv: list[str]) -> int:
    _taskbar_id()
    fit = apply_fit()  # 12/14 사용자: 작은 화면에서 창이 잘리지 않게 전체를 줄여 그림
    app = QApplication(argv)
    app.setWindowIcon(QIcon(str(ICON_FILE)))  # 창 제목·작업표시줄 아이콘
    if wake_running():
        print("ONE VISION이 이미 실행 중: 켜진 창을 앞으로 가져옴", file=sys.stderr)
        return 0
    single = SingleInstance()
    app.setStyleSheet(theme.stylesheet())
    splash = SplashScreen(onevision.__version__)
    splash.start()
    splash.step(10, "폴더 확인")
    try:
        root: Path | None = data_dir()
    except DomainError as e:
        print(f"데이터 폴더 없음: {e}", file=sys.stderr)
        root = None
    try:
        folder = results_dir()
    except DomainError as e:
        print(f"결과 폴더를 쓸 수 없음: {e}", file=sys.stderr)
        folder = None
    theme.apply(load_display(folder).theme)  # 12/14 사용자: DARK(기본) / LIGHT
    app.setStyleSheet(theme.stylesheet())
    run = start_run_log(log_folder(folder))
    qInstallMessageHandler(qt_message)
    log.info(
        "시작: ONE VISION(OA_Vision_1) %s, Python %s, %s, 데이터 폴더 %s, 결과 폴더 %s",
        onevision.__version__,
        platform.python_version(),
        platform.platform(),
        root,
        folder,
    )
    if fit is not None:
        log.info("화면이 작아 전체 화면 크기를 %.2f배로 줄여 표시", fit)
    code = 1
    try:
        events = EventLog(operator_name())
        events.add(EventKind.SYSTEM, "프로그램", "시작", detail=f"ONE VISION {onevision.__version__} (OA_Vision_1)")
        if run.previous_crash:
            reason = run.previous_reason or "마지막 오류 없음 (강제 종료·전원 꺼짐일 수 있음)"
            events.add(EventKind.SYSTEM, "프로그램", "지난 실행 비정상 종료", run.previous_start or "", detail=reason)
        splash.step(30, "레시피·결과 기록 열기")
        runner = Runner(BUILTIN, root, None if folder is None else folder / RESULTS_FILE, events)
        guard = Guard(PasswordFile(folder))
        found = "".join(CIRCLED[n] for n in sorted(runner.programs))
        splash.note(f"검사 설정 {found} 불러옴" if found else "검사 설정 없음")
        splash.step(55, "카메라 연결")
        runner.cameras.connect_saved()
        splash.note("카메라 연결됨" if runner.cameras.info is not None else "카메라 연결 안 됨 (장치 화면에서 확인)")
        splash.step(75, "PLC 연결")
        if runner.plc_auto and root is not None:
            runner.start_plc()
            splash.note("PLC 연결 시작")
        else:
            splash.note("PLC 자동 연결 꺼짐")
        runner.set_stopped(True)  # 12/14 사용자: 켜면 정지 상태. ▶ 운전을 눌러야 검사 (그 전 트리거는 3 응답)
        splash.step(90, "화면 만들기")
        window = MainWindow(runner, guard)
        window.resize(1600, 900)
        single.window = window

        def swap_theme(mode: str) -> None:
            """12/14 사용자: 테마를 누르면 바로 바뀌게. 검사·PLC는 runner에 있으므로 창만 새로 만든다."""
            nonlocal window
            old = window
            theme.apply(mode)
            app.setStyleSheet(theme.stylesheet())
            new = MainWindow(runner, guard)
            new.theme_change.connect(swap_theme)
            new.setGeometry(old.normalGeometry())
            new.go(4)  # 테마는 시스템 설정 화면에서 바꿈
            if old.isMaximized():
                new.showMaximized()
            else:
                new.show()
            single.window = window = new
            old.dispose()

        window.theme_change.connect(swap_theme)
        splash.step(100, "준비 완료")
        splash.finish(window)
        window.showMaximized()
        # 켤 때 로그인 (검사·PLC 회신은 이 창이 떠 있어도 계속 돈다)
        QTimer.singleShot(300, lambda: LoginDialog(guard, window).exec())
        watchdog = run.watchdog()
        heartbeat = QTimer()
        heartbeat.timeout.connect(watchdog.beat)
        heartbeat.start(1000)
        watchdog.start()
        try:
            code = app.exec()
        finally:
            heartbeat.stop()
            watchdog.stop()
    except BaseException:
        log.critical("시작·실행 중 오류로 종료", exc_info=True)
        raise
    finally:
        qInstallMessageHandler(None)
    run.close(code)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
