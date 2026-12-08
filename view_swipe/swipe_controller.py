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
"""swipe_controller.py —— 卷帘业务控制：双图层渲染、差异计算、交互拖动、图斑导出。"""
import numpy as np
from qgis.core import (
    QgsMapRendererSequentialJob,
    QgsMapSettings,
    QgsProject,
    QgsRectangle,
    QgsVectorLayer,
    QgsFillSymbol,
    QgsMessageLog,
)
from qgis.PyQt.QtCore import QEvent, QObject, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor

from . import diff_engine, meta_utils
from .qt_compat import qgis_level, swallow
from .swipe_overlay import SwipeOverlay

HANDLE_TOLERANCE = 10  # 分割线附近多少像素内可以拖动


class SwipeController(QObject):

    statsReady = pyqtSignal(dict)
    metaReady = pyqtSignal(dict, dict)
    fractionChanged = pyqtSignal(float)
    statusMessage = pyqtSignal(str)
    busyChanged = pyqtSignal(bool)

    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.overlay = SwipeOverlay(canvas)
        self.overlay.setGeometry(canvas.viewport().rect())
        self.overlay.hide()

        self.layer_a = None
        self.layer_b = None

        # 参数
        self.mode = "band"
        self.band_a = 1
        self.band_b = 1
        self.red_a, self.nir_a = 3, 4
        self.red_b, self.nir_b = 3, 4
        self.threshold = 0.1
        self.heat_enabled = False
        self.heat_alpha = 170
        self.only_edge = False
        self.show_line = True
        self.show_labels = True
        self.transparent_bg = False
        self.auto_refresh = True

        self._jobs = {}
        self._retired = []
        self._gen = 0
        self._dragging = False
        self._active = False
        self._last_image_key = None
        self._diff = None
        self._diff_extent = None
        self._diff_meta = (None, None)
        self._vmax = None

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(160)
        self._render_timer.timeout.connect(self.refresh)

        self._diff_timer = QTimer(self)
        self._diff_timer.setSingleShot(True)
        self._diff_timer.setInterval(220)
        self._diff_timer.timeout.connect(self._compute_diff)

    # ------------------------------------------------------------- 生命周期
    def start(self):
        if self._active:
            return
        self._active = True
        self.overlay.show()
        self.overlay.raise_()
        self.canvas.viewport().installEventFilter(self)
        try:
            self.canvas.extentChanged.connect(self._on_extent_changed)
        except Exception as exc:
            swallow(exc)
        self.refresh()

    def stop(self):
        self._active = False
        self._dragging = False
        self._cancel_jobs()
        self._render_timer.stop()
        self._diff_timer.stop()
        try:
            self.canvas.extentChanged.disconnect(self._on_extent_changed)
        except Exception as exc:
            swallow(exc)
        try:
            self.canvas.viewport().removeEventFilter(self)
        except Exception as exc:
            swallow(exc)
        self.overlay.clear()
        self.overlay.hide()

    def dispose(self):
        """插件卸载时调用，彻底销毁覆盖层。"""
        self.stop()
        try:
            self.overlay.setParent(None)
            self.overlay.deleteLater()
        except Exception as exc:
            swallow(exc)

    def set_layers(self, layer_a, layer_b):
        self.layer_a = layer_a
        self.layer_b = layer_b
        # 画布尚未确定坐标系时（例如刚打开工程），用 A 层坐标系兜底
        try:
            if not self.canvas.mapSettings().destinationCrs().isValid() and layer_a is not None:
                self.canvas.setDestinationCrs(layer_a.crs())
        except Exception as exc:
            swallow(exc)
        self._last_image_key = None
        if self._active:
            self.refresh()

    def _work_crs(self):
        """当前计算所用的坐标系（画布坐标系，无效时退回图层/工程坐标系）。"""
        try:
            crs = self.canvas.mapSettings().destinationCrs()
            if crs is not None and crs.isValid():
                return crs
        except Exception:
            crs = None
        for cand in (self.layer_a.crs() if self.layer_a else None,
                     QgsProject.instance().crs()):
            try:
                if cand is not None and cand.isValid():
                    return cand
            except Exception as exc:
                swallow(exc)
        return crs

    def set_orientation(self, vertical):
        self.overlay.vertical = bool(vertical)
        self.overlay.update()

    def set_fraction(self, frac):
        self.overlay.fraction = min(max(float(frac), 0.0), 1.0)
        self.overlay.update()

    def _on_extent_changed(self):
        if self.auto_refresh:
            self._render_timer.start()

    def _schedule_diff(self):
        self._diff_timer.start()

    # ------------------------------------------------------------------ 渲染
    def refresh(self):
        if not self._active:
            return
        self.overlay.setGeometry(self.canvas.viewport().rect())
        self._render()
        self._schedule_diff()

    def _image_key(self):
        ext = self.canvas.extent()
        size = self.canvas.mapSettings().outputSize()
        a_id = self.layer_a.id() if self.layer_a else ""
        b_id = self.layer_b.id() if self.layer_b else ""
        return (ext.toString(6), size.width(), size.height(), a_id, b_id, self.transparent_bg)

    def _cancel_jobs(self):
        for job in list(self._jobs.values()):
            try:
                job.cancel()
            except Exception as exc:
                swallow(exc)
        self._jobs = {}

    def _render(self):
        if self.layer_a is None or self.layer_b is None:
            self.overlay.clear()
            return
        key = self._image_key()
        if key == self._last_image_key:
            self.overlay.update()
            return
        self._last_image_key = key

        self._gen += 1
        gen = self._gen
        self._cancel_jobs()
        self.busyChanged.emit(True)

        for tag, layer in (("a", self.layer_a), ("b", self.layer_b)):
            ms = QgsMapSettings(self.canvas.mapSettings())
            ms.setLayers([layer])
            try:
                if not ms.destinationCrs().isValid():
                    ms.setDestinationCrs(self._work_crs())
            except Exception as exc:
                swallow(exc)
            bg = QColor(0, 0, 0, 0) if self.transparent_bg else QColor(255, 255, 255, 255)
            ms.setBackgroundColor(bg)
            job = QgsMapRendererSequentialJob(ms)
            job.finished.connect(lambda t=tag, g=gen: self._on_job_done(t, g))
            self._jobs[tag] = job
            job.start()

    def _on_job_done(self, tag, gen):
        if gen != self._gen:
            return
        job = self._jobs.pop(tag, None)
        if job is None:
            return
        try:
            raw = job.renderedImage()
            img = raw.copy() if raw is not None else None
        except Exception:
            img = None
        # 任务对象先留一手，避免在 finished 回调里析构正在收尾的渲染任务
        self._retired.append(job)
        while len(self._retired) > 4:
            self._retired.pop(0)
        if img is not None and not img.isNull():
            if tag == "a":
                self.overlay.set_images(img_a=img)
            else:
                self.overlay.set_images(img_b=img)
        if not self._jobs:
            self.busyChanged.emit(False)

    # ------------------------------------------------------------------ 差异
    def _grid_size(self, max_px=700):
        extent = self.canvas.extent()
        if extent is None or extent.isEmpty() or extent.width() <= 0:
            return 1, 1
        vw = max(60, self.canvas.viewport().width())
        w = int(min(max_px, vw))
        h = int(round(w * extent.height() / extent.width()))
        h = max(30, min(h, 1600))
        return w, h

    def _compute_diff(self):
        if not self._active or self.layer_a is None or self.layer_b is None:
            return
        extent = self.canvas.extent()
        if extent is None or extent.isEmpty():
            return
        crs = self._work_crs()
        w, h = self._grid_size()
        try:
            diff, _, _ = diff_engine.compute_diff(
                self.layer_a, self.layer_b, extent, w, h, crs,
                mode=self.mode, band_a=self.band_a, band_b=self.band_b,
                red_a=self.red_a, nir_a=self.nir_a, red_b=self.red_b, nir_b=self.nir_b)
        except Exception as exc:  # 读块失败（图层损坏 / 波段不对）
            self.statusMessage.emit("差异计算失败：%s" % exc)
            diff = None

        self._diff = diff
        self._diff_extent = QgsRectangle(extent)

        is_metric = meta_utils.crs_is_metric(crs)
        stats = diff_engine.diff_statistics(diff, self.threshold, extent, crs, is_metric)
        self._vmax = None
        if diff is not None:
            vals = diff[np.isfinite(diff)]
            if vals.size:
                v = float(np.percentile(np.abs(vals), 98))
                self._vmax = v if v > 0 else None
        stats["vmax"] = self._vmax
        stats["metric_crs"] = is_metric
        stats["extent_text"] = extent.toString(2)
        stats["threshold"] = self.threshold
        stats["mode"] = self.mode

        if self.heat_enabled and diff is not None:
            if stats.get("rows", 0) > 0:
                img = diff_engine.make_heat_image(
                    diff, self.threshold, self.heat_alpha, self._vmax, self.only_edge)
                self.overlay.heat_img = img
        else:
            self.overlay.heat_img = None
        self.overlay.heat_enabled = bool(self.heat_enabled and self.overlay.heat_img is not None)
        self.overlay.heat_opacity = 1.0
        self.overlay.update()
        self.statsReady.emit(stats)

        meta_a = meta_utils.read_meta(self.layer_a)
        meta_b = meta_utils.read_meta(self.layer_b)
        self.overlay.label_a = "A  " + meta_utils.short_label(meta_a)
        self.overlay.label_b = "B  " + meta_utils.short_label(meta_b)
        self.overlay.update()
        self.metaReady.emit(meta_a, meta_b)

    def refresh_diff(self):
        self._schedule_diff()

    def update_heat(self):
        """只重画热区（阈值/透明度变化），不重新渲染底图。"""
        if self._diff is not None and self.heat_enabled:
            img = diff_engine.make_heat_image(
                self._diff, self.threshold, self.heat_alpha, self._vmax, self.only_edge)
            self.overlay.heat_img = img
            self.overlay.heat_enabled = img is not None
        else:
            self.overlay.heat_enabled = False
        self.overlay.update()

    # ------------------------------------------------------------------ 导出
    def export_patches(self, max_px=1800):
        if self.layer_a is None or self.layer_b is None:
            return None, 0, "请先选择两个栅格图层"
        extent = self.canvas.extent()
        crs = self._work_crs()
        vw = max(200, self.canvas.viewport().width() * 2)
        w = int(min(max_px, vw))
        h = max(30, int(round(w * extent.height() / max(extent.width(), 1e-9))))

        self.busyChanged.emit(True)
        try:
            diff, _, _ = diff_engine.compute_diff(
                self.layer_a, self.layer_b, extent, w, h, crs,
                mode=self.mode, band_a=self.band_a, band_b=self.band_b,
                red_a=self.red_a, nir_a=self.nir_a, red_b=self.red_b, nir_b=self.nir_b)
        except Exception as exc:
            self.busyChanged.emit(False)
            return None, 0, "差异计算失败：%s" % exc

        if diff is None:
            self.busyChanged.emit(False)
            return None, 0, "无法读取影像像元，导出中止"

        mask = np.isfinite(diff) & (np.abs(diff) >= float(self.threshold))
        mask = diff_engine.clean_mask(mask, 1)
        n_px = int(mask.sum())
        if n_px == 0:
            self.busyChanged.emit(False)
            return None, 0, "当前阈值下没有变化像元，请调低阈值"

        path = diff_engine.make_temp_path("change_patches")
        try:
            count = diff_engine.polygonize_mask(mask, extent, crs, path)
        except Exception as exc:
            self.busyChanged.emit(False)
            return None, 0, "矢量化失败：%s" % exc
        finally:
            self.busyChanged.emit(False)

        if count <= 0:
            return None, 0, "变化像元太小且分散，没有生成有效图斑"

        name = "变化图斑 A-B %s" % (self.mode.upper() if self.mode == "ndvi" else "B%d-B%d" % (
            self.band_a, self.band_b))
        layer = QgsVectorLayer(path, name, "ogr")
        if not layer.isValid():
            return None, 0, "临时图层加载失败：%s" % path
        try:
            sym = QgsFillSymbol.createSimple({
                "color": "255,90,60,40",
                "outline_color": "220,40,30,255",
                "outline_width": "0.6",
            })
            layer.renderer().setSymbol(sym)
        except Exception as exc:
            swallow(exc)
        layer.reload()
        QgsProject.instance().addMapLayer(layer)
        QgsMessageLog.logMessage(
            "变化图斑已导出：%s（%d 个要素）" % (path, count),
            "ViewSwipe", qgis_level("Info"))
        return layer, count, path

    # ------------------------------------------------------------------ 交互
    def _near_handle(self, pos):
        rect = self.overlay.rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return False
        if self.overlay.vertical:
            line = rect.width() * self.overlay.fraction
            return abs(pos.x() - line) <= HANDLE_TOLERANCE
        line = rect.height() * self.overlay.fraction
        return abs(pos.y() - line) <= HANDLE_TOLERANCE

    @staticmethod
    def _ev_pos(ev):
        if hasattr(ev, "position"):
            try:
                return ev.position().toPoint()
            except Exception as exc:
                swallow(exc)
        return ev.pos()

    def eventFilter(self, obj, ev):
        if obj is not self.canvas.viewport():
            return False
        try:
            return self._handle_canvas_event(ev)
        except Exception as exc:  # 事件过滤里抛异常会让整个程序崩掉
            try:
                QgsMessageLog.logMessage("卷帘事件处理异常：%s" % exc, "ViewSwipe",
                                         qgis_level("Warning"))
            except Exception as exc:
                swallow(exc)
            return False

    def _handle_canvas_event(self, ev):
        etype = ev.type()

        if etype == QEvent.Resize:
            self.overlay.setGeometry(self.canvas.viewport().rect())
            if self.auto_refresh:
                self._render_timer.start()
            return False

        if etype == QEvent.MouseButtonPress:
            try:
                left = ev.button() == 1  # Qt.LeftButton
            except Exception:
                left = False
            shift = bool(ev.modifiers() & 0x02000000)  # Qt.ShiftModifier
            if left and (self._near_handle(self._ev_pos(ev)) or shift):
                self._dragging = True
                self._apply_pos(self._ev_pos(ev))
                return True

        elif etype == QEvent.MouseMove and self._dragging:
            self._apply_pos(self._ev_pos(ev))
            return True

        elif etype == QEvent.MouseButtonRelease and self._dragging:
            self._dragging = False
            return True

        return False

    def _apply_pos(self, pos):
        rect = self.overlay.rect()
        if self.overlay.vertical:
            frac = pos.x() / float(max(1, rect.width()))
        else:
            frac = pos.y() / float(max(1, rect.height()))
        self.set_fraction(frac)
        self.fractionChanged.emit(self.overlay.fraction)
