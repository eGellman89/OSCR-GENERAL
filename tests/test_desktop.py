"""Drive the real Analysis controls, graphs, tables and clipboard without a display."""

import os
import sys
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QItemSelectionModel, QModelIndex, QPointF, Qt
from PySide6.QtTest import QTest

from main import Launcher, OSCRUI
from OSCR import OSCR
from OSCRUI.inspector import DamageInspector
from OSCRUI.config import OSCRSettings
from tests.fixtures import MEDIC, PILOT, REPAIR, encounter, event, team_fight


class AnalysisDesktopTest(TestCase):
    @classmethod
    def setUpClass(cls):
        folder = cls.enterClassContext(TemporaryDirectory())
        cls.enterClassContext(patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen'}))
        cls.ui = OSCRUI(
            Namespace(config_dir=folder), Launcher.base_path(), Launcher.__version__)
        cls.addClassCleanup(cls.ui.window.close)
        cls.widgets = cls.ui.widgets
        cls.bridge = cls.ui.parser
        cls.editor = cls.widgets.analysis_range
        cls.grouping = cls.widgets.analysis_grouping
        cls.tree = cls.ui.tables.damage_out_table
        cls.plot = cls.ui.graphs.damage_out_plot

    def setUp(self):
        # Exceptions raised inside Qt callbacks would otherwise only go to stderr.
        self.errors = []
        self.enterContext(patch.object(sys, 'excepthook', lambda _, error, tb: self.errors.append(error)))
        self.addCleanup(self.check_errors)
        self.ui.app.clipboard().clear()
        self.widgets.switch_main_tab(0)
        self.widgets.switch_overview_tab(0)
        self.widgets.switch_analysis_tab(0)
        self.grouping.setCurrentIndex(0)
        self.editor.metrics_button.setChecked(False)
        self.combat = team_fight()
        self.bridge._parser.combats = [self.combat]
        self.bridge.show_combat(0)
        self.process()

    def check_errors(self):
        self.process()
        if self.errors:
            raise self.errors[0]

    def process(self):
        for _ in range(3):
            self.ui.app.processEvents()

    def open_analysis(self):
        self.widgets.main_menu_buttons[1].click()
        self.process()
        self.assertEqual(self.widgets.main_tabber.currentIndex(), 1)

    def child(self, parent, text):
        model = self.tree.model()
        for i in range(model.rowCount(parent)):
            index = model.index(i, 0, parent)
            if index.data() == text:
                return index
        self.fail(f'{text} missing under {parent.data()}')

    def click_row(self, index):
        self.tree.scrollTo(index)
        self.process()
        QTest.mouseClick(self.tree.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, self.tree.visualRect(index).center())
        self.process()

    @staticmethod
    def point(plot, seconds):
        widget = plot._plot
        view = widget.getViewBox()
        scene = view.mapViewToScene(QPointF(seconds, view.viewRange()[1][1] / 2))
        return widget.mapFromScene(scene)

    def drag(self, plot, start, end):
        target = plot._plot.viewport()
        button = Qt.MouseButton.LeftButton
        modifiers = Qt.KeyboardModifier.NoModifier
        previous = self.editor.interval
        QTest.mousePress(target, button, modifiers, self.point(plot, start))
        QTest.mouseMove(target, self.point(plot, end))
        self.assertEqual(self.editor.interval, previous)
        self.assertIn(f'{min(start, end):.1f}–{max(start, end):.1f} s', self.editor.summary.text())
        QTest.mouseRelease(target, button, modifiers, self.point(plot, end))
        self.process()

    def test_browsing_with_auto_scan_replaces_the_selected_fight(self):
        self.open_analysis()
        self.grouping.setCurrentIndex(1)
        self.editor.select(1, 11)
        log = Path(__file__).resolve().parents[1] / 'examples' / 'analysis-demo.log'
        with (
            patch.object(self.ui.settings, 'auto_scan', True),
            patch('OSCRUI.sidebar.browse_path', return_value=log),
        ):
            self.ui.sidebar.browse_log()
            self.assertIsNone(self.editor.interval)
            self.assertIsNone(self.tree.model()._root)
            # Process the first combat, then the signal that the file is exhausted.
            for _ in range(2):
                self.bridge._thread.join(timeout=5)
                self.assertFalse(self.bridge._thread.is_alive())
                self.process()
        self.assertEqual(self.bridge.analyzed_combats.rowCount(), 1)
        self.assertEqual(self.bridge.analyzed_combats.index(0, 0).data()[1], 'Combat · Drone')
        self.assertEqual(self.bridge.current_combat.map, 'Combat')
        self.open_analysis()
        self.assertEqual(self.editor.end.value(), 19)
        self.assertIsNone(self.editor.interval)
        pilot = self.child(self.tree.model().player_index, 'Pilot@Test')
        pulse = self.child(pilot, 'Pulse')
        self.assertEqual(pulse.internalPointer().data[2], 2000)
        self.assertEqual(self.child(pulse, 'Direct').internalPointer().data[2], 1000)
        self.editor.select(1, 11)
        self.assertEqual(self.tree.model()._player.get_child(0).data[1], 100)
        self.assertEqual(self.bridge.heal_out_model._player.get_child(0).data[1], 18)

    def test_comparison_freeze_clear_and_keyboard_apply(self):
        self.open_analysis()
        root = self.tree.model().player_index
        self.click_row(self.child(root, 'Pilot@Test'))
        self.plot.toggle_freeze(True)
        self.addCleanup(self.plot.toggle_freeze, False)
        self.click_row(self.child(root, 'Wing@Other'))
        self.assertEqual(len(self.plot._bar_item_queue), 1)
        self.editor.start.setValue(1)
        self.editor.end.setValue(11)
        QTest.keyClick(self.editor.end, Qt.Key.Key_Return)
        self.process()
        self.assertEqual(self.editor.interval, (1, 11))
        self.assertEqual(self.plot._bars[-1].opts['height'].sum(), 1000)
        self.plot.clear()
        self.assertEqual(len(self.plot._bars), 1)
        self.assertEqual(self.plot._bars[0].opts['height'].sum(), 1760)
        self.assertEqual(self.plot._region.getRegion(), (1, 11))

    def test_graph_compares_distinct_abilities_with_long_paths(self):
        name = 'Gravimetric Particle Generator – Controlled Singularity'
        fight = encounter(*(event(i, ability=(f'{name} {i}', f'Test.{i}')) for i in range(6)))
        self.bridge.show_combat(combat=fight)
        self.open_analysis()
        self.grouping.setCurrentIndex(1)
        actor = self.tree.model()._player.get_child(0)
        for ability in actor._children:
            self.plot.add_bar(ability.get_child(0).get_child(0))
        self.process()
        self.assertEqual(len(self.plot._bar_item_queue), 5)
        self.assertEqual(len({label.text() for label, _ in self.plot._series_labels}), 5)
        for label, path in self.plot._series_labels:
            self.assertIn('Pilot@Test', path)
            self.assertEqual(label.parentWidget().toolTip(), path)

    def test_graph_drag_syncs_all_tables_and_preserves_plotted_row(self):
        self.assertIsNone(self.bridge._analysis)
        self.open_analysis()
        self.assertEqual(self.grouping.currentText(), 'By Source')
        self.grouping.setCurrentIndex(1)
        model = self.tree.model()
        pilot = self.child(model.player_index, 'Pilot@Test')
        self.tree.expand(pilot)
        self.click_row(self.child(pilot, 'Pulse'))
        self.assertEqual(self.plot._bar_item_queue[0].data[2], 1150)
        self.drag(self.plot, 11, 1)
        self.assertEqual(self.editor.interval, (1, 11))
        self.assertEqual(self.plot._bar_item_queue[0].data[2], 1000)
        self.assertEqual(self.plot._bars[-1].opts['height'].sum(), 1000)
        self.assertEqual(self.plot._bars[0].opts['height'].sum(), 1760)
        self.assertTrue(self.tree.isExpanded(self.child(model.player_index, 'Pilot@Test')))
        self.ui.copy_analysis_callback()
        self.assertIn('Pilot@Test › Pulse', self.ui.app.clipboard().text())
        self.assertIn('[Total Damage] 1,000.00', self.ui.app.clipboard().text())
        self.assertIn('1.0–11.0 s', self.ui.app.clipboard().text())
        for tab, expected_rate in enumerate((100, 4, 18, 18)):
            self.widgets.analysis_menu_buttons[tab].click()
            self.process()
            plot = self.ui.graphs.analysis_plots[tab]
            self.assertTrue(plot._region.isVisible())
            self.assertEqual(plot._region.getRegion(), (1, 11))
            table = self.ui.tables.get_analysis_table(tab)
            actor = table.model()._player.get_child(0)
            self.assertEqual(actor.data[1], expected_rate)
            self.assertEqual(actor.data[19 if tab < 2 else 11], 10)
        self.grouping.setCurrentIndex(2)
        self.assertEqual(self.editor.interval, (1, 11))
        self.assertEqual(self.plot._bar_item_queue, [])
        self.widgets.switch_analysis_tab(0)
        self.assertTrue(self.child(self.child(model.player_index, 'Pilot@Test'), 'Drone 10').isValid())
        self.process()
        QTest.mouseDClick(self.plot._plot.viewport(), Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier, self.point(self.plot, 5))
        self.process()
        self.assertIsNone(self.editor.interval)
        for plot in self.ui.graphs.analysis_plots:
            self.assertFalse(plot._region.isVisible())

    def test_exact_range_keyboard_reset_empty_and_replacement_combat(self):
        self.open_analysis()
        for field, value in ((self.editor.start, '4.9'), (self.editor.end, '5.1')):
            field.setFocus()
            field.selectAll()
            QTest.keyClicks(field, value)
        self.editor.apply_button.click()
        self.assertEqual(self.editor.interval, (4.9, 5.1))
        pilot = self.tree.model()._player.get_child(0)
        self.assertEqual(pilot.data[1], 4000)
        self.assertEqual(pilot.data[2], 800)
        self.editor.start.setValue(5.1)
        self.assertFalse(self.editor.apply_button.isEnabled())
        self.assertEqual(self.editor.interval, (4.9, 5.1))
        self.editor.end.setValue(8)
        self.editor.apply_button.click()
        self.assertEqual(self.tree.model()._player.child_count, 0)
        self.assertEqual(self.tree.model()._npc.child_count, 0)
        self.assertIn('No events', self.editor.summary.text())
        self.ui.tables.copy_analysis_data(0, 'Global Max One Hit')
        self.assertEqual(self.ui.app.clipboard().text(), '')
        self.editor.reset_button.click()
        self.assertEqual(self.editor.end.value(), 20)
        self.assertIsNone(self.editor.interval)
        self.assertEqual(self.tree.model()._player.child_count, 2)
        self.editor.select(4.9, 5.1)
        self.bridge._parser.combats.append(encounter(event(0), event(3), combat_id=1))
        self.bridge.show_combat(1)
        self.process()
        self.assertIsNone(self.editor.interval)
        self.assertEqual(self.editor.end.value(), 3)
        self.assertEqual(self.tree.model()._player.get_child(0).data[2], 200)
        self.assertFalse(self.plot._region.isVisible())
        self.assertEqual(self.plot._bar_item_queue, [])

    def test_saved_column_choices_survive_regrouping_and_range_changes(self):
        with TemporaryDirectory() as folder:
            path = Path(folder, 'settings.ini')
            settings = OSCRSettings(path)
            settings.dmg_columns[2] = False
            settings.heal_columns[3] = False
            settings.store_settings()
            settings._settings.sync()
            restored = OSCRSettings(path)
            self.assertEqual(restored.dmg_columns, settings.dmg_columns)
            self.assertEqual(restored.heal_columns, settings.heal_columns)
            with (
                patch.object(self.ui.settings, 'dmg_columns', restored.dmg_columns),
                patch.object(self.ui.settings, 'heal_columns', restored.heal_columns),
            ):
                self.open_analysis()
                self.grouping.setCurrentIndex(2)
                self.editor.select(1, 11)
                for tab in range(4):
                    table = self.ui.tables.get_analysis_table(tab)
                    self.assertFalse(table.isColumnHidden(1))
                    self.assertTrue(table.isColumnHidden(3 if tab < 2 else 4))

    def test_sort_and_copy_distinguish_two_owners_same_ability(self):
        self.open_analysis()
        self.grouping.setCurrentIndex(1)
        self.editor.select(0, 20)
        self.tree.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        model = self.tree.model()
        self.assertEqual(model.index(0, 0, model.player_index).data(), 'Pilot@Test')
        for owner in ('Pilot@Test', 'Wing@Other'):
            actor = self.child(model.player_index, owner)
            self.tree.expand(actor)
            ability = self.child(actor, 'Pulse')
            self.tree.selectionModel().select(
                ability, QItemSelectionModel.SelectionFlag.Select
                | QItemSelectionModel.SelectionFlag.Rows)
        self.tree.sortByColumn(2, Qt.SortOrder.DescendingOrder)
        self.assertEqual(model.index(0, 0, model.player_index).data(), 'Wing@Other')
        self.ui.copy_analysis_callback()
        text = self.ui.app.clipboard().text()
        self.assertIn('By Ability', text)
        self.assertIn('0.0–20.0 s', text)
        self.assertIn('Pilot@Test › Pulse', text)
        self.assertIn('Wing@Other › Pulse', text)
        self.ui.copy_analysis_table_callback()
        raw = self.ui.app.clipboard().text().splitlines()
        self.assertEqual(len(raw), 3)
        self.assertIn('0.0–20.0 s', raw[0])
        self.assertEqual({line.split('\t')[0] for line in raw[1:]},
                         {'Pilot@Test › Pulse', 'Wing@Other › Pulse'})
        for mode in ('Magnitude', 'Magnitude / s', 'Global Max One Hit', 'Max One Hit'):
            self.ui.tables.copy_analysis_data(0, mode)
            self.assertIn('0.0–20.0 s', self.ui.app.clipboard().text())

    def test_inclusive_overview_keeps_standard_results_separate(self):
        model = self.bridge.overview_table_model
        self.assertEqual(model._index, ['Pilot@Test', 'Wing@Other'])
        original = self.combat.get_export()
        self.widgets.overview_menu_buttons[3].click()
        self.process()
        self.assertEqual(model._index, ['Medic@Doc', 'Pilot@Test', 'Wing@Other'])
        self.assertEqual(model.index(0, 0).data(), '9.00')
        self.assertEqual(model.index(0, 2).data(), '100.00%')
        self.assertEqual(model.index(1, 3).data(), '180.00')
        self.assertIn('including gaps', model.headerData(
            6, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole))
        self.bridge.copy_summary_data()
        self.assertIn('@Doc 9.00', self.ui.app.clipboard().text())
        self.open_analysis()
        self.editor.select(1, 11)
        self.widgets.switch_main_tab(0)
        self.assertEqual(model.index(0, 0).data(), '9.00')
        self.widgets.overview_menu_buttons[0].click()
        self.assertEqual(model._index, ['Pilot@Test', 'Wing@Other'])
        self.assertEqual(self.combat.get_export(), original)
        self.bridge.copy_summary_data()
        self.assertNotIn('@Doc', self.ui.app.clipboard().text())

    def test_healing_only_and_zero_duration(self):
        for duration in (10, 0):
            only = encounter(*[event(t, -90, owner=MEDIC, target=PILOT, ability=REPAIR,
                                     kind='HitPoints') for t in (0, duration)])
            self.widgets.switch_main_tab(0)
            self.widgets.switch_overview_tab(0)
            self.bridge.show_combat(combat=only)
            self.assertEqual(self.widgets.overview_tabber.currentIndex(), 3)
            self.assertEqual(self.bridge.overview_table_model._index, ['Medic@Doc', 'Pilot@Test'])
            self.assertFalse(only.players)
            self.open_analysis()
            self.widgets.switch_analysis_tab(2)
            self.process()
            self.assertEqual(self.editor.isEnabled(), bool(duration))
            healer = self.bridge.heal_out_model._player.get_child(0)
            self.assertEqual(healer.data[1], 18 if duration else 0)
            self.assertEqual(healer.data[2], 180)

    def inspect_storm(self):
        log = Path(__file__).resolve().parents[1] / 'examples' / 'critical-runs-demo.log'
        with TemporaryDirectory() as folder:
            parser = OSCR(settings={'templog_folder_path': folder})
            self.assertEqual(parser.analyze_log_file(str(log), max_combats=1), [0])
            self.bridge.show_combat(combat=parser.combats[0])
        self.open_analysis()
        self.grouping.setCurrentIndex(1)
        pilot = self.child(self.tree.model().player_index, 'Pilot@Test')
        self.tree.expand(pilot)
        self.click_row(self.child(pilot, 'Plasma Storm'))
        self.widgets.inspect_button.click()
        self.process()
        dialog = self.ui.app.activeModalWidget()
        self.assertIsInstance(dialog, DamageInspector)
        self.assertIn('Plasma Storm', dialog.path)
        return dialog

    def test_inspector_run_patterns_filters_and_copy(self):
        dialog = self.inspect_storm()
        try:
            model = dialog.model
            self.assertEqual(model.rowCount(), 4)
            self.assertEqual([model.index(r, 4).data() for r in range(4)],
                             ['All', 'None', 'Mixed', 'Single hit'])
            self.assertEqual(model.index(0, 5).data(), '5 / 5')
            self.assertEqual(model.index(0, 6).data(), '2,090.00')
            dialog.buttons.button(1).click()
            self.assertEqual(model.index(0, 2).data(), '2 / 3')
            self.assertEqual(model.index(0, 3).data(), '1,210.00')
            dialog.buttons.button(0).click()
            self.process()
            QTest.mouseClick(dialog.table.viewport(), Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier,
                             dialog.table.visualRect(model.index(0, 0)).center())
            self.process()
            self.assertEqual(dialog.tab, 2)
            self.assertEqual(model.rowCount(), 6)
            self.assertEqual(model.index(0, 1).data(), 'Shield')
            self.assertEqual(model.index(1, 1).data(), 'Critical')
            dialog.copy_button.click()
            text = self.ui.app.clipboard().text()
            self.assertIn('Run 0.0–3.0 s', text)
            self.assertIn('Plasma Storm', text)
            dialog.all_hits.click()
            self.assertEqual(model.rowCount(), 18)
            dialog.buttons.button(0).click()
            dialog.gap.setValue(12)
            self.assertEqual(model.rowCount(), 2)
            self.assertEqual([model.index(r, 4).data() for r in range(2)], ['Mixed', 'Mixed'])
            for tab, count in ((3, 2), (4, 3), (5, 1)):
                dialog.buttons.button(tab).click()
                self.assertEqual(model.rowCount(), count)
            self.assertEqual(model.index(0, 0).data(), 'Drone')
            self.assertEqual(model.index(0, 1).data(), '2')
        finally:
            dialog.reject()

    def test_death_marker_recap_and_peak_selection(self):
        dialog = self.inspect_storm()
        try:
            chart = dialog.chart
            biggest = dialog.biggest_marker.points()[0]
            pos = chart.mapFromScene(chart.getViewBox().mapViewToScene(biggest.pos()))
            QTest.mouseClick(chart.viewport(), Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, pos)
            self.process()
            self.assertEqual(dialog.tab, 2)
            self.assertEqual(dialog.table.currentIndex().data(), '3.0 s')
            point = dialog.markers.points()[0]
            pos = chart.mapFromScene(chart.getViewBox().mapViewToScene(point.pos()))
            QTest.mouseClick(chart.viewport(), Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, pos)
            self.process()
            self.assertEqual(dialog.tab, 6)
            self.assertEqual(dialog.model.rowCount(), 4)
            self.assertEqual(dialog.model.index(2, 1).data(), 'Hull heal')
            self.assertEqual(dialog.model.index(3, 8).data(), 'Critical|Kill')
            dialog.lookback.setCurrentIndex(1)
            self.assertEqual(dialog.model.rowCount(), 4)
            dialog.death_picker.setCurrentIndex(1)
            self.assertIn('Drone 10', dialog.death_picker.currentText())
            self.assertEqual(dialog.model.index(dialog.model.rowCount() - 1, 8).data(), 'Kill')
        except BaseException:
            dialog.reject()
            raise
        dialog.peak_buttons[5].click()
        self.process()
        self.assertEqual(self.editor.interval, (0, 5))
        self.assertEqual(self.tree.model()._player.get_child(0).data[1], 418)
        for plot in self.ui.graphs.analysis_plots:
            self.assertEqual(plot._region.getRegion(), (0, 5))
        self.assertIsNone(self.ui.app.activeModalWidget())

    def test_optional_metrics_preserve_selection_and_explain_denominators(self):
        self.open_analysis()
        model = self.tree.model()
        self.click_row(self.child(model.player_index, 'Pilot@Test'))
        for expected_count in (30, 22, 30):
            self.editor.metrics_button.click()
            self.assertEqual(self.tree.header().count(), expected_count)
            self.assertEqual(len(self.tree.selectedIndexes()), expected_count)
            self.assertEqual(self.tree.currentIndex().data(), 'Pilot@Test')
        self.assertEqual(self.tree.header().logicalIndex(3), 22)
        self.assertIn('elapsed seconds', model.headerData(
            25, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole))
        self.editor.select(1, 11)
        self.tree.sortByColumn(24, Qt.SortOrder.AscendingOrder)
        self.ui.copy_analysis_callback()
        self.assertIn('[Avg crit] 800.00', self.ui.app.clipboard().text())
        self.assertIn('[Share] 100.00%', self.ui.app.clipboard().text())
        self.widgets.switch_analysis_tab(1)
        self.assertEqual(self.bridge.damage_in_model.header_data[28], 'Attackers')
        self.assertIn('owners', self.bridge.damage_in_model.headerData(
            28, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole))
        self.widgets.switch_analysis_tab(2)
        self.assertFalse(self.widgets.inspect_button.isVisible())
        self.assertFalse(self.editor.metrics_button.isVisible())
        self.widgets.switch_analysis_tab(0)
        self.editor.metrics_button.click()
        self.assertLess(self.tree.header().sortIndicatorSection(), 22)
        self.editor.select(6, 9)
        self.assertFalse(self.widgets.inspect_button.isEnabled())

    def test_inspector_near_start_and_short_fight(self):
        self.open_analysis()
        self.editor.select(0, 2)
        self.widgets.inspect_button.click()
        self.process()
        dialog = self.ui.app.activeModalWidget()
        self.assertIsInstance(dialog, DamageInspector)
        try:
            self.assertTrue(all(not button.isEnabled() for button in dialog.peak_buttons.values()))
            dialog.buttons.button(6).click()
            self.assertEqual(dialog.model.rowCount(), 0)
            self.assertIn('No killing blows', dialog.hint.text())
        finally:
            dialog.reject()

    def test_damage_taken_inspector_includes_healing_before_selected_range(self):
        self.open_analysis()
        self.widgets.switch_analysis_tab(1)
        self.editor.select(10, 12)
        self.widgets.inspect_button.click()
        self.process()
        dialog = self.ui.app.activeModalWidget()
        self.assertIsInstance(dialog, DamageInspector)
        try:
            self.assertIn('Damage Taken', dialog.path)
            self.assertEqual(dialog.report.damage.sum(), 100)
            dialog.buttons.button(6).click()
            self.assertEqual(dialog.model.rowCount(), 1)
            dialog.lookback.setCurrentIndex(1)
            self.assertEqual(dialog.model.rowCount(), 4)
            self.assertEqual(dialog.model.index(2, 1).data(), 'Shield heal')
            self.assertIn('Heals 180', dialog.hint.text())
        finally:
            dialog.reject()
