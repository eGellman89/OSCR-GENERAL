from collections import defaultdict
from math import ceil, frexp, log10, sqrt
from typing import Iterable

import numpy as np
from pyqtgraph import (
    AxisItem, BarGraphItem, LinearRegionItem, PlotWidget, mkPen,
    setConfigOptions as pyqtgraph__configure)
from PySide6.QtCore import QEvent, QRect, QSize, Qt, Signal, Slot
from PySide6.QtGui import QFont, QIcon, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizeGrip, QStyle, QStyledItemDelegate, QVBoxLayout,
    QWidget)

from OSCR.analysis import TICKS_PER_SECOND

from .datamodels import TreeItem, tree_label, tree_path
from .translation import tr
from .widgetbuilder import ACENTER, AVCENTER, SMAXMAX, SMINMIN, create_frame, create_label
from .theme import AppTheme


pyqtgraph__configure(antialias=True)


ATOPLEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
ATOPRIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
ABOTTOMLEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom
ABOTTOMRIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom


class FlipButton(QPushButton):
    """
    QPushButton with two sets of commands, texts and icons that alter on click.
    """
    def __init__(self, r_text, l_text, checkable: bool = False, *ar, **kw):
        """
        QPushButton with two sets of commands, texts and icons that alter on click.

        Parameters:
        - :param r_text: right-side text
        - :param l_text: left-side text
        - :param checkable: set to True to make button checkable
        """
        super().__init__(r_text, *ar, **kw)
        self._r = True
        self._checkable = checkable
        if checkable:
            self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._r_text = r_text
        self._l_text = l_text
        self.setText(r_text)
        self.r_function = self._f
        self.l_function = self._f
        self._r_icon = None
        self._l_icon = None
        self._r_tooltip = ''
        self._l_tooltip = ''
        self.clicked.connect(self.flip)

    @Slot()
    def flip(self):
        if self._r:
            self.r_function()
            if self._l_icon is not None:
                self.setIcon(self._l_icon)
            self.setText(self._l_text)
            self.setToolTip(self._l_tooltip)
            self._r = not self._r
            if self._checkable:
                self.setChecked(True)
        else:
            self.l_function()
            if self._r_icon is not None:
                self.setIcon(self._r_icon)
            self.setText(self._r_text)
            self.setToolTip(self._r_tooltip)
            self._r = not self._r
            if self._checkable:
                self.setChecked(False)

    def set_icon_r(self, icon: QIcon):
        self._r_icon = icon
        if self._r:
            self.setIcon(icon)

    def set_icon_l(self, icon: QIcon):
        self._l_icon = icon
        if not self._r:
            self.setIcon(icon)

    def set_text_r(self, text):
        self._r_text = text
        if self._r:
            self.setText(text)

    def set_text_l(self, text):
        self._l_text = text
        if not self._r:
            self.setText(text)

    def set_tooltip_r(self, text):
        self._r_tooltip = text
        if self._r:
            self.setToolTip(text)

    def set_tooltip_l(self, text):
        self._l_tooltip = text
        if not self._r:
            self.setToolTip(text)

    def configure(self, settings):
        self.set_icon_r(settings['icon_r'])
        self.set_icon_l(settings['icon_l'])
        self.r_function = settings['func_r']
        self.l_function = settings['func_l']
        self.set_tooltip_r(settings['tooltip_r'])
        self.set_tooltip_l(settings['tooltip_l'])

    def _f(self):
        return


