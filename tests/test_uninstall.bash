#!/usr/bin/env bash
# Uninstall plans, summaries, and missing checkouts.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=tests/harness.bash
source "$root/tests/harness.bash"
harness_setup "$root"

case_name=uninstall-summary
reset_case
add_run_tools
write_repo agent-practice-builds
run_installer --practices builds --host none --uninstall --source-dir "$case_src"
assert_status 0
assert_out_has "summary: 1 uninstalled"
assert_out_lacks "next "
assert_log_has "$install_log" "--uninstall"

case_name=uninstall-dry-run-skips-next-steps
reset_case
add_run_tools
write_repo agent-practice-builds
run_installer --practices builds --host none --dry-run --uninstall --source-dir "$case_src"
assert_status 0
assert_out_has "--uninstall"
assert_out_lacks "next "
assert_log_empty "$install_log"
if [[ -e $case_xdg ]]; then
	fail "uninstall dry-run created $case_xdg"
else
	ok
fi

case_name=uninstall-skips-renderer-preflight
reset_case
add_run_tools
write_repo agent-practice-diagramming
run_installer --practices diagramming --host none --uninstall --source-dir "$case_src"
assert_status 0
assert_log_has "$install_log" "--uninstall"
assert_err_lacks "diagramming needs java and dot"

case_name=uninstall-missing-does-not-clone
reset_case
add_run_tools
run_installer --practices builds --host none --uninstall
assert_status 1
assert_err_has "checkout missing for uninstall"
assert_log_empty "$git_log"
assert_log_empty "$install_log"

harness_finish
