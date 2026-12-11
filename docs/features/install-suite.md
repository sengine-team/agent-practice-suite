---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Install selected practices

Choose a profile, then install, plan, or uninstall those practices.

## Sub-features

- `feat.install-suite` (`human`, `llm` / `cli`)

## How to get to it

From the repository root, run [install-suite.sh](../../install-suite.sh).
`./install-suite.sh --help` lists the `core`, `standalone`, and `full` profiles.
`minimal` is an alias of `core`.
The catalog of profiles and practices is [suite-manifest.json](../../suite-manifest.json).

## Driving it

1. Run `./install-suite.sh --list`. The default profile is `standalone`. It includes writing-docs and diagramming, and it omits ops, building, and research.
2. Run `./install-suite.sh --profile core --host none --dry-run` when git, uv, jq, and flock are on `PATH`. The plan names a checkout action and an install command, and it does not create a checkout.
3. Run `bash tests/test_install_suite.bash`. The tests stub git and each practice installer. Expect exit zero and a final summary with zero failures.
4. A real install can reuse source checkouts, update managed checkouts or clone missing repositories before running each `./install.sh`. The local tests leave live installs unverified.

## Gotchas

Building and Research are reference-only and are never installed.
`--practices` replaces `--profile`.
Ops is installed first when the full profile is selected.
Exit status is 0 for success, 1 for a runtime or prerequisite failure, and 2 for a usage error.
