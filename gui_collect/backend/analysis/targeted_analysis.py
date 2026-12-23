import logging
import os

from pathlib import Path
from typing import Sequence

from .builtin_shaders import BuiltinShader, builtin_shaders
from .skinning_resolver import CapturePoint


logger = logging.getLogger(__name__)
_filepath = Path("include", "auto_generated.ini")

# Must match the value the ShaderRegex block tests to run checktextureoverride on target hashes.
TARGET_FILTER_INDEX = 70111102111
# Capture inputs need other values so that mods' sections do not run twice for them.
# 3dmigoto stores filter_index as a float, so these stay below 2^24 to remain distinct.
INPUT_FILTER_INDEX_BASE = 7011100
DUMP_OPTION_ORDER = ("dump_rt", "dump_tex", "dump_cb", "dump_vb", "txt", "buf")
# GI picks textures by draw ID alone; the other games also look for a logged o0 render target.
RENDER_TARGET_GAMES = frozenset({"zzz", "hsr", "hi3"})


def get_include_path() -> Path:
    return _filepath


def get_status() -> tuple[bool, bool]:
    exists = _filepath.exists()
    enabled = False
    if exists:
        text = _filepath.read_text(encoding="utf-8")
        enabled = len(text) > 0
    return exists, enabled


def clear(emit_log: bool = True) -> None:
    try:
        _filepath.write_text("", encoding="utf-8")
    except OSError as error:
        logger.error("Could not clear the targeted ini, it was not updated: %s", error)
        return

    if emit_log:
        logger.info(
            "Cleared targeted ini content from <PATH>%s</PATH>", _filepath.absolute()
        )


def generate(
    export_name: str,
    model_hashes: Sequence[str],
    component_names: Sequence[str],
    captures: Sequence[CapturePoint],
    game: str,
    dump_rt: bool = True,
    force_dump_dds: bool = False,
    symlink: bool = False,
    share_dupes: bool = False,
    hide_targeted_parts: bool = False,
    use_builtin_shaders: bool = False,
) -> None:
    run_lines = _target_run_lines(game, dump_rt, force_dump_dds, hide_targeted_parts)

    targeted_content = "\n\n".join([
        "\n".join([
            "[TextureOverrideModel{}]".format(i + 1),
            "hash = {}".format(model_hash),
            "match_priority = 0",
            "filter_index = {}".format(TARGET_FILTER_INDEX),
            "$model_{} = 1".format(i + 1),
            "if vb0 > 0 && ib > 0",
            "    $modded_model_{} = 1".format(i + 1),
            "endif",
            *run_lines,
        ])
        for i, model_hash in enumerate(model_hashes)
    ])

    text_print_content = (
        f'[ResourceText.Model]\ntype = Buffer\ndata = "Targeted Analysis: {export_name}"\n\n'
        + "\n".join([
            f'[ResourceText.Model{i + 1}]\ntype = Buffer\ndata = "- {model_hash}  ({component_name})"\n'
            for i, (model_hash, component_name) in enumerate(
                zip(model_hashes, component_names)
            )
        ])
        + "\n"
        + "\n".join([
            f'[ResourceText.ModdedModel{i + 1}]\ntype = Buffer\ndata = "- {model_hash}  ({component_name}) MOD ACTIVE"\n'
            for i, (model_hash, component_name) in enumerate(
                zip(model_hashes, component_names)
            )
        ])
        + "\n"
        + "[ResourcePosParams.Model]\ntype = StructuredBuffer\narray = 1\ndata = R32_FLOAT  -0.99 -0.00 +1.00 +1.00  0.005 0.005  1 2  0\n\n"
        + "\n".join([
            f"[ResourcePosParams.Model{i + 1}]\ntype = StructuredBuffer\narray = 1\ndata = R32_FLOAT  -0.99 {-0.0785 * (i + 1)} +1.00 +1.00  0.005 0.005  1 2  0\n"
            for i in range(len(model_hashes))
        ])
        + "\n"
        + "[CommandListPrintModel]\n"
        + "Resource\\gui_collect\\internal\\Text          = ref ResourceText.Model\n"
        + "Resource\\gui_collect\\internal\\TextPosParams = ref ResourcePosParams.Model\n"
        + "Resource\\gui_collect\\internal\\TextParams    = ref ResourceColorParams.White\n"
        + "run = CommandList\\gui_collect\\internal\\PrintText\n"
        + "\n"
        + "\n".join([
            "\n".join([
                f"[CommandListPrintModel{i + 1}]",
                f"Resource\\gui_collect\\internal\\TextPosParams  = ref ResourcePosParams.Model{i + 1}",
                f"if $modded_model_{i + 1}",
                f"    Resource\\gui_collect\\internal\\Text       = ref ResourceText.ModdedModel{i + 1}",
                f"    Resource\\gui_collect\\internal\\TextParams = ref ResourceColorParams.YellowGreen",
                f"elif $model_{i + 1}",
                f"    Resource\\gui_collect\\internal\\Text       = ref ResourceText.Model{i + 1}",
                f"    Resource\\gui_collect\\internal\\TextParams = ref ResourceColorParams.Green",
                f"else",
                f"    Resource\\gui_collect\\internal\\Text       = ref ResourceText.Model{i + 1}",
                f"    Resource\\gui_collect\\internal\\TextParams = ref ResourceColorParams.Red",
                f"endif",
                f"run = CommandList\\gui_collect\\internal\\PrintText",
                f"",
            ])
            for i in range(len(model_hashes))
        ])
        + "\n"
        + "[Constants]\n"
        + "".join([f"global $model_{i + 1} = 0\n" for i in range(len(model_hashes))])
        + "".join([
            f"global $modded_model_{i + 1} = 0\n" for i in range(len(model_hashes))
        ])
        + "\n"
        + "[Present]\n"
        + "".join([f"post $model_{i + 1} = 0\n" for i in range(len(model_hashes))])
        + "".join([
            f"post $modded_model_{i + 1} = 0\n" for i in range(len(model_hashes))
        ])
        + "if hunting == 1\n"
        + "    run = CommandListPrintModel\n"
        + "".join([
            f"    run = CommandListPrintModel{i + 1}\n"
            for i in range(len(model_hashes))
        ])
        + "endif\n"
    )

    extra_options = "{}{}".format(
        " symlink" if symlink else "", " share_dupes" if share_dupes else ""
    )
    builtins = builtin_shaders(game) if use_builtin_shaders else []

    targeted = TARGETED
    targeted += _shader_sections(captures, builtins, model_hashes, extra_options)
    targeted += _preset_commands(game, extra_options)
    targeted += HIDE_PRESET_COMMAND if hide_targeted_parts else ""
    targeted += TARGET_MODEL_HEADER

    _write_ini("".join([
        targeted,
        targeted_content,
        "\n\n",
        TEXT_PRINT,
        text_print_content,
        "\n\n",
        ";-------------FILE END--------------\n",
    ]))

    logger.info("Wrote targeted ini content to <PATH>%s</PATH>", _filepath.absolute())


