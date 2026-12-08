# View Swipe (Raster Curtain Compare)

A QGIS plugin for comparing two rasters the way ENVI's View Swipe does, but built around
"what actually changed" instead of only "which half am I looking at".

Drag a divider across the canvas to flip between two layers, while every pixel whose band
difference or NDVI difference exceeds your threshold is painted as a translucent hotspot.
A side panel keeps reporting the changed share and the maximum difference of the current
view, exports the change mask as a temporary vector layer in one click, and both ends of the
divider are labelled with the acquisition date and sensor read from the raster metadata.

## Features

- **Swipe curtain** - vertical or horizontal divider, draggable by the line or the round
  handle, Shift-click to place it anywhere on the canvas. Divider, handle, legend and date
  labels can be hidden for screenshots.
- **Change hotspots** - band difference (`A band - B band`, the two band numbers may differ)
  or NDVI difference (red / near infrared bands set per layer). Threshold decides what counts
  as changed. Two display modes: translucent colour blocks, or edge outlines only. Red means
  higher in A, blue means lower in A.
- **Live statistics and export** - changed pixel share, changed area, mean and maximum
  difference with the coordinates of the maximum, recomputed for the current canvas extent.
  One click polygonizes the mask into a temporary GeoPackage layer with `dn`, `area_m2`,
  `area_km2` and `px_count` fields.
- **Temporal metadata** - date, sensor, cloud cover, pixel size and CRS for both layers, read
  from GDAL and QGIS metadata with a file name fallback, shown at both ends of the divider
  and in a side-by-side table so the two dates never get mixed up.

The comparison is display only: nothing is resampled, reprojected to disk or written into
your project, except the temporary patch layer you ask for. Both layers are rendered with
your current canvas styling, so band combinations, stretching and transparency are respected.

## Install

From the QGIS plugin repository (once approved), or:

1. Download `view_swipe.1.0.0.zip` from the releases of this repository.
2. QGIS: Plugins > Manage and Install Plugins > Install from ZIP.
3. Restart QGIS, then enable **View Swipe (Raster Curtain Compare)**.
4. A toolbar button and a Raster menu entry open the panel.

Requires QGIS 3.22 or newer. Tested with QGIS 3.44 LTR on Windows, with Sentinel-2 and
Landsat 8/9 scenes in UTM and geographic CRS.

## Quick start

1. Load two rasters of the same area, ideally the same grid and CRS.
2. Open the panel, pick layer A and layer B.
3. Drag the white divider, or use the slider.
4. Tick *Change hotspots*, choose **NDVI difference**, red/NIR bands `3 / 4` for the demo
   data (Sentinel-2 uses `4 / 8`, Landsat 8/9 uses `4 / 5`), threshold `0.15`.
5. Read the changed share and maximum difference in section 4, export patches if you need
   them as a layer.

## How the numbers are defined

- `diff = A - B`. Positive: A is brighter/higher. Negative: B is higher.
- A pixel counts as *changed* when `|diff| >= threshold` and both bands have data (NoData is
  excluded, not counted as zero).
- *Changed share* = changed pixels / valid pixels inside the current canvas extent, both
  images resampled to the canvas grid (on-screen resolution, not the source resolution).
- *Changed area* = changed pixels x pixel area, only trustworthy when the layer CRS is
  projected and in metres; geographic CRS reports degrees based figures, so reproject first.
- Exported patches are cleaned with a 3x3 opening before polygonization, so isolated single
  pixels do not turn into sliver polygons.

## Licence

GNU General Public License v2.0 or later. See `LICENSE`.

Author: 李迎奥 (Li Ying'ao) - 3563271561@qq.com
