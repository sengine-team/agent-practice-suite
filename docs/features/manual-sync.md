---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Compare the manual with practice checkouts

The checker reports skills, commands, and install flags that a practice page and its repository do not share.

## Sub-features

- `feat.manual-sync` (`human`, `llm` / `cli`)

## How to get to it

From the repository root, run `just manual-sync`.
The same check is `python3 scripts/check_manual_sync.py`.

## Driving it

1. `just test` and `just ci` run the fixture tests. Those tests build temporary repositories and must exit zero.
2. `just manual-sync` reads `suite-manifest.json`, each page in `docs/tools/`, and the sibling checkout named by that practice. It prints one sorted line per difference.
3. Exit 0 means the inventories match. Exit 1 means at least one difference. Exit 2 means the manifest cannot be read, or no sibling checkout exists under the repos root.

## Gotchas

`just manual-sync` is not part of `just ci`. A sibling checkout can be ahead of the published manual, and the checker does not edit those pages.
`building` and `research` ship no `install.sh`. A missing checkout is reported. A checkout with no installer matches a page that lists no host flags.
The repos root is the parent of the `agent-practice-suite` directory. Pass `--suite-root` and `--repos-root` to check another tree.
