import logging
import os

from contextlib import contextmanager
from pathlib import Path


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
        return sorted(
            [f for f in parent.iterdir() if is_frame_analysis_folder(f)],
            key=os.path.getctime,
            reverse=True,
        )
    return []


@contextmanager
def _report_unreadable(folder: Path):
    try:
        yield
    except OSError:
        logger.exception("Skipping unreadable folder <PATH>%s</PATH>", folder)
