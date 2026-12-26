"""Local damage analysis at combat-log precision. No guessed activation or health data."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import pairwise
from typing import NamedTuple

import numpy as np

from .datamodels import LogLine
from .parser import get_flags, is_heal
from .utilities import get_entity_name, get_handle_from_id

TICKS_PER_SECOND = 10
METRICS = (
    ('Share', 'Row damage divided by the top actor’s damage in this view.', '.2%'),
    ('Avg hit', 'Hull damage per positive, non-miss hull hit. Shield lines are separate.', ',.2f'),
    ('Avg crit', 'Critical hull damage divided by critical hull hits.', ',.2f'),
    ('Hits/s', 'Positive non-miss hull hits divided by elapsed seconds, including downtime.', ',.2f'),
    ('Crit damage', 'Damage on Critical lines, including flagged shield damage.', ',.2f'),
    ('Flank damage', 'Damage on Flank lines. A hit can also be critical.', ',.2f'),
    ('Targets', 'Recipients with damage, grouped by ID or by name when the ID is missing.', ',d'),
    ('Dmg/target', 'Total damage divided by the number of damaged recipients.', ',.2f'),
)
INCOMING_METRICS = METRICS[:-2] + (
    ('Attackers', 'Distinct owners dealing damage, grouped by ID or by name when absent.', ',d'),
    ('Dmg/attacker', 'Damage taken divided by the number of attacking owners.', ',.2f'),
)


def identity(identifier, name):
    return identifier if identifier not in ('', '*') else (name,)


def entity_name(name, identifier):
    if identifier in ('', '*'):
        return (name or 'Unknown') + ' [no ID]'
    return (name or 'Unknown') + (get_handle_from_id(identifier) or f' [{identifier}]')


def source_key(line):
    if line.source_id in ('', '*'):
        return (line.source_name,) if line.source_name else None
    return line.source_id if line.source_id != line.owner_id else None


def emitter(line):
    return entity_name(line.source_name, line.source_id) if source_key(line) else 'Direct'


def landed(line):
    return line.type != 'Shield' and not get_flags(line.flags)[1] and line.magnitude != 0


def damage_metrics(events, total, actor_total, elapsed, incoming=False):
    hits = crits = 0
    hull = crit_hull = critical = flank = 0.0
    targets = set()
    for line in events:
        amount = abs(line.magnitude)
        if not amount:
            continue
        targets.add(identity(line.owner_id, line.owner_name) if incoming else
                    identity(line.target_id, line.target_name))
        critical_hit, miss, flanking, *_ = get_flags(line.flags)
        if critical_hit:
            critical += amount
        if flanking:
            flank += amount
        if line.type != 'Shield' and not miss:
            hits += 1
            hull += amount
            if critical_hit:
                crits += 1
                crit_hull += amount
    return (
        total / actor_total if actor_total else None, hull / hits if hits else None,
        crit_hull / crits if crits else None, hits / elapsed if elapsed else None,
        critical, flank, len(targets), total / len(targets) if targets else None)


class Event(NamedTuple):
    index: int
    tick: int
    line: LogLine

    @property
    def amount(self):
        return abs(self.line.magnitude)

    @property
    def category(self):
        if is_heal(self.line):
            return 'Shield heal' if self.line.type == 'Shield' else 'Hull heal'
        critical, miss, *_ = get_flags(self.line.flags)
        if miss:
            return 'Miss'
        if self.line.type == 'Shield':
            return 'Shield'
        if self.line.magnitude == 0:
            return 'Zero'
        return 'Critical' if critical else 'Normal'

    @property
    def time(self):
        return self.tick / TICKS_PER_SECOND


class Peak(NamedTuple):
    start: float
    end: float
    dps: float


def longest_gap(events):
    ticks = (e.tick for e in events if e.amount)
    gap = max((b - a for a, b in pairwise(ticks)), default=None)
    return None if gap is None else gap / TICKS_PER_SECOND


@dataclass
class Run:
    """One observed sequence for a single owner, emitting source and ability."""

    events: list[Event]

    @cached_property
    def hits(self):
        return [e for e in self.events if landed(e.line)]

    @cached_property
    def crits(self):
        return sum(get_flags(e.line.flags)[0] for e in self.hits)

    @property
    def pattern(self):
        if not self.hits:
            return 'No hull hits'
        if len(self.hits) == 1:
            return 'Single hit'
        if not self.crits:
            return 'None'
        return 'All' if self.crits == len(self.hits) else 'Mixed'

    @cached_property
    def damage(self):
        return sum(e.amount for e in self.events)


@dataclass
class NpcStats:
    name: str
    kind: str
    count: int = 0
    kills: int = 0
    deaths: int = 0
    dealt: float = 0
    taken: float = 0


def npc_stats(lines):
    """Group combatant IDs by logged NPC type. Never infer hostility or a map."""
    groups = {}
    seen = set()
    for line in lines:
        if is_heal(line):
            continue
        for outgoing, name, identifier in (
                (True, line.owner_name, line.owner_id), (False, line.target_name, line.target_id)):
            if not identifier.startswith('C'):
                continue
            kind = get_entity_name(identifier) or name or 'Unknown'
            if kind not in groups:
                groups[kind] = NpcStats(name or kind, kind)
            stats = groups[kind]
            if identifier not in seen:
                stats.count += 1
                seen.add(identifier)
            if outgoing:
                stats.dealt += abs(line.magnitude)
                stats.kills += get_flags(line.flags)[3]
            else:
                stats.taken += abs(line.magnitude)
                stats.deaths += get_flags(line.flags)[3]
    return sorted(groups.values(), key=lambda s: s.taken + s.dealt, reverse=True)


def encounter_title(combat):
    """Short display hint for unidentified maps using the existing full-fight trees."""
    if combat.map != 'Combat':
        return combat.map
    totals = defaultdict(float)
    for tree in (combat.damage_in, combat.damage_out):
        for item in tree._npc._children:
            name, _, identifier = item.data[0]
            if identifier.startswith('C'):
                totals[name or get_entity_name(identifier) or 'Unknown'] += item.data[2]
    names = sorted(totals, key=totals.get, reverse=True)
    if not names:
        return combat.map
    return 'Combat · ' + ', '.join(names[:2]) + (f' +{len(names) - 2}' if len(names) > 2 else '')


class DamageReport:
    """On-demand inspection of a damage row, with fight-wide context for deaths and NPCs."""

    def __init__(self, analysis, item):
        self.combat = analysis.combat
        self.incoming = item.incoming
        self.start, self.end = analysis.interval or (0, analysis.duration)
        self.first = round(self.start * TICKS_PER_SECOND)
        self.last = round(self.end * TICKS_PER_SECOND)
        self.length = self.last - self.first
        selected = {id(line) for line in item.events()}
        self.events = []
        self.deaths = []
        self.timeline = analysis.timeline
        self.encounter = []
        for index, line in enumerate(self.combat.analyzed_events):
            tick = self.timeline.tick(line)
            if tick < self.first or tick > self.last or (
                    tick == self.last and self.end != analysis.duration):
                continue
            if is_heal(line):
                continue
            self.encounter.append(line)
            if id(line) in selected:
                self.events.append(Event(index, tick, line))
            if get_flags(line.flags)[3]:
                self.deaths.append(Event(index, tick, line))
        self.events.sort(key=lambda e: e.tick)
        self.deaths.sort(key=lambda e: e.tick)
        self.series = np.zeros((3, self.length + 1))
        for event in self.events:
            channel = 2 if event.line.type == 'Shield' else int(event.category == 'Critical')
            self.series[channel, event.tick - self.first] += event.amount
        self.damage = self.series.sum(axis=0)
        self.gap = longest_gap(self.events)
        self.biggest = max((e for e in self.events if e.amount), key=lambda e: e.amount, default=None)

    @cached_property
    def seconds(self):
        """Include a final partial bin and fold a terminal boundary hit into the last bin."""
        if self.length == 0:
            return np.array([])
        return np.add.reduceat(self.damage, np.arange(0, self.length, TICKS_PER_SECOND))

    @property
    def activity(self):
        return np.count_nonzero(self.seconds) / len(self.seconds) if self.seconds.size else None

    @property
    def variation(self):
        return float(self.seconds.std() / self.seconds.mean()) if self.seconds.any() else None

    def peak(self, seconds: int) -> Peak | None:
        """Earliest best full window, with the same end rule as a graph selection."""
        ticks = seconds * TICKS_PER_SECOND
        if ticks <= 0 or ticks > self.length or not self.damage.any():
            return None
        prefix = np.concatenate(([0.0], self.damage[:-1].cumsum()))
        totals = prefix[ticks:] - prefix[:-ticks]
        totals[-1] += self.damage[-1]
        i = int(totals.argmax())
        return Peak((self.first + i) / TICKS_PER_SECOND,
                    (self.first + i + ticks) / TICKS_PER_SECOND, float(totals[i]) / seconds)

    def runs(self, gap_seconds=3.0):
        """Split on inactivity, independently of targets. Gaps are estimates of cast boundaries."""
        if gap_seconds <= 0:
            raise ValueError('Run gap must be positive.')
        runs = []
        latest = {}
        for event in self.events:
            line = event.line
            key = (identity(line.owner_id, line.owner_name), source_key(line),
                   identity(line.event_id, line.event_name))
            run = latest.get(key)
            if run is None or event.tick - run.events[-1].tick > gap_seconds * TICKS_PER_SECOND:
                run = latest[key] = Run([])
                runs.append(run)
            run.events.append(event)
        return runs

    def breakdown(self, by_type=True):
        """Lossless breakdown of damage by logged type, owner and emitting source."""
        groups = defaultdict(list)
        for event in self.events:
            line = event.line
            key = (line.type if by_type else None, identity(line.owner_id, line.owner_name),
                   source_key(line))
            groups[key].append(event)
        return sorted(groups.values(), key=lambda group: sum(e.amount for e in group), reverse=True)

    def recap(self, death: Event, seconds: int):
        """Look back beyond a cropped selection, stopping at the exact killing log line."""
        if death not in self.deaths or seconds not in (5, 10):
            raise ValueError('Choose a recorded death and a 5 or 10 second history.')
        victim = identity(death.line.target_id, death.line.target_name)
        if victim == ('',):
            # An anonymous target cannot safely be linked to other anonymous events.
            return [death]
        start = death.tick - seconds * TICKS_PER_SECOND
        history = []
        for index, line in enumerate(self.combat.analyzed_events):
            if index > death.index:
                break
            if identity(line.target_id, line.target_name) != victim:
                continue
            tick = self.timeline.tick(line)
            if start <= tick <= death.tick:
                history.append(Event(index, tick, line))
        return sorted(history, key=lambda e: e.tick)


@dataclass
class AbilitySummary:
    """Variation across observed runs, including runs clipped by the selection."""

    runs: list[Run]
    mean: float
    low: float
    high: float
    deviation: float
    activity: float | None
    patterns: Counter[str]

    @property
    def uniform(self):
        matching = self.patterns['All'] + self.patterns['None']
        eligible = matching + self.patterns['Mixed']
        return (matching, eligible)


def summarize_runs(report, runs):
    groups = defaultdict(list)
    for run in runs:
        line = run.events[0].line
        groups[identity(line.owner_id, line.owner_name),
               identity(line.event_id, line.event_name)].append(run)
    summaries = []
    for group in groups.values():
        amounts = [run.damage for run in group]
        bins = len(report.seconds)
        active = {min(bins - 1, (event.tick - report.first) // TICKS_PER_SECOND)
                  for run in group for event in run.events if event.amount}
        patterns = Counter(run.pattern for run in group)
        summaries.append(AbilitySummary(
            group, float(np.mean(amounts)), min(amounts), max(amounts), float(np.std(amounts)),
            len(active) / bins if bins else None, patterns))
    return summaries
