# Agent Practices Workshop

The [suite manual](docs/index.html) explains how twelve Agent Practices projects fit together. Start with [installation](docs/guides/install.html) or [adopting the suite in a repository](docs/guides/apply-to-repo.html). The [comparison](docs/guides/standalone-vs-ops.html) shows which practices work on a single laptop. For supervised work, read [Ops and Garden](docs/guides/ops-and-garden.html) and the [worked scenarios](docs/guides/workflows.html). The workflow on the home page follows an interrupted file import from request to verification.

## Read the manual locally

Open `docs/index.html` in a browser. The pages and stylesheet use relative links and work offline. Source repository links may require access.

## Install the practices

[install-suite.sh](install-suite.sh) clones or updates the selected practice repositories and runs each `./install.sh`. `./install-suite.sh --help` lists the `core`, `standalone`, and `full` profiles. `minimal` is an alias of `core`. Building and Research are reference collections and are not installed.

## Check host health

[suite-doctor.sh](suite-doctor.sh) checks all four agent hosts (`claude`, `codex`, `grok`, `agy`) for duplicate plugin entries, stale or mismatched staged hashes under `$XDG_DATA_HOME/agent-practices/<repo>/current`, broken symlinks, and strict Antigravity bundle validation (`agy plugin validate --strict`). Pass `--host <csv|auto|all>` and `--json` for machine-readable output.

## Check a change

Install Node.js 24.8 or later with npm, just and lychee 0.24.2. Run the checks from this checkout.

```sh
just check
```

The first check fetches HTML Validate through npm and validates every HTML page. The second checks local links and fragment identifiers in the manual and this README. It skips external URLs.

```sh
bash tests/test_install_suite.bash
```

The installer test uses temporary directories and does not clone the practice repositories.

```sh
just ci
```

`just ci` runs the manual checks, installer and doctor tests, Python 3.12+ manual sync fixtures, `just manual-sync`, and `agent-practice-sprawl check --strict --no-update`.

`just manual-sync` needs Python 3.12 or later. It compares the twelve practice pages with the sibling practice checkouts. The repos root is the parent of the `agent-practice-suite` directory. Exit 2 means the checker could not read its inputs or find any sibling checkouts under that root. A missing checkout is reported.

When that comparison reports drift, run `just sync-manual` to rewrite the generated skill, command, and installer-flag fragments. Then run `just manual-sync` again.

## Publish on GitHub Pages

Select **GitHub Actions** as the repository’s Pages source. The Pages workflow validates pull requests and pushes. A successful push to the default branch publishes the contents of `docs/`. You can also run the workflow manually on that branch.

See the [feature index](docs/features/README.md) for local browsing and verification steps.
