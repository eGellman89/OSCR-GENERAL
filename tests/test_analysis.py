"""Regression tests for Release 1 views, independent of Qt."""

from copy import deepcopy
from unittest import TestCase

from OSCR.analysis import CombatAnalysis, Grouping
from tests.fixtures import (
    DRONE, DRONE_2, MEDIC, PET, PET_2, PILOT, REPAIR, WING, encounter, event, team_fight)


def actors(root):
    return [item for category in root._children for item in category._children]


def total(root, column=2):
    return sum(item.data[column] for item in actors(root))


def labels(item):
    return [''.join(child.data[0][:2]) for child in item._children]


class GroupTest(TestCase):
    def test_owner_id_as_source_is_direct_and_missing_names_can_be_resolved(self):
        analysis = CombatAnalysis(encounter(
            event(0, source=('Alias', PILOT[1]), ability=('', 'Test.Pulse')),
            event(1, source=('', PET[1])), event(2, source=PET)))
        actor, = actors(analysis.tree(Grouping.ABILITY))
        self.assertEqual(actor.data[0][0], 'Pilot')
        self.assertEqual(labels(actor), ['Pulse'])
        self.assertEqual(labels(actor.get_child(0)), ['Direct', 'Anomaly 20'])
        self.assertEqual(actor.get_child(0).get_child(1).data[2], 200)

    def test_duplicate_recipient_handles_keep_stable_ids_across_ranges(self):
        other = ('Drone', 'C[10 Other_Drone]')
        analysis = CombatAnalysis(encounter(event(0), event(1, target=other), event(2)))
        pilot, = actors(analysis.tree(Grouping.TARGET))
        targets = labels(pilot)
        self.assertEqual(len(set(targets)), 2)
        self.assertIn(DRONE[1], targets[0])
        self.assertIn(other[1], targets[1])
        analysis.select_interval((0, 1))
        pilot, = actors(analysis.tree(Grouping.TARGET))
        self.assertEqual(labels(pilot), targets[:1])

    def test_all_players_uses_ids_without_changing_standard_roster_matching(self):
        combat = encounter(
            event(0), event(1, -100, owner=('Alias', PILOT[1]), target=PILOT, kind='HitPoints'),
            event(3))
        full, = combat.overview_rows(include_all=True)
        self.assertEqual(full.total_heals, 100)
        self.assertAlmostEqual(full.encounter_hps, 100 / 3)
        self.assertEqual(full.heals_received, 100)
        self.assertEqual(combat.players['Pilot@Test'].total_heals, 0)
        self.assertNotIn('encounter_hps', full.to_dict())

    def test_ability_ids_and_owners(self):
        analysis = CombatAnalysis(encounter(
            event(0), event(1, source=PET, ability=('Alias', 'Test.Pulse')),
            event(2, source=PET_2, target=DRONE_2),
            event(3, ability=('Pulse', 'Test.Second')),
            event(4, owner=WING), event(5, owner=WING)))
        pilot, wing = actors(analysis.tree(Grouping.ABILITY))
        self.assertEqual(labels(pilot), ['Pulse [Test.Pulse]', 'Pulse [Test.Second]'])
        self.assertEqual(labels(wing), ['Pulse [Test.Pulse]'])
        self.assertEqual(wing.data[2], 200)
        self.assertEqual(pilot.get_child(0).data[2], 300)
        self.assertEqual(labels(pilot.get_child(0)), ['Direct', 'Anomaly 20', 'Anomaly 21'])
        self.assertEqual(labels(actors(analysis.tree(Grouping.TARGET))[0]), ['Drone 10', 'Drone 11'])
        analysis.select_interval((0, 1))
        self.assertEqual(labels(actors(analysis.tree(Grouping.ABILITY))[0]), ['Pulse [Test.Pulse]'])

    def test_missing_identifiers_are_labelled_and_separate(self):
        analysis = CombatAnalysis(encounter(
            event(0, target=('Unidentified', '*')),
            event(1, ability=('Pulse', ''), source=('Pet', '*')),
            event(2, ability=('Pulse', '*'), source=('Pet', '')),
            event(3, ability=('Other', ''), source=('Pet', '')),
            event(4, ability=('Other', ''), source=('Other pet', ''))))
        for grouping in Grouping:
            for incoming in (True, False):
                self.assertEqual(total(analysis.tree(grouping, incoming=incoming)), 500)
        pilot = actors(analysis.tree(Grouping.ABILITY))[0]
        self.assertEqual(labels(pilot), ['Pulse [Test.Pulse]', 'Pulse [no ID]', 'Other [no ID]'])
        self.assertEqual(labels(pilot.get_child(1)), ['Pet [no ID]'])
        self.assertEqual(labels(pilot.get_child(2)), ['Pet [no ID]', 'Other pet [no ID]'])
        self.assertIn('[no ID]', labels(actors(analysis.tree(Grouping.TARGET))[0])[0])

    def test_source_group_and_ability_with_same_name_and_no_ids(self):
        unknown = ('Drone', '')
        for reverse in (False, True):
            lines = [event(0, source=unknown), event(0, ability=unknown, target=unknown)]
            if reverse:
                lines.reverse()
            analysis = CombatAnalysis(encounter(*lines))
            actor, = actors(analysis.tree(Grouping.SOURCE))
            self.assertEqual(len(set(labels(actor))), 2)
            self.check_branch(actor)

    def test_stats_match_full_parse_in_all_directions(self):
        combat = team_fight()
        original_export = deepcopy(combat.get_export())
        original_players = {key: player.to_dict() for key, player in combat.players.items()}
        analysis = CombatAnalysis(combat)
        for grouping in Grouping:
            for index, original in enumerate(combat.root_items):
                heal = index >= 2
                root = analysis.tree(grouping, incoming=bool(index % 2), heal=heal)
                expected = {actor.data[0][2]: actor.data for actor in actors(original)}
                self.assertEqual(len(actors(root)), len(expected))
                for actor in actors(root):
                    previous = expected[actor.data[0][2]]
                    # Full healing uses encounter time, even for heal-only players.
                    for col in range(1, len(previous)):
                        if heal and col in (1, 4, 6, 11):
                            continue
                        self.assertAlmostEqual(actor.data[col], previous[col])
                    self.check_branch(actor)
        analysis.select_interval((0, 10))
        analysis.tree(Grouping.TARGET)
        self.assertEqual(combat.get_export(), original_export)
        self.assertEqual({k: p.to_dict() for k, p in combat.players.items()}, original_players)

    def check_branch(self, item):
        self.assertAlmostEqual(item.graph_data.sum(), item.data[2])
        if item.child_count:
            self.assertAlmostEqual(sum(c.data[2] for c in item._children), item.data[2])
            for child in item._children:
                self.assertIs(child.parent, item)
                self.check_branch(child)

    def test_incoming_keeps_recipient_and_pet_owner(self):
        analysis = CombatAnalysis(team_fight())
        for grouping in Grouping:
            pilot, = actors(analysis.tree(grouping, incoming=True, heal=True))
            self.assertEqual(pilot.data[0][2], PILOT[1])
            self.assertEqual(pilot.data[2], 180)
        pilot, = actors(analysis.tree(Grouping.TARGET, incoming=True, heal=True))
        self.assertEqual(labels(pilot), ['Medic@Doc'])
        repair = pilot.get_child(0).get_child(0)
        self.assertEqual(labels(repair), ['Direct', 'Anomaly 21'])

    def test_ground_solo_without_damage_span(self):
        boss = ('Runabout', 'C[8 Ground_Federation_Capt_Mirror_Runabout_Tfo]')
        combat = encounter(event(0, target=boss), event(0, target=boss, source=PET))
        self.assertEqual(combat.map, 'Operation Wolf')
        analysis = CombatAnalysis(combat)
        for grouping in Grouping:
            player, = actors(analysis.tree(grouping))
            self.assertEqual(player.data[2], 200)
            self.assertEqual(player.data[1], 0)
        with self.assertRaises(ValueError):
            analysis.select_interval((0, 0))

    def test_hive_cutoff_includes_only_counted_events_even_with_ties(self):
        combat = encounter(
            event(0, target=('Cube', 'C[2 Space_Borg_Dreadnought_Hive_Intro]')),
            event(5, target=('Borg Queen Octahedron', 'C[3 Queen]'), flags='Kill'),
            event(5, 1000), event(10, 1000))
        self.assertEqual(len(combat.log_data), 4)
        self.assertEqual(combat.map, 'Hive Space')
        analysis = CombatAnalysis(combat)
        self.assertEqual(analysis.duration, 5)
        for interval in (None, (0, 5)):
            analysis.select_interval(interval)
            self.assertEqual(total(analysis.tree(Grouping.ABILITY)), 200)


