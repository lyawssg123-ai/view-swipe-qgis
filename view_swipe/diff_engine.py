# -*- coding: utf-8 -*-
# Copyright (C) 2026 Li Ying'ao (李迎奥)
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.
"""
diff_engine.py —— 差异计算核心（不依赖界面，可单独测试）

约定：差值 diff = A - B（A 为卷帘左/上侧图层，B 为右/下侧图层）。
      正值表示 A 的像元值大于 B；负值表示 A 小于 B。
"""
import math
import os

import numpy as np
from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsProject,
)

from .qt_compat import swallow

NAN = float("nan")


def _build_dtype_map():
    """构建 Qgis 数据类型 -> numpy 类型映射。

    QGIS 3.22（Qt5 老式枚举）用 Qgis.Byte，3.30+ 用 Qgis.DataType.Byte，
    两种写法都在这里兜住，避免在老版本上一 import 就 AttributeError。
    """
    mapping = {}
    scope = getattr(Qgis, "DataType", None)
    for name, np_type in (
        ("Byte", np.uint8),
        ("UInt16", np.uint16),
        ("Int16", np.int16),
        ("UInt32", np.uint32),
        ("Int32", np.int32),
        ("Float32", np.float32),
        ("Float64", np.float64),
    ):
        for holder in (scope, Qgis):
            if holder is None:
                continue
            val = getattr(holder, name, None)
            if val is None:
                continue
            try:
                mapping[int(val)] = np_type
            except (TypeError, ValueError):
                pass
            break
    return mapping


_NP_BY_DATATYPE = _build_dtype_map()


# --------------------------------------------------------------------- 读取
def _extent_in_layer_crs(layer, extent, canvas_crs):
    """把画布坐标系下的范围转换成图层自身坐标系下的范围。"""
    if canvas_crs is None or layer.crs() == canvas_crs or not layer.crs().isValid():
        return extent
    try:
        tr = QgsCoordinateTransform(canvas_crs, layer.crs(), QgsProject.instance())
        return tr.transformBoundingBox(extent)
    except Exception:
        return extent


def read_window(layer, band, extent, width, height, canvas_crs=None):
    """按给定窗口读取一个波段的数组，返回 float32（无效值 = NaN）。"""
    if layer is None:
        return None
    dp = layer.dataProvider()
    if dp is None:
        raise RuntimeError("图层没有数据源：%s" % layer.name())
    nbands = dp.bandCount()
    band = int(band)
    if band < 1 or band > nbands:
        raise ValueError("波段号 %d 超出范围（图层共 %d 个波段）" % (band, nbands))

    lext = _extent_in_layer_crs(layer, extent, canvas_crs)
    if lext is None or lext.isEmpty() or lext.width() <= 0 or lext.height() <= 0:
        return None

    blk = dp.block(band, lext, int(max(1, width)), int(max(1, height)))
    if blk is None or not blk.isValid():
        return None

    h, w = blk.height(), blk.width()
    if h <= 0 or w <= 0:
        return None
    try:
        dt_key = int(blk.dataType())
    except (TypeError, ValueError):
        dt_key = blk.dataType()
    dtype = _NP_BY_DATATYPE.get(dt_key, np.float32)
    raw = blk.data()
    try:
        buf = bytes(raw)
    except TypeError:  # 某些版本返回 sip.voidptr
        buf = raw.data()
    arr = np.frombuffer(buf, dtype=dtype, count=w * h)
    if arr.size != w * h:
        return None
    arr = arr.reshape(h, w).astype(np.float32, copy=True)

    if blk.hasNoDataValue():
        nd = blk.noDataValue()
        try:
            ndf = float(nd)
        except (TypeError, ValueError):
            ndf = None
        if ndf is not None and not math.isnan(ndf):
            arr[np.isclose(arr, ndf, atol=1e-6)] = np.nan
    return arr


def _ndvi(layer, red_band, nir_band, extent, width, height, canvas_crs=None):
    red = read_window(layer, red_band, extent, width, height, canvas_crs)
    nir = read_window(layer, nir_band, extent, width, height, canvas_crs)
    if red is None or nir is None:
        return None
    denom = nir + red
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = (nir - red) / denom
    ndvi[denom == 0] = np.nan
    ndvi[~np.isfinite(ndvi)] = np.nan
    return np.clip(ndvi, -1.0, 1.0)


