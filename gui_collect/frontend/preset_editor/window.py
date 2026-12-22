import logging
import tkinter as tk

from gui_collect.backend.config.Config import Config
from gui_collect.backend.config.structs import GAME_NAME

from ..xtk.SegmentedToggle import SegmentedToggle
from .preset_view import PresetView
from .spec_view import SpecView
from .widgets import BG, create_label

PRESETS_VIEW = "presets"
SPECS_VIEW = "specs"
VIEW_LABELS = [(PRESETS_VIEW, "Presets"), (SPECS_VIEW, "Texture specs")]

logger = logging.getLogger(__name__)


def open_preset_editor(root: tk.Misc, game: str, accent_color: str) -> "PresetEditor":
    return PresetEditor(root, game, accent_color)


class PresetEditor(tk.Toplevel):
    def __init__(self, root: tk.Misc, game: str, accent_color: str):
        super().__init__(root, bg=BG, padx=12, pady=12)
        self.game = game
        self.game_config = Config.get_instance().data.game[game]
        self.close_refused = False

        self.title(f"Texture presets - {GAME_NAME[game]}")
        self.transient(root)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._create_widgets(accent_color)
        self.bind("<Map>", self._grab)

    def _grab(self, event) -> None:
        # Grabbing before the window is mapped fails on X11 and Wayland.
        if event.widget is self:
            self.grab_set()

    def _create_widgets(self, accent_color: str) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.view_toggle = SegmentedToggle(
            self, VIEW_LABELS, on_change=self._switch_view, accent_color=accent_color
        )
        self.view_toggle.grid(row=0, column=0, sticky="w", pady=(0, 8))
        self._create_message().grid(row=2, column=0, sticky="we", pady=(8, 0))
        self._create_views(accent_color)

    def _create_message(self) -> tk.Label:
        # Wrapped to the window: a long message must not widen it.
        self.message = create_label(self, "", font=("Arial", 12, "bold"), width=1)
        self.message.config(fg="#FB2", justify="left")
        self.message.bind(
            "<Configure>", lambda e: self.message.config(wraplength=e.width)
        )

        return self.message

    def _create_views(self, accent_color: str) -> None:
        self.views = {
            name: view_class(
                self,
                self.game_config,
                accent_color,
                show_message=self._show_message,
                on_change=lambda key=key: self._log_change(key),
            )
            for name, view_class, key in (
                (PRESETS_VIEW, PresetView, "texture_presets"),
                (SPECS_VIEW, SpecView, "texture_specs"),
            )
        }
        for view in self.views.values():
            view.grid(row=1, column=0, sticky="nsew")
        self._reserve_largest_view()

        self.view = self.views[PRESETS_VIEW]
        self.views[SPECS_VIEW].grid_remove()
        self._show_message("")

    def _reserve_largest_view(self) -> None:
        # Switching views must not resize the window.
        self.update_idletasks()
        views = self.views.values()
        self.grid_columnconfigure(
            0, minsize=max(view.winfo_reqwidth() for view in views)
        )
        self.grid_rowconfigure(1, minsize=max(view.winfo_reqheight() for view in views))

    def _switch_view(self, name: str) -> None:
        error = self.view.flush()
        if error:
            self.view_toggle.set(self._shown_view_name())
            self._show_message(error)
            return

        # Hidden entries must not keep the focus.
        self.focus_set()
        self.view.grid_remove()
        self.view = self.views[name]
        self.view.reload()
        self.view.grid()

    def _shown_view_name(self) -> str:
        return next(name for name, view in self.views.items() if view is self.view)

    def _show_message(self, message: str) -> None:
        # Leaving an entry shows the same message again, which must not refuse closing again.
        if message != self.message["text"]:
            self.close_refused = False
        self.message.config(text=message)

    def _log_change(self, key: str) -> None:
        logger.info("Set Config: /game/%s/%s", self.game, key)

    def _close(self) -> None:
        # Closing again discards the invalid input: the user must be able to leave.
        was_refused = self.close_refused
        error = self.view.flush()
        if error and not was_refused:
            self._show_message(error)
            self.close_refused = True
            return

        self.destroy()
        _save_config()


def _save_config() -> None:
    try:
        Config.get_instance().save_config()
    except OSError as error:
        logger.error("Could not save the settings: %s", error)
