# OSCR General

OSCR General is a desktop combat log analyzer for Star Trek Online. The goal is to
make it easy to investigate any encounter, including fights on unrecognized maps.
Group events by ability, source or target, select a time window, inspect
critical hits and replay the events leading up to a death.

The [desktop app](https://github.com/STOCD/OSCR-UI) and
[parser](https://github.com/STOCD/OSCR) were developed by the STO Community
Developers. This fork combines OSCR-UI 11.1.2 and OSCR 11.0.2 in one Git history
and retains their [GPLv3 license](LICENSE).

## Run from source

Use Python 3.13 or newer in a dedicated virtual environment. The root package
includes the parser from `parser/OSCR`. Edits to either component take effect on
the next launch.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/oscr-general
```

On Windows, use `py -3.13 -m venv .venv`, then run
`.venv\Scripts\python.exe -m pip install -e .` and
`.venv\Scripts\oscr-general.exe`.

The app keeps settings in its own `OSCR_General` directory. To use another
directory, pass `--config_dir PATH`. Use `local-logs/` for private test data.
Git ignores that directory.

## League access and privacy

OSCR General has **read-only** access to the official league. It cannot submit
combat logs or scores. Opening **League Standings** fetches public data from the
official server. Searches send the filter you enter, and you can download
public logs for analysis.

Analyzing a local log requires no network connection. The arrow under the
combat list saves the selected fight to a local log file. The JSON button
saves a local report, and Copy Result writes to the clipboard.

## Investigate a fight

Choose a log, click **Analyze**, then open **Analysis**. All four tables share
the same grouping and time range.

To try it, open the [synthetic demo log](examples/analysis-demo.log). In
**Damage Out → By Ability**, expand **Pilot@Test → Pulse**. The 2,000 damage
splits evenly between direct hits and two anomalies combined. Apply **1.0 to
11.0 seconds** to see 100 DPS for Pilot and 18 HPS for Medic in **Heals Out**.

- **By Source** opens by default. Expand a player to see direct abilities and
  individual pets or anomalies.
- **By Ability** combines an owner's uses of the same event ID. Expand an
  ability to see how much came from each source and which targets it hit.
- **By Target** separates individual recipients, including identically named
  NPCs. **Damage Taken** and **Heals In** always start with the recipient.
  In those tables, **By Target** groups the contributors by owner.

Hover over a row name for its path and ID. When two abilities share a name,
their IDs distinguish them. A **[no ID]** label means the log only provides a
name for grouping, so equally named entries may be combined.

Drag across the graph or enter **Start** and **End** in seconds and press
**Apply** or Enter. The interval includes the start and excludes the end,
except at the end of the fight, where the last event counts. Selected rates
include downtime. In the demo window, all 1,000 damage and 180 healing happen
in the first second. Both rates use the full 10 seconds.

Click rows to compare up to five series over the full-fight background. Freeze
keeps the current comparisons while you select other rows. Clear removes the
comparisons. Use **Selection** and the copy button for labeled results, or
Ctrl+C for tab-separated cells. Both mark a selected interval.

**Reset**, a double-click on the graph, or switching fights restores full-fight
rates. Full-fight DPS uses the actor's attack span. Full-fight HPS uses the
encounter duration. Applying a range that covers the whole fight explicitly
uses elapsed time for both rates.

**Overview → All Players** includes healers and recipients who never attacked.
It shows encounter HPS, outgoing and received heals, and heal share for the
whole fight. **Combat Time Share** compares a player's first-to-last qualifying
attack span with the team's span. Two attacks can cover 100% even with a long
gap. The Overview and standard exports stay on the full fight when you select
a range in Analysis.

## Inspect damage and critical hits

In **Damage Out** or **Damage Taken**, select a player, ability, source or
target and click **Inspect**. With no row selected, the inspector opens the
player with the highest damage in that view, falling back to NPCs.

Try the [synthetic critical hits demo](examples/critical-runs-demo.log).
Choose **By Ability**, expand **Pilot@Test**, select **Plasma Storm** and
click **Inspect**. The blue bars show normal damage, gold shows critical
damage and purple shows shield damage. Under **Runs**, click a row for the
individual hits, targets and flags. **All hits** restores the full list.

The demo has runs with 5/5, 0/4 and 2/5 critical hull hits, plus a single hit.
**Abilities → Uniform** shows 2/3 because two of the three multi-hit runs
were either entirely critical or entirely normal. Misses, zero damage and
shield entries stay out of the critical hit counts. Damage totals still
include shield damage.

**Runs are estimates.** The log has no cast ID. A new run starts when the
owner, ability or source changes to a new identity, or when that combination
goes quiet for more than the chosen gap (3 seconds by default). Hitting
multiple targets can be part of one run. Overlapping casts from the same
source can merge, and downtime can split a cast. Try several gap values
and check the hits before drawing conclusions about the game's critical rolls.

- **Metrics** adds sortable columns next to Total Damage in both damage
  tables. Hover over the headers for the denominators. Incoming rows count
  attacking owners. Critical and flanking damage can overlap.
- **Abilities** compares damage per run, its range and standard deviation.
  **Active** is the fraction of one-second bins with damage. **Variation**
  divides the standard deviation of bin totals by their mean, including
  empty bins. Lower values mean steadier damage. Bins start at the selected
  start time and include the final partial second.
- **Sources** shows each pet's damage, first and last observed actions and
  longest damage gap. **Damage types** splits each source by the type
  recorded in the log. **NPCs** covers the entire selected time range
  across all actors. Unrecognized fights also show NPC names in the combat
  list without changing the exported map.
- Click a **5, 10 or 30 second peak** to apply the best complete window
  across all tables. Peaks advance in 0.1-second steps, independent of
  graph resolution. Ties use the earliest window. Click the diamond to
  locate the biggest hit.
- Click a **red triangle** for a player death or a **green triangle** for
  a killing blow in the inspected row. **Deaths** lists all recorded kills
  in the selected interval. Its 5 or 10 seconds of incoming damage and
  healing can reach before the selection and end at the exact killing line.
  The demo's death at 17 seconds excludes another hit at the same timestamp.

**Copy rows** copies the highlighted rows or, with nothing selected, the
entire current inspector table. The first line identifies the scope.

## Test

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The tests use synthetic events and temporary settings. They run without a display
or a connection to the league service.

## Analysis roadmap

The [prioritized roadmap](ROADMAP.md) tracks release goals, test cases and the
order for adding deeper analysis, run comparisons and personal records.

The parser builds the standard trees in [parser.py](parser/OSCR/parser.py).
The desktop [parser bridge](OSCRUI/parserbridge.py) builds [interactive
views](parser/OSCR/analysis.py) on demand and passes them to the
[graphs](OSCRUI/analysisgraphs.py) and [tables](OSCRUI/analysistables.py).

## Upstream history

The desktop code is at the repository root. The parser was merged under
`parser/` with its original history. The initial upstream commits are
[OSCR-UI a4edb99](https://github.com/STOCD/OSCR-UI/commit/a4edb99e3aadffff6abfbd2d49fac5c726a172c1)
and [OSCR 52224bc](https://github.com/STOCD/OSCR/commit/52224bce16f980dda90191744edc2193c0c8178d).
The distribution recipes in `distribution/` belong to upstream OSCR.