def compute_diff(layer_a, layer_b, extent, width, height, canvas_crs=None,
                 mode="band", band_a=1, band_b=1,
                 red_a=3, nir_a=4, red_b=3, nir_b=4):
    """返回 (diff 数组, arr_a, arr_b)；任一失败返回 (None, None, None)。"""
    if mode == "ndvi":
        arr_a = _ndvi(layer_a, red_a, nir_a, extent, width, height, canvas_crs)
        arr_b = _ndvi(layer_b, red_b, nir_b, extent, width, height, canvas_crs)
    else:
        arr_a = read_window(layer_a, band_a, extent, width, height, canvas_crs)
        arr_b = read_window(layer_b, band_b, extent, width, height, canvas_crs)

    if arr_a is None or arr_b is None:
        return None, arr_a, arr_b
    if arr_a.shape != arr_b.shape:
        h = min(arr_a.shape[0], arr_b.shape[0])
        w = min(arr_a.shape[1], arr_b.shape[1])
        arr_a = arr_a[:h, :w]
        arr_b = arr_b[:h, :w]
    diff = arr_a - arr_b
    diff[~np.isfinite(diff)] = np.nan
    return diff, arr_a, arr_b


# --------------------------------------------------------------------- 统计
def diff_statistics(diff, threshold, extent, canvas_crs=None, crs_is_metric=None):
    """统计变化情况，返回字典。"""
    out = {
        "n_valid": 0, "n_changed": 0, "ratio": 0.0,
        "mean": float("nan"), "max_abs": float("nan"),
        "max_value": float("nan"), "max_pos": None,
        "min_value": float("nan"), "max_positive": float("nan"),
        "max_negative": float("nan"), "area": float("nan"),
        "pixel_area": float("nan"), "rows": 0, "cols": 0,
    }
    if diff is None or diff.size == 0:
        return out

    rows, cols = diff.shape
    out["rows"], out["cols"] = rows, cols
    valid = np.isfinite(diff)
    n_valid = int(valid.sum())
    out["n_valid"] = n_valid
    if n_valid == 0:
        return out

    vals = diff[valid]
    out["mean"] = float(vals.mean())
    out["min_value"] = float(vals.min())
    out["max_positive"] = float(vals.max())
    out["max_negative"] = float(vals.min())

    absdiff = np.abs(diff)
    changed = valid & (absdiff >= float(threshold))
    n_changed = int(changed.sum())
    out["n_changed"] = n_changed
    out["ratio"] = n_changed / float(n_valid)

    safe = np.where(valid, absdiff, -1.0)
    idx = int(np.argmax(safe))
    r, c = divmod(idx, cols)
    out["max_abs"] = float(safe[r, c])
    out["max_value"] = float(diff[r, c])
    if extent is not None and not extent.isEmpty():
        px = extent.width() / float(cols)
        py = extent.height() / float(rows)
        out["pixel_area"] = px * py
        out["max_pos"] = (extent.xMinimum() + (c + 0.5) * px,
                          extent.yMaximum() - (r + 0.5) * py)
        if crs_is_metric:
            out["area"] = out["pixel_area"] * n_changed
    return out


# ----------------------------------------------------------------- 转成图像
def _erode(mask, iterations=1):
    out = mask.copy()
    for _ in range(max(1, int(iterations))):
        p = np.pad(out, 1, mode="constant", constant_values=False)
        out = (p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1]
               & p[1:-1, :-2] & p[1:-1, 2:])
    return out


def _dilate(mask, iterations=1):
    out = mask.copy()
    for _ in range(max(1, int(iterations))):
        p = np.pad(out, 1, mode="constant", constant_values=False)
        out = (p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1]
               | p[1:-1, :-2] | p[1:-1, 2:])
    return out


def clean_mask(mask, iterations=1):
    """形态学开运算：去掉孤立噪点，保持图斑形状基本不变。"""
    if mask is None or not mask.any():
        return mask
    return _dilate(_erode(mask, iterations), iterations)


def diff_to_rgba(diff, threshold, alpha_max=170, vmax=None, only_edge=False):
    """把差值数组转成 RGBA uint8 数组（H, W, 4）。

    正差值 -> 红色，负差值 -> 蓝色，透明度随差值大小递增；
    低于阈值的像元完全透明。only_edge=True 时只保留变化区边界（白色高亮）。
    """
    if diff is None or diff.size == 0:
        return None
    h, w = diff.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    valid = np.isfinite(diff)
    if not valid.any():
        return rgba

    vals = diff[valid]
    if vmax is None or not np.isfinite(vmax) or vmax <= 0:
        vmax = float(np.percentile(np.abs(vals), 98))
        if not np.isfinite(vmax) or vmax <= 0:
            vmax = float(np.abs(vals).max()) or 1.0

    mag = np.clip(np.abs(np.where(valid, diff, 0.0)) / vmax, 0.0, 1.0)
    mask = valid & (np.abs(np.where(valid, diff, 0.0)) >= float(threshold))

    alpha = np.clip(60 + mag * (alpha_max - 60), 0, 255).astype(np.uint8)
    alpha[~mask] = 0

    pos = np.where(valid, diff, 0.0) > 0
    rgba[..., 0] = np.where(pos, 235, 45).astype(np.uint8)
    rgba[..., 1] = np.where(pos, 60, 105).astype(np.uint8)
    rgba[..., 2] = np.where(pos, 60, 235).astype(np.uint8)
    rgba[..., 3] = alpha

    if only_edge and mask.any():
        edge = mask & ~_erode(mask, 1)
        rgba[..., 0][edge] = 255
        rgba[..., 1][edge] = 255
        rgba[..., 2][edge] = 255
        rgba[..., 3][edge] = 235
        # 边界内部也留一点色
        rgba[..., 3][mask & ~edge] = (alpha[mask & ~edge] * 0.35).astype(np.uint8)
    return rgba


