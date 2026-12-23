# Validate every page and check local files and fragment links.
check:
    npx --yes html-validate@11.28.0 'docs/**/*.html'
    lychee --offline --include-fragments README.md 'docs/**/*.html'

# Run the installer, doctor, clean, and manual sync tests.
test *args:
    bash tests/test_install_suite.bash
    bash tests/test_suite_doctor.bash
    bash tests/test_clean.bash
    python3 -B -m unittest discover -s tests -p test_manual_sync.py {{args}}

# Compare the ten practice pages with sibling checkouts.
manual-sync:
    python3 -B -m scripts.check_manual_sync

# Update generated fragments in the ten practice pages from sibling checkouts.
sync-manual:
    python3 -B -m scripts.check_manual_sync --sync

# Compare the tree with the Sprawl baseline.
sprawl *args:
    agent-practice-sprawl check {{args}}

# Run read-only Sprawl audit against per-language base standards and integration-point complexity.
sprawl-audit *args:
    @agent-practice-sprawl audit {{args}}

# Time `just ci` against its recorded wall-time budget. Runs the full CI 6 times, so never call it from ci.
[positional-arguments]
sprawl-perf *args:
    @agent-practice-sprawl perf --no-update "$@"

# Remove local caches and temp artifacts. Keep tracked files, .venv, and .worktrees.
clean:
    #!/bin/sh
    set -eu
    unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
    inside=$(git rev-parse --is-inside-work-tree) || {
        printf '%s\n' 'clean: not a git checkout' >&2
        exit 1
    }
    if [ "$inside" != true ]; then
        printf '%s\n' 'clean: not a git checkout' >&2
        exit 1
    fi
    CLEAN_FAIL=$(mktemp "${TMPDIR:-/tmp}/suite-clean-status.XXXXXX")
    export CLEAN_FAIL
    trap 'rm -f -- "$CLEAN_FAIL"' EXIT
    : > "$CLEAN_FAIL"
    find . \
        \( -path './.git' -o -path './.venv' -o -path './.worktrees' \) -prune -o \
        -type d \( \
            -name '__pycache__' -o \
            -name '.pytest_cache' -o \
            -name '.ruff_cache' -o \
            -name '.mypy_cache' -o \
            -name 'htmlcov' -o \
            -name '.lycheecache' -o \
            -name 'node_modules' \
        \) -prune -exec sh -c '
            set -eu
            for path do
                listed=$(git --literal-pathspecs ls-files -- "$path") || exit 1
                if [ -n "$listed" ]; then
                    continue
                fi
                if ! rm -rf -- "$path"; then
                    printf "fail\n" > "$CLEAN_FAIL"
                    exit 1
                fi
            done
        ' clean-dirs {} +
    find . \
        \( -path './.git' -o -path './.venv' -o -path './.worktrees' \) -prune -o \
        \( -type f -o -type l \) \( \
            -name '*.pyc' -o \
            -name '*.pyo' -o \
            -name '.coverage' -o \
            -name '.coverage.*' -o \
            -name 'coverage.xml' -o \
            -name '.lycheecache' -o \
            -name '__pycache__' -o \
            -name '.pytest_cache' -o \
            -name '.ruff_cache' -o \
            -name '.mypy_cache' -o \
            -name 'htmlcov' -o \
            -name 'node_modules' \
        \) -exec sh -c '
            set -eu
            for path do
                if git --literal-pathspecs ls-files --error-unmatch -- "$path" >/dev/null 2>&1; then
                    continue
                else
                    status=$?
                    if [ "$status" -ne 1 ]; then
                        printf "clean: git ls-files failed for %s\n" "$path" >&2
                        exit 1
                    fi
                fi
                if ! rm -f -- "$path"; then
                    printf "fail\n" > "$CLEAN_FAIL"
                    exit 1
                fi
            done
        ' clean-files {} +
    if [ -d ./.agent-practice-docs ] && [ ! -L ./.agent-practice-docs ]; then
        find ./.agent-practice-docs \( -type f -o -type l \) -exec sh -c '
            set -eu
            for path do
                if git --literal-pathspecs ls-files --error-unmatch -- "$path" >/dev/null 2>&1; then
                    continue
                else
                    status=$?
                    if [ "$status" -ne 1 ]; then
                        printf "clean: git ls-files failed for %s\n" "$path" >&2
                        exit 1
                    fi
                fi
                if ! rm -f -- "$path"; then
                    printf "fail\n" > "$CLEAN_FAIL"
                    exit 1
                fi
            done
        ' clean-docs {} +
    fi
    if [ -s "$CLEAN_FAIL" ]; then
        printf '%s\n' 'clean: removal failed' >&2
        exit 1
    fi

# Run the local gate: manual checks, fixture tests, manual sync, and Sprawl.
ci: check test manual-sync
    agent-practice-sprawl check --strict --no-update

# Select native test suites using Sprawl's JSON interface. Uncertainty runs every suite.
[positional-arguments]
test-changed base="HEAD":
    #!/usr/bin/env bash
    set -euo pipefail
    full() { echo "test-changed: full suite ($1)" >&2; exec just test; }
    untracked=$(git ls-files --others --exclude-standard) || full inventory
    [[ -z "$untracked" ]] || full untracked
    revision=$(git rev-parse --verify --end-of-options "$1^{commit}") || full base
    git diff --quiet "$revision" -- suite-manifest.json justfile agent-practice-sprawl.toml ':(glob)**/pyproject.toml' ':(glob)**/uv.lock' ':(glob)**/conftest.py' ':(glob)**/justfile' || full configuration
    report=$("${SPRAWL_BIN:-agent-practice-sprawl}" test-select --base "$revision" --format json) || full selector
    selection=$(jq -ers '
        select(length == 1) | .[0] |
        select(.mode == "selected" and (.tests | type == "array" and length > 0)) |
        select(all(.tests[]; type == "string" and test("^[a-zA-Z0-9_./*-]+\\z"))) |
        .tests | unique[]' <<<"$report") || full selection
    while IFS= read -r file; do
        case "$file" in
            tests/test_suite_doctor.bash|tests/test_install_suite.bash|tests/test_manual_sync.py) ;;
            *) full unmapped ;;
        esac
        [[ -f $file && ! -L $file ]] || full missing
    done <<<"$selection"
    while IFS= read -r file; do
        case "$file" in
            tests/test_manual_sync.py) python3 -B -m unittest discover -s tests -p test_manual_sync.py ;;
            *) bash "$file" ;;
        esac
    done <<<"$selection"
