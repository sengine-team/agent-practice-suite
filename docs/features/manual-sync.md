---
kind: feature
status: active
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [cli]
---

# Compare the manual with practice checkouts

The checker reports skills, commands, and install flags that a practice page and its repository do not share.

## Sub-features

- `feat.manual-sync` (`human`, `llm` / `cli`)

## How to get to it

From the repository root, use Python 3.12 or later to run `just manual-sync`.
The same check is `python3 scripts/check_manual_sync.py`.

## Driving it

1. `just test` runs the fixture tests. Those tests build temporary repositories and must exit zero. `just ci` runs those tests and then `just manual-sync`.
2. `just sync-manual` rewrites generated skill, command, and installer-flag fragments from the sibling checkouts. `just manual-sync` reads `suite-manifest.json`, each page in `docs/tools/`, and the sibling checkout named by that practice. It compares named entries in the skill and command lists. On pages without those lists, an exact name in inline code counts as documented. It prints one sorted line per difference.
3. Exit 0 means the inventories match. Exit 1 means at least one difference. Exit 2 means the checker could not read its inputs or find any sibling checkouts under the repos root.

## Gotchas

`just ci` includes `just manual-sync`. `just sync-manual` is the rewrite step. A sibling checkout can be ahead of the published manual until that rewrite runs.
`building` and `research` ship no `install.sh`. A missing checkout is reported. A checkout with no installer matches a page that lists no host flags.
Command discovery reads Python argparse and Typer registrations and console script names. It follows a helper that receives a bound `add_parser` method. The checker reads installer option declarations and examples without executing sibling code. Dynamic commands and options can escape this comparison.

The repos root is the parent of the `agent-practice-suite` directory. Pass `--suite-root` and `--repos-root` to check another tree.
