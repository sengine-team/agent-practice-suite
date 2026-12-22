#!/usr/bin/env bash
# Tool, home, source directory, host, and renderer preflight.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=tests/harness.bash
source "$root/tests/harness.bash"
harness_setup "$root"

case_name=list-without-jq
reset_case
rm -f -- "$case_bin/jq"
run_installer --list
assert_status 1
assert_err_has "missing required tool: jq"

case_name=home-unset
reset_case
keep_home=0
run_installer --practices builds --host none --dry-run
assert_status 1
assert_err_has "HOME is unset"

case_name=source-dir-not-directory
reset_case
source_file=$case_tmp/not-a-dir
printf 'x\n' >"$source_file"
run_installer --practices builds --host none --dry-run --source-dir "$source_file"
assert_status 1
assert_err_has "source dir is not a directory"

case_name=host-all-missing
reset_case
add_run_tools
write_repo agent-practice-builds
run_installer --practices builds --host all --source-dir "$case_src"
assert_status 1
assert_err_has "missing:"
assert_log_empty "$install_log"
assert_log_empty "$git_log"

case_name=missing-uv
reset_case
add_run_tools 0
write_repo agent-practice-builds
run_installer --practices builds --host none --dry-run --source-dir "$case_src"
assert_status 1
assert_err_has "missing required tool: uv"
assert_log_empty "$install_log"

case_name=diagramming-without-renderer
reset_case
add_run_tools
write_repo agent-practice-diagramming
run_installer --practices diagramming --host none --dry-run --source-dir "$case_src"
assert_status 1
assert_err_has "diagramming needs java and dot"
assert_log_empty "$install_log"

case_name=diagramming-with-mise
reset_case
add_run_tools
add_exe mise
write_repo agent-practice-diagramming
run_installer --practices diagramming --host none --dry-run --source-dir "$case_src"
assert_status 0
assert_out_has "agent-practice-diagramming"
assert_out_has "would-run"
assert_log_empty "$install_log"

harness_finish
