# OSCR General

OSCR General is a desktop combat log analyzer for Star Trek Online. The goal is to
make it easy to investigate any encounter, including fights on unrecognized maps.
This starting version keeps the upstream combat calculations and league integration.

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
Git ignores that directory. The league controls still connect to the upstream
service when used.

## Test

```sh
.venv/bin/python -m unittest discover -s tests -v
```

The tests use synthetic events and temporary settings. They run without a display
or a connection to the league service.

## Ideas for the first analysis changes

- **Ability and source views.** Follow the same event ID across direct hits, pets
  and anomalies. Keep each contributing source inspectable. Check that switching
  views preserves the player's damage total.
- **Time selection.** Select an interval on a graph and recalculate from the
  original events. Use the whole selected duration, including downtime. Check
  that adjacent intervals count each hit once even when several share a timestamp.
- **Encounter coverage.** Exercise the analysis on ground, space, solo and team
  logs, including encounters without a detected map or difficulty.

The parser builds its trees in [parser.py](parser/OSCR/parser.py). The desktop
[parser bridge](OSCRUI/parserbridge.py) passes combat data to the
[graphs](OSCRUI/analysisgraphs.py) and [tables](OSCRUI/analysistables.py).

## Upstream history

The desktop code is at the repository root. The parser was merged under
`parser/` with its original history. The initial upstream commits are
[OSCR-UI a4edb99](https://github.com/STOCD/OSCR-UI/commit/a4edb99e3aadffff6abfbd2d49fac5c726a172c1)
and [OSCR 52224bc](https://github.com/STOCD/OSCR/commit/52224bce16f980dda90191744edc2193c0c8178d).
The distribution recipes in `distribution/` belong to upstream OSCR.
