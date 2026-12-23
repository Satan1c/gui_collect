import logging
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from tkinter.font import Font
from typing import Optional

from gui_collect.backend.analysis.frame_analysis_folders import (
    creation_time,
    list_frame_analysis_folders,
)
from gui_collect.backend.config.Config import Config
from gui_collect.common.file_explorer import _SYSTEM
from .data import Page
from .xtk.FlatImageButton import FlatImageButton

logger = logging.getLogger(__name__)


class AddressFrame(tk.Frame):
    def __init__(self, parent, target: Page, *args, **kwargs):
        tk.Frame.__init__(self, parent)
        self.config(*args, **kwargs)
        self.parent = parent

        self.font = Font(family="Arial", size=20, weight="bold")
        self.grid_columnconfigure(0, weight=1)

        self.target = target
        self.path: str = ""
        self.path_text = ""
        self.picked_by_hand = False

        self.create_widgets()
        self.load_latest_frame_analysis()

    def refresh_path_text(self):
        if not self.path:
            return
        self.path_text = get_trunc_path(
            self.path, self.font, self.folder_path_label.winfo_width()
        )
        self.folder_path_label.config(text=self.path_text)

    def create_widgets(self):
        self.folder_path_label = tk.Label(
            self,
            text="Select Frame Analysis Folder",
            fg="#555",
            anchor="w",
            font=self.font,
        )
        self.folder_path_label.bind("<Configure>", lambda _: self.refresh_path_text())

        img = tk.PhotoImage(
            file=Path("./resources/images/buttons/folder_open.32.png").absolute()
        )
        pick_folder_btn = FlatImageButton(
            self,
            width=40,
            height=40,
            img_width=32,
            img_height=32,
            bg="#3fb76b",
            image=img,
        )
        pick_folder_btn.bind("<Button-1>", lambda _: self.handle_frame_dump_pick())

        img = tk.PhotoImage(
            file=Path("./resources/images/buttons/history.32.png").absolute()
        )
        pick_latest_dump_btn = FlatImageButton(
            self,
            width=40,
            height=40,
            img_width=32,
            img_height=32,
            bg="#244eb9",
            image=img,
        )
        pick_latest_dump_btn.bind(
            "<Button-1>", lambda _: self.load_latest_frame_analysis()
        )

        self.folder_path_label.grid(row=0, column=0, sticky="nsew")
        pick_latest_dump_btn.grid(row=0, column=1, sticky="nsew")
        pick_folder_btn.grid(row=0, column=2, sticky="nsew")

    def set_path(self, text: str, picked_by_hand: bool = False):
        self.path = str(Path(text).resolve())
        self.picked_by_hand = picked_by_hand
        logger.info("Set frame analysis path: <PATH>%s</PATH>", str(self.path))

        self.refresh_path_text()
        self.parent.on_address_change(text=self.path)

    def handle_frame_dump_pick(self):
        path = filedialog.askdirectory(
            mustexist=True, title="Select Frame Analysis Folder"
        )
        if path:
            self.set_path(path, picked_by_hand=True)

    def update_path_for_extraction(self) -> None:
        if self.picked_by_hand:
            self._warn_about_newer_dump()
            return

        location = self._saved_dump_location()
        latest = _find_latest_dump(location) if location else None
        if latest and str(latest.resolve()) != self.path:
            self.load_latest_frame_analysis()

    def _warn_about_newer_dump(self) -> None:
        picked = Path(self.path)
        # Extract reports a folder without a log.txt itself.
        if not (picked / "log.txt").exists():
            return

        newer = _find_newer_dump(picked)
        if newer:
            logger.warning(
                "Extracting from <PATH>%s</PATH>, which was picked by hand. "
                "A newer frame analysis exists: <PATH>%s</PATH>. "
                "Press the history button to use it.",
                picked.name,
                newer.name,
            )

    def _saved_dump_location(self) -> Optional[Path]:
        saved_path = (
            Config
            .get_instance()
            .data.game[self.target.value]
            .frame_analysis_parent_path
        )
        if not saved_path or not Path(saved_path).exists():
            return None
        return Path(saved_path)

    def load_latest_frame_analysis(self):
        frame_analysis_parent_path = self._saved_dump_location()
        if frame_analysis_parent_path is None:
            return

        logger.info(
            "Looking for latest frame analysis in <PATH>%s</PATH>",
            str(frame_analysis_parent_path),
        )
        latest = _find_latest_dump(frame_analysis_parent_path)
        self.set_path(str(latest or frame_analysis_parent_path))

        return


def _find_latest_dump(location: Path) -> Optional[Path]:
    return next(iter(list_frame_analysis_folders(location)), None)


def _find_newer_dump(picked: Path) -> Optional[Path]:
    picked_time = creation_time(picked)
    if picked_time is None:
        return None

    for dump in list_frame_analysis_folders(picked.parent):
        dump_time = creation_time(dump)
        if dump_time is not None:
            return dump if dump_time > picked_time else None

    return None


# Maybe just a bit overkill
def get_trunc_path(s: str, font: Font, max_width: int):
    if font.measure(s) <= max_width:
        return s

    # The font isnt changing so I can just hard code
    # the width of '...\' = font.measure('...\\') = 32px
    slash = "\\" if _SYSTEM == "Windows" else "/"
    while 32 + font.measure(s) > max_width:
        try:
            s = s.split(slash, maxsplit=1)[1]
        except IndexError:
            break

    return f"...{slash}" + s