def rgba_to_qimage(rgba):
    """numpy RGBA -> QImage（深拷贝，调用后数组可释放）。"""
    from .qt_compat import QImage
    if rgba is None:
        return None
    h, w, _ = rgba.shape
    data = np.ascontiguousarray(rgba).tobytes()
    img = QImage(data, w, h, 4 * w, QImage.Format_RGBA8888)
    return img.copy()


def make_heat_image(diff, threshold, alpha_max=170, vmax=None, only_edge=False):
    return rgba_to_qimage(diff_to_rgba(diff, threshold, alpha_max, vmax, only_edge))


# ------------------------------------------------------------- 图斑矢量化
def polygonize_mask(mask, extent, canvas_crs, out_path, min_area_px=4):
    """把布尔掩膜矢量化成面图层（GeoPackage），返回要素数量。

    mask: 二维 bool 数组（True = 变化）
    extent: 画布坐标系下的范围
    """
    from osgeo import gdal, ogr, osr

    gdal.UseExceptions()
    h, w = mask.shape
    if h < 2 or w < 2:
        return 0

    mem = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Byte)
    gt = (extent.xMinimum(), extent.width() / float(w), 0.0,
          extent.yMaximum(), 0.0, -extent.height() / float(h))
    mem.SetGeoTransform(gt)

    wkt = canvas_crs.toWkt() if canvas_crs is not None and canvas_crs.isValid() else ""
    if wkt:
        mem.SetProjection(wkt)

    band = mem.GetRasterBand(1)
    band.WriteArray(mask.astype(np.uint8))
    band.SetNoDataValue(0)

    if os.path.exists(out_path):
        try:
            os.remove(out_path)
        except OSError:
            out_path = out_path.replace(".gpkg", "_%d.gpkg" % os.getpid())

    srs = osr.SpatialReference()
    if wkt:
        srs.ImportFromWkt(wkt)
        try:
            srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        except Exception as exc:
            swallow(exc)

    drv = ogr.GetDriverByName("GPKG")
    vds = drv.CreateDataSource(out_path)
    layer = vds.CreateLayer("change_patches", srs, ogr.wkbPolygon)
    fd = ogr.FieldDefn("dn", ogr.OFTInteger)
    layer.CreateField(fd)
    layer.CreateField(ogr.FieldDefn("area_m2", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("area_km2", ogr.OFTReal))
    layer.CreateField(ogr.FieldDefn("px_count", ogr.OFTInteger))

    gdal.Polygonize(band, band, layer, 0, [], callback=None)

    # 去掉碎屑多边形，并写入面积
    layer.ResetReading()
    to_delete = []
    pix_area = (gt[1] * abs(gt[5]))
    for feat in layer:
        geom = feat.GetGeometryRef()
        if geom is None:
            to_delete.append(feat.GetFID())
            continue
        a = geom.Area()
        if pix_area > 0 and a < pix_area * max(1, min_area_px):
            to_delete.append(feat.GetFID())
            continue
        feat.SetField("area_m2", a)
        feat.SetField("area_km2", a / 1e6)
        feat.SetField("px_count", int(round(a / pix_area)) if pix_area > 0 else 0)
        layer.SetFeature(feat)
    for fid in to_delete:
        layer.DeleteFeature(fid)

    layer.SyncToDisk()
    vds = None
    mem = None

    try:
        check = ogr.Open(out_path)
        n = check.GetLayer(0).GetFeatureCount() if check else 0
        check = None
        return int(n)
    except Exception:
        return 0


def make_temp_path(prefix="view_swipe", suffix=".gpkg"):
    import tempfile
    import time
    base = tempfile.gettempdir()
    return os.path.join(base, "%s_%s%s" % (prefix, time.strftime("%Y%m%d_%H%M%S"), suffix))
