"""Interactive, local views of a parsed combat.

A contribution has one owner, emitting source, ability and recipient. Both
directions of a table use the same contributions. Regrouping never reparses a
file or changes the combat used for exports and league results.
"""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from enum import StrEnum
from functools import cached_property
from typing import NamedTuple

import numpy as np

from .combat import Combat
from .constants import HEAL_TREE_HEADER, TREE_HEADER
from .datamodels import DamageTableRow, HealTableRow, LogLine, TreeItem, TreeModel
from .insights import INCOMING_METRICS, METRICS, TICKS_PER_SECOND, damage_metrics, identity, source_key
from .parser import (
    calculate_damage_row_stats, calculate_heal_row_stats, combine_damage_rows,
    combine_heal_rows, get_flags, is_heal, record_damage, record_heal)
from .utilities import get_handle_from_id, to_microseconds


class Grouping(StrEnum):
    SOURCE = 'source'
    ABILITY = 'ability'
    TARGET = 'target'


class _Label(NamedTuple):
    """Keep different kinds of rows distinct even when names and IDs are missing."""

    name: str
    handle: str = ''
    id: str = ''
    kind: str = 'Entity'


def _entity(name: str, identifier: str) -> _Label:
    if identifier in ('', '*'):
        return _Label(f'{name or "Unknown"} [no ID]', id=identifier)
    handle = get_handle_from_id(identifier) or f' [{identifier}]'
    return _Label(name or 'Unknown', handle, identifier)


class _Contribution(NamedTuple):
    owner: _Label
    source: _Label | None
    ability: _Label
    target: _Label
    stats: tuple
    events: list[LogLine]

    def path(self, grouping: Grouping, incoming: bool) -> tuple[_Label, ...]:
        owner, target, ability = self.owner, self.target, self.ability
        source = self.source or _Label('Direct', kind='Direct')
        if incoming:
            # The recipient stays at the top of every incoming view. Target mode
            # combines each attacker's direct and summoned sources under its owner.
            if grouping == Grouping.ABILITY:
                return target, ability, owner, source
            if grouping == Grouping.TARGET:
                return target, owner, ability, source
            if self.source is None:
                return target, owner, ability
            return target, source, owner, ability
        if grouping == Grouping.ABILITY:
            return owner, ability, source, target
        if grouping == Grouping.TARGET:
            return owner, target, ability, source
        if self.source is None:
            return owner, ability, target
        return owner, _Label(source.name, kind='Source'), source, ability, target


class _Timeline(NamedTuple):
    """One sample per log tick. The UI can combine samples for long fights."""

    start: datetime
    size: int

    def tick(self, line: LogLine) -> int:
        return to_microseconds(line.timestamp - self.start) // 100_000


class _View(NamedTuple):
    timeline: _Timeline
    grouping: Grouping
    incoming: bool
    heal: bool
    duration: float
    metrics_duration: float | None
    actor_total: float

    def summarize(self, label, parts):
        merge = combine_heal_rows if self.heal else combine_damage_rows
        return merge(label, (part.stats for part in parts), self.duration)


class AnalysisItem(TreeItem):
    """Materialize only expanded branches and requested graph series."""

    def __init__(self, data: tuple, parent: TreeItem, view: _View, parts, depth=0):
        super().__init__(data, parent)
        self._view = view
        self._parts = parts
        self._depth = depth
        self._sort_order = None
        if view.metrics_duration is not None:
            self.data += damage_metrics(
                self.events(), data[2], view.actor_total, view.metrics_duration, view.incoming)

    def events(self):
        """Contributing original lines, grouped by source and recipient."""
        for part in self._parts:
            yield from part.events

    @property
    def incoming(self):
        return self._view.incoming

    @property
    def has_children(self):
        path = self._parts[0].path(self._view.grouping, self._view.incoming)
        return self._depth + 1 < len(path)

    @cached_property
    def _children(self):
        if not self.has_children:
            return []
        depth = self._depth + 1
        groups = defaultdict(list)
        for part in self._parts:
            path = part.path(self._view.grouping, self._view.incoming)
            groups[path[depth]].append(part)
        names = Counter(label.name + label.handle for label in groups)
        children = []
        for label, parts in groups.items():
            if names[label.name + label.handle] > 1:
                detail = label.id if label.id not in ('', '*') else label.kind
                label = label._replace(handle=f'{label.handle} [{detail}]')
            data = self._view.summarize(label, parts)
            child = AnalysisItem(data, self, self._view, parts, depth)
            child._sort_order = self._sort_order
            children.append(child)
        if self._sort_order is not None:
            column, descending = self._sort_order
            children.sort(key=lambda item: item.sort_value(column), reverse=descending)
        return children

    def sort_children(self, column: int, descending: bool):
        self._sort_order = column, descending
        if '_children' in self.__dict__:
            super().sort_children(column, descending)

    @cached_property
    def graph_data(self):
        timeline = self._view.timeline
        graph = np.zeros(timeline.size)
        for part in self._parts:
            for line in part.events:
                graph[timeline.tick(line)] += abs(line.magnitude)
        return graph


