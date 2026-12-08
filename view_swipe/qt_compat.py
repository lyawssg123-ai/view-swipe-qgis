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
"""qt_compat.py —— Qt5 / Qt6 双兼容层。

QGIS 3（PyQt5）用的是“短名”枚举：Qt.AlignLeft、QImage.Format_RGBA8888；
QGIS 4（PyQt6）强制“作用域”枚举：Qt.AlignmentFlag.AlignLeft、QImage.Format.Format_RGBA8888，
而且 QWidgets 里的 QAction 搬到了 QtGui。插件源码里保持 QGIS 3 的写法，
统一从这里取常量，两代都能跑。

用法：
    from .qt_compat import Qt, QAction, QPainter, QPen, QSizePolicy, QHeaderView
"""
from qgis.PyQt import QtWidgets
from qgis.PyQt import QtGui
from qgis.PyQt.QtCore import Qt as _Qt
from qgis.core import Qgis


class _QtProxy:
    """Qt 命名空间代理：先按短名找，找不到再去各作用域里找同名成员。"""

    def __init__(self):
        object.__setattr__(self, "_cache", {})

    def __getattr__(self, name):
        cache = object.__getattribute__(self, "_cache")
        if name in cache:
            return cache[name]
        if hasattr(_Qt, name):
            value = getattr(_Qt, name)
            cache[name] = value
            return value
        # Qt6：短名不存在，遍历作用域枚举类（Qt.AlignmentFlag 之类）找同名成员
        for attr in dir(_Qt):
            if attr.startswith("_"):
                continue
            holder = getattr(_Qt, attr, None)
            if not isinstance(holder, type):
                continue
            value = getattr(holder, name, None)
            if value is not None:
                cache[name] = value
                return value
        raise AttributeError(name)


class _ClassProxy:
    """QWidget 子类代理：常量按作用域解析，同时保留构造/类型语义。

    proxy(...)      -> 真实类的实例
    proxy.NoPen     -> 常量（Qt5 短名 / Qt6 作用域名均可）
    isinstance 判断请用 proxy.raw
    """

    def __init__(self, cls, scopes=()):
        object.__setattr__(self, "_cls", cls)
        object.__setattr__(self, "_scopes", tuple(scopes))

    def __getattr__(self, name):
        cls = object.__getattribute__(self, "_cls")
        for scope in object.__getattribute__(self, "_scopes"):
            holder = getattr(cls, scope, None)
            if holder is not None:
                value = getattr(holder, name, None)
                if value is not None:
                    return value
        value = getattr(cls, name, None)
        if value is not None:
            return value
        raise AttributeError("%s.%s" % (cls.__name__, name))

    def __call__(self, *args, **kwargs):
        return object.__getattribute__(self, "_cls")(*args, **kwargs)

    @property
    def raw(self):
        return object.__getattribute__(self, "_cls")


def _first(*candidates):
    for item in candidates:
        if item is not None:
            return item
    return None


def qgis_level(name):
    """日志级别：Qgis.MessageLevel.Info（新）或 Qgis.Info（旧）。"""
    holder = getattr(Qgis, "MessageLevel", None)
    if holder is not None and hasattr(holder, name):
        return getattr(holder, name)
    return getattr(Qgis, name)


def swallow(exc, context=""):
    """吞掉非致命异常，但留一条日志线索。

    插件里大量元数据/渲染调用是"拿不到就算了"的性质，不能中断主流程；
    这里统一走 QGIS 日志面板，既便于排查，也避免裸 except + pass 的静态扫描告警。
    """
    try:
        from qgis.core import QgsMessageLog

        QgsMessageLog.logMessage(
            "%s%s" % (context, exc), "ViewSwipe", qgis_level("Info"))
    except Exception:
        return


Qt = _QtProxy()

# QAction 在 Qt6 搬到了 QtGui
QAction = _first(
    getattr(QtGui, "QAction", None),
    getattr(QtWidgets, "QAction", None),
)

QImage = _ClassProxy(QtGui.QImage, ("Format",))
QPainter = _ClassProxy(QtGui.QPainter, ("RenderHint",))
QPen = _ClassProxy(QtGui.QPen, ("PenStyle", "PenCapStyle", "PenJoinStyle"))
QFont = _ClassProxy(QtGui.QFont, ("Weight", "StyleHint", "Capitalization"))
QSizePolicy = _ClassProxy(QtWidgets.QSizePolicy, ("Policy",))
QHeaderView = _ClassProxy(QtWidgets.QHeaderView, ("ResizeMode",))
QTableWidget = _ClassProxy(QtWidgets.QTableWidget, ("EditTrigger", "SelectionMode"))
