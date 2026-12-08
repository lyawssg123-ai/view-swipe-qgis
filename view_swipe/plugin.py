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
"""plugin.py —— 插件入口：菜单、工具栏按钮、面板与控制器装配。"""
import os

from qgis.PyQt.QtGui import QIcon

from .qt_compat import QAction, Qt, swallow
from .swipe_controller import SwipeController
from .swipe_dock import SwipeDock

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))


class ViewSwipePlugin(object):

    def __init__(self, iface):
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.action = None
        self.dock = None
        self.controller = None
        self.toolbar = None
        self._dock_open = False

    # ------------------------------------------------------------- 初始化界面
    def initGui(self):
        icon_path = os.path.join(PLUGIN_DIR, "icon.png")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else QIcon()

        self.action = QAction(icon, "View Swipe 卷帘对比", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.setToolTip("两期影像卷帘对比：差异热区 / 变化统计 / 图斑导出 / 时相对照")
        self.action.triggered.connect(self.run)

        self.iface.addPluginToRasterMenu("View Swipe", self.action)
        self.iface.addToolBarIcon(self.action)

        try:
            self.toolbar = self.iface.addToolBar("View Swipe")
            self.toolbar.setObjectName("ViewSwipeToolbar")
            self.toolbar.addAction(self.action)
        except Exception:
            self.toolbar = None

    def unload(self):
        if self.controller is not None:
            try:
                self.controller.dispose()
            except Exception as exc:
                swallow(exc)
            self.controller = None
        if self.dock is not None:
            try:
                self.dock.closedByUser.disconnect()
            except Exception as exc:
                swallow(exc)
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        if self.action is not None:
            self.iface.removePluginRasterMenu("View Swipe", self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None
        if self.toolbar is not None:
            try:
                self.toolbar.deleteLater()
            except Exception as exc:
                swallow(exc)
            self.toolbar = None

    # ------------------------------------------------------------------ 启动
    def run(self, checked=None):
        if self.dock is None:
            self.controller = SwipeController(self.canvas, self.iface.mainWindow())
            self.dock = SwipeDock(self.iface, self.controller, self.iface.mainWindow())
            self.dock.closedByUser.connect(self._on_dock_closed)
            self.iface.addDockWidget(Qt.RightDockWidgetArea, self.dock)
            self._dock_open = True
        else:
            self._dock_open = not self._dock_open

        self.dock.setVisible(self._dock_open)
        if self.action is not None:
            self.action.setChecked(self._dock_open)
        if self._dock_open:
            self.dock.raise_()
            self.controller.start()
            self.dock.populate_layers()
        else:
            self.controller.stop()

    def _on_dock_closed(self):
        self._dock_open = False
        if self.controller is not None:
            self.controller.stop()
        if self.action is not None:
            self.action.setChecked(False)
