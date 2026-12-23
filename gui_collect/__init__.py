import ctypes
import logging
import tempfile
import tkinter as tk
import tkinter.ttk as ttk
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from queue import Empty, SimpleQueue
from typing import Callable, Optional, TypeVar

from gui_collect.backend.analysis import targeted_analysis
from gui_collect.backend.config.Config import Config
from gui_collect.backend.utils.texture_utils.TextureManager import TextureManager
from gui_collect.common import get_terminal_logging_handler
from gui_collect.frontend.Terminal import Terminal
from gui_collect.frontend.main import Main
from gui_collect.frontend.sidebar import Sidebar
from gui_collect.frontend.state import State
from gui_collect.frontend.style import APP_STYLE

logger = logging.getLogger()

Result = TypeVar("Result")

CONFIG_SAVE_DELAY_MS = 300


class App(tk.Tk):
    def __init__(self, *args, **kwargs):
        tk.Tk.__init__(self)
        self.config(*args, **kwargs)
        self.config(background=APP_STYLE["app_background"])
        self.state = State()
        self._extraction_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="extraction")
        self._config_save_timer: Optional[str] = None
        Config.get_instance().request_save = self._schedule_config_save

        # idk if that's needed, seems to be overridden in main()
        version = "1.5.0"
        self.title(f"GUI Collect v{version}")
        self.geometry("1368x840")
        # self.geometry('1650x800')
        self.configure_style()
        self.configure_grid()
        self.create_widgets()
        self.grid_widgets()

        self.bind_class("Frame", "<Button-1>", lambda e: e.widget.focus_set())

    def submit_extraction(
        self, operation: Callable[[], Result], complete: Callable[[Future[Result]], None]
    ) -> None:
        future = self._extraction_worker.submit(operation)

        def poll() -> None:
            if future.done():
                complete(future)
            else:
                self.after(25, poll)

        self.after(25, poll)

    def close_workers(self) -> None:
        self._extraction_worker.shutdown(wait=True, cancel_futures=True)

    def _schedule_config_save(self) -> None:
        if self._config_save_timer is not None:
            self.after_cancel(self._config_save_timer)

        self._config_save_timer = self.after(CONFIG_SAVE_DELAY_MS, self._save_config)

    def _save_config(self) -> None:
        self._config_save_timer = None
        _save_config_or_log()

    def configure_grid(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=0)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)

    def create_widgets(self):
        self.mt_paned_window = tk.PanedWindow(
            self,
            orient=tk.VERTICAL,
            opaqueresize=True,
            showhandle=False,
            sashwidth=4,
            bd=0,
            relief="flat",
            bg="#444",
        )

        self.terminal = Terminal(parent=self.mt_paned_window)
        self._terminal_messages: SimpleQueue[str] = SimpleQueue()
        self.terminal_handler = get_terminal_logging_handler(self._terminal_messages.put)
        logger.addHandler(self.terminal_handler)
        self.after(25, self._show_terminal_messages)

        self.main = Main(
            parent=self.mt_paned_window, active_page=self.state.active_page
        )
        self.sidebar = Sidebar(parent=self, active_page=self.state.active_page)

        self.mt_paned_window.add(self.main)
        self.mt_paned_window.add(self.terminal)

    def _show_terminal_messages(self) -> None:
        messages: list[str] = []
        for _ in range(100):
            try:
                messages.append(self._terminal_messages.get_nowait())
            except Empty:
                break

        if messages:
            self.terminal.append_messages(messages)
        self.after(25, self._show_terminal_messages)

    def grid_widgets(self):
        self.sidebar.grid(column=0, row=0, sticky="nsew")
        self.mt_paned_window.grid(column=1, row=0, sticky="nsew")

        self.update()
        self.after_idle(
            lambda: self.mt_paned_window.sash_place(
                0, 0, int(self.winfo_height() * 0.75)
            )
        )

    def configure_style(self):
        # styling tk.Scrollbar via parameters didn't work
        # even though the docs claim that its valid...
        self.style = ttk.Style()
        self.style.theme_use("clam")

        self.style.layout(
            "no_arrows.Vertical.TScrollbar",
            [
                (
                    "Vertical.Scrollbar.trough",
                    {
                        "children": [
                            (
                                "Vertical.Scrollbar.thumb",
                                {"expand": "1", "sticky": "nswe"},
                            )
                        ],
                        "sticky"  : "ns",
                    },
                )
            ],
        )

        self.style.map("Vertical.TScrollbar", background=[("active", "#333")])
        self.style.configure(
            "Vertical.TScrollbar",
            gripcount=0,
            background="#222",
            lightcolor="#222",
            darkcolor="#222",
            bordercolor="#222",
            arrowcolor="#222",
            troughcolor="#0D0D0D",
        )


def _save_config_or_log() -> None:
    try:
        Config.get_instance().save_config()
    except OSError as error:
        logger.error("Could not save the settings: %s", error)


def main():
    version = "1.5.0"
    app_id = f"petrascyll.gui_collect.{version}"
    # https://stackoverflow.com/a/1552105
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except AttributeError:
        pass

    print("3dmigoto GUI collect script")
    cfg = Config()

    if cfg.data.debugging is True:
        logging_level = logging.DEBUG
    else:
        logging_level = logging.INFO
    logger.setLevel(logging_level)

    with tempfile.TemporaryDirectory() as temp_dir:
        cfg.temp_data["temp_dir"] = temp_dir
        app = App()
        try:
            app.iconbitmap(Path("./resources/images/icons/Fofo.ico"))
        except:
            pass
        app.title(f"GUI Collect v{version}")
        if cfg.save_block_message:
            logger.error(cfg.save_block_message)
        # Cleared after the app is created: its log panel must show a failure.
        targeted_analysis.clear(emit_log=False)
        textures = TextureManager(temp_dir, app)

        try:
            app.mainloop()
        finally:
            logger.removeHandler(app.terminal_handler)
            textures.close()
            app.close_workers()
    _save_config_or_log()
    targeted_analysis.clear(emit_log=False)
