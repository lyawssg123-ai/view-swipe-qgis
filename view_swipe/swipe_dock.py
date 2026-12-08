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
"""swipe_dock.py —— 卷帘对比面板。"""
from qgis.core import QgsProject, QgsRasterLayer
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSlider, QSpinBox, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .qt_compat import QHeaderView, QSizePolicy, QTableWidget, Qt


def _fmt_area(area_m2):
    if area_m2 is None:
        return "—"
    try:
        a = float(area_m2)
    except (TypeError, ValueError):
        return "—"
    if a != a:  # NaN
        return "—"
    if a >= 1e6:
        return "%.3f km²" % (a / 1e6)
    if a >= 1e4:
        return "%.2f 万 m²" % (a / 1e4)
    return "%.0f m²" % a


class SwipeDock(QgsDockWidget):

    closedByUser = pyqtSignal()

    def __init__(self, iface, controller, parent=None):
        super().__init__("View Swipe 卷帘对比", parent)
        self.setObjectName("ViewSwipeDock")
        self.iface = iface
        self.controller = controller
        self._syncing = False
        self._orient_sync = False

        self._build_ui()
        self._connect()
        self.populate_layers()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        # ---------------- 图层
        gb_layer = QGroupBox("1 · 选择两期影像")
        g = QGridLayout(gb_layer)
        g.setColumnStretch(1, 1)
        g.addWidget(QLabel("A 层（左 / 上）"), 0, 0)
        self.cmb_a = QComboBox()
        g.addWidget(self.cmb_a, 0, 1)
        g.addWidget(QLabel("B 层（右 / 下）"), 1, 0)
        self.cmb_b = QComboBox()
        g.addWidget(self.cmb_b, 1, 1)

        hb = QHBoxLayout()
        self.btn_swap = QPushButton("⇄ 交换 A/B")
        self.btn_reload = QPushButton("↻ 刷新列表")
        hb.addWidget(self.btn_swap)
        hb.addWidget(self.btn_reload)
        g.addLayout(hb, 2, 0, 1, 2)
        self.lbl_warn = QLabel("")
        self.lbl_warn.setStyleSheet("color:#c0392b;")
        self.lbl_warn.setWordWrap(True)
        g.addWidget(self.lbl_warn, 3, 0, 1, 2)
        layout.addWidget(gb_layer)

        # ---------------- 卷帘
        gb_swipe = QGroupBox("2 · 卷帘")
        v = QVBoxLayout(gb_swipe)
        hb = QHBoxLayout()
        self.rb_vertical = QCheckBox("垂直分割（左右）")
        self.rb_vertical.setChecked(True)
        self.rb_horizontal = QCheckBox("水平分割（上下）")
        hb.addWidget(self.rb_vertical)
        hb.addWidget(self.rb_horizontal)
        v.addLayout(hb)

        hb2 = QHBoxLayout()
        hb2.addWidget(QLabel("分割位置"))
        self.sld_frac = QSlider(Qt.Horizontal)
        self.sld_frac.setRange(0, 1000)
        self.sld_frac.setValue(500)
        hb2.addWidget(self.sld_frac, 1)
        self.lbl_frac = QLabel("50.0 %")
        self.lbl_frac.setMinimumWidth(52)
        hb2.addWidget(self.lbl_frac)
        v.addLayout(hb2)

        hb3 = QHBoxLayout()
        self.chk_line = QCheckBox("分割线 + 手柄")
        self.chk_line.setChecked(True)
        self.chk_labels = QCheckBox("时相标注")
        self.chk_labels.setChecked(True)
        hb3.addWidget(self.chk_line)
        hb3.addWidget(self.chk_labels)
        hb3.addStretch(1)
        v.addLayout(hb3)

        hb4 = QHBoxLayout()
        self.chk_transparent = QCheckBox("透明背景")
        self.chk_auto = QCheckBox("自动重算")
        self.chk_auto.setChecked(True)
        hb4.addWidget(self.chk_transparent)
        hb4.addWidget(self.chk_auto)
        hb4.addStretch(1)
        v.addLayout(hb4)

        tip = QLabel("提示：直接拖动分割线；按住 Shift 可在画布任意位置拖出分割线。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#666;")
        v.addWidget(tip)
        layout.addWidget(gb_swipe)

        # ---------------- 差异热区
        gb_heat = QGroupBox("3 · 差异热区")
        v = QVBoxLayout(gb_heat)
        self.chk_heat = QCheckBox("启用差异热区（半透明色块 / 边缘高亮）")
        v.addWidget(self.chk_heat)

        g = QGridLayout()
        g.setColumnStretch(3, 1)
        g.addWidget(QLabel("差异指标"), 0, 0)
        self.cmb_mode = QComboBox()
        self.cmb_mode.addItem("波段差值  (A − B)", "band")
        self.cmb_mode.addItem("NDVI 差值  (A − B)", "ndvi")
        g.addWidget(self.cmb_mode, 0, 1, 1, 3)

        def _spin(val):
            sp = QSpinBox()
            sp.setRange(1, 999)
            sp.setValue(val)
            sp.setMaximumWidth(64)
            return sp

        self.lbl_ba = QLabel("A 波段")
        self.sp_band_a = _spin(1)
        self.lbl_bb = QLabel("B 波段")
        self.sp_band_b = _spin(1)
        g.addWidget(self.lbl_ba, 1, 0)
        g.addWidget(self.sp_band_a, 1, 1)
        g.addWidget(self.lbl_bb, 1, 2)
        g.addWidget(self.sp_band_b, 1, 3)

        self.lbl_ra = QLabel("A 红 / 近红外")
        self.sp_red_a = _spin(3)
        self.sp_nir_a = _spin(4)
        g.addWidget(self.lbl_ra, 2, 0)
        hb = QHBoxLayout()
        hb.addWidget(self.sp_red_a)
        hb.addWidget(self.sp_nir_a)
        hb.addStretch(1)
        g.addLayout(hb, 2, 1, 1, 3)

        self.lbl_rb = QLabel("B 红 / 近红外")
        self.sp_red_b = _spin(3)
        self.sp_nir_b = _spin(4)
        g.addWidget(self.lbl_rb, 3, 0)
        hb2 = QHBoxLayout()
        hb2.addWidget(self.sp_red_b)
        hb2.addWidget(self.sp_nir_b)
        hb2.addStretch(1)
        g.addLayout(hb2, 3, 1, 1, 3)
        v.addLayout(g)

        hb = QHBoxLayout()
        hb.addWidget(QLabel("变化阈值"))
        self.sp_thr = QDoubleSpinBox()
        self.sp_thr.setDecimals(3)
        self.sp_thr.setRange(0.0, 1e7)
        self.sp_thr.setSingleStep(0.01)
        self.sp_thr.setValue(300.0)
        self.sp_thr.setMinimumWidth(90)
        hb.addWidget(self.sp_thr)
        self.lbl_thr_unit = QLabel("DN")
        self.lbl_thr_unit.setStyleSheet("color:#666;")
        hb.addWidget(self.lbl_thr_unit)
        hb.addStretch(1)
        v.addLayout(hb)

        hb = QHBoxLayout()
        hb.addWidget(QLabel("热区强度"))
        self.sld_alpha = QSlider(Qt.Horizontal)
        self.sld_alpha.setRange(20, 255)
        self.sld_alpha.setValue(170)
        hb.addWidget(self.sld_alpha, 1)
        self.lbl_alpha = QLabel("170")
        hb.addWidget(self.lbl_alpha)
        v.addLayout(hb)

        hb = QHBoxLayout()
        self.chk_edge = QCheckBox("边缘高亮模式（只描变化边界）")
        hb.addWidget(self.chk_edge)
        v.addLayout(hb)
        layout.addWidget(gb_heat)

        # ---------------- 统计
        gb_stat = QGroupBox("4 · 变化统计（当前视窗）")
        f = QFormLayout()
        self.lbl_ratio = QLabel("—")
        self.lbl_ratio.setStyleSheet("font-weight:600; font-size:13px;")
        self.lbl_pixels = QLabel("—")
        self.lbl_area = QLabel("—")
        self.lbl_max = QLabel("—")
        self.lbl_max.setWordWrap(True)
        self.lbl_mean = QLabel("—")
        self.lbl_extent = QLabel("—")
        self.lbl_extent.setWordWrap(True)
        self.lbl_extent.setStyleSheet("color:#666; font-size:11px;")
        f.addRow("变化面积占比", self.lbl_ratio)
        f.addRow("变化 / 有效像元", self.lbl_pixels)
        f.addRow("变化面积", self.lbl_area)
        f.addRow("最大差值位置", self.lbl_max)
        f.addRow("平均差值", self.lbl_mean)
        f.addRow("视窗范围", self.lbl_extent)

        hb = QHBoxLayout()
        self.btn_refresh = QPushButton("重新统计")
        self.btn_export = QPushButton("导出变化图斑")
        hb.addWidget(self.btn_refresh)
        hb.addWidget(self.btn_export)
        v2 = QVBoxLayout()
        v2.addLayout(f)
        v2.addLayout(hb)
        gb_stat.setLayout(v2)
        layout.addWidget(gb_stat)

        # ---------------- 元数据
        gb_meta = QGroupBox("5 · 时相元数据对照")
        v = QVBoxLayout(gb_meta)
        self.tbl_meta = QTableWidget(0, 3)
        self.tbl_meta.setHorizontalHeaderLabels(["项目", "A 层", "B 层"])
        self.tbl_meta.verticalHeader().setVisible(False)
        self.tbl_meta.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl_meta.setSelectionMode(QTableWidget.NoSelection)
        self.tbl_meta.setMinimumHeight(190)
        self.tbl_meta.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        hdr = self.tbl_meta.horizontalHeader()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        self.tbl_meta.setWordWrap(True)
        v.addWidget(self.tbl_meta)
        layout.addWidget(gb_meta)

        layout.addStretch(1)
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color:#555; font-size:11px;")
        layout.addWidget(self.lbl_status)

        scroll.setWidget(inner)
        self.setWidget(scroll)
        self.setMinimumWidth(360)
        self._update_mode_widgets()

    # ------------------------------------------------------------- 连接信号
    def _connect(self):
        self.cmb_a.currentIndexChanged.connect(self._on_layer_changed)
        self.cmb_b.currentIndexChanged.connect(self._on_layer_changed)
        self.btn_swap.clicked.connect(self._on_swap)
        self.btn_reload.clicked.connect(self.populate_layers)

        self.rb_vertical.toggled.connect(self._on_orient)
        self.rb_horizontal.toggled.connect(self._on_orient)
        self.sld_frac.valueChanged.connect(self._on_slider)
        self.chk_line.toggled.connect(self._on_line)
        self.chk_labels.toggled.connect(self._on_labels)
        self.chk_transparent.toggled.connect(self._on_transparent)
        self.chk_auto.toggled.connect(self._on_auto)

        self.chk_heat.toggled.connect(self._on_heat_toggle)
        self.cmb_mode.currentIndexChanged.connect(self._on_mode)
        for sp in (self.sp_band_a, self.sp_band_b, self.sp_red_a,
                   self.sp_nir_a, self.sp_red_b, self.sp_nir_b):
            sp.valueChanged.connect(self._on_bands)
        self.sp_thr.valueChanged.connect(self._on_threshold)
        self.sld_alpha.valueChanged.connect(self._on_alpha)
        self.chk_edge.toggled.connect(self._on_edge)

        self.btn_refresh.clicked.connect(self._on_full_refresh)
        self.btn_export.clicked.connect(self._on_export)

        c = self.controller
        c.statsReady.connect(self._on_stats)
        c.metaReady.connect(self._on_meta)
        c.fractionChanged.connect(self._on_frac_from_canvas)
        c.statusMessage.connect(self._set_status)
        c.busyChanged.connect(self._on_busy)

        QgsProject.instance().layersAdded.connect(self.populate_layers)
        QgsProject.instance().layersRemoved.connect(self.populate_layers)

    # ------------------------------------------------------------- 图层列表
    def populate_layers(self, *args):
        keep_a = self.cmb_a.currentData()
        keep_b = self.cmb_b.currentData()
        rasters = [lyr for lyr in QgsProject.instance().mapLayers().values()
                   if isinstance(lyr, QgsRasterLayer) and lyr.isValid()]
        rasters.sort(key=lambda lyr: lyr.name())
        self._syncing = True
        self.cmb_a.clear()
        self.cmb_b.clear()
        for lyr in rasters:
            self.cmb_a.addItem(lyr.name(), lyr.id())
            self.cmb_b.addItem(lyr.name(), lyr.id())
        self._syncing = False

        if keep_a:
            i = self.cmb_a.findData(keep_a)
            if i >= 0:
                self.cmb_a.setCurrentIndex(i)
        if keep_b:
            i = self.cmb_b.findData(keep_b)
            if i >= 0:
                self.cmb_b.setCurrentIndex(i)
        elif self.cmb_b.count() > 1 and self.cmb_a.currentIndex() == 0:
            self.cmb_b.setCurrentIndex(1)
        self._on_layer_changed()

    def _layer_by_id(self, lid):
        return QgsProject.instance().mapLayer(lid) if lid else None

    def _on_layer_changed(self, *args):
        if self._syncing:
            return
        la = self._layer_by_id(self.cmb_a.currentData())
        lb = self._layer_by_id(self.cmb_b.currentData())
        if la is not None and la is lb:
            self.lbl_warn.setText("A、B 选了同一图层，请换成两期不同影像。")
        elif la is not None and lb is not None and la.crs() != lb.crs():
            self.lbl_warn.setText("两图层坐标系不同，将自动重投影到当前地图坐标系计算。")
        else:
            self.lbl_warn.setText("")
        self.controller.set_layers(la, lb)

    def _on_swap(self):
        ia, ib = self.cmb_a.currentIndex(), self.cmb_b.currentIndex()
        self._syncing = True
        self.cmb_a.setCurrentIndex(ib)
        self.cmb_b.setCurrentIndex(ia)
        self._syncing = False
        self._on_layer_changed()

    # ------------------------------------------------------------------ 卷帘
    def _on_orient(self, checked):
        if not checked:
            if not (self.rb_vertical.isChecked() or self.rb_horizontal.isChecked()):
                sender = self.sender()
                if sender is not None:
                    sender.setChecked(True)
            return
        self._orient_sync = True
        if self.sender() is self.rb_vertical:
            self.rb_horizontal.setChecked(False)
        else:
            self.rb_vertical.setChecked(False)
        self._orient_sync = False
        self.controller.set_orientation(self.rb_vertical.isChecked())

    def _on_slider(self, val):
        frac = val / 1000.0
        self.lbl_frac.setText("%.1f %%" % (frac * 100))
        self.controller.set_fraction(frac)

    def _on_frac_from_canvas(self, frac):
        self.sld_frac.blockSignals(True)
        self.sld_frac.setValue(int(round(frac * 1000)))
        self.sld_frac.blockSignals(False)
        self.lbl_frac.setText("%.1f %%" % (frac * 100))

    def _on_line(self, checked):
        self.controller.show_line = checked
        self.controller.overlay.show_line = checked
        self.controller.overlay.update()

    def _on_labels(self, checked):
        self.controller.show_labels = checked
        self.controller.overlay.show_labels = checked
        self.controller.overlay.update()

    def _on_transparent(self, checked):
        self.controller.transparent_bg = checked
        self.controller.refresh()

    def _on_auto(self, checked):
        self.controller.auto_refresh = checked
        if checked:
            self.controller.refresh()

    # ---------------------------------------------------------------- 热区
    def _update_mode_widgets(self):
        ndvi = self.cmb_mode.currentData() == "ndvi"
        for w in (self.lbl_ba, self.sp_band_a, self.lbl_bb, self.sp_band_b):
            w.setVisible(not ndvi)
        for w in (self.lbl_ra, self.sp_red_a, self.sp_nir_a,
                  self.lbl_rb, self.sp_red_b, self.sp_nir_b):
            w.setVisible(ndvi)

    def _on_mode(self, *args):
        self._update_mode_widgets()
        mode = self.cmb_mode.currentData()
        self.controller.mode = mode
        if mode == "ndvi":
            self.lbl_thr_unit.setText("NDVI")
            self.sp_thr.setSingleStep(0.01)
            self.sp_thr.setValue(0.15)
        else:
            self.lbl_thr_unit.setText("DN")
            self.sp_thr.setSingleStep(10.0)
            self.sp_thr.setValue(300.0)
        if self.chk_heat.isChecked():
            self.controller.refresh_diff()

    def _on_bands(self, *args):
        c = self.controller
        c.band_a = self.sp_band_a.value()
        c.band_b = self.sp_band_b.value()
        c.red_a = self.sp_red_a.value()
        c.nir_a = self.sp_nir_a.value()
        c.red_b = self.sp_red_b.value()
        c.nir_b = self.sp_nir_b.value()
        if self.chk_heat.isChecked():
            c.refresh_diff()

    def _on_heat_toggle(self, checked):
        self.controller.heat_enabled = checked
        if checked:
            self.controller.refresh_diff()
        else:
            self.controller.overlay.heat_enabled = False
            self.controller.overlay.update()

    def _on_threshold(self, val):
        self.controller.threshold = float(val)
        if self.chk_heat.isChecked():
            self.controller.update_heat()
        self._on_refresh(quiet=True)

    def _on_alpha(self, val):
        self.lbl_alpha.setText(str(val))
        self.controller.heat_alpha = int(val)
        if self.chk_heat.isChecked():
            self.controller.update_heat()

    def _on_edge(self, checked):
        self.controller.only_edge = checked
        if self.chk_heat.isChecked():
            self.controller.update_heat()

    # ---------------------------------------------------------------- 统计
    def _on_refresh(self, *args, **kwargs):
        if kwargs.get("full"):
            self.controller.refresh()
        else:
            self.controller.refresh_diff()

    def _on_full_refresh(self, *args):
        self.controller.refresh()
        self._set_status("已重新渲染并统计。")

    def _on_export(self):
        layer, count, res = self.controller.export_patches()
        if layer is None:
            self._set_status("导出失败：%s" % res)
        else:
            self._set_status("已生成临时图层「%s」，共 %d 个图斑。" % (layer.name(), count))

    def _on_stats(self, stats):
        ratio = stats.get("ratio", 0.0) or 0.0
        self.lbl_ratio.setText("%.2f %%" % (ratio * 100))
        self.lbl_pixels.setText("%s / %s" % (
            format(stats.get("n_changed", 0), ","), format(stats.get("n_valid", 0), ",")))
        if stats.get("metric_crs"):
            self.lbl_area.setText(_fmt_area(stats.get("area")))
        else:
            self.lbl_area.setText("—（当前坐标系非米制）")

        mv = stats.get("max_value")
        pos = stats.get("max_pos")
        if pos is None or mv is None or mv != mv:
            self.lbl_max.setText("—")
        else:
            self.lbl_max.setText("%+.4g  @  X %.1f , Y %.1f" % (mv, pos[0], pos[1]))
        mean = stats.get("mean")
        self.lbl_mean.setText("—" if mean is None or mean != mean else "%+.4g" % mean)
        self.lbl_extent.setText(stats.get("extent_text", "—"))

    def _on_meta(self, meta_a, meta_b):
        rows = [
            ("名称", meta_a.get("name", ""), meta_b.get("name", "")),
            ("时相日期", meta_a.get("date", ""), meta_b.get("date", "")),
            ("传感器", meta_a.get("sensor", ""), meta_b.get("sensor", "")),
            ("云量", meta_a.get("cloud", ""), meta_b.get("cloud", "")),
            ("分辨率", meta_a.get("res", ""), meta_b.get("res", "")),
            ("像素尺寸", meta_a.get("size", ""), meta_b.get("size", "")),
            ("坐标系", meta_a.get("crs", ""), meta_b.get("crs", "")),
            ("文件", meta_a.get("source", ""), meta_b.get("source", "")),
        ]
        self.tbl_meta.setRowCount(len(rows))
        for r, (k, a, b) in enumerate(rows):
            for c, txt in enumerate((k, a or "—", b or "—")):
                item = QTableWidgetItem(str(txt))
                item.setToolTip(str(txt))
                self.tbl_meta.setItem(r, c, item)

    def _on_busy(self, busy):
        if busy:
            self._set_status("正在渲染 / 计算…")

    def _set_status(self, text):
        self.lbl_status.setText(text)

    def closeEvent(self, event):
        self.closedByUser.emit()
        super().closeEvent(event)
