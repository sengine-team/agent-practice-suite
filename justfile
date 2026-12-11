# Validate every page and check local files and fragment links.
check:
    npx --yes html-validate@11.28.0 'docs/**/*.html'
    lychee --offline --include-fragments README.md 'docs/**/*.html'

# Run the suite installer and doctor tests.
test:
    bash tests/test_install_suite.bash
    bash tests/test_suite_doctor.bash

# Compare the tree with the Sprawl baseline.
agent-practice-sprawl *ARGS:
    agent-practice-sprawl check {{ARGS}}

# Run the local gate: manual checks, installer tests, and Sprawl.
ci: check test
    agent-practice-sprawl check --strict --no-update
