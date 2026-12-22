---
kind: feature
status: active
last_verified: 2026-12-14
actors: [human, llm]
surfaces: [cli]
---

# Check host installation health

Inspect all four agent hosts, staged hashes, symlinks, live runtime links, and Antigravity plugin bundles in one command.

## Sub-features

- `feat.suite-doctor` (`human`, `llm` / `cli`)

## How to get to it

From the repository root, run [suite-doctor.sh](../../suite-doctor.sh).
`./suite-doctor.sh --help` lists `--host <csv|auto|all>`, `--source-dir DIR`, and `--json`.

## Driving it

1. Run `./suite-doctor.sh --host auto` to check every installed host CLI (`claude`, `codex`, `grok`, `agy`) found on `PATH`, plus `$XDG_DATA_HOME/agent-practices`.
2. Run `./suite-doctor.sh --host all --json` to require all four hosts and emit a structured JSON report with `ok`, `hosts_checked`, `hosts_skipped`, `summary`, `live_links`, and `findings` (each carrying a `remediation` hint).
3. Pass `--source-dir DIR` to compare `$XDG_DATA_HOME/agent-practices/<repo>/current` against checkouts under `DIR` in addition to `.build-marker` `source=` paths and `$XDG_DATA_HOME/agent-practices/repos/<repo>`.
4. Run `TMPDIR=/var/tmp bash tests/test_suite_doctor.bash`. The tests stub all four host CLIs and create temporary checkouts and staged trees. Expect exit zero and zero failures.

## Checks covered

- Duplicate plugin entries in `claude`, `codex`, `grok`, and `agy` registries. Codex duplicate detection counts a plugin unless `enabled` is `false`.
- Stale or mismatched staged hashes under `$XDG_DATA_HOME/agent-practices/<repo>/current` versus each installed repo checkout.
- Broken symlinks in `$XDG_DATA_HOME/agent-practices` and active host plugin, skill, and hook directories.
- Live runtime links from `check-live-links home "$HOME"` when that command is on `PATH`. Findings print unchanged and stay observe-only.
- `agy plugin validate --strict` on every installed Antigravity bundle.

## Gotchas

Exit status is `0` when zero findings are reported, `1` when any finding or runtime error occurs, and `2` for invalid CLI usage.
A missing `check-live-links` prints a skip line. Live-links findings do not change the exit status.
`suite-doctor.sh` is read-only; apply the printed remediation commands to resolve findings.
A disabled Codex leftover (`enabled: false`) is ignored, so an active local or skills bundle plus that leftover is not a duplicate. Two Codex plugins with `enabled: true` and the same bundle role are still duplicates.
