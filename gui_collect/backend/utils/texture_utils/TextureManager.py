import logging
import os
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from tkinter import Misc, PhotoImage, TclError
from typing import Callable, Optional

from ...analysis.structs import Texture
from .preview import PreviewData, read_preview

logger = logging.getLogger(__name__)

MAX_PREVIEW_WORKERS = 8
FALLBACK_CPU_COUNT = 4
PREVIEW_WORKERS = min(MAX_PREVIEW_WORKERS, os.cpu_count() or FALLBACK_CPU_COUNT)

PreviewKey = tuple[Path, int, int, int, int]
Preview = tuple[PhotoImage, int, int]
PreviewCallback = Callable[[PhotoImage, int, int], None]


class TextureManager:
    __instance: Optional["TextureManager"] = None

    def __init__(self, temp_dir: str, root: Misc):
        if TextureManager.__instance is not None:
            raise RuntimeError("TextureManager already created.")

        self.temp_dir = Path(temp_dir)
        self.root = root
        self.no_preview: Preview = (
            PhotoImage(master=root, file="resources/images/textures/NoPreview.256.png"),
            256,
            256,
        )
        self._workers = ThreadPoolExecutor(
            max_workers=PREVIEW_WORKERS, thread_name_prefix="texture"
        )
        self._cache: OrderedDict[PreviewKey, Preview] = OrderedDict()
        self._pending: dict[PreviewKey, tuple[Texture, list[PreviewCallback]]] = {}
        self._running: dict[Future[Optional[PreviewData]], PreviewKey] = {}
        self._capture = 0
        self._poll_id = root.after(25, self._poll)
        TextureManager.__instance = self

    @staticmethod
    def get_instance() -> "TextureManager":
        if TextureManager.__instance is None:
            raise RuntimeError("TextureManager hasn't been initialized.")
        return TextureManager.__instance

    def get_image(self, texture: Texture, max_width: int, callback: PreviewCallback) -> None:
        path = texture.path.absolute()
        try:
            stat = path.stat()
        except OSError:
            callback(*self.no_preview)
            return

        key = (path, max_width, stat.st_mtime_ns, stat.st_size, self._capture)
        if key in self._cache:
            self._cache.move_to_end(key)
            callback(*self._cache[key])
            return

        _, callbacks = self._pending.setdefault(key, (texture, []))
        callbacks.append(callback)
        self._start_jobs()

    def _start_jobs(self) -> None:
        # Only submit work that can start immediately. Pending requests can then be dropped.
        active = set(self._running.values())
        for key, (texture, _) in self._pending.items():
            if len(self._running) >= PREVIEW_WORKERS:
                break
            if key not in active:
                _, max_width, _, _, _ = key
                future = self._workers.submit(
                    read_preview, texture, max_width, self.temp_dir
                )
                self._running[future] = key

    def _poll(self) -> None:
        self._poll_id = self.root.after(25, self._poll)
        for future, key in list(self._running.items()):
            if not future.done():
                continue

            del self._running[future]
            pending = self._pending.pop(key, None)
            if pending is None:
                continue

            _, callbacks = pending
            preview = self.no_preview
            try:
                result = future.result()
                if result is not None:
                    data, width, height = result
                    image = PhotoImage(master=self.root, data=data)
                    preview = (image, width, height)
            except (TclError, OSError):
                logger.debug("Could not load thumbnail for %s", key[0], exc_info=True)
            except Exception:
                logger.exception("Preview worker failed for %s", key[0])

            self._cache[key] = preview
            if len(self._cache) > 256:
                self._cache.popitem(last=False)

            for callback in callbacks:
                try:
                    callback(*preview)
                except Exception:
                    logger.exception("Could not display thumbnail for %s", key[0])

        self._start_jobs()

    def clear(self) -> None:
        self._capture += 1
        self._pending.clear()
        self._cache.clear()

    def close(self) -> None:
        try:
            self.root.after_cancel(self._poll_id)
        except TclError:
            pass
        self.clear()
        self._workers.shutdown(wait=True, cancel_futures=True)
        TextureManager.__instance = None
