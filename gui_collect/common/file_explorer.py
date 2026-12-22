import logging
import platform
import shutil
import subprocess
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_SYSTEM = platform.system()


def open_folder(path) -> None:
    path = Path(path)
    try:
        if _SYSTEM == "Windows":
            subprocess.run(["explorer", str(path)])
        elif _SYSTEM == "Darwin":
            _launch(["open", str(path)])
        else:
            _launch(["xdg-open", str(path)])
    except Exception:
        logger.exception("Failed to open folder: <PATH>%s</PATH>", path)


def _launch(command: list[str]) -> None:
    """
    Start a program without waiting for it: a file manager may run until its window is closed.
    """
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    threading.Thread(target=_report_exit, args=(process,), daemon=True).start()


def _report_exit(process: subprocess.Popen) -> None:
    # Waiting reaps the child, which would otherwise stay a zombie.
    exit_code = process.wait()
    if exit_code != 0:
        logger.error("%s exited with code %d", process.args[0], exit_code)


_LINUX_SELECT_COMMANDS = {
    "nautilus"  : ["--select"],
    "dolphin"   : ["--select"],
    "nemo"      : [],
    "pcmanfm-qt": ["--select"],
}


def reveal_file(path) -> None:
    path = Path(path)
    try:
        if _SYSTEM == "Windows":
            subprocess.run(["explorer", "/select,", str(path)])
        elif _SYSTEM == "Darwin":
            _launch(["open", "-R", str(path)])
        else:
            _reveal_file_linux(path)
    except Exception:
        logger.exception("Failed to reveal file: <PATH>%s</PATH>", path)


def _reveal_file_linux(path: Path) -> None:
    for exe_name, extra_args in _LINUX_SELECT_COMMANDS.items():
        exe = shutil.which(exe_name)
        if exe:
            _launch([exe, *extra_args, str(path)])
            return

    xdg_open = shutil.which("xdg-open")
    if xdg_open:
        _launch([xdg_open, str(path.parent)])
    else:
        logger.warning(
            "No usable file manager found to reveal: <PATH>%s</PATH>", path
        )
