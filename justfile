# Validate every page and check local files and fragment links.
check:
    npx --yes html-validate@11.28.0 'docs/**/*.html'
    lychee --offline --include-fragments README.md 'docs/**/*.html'

# Run the suite installer tests.
test:
    bash tests/test_install_suite.bash
