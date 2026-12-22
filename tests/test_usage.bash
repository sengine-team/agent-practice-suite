#!/usr/bin/env bash
# Usage and argument errors for install-suite.sh.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=tests/harness.bash
source "$root/tests/harness.bash"
harness_setup "$root"

if [[ ! -x $installer ]]; then
	fail "installer is not executable"
else
	ok
fi

case_name=help
reset_case
run_installer --help
assert_status 0
assert_out_has "--dry-run"
assert_out_has "--uninstall"
assert_out_has "minimal"

case_name=help-without-jq
reset_case
rm -f -- "$case_bin/jq"
run_installer --help
assert_status 0
assert_out_has "Usage:"

case_name=unknown-option
reset_case
run_installer --not-a-flag
assert_status 2
assert_err_has "unknown option"

case_name=profile-twice
reset_case
run_installer --profile core --profile full
assert_status 2
assert_err_has "--profile given twice"

case_name=profile-unknown
reset_case
run_installer --profile nope --list
assert_status 2
assert_err_has "unknown profile"

case_name=host-missing-value
reset_case
run_installer --host
assert_status 2
assert_err_has "--host needs a value"

harness_finish
