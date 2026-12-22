import tkinter as tk
from typing import Callable, Optional

from ..style import DISABLED_FG
from ..xtk.FlatButton import FlatButton

BG = "#222"
FG = "#e8eaed"
ENTRY_BG = "#181818"


def create_label(parent, text: str, **kwargs) -> tk.Label:
    kwargs.setdefault("font", ("Arial", 12))
    return tk.Label(parent, text=text, anchor="w", bg=BG, fg=FG, **kwargs)


def create_button(parent, text: str, on_click: Callable[[], None]) -> FlatButton:
    return FlatButton(
        parent,
        text=text,
        font=("Arial", 12, "bold"),
        bg="#333",
        hover_bg="#A00",
        padx=10,
        pady=4,
        on_click=lambda _: on_click(),
    )


def create_listbox(parent, accent_color: str, width: int) -> tk.Listbox:
    return tk.Listbox(
        parent,
        width=width,
        font=("Arial", 12),
        bg="#111",
        fg=FG,
        selectbackground=accent_color,
        selectforeground="#111",
        relief="flat",
        highlightthickness=0,
        activestyle="none",
        # Keep the selection while the user types in an entry.
        exportselection=False,
    )


def create_entry(parent, textvariable: tk.StringVar, width: int) -> tk.Entry:
    return tk.Entry(
        parent,
        textvariable=textvariable,
        width=width,
        font=("Arial", 12),
        bg=ENTRY_BG,
        fg=FG,
        disabledbackground=ENTRY_BG,
        disabledforeground=DISABLED_FG,
        insertbackground="grey",
        relief="flat",
        highlightthickness=0,
    )


def create_button_row(
    parent, actions: tuple[tuple[str, Callable[[], None]], ...]
) -> tk.Frame:
    row = tk.Frame(parent, bg=BG)
    for text, command in actions:
        create_button(row, text, command).pack(side="left", padx=(0, 4))

    return row


def set_button_enabled(button: FlatButton, enabled: bool) -> None:
    if enabled == button.is_active:
        return

    if enabled:
        button.enable()
    else:
        button.disable()
        button.config(fg=DISABLED_FG)


def bind_commit(entry: tk.Entry, commit: Callable[[], None]) -> None:
    """
    Call commit when the user is done typing in the entry: on Return or on leaving it.
    """
    for sequence in ("<Return>", "<FocusOut>"):
        entry.bind(sequence, lambda _: commit())


def select_item(listbox: tk.Listbox, index: int) -> None:
    listbox.selection_clear(0, "end")
    listbox.selection_set(index)
    listbox.see(index)


def fill_listbox(
    listbox: tk.Listbox, rows: list[str], selected: Optional[int] = None
) -> None:
    # Refilling scrolls back to the top, which would move the list on every edit.
    top = listbox.yview()[0]
    listbox.delete(0, "end")
    for row in rows:
        listbox.insert("end", row)
    listbox.yview_moveto(top)

    if selected is not None:
        select_item(listbox, selected)


def selected_index(listbox: tk.Listbox) -> Optional[int]:
    selection = listbox.curselection()
    return selection[0] if selection else None