class BannerLabel(QWidget):
    """
    Label displaying image that resizes according to its parents width while preserving aspect
    ratio.
    """
    def __init__(self, path, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.setPixmap(QPixmap(path))
        self.setSizePolicy(SMINMIN)
        self.setMinimumHeight(10)  # forces visibility

    def setPixmap(self, p):
        self.p = p
        self.update()

    def paintEvent(self, event):
        if not self.p.isNull():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            w = int(self.rect().width())
            h = int(w * 126 / 2880)
            rect = QRect(0, 0, w, h)
            painter.drawPixmap(rect, self.p)
            self.setMaximumHeight(h)
            self.setMinimumHeight(h)


class CustomPlotAxis(AxisItem):
    """
    Extending AxisItem for custom tick formatting
    """
    def __init__(
            self, side: str, text_font: QFont, text_color: str = '#FFFFFF', unit: str = '',
            no_labels: bool = False, compressed: bool = False):
        """
        Creates a new plot axis with custom tick formatting, style, spacing and units.

        Parameters:
        - :param side: side that the axis will be used for, e.g. `left`, `bottom`
        - :param text_font: font to use for the ticks labels
        - :param text_color: color to use for tick labels
        - :param unit: unit to display along with the number on the tick labels
        - :param no_labels: set to `True` to suppress creation of tick labels
        - :param compressed: set to `True` to adjust tick label spacing to show more meaningful
        tick labels on very small layouts
        """
        super().__init__(side, textPen=text_color)
        self.setTickFont(text_font)
        self._unit = ' ' + unit
        self._no_labels = no_labels
        self._compressed = compressed

    @property
    def unit(self):
        return self._unit

    @unit.setter
    def unit(self, value):
        self._unit = ' ' + value

    def tickStrings(self, values, scale, spacing):
        if self._no_labels:
            return []

        if self.logMode:
            return self.logTickStrings(values, scale, spacing)

        precision = ceil(-log10(spacing)) if 0 < spacing < 1 else 0
        strings = list()
        for tick in values:
            if self._unit == ' s':
                strings.append(f'{tick:z.{precision}f} s')
            elif tick >= 1000000:
                strings.append(f'{tick / 1000000:.2f} M{self._unit}')
            elif tick >= 1000 and spacing >= 1000:
                strings.append(f'{tick / 1000:.0f} k{self._unit}')
            else:
                strings.append(f'{tick:z.{precision}f}{self._unit}')
        return strings

    def tickSpacing(self, minVal, maxVal, size):
        """Return values describing the desired spacing and offset of ticks.

        This method is called whenever the axis needs to be redrawn and is a
        good method to override in subclasses that require control over tick locations.

        The return value must be a list of tuples, one for each set of ticks::

            [
                (major tick spacing, offset),
                (minor tick spacing, offset),
                (sub-minor tick spacing, offset),
                ...
            ]
        """
        # almost the original implementation of tickSpacing
        if self._tickSpacing is not None:
            return self._tickSpacing

        dif = abs(maxVal - minVal)
        if dif == 0:
            return []

        ref_size = 300.
        minNumberOfIntervals = max(2.25, 2.25 * self._tickDensity * sqrt(size / ref_size))

        majorMaxSpacing = dif / minNumberOfIntervals

        mantissa, exp2 = frexp(majorMaxSpacing)
        p10unit = 10. ** (int((exp2 - 1) / 3.32192809488736) - 1)
        if 100. * p10unit <= majorMaxSpacing:
            majorScaleFactor = 10
            p10unit *= 10.
        else:
            if self._compressed:
                scale_factors = (50, 30, 20, 10)
            else:
                scale_factors = (50, 20, 10)
            for majorScaleFactor in scale_factors:
                if majorScaleFactor * p10unit <= majorMaxSpacing:
                    break
        majorInterval = majorScaleFactor * p10unit

        minorMinSpacing = 2 * dif / size
        if majorScaleFactor == 10:
            trials = (5, 10)
        else:
            trials = (10, 20, 50)
        for minorScaleFactor in trials:
            minorInterval = minorScaleFactor * p10unit
            if minorInterval >= minorMinSpacing:
                break
        levels = [
            (majorInterval, 0),
            (minorInterval, 0)
        ]

        if self.style['maxTickLevel'] >= 2:
            if majorScaleFactor == 10:
                trials = (1, 2, 5, 10)
            elif majorScaleFactor == 20:
                trials = (2, 5, 10, 20)
            elif majorScaleFactor == 50:
                trials = (5, 10, 50)
            else:
                trials = ()
                extraInterval = minorInterval
            for extraScaleFactor in trials:
                extraInterval = extraScaleFactor * p10unit
                if extraInterval >= minorMinSpacing or extraInterval == minorInterval:
                    break
            if extraInterval < minorInterval:
                levels.append((extraInterval, 0))
        return levels


class LegendPlot(QFrame):
    """Represents a plot widget with legend below the plot area."""

    def __init__(
            self, theme: AppTheme, x_unit: str = '', y_unit: str = '', y_font: str = 'plot_widget'):
        super().__init__()
        self._theme: AppTheme = theme
        self.setStyleSheet(self._theme.get_style('plot_widget'))
        self.setSizePolicy(SMAXMAX)
        self._plot: PlotWidget = PlotWidget()
        left_axis = CustomPlotAxis(
            'left', self._theme.get_font(y_font), self._theme['defaults']['fg'], y_unit)
        bottom_axis = CustomPlotAxis(
            'bottom', self._theme.get_font('plot_widget'), self._theme['defaults']['fg'], x_unit)
        self._plot.setAxisItems({'left': left_axis, 'bottom': bottom_axis})
        self._plot.setStyleSheet(self._theme.get_style('plot_widget_nullifier'))
        self._plot.setBackground(None)
        self._plot.setMouseEnabled(False, False)
        self._plot.setMenuEnabled(False)
        self._plot.hideButtons()
        self._plot.setDefaultPadding(padding=0)
        self._layout = QVBoxLayout()
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(self._theme['defaults']['isp'])
        self._layout.addWidget(self._plot)
        self._legend: QFrame = create_frame(self._theme, style='plot_legend')
        self._layout.addWidget(self._legend, alignment=ACENTER)
        self.setLayout(self._layout)
        self._plot.hide()

    def set_padding_fraction(self, padding: float = 0.01):
        """
        Adjusts the padding of the plot view area.
        """
        self._plot.setDefaultPadding(padding)

    def set_axis_ticks(self, side: str, tick_labels: tuple[str]):
        self._plot.getAxis(side).setTicks(tick_labels)

    def clear(self):
        self._plot.clear()
        QWidget().setLayout(self._legend.layout())
        self._plot.hide()

    def show_plot(self):
        self._plot.show()

    def add_item(self, item):
        self._plot.addItem(item)

    def set_x_range(self, min, max, padding):
        self._plot.setXRange(min, max, padding)

    def plot(self, x_data: tuple, y_data: tuple, pen: QPen):
        self._plot.plot(x_data, y_data, pen=pen)

    def create_legend(self, colors_and_names: Iterable[tuple[str]]) -> QFrame:
        """
        Creates Legend from color / name pairs and returns frame containing it.

        Parameters:
        - :param colors_and_names: Iterable containing color / name pairs : \
        [('#9f9f00', 'Line 1'), ('#0000ff', 'Line 2'), (...), ...]

        :return: frame containing the legend
        """
        upper_frame = create_frame(self._theme, style='plot_legend')
        lower_frame = create_frame(self._theme, style='plot_legend')
        frame_layout = QVBoxLayout()
        upper_layout = QHBoxLayout()
        lower_layout = QHBoxLayout()
        margin = self._theme['defaults']['margin']
        frame_layout.setContentsMargins(0, 0, 0, 0)
        frame_layout.setSpacing(margin)
        upper_layout.setContentsMargins(0, 0, 0, 0)
        upper_layout.setSpacing(2 * margin)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.setSpacing(2 * margin)
        second_row = False
        for num, (color, name) in enumerate(colors_and_names, 1):
            legend_item, _ = self.create_legend_item(color, name)
            if num <= 5:
                upper_layout.addWidget(legend_item)
            else:
                second_row = True
                lower_layout.addWidget(legend_item)
        upper_frame.setLayout(upper_layout)
        frame_layout.addWidget(upper_frame, alignment=ACENTER)
        if second_row:
            lower_frame.setLayout(lower_layout)
            frame_layout.addWidget(lower_frame, alignment=ACENTER)
        QWidget().setLayout(self._legend.layout())
        self._legend.setLayout(frame_layout)

    def create_legend_item(self, color: str, name: str) -> tuple[QFrame, QLabel]:
        """
        Creates a colored patch next to a label inside a frame

        Parameters:
        - :param color: patch color
        - :param name: text of the label

        :return: legend entry and its text label
        """
        frame = create_frame(self._theme, style='plot_legend')
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self._theme['defaults']['margin'])
        colored_patch = QLabel()
        colored_patch.setStyleSheet(
            self._theme.get_style('plot_legend', {'background-color': color}))
        patch_height = self._theme['app']['frame_thickness']
        colored_patch.setFixedSize(2 * patch_height, patch_height)
        layout.addWidget(colored_patch, alignment=AVCENTER)
        label = create_label(
                self._theme, name, 'label', {'font': self._theme['plot_legend']['font']})
        layout.addWidget(label)
        frame.setLayout(layout)
        return frame, label