def _write_ini(content: str) -> None:
    # Resolved first: replacing a symlink would leave its target outdated.
    path = _filepath.resolve()

    # Outside Windows, os.replace would overwrite a read-only ini: opening it reports the error.
    path.open("a").close()

    # Written aside first: a failed write must not damage the ini.
    # The game loads only names that end in .ini.
    partial_path = path.with_name(path.name + ".partial")
    try:
        partial_path.write_text(content, encoding="utf-8")
        os.replace(partial_path, path)
    finally:
        partial_path.unlink(missing_ok=True)


def _target_run_lines(
    game: str, dump_rt: bool, force_dump_dds: bool, hide_targeted_parts: bool
) -> list[str]:
    rt_line = "{}run = CommandListRT".format("; " if not dump_rt else "")
    return [
        *([rt_line] if game in RENDER_TARGET_GAMES else []),
        "run = CommandListModel",
        "run = CommandListTexture.jpg.dds"
        if not force_dump_dds
        else "run = CommandListTexture.dds",
        *(["run = CommandListHide"] if hide_targeted_parts else []),
    ]


def _preset_commands(game: str, extra_options: str) -> str:
    return "".join(
        _append_extra_options(line, extra_options) + "\n"
        for line in _preset_text(game).splitlines()
    )


def _preset_text(game: str) -> str:
    rt_command = RT_PRESET_COMMAND if game in RENDER_TARGET_GAMES else ""
    return MODEL_PRESET_COMMAND + rt_command + TEXTURE_PRESET_COMMANDS


def _append_extra_options(line: str, extra_options: str) -> str:
    is_analyse_options = line.lstrip().startswith("analyse_options")
    return line + extra_options if is_analyse_options else line


def _shader_sections(
    captures: Sequence[CapturePoint],
    builtins: Sequence[BuiltinShader],
    model_hashes: Sequence[str],
    extra_options: str,
) -> str:
    # A hash can only have one section, and a built-in one dumps everything its captures would.
    builtin_hashes = {shader.shader_hash for shader in builtins}
    captures = [c for c in captures if c.shader_hash not in builtin_hashes]

    return _capture_sections(captures, model_hashes, extra_options) + "".join(
        _builtin_section(shader, extra_options) + "\n" for shader in builtins
    )


