import re
import subprocess
from pathlib import Path

from gui_collect.common.file_explorer import _SYSTEM

# Structure of each line is 'keyword = value'
LINE_PATTERN = re.compile(r"^(.*?)\s*=\s*(.*?)$")


def get_texdiag_info(filepath: str) -> dict[str, str]:
    if _SYSTEM == "Windows":
        try:
            return process_exe(filepath)
        except (OSError, ZeroDivisionError, subprocess.SubprocessError):
            pass

    return process_PIL(filepath)


def process_PIL(filepath: str) -> dict[str, str]:
    from PIL import Image

    try:
        with Image.open(filepath) as image:
            return {
                "width": str(image.width),
                "height": str(image.height),
                "format": getattr(image, "pixel_format", None) or image.mode,
            }
    except Image.DecompressionBombError as error:
        # Callers import PIL lazily, so raise a type which they can name without it.
        raise ValueError(str(error)) from error


def process_exe(filepath: str) -> dict[str, str]:
    """
    - Executes `texdiag info` on the input texture filepath.
    - Parses the stdout result and returns it as a dict.\n
    ### All dict keys:
    * width
    * height
    * depth
    * mipLevels
    * arraySize
    * format
    * dimension
    * alpha mode
    * images
    * pixel size
    """
    completed_process = subprocess.run(
        [str(Path("modules", "texdiag.exe")), "info", "-nologo", filepath],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
    )

    if completed_process.returncode != 0:
        raise ZeroDivisionError()

    out = completed_process.stdout
    try:
        out = out.decode("utf-8").strip()

    # I am not entirely sure why the decode fails, but I suspect its
    # related to the usage of non-english characters in the user name
    # or a non-english language being the language of the computer
    # causing the shell to use odd characters
    # UnicodeDecodeError: 'utf-8' codec can't decode byte 0xce in position 9: invalid continuation byte
    except UnicodeDecodeError:
        out = out.decode("latin-1").strip()

    # Split each line, and discard the first.
    out = [l.strip() for l in out.splitlines()][1:]

    info = {}
    for line in out:
        if match := LINE_PATTERN.match(line):
            info[match.group(1)] = match.group(2)

    return info