class IntervalTest(TestCase):
    def test_reordered_final_ticks_are_included_in_local_timeline(self):
        combat = encounter(
            event(0), event(3.1, -31, owner=MEDIC, target=PILOT, kind='HitPoints'), event(3))
        analysis = CombatAnalysis(combat)
        self.assertEqual(combat.duration.total_seconds(), 3)
        self.assertEqual(analysis.duration, 3.1)
        self.assertEqual(analysis.context_graphs[2, -1], 31)
        self.assertEqual(total(analysis.tree(Grouping.ABILITY, heal=True), 1), 10)
        healer = next(p for p in combat.overview_rows(include_all=True) if p.name == 'Medic')
        self.assertEqual(healer.encounter_hps, 10)
        analysis.select_interval((3, 3.1))
        self.assertEqual(total(analysis.tree(Grouping.ABILITY)), 100)
        self.assertEqual(total(analysis.tree(Grouping.ABILITY, heal=True)), 31)

    def test_downtime_and_pure_healers(self):
        analysis = CombatAnalysis(team_fight())
        healer, = actors(analysis.tree(Grouping.SOURCE, heal=True))
        self.assertEqual(healer.data[1], 9)
        analysis.select_interval((1, 11))
        for grouping in Grouping:
            for incoming in (True, False):
                damage = analysis.tree(grouping, incoming=incoming)
                healing = analysis.tree(grouping, incoming=incoming, heal=True)
                self.assertEqual(total(damage), 1040)
                self.assertEqual(total(damage, 1), 104)
                self.assertEqual(total(healing), 180)
                self.assertEqual(total(healing, 1), 18)
                self.assertEqual(actors(healing)[0].data[11], 10)
                self.assertEqual(actors(healing)[0].data[4], 12)
                self.assertEqual(actors(healing)[0].data[6], 6)
                self.assertTrue(all(actor.data[19] == 10 for actor in actors(damage)))
            pilot, = analysis.tree(grouping).get_child(0)._children
            self.assertEqual(pilot.data[1], 100)
            self.assertEqual(pilot.data[4], 800)
            self.assertEqual(pilot.data[5], 0.5)
            self.assertEqual(pilot.data[7], 0.5)
            self.assertEqual(pilot.graph_data.sum(), 1000)
            self.assertEqual(pilot.graph_data[0], 0)
            self.assertEqual(pilot.graph_data[50], 800)
            self.assertEqual(pilot.graph_data[110], 0)

    def test_fractional_boundaries_last_event_and_reset(self):
        combat = encounter(
            event(0, 10), event(0.2, 20), event(0.3, 30), event(0.3, 40),
            event(0.4, 50), event(0.4, 60), resolution=2)
        analysis = CombatAnalysis(combat)
        for interval, expected in [((0, 0.3), 30), ((0.3, 0.4), 180), ((0.1, 0.2), 0),
                                   ((0.2, 0.3), 20), (None, 210)]:
            analysis.select_interval(interval)
            root = analysis.tree(Grouping.ABILITY)
            self.assertEqual(total(root), expected)
            if expected:
                self.assertEqual(actors(root)[0].graph_data.sum(), expected)
            else:
                self.assertEqual(actors(root), [])
        self.assertIsNone(analysis.interval)

    def test_reject_invalid_ranges_without_losing_selection(self):
        analysis = CombatAnalysis(team_fight())
        analysis.select_interval((2, 7))
        for interval in ((0, 0), (-1, 2), (2, 1), (1, 21), (float('nan'), 10)):
            with self.assertRaises(ValueError):
                analysis.select_interval(interval)
            self.assertEqual(analysis.interval, (2, 7))

    def test_shield_damage_and_critical_heal_at_same_instant(self):
        analysis = CombatAnalysis(encounter(
            event(0), event(1, -50, kind='Shield', base=-7),
            event(1, -75, owner=MEDIC, target=PILOT, ability=REPAIR, kind='HitPoints',
                  flags='Critical'), event(1, 0, flags='Miss'), event(3)))
        analysis.select_interval((0.9, 1.1))
        for grouping in Grouping:
            dmg, = actors(analysis.tree(grouping))
            self.assertEqual(dmg.data[1], 250)
            self.assertEqual(dmg.data[10], 1)
            self.assertEqual(dmg.data[13], 50)
            self.assertEqual(dmg.data[17], 0)
            heal, = actors(analysis.tree(grouping, heal=True))
            self.assertEqual(heal.data[8], 1)
            self.assertEqual(heal.data[1], 375)
