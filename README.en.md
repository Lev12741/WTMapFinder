# WT Map Finder 1.3

[Русский](README.md) · **English**　|　[Download for Windows x64](https://github.com/Lev12741/WTMapFinder/releases/latest/download/WTMapFinder.exe) · [All releases](https://github.com/Lev12741/WTMapFinder/releases)

Measure the distance to a yellow squad marker in War Thunder. Place a marker and press **T**. The app locates your vehicle arrow, reads the grid scale and displays range and bearing. When it can identify the map, it also shows how far above or below your vehicle the marker lies.

![Overlay showing a straight-line range of 1,383 m and an elevation difference of +93 m](docs/overlay.png)

In this Northern India example, the horizontal distance is **1,380 m**. The marker is **93 m higher**, giving a straight-line distance of **1,383 m**. The height difference is a vertical component, so adding 93 m directly to the horizontal distance would overestimate the range.

## Download and setup

1. Download [**WTMapFinder.exe**](https://github.com/Lev12741/WTMapFinder/releases/latest/download/WTMapFinder.exe) from the latest release. This is the only file you need. No Python installation, source archive or separate heightmap download is required. The app reads terrain from an installed copy of the game.
2. Run the EXE. The main window opens with a sample. Click **Пример** (Example) to try a second image. **Открыть файл** (Open file) accepts a square minimap crop or a full screenshot.
3. In War Thunder, use **Fullscreen window**, **133% tactical map size** and metric units. Keep north at the top, the minimap at the bottom right of the primary display and the default yellow-and-white player arrow.
4. In the game controls, assign a key to place a yellow squad marker. You can use the same key for the marker and the measurement. The app waits 300 ms by default to let the marker appear.
5. Minimize the app and return to the game. Place the yellow marker and press **T**. One keypress is enough if you assigned both actions to that key. The overlay stays visible for **11 seconds**.

The desktop interface is in Russian. **По прямой** means straight-line range, **По карте** means horizontal range, **Перепад** is signed elevation difference, **Азимут** is bearing and **м/кл.** means metres per grid cell.

![Main window showing the detected player arrow, squad marker and elevation readings](docs/window.png)

## Changes from the original

This project builds on [Yonisen’s WarThunder_Map_Marker_Finder version 41](https://github.com/Yonisen/WarThunder_Map_Marker_Finder/tree/2e9a2fcb2f8e9fffec36d7fd58ca77f1fa2b9737). It retains the original YOLOv5 model, examples and grid letter templates. The detection pipeline, scale calculation and interface have been reworked.

| Task | Original | WT Map Finder 1.3 |
| --- | --- | --- |
| Starting a battle on a new map | Open calibration and enter the scale | Automatically read metres per cell on every measurement |
| Finding your vehicle | Neural network prediction | Also check the yellow outline and light centre of the arrow to reduce confusion with aircraft and diamonds |
| Measuring range | Horizontal map distance | Horizontal and straight-line distances when terrain is available |
| Installation | Set up Python and dependencies | Run one Windows x64 executable |

## Controls

| Key or button | Action |
| --- | --- |
| **T** | Measure range. By default, hotkeys work only while the War Thunder window is active. |
| **Ctrl+N** | Calibrate manually. Enter the number of metres printed on the scale bar. If grid labels are missing, first click both ends of the bar or two adjacent grid intersections on the same line. |
| **Авто** (Auto) | Resume automatic scale detection. After calibrating manually in game, use this when the map changes. |
| **Настройки → Предпросмотр** (Settings → Preview) | Preview the overlay. Settings include position, duration, transparency, capture delay, keyboard and mouse shortcuts, and terrain correction. |
| **Снять миникарту / Сохранить кадр** (Capture minimap / Save frame) | Check the capture area or save the original crop without the app's annotations. |

### Display resolution

The app detects the primary display resolution at startup. Nine capture profiles are available for the 133% minimap setting — 1366×768, 1440×900, 1680×1050, 1920×1080, 1920×1200, 2560×1440, 3440×1440, 3840×2160 and 5120×2880.

For other resolutions, the app estimates a square at the bottom right with a side length of about 42% of screen height. Click **Снять миникарту** to check that the whole map and scale bar fit. If cropped, open **Настройки**, clear **Автоматически по разрешению экрана** and enter the left offset, top offset and square side length in physical pixels. For example, at 3440×1440 the default values are **2835**, **835**, **605**. Click **Сохранить** (Save) and try another capture. Restart after changing resolution. Detection can be unreliable with very small or large icons.

## How it works

**1. Reading the grid scale.** The [scale reader](distance/rangefinder/scale.py) finds the black scale bar and compares the digits above it with local templates at several contrast thresholds. The grid labels a, e and g provide a measurement across multiple cells. The app checks that spacing against the length of the scale bar. If the labels are missing, it uses the bar alone. For instance, 225 m over 81 pixels gives 2.778 m per pixel. If the digits are ambiguous or the two measurements disagree, automatic mode rejects the reading. It never substitutes a stale value from a previous battle.

**2. Finding the vehicle and marker.** The [detector](distance/rangefinder/core.py) runs the model on the CPU through OpenCV, checks the shape and colour of the player arrow at the original resolution, compares detections on the original and mirrored images, and refines the centre of the marker ring. Multiplying the distance between pixel centres by metres per pixel gives horizontal distance. Bearing is measured clockwise from the top of the minimap. The percentages describe detection confidence.

**3. Matching the location.** The [terrain module](distance/rangefinder/terrain.py) suppresses bright icons, compares the screenshot with minimaps from the local game installation and verifies the match across multiple patches. For similar summer and winter variants, it also compares areas where their textures differ. The app converts both points into level coordinates using the estimated offset, scale and ground map bounds. This matters because the minimap can show only part of the full terrain grid.

**4. Computing elevation.** The [level reader](distance/rangefinder/terrain_data.py) decompresses the matching HM2 height grid. At each position it estimates ground elevation from the four surrounding samples using bilinear interpolation. It then calculates

```text
elevation difference = ground elevation at marker − ground elevation at vehicle
straight-line range = √(horizontal range² + elevation difference²)
```

A positive sign means the marker is higher. A negative sign means it is lower. The app rounds only the displayed values. At 1,109 m, a 15 m height difference adds about 10 cm, so both displayed distances can be identical.

> These are ground elevations. Bridges, roofs, gun and target height, obstructions and projectile trajectory are outside the calculation. A small marker position error on a steep slope can noticeably change the elevation estimate. Straight-line range alone cannot determine a sight setting.

## Troubleshooting

- **Only По карте appears.** Check the elevation option, arrow position and map orientation. If the match is uncertain, the arrow is at the edge or the files are unavailable, the app keeps the horizontal reading. The main window shows the reason.
- **Game installed elsewhere.** The app checks `%LOCALAPPDATA%\WarThunder` and the default Steam library under Program Files (x86). For other locations set the `WT_GAME_DIR` environment variable to the game folder containing `levels`, then restart the app.
- **Digits or arrow missing.** Move the cursor off the scale bar, wait for overlapping icons to separate and measure again. Use **Ctrl+N** if the scale still cannot be read.
- **Found a bug?** Include the display resolution, map size setting and game version in [an issue](https://github.com/Lev12741/WTMapFinder/issues). Check screenshots for personal information before posting.

### Local files and testing

The app processes screenshots locally and reads `levels/avg_*.bin` and `content/base/res/locations_maps.dxp.bin`. It does not modify game files or read game process memory. Settings and error logs are stored under `%LOCALAPPDATA%\WTMapFinder`. Images are saved to disk only on request.

Testing with game version 2.63.0.47 covered 61 HM2 grids. The matcher identified 61 of 61 test crops made from reference maps without game icons. This checks alignment. Live battle accuracy has not been measured. Game updates may affect support. Download the [HTML level inventory](https://github.com/Lev12741/WTMapFinder/releases/latest/download/WT-Terrain.html) and open it in a browser to inspect the tested files. The inventory is in Russian.

## Building from source and credits

Install Python 3.12 x64 and run `distance/Start.cmd`. The first run downloads dependencies into a local `.venv`. To test and build from the repository root in PowerShell, run

```powershell
cd distance
python install.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe build.py
```

The output is `distance/dist/WTMapFinder.exe`. Set `$env:WT_TEST_LEVELS = "1"` before running the tests to include two additional checks that require installed game levels.

- [Yonisen](https://github.com/Yonisen/WarThunder_Map_Marker_Finder) provided the original rangefinder and model. See the [YOLOv5 licence](distance/code/yolo5/LICENSE).
- [ShioUmiusi’s WT-MAP-ANALYZE](https://github.com/ShioUmiusi/WT-MAP-ANALYZE) informed the DBLD, HM2 and DxP2 readers. [Licence](distance/vendor/WT-MAP-ANALYZE-LICENSE.txt).
- [gszabi99’s War Thunder Datamine](https://github.com/gszabi99/War-Thunder-Datamine/tree/master/aces.vromfs.bin_u/levels) provided ground map bounds via `tankMapCoord0` and `tankMapCoord1` from version 2.63.0.48. [bounds.json](distance/vendor/bounds.json) pairs these with local grid parameters from 2.63.0.47.
- [oozextract 0.5.8](https://crates.io/crates/oozextract/0.5.8) handles decompression through a [Rust wrapper](distance/codec). The Windows x64 DLL is included. To rebuild from `distance`, run `cargo build --manifest-path codec/Cargo.toml --release` and copy `codec/target/release/terrain_codec.dll` into `vendor`. The packaged build treated oozextract's test-log dependency as development-only. [Third-party notices](distance/vendor/NOTICES.txt).

Independent community project. This is not an official Gaijin Entertainment product.
