import logging
import os

from contextlib import contextmanager
from pathlib import Path
from typing import Optional


logger = logging.getLogger(__name__)


def is_frame_analysis_folder(path: Path) -> bool:
    with _report_unreadable(path):
        return "FrameAnalysis" in path.name and (path / "log.txt").exists()
    return False


def list_frame_analysis_folders(parent: Path) -> list[Path]:
    """
    Frame analysis folders with a log.txt, newest first.
    """
    with _report_unreadable(parent):
        times = {f: creation_time(f) for f in parent.iterdir() if is_frame_analysis_folder(f)}
        return sorted(
            [f for f in times if times[f] is not None],
            key=times.get,
            reverse=True,
        )
    return []


def creation_time(folder: Path) -> Optional[float]:
    """
    None if the folder cannot be read, for example because it was just deleted.
    """
    with _report_unreadable(folder):
        return os.path.getctime(folder)
    return None


@contextmanager
def _report_unreadable(folder: Path):
    try:
        yield
    except OSError:
        logger.exception("Skipping unreadable folder <PATH>%s</PATH>", folder)
