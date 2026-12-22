---
name: verify-app
description: Verify local browsing, the five developer guides, all manual links, directory navigation, the integration guide and contributor checks for the Agent Practices Workshop manual, plus installer behavior with stub repositories.
---

# Verify the suite manual

## Launch

Run this from the repository root in Bash. The manual opens directly from disk. The browser driver uses a temporary headless Chromium profile and blocks the page from accessing the network.

```bash
evidence=$(mktemp -d "${TMPDIR:-/tmp}/suite-proof.XXXXXX")
scratch=$(mktemp -d "$evidence/runtime.XXXXXX")
export TMPDIR="$scratch"
set -o pipefail
```

## Doctor

Use Node.js 24.8 or later, npm, just, lychee 0.24.2, and the Playwright Node package with a compatible Chromium.

The manual sync fixtures need Python 3.12 or later. Run them with the installer, doctor, and clean tests using `just test`. `just ci` also runs `just manual-sync`. Use `just sync-manual` to rewrite generated fragments from the sibling checkouts. `just clean` removes local caches and keeps tracked files, `.venv`, and `.worktrees`.

The installer tests need Bash 5.2 or later, jq, flock, and a writable temporary directory that permits execution. Set TMPDIR before Launch if the default temporary filesystem uses noexec.

If Playwright is installed outside the checkout, set NODE_PATH to its parent node_modules directory.

If using a system installation, set CHROMIUM to a browser executable.

```bash
node --version && npm --version && just --version && lychee --version
node -p 'require.resolve("playwright")'
test -r docs/index.html && test -r docs/style.css
```

When maintaining the feature map, check that the Docs CLI recognizes feature documents.

```bash
agent-practice-docs new feature example --status draft --dry-run
```

## Drive

Run all three commands. Record each exit status immediately. The [feature index](../../../docs/features/README.md) lists the reader actions and expected results.

```bash
node .agents/skills/verify-app/browse.cjs 2>&1 | tee "$evidence/browse.log"
printf "Browser exit %s\n" "$?" >> "$evidence/status.log"
just check 2>&1 | tee "$evidence/check.log"
printf "Recipe exit %s\n" "$?" >> "$evidence/status.log"
bash tests/test_install_suite.bash 2>&1 | tee "$evidence/install.log"
printf "Installer tests exit %s\n" "$?" >> "$evidence/status.log"
```

The browser checks the 16 manual pages named in the [feature index](../../../docs/features/README.md): the home page, five guides, and ten practice pages. The installer tests cover `feat.install-suite`.

For a feature-map change, stage the documents, then run `agent-practice-docs reindex && agent-practice-docs check --strict`.

## Evidence

The browser prints Pass for each completed feature ID and names every practice it opens. It follows each local HTML link in Chromium, checks fragment targets and stylesheets, compares each external source href with its canonical repository address, and requires the 16 manual pages. External availability requires network access and stays Unrun. Record Pass for `feat.validate-manual` when `just check` exits zero and lychee reports zero errors. Record Pass for `feat.install-suite` when the installer test runner exits zero with a positive pass count and zero failures. Record Fail with the failed assertion or diagnostic. Record Unrun with the missing prerequisite for a check that could not start. Publishing has an external side effect and stays Unrun. A real clone of the practice repositories stays Unrun.

## Cleanup

The driver closes Chromium. Remove only the disposable runtime directory created above. The transcripts stay in the printed evidence directory.

```bash
unset TMPDIR
rm -rf -- "${scratch:?}"
printf '%s\n' "$evidence"
```

## Helpers

`browse.cjs` follows links in an offline browser context. Run it from the repository root so it can locate the manual.

## Feature-to-Source Map

| Feature document | Sources |
| --- | --- |
| docs/features/offline-manual.md | docs/index.html, docs/style.css |
| docs/features/practice-directory.md | docs/index.html, docs/tools/*.html |
| docs/features/integration-walkthrough.md | docs/index.html, docs/tools/*.html |
| docs/features/developer-guides.md | docs/index.html, docs/guides/*.html, docs/tools/*.html |
| docs/features/manual-checks.md | justfile, README.md, .github/workflows/pages.yml |
| docs/features/install-suite.md | install-suite.sh, suite-manifest.json, tests/test_*.bash, tests/harness.bash |
| docs/features/suite-doctor.md | suite-doctor.sh, tests/test_suite_doctor.bash |
| docs/features/manual-sync.md | scripts/check_manual_sync.py, scripts/manual_sync/*.py, tests/test_manual_sync.py, justfile, suite-manifest.json, docs/tools/*.html |
