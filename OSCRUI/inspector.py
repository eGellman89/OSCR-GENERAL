"""Details for a single damage row, with access to the surrounding encounter."""

from collections import Counter
from functools import lru_cache, partial
from math import ceil

import numpy as np
from pyqtgraph import BarGraphItem, LinearRegionItem, PlotWidget, ScatterPlotItem, mkPen
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QDialog, QDoubleSpinBox,
    QHBoxLayout, QPushButton, QSizePolicy, QTableView, QVBoxLayout)

from OSCR.insights import (
    DamageReport, TICKS_PER_SECOND, emitter, entity_name, identity, longest_gap, npc_stats,
    summarize_runs)
from OSCR.parser import get_flags

from .datamodels import tree_label
from .translation import tr
from .widgetbuilder import create_button, create_combo_box, create_label
from .widgets import CustomPlotAxis

NORMAL = '#8ebeea'
CRITICAL = '#ffc365'
SHIELD = '#b499ef'
DEATH = '#ff737d'
KILL = '#79d1af'
PEAKS = ((5, '#e99b74'), (10, '#98cdea'), (30, '#acafed'))
COLORS = {'Normal': NORMAL, 'Critical': CRITICAL, 'Shield': SHIELD, 'Hull heal': KILL,
          'Shield heal': KILL, 'All': CRITICAL, 'None': NORMAL, 'Mixed': SHIELD}
BUTTON = {'font': ('Overpass', 11, 'medium'), 'margin': 0, 'padding': (4, 8, 2, 8)}


def number(value):
    return '—' if value is None else f'{value:,.2f}'


def seconds(value):
    return '—' if value is None else f'{value:.1f} s'


def percent(value):
    return '—' if value is None else f'{value:.1%}'


def owner(line):
    return entity_name(line.owner_name, line.owner_id)


def target(line):
    return entity_name(line.target_name, line.target_id)


def ability(line):
    name = line.event_name or tr('Unknown ability')
    return name if line.event_id not in ('', '*') else name + ' [no ID]'


def event_cells(event):
    line = event.line
    return (seconds(event.time), event.category, number(event.amount), owner(line), emitter(line),
            ability(line), target(line), line.type or tr('Unclassified'), line.flags, line.event_id)


EVENT_HEADERS = ('Time', 'Hit', 'Amount', 'Owner', 'Source', 'Ability', 'Target', 'Type',
                 'Flags', 'Ability ID')


class DetailModel(QAbstractTableModel):
    """Format only visible rows, including for large raw hit histories."""

    def __init__(self, parent):
        super().__init__(parent)
        self.headers = ()
        self.rows = ()
        self.cells = None
        self.tips = {}

    def replace(self, headers, rows, cells, tips):
        self.beginResetModel()
        self.headers, self.rows, self.cells, self.tips = headers, rows, cells, tips
        self._formatted = lru_cache(maxsize=128)(lambda i: cells(rows[i]))
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def headerData(self, section, orientation, role):
        if orientation == Qt.Orientation.Horizontal and 0 <= section < len(self.headers):
            name = self.headers[section]
            if role == Qt.ItemDataRole.DisplayRole:
                return tr(name)
            if role == Qt.ItemDataRole.ToolTipRole:
                return self.tips.get(name, tr(name))

    def data(self, index, role):
        if not index.isValid():
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole,
                    Qt.ItemDataRole.ForegroundRole):
            value = self._formatted(index.row())[index.column()]
            if role == Qt.ItemDataRole.ForegroundRole:
                if self.headers[index.column()] in ('Hit', 'Crit pattern') and value in COLORS:
                    return QColor(COLORS[value])
                return None
            return str(value)


