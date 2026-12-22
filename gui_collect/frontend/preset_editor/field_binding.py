from dataclasses import replace
from typing import Any, Callable, Optional

from .form import FieldForm


class FieldBinding:
    """
    Applies each edit in the form to the item shown in it, one field at a time.
    An invalid field keeps the item's last valid value, and is marked until it is fixed.

    validate checks an edited item on its own, and replace_item stores it and returns it.
    Both raise ValueError with a message for the user.
    """

    def __init__(
        self,
        form: FieldForm,
        validate: Callable[[Any], None],
        replace_item: Callable[[Any, Any], Any],
        show_message: Callable[[str], None],
    ):
        self.form = form
        self.validate = validate
        self.replace_item = replace_item
        self.show_message = show_message
        self.item: Optional[Any] = None
        # Messages of the invalid fields, the last changed one at the end
        self.errors: dict[str, str] = {}

    def bind(self, item: Optional[Any]) -> None:
        # Invalid text is dropped here, so callers which leave an item flush first.
        self.errors.clear()
        self.item = item

        if item is None:
            self.form.clear()
        else:
            self.form.show(item)

        self.form.set_enabled(item is not None)

    def flush(self) -> Optional[str]:
        """
        Apply input which the form has not reported yet.
        Returns the message, already shown, if a field is still invalid:
        its text would be lost if another item were bound.
        """
        self.form.commit_pending()
        return self._last_error()

    def apply(self, name: str) -> None:
        item = self.check(name)
        if item is not None and item != self.item:
            self._replace_bound(name, item)

    def check(self, name: str) -> Optional[Any]:
        """
        Mark the field if its input is invalid, without changing the item.
        Returns the item as the input would make it, or None if there is none.
        """
        if self.item is None:
            return None

        try:
            item = replace(self.item, **self.form.fields[name].read(self.item))
            self.validate(item)
        except ValueError as error:
            self._set_error(name, str(error))
            return None

        self._set_error(name, None)
        return item

    def _replace_bound(self, name: str, item: Any) -> None:
        try:
            self.item = self.replace_item(self.item, item)
        except ValueError as error:
            self.form.show_field(name, self.item)
            self.show_message(f"Not changed: {error}")
            return

        self._show_last_error()

    def _set_error(self, name: str, message: Optional[str]) -> None:
        # An unchanged error keeps its place:
        # leaving an entry must not change the shown message, or closing would be refused again.
        if message != self.errors.get(name):
            self.errors.pop(name, None)
            if message is not None:
                self.errors[name] = message

        self.form.mark(name, message is not None)
        self._show_last_error()

    def _show_last_error(self) -> None:
        self.show_message(self._last_error() or "")

    def _last_error(self) -> Optional[str]:
        return next(reversed(self.errors.values()), None)
