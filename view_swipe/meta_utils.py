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
"""meta_utils.py —— 读取图层时相 / 传感器等元数据。"""
import os
import re
import warnings

from qgis.core import QgsRasterLayer

from .qt_compat import swallow

_DATE_KEYS = [
    "ACQUISITION_DATE", "ACQUISITIONDATETIME", "ACQUISITION_TIME",
    "DATE_ACQUIRED", "SENSING_TIME", "CENTER_TIME", "PRODUCT_START_TIME",
    "SENSING_START", "TIFFTAG_DATETIME", "DATETIME", "TIMESTAMP",
    "DATETIME_UTC", "DATE",
]
_SENSOR_KEYS = [
    "SENSOR_ID", "SPACECRAFT_ID", "SATELLITE_ID", "SENSOR", "INSTRUMENT",
    "SATELLITE", "PLATFORM", "MISSION", "PRODUCT_TYPE", "SENSOR_TYPE",
]
_CLOUD_KEYS = ["CLOUD_COVER", "CLOUDCOVER", "CLOUD_PERCENT", "CLOUDY_PIXEL_PERCENTAGE"]

_DATE_RE = re.compile(
    r"((?:19|20)\d{2})\s*[-:/._年]?\s*(0[1-9]|1[0-2])\s*[-:/._月]?\s*"
    r"(0[1-9]|[12]\d|3[01])(?:[T\s](\d{2})[:.]?(\d{2}))?"
)
_FN_DATE_RES = [
    re.compile(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])"),
    re.compile(r"(20\d{2})[-_](0[1-9]|1[0-2])[-_](0[1-9]|[12]\d|3[01])"),
]
_SENSOR_FN = [
    (re.compile(r"S2[AB]", re.I), None),
    (re.compile(r"L[CEOT]0?[89]", re.I), None),
    (re.compile(r"Landsat", re.I), None),
    (re.compile(r"Sentinel-?\d?", re.I), None),
    (re.compile(r"GF[-_]?\d", re.I), None),
    (re.compile(r"CBERS", re.I), None),
    (re.compile(r"MODIS", re.I), None),
]


def _norm_date(text):
    m = _DATE_RE.search(str(text))
    if not m:
        return ""
    y, mo, d = m.group(1), m.group(2), m.group(3)
    hh, mm = m.group(4), m.group(5)
    out = "%s-%s-%s" % (y, mo, d)
    if hh and mm:
        out += " %s:%s" % (hh, mm)
    return out


def _gdal_metadata(layer):
    """尽力从 GDAL 元数据里挖出时相/传感器信息。"""
    out = {}
    try:
        from osgeo import gdal
    except ImportError:
        return out

    src = layer.source() or ""
    candidates = [src]
    if "|" in src:
        candidates.append(src.split("|")[0])
    # 去掉 QGIS 的 subdataset 前缀写法 latlon=...:path
    if ":" in src and src.lower().startswith(("gdal", "gtiff", "hdf", "netcdf")):
        candidates.append(src.split(":", 1)[-1].strip('"'))

    ds = None
    for c in candidates:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                ds = gdal.Open(c, gdal.GA_ReadOnly)
        except Exception:
            ds = None
        if ds is not None:
            break
    if ds is None:
        return out

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            sub = ds.GetSubDatasets()
    except Exception:
        sub = []
    if sub:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                ds2 = gdal.Open(sub[0][0], gdal.GA_ReadOnly)
            if ds2 is not None:
                ds = ds2
        except Exception as exc:
            swallow(exc)

    for dom in ("", "IMAGE_STRUCTURE", "xml:ESRI", "DERIVED_SUBDATASET", "L1B_METADATA"):
        try:
            items = ds.GetMetadata(dom) or {}
        except Exception:
            items = {}
        for k, v in items.items():
            key = k if not dom else "%s/%s" % (dom, k)
            out[key] = str(v)

    try:
        items = ds.GetMetadataItem("TIFFTAG_DATETIME")
        if items:
            out.setdefault("TIFFTAG_DATETIME", str(items))
    except Exception as exc:
        swallow(exc)
    return out


def _pick(md, keys):
    up = {str(k).upper(): v for k, v in md.items()}
    for k in keys:
        for uk, v in up.items():
            if uk.split("/")[-1] == k and str(v).strip():
                return str(v).strip()
    for k in keys:
        for uk, v in up.items():
            if k in uk and str(v).strip():
                return str(v).strip()
    return ""


def read_meta(layer):
    """返回字典：name / date / sensor / cloud / res / crs / size / extent / source / raw"""
    info = {
        "name": layer.name() if layer else "",
        "date": "", "sensor": "", "cloud": "",
        "res": "", "crs": "", "size": "", "extent": "", "source": "", "raw": {},
    }
    if layer is None:
        return info

    md = _gdal_metadata(layer)

    # 也把 QGIS 图层元数据并进来
    try:
        lmd = layer.metadata()
        for k in (lmd.identifier(), lmd.title(), lmd.abstract()):
            if k:
                md.setdefault("QGIS/%s" % str(k)[:20], str(k))
        for kw in lmd.keywords().keys():
            md.setdefault("QGIS_KEYWORD/%s" % kw, kw)
    except Exception as exc:
        swallow(exc)

    info["raw"] = md
    info["date"] = _norm_date(_pick(md, _DATE_KEYS))
    info["sensor"] = _pick(md, _SENSOR_KEYS)
    info["cloud"] = _pick(md, _CLOUD_KEYS)

    fname = os.path.basename(layer.source() or "")
    if not info["date"]:
        for rgx in _FN_DATE_RES:
            m = rgx.search(fname)
            if m:
                info["date"] = "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
                break
    if not info["sensor"]:
        for rgx, _ in _SENSOR_FN:
            m = rgx.search(fname)
            if m:
                info["sensor"] = m.group(0).upper()
                break

    try:
        if isinstance(layer, QgsRasterLayer):
            info["res"] = "%g × %g" % (layer.rasterUnitsPerPixelX(),
                                       layer.rasterUnitsPerPixelY())
            info["size"] = "%d × %d" % (layer.width(), layer.height())
        else:
            info["size"] = "%d 个要素" % layer.featureCount()
    except Exception as exc:
        swallow(exc)

    crs = layer.crs()
    info["crs"] = crs.authid() or crs.description() or "未知"
    try:
        info["extent"] = layer.extent().toString(3)
    except Exception as exc:
        swallow(exc)
    info["source"] = fname
    return info


def crs_is_metric(crs):
    """判断坐标系长度单位是否为米（用于把像元面积换算成 m²）。"""
    try:
        if crs is None or not crs.isValid():
            return False
        if crs.isGeographic():
            return False
        units = crs.mapUnits()
    except Exception:
        return False
    name = getattr(units, "name", None)
    if isinstance(name, str):
        return name.lower() in ("meters", "meter")
    try:
        return int(units) == 0  # QgsUnitTypes.DistanceMeters == 0
    except Exception:
        return False


def short_label(meta, fallback="图层"):
    """画在卷帘两端的短标签：名称 · 日期 · 传感器"""
    name = (meta.get("name") or fallback).strip()
    if len(name) > 26:
        name = name[:24] + "…"
    bits = [name]
    if meta.get("date"):
        bits.append(meta["date"])
    if meta.get("sensor"):
        bits.append(meta["sensor"])
    return "  ·  ".join(bits)
