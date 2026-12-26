"""Small, deterministic encounters. All names and values are synthetic."""

from collections import deque
from datetime import datetime, timedelta

from OSCR.combat import Combat
from OSCR.datamodels import LogLine
from OSCR.parser import analyze_combat

PILOT = ('Pilot', 'P[1@2 Pilot@Test]')
WING = ('Wing', 'P[2@3 Wing@Other]')
MEDIC = ('Medic', 'P[3@4 Medic@Doc]')
DRONE = ('Drone', 'C[10 Test_Drone]')
DRONE_2 = ('Drone', 'C[11 Test_Drone]')
PET = ('Anomaly', 'C[20 Test_Anomaly]')
PET_2 = ('Anomaly', 'C[21 Test_Anomaly]')
PULSE = ('Pulse', 'Test.Pulse')
REPAIR = ('Repair', 'Test.Repair')
START = datetime(2026, 1, 1)


def event(seconds, amount=100, *, owner=PILOT, source=('', '*'), target=DRONE,
          ability=PULSE, kind='Phaser', flags='', base=None):
    return LogLine(
        START + timedelta(seconds=seconds), *owner, *source, *target, *ability,
        kind, flags, amount, abs(amount) if base is None else base)


def encounter(*lines, combat_id=0, resolution=0.2):
    combat = Combat(id=combat_id, graph_resolution=resolution)
    combat.log_data = deque(lines)
    combat.start_time = lines[0].timestamp
    combat.end_time = lines[-1].timestamp
    return analyze_combat(combat)


def team_fight():
    return encounter(
        event(0, 50),
        event(1, 200, source=PET),
        event(2, 40, owner=DRONE, target=PILOT, kind='Shield'),
        event(5, 800, flags='Critical|Flank'),
        event(5, -120, owner=MEDIC, target=PILOT, ability=REPAIR, kind='HitPoints'),
        event(5, -60, owner=MEDIC, source=PET_2, target=PILOT, ability=REPAIR, kind='Shield'),
        event(11, 600, owner=WING, target=DRONE_2),
        event(11, 100, owner=DRONE, target=PILOT, flags='Kill'),
        event(15, 20, target=DRONE_2),
        event(20, 80, source=PET_2),
        event(20, 10, owner=WING))
