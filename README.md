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
4. Press the history button in the address bar, left of the folder button, to load the newest dump.
5. Press "Extract".

Generate traces each hash through the 5 newest frame analysis folders that have a log.txt. If a recent dump already contains the hashes, Generate uses it to make the new dump smaller.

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
