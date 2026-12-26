"""Regression tests for the selected damage inspector and encounter history."""

from random import Random
from unittest import TestCase

from OSCR.analysis import CombatAnalysis, Grouping
from OSCR.constants import TREE_HEADER
from OSCR.insights import DamageReport, encounter_title, npc_stats, summarize_runs
from tests.fixtures import (
    DRONE, DRONE_2, MEDIC, PET, PET_2, PILOT, REPAIR, WING, encounter, event, team_fight)


def inspect(combat, interval=None, incoming=False):
    analysis = CombatAnalysis(combat)
    analysis.select_interval(interval)
    item = analysis.tree(Grouping.ABILITY, incoming=incoming, metrics=True).get_child(0).get_child(0)
    return DamageReport(analysis, item)


class MetricsTest(TestCase):
    def test_incoming_counts_owners_across_sources(self):
        combat = encounter(
            event(0, 20, owner=DRONE, target=PILOT),
            event(1, 30, owner=DRONE, target=PILOT, source=PET),
            event(2, 150, owner=DRONE_2, target=PILOT))
        analysis = CombatAnalysis(combat)
        for mode in Grouping:
            root = analysis.tree(mode, incoming=True, metrics=True)
            self.assertEqual(root.data[-2:], ('Attackers', 'Dmg/attacker'))
            self.assertEqual(root.get_child(0).get_child(0).data[-2:], (2, 100))

    def test_random_peaks_match_event_scan_and_reselect_exactly(self):
        random = Random(127)
        for _ in range(8):
            ticks = sorted([0, 371] + [random.randrange(372) for _ in range(120)])
            lines = [event(t / 10, random.randrange(1, 1000)) for t in ticks]
            combat = encounter(*lines)
            for first, last in ((0, 371), (21, 355), (64, 371)):
                report = inspect(combat, (first / 10, last / 10))
                for window in (5, 10, 30):
                    peak = report.peak(window)
                    width = window * 10
                    totals = [
                        sum(line.magnitude for tick, line in zip(ticks, lines)
                            if start <= tick < start + width or tick == start + width == 371)
                        for start in range(first, last - width + 1)]
                    self.assertAlmostEqual(peak.dps, max(totals) / window)
                    self.assertEqual(peak.start, (first + totals.index(max(totals))) / 10)
                    selected = inspect(combat, (peak.start, peak.end))
                    self.assertEqual(selected.damage.sum(), max(totals))

    def test_metrics_share_denominators_and_overlap(self):
        combat = encounter(
            event(0, 100, flags='Critical|Flank'), event(0, 60, kind='Shield'),
            event(1, 50, target=DRONE_2), event(2, 0, flags='Miss'),
            event(4, 90, ability=('Other', 'Test.Second')))
        analysis = CombatAnalysis(combat)
        original = combat.get_export()
        actor = analysis.tree(Grouping.ABILITY, metrics=True).get_child(0).get_child(0)
        self.assertEqual(actor.data[2], 300)
        pulse = actor.get_child(0)
        self.assertEqual(pulse.data[2], 210)
        self.assertEqual(pulse.data[len(TREE_HEADER):], (.7, 75, 100, .5, 100, 100, 2, 105))
        self.assertIsNone(actor.get_child(1).data[24])
        actor.sort_children(24, True)
        self.assertEqual(actor.get_child(0).data[2], 210)
        self.assertEqual(len(analysis.tree(Grouping.ABILITY).data), len(TREE_HEADER))
        self.assertEqual(combat.get_export(), original)
        analysis.select_interval((0, 2))
        for mode in Grouping:
            actor = analysis.tree(mode, metrics=True).get_child(0).get_child(0)
            self.assertEqual(actor.data[22], 1)
            self.assertEqual(actor.data[25], 1)
            self.assertEqual(actor.data[28], 2)

    def test_roll_across_graph_boundaries_and_include_terminal_tick(self):
        combat = encounter(event(0, 10), event(4.9, 400), event(5, 600),
                           event(10, 500), event(10, 800), resolution=2)
        report = inspect(combat)
        self.assertEqual(report.peak(5), (5, 10, 380))
        self.assertEqual(report.peak(10), (0, 10, 231))
        self.assertIsNone(report.peak(30))
        report = inspect(combat, (0, 9.9))
        self.assertEqual(report.peak(5), (0.1, 5.1, 200))
        self.assertIsNone(report.peak(10))
        self.assertEqual(report.seconds.sum(), 1010)
        self.assertEqual(report.series.sum(), 1010)

    def test_idle_bins_and_attack_span(self):
        combat = encounter(event(0), event(19))
        self.assertEqual(combat.players['Pilot@Test'].combat_time_share, 1)
        report = inspect(combat)
        self.assertEqual(report.gap, 19)
        self.assertAlmostEqual(report.activity, 2 / 19)
        self.assertEqual(len(report.seconds), 19)
        self.assertGreater(report.variation, 2)
        self.assertEqual(report.peak(5), (0, 5, 20))

    def test_zero_duration_and_no_landed_hits(self):
        for combat in (encounter(event(0)), encounter(event(0, 0, flags='Miss'))):
            report = inspect(combat)
            self.assertIsNone(report.peak(5))
            self.assertIsNone(report.activity)
            self.assertIsNone(report.variation)
            self.assertIsNone(report.gap)
        self.assertEqual(report.runs()[0].pattern, 'No hull hits')

    def test_observed_runs_split_on_source_and_gap_not_target(self):
        storm = ('Plasma Storm', 'Example.Storm')

        def hit(t, crit=False, **kwargs):
            return event(t, flags='Critical' if crit else '', ability=storm, **kwargs)

        combat = encounter(
            hit(0, True, source=PET), hit(.1, source=PET_2),
            hit(.2, True, target=DRONE_2, source=PET), hit(.2, source=PET_2),
            hit(.2, source=PET, kind='Shield'), hit(.3, True, owner=WING),
            hit(5, source=PET), hit(6, True, source=PET),
            hit(10, True, source=PET), hit(10, source=PET, kind='Shield'))
        report = inspect(combat)
        runs = report.runs()
        self.assertEqual([r.pattern for r in runs], ['All', 'None', 'Mixed', 'Single hit'])
        self.assertEqual([r.crits for r in runs], [2, 0, 1, 1])
        self.assertEqual([len(r.hits) for r in runs], [2, 2, 2, 1])
        self.assertEqual([r.damage for r in runs], [300, 200, 200, 200])
        self.assertEqual(len(report.runs(5)), 2)
        self.assertEqual(report.series.sum(axis=1).tolist(), [300, 400, 200])
        self.assertEqual(sum(r.damage for r in runs), report.damage.sum())
        summary, = summarize_runs(report, runs)
        self.assertEqual(summary.uniform, (2, 3))
        self.assertEqual((summary.low, summary.mean, summary.high), (200, 225, 300))
        self.assertAlmostEqual(summary.deviation, 1875 ** .5)
        self.assertEqual(summary.activity, .4)

    def test_ambiguous_abilities_and_emitters_stay_separate(self):
        combat = encounter(
            event(0, ability=('Storm', 'Test.First'), source=('Pet', '*')),
            event(.1, ability=('Storm', 'Test.Second'), source=('Pet', '*')),
            event(.2, ability=('Storm', 'Test.First'), source=('Other pet', '')),
            event(.3, ability=('Alias', 'Test.First'), source=('Pet', '')))
        report = inspect(combat)
        self.assertEqual([r.damage for r in report.runs()], [200, 100, 100])
        self.assertEqual([s.uniform for s in summarize_runs(report, report.runs())], [(1, 1), (0, 0)])

    def test_breakdown_preserves_types_and_unknown_ids(self):
        combat = encounter(event(0, 100, kind=''), event(1, 50, kind='Shield'),
                           event(2, 80, source=PET), event(3, 90, source=PET_2))
        report = inspect(combat)
        groups = report.breakdown()
        self.assertEqual(len(groups), 4)
        self.assertEqual(sum(e.amount for g in groups for e in g), 320)
        self.assertEqual({g[0].line.type for g in groups}, {'Phaser', 'Shield', ''})


