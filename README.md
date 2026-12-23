# Collect Script with GUI

Used to extract model data from 3dmigoto generated frame dumps for certain anime games. Check out [3DMigoto Hunting & Dumping Tutorial](https://leotorrez.github.io/modding/guides/hunting) for a quick guide.

## Requirements
- **Python >= 3.9**
- texconv.exe (included in modules directory)
- texdiag.exe (included in modules directory)

> [!WARNING]
> texconv.exe and texdiag.exe are used to convert and inspect .dds file types, and are included in the modules directory. If you're concerned about having unknown .exe bundled in which is a very valid concern, feel free to delete and grab them yourself from Microsoft DirectX's official repo here https://github.com/microsoft/DirectXTex/releases/tag/jun2024

## How to run

Dowload zip and extract. Either double click `launch.bat` to automatically find the latest python version available and run the app using it or manually run `collect.py` with python.

## Texture presets

Texture specs describe one kind of texture, and a preset picks textures with rules. Open the "Texture presets" button in the game's settings tab to edit both, in the "Presets" and "Texture specs" views. Edits take effect as you make them, and each one is saved to config.json right away.

A texture spec has a type (such as `Diffuse`), formats (patterns with `*` and `?`, such as `BC7*`, matched case-insensitively; empty matches any), an extension (`dds`, `jpg` or any), and inclusive bounds for width, height and mips. Several specs may share a type, or be identical. A spec used by a preset cannot be deleted.

A preset is a list of rules, applied from top to bottom. A rule picks one spec and may set:
- **Slots**: `2` and `t2` both mean slot 2. Empty means any slot. Among the matches, the earliest listed slot wins, then the largest by pixel area.
- **Depends on**: other rules which must also match. Rules of different types must all match; of several rules of one type, any one is enough.
- **Incompatible with**: the two rules never apply together, and the higher one in the list wins. The entry is stored on both rules.

A rule whose type is already picked is skipped, so a later rule of that type is a fallback. Rules which could never apply, because they need two incompatible rules, are ignored. A rule whose Depends on is not met is dropped, and the rules which lost to an incompatible one are then considered again.

Example, with the rules 1 Diffuse t3; 2 LightMap t5; 3 MaterialMap t6, depends on 2; 4 MaterialMap t7; 5 LightMap t6, depends on 4:
- LightMap in t5 and MaterialMap in t6: rules 1, 2 and 3 apply. Rules 4 and 5 are skipped, as their types are already picked.
- LightMap in t6 and MaterialMap in t7, nothing in t5: rule 3 first picks the texture in t6, as its formats and sizes fit too, but it is dropped because rule 2 did not match. This frees t6 and the type `MaterialMap`, so rules 1, 4 and 5 apply.

In the texture picker, the "Preset" dropdown chooses a preset; "None" turns presets off. The active preset is applied when the picker opens and when you switch presets, and each pick takes the type of its spec. Only one texture per type is picked. You can still change the selection by hand. Textures picked by hand are kept, and preset picks which would use their slot or type are left out.

Rules run on each draw call of a component part separately, and the picks come from the one draw call where the most rules match. On a tie, the draw call that the picker shows first without a preset wins, then the lowest draw ID. The picker opens the part on the draw call that was used, unless you chose another one. Bleed textures are skipped when "Ignore textures left over from other draws that this draw's shader does not seem to use (texture bleed)" is on.

A preset name must be unique, not empty, and not `None` in any letter case. Presets saved before texture specs existed are converted on first start; the original config is kept as `config.before-texture-specs.json`. Invalid specs, presets and rules are dropped on load, after the original file is copied to `config.invalid-presets.json`.

## Targeted dumps

A targeted dump is a frame analysis that dumps only the draws of the chosen meshes and their own skinning and shape key passes.

Setup:
1. Enable "Enable Targeted Frame Analysis" in the General tab of the settings.
2. Install the connector with "Install connector .ini" in the same tab. Select the 3dmigoto Mods folder in the window that opens.
3. Click the folder button in the address bar ("Select Frame Analysis Folder"). Pick a frame analysis folder, or the 3dmigoto folder (the one with d3dx.ini) that holds the `FrameAnalysis-*` folders.

To take a targeted dump:
1. Paste the hashes into the component list (IB, Draw VB or Blend VB).
2. Press "Generate" in the "Targeted Frame Analysis" section.
3. In game, press F10 to reload, then F8 to dump, with the character visible and mods off.
4. Only if you chose a folder with the folder button since the app started: press the history button in the address bar, left of the folder button, to load the newest dump. Otherwise "Extract" finds it by itself.
5. Press "Extract".

Generate traces each hash through the 5 newest frame analysis folders that have a log.txt. If a recent dump already contains the hashes, Generate uses it to make the new dump smaller.

"Hide targeted parts" makes the game skip drawing the added meshes while hunting is on, so the parts still visible are the ones not added yet. They are drawn again during a frame analysis, so dumps still contain them. Draws with fewer than 6 indices, non-indexed draws and indirect draws are never skipped.

Limits:
- Each matched buffer or texture is dumped whole.
- If a hash is not found, for example before the first frame analysis, the ini also dumps every shader in a built-in list of skinning and shape key shaders for the game.
- Skinning passes of other meshes that use the same input buffer are dumped too.
- "Dump render targets" adds extra space. For ZZZ, HSR and HI3 it helps the texture picker choose the draw call it shows first. GI picks textures by draw ID alone, so the option has no effect on GI. A pass whose UAV output is read for positions dumps render targets even when it is off, in every game.

## Thanks to the direct and indirect contributions of
- [**SilentNightSound**](https://github.com/SilentNightSound/): None of this would've been possible without the [original collect script](https://github.com/SilentNightSound/GI-Model-Importer/blob/main/Tools/genshin_3dmigoto_collect.py) written by Silent (and GIMI obviously).
- [**SinsOfSeven**](https://github.com/SinsOfSeven/): Targeted Dumping/Analysis pioneer
- [**Gustav0**](https://github.com/Seris0/): Huge help testing
- [**Satan1c**](https://github.com/Satan1c): [Guide](https://leotorrez.github.io/modding/guides/hunting) writing
- [**LeoMods**](https://github.com/leotorrez/): XXMI Tools and [Guide website](https://leotorrez.github.io/modding/) writing
- [**DarkStarSword**](https://github.com/DarkStarSword), [**Bo3b**](https://github.com/bo3b), and Chiri: 3DMigoto authors

<div>
    <img src='resources/images/icons/Sucrose.png'/>
    <img src='resources/images/icons/Fofo.png'/>
    <img src='resources/images/icons/Corin.png'/>
    <img src='resources/images/icons/Mobius.png'/>
</div>