class AnalysisPlot(LegendPlot):
    """Full encounter timeline with row comparisons and a shared draggable range."""

    range_preview = Signal(float, float)
    range_selected = Signal(float, float)
    reset_requested = Signal()

    def __init__(self, theme: AppTheme, colors: tuple[str]):
        super().__init__(theme, x_unit='s')
        self._colors = colors
        self._frozen = False
        self._bar_item_queue: list[TreeItem] = []
        self._bars: list[BarGraphItem] = []
        self._duration = 0.0
        self._interval = None
        self._drag_start = None
        self._context = None
        self._context_name = ''
        self._region = LinearRegionItem(
            movable=False, brush=(200, 41, 52, 50), pen=mkPen('#ee6770', width=1.5))
        self._region.setZValue(10)
        self._region.hide()
        self._plot.addItem(self._region, ignoreBounds=True)
        self._plot.viewport().installEventFilter(self)
        self._plot.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self._plot.setToolTip(tr('Drag across the timeline to select a range. Double-click to reset.'))
        self._legend_layout = QHBoxLayout(self._legend)
        self._legend_layout.setContentsMargins(0, 0, 0, 0)
        self._legend_layout.setSpacing(theme['defaults']['margin'])
        self._series_labels: list[tuple[QLabel, str]] = []

    def set_combat(self, analysis=None, tab: int = 0):
        self._duration = analysis.duration if analysis else 0
        self._drag_start = None
        self._interval = None
        self._region.hide()
        self._context = None
        if analysis is not None:
            root = analysis.combat.root_items[tab]
            category = root.get_child(0) if root.get_child(0).child_count else root.get_child(1)
            if category.child_count:
                self._context = analysis.context_graphs[tab]
                self._resolution = analysis.combat.graph_resolution
                self._context_name = tr('All players') if category is root.get_child(0) else tr('All NPCs')
            self.set_x_range(0, max(self._duration, 0.1), padding=0.01)
            self.show_plot()
        else:
            self._plot.hide()
        self.clear()

    def set_view(self, model, interval, keep_rows: bool):
        self._interval = interval
        self._show_region(interval)
        rows = []
        if keep_rows:
            for old in self._bar_item_queue:
                index = model.find_path(tree_path(old))
                if index.isValid():
                    rows.append(index.internalPointer())
        self._bar_item_queue = rows
        self._draw()

    def _show_region(self, interval):
        if interval:
            self._region.setRegion(interval)
        self._region.setVisible(interval is not None)

    def eventFilter(self, watched, event):
        kind = event.type()
        if (kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove,
                         QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick)
                or self._duration <= 0):
            return super().eventFilter(watched, event)
        if kind == QEvent.Type.MouseMove:
            if self._drag_start is None:
                return False
        elif event.button() != Qt.MouseButton.LeftButton:
            return False
        view = self._plot.getViewBox()
        scene = self._plot.mapToScene(event.position().toPoint())
        elapsed = round(max(0, min(self._duration, view.mapSceneToView(scene).x())), 1)
        if kind == QEvent.Type.MouseButtonDblClick:
            self._drag_start = None
            self.reset_requested.emit()
        elif kind == QEvent.Type.MouseButtonPress:
            if not view.sceneBoundingRect().contains(scene):
                return False
            self._drag_start = elapsed
        elif self._drag_start is not None:
            start, end = sorted((self._drag_start, elapsed))
            if kind == QEvent.Type.MouseMove:
                self._show_region((start, end))
                self.range_preview.emit(start, end)
            else:
                self._drag_start = None
                self.range_selected.emit(start, end)
                self._show_region(self._interval)
        else:
            return False
        return True

    def _bins(self):
        """Split bars at exact selection boundaries and include the very last tick."""
        ticks = max(1, round(self._duration * TICKS_PER_SECOND))
        step = max(1, round(self._resolution * TICKS_PER_SECOND), ceil(ticks / 400))
        edges = set(range(0, ticks, step))
        edges.add(ticks)
        if self._interval:
            edges.update(round(t * TICKS_PER_SECOND) for t in self._interval)
        edges = np.array(sorted(edges))
        widths = np.diff(edges) / TICKS_PER_SECOND
        starts = edges[:-1]
        return starts, starts / TICKS_PER_SECOND + widths / 2, widths

    def _draw(self):
        for bar in self._bars:
            self._plot.removeItem(bar)
        self._bars.clear()
        self._series_labels.clear()
        while self._legend_layout.count():
            widget = self._legend_layout.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        count = len(self._bar_item_queue)
        if self._context is None and not count:
            self._plot.setYRange(0, 1, padding=0)
            if self._duration:
                self._legend_layout.addWidget(create_label(self._theme, tr('No events in this tab')))
            return
        starts, times, widths = self._bins()
        maximum = 0
        if self._context is not None:
            color = '#404040' if count else '#9caebb'
            totals = np.add.reduceat(self._context, starts)
            bar = BarGraphItem(x=times, width=0.88 * widths, height=totals, brush=color, pen=None)
            self._bars.append(bar)
            maximum = totals.max()
            title = self._context_name
            if not count:
                hint = tr('Drag to select a range') if self._duration else tr('Single timestamp')
                title += f'  ·  {tr("Full fight")}  ·  {hint}'
            context, _ = self.create_legend_item(color, title)
            context.setToolTip(tr('Full-fight totals in the background'))
            self._legend_layout.addWidget(context)
        for i, item in enumerate(self._bar_item_queue):
            width = 0.82 * widths / count
            offset = width * (i - (count - 1) / 2)
            values = np.add.reduceat(item.graph_data, starts)
            bar = BarGraphItem(
                x=times + offset, width=width, height=values, brush=self._colors[i],
                pen=None)
            self._bars.append(bar)
            maximum = max(maximum, values.max())
            text = tree_label(item)
            legend, label = self.create_legend_item(self._colors[i], '')
            legend.setToolTip(text)
            label.setTextFormat(Qt.TextFormat.PlainText)
            self._series_labels.append((label, text))
            self._legend_layout.addWidget(legend)
        self._fit_legend()
        for bar in self._bars:
            self._plot.addItem(bar)
        self._plot.setYRange(0, max(1, maximum * 1.06), padding=0)

    def _fit_legend(self):
        """Keep the distinguishing parts of paths when space is tight."""
        if not self._series_labels:
            return
        available = self.width() - round(self._theme.scale * 150)
        width = max(45, available // len(self._series_labels) - round(self._theme.scale * 34))
        metrics = self._series_labels[0][0].fontMetrics()

        def fit(text):
            return metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, width)

        groups = defaultdict(list)
        for label, text in self._series_labels:
            groups[fit(text)].append((label, text.split(' › ')))
        for caption, entries in groups.items():
            if len(entries) == 1:
                entries[0][0].setText(caption)
                continue
            # Identical truncations can hide the only difference between two
            # abilities from the same owner hitting the same target.
            for edge in (0, -1):
                while (all(len(path) > 1 for _, path in entries)
                       and len({path[edge] for _, path in entries}) == 1):
                    for _, path in entries:
                        path.pop(edge)
            for label, path in entries:
                label.setText(fit(' › '.join(path)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_legend()

    def add_bar(self, item: TreeItem):
        if self._frozen or not item.graph_data.size or item in self._bar_item_queue:
            return
        self._bar_item_queue.append(item)
        self._bar_item_queue = self._bar_item_queue[-5:]
        self._draw()

    def clear(self):
        self._bar_item_queue.clear()
        self._draw()

    def toggle_freeze(self, state):
        self._frozen = state


class SizeGrip(QSizeGrip):
    """
    Overrides mouse event functions to stop event propagation
    """
    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        event.accept()


class CombatDelegate(QStyledItemDelegate):

    def __init__(self, border_width: int = 0, padding: int = 0):
        super().__init__()
        self.border_width = border_width
        self.padding = padding

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        self.initStyleOption(option, index)
        w = option.widget
        data = index.data()
        style: QStyle = option.widget.style().proxy()
        if painter.hasClipping():
            painter.setClipRegion(painter.clipRegion() & option.rect)
        else:
            painter.setClipRegion(option.rect)
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, w)
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemFocusRect, option, w)
        pal = option.palette
        style.drawItemText(painter, text_rect, ATOPLEFT, pal, True, data[1])
        style.drawItemText(painter, text_rect, ABOTTOMRIGHT, pal, True, data[2])
        style.drawItemText(painter, text_rect, ABOTTOMLEFT, pal, True, data[3])
        style.drawItemText(painter, text_rect, ATOPRIGHT, pal, True, data[4])
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        data = index.data()
        line_height = option.fontMetrics.height()
        line_width = max(
                option.fontMetrics.horizontalAdvance(data[1] + data[4]),
                option.fontMetrics.horizontalAdvance(data[2] + data[3]))
        return QSize(
            line_width + 2 * self.border_width + 2 * self.padding + line_height,
            line_height * 2 + 2 * self.border_width + 2.5 * self.padding)
