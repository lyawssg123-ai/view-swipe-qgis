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
"""swipe_overlay.py —— 覆盖在 QGIS 地图画布上的卷帘图层（纯绘制，不处理业务）。"""
from qgis.PyQt.QtCore import QPointF, QRectF
from qgis.PyQt.QtGui import QColor, QFontMetrics
from qgis.PyQt.QtWidgets import QWidget

from .qt_compat import QFont, QPainter, QPen, Qt, swallow


class SwipeOverlay(QWidget):
    """透明覆盖层：左半画 A 影像、右半画 B 影像，再叠加差异热区与分割线。"""

    def __init__(self, canvas):
        super().__init__(canvas.viewport())
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WA_TranslucentBackground, False)

        self.img_a = None
        self.img_b = None
        self.heat_img = None
        self.fraction = 0.5
        self.vertical = True
        self.show_line = True
        self.show_labels = True
        self.heat_enabled = False
        self.heat_opacity = 1.0
        self.label_a = ""
        self.label_b = ""
        self.hint = ""
        self.draw_legend = False

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event):
        if self.img_a is None and self.img_b is None:
            return
        p = QPainter(self)
        try:
            self._paint(p)
        except Exception as exc:  # 绘制异常绝不能让 QGIS 崩溃
            swallow(exc, "卷帘绘制异常：")
        finally:
            p.end()

    def _paint(self, p):
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect())
        frac = min(max(self.fraction, 0.0), 1.0)

        if self.vertical:
            x = rect.left() + rect.width() * frac
            area_a = QRectF(rect.left(), rect.top(), x - rect.left(), rect.height())
            area_b = QRectF(x, rect.top(), rect.right() - x, rect.height())
        else:
            y = rect.top() + rect.height() * frac
            area_a = QRectF(rect.left(), rect.top(), rect.width(), y - rect.top())
            area_b = QRectF(rect.left(), y, rect.width(), rect.bottom() - y)

        self._draw_part(p, self.img_a, area_a, frac, True)
        self._draw_part(p, self.img_b, area_b, frac, False)

        if self.heat_enabled and self.heat_img is not None:
            p.setOpacity(max(0.05, min(1.0, self.heat_opacity)))
            p.drawImage(rect, self.heat_img)
            p.setOpacity(1.0)

        if self.show_line:
            self._draw_divider(p, rect, frac)

        if self.show_labels:
            self._draw_labels(p, rect)

        if self.heat_enabled:
            self._draw_legend(p, rect)

    def _draw_part(self, painter, img, area, frac, is_a):
        if img is None or img.isNull() or area.width() <= 0 or area.height() <= 0:
            return
        iw, ih = img.width(), img.height()
        if is_a:
            src = QRectF(0, 0, iw * frac, ih)
        else:
            src = QRectF(iw * frac, 0, iw * (1 - frac), ih)
        if src.width() <= 0:
            return
        painter.drawImage(area, img, src)

    def _draw_divider(self, painter, rect, frac):
        if self.vertical:
            x = rect.left() + rect.width() * frac
            p1, p2 = QPointF(x, rect.top()), QPointF(x, rect.bottom())
            c = QPointF(x, rect.center().y())
        else:
            y = rect.top() + rect.height() * frac
            p1, p2 = QPointF(rect.left(), y), QPointF(rect.right(), y)
            c = QPointF(rect.center().x(), y)

        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 235), 3))
        painter.drawLine(p1, p2)
        painter.setPen(QPen(QColor(20, 20, 20, 200), 1, Qt.DashLine))
        painter.drawLine(p1, p2)

        # 中央拖动手柄
        r = 13.0
        painter.setBrush(QColor(255, 255, 255, 225))
        painter.setPen(QPen(QColor(40, 40, 40, 210), 1))
        painter.drawEllipse(c, r, r)
        painter.setPen(QPen(QColor(40, 40, 40, 220), 2))
        if self.vertical:
            painter.drawLine(QPointF(c.x() - 4, c.y() - 5), QPointF(c.x() - 4, c.y() + 5))
            painter.drawLine(QPointF(c.x() + 4, c.y() - 5), QPointF(c.x() + 4, c.y() + 5))
        else:
            painter.drawLine(QPointF(c.x() - 5, c.y() - 4), QPointF(c.x() + 5, c.y() - 4))
            painter.drawLine(QPointF(c.x() - 5, c.y() + 4), QPointF(c.x() + 5, c.y() + 4))

    def _draw_badge(self, painter, x, y, text, right_align=False):
        if not text:
            return
        f = QFont(painter.font())
        f.setPointSizeF(9.0)
        painter.setFont(f)
        fm = QFontMetrics(f)
        pad = 6
        w = fm.horizontalAdvance(text) + pad * 2
        h = fm.height() + pad
        rx = x - w if right_align else x
        box = QRectF(rx, y, w, h)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(15, 22, 30, 185))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(QPen(QColor(255, 255, 255, 240)))
        painter.drawText(box.adjusted(pad, 0, -pad, 0), Qt.AlignVCenter | Qt.AlignLeft, text)

    def _draw_labels(self, painter, rect):
        margin = 8
        if self.vertical:
            self._draw_badge(painter, rect.left() + margin, rect.top() + margin, self.label_a)
            self._draw_badge(painter, rect.right() - margin, rect.top() + margin,
                             self.label_b, right_align=True)
        else:
            self._draw_badge(painter, rect.left() + margin, rect.top() + margin, self.label_a)
            self._draw_badge(painter, rect.left() + margin, rect.bottom() - margin - 24,
                             self.label_b)

    def _draw_legend(self, painter, rect):
        w, h = 160.0, 9.0
        x = rect.left() + 12
        y = rect.bottom() - 40
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(15, 22, 30, 170))
        painter.drawRoundedRect(QRectF(x - 8, y - 17, w + 16, h + 38), 5, 5)

        for i in range(int(w)):
            t = i / w
            if t < 0.5:
                a = t / 0.5
                col = QColor(45, 105, 235).lighter(int(100 + 100 * a))
            else:
                a = (t - 0.5) / 0.5
                col = QColor(235, 60, 60).lighter(int(100 + 100 * a))
            painter.setPen(QPen(col, 1))
            painter.drawLine(int(x + i), int(y), int(x + i), int(y + h))

        f = QFont(painter.font())
        f.setPointSizeF(7.5)
        painter.setFont(f)
        painter.setPen(QPen(QColor(240, 240, 240, 235)))
        painter.drawText(QRectF(x - 6, y + h + 5, 70, 12), Qt.AlignLeft | Qt.AlignVCenter, "B 值高")
        painter.drawText(QRectF(x + w - 64, y + h + 5, 70, 12),
                         Qt.AlignRight | Qt.AlignVCenter, "A 值高")
        painter.drawText(QRectF(x + w / 2 - 24, y - 15, 48, 12),
                         Qt.AlignCenter, "A − B 差值")

    # ------------------------------------------------------------------ 接口
    def set_images(self, img_a=None, img_b=None):
        if img_a is not None:
            self.img_a = img_a
        if img_b is not None:
            self.img_b = img_b
        self.update()

    def clear(self):
        self.img_a = None
        self.img_b = None
        self.heat_img = None
        self.update()
