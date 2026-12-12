# Validate every page and check local files and fragment links.
check:
    npx --yes html-validate@11.28.0 'docs/**/*.html'
    lychee --offline --include-fragments README.md 'docs/**/*.html'

# Run the installer, doctor, and manual sync tests.
test:
    bash tests/test_install_suite.bash
    bash tests/test_suite_doctor.bash
    python3 -B -m unittest discover -s tests -p test_manual_sync.py

# Compare the twelve practice pages with sibling checkouts.
manual-sync:
    python3 -B scripts/check_manual_sync.py

# Update generated fragments in the twelve practice pages from sibling checkouts.
sync-manual:
    python3 -B scripts/check_manual_sync.py --sync

# Compare the tree with the Sprawl baseline.
agent-practice-sprawl *ARGS:
    agent-practice-sprawl check {{ARGS}}

# Run the local gate: manual checks, fixture tests, manual sync, and Sprawl.
ci: check test manual-sync
    agent-practice-sprawl check --strict --no-update
