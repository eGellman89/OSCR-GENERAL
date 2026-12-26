# OSCR General analysis roadmap

Start with one question a player can answer after a fight. **What did this
ability contribute, across every source, during the part of the fight I care
about?** Priorities 1 and 2 deliver that workflow. Later features reuse the
same events, grouping and time selection.

Work through the numbered priorities in order. Check off each item when it
works in the desktop app and its tests pass.

## Release 1 · Investigate a fight

### 1. Follow an ability across sources and targets

- [x] Extend the [mixed-source test](tests/test_baseline.py) and add a
  **By Ability** switch to Damage Out. Group by owner and event ID,
  then expand an ability into direct hits, individual pets or anomalies, and
  targets. Keep **By Source** as the default.
- [x] Add **By Target** so a player can isolate boss damage or see how damage
  spread across a group. Keep identically named NPCs individually selectable.
- [x] Apply the same grouping choices to healing and incoming events, keeping
  the recipient visible. Update graphs and copied selections with the view.

**Check** — The existing test fight should show one Pulse worth 2,000 damage,
with 1,000 direct and 1,000 from the anomaly. Every view must agree on the
total. Test repeated names with different IDs, two owners using the same
ability, and missing IDs. Label ambiguous groups so players can inspect them.

### 2. Select a time range and include support players

- [x] Let players drag over a graph, enter exact start and end times, and
  reset to the full fight. Show the selected duration across Damage Out,
  Damage Taken, Heals Out and Heals In. Clear the range on combat change.
- [x] Recalculate from original events. Divide selected damage and healing by
  the entire selected duration, including quiet periods. Label the time basis
  and keep the full-fight timeline visible for context.
- [x] Include heal-only players in Analysis and offer an inclusive Overview
  view. Show encounter HPS even when a healer never attacked. Explain that
  the existing Combat Time Share measures the span between qualifying attacks.

**Check** — A 10-second selection with 1,000 damage and 180 healing shows
100 DPS and 18 HPS, even if all events happen in one second. Adjacent ranges
include their start and exclude their end, except that the final range includes
the fight's last event. Test tied timestamps, empty ranges, zero duration and
reset. A pure healer must be visible without changing league results.

See the [desktop guide](README.md#investigate-a-fight) and regression tests for
[event grouping and intervals](tests/test_analysis.py) and [desktop controls,
graphs and copying](tests/test_desktop.py).

## Release 2 · Explain performance and deaths

### 3. Add ability, burst and activity statistics

- [x] Add tools to investigate the Plasma Storm observation from ISE. Color
  critical and normal hits on a timeline. Compare repeated runs of the same
  ability by owner and source, with an adjustable gap between runs. Show
  critical counts, all/none/mixed patterns, damage variation and observed
  activity. Keep single hits separate and label inferred activation boundaries.
  A uniform run alone cannot establish how the game rolls critical hits.
- [x] Add optional columns for contribution to the player's total, average
  hit and critical hit, hit frequency, damage on critical and flanking hits,
  unique targets and damage per target. Explain each denominator in a tooltip.
- [x] Find the best rolling 5, 10 and 30 seconds of DPS. Click a peak to
  select that interval. Offer the longest gap between damage events, the
  fraction of one-second bins with damage, and a measure of consistency
  using those bins, including zeros.
- [x] Show damage per pet, first and last observed action and gaps between
  actions. Label these as observations since summon times may be unavailable.

**Check** — A pilot firing only at 0 and 19 seconds can have 100% Combat Time
Share and still show a 19-second gap. Test a burst crossing a graph boundary,
a fight shorter than a peak window, misses, shield and hull entries, and a hit
that is both critical and flanking. Count its damage once in the total.

### 4. Break down damage and describe unknown encounters

- [x] Show damage by logged type and source, retaining unclassified entries.
  Keep shield amounts separate when the log gives no underlying damage type.
  Check real examples before assigning broader categories such as exotic.
- [x] Summarize enemies encountered, kills, damage dealt and damage received
  by NPC type. Use this summary to distinguish unrecognized fights in the
  combat list while preserving the original map and difficulty fields.

**Check** — Type totals reconcile with the selected damage. Two unknown fights
with different enemies have useful summaries without a guessed map name.

### 5. Reconstruct deaths and highlight key moments

- [x] Mark deaths, killing blows, biggest hits and peak windows on a timeline.
  Clicking a death opens the preceding 5 or 10 seconds of incoming hull and
  shield damage, healing, attackers and abilities, ending at the killing blow.
- [ ] Check real logs for reliable `ShieldBreak` flags. Add markers only if
  supported. The rest of the recap can ship independently.

**Check** — Preserve event order for simultaneous hits and heals. A recap near
the start of a fight shows the available history and never includes events
after the death or invents remaining health.

See the [inspector guide](README.md#inspect-damage-and-critical-hits),
[synthetic example](examples/critical-runs-demo.log) and [event-level
tests](tests/test_insights.py). Shield-break markers remain pending real log
validation. The example demonstrates the display and makes no claim about
the actual frequency of critical hits.

## Release 3 · Compare runs and team roles

### 6. Compare two combats or selected intervals

- [ ] Pin a baseline, then select a second fight, including from another file.
  Show both durations, players, maps and difficulties. Allow independent
  interval selection and flag mismatched conditions.
- [ ] Compare damage, DPS, hit frequency, critical performance, target mix,
  healing and damage taken. Match abilities by ID and show added or missing
  abilities alongside absolute and percentage changes.

**Check** — Comparing a run to itself gives zero change. A new ability has
no percentage change from zero. Switching sides reverses the absolute change.

### 7. Investigate tanking and support

- [ ] Graph incoming attack share, damage spikes and attacker-to-target
  relationships over time. Show how much team damage went to a chosen target.
- [ ] Separate self-healing, healing to others and healing received by teammate.
  Show damage relative to logged base damage where the values are comparable.
  Describe observed attacks and ratios without assigning threat or buff credit.

**Check** — In a team fight with pets and a pure healer, outgoing healing
matches the recipients' totals for the same events. Missing base damage and
intervals with no attacks show an unavailable ratio.

## Release 4 · Make fights memorable

### 8. Add build tags, records, awards and a bestiary

- [ ] Use the existing [ability hints](parser/OSCR/detection.py) for optional
  build tags. Show the supporting abilities, allow hybrids and leave uncertain
  builds unclassified.
- [ ] Add local personal records for biggest hit, burst, healing and kills.
  Track NPC encounters in a bestiary. Let players inspect the source combat,
  exclude a run and clear history.
- [ ] Add opt-in combat awards such as Medic and Executioner. Show the metric
  behind each award and handle ties.

**Check** — Reopening a log never duplicates records or kills. Local history
survives restart, stays on the device and can be cleared.

## Implementation and verification

- Reuse the event classification and encounter boundaries in
  [the parser](parser/OSCR/parser.py). Analyze the events actually counted,
  including the Hive Space cutoff where later lines can remain in the log.
  Build alternate views on demand and keep the original combat intact.
- Use [the parser bridge](OSCRUI/parserbridge.py) to share the active view
  and interval across tables and graphs. Preserve full-fight Overview calculations
  and local exports. Keep official league access read-only. Explicitly label
  copied interval data.
- Run `.venv/bin/python -m unittest discover -s tests -v` for each change.
  Cover ground, space, solo, team and unknown maps with synthetic fixtures.
  Exercise view switching, sorting, graph selection and reset in offscreen Qt.
- Check responsiveness and uncertain field meanings against representative
  logs when available. Keep private examples in the ignored `local-logs/`
  directory and use synthetic events for committed regression tests.