def _builtin_section(shader: BuiltinShader, extra_options: str) -> str:
    return "\n".join([
        f"[ShaderOverride{shader.section}]",
        f"hash = {shader.shader_hash}",
        "allow_duplicate_hash = overrule",
        _append_extra_options(f"analyse_options = {shader.dump_options}", extra_options),
        "",
    ])


def _capture_sections(
    captures: Sequence[CapturePoint], model_hashes: Sequence[str], extra_options: str
) -> str:
    # A hash can only have one section, and target hashes already have theirs.
    input_hashes = sorted({c.input_hash for c in captures} - set(model_hashes))
    filter_indices = dict.fromkeys(model_hashes, TARGET_FILTER_INDEX) | {
        input_hash: INPUT_FILTER_INDEX_BASE + i for i, input_hash in enumerate(input_hashes)
    }

    shaders: dict[str, list[CapturePoint]] = {}
    for capture in captures:
        shaders.setdefault(capture.shader_hash, []).append(capture)

    sections = [
        _shader_section(shader_hash, points, filter_indices, extra_options)
        for shader_hash, points in shaders.items()
    ] + [
        _input_section(input_hash, filter_indices[input_hash])
        for input_hash in input_hashes
    ]
    return "\n;----------TARGET SHADERS-----------\n" + "".join(s + "\n" for s in sections)


def _shader_section(
    shader_hash: str,
    captures: Sequence[CapturePoint],
    filter_indices: dict[str, int],
    extra_options: str,
) -> str:
    blocks: dict[tuple[str, int], frozenset[str]] = {}
    for capture in captures:
        condition = (capture.slot, filter_indices[capture.input_hash])
        blocks[condition] = blocks.get(condition, frozenset()) | capture.dump_options

    lines = [
        f"[ShaderOverrideCapture{shader_hash}]",
        f"hash = {shader_hash}",
        "allow_duplicate_hash = overrule",
    ]

    for (slot, filter_index), options in blocks.items():
        dump_options = " ".join(o for o in DUMP_OPTION_ORDER if o in options)
        lines += [
            f"if {slot} == {filter_index}",
            _append_extra_options(f"    analyse_options = {dump_options}", extra_options),
            "endif",
        ]

    return "\n".join(lines) + "\n"


def _input_section(input_hash: str, filter_index: int) -> str:
    return "\n".join([
        f"[TextureOverrideCaptureInput{input_hash}]",
        f"hash = {input_hash}",
        "match_priority = 0",
        f"filter_index = {filter_index}",
        "",
    ])


TARGETED = """
; AUTOGENERATED: DO NOT MANUALLY EDIT

[Includes]
include = ./Internal.ini

[Hunting]
hunting = 1
analyse_options = mono

[ShaderRegexEnableTargetedTextureOverrides]
shader_model = vs_4_0 vs_4_1 vs_5_0 vs_5_1
if !$costume_mods
    if vb0 == 70111102111
        checktextureoverride = vb0
    endif

    if vb2 == 70111102111
        checktextureoverride = vb2
    endif

    if ib == 70111102111
        checktextureoverride = ib
    endif
endif
"""

MODEL_PRESET_COMMAND = """
;----------PRESET COMMANDS----------
[CommandListModel]
analyse_options = dump_ib dump_vb txt buf

"""

RT_PRESET_COMMAND = """[CommandListRT]
analyse_options = dump_rt

"""

TEXTURE_PRESET_COMMANDS = """[CommandListTexture.jpg.dds]
analyse_options = dump_tex

[CommandListTexture.dds]
analyse_options = dump_tex dds
"""

# Frame analysis is set for the whole dumped frame, so no draw is missing from a dump.
# index_count is 0 for non-indexed and indirect draws, so those are never skipped.
HIDE_PRESET_COMMAND = """
[CommandListHide]
if hunting == 1 && !frame_analysis && index_count >= 6
    handling = skip
endif
"""

TARGET_MODEL_HEADER = """
;------------TARGET MODEL----------
"""

TEXT_PRINT = """
;-------------TEXT PRINT------------
[ResourceColorParams.White]
type = StructuredBuffer
array = 1
data = R32_FLOAT 1 1.00 1.00 1   0 0 0 0.8   1.0

[ResourceColorParams.Green]
type = StructuredBuffer
array = 1
data = R32_FLOAT 0 1.00 0.00 1   0 0 0 0.8   1.0

[ResourceColorParams.Red]
type = StructuredBuffer
array = 1
data = R32_FLOAT 1.00 0 0.00 1   0 0 0 0.8   1.0

[ResourceColorParams.YellowGreen]
type = StructuredBuffer
array = 1
data = R32_FLOAT 0.80 1 0.00 1   0 0 0 0.8   1.0

"""
