"""
Wine stores a Windows symlink as an empty file named with a trailing `?`, and keeps the link data in an xattr.
3dmigoto's `symlink` option creates these, and the dumped file names then do not exist for Linux programs.
"""

import errno
import logging
import os
import struct

from pathlib import Path
from typing import Optional


logger = logging.getLogger(__name__)

PLACEHOLDER_SUFFIX = "?"
REPARSE_XATTR = "user.WINEREPARSE"
SYMLINK_TAG = 0xA000000C
SYMLINK_FLAG_RELATIVE = 1
# Tag, data length, reserved, substitute name offset and length, print name offset and length, flags.
REPARSE_HEADER = struct.Struct("<IHHHHHHI")


def create_wine_symlinks(folder: Path) -> None:
    """
    Give every relative Wine symlink in `folder` a Linux symlink with the intended name beside it.
    """
    # Only Linux has os.getxattr.
    if not hasattr(os, "getxattr"):
        return

    try:
        _link_placeholders(folder)
    except OSError as error:
        logger.error(
            "Could not create the links for the Wine symlinks in <PATH>%s</PATH>: %s. "
            "Make the folder writable, or turn Symlink off and dump again.",
            folder,
            error,
        )
        raise


def _link_placeholders(folder: Path) -> None:
    created = 0
    rejected: list[str] = []

    for name in os.listdir(folder):
        if not name.endswith(PLACEHOLDER_SUFFIX):
            continue

        link = folder / name[: -len(PLACEHOLDER_SUFFIX)]
        if os.path.lexists(link):
            continue
        if (data := _read_reparse_data(folder / name)) is None:
            continue

        if target := _accepted_target(folder, data):
            os.symlink(target, link)
            created += 1
        else:
            rejected.append(name)

    _report_links(folder, created, rejected)


def _read_reparse_data(placeholder: Path) -> Optional[bytes]:
    try:
        return os.getxattr(placeholder, REPARSE_XATTR, follow_symlinks=False)
    except OSError as error:
        # A name ending in `?` without the attribute is not a Wine symlink.
        if error.errno == errno.ENODATA:
            return None
        raise


def _accepted_target(folder: Path, data: bytes) -> Optional[str]:
    """
    The link text for `data`, if it names an existing file inside the parent of `folder`.
    """
    if (target := _relative_target(data)) is None:
        return None

    resolved = (folder / target).resolve()
    if folder.resolve().parent not in resolved.parents or not resolved.is_file():
        return None
    return target


def _relative_target(data: bytes) -> Optional[str]:
    if len(data) < REPARSE_HEADER.size:
        return None

    tag, _, _, offset, length, _, _, flags = REPARSE_HEADER.unpack_from(data)
    if tag != SYMLINK_TAG or flags != SYMLINK_FLAG_RELATIVE:
        return None

    start = REPARSE_HEADER.size + offset
    if length % 2 or start + length > len(data):
        return None

    name = data[start : start + length].decode("utf-16-le", errors="replace")
    if "\0" in name:
        return None
    return name.replace("\\", "/")


def _report_links(folder: Path, created: int, rejected: list[str]) -> None:
    if created:
        logger.info("Created %d links for Wine symlinks in <PATH>%s</PATH>", created, folder)

    if rejected:
        logger.warning(
            "Skipped %d Wine symlinks with a missing or unsupported target, for example %s",
            len(rejected),
            rejected[0],
        )
