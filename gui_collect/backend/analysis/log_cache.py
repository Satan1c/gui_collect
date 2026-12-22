import threading
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Optional


# Also the cache capacity, so that a repeated scan parses nothing.
MAX_SCANNED_LOGS = 5

_parsed_logs: OrderedDict[tuple[Path, Path, int, int], dict] = OrderedDict()
_lock = threading.Lock()


def load_parsed_log(
    log_path: Path, parse_log: Callable[[Path], Optional[dict]]
) -> Optional[dict]:
    """
    Return `parse_log(log_path)`, reusing the result while the file is unchanged.
    The result is shared between callers, which must not mutate it.
    """
    key = _cache_key(log_path)
    with _lock:
        if key in _parsed_logs:
            _parsed_logs.move_to_end(key)
            return _parsed_logs[key]

    # Parsed outside the lock: a rare double parse is cheaper than blocking other logs.
    log_data = parse_log(log_path)

    # A failed parse is not cached, so that every attempt reports it.
    if log_data is not None:
        _store(key, log_data)
    return log_data


def _cache_key(log_path: Path) -> tuple[Path, Path, int, int]:
    # The parsed texture paths keep the spelling of `log_path`, so a symlink needs its own entry.
    stat = log_path.stat()
    return log_path.resolve(), log_path.absolute(), stat.st_mtime_ns, stat.st_size


def _store(key: tuple[Path, Path, int, int], log_data: dict) -> None:
    with _lock:
        _parsed_logs[key] = log_data
        _parsed_logs.move_to_end(key)
        while len(_parsed_logs) > MAX_SCANNED_LOGS:
            _parsed_logs.popitem(last=False)