class DamageInspector(QDialog):
    """Modal snapshot so switching encounters cannot invalidate an inspected row."""

    peak_selected = Signal(float, float)
    TABS = ('Runs', 'Abilities', 'Hits', 'Sources', 'Damage types', 'NPCs', 'Deaths')

    def __init__(self, parent, theme, report: DamageReport, item):
        super().__init__(parent)
        self.setWindowTitle(tr('OSCR General · Damage inspector'))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet(theme.get_style_class('QDialog', 'frame'))
        self.theme = theme
        self.report = report
        direction = tr('Damage Taken') if report.incoming else tr('Damage Out')
        self.path = f'{direction}  ·  {tree_label(item)}'
        self.runs = []
        self.selected_run = None
        self.resize(round(theme.scale * 1110), round(theme.scale * 650))
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setSpacing(round(7 * theme.scale))
        self._heading()
        self._timeline()
        self._navigation()
        self._table()
        self._calculate_runs()
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    def _heading(self):
        report = self.report
        top = QHBoxLayout()
        title = create_label(self.theme, '', 'label_heading')
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setText(self.path)
        title.setWordWrap(True)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(title, stretch=1)
        top.addWidget(create_label(self.theme, f'{report.start:.1f}–{report.end:.1f} s'))
        self.layout_box.addLayout(top)
        stats = QHBoxLayout()
        for label, value, tip in (
                ('Damage', number(report.damage.sum()), 'All logged damage in this row.'),
                ('Active', percent(report.activity), 'Share of one-second bins containing damage.'),
                ('Longest gap', seconds(report.gap), 'Time between successive damaging events.'),
                ('Variation', percent(report.variation),
                 'Standard deviation divided by mean one-second damage, including quiet bins. '
                 'Lower values mean steadier damage.')):
            widget = create_label(self.theme, f'{tr(label)}   {value}', 'label_subhead')
            widget.setToolTip(tr(tip))
            stats.addWidget(widget)
        self.layout_box.addLayout(stats)

    def _timeline(self):
        report = self.report
        font = self.theme.get_font('plot_widget')
        self.chart = PlotWidget(background='#202020', axisItems={
            'bottom': CustomPlotAxis('bottom', font, unit='s'),
            'left': CustomPlotAxis('left', font)})
        self.chart.setMouseEnabled(x=False, y=False)
        self.chart.setMenuEnabled(False)
        self.chart.hideButtons()
        self.chart.setToolTip(tr(
            'Select a peak band to apply its time range. Click a triangle for a death recap '
            'or the diamond for the largest damage event.'))
        self.chart.setMinimumHeight(round(124 * self.theme.scale))
        self.layout_box.addWidget(self.chart, stretch=3)
        step = max(1, ceil((report.length + 1) / 450))
        starts = np.arange(0, report.length + 1, step)
        widths = np.minimum(step, report.length + 1 - starts) / TICKS_PER_SECOND
        x = report.start + starts / TICKS_PER_SECOND + (widths - .1) / 2
        base = np.zeros(len(starts))
        for series, color in zip(report.series, (NORMAL, CRITICAL, SHIELD)):
            values = np.add.reduceat(series, starts)
            self.chart.addItem(BarGraphItem(
                x=x, y0=base.copy(), height=values, width=widths * .85, brush=color, pen=None))
            base += values
        maximum = max(1, base.max())
        self.chart.setXRange(report.start - .05, report.end + .05, padding=.01)
        self.chart.setYRange(0, maximum * 1.45, padding=0)
        self.focus = LinearRegionItem(movable=False, brush=(220, 225, 255, 25),
                                      pen=mkPen('#bbbdce'))
        self.focus.hide()
        self.chart.addItem(self.focus)
        legend = QHBoxLayout()
        for text, color in (('■ Normal', NORMAL), ('■ Critical', CRITICAL), ('■ Shield', SHIELD),
                            ('◆ Biggest hit', '#ffffff'), ('▲ Kill', KILL), ('▼ Player death', DEATH)):
            legend.addWidget(create_label(self.theme, tr(text), style_override={'color': color}))
        legend.addStretch()
        legend.addWidget(create_label(self.theme, f'{step / TICKS_PER_SECOND:g} s / {tr("bar")}'))
        self.layout_box.addLayout(legend)
        self._markers(maximum)
        peaks = QHBoxLayout()
        self.peak_buttons = {}
        for i, (duration, color) in enumerate(PEAKS):
            peak = report.peak(duration)
            title = f'{duration} s {tr("peak")}'
            if peak:
                title += f'   {peak.dps:,.1f} DPS   ·   {peak.start:.1f}–{peak.end:.1f} s'
            else:
                title += '   —'
            button = create_button(
                self.theme, title, 'toggle_button', {**BUTTON, 'border-color': color})
            button.setEnabled(bool(peak))
            self.peak_buttons[duration] = button
            if peak:
                button.setToolTip(tr('Select this exact window in all four Analysis tables.'))
                choose = partial(self._choose_peak, peak)
                button.clicked.connect(choose)
                y = maximum * (1.22 + .08 * i)
                band = self.chart.plot([peak.start, peak.end], [y, y], pen=mkPen(color, width=3))
                band.setCurveClickable(True, width=7)
                band.sigClicked.connect(choose)
            else:
                button.setToolTip(tr('Requires damage and a complete window of this duration.'))
            peaks.addWidget(button)
        self.layout_box.addLayout(peaks)

    def _markers(self, maximum):
        report = self.report
        row_kills = {event.index for event in report.events if get_flags(event.line.flags)[3]}
        points = []
        for i, death in enumerate(report.deaths):
            player = death.line.target_id.startswith('P')
            if player or death.index in row_kills:
                points.append(dict(pos=(death.time, maximum * (1.12 if player else 1.05)),
                                   symbol='t' if player else 't1', brush=DEATH if player else KILL,
                                   data=i))
        size = max(7, round(12 * self.theme.scale))
        self.markers = ScatterPlotItem(size=size, pen=None, hoverable=True, hoverSize=size + 4,
                                       tip=self._marker_tip)
        self.markers.addPoints(points)
        self.markers.sigClicked.connect(self._marker_clicked)
        self.chart.addItem(self.markers)
        if report.biggest:
            hit = report.biggest
            self.biggest_marker = ScatterPlotItem(
                [hit.time], [hit.amount], symbol='d', size=size, brush='w', pen='#222222',
                hoverable=True, tip=lambda **_: f'{ability(hit.line)} · {number(hit.amount)}')
            self.biggest_marker.sigClicked.connect(self._show_biggest)
            self.chart.addItem(self.biggest_marker)

    def _show_biggest(self, *args):
        hit = self.report.biggest
        self.show_tab(2)
        self.table.selectRow(self.report.events.index(hit))
        self.table.scrollTo(self.table.currentIndex())
        self._highlight([hit])

    def _marker_tip(self, x, y, data):
        death = self.report.deaths[data]
        return f'{seconds(death.time)}  {owner(death.line)} → {target(death.line)}'

    def _marker_clicked(self, plot, points, *args):
        if points:
            self.show_tab(6)
            self.death_picker.setCurrentIndex(points[0].data())

    def _choose_peak(self, peak, *args):
        self.accept()
        self.peak_selected.emit(peak.start, peak.end)

    def _navigation(self):
        theme = self.theme
        tabs = QHBoxLayout()
        self.buttons = QButtonGroup(self)
        for index, name in enumerate(self.TABS):
            button = create_button(theme, tr(name), 'tab_button', BUTTON, toggle=False)
            self.buttons.addButton(button, index)
            tabs.addWidget(button)
        self.buttons.idClicked.connect(self.show_tab)
        tabs.addStretch()
        self.layout_box.addLayout(tabs)
        controls = QHBoxLayout()
        self.split_label = create_label(theme, tr('Split after a gap over'))
        self.gap = QDoubleSpinBox()
        self.gap.setAccessibleName(tr('Gap between runs'))
        self.gap.setFont(theme.get_font('slider'))
        self.gap.setStyleSheet(theme.get_style_class('QDoubleSpinBox', 'entry', {'margin': 0}))
        self.gap.setRange(.1, 120)
        self.gap.setDecimals(1)
        self.gap.setSingleStep(.5)
        self.gap.setSuffix(' s')
        self.gap.setValue(3)
        self.gap.setKeyboardTracking(False)
        self.gap.valueChanged.connect(self._calculate_runs)
        self.all_hits = create_button(theme, tr('All hits'), 'toggle_button', BUTTON)
        self.all_hits.clicked.connect(lambda: self.show_tab(2))
        self.death_picker = create_combo_box(theme)
        self.death_picker.setAccessibleName(tr('Killing blow'))
        self.death_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.death_picker.setMinimumContentsLength(28)
        self.death_picker.setMaximumWidth(round(450 * theme.scale))
        self.death_picker.currentIndexChanged.connect(self._recap)
        self.lookback = create_combo_box(theme)
        self.lookback.setAccessibleName(tr('Death history'))
        for duration in (5, 10):
            self.lookback.addItem(f'{duration} s', duration)
        self.lookback.currentIndexChanged.connect(self._recap)
        self.hint = create_label(theme, '', style_override={'color': '@mfg'})
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        self.hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        for widget in (self.split_label, self.gap, self.all_hits, self.death_picker, self.lookback):
            controls.addWidget(widget)
        controls.addWidget(self.hint, stretch=1)
        self.layout_box.addLayout(controls)

    def _table(self):
        theme = self.theme
        self.table = QTableView()
        self.model = DetailModel(self.table)
        self.table.setModel(self.model)
        self.table.setStyleSheet(theme.get_style_class('QTableView', 'table', {'margin': 0}))
        self.table.setFont(theme.get_font('table', ('Roboto Mono', 10, 'normal')))
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(round(20 * theme.scale))
        self.table.verticalHeader().setDefaultSectionSize(round(26 * theme.scale))
        header = self.table.horizontalHeader()
        header.setStyleSheet(theme.get_style_class('QHeaderView', 'table_header'))
        header.setFont(theme.get_font('table_header'))
        header.setResizeContentsPrecision(40)
        self.table.clicked.connect(self._row_clicked)
        self.layout_box.addWidget(self.table, stretch=5)
        footer = QHBoxLayout()
        self.note = create_label(theme, '', style_override={'color': '@mfg'})
        self.note.setWordWrap(True)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self.note, stretch=1)
        self.copy_button = create_button(theme, tr('Copy rows'), 'toggle_button', BUTTON)
        self.copy_button.setToolTip(tr('Copy selected rows, or the whole table if none are selected.'))
        self.copy_button.clicked.connect(self.copy_rows)
        QShortcut(QKeySequence.StandardKey.Copy, self.table, self.copy_rows)
        footer.addWidget(self.copy_button)
        close = create_button(theme, tr('Close'), 'button', BUTTON)
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        self.layout_box.addLayout(footer)

    def copy_rows(self):
        selected = sorted(index.row() for index in self.table.selectionModel().selectedRows())
        title = self.TABS[self.tab]
        scope = self.path if self.tab < 5 else tr('Encounter')
        context = f'{scope} · {title} · {self.report.start:.1f}–{self.report.end:.1f} s'
        if self.tab in (0, 1) or self.selected_run:
            context += f' · {tr("Inferred runs, gap over")} {self.gap.value():.1f} s'
        if self.selected_run:
            events = self.selected_run.events
            context += f' · {tr("Run")} {events[0].time:.1f}–{events[-1].time:.1f} s'
        elif self.tab == 6:
            context += f' · {self.death_picker.currentText()} · {self.lookback.currentText()}'
        output = [context, '\t'.join(self.model.headers)]
        for i in selected or range(len(self.model.rows)):
            output.append('\t'.join(map(str, self.model.cells(self.model.rows[i]))))
        QApplication.clipboard().setText('\n'.join(output))

    def _display(self, headers, rows, cells, hint, note, tips=None):
        self.hint.setText(hint)
        self.note.setText(note)
        self.model.replace(headers, rows, cells, tips or {})
        self.table.resizeColumnsToContents()
        for i in range(len(headers)):
            width = self.table.columnWidth(i) + round(14 * self.theme.scale)
            self.table.setColumnWidth(i, min(width, round(310 * self.theme.scale)))
        self.table.scrollToTop()
        self.copy_button.setEnabled(bool(rows))

    def _calculate_runs(self):
        self.runs = self.report.runs(self.gap.value())
        self.show_tab(1 if self.buttons.checkedId() == 1 else 0)

    def show_tab(self, index, run=None):
        self.tab = index
        self.buttons.button(index).setChecked(True)
        self.split_label.setVisible(index in (0, 1))
        self.gap.setVisible(index in (0, 1))
        self.all_hits.setVisible(index == 2 and run is not None)
        self.death_picker.setVisible(index == 6 and bool(self.report.deaths))
        self.lookback.setVisible(index == 6 and bool(self.report.deaths))
        self.focus.hide()
        self.selected_run = run
        if index == 0:
            self._runs()
        elif index == 1:
            self._abilities()
        elif index == 2:
            events = run.events if run else self.report.events
            if run:
                self._highlight(events)
            self._display(EVENT_HEADERS, events, event_cells,
                          tr('One inferred run') if run else tr('All events in this row'),
                          tr('Shield entries and misses are shown separately from hull hit counts.'))
        elif index in (3, 4):
            self._breakdown(index == 4)
        elif index == 5:
            self._npcs()
        elif index == 6:
            self._deaths()

    def _highlight(self, events):
        self.focus.setRegion((events[0].time - .05, events[-1].time + .05))
        self.focus.show()

    def _row_clicked(self, index):
        if self.tab == 0:
            self.show_tab(2, self.runs[index.row()])
        elif self.tab in (2, 6):
            event = self.model.rows[index.row()]
            if event.time >= self.report.start:
                self._highlight([event])

    def _runs(self):
        patterns = Counter(run.pattern for run in self.runs)
        summary = '   ·   '.join(f'{patterns[name]} {title}' for name, title in (
            ('All', 'all crit'), ('None', 'no crit'), ('Mixed', 'mixed'),
            ('Single hit', 'single'), ('No hull hits', 'without hull hits')) if patterns[name])
        self._display(
            ('Start', 'Last', 'Ability', 'Source', 'Crit pattern', 'Crits / hits', 'Damage',
             'Targets', 'Owner', 'Ability ID'), self.runs, self._run_cells,
            tr('Runs') + '    ' + summary,
            tr('Runs are inferred per owner, ability and source. Select one to see its hits. '
               'Uniform hits alone cannot establish how the game rolls criticals.'),
            {'Crits / hits': tr('Critical hits out of positive non-miss hull hits.'),
             'Damage': tr('Hull and shield damage, counted once per logged line.'),
             'Targets': tr('Distinct recipients with damage during this run.'),
             'Last': tr('Last recorded event, which may precede the effect ending.')})

    @staticmethod
    def _run_cells(run):
        first = run.events[0]
        line = first.line
        targets = {identity(e.line.target_id, e.line.target_name) for e in run.events if e.amount}
        return (seconds(first.time), seconds(run.events[-1].time), ability(line), emitter(line),
                run.pattern, f'{run.crits} / {len(run.hits)}', number(run.damage), len(targets),
                owner(line), line.event_id)

    def _abilities(self):
        def cells(summary):
            line = summary.runs[0].events[0].line
            matching, eligible = summary.uniform
            uniform = f'{matching} / {eligible}' if eligible else '—'
            return (ability(line), len(summary.runs), uniform, number(summary.mean), number(summary.low),
                    number(summary.high), number(summary.deviation), percent(summary.activity),
                    *(summary.patterns.get(pattern, 0) for pattern in ('All', 'None', 'Mixed')),
                    owner(line), line.event_id)
        self._display(
            ('Ability', 'Runs', 'Uniform', 'Avg dmg', 'Min', 'Max', 'Std dev', 'Active', 'All', 'None',
             'Mixed', 'Owner', 'Ability ID'), summarize_runs(self.report, self.runs), cells,
            tr('Damage per inferred run, across sources'),
            tr('Activity counts one-second bins with damage. Single hits and shield-only runs '
               'are excluded from the three critical patterns. A selection can clip runs.'),
            {'Uniform': tr('All-critical or no-critical runs out of all runs with two or more hull hits.'),
             'Avg dmg': tr('Total damage divided by observed runs, including incomplete runs.'),
             'Std dev': tr('Population standard deviation of total damage per run.'),
             'Active': tr('Fraction of one-second bins with damage in this selection.')})

    def _breakdown(self, by_type):
        def cells(events):
            line = events[0].line
            amount = sum(e.amount for e in events)
            total = self.report.damage.sum()
            common = (emitter(line), owner(line), number(amount), percent(amount / total if total else None),
                      seconds(events[0].time), seconds(events[-1].time), seconds(longest_gap(events)))
            return ((line.type or tr('Unclassified'),) + common) if by_type else common
        headers = ('Source', 'Owner', 'Damage', 'Share', 'First', 'Last', 'Longest gap')
        if by_type:
            headers = ('Type',) + headers
        self._display(
            headers, self.report.breakdown(by_type), cells,
            tr('Logged damage type and source') if by_type else tr('Damage by emitting source'),
            tr('First and last refer to observed actions. Gaps measure time between damage events. '
               'Shield damage keeps its logged type.'),
            {'Share': tr('Source damage divided by damage in the inspected row.')})

    def _npcs(self):
        self._display(
            ('NPC', 'Count', 'Kills', 'Deaths', 'Dealt', 'Taken', 'Logged type'),
            npc_stats(self.report.encounter),
            lambda s: (s.name, s.count, s.kills, s.deaths, number(s.dealt), number(s.taken), s.kind),
            tr('All NPC combatants in this time range'),
            tr('NPCs are grouped by logged type. Names and damage alone cannot establish allegiance.'))

    def _deaths(self):
        if not self.report.deaths:
            self._display(EVENT_HEADERS, [], event_cells, tr('No killing blows in this range'),
                          tr('Select a wider range to look for recorded deaths.'))
            return
        if not self.death_picker.count():
            self.death_picker.blockSignals(True)
            first_player = None
            for i, event in enumerate(self.report.deaths):
                if first_player is None and event.line.target_id.startswith('P'):
                    first_player = i
                self.death_picker.addItem(
                    f'{seconds(event.time)}  {target(event.line)}  ←  {owner(event.line)}')
            self.death_picker.setCurrentIndex(first_player or 0)
            self.death_picker.blockSignals(False)
        self._recap()

    def _recap(self):
        if self.death_picker.currentIndex() < 0:
            return
        death = self.report.deaths[self.death_picker.currentIndex()]
        history = self.report.recap(death, self.lookback.currentData())
        self._highlight(history)
        totals = Counter()
        for event in history:
            if event.category.endswith('heal'):
                totals['healing'] += event.amount
            else:
                totals['shield' if event.line.type == 'Shield' else 'hull'] += event.amount
        self._display(
            EVENT_HEADERS, history, event_cells,
            f'Hull {totals["hull"]:,.0f}   ·   Shield {totals["shield"]:,.0f}   ·   Heals {totals["healing"]:,.0f}',
            tr('Incoming events for this victim through the killing blow, including history before '
               'the selection. Health remaining is unknown.'))
        self.table.scrollToBottom()
