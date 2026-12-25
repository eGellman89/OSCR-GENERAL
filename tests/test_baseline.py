"""Baseline checks for the bundled parser and desktop application."""

import os
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from OSCR import OSCR


class ParserTest(TestCase):
    def test_mixed_sources_on_an_unknown_map(self):
        # One ability is emitted both by the player and by an anomaly.
        sources = (',*', 'Anomaly,C[9 Test_Anomaly]')
        with TemporaryDirectory() as tmp:
            log = Path(tmp, 'example.log')
            log.write_text(''.join(
                f'26:01:01:00:00:{second:02}.0::Pilot,P[1@2 Pilot@Test],{source},'
                'Drone,C[3 Test_Drone],Pulse,Test.Pulse,Phaser,,100,100\n'
                for second, source in enumerate(sources * 10)
            ), encoding='utf-8')
            parser = OSCR(settings={'templog_folder_path': str(Path(tmp, 'scratch'))})
            self.assertEqual(parser.analyze_log_file(str(log), max_combats=1), [0])
            combat = parser.combats[0]
            player = combat.players['Pilot@Test']
            self.assertEqual(player.total_damage, 2000)
            self.assertEqual(player.combat_time, 19)
            self.assertAlmostEqual(player.DPS, 2000 / 19)
            self.assertEqual(player.DMG_graph_data.sum(), player.total_damage)


class DesktopTest(TestCase):
    def test_launch_with_separate_settings(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {
            'QT_QPA_PLATFORM': 'offscreen', 'APPDATA': tmp, 'XDG_CONFIG_HOME': tmp,
        }):
            from main import Launcher, OSCRUI

            ui = OSCRUI(Namespace(config_dir=None), Launcher.base_path(), Launcher.__version__)
            try:
                self.assertEqual(ui.config.config_dir, Path(tmp, 'OSCR_General'))
                self.assertEqual(ui.window.windowTitle(), 'OSCR General')
                self.assertFalse(ui.window.windowIcon().isNull())
                ui.app.processEvents()
            finally:
                ui.window.close()
                ui.app.processEvents()
