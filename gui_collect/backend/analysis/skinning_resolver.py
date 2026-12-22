import logging
import mmap
import os

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

from .LogAnalysis import LogAnalysis
from .log_cache import MAX_SCANNED_LOGS
from .structs import Component


logger = logging.getLogger(__name__)


class SlotBindingNotFound(Exception):
    pass


@dataclass(frozen=True)
class CapturePoint:
    stage: str
    shader_hash: str
    slot: str
    input_hash: str
    dump_options: frozenset[str]


@dataclass(frozen=True)
class ResolvedTarget:
    folder: Path
    capture_points: list[CapturePoint]


def resolve_targets(
    folders: Sequence[Path],
    target_hashes: Sequence[str],
    game: str,
    reverse_shapekeys: bool,
) -> tuple[dict[str, ResolvedTarget], set[str]]:
    """
    Trace each target in the newest of the recent logs that draws it.
    `folders` must be ordered newest first.
    Returns the traced targets, and the targets that a log binds but none could trace.
    """
    resolved: dict[str, ResolvedTarget] = {}
    logged: set[str] = set()
    pending = list(dict.fromkeys(target_hashes))

    for folder in folders[:MAX_SCANNED_LOGS]:
        if not pending:
            break
        if not (scan := _read_log(folder, pending)):
            continue
        log, bound_hashes = scan
        logged |= bound_hashes

        for target_hash in pending:
            points = _trace_target(log, target_hash, game, reverse_shapekeys)
            if points is not None:
                resolved[target_hash] = ResolvedTarget(folder, points)

        pending = [h for h in pending if h not in resolved]

    return resolved, logged - resolved.keys()


def _read_log(
    folder: Path, target_hashes: Sequence[str]
) -> Optional[tuple[LogAnalysis, set[str]]]:
    try:
        if not (bound_hashes := _find_bound_hashes(folder / "log.txt", target_hashes)):
            return None
        log = LogAnalysis(folder, require_files=False)
    except Exception:
        logger.exception("Skipping unreadable log.txt in <PATH>%s</PATH>", folder)
        return None

    if not log.log_data:
        logger.error("Skipping malformed log.txt in <PATH>%s</PATH>", folder)
        return None
    return log, bound_hashes


def _find_bound_hashes(log_path: Path, target_hashes: Sequence[str]) -> set[str]:
    """
    Cheap test that spares parsing a log which cannot bind any of the hashes:
    the parser only takes a bound hash from the text that follows `hash=`.
    """
    with log_path.open("rb") as log_file:
        # An empty file cannot be mapped, and the parser is left to report it.
        if not os.fstat(log_file.fileno()).st_size:
            return set(target_hashes)

        with mmap.mmap(log_file.fileno(), 0, access=mmap.ACCESS_READ) as log_bytes:
            return {h for h in target_hashes if log_bytes.find(f"hash={h}".encode()) != -1}


def _trace_target(
    log: LogAnalysis, target_hash: str, game: str, reverse_shapekeys: bool
) -> Optional[list[CapturePoint]]:
    hash_type = log.guess_hash_type(target_hash)
    if not hash_type or not log.get_relevant_ids(target_hash, hash_type):
        return None

    component = Component()
    try:
        log.extract(
            component,
            target_hash,
            hash_type,
            game=game,
            reverse_shapekeys=reverse_shapekeys,
        )
        return _capture_points(log, component)
    except SlotBindingNotFound as error:
        logger.error("Failed to trace %s: %s", target_hash, error)
        return None
    except Exception:
        logger.exception(
            "Failed to trace %s in <PATH>%s</PATH>", target_hash, log.frame_analysis_path
        )
        return None


def _capture_points(log: LogAnalysis, component: Component) -> list[CapturePoint]:
    options_by_input: dict[tuple[str, str, str, str], frozenset[str]] = defaultdict(frozenset)
    blend_call = _parse_dump_name(component.blend_path) if component.blend_path else None

    for call_id, resources in _resources_by_call(component).items():
        blend_slot = blend_call[1] if blend_call and blend_call[0] == call_id else None

        if blend_slot and blend_slot.startswith("vb"):
            key, options = _vertex_capture(log, call_id, blend_slot)
        else:
            key, options = _compute_capture(log, call_id, resources, blend_slot)

        options_by_input[key] |= options

    return [CapturePoint(*key, options) for key, options in options_by_input.items()]


def _resources_by_call(component: Component) -> dict[str, set[str]]:
    paths = (
        component.position_path,
        component.blend_path,
        component.shapekey_buffer_path,
        *component.shapekey_cb_paths,
    )

    resources: dict[str, set[str]] = defaultdict(set)
    for path in filter(None, paths):
        call_id, resource = _parse_dump_name(path)
        resources[call_id].add(resource)
    return resources


def _parse_dump_name(path: Path) -> tuple[str, str]:
    # The tracing only records the dump files it needs, and their names carry the call and slot.
    call_id, binding = path.name.split("-", maxsplit=1)
    return call_id, binding.split("=", maxsplit=1)[0]


def _vertex_capture(
    log: LogAnalysis, call_id: str, blend_slot: str
) -> tuple[tuple[str, str, str, str], frozenset[str]]:
    key = (
        "vs",
        log.get_vertex_shader_hash(call_id),
        blend_slot,
        log.get_vb_hash(call_id, blend_slot.removeprefix("vb")),
    )
    return key, frozenset({"dump_vb", "txt", "buf"})


def _compute_capture(
    log: LogAnalysis, call_id: str, resources: set[str], blend_slot: Optional[str]
) -> tuple[tuple[str, str, str, str], frozenset[str]]:
    # Without a blend input, the key is the one SRV this call is read for,
    # or cs-t0 on a shape key pass that is only read for its constant buffers.
    slot = blend_slot or min(
        (r for r in resources if r.startswith("cs-t")),
        key=lambda r: int(r.removeprefix("cs-t")),
        default="cs-t0",
    )
    input_hash = _bound_srv_hash(log, call_id, slot.removeprefix("cs-t"))

    options = {"dump_tex", "buf"}
    if any(r.startswith("cs-cb") for r in resources):
        options.add("dump_cb")
    if any(r.startswith("u") for r in resources):
        options.add("dump_rt")

    key = ("cs", log.get_compute_shader_hash(call_id), slot, input_hash)
    return key, frozenset(options)


def _bound_srv_hash(log: LogAnalysis, call_id: str, slot: str) -> str:
    # A binding stays until replaced, so a later pass may not log it again.
    for draw_number in range(int(call_id), 0, -1):
        bindings = log.log_data[str(draw_number).zfill(6)].get("CSSetShaderResources", {})
        if slot in bindings:
            return bindings[slot]

    raise SlotBindingNotFound(
        f"No cs-t{slot} binding from draw {call_id} back to draw 000001 "
        f"in <PATH>{log.frame_analysis_path}</PATH>."
    )
