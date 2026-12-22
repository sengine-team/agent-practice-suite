# Agent Practices Workshop

This checkout is the suite manual plus `install-suite.sh` and `suite-doctor.sh`. It is the eleventh suite repository. The ten practice repositories stay in their own checkouts. Git slugs and install commands stay the same.

Start with [installation](docs/guides/install.html) or [adopting the suite in a repository](docs/guides/apply-to-repo.html). The [comparison](docs/guides/standalone-vs-ops.html) shows which practices work on a single laptop. For supervised work, read [Ops and Garden](docs/guides/ops-and-garden.html) and the [worked scenarios](docs/guides/workflows.html). The workflow on the home page follows an interrupted file import from request to verification.

Local machine paths stay in `~/.config/agent-practice/host.toml`. Shared tooling lives in the practice checkouts and in files you commit to a work repo.

## Read the manual locally

Open `docs/index.html` in a browser. The pages and stylesheet use relative links and work offline. Source repository links may require access.

## Install the practices

[install-suite.sh](install-suite.sh) clones or updates the selected practice repositories and runs each `./install.sh`. `./install-suite.sh` uses the `standalone` profile when neither `--profile` nor `--practices` is set. `--practices` replaces `--profile`. `./install-suite.sh --help` lists the `core`, `standalone`, and `full` profiles. `minimal` is an alias of `core`. Building and Research are reference collections and are not installed.

## Check host health

From the repository root, run [suite-doctor.sh](suite-doctor.sh). It reports host registries, staged hashes, broken symlinks, live runtime links, and Antigravity (`agy`) bundles.

The default `--host auto` checks every host CLI found on PATH among `claude`, `codex`, `grok`, and `agy`. `--host all` requires all four. For each checked host it looks for duplicate plugin entries and broken symlinks in that host’s plugin, skill, and hook directories. Staged-hash checks under `$XDG_DATA_HOME/agent-practices/<repo>/current` and the symlink scan of `$XDG_DATA_HOME/agent-practices` run regardless of `--host`.

When `check-live-links` is on PATH, the doctor runs `check-live-links home "$HOME"`. Exit 0 prints `live-links: OK`. Exit 1 prints the command output unchanged as observe-only findings. Those findings do not change the doctor exit status. A missing `check-live-links`, or any other checker exit, prints a skip line.

When Antigravity is checked, the doctor also runs `agy plugin validate --strict`. Pass `--host <csv|auto|all>` and `--source-dir DIR` to choose hosts and compare staged trees with checkouts under DIR. Pass `--json` for the machine-readable report. Exit status is 0 with no findings, 1 with findings or a runtime error, and 2 for usage errors. `./install-suite.sh --verify` runs the doctor after install and requires exit 0.

## Check a change

Install Node.js 24.8 or later with npm, just, lychee 0.24.2, and Python 3.12 or later. `mise.toml` pins lychee 0.24.2, so `mise install` provides it. Run the checks from this checkout.

```sh
just check
```

The first check fetches HTML Validate 11.28.0 through npm and validates every HTML page. That first fetch needs network access. The second checks local links and fragment identifiers in the manual and this README. It skips external URLs.

```sh
just test
```

`just test` runs the installer, doctor, clean, and manual-sync tests. The installer test uses temporary directories and does not clone the practice repositories.

```sh
bash tests/test_install_suite.bash
```

```sh
just clean
```

`just clean` removes local caches and temp artifacts. It keeps tracked files, `.venv`, and `.worktrees`. All thirteen suite repositories have a `just clean` recipe.

```sh
just ci
```

`just ci` runs `just check`, `just test` (installer, doctor, clean, and manual-sync tests), `just manual-sync`, and `agent-practice-sprawl check --strict --no-update`.

`just manual-sync` needs Python 3.12 or later. It compares the ten practice pages with the sibling practice checkouts. The repos root is the parent of the `agent-practice-suite` directory. Exit 2 means the checker could not read its inputs or find any sibling checkouts under that root. A missing checkout is reported.

When that comparison reports drift, run `just sync-manual` to rewrite the generated skill, command, and installer-flag fragments. Then run `just manual-sync` again.

## Publish on GitHub Pages

A successful push to the default branch publishes the contents of `docs/`. Select **GitHub Actions** as the repository’s Pages source. The Pages workflow validates pull requests and pushes. You can also run the workflow manually on that branch.

See the [feature index](docs/features/README.md) for local browsing and verification steps.
