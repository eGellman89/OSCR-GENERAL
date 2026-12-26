"""Shared time selection for the four Analysis tabs."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDoubleSpinBox, QFrame, QHBoxLayout

from .theme import AppTheme
from .translation import tr
from .widgetbuilder import create_button, create_label


class AnalysisRange(QFrame):
    interval_changed = Signal(object)

    def __init__(self, theme: AppTheme):
        super().__init__()
        self.duration = 0.0
        self.interval: tuple[float, float] | None = None
        self._tab = 0
        self._loaded = False
        self._has_events = ()
        self.setStyleSheet(theme.get_style('medium_frame'))
        layout = QHBoxLayout(self)
        margin = round(theme.scale * theme['defaults']['margin'])
        layout.setContentsMargins(margin, 3, margin, 3)
        layout.setSpacing(margin)
        self.start = self._time_field(theme, tr('Start'))
        self.end = self._time_field(theme, tr('End'))
        for field in (self.start, self.end):
            label = create_label(theme, field.accessibleName())
            label.setBuddy(field)
            layout.addWidget(label)
            layout.addWidget(field)
        button_style = {'margin': 0, 'font': ('Overpass', 11, 'medium'), 'padding': (3, 9, 1, 9)}
        self.apply_button = create_button(theme, tr('Apply'), 'toggle_button', button_style)
        self.reset_button = create_button(theme, tr('Reset'), 'button', button_style)
        self.apply_button.clicked.connect(self.apply)
        self.reset_button.clicked.connect(self.reset)
        self.apply_button.setToolTip(tr(
            'Use the entire selected duration, including downtime. The end time is excluded '
            'unless it is the end of the fight.'))
        self.reset_button.setToolTip(tr('Restore full-fight totals and rate calculations.'))
        layout.addWidget(self.apply_button)
        layout.addWidget(self.reset_button)
        self.metrics_button = create_button(
            theme, tr('Metrics'), 'toggle_button', button_style, toggle=False)
        self.metrics_button.setToolTip(tr(
            'Show contribution, hit averages, hits per second, critical and flanking damage, '
            'and target counts in both damage tables.'))
        layout.addWidget(self.metrics_button)
        layout.addStretch()
        self.summary = create_label(theme, '', 'label', {'color': '@mfg'})
        layout.addWidget(self.summary)
        self.set_combat(None)

    def _time_field(self, theme: AppTheme, name: str) -> QDoubleSpinBox:
        field = QDoubleSpinBox()
        field.setAccessibleName(name)
        field.setStyleSheet(theme.get_style_class(
            'QDoubleSpinBox', 'entry', {'margin-top': 0, 'padding': (2, 6, 2, 6)}))
        field.setFont(theme.get_font('slider'))
        field.setDecimals(1)
        field.setSingleStep(0.1)
        field.setSuffix(' s')
        field.setAlignment(Qt.AlignmentFlag.AlignRight)
        field.setMinimumWidth(round(theme.scale * 90))
        field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        field.valueChanged.connect(self._validate)
        field.lineEdit().returnPressed.connect(self.apply)
        return field

    def set_combat(self, duration: float | None):
        self._loaded = duration is not None
        self._has_events = ()
        self.duration = duration or 0.0
        self.setEnabled(self.duration > 0)
        for field in (self.start, self.end):
            field.setRange(0, self.duration)
        self._display(None)

    def set_tab(self, tab: int):
        self._tab = tab
        self.metrics_button.setVisible(tab < 2)
        self._validate()

    def set_coverage(self, has_events: tuple[bool, ...]):
        self._has_events = has_events
        self._validate()

    def _validate(self):
        start, end = self.start.value(), self.end.value()
        changed = (start, end) != (self.interval or (0, self.duration))
        self.apply_button.setEnabled(start < end and (changed or self.interval is None))
        self.reset_button.setEnabled(changed or self.interval is not None)
        if not self._loaded:
            message = tr('Select a combat to analyze')
        elif not self.duration:
            message = tr('Single timestamp  ·  Totals only')
        elif changed:
            message = tr('End must be later than start') if start >= end else (
                f'{end - start:.1f} s  ·  ' + tr('Apply to update all four tables'))
        elif self._has_events and not self._has_events[self._tab]:
            message = f'{end - start:.1f} s  ·  ' + tr('No events in this range')
        elif self.interval is None:
            basis = tr('HPS uses log duration') if self._tab >= 2 else tr('DPS uses each attack span')
            message = f'{tr("Full fight")}  ·  {self.duration:.1f} s  ·  {basis}'
        else:
            message = f'{end - start:.1f} s {tr("selected")}  ·  ' + tr('Rates include downtime')
        self.summary.setText(message)

    def _display(self, interval):
        self.interval = interval
        start, end = interval or (0, self.duration)
        self.start.setValue(start)
        self.end.setValue(end)
        self._validate()

    def preview(self, start: float, end: float):
        """Show the drag bounds without recalculating tables on every mouse move."""
        self.summary.setText(f'{start:.1f}–{end:.1f} s  ·  {end - start:.1f} s')

    def select(self, start: float, end: float):
        """Commit a graph drag or a typed range, at the log's 0.1 s precision."""
        start, end = round(start, 1), round(end, 1)
        if 0 <= start < end <= self.duration:
            previous = self.interval
            self._display((start, end))
            if self.interval != previous:
                self.interval_changed.emit(self.interval)
        else:
            self._validate()

    def apply(self):
        self.select(self.start.value(), self.end.value())

    def reset(self):
        previous = self.interval
        self._display(None)
        if previous is not None:
            self.interval_changed.emit(None)