class EncounterTest(TestCase):
    def test_anonymous_killing_blow_cannot_link_unidentified_targets(self):
        combat = encounter(event(0, target=('', '*')), event(.1, target=('', '*'), flags='Kill'))
        report = inspect(combat)
        death, = report.deaths
        self.assertEqual(report.recap(death, 5), [death])

    def test_unknown_titles_are_local_and_enemy_counts_use_ids(self):
        fight = team_fight()
        self.assertIn('Drone', encounter_title(fight))
        other = encounter(event(0, target=('Scout', 'C[12 Test_Scout]')))
        self.assertNotEqual(encounter_title(fight), encounter_title(other))
        self.assertEqual(fight.map, 'Combat')
        self.assertIsNone(fight.difficulty)
        npc, = npc_stats(fight.analyzed_events)
        self.assertEqual((npc.count, npc.kills, npc.deaths), (2, 1, 0))
        self.assertEqual((npc.dealt, npc.taken), (140, 1760))
        npc, = npc_stats(inspect(fight, (1, 11)).encounter)
        self.assertEqual((npc.count, npc.kills, npc.taken), (1, 0, 1000))

    def test_death_recap_with_ties_and_events_outside_selection(self):
        def hit(t, amount, **kwargs):
            return event(t, amount, owner=DRONE, target=PILOT, **kwargs)

        combat = encounter(
            hit(0, 150), hit(2, 80, kind='Shield'), event(6, 123, owner=WING),
            event(7, -90, kind='HitPoints', owner=MEDIC, ability=REPAIR, target=PILOT),
            hit(7, 1000, flags='Critical|Kill'), hit(7, 1010), hit(8, 60))
        report = inspect(combat, (7, 8), incoming=True)
        death, = report.deaths
        recap = report.recap(death, 5)
        self.assertEqual([e.index for e in recap], [1, 3, 4])
        self.assertEqual([e.category for e in recap], ['Shield', 'Hull heal', 'Critical'])
        self.assertEqual([e.index for e in report.recap(death, 10)], [0, 1, 3, 4])
        self.assertEqual(report.biggest.index, 5)

    def test_hive_cutoff_applies_to_all_views(self):
        fight = encounter(
            event(0, target=('Cube', 'C[2 Space_Borg_Dreadnought_Hive_Intro]')),
            event(5, target=('Borg Queen Octahedron', 'C[3 Queen]'), flags='Kill'),
            event(5, 999, flags='Kill'))
        self.assertEqual(encounter_title(fight), 'Hive Space')
        report = inspect(fight)
        self.assertEqual(report.peak(5).dps, 40)
        self.assertEqual(len(report.deaths), 1)
        self.assertEqual(len(report.encounter), 2)