class CombatAnalysis:
    """Index only the open encounter. Reuse the current selection across groupings."""

    def __init__(self, combat: Combat):
        self.combat = combat
        self.duration = combat.analysis_duration
        self.timeline = _Timeline(
            combat.analysis_start, round(self.duration * TICKS_PER_SECOND) + 1)
        self.context_graphs = np.zeros((4, self.timeline.size))
        has_players = [bool(root.get_child(0).child_count) for root in combat.root_items]
        self._groups: dict[tuple, list[LogLine]] = defaultdict(list)
        self._entities = {}
        ability_names = {}
        for line in combat.analyzed_events:
            owner = self._entity_key(line.owner_id, line.owner_name)
            target = self._entity_key(line.target_id, line.target_name)
            ability = identity(line.event_id, line.event_name)
            source = source_key(line)
            if source is not None:
                self._entity_key(line.source_id, line.source_name)
            heal = is_heal(line)
            self._groups[heal, owner, source, ability, target].append(line)
            tab = 2 if heal else 0
            tick = self.timeline.tick(line)
            if line.owner_id.startswith('P') == has_players[tab]:
                self.context_graphs[tab, tick] += abs(line.magnitude)
            if line.target_id.startswith('P') == has_players[tab + 1]:
                self.context_graphs[tab + 1, tick] += abs(line.magnitude)
            if not ability_names.get(ability):
                ability_names[ability] = line.event_name

        # Keep the same labels when one of two namesakes disappears from a range.
        names = Counter(label.name + label.handle for label in self._entities.values())
        for key, label in self._entities.items():
            if names[label.name + label.handle] > 1:
                self._entities[key] = label._replace(handle=f'{label.handle} [{label.id}]')
        names = Counter(ability_names.values())
        self._abilities = {}
        for key, name in ability_names.items():
            title = name or 'Unknown ability'
            if isinstance(key, tuple):
                self._abilities[key] = _Label(f'{title} [no ID]', kind='Ability')
            else:
                if names[name] > 1:
                    title = f'{title} [{key}]'
                self._abilities[key] = _Label(title, id=key, kind='Ability')
        self.interval: tuple[float, float] | None = None
        self._actors: list[dict[_Label, list[_Contribution]]] = []
        self.select_interval()

    def _entity_key(self, identifier: str, name: str):
        key = identity(identifier, name)
        label = self._entities.get(key)
        if label is None or (label.name == 'Unknown' and name):
            self._entities[key] = _entity(name, identifier)
        return key

    def select_interval(self, interval: tuple[float, float] | None = None):
        """Select elapsed seconds [start, end), including events at the encounter end.

        None restores full-fight damage rates based on each actor's attack span.
        An explicit selection, even one covering the entire timeline, always uses
        its full duration. Work with datetimes to avoid rounding at shared boundaries.
        """
        if interval is not None:
            start, end = interval
            if not 0 <= start < end <= self.duration:
                raise ValueError('Choose a positive interval within the fight.')
            begin = self.timeline.start + timedelta(seconds=start)
            stop = self.timeline.start + timedelta(seconds=end)
            if begin >= stop:
                raise ValueError('The two times must be distinct.')
            include_end = stop == self.combat.analysis_end
            self.rate_duration = (stop - begin).total_seconds()
        else:
            self.rate_duration = self.duration
        self.interval = interval
        self._actors = [defaultdict(list) for _ in range(4)]
        self._totals = [{} for _ in range(4)]
        for (heal, owner, source, ability, target), events in self._groups.items():
            first = events[0]
            if interval is not None:
                events = [line for line in events if begin <= line.timestamp and (
                    line.timestamp < stop or (include_end and line.timestamp == stop))]
                if not events:
                    continue
            row = (HealTableRow if heal else DamageTableRow)(first.event_name, '', first.event_id)
            for line in events:
                flags = get_flags(line.flags)
                if heal:
                    record_heal(row, line, flags[0])
                else:
                    record_damage(row, line, flags)
            calculate = calculate_heal_row_stats if heal else calculate_damage_row_stats
            part = _Contribution(
                self._entities[owner], self._entities.get(source), self._abilities[ability],
                self._entities[target], calculate(row, self.rate_duration), events)
            tab = 2 if heal else 0
            self._actors[tab][part.owner].append(part)
            self._actors[tab + 1][part.target].append(part)

    def tree(self, grouping: Grouping, *, incoming: bool = False, heal: bool = False,
             metrics: bool = False) -> TreeItem:
        """Project one table. Actor totals are independent of the grouping order."""
        header = HEAL_TREE_HEADER if heal else TREE_HEADER
        if metrics and not heal:
            columns = INCOMING_METRICS if incoming else METRICS
            header += tuple(name for name, _, _ in columns)
        model = TreeModel(header)
        original = self.combat.damage_in if incoming else self.combat.damage_out
        tab = (2 if heal else 0) + int(incoming)
        totals = self._totals[tab]
        for actor, parts in self._actors[tab].items():
            duration = self.rate_duration
            if self.interval is None and not heal:
                original_actor = original.actor_index.get((actor.id,))
                duration = original_actor.data[19] if original_actor is not None else 0
            parent = model._player if actor.id.startswith('P') else model._npc
            if actor not in totals:
                merge = combine_heal_rows if heal else combine_damage_rows
                totals[actor] = merge(actor, (part.stats for part in parts), duration)
            elapsed = self.rate_duration if metrics and not heal else None
            view = _View(self.timeline, grouping, incoming, heal, duration, elapsed, totals[actor][2])
            parent.append_child(AnalysisItem(totals[actor], parent, view, parts))
        return model._root
