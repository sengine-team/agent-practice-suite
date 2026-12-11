#!/usr/bin/env bash
# Dry-run plans that must not clone or install.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=tests/harness.bash
source "$root/tests/harness.bash"
harness_setup "$root"

case_name=dry-run-core-does-not-mutate
reset_case
add_run_tools
run_installer --profile core --host none --dry-run
assert_status 0
assert_out_has "plan clone"
assert_out_has "agent-practice-builds"
assert_out_has "would-run"
assert_out_has "--dry-run"
assert_out_has "--host"
assert_out_has "none"
assert_out_lacks "agent-practice-docs"
assert_out_lacks "agent-practice-building"
assert_out_lacks "agent-practice-ops"
assert_log_empty "$git_log"
assert_log_empty "$install_log"
if [[ -e $case_xdg ]]; then
	fail "dry-run created $case_xdg"
else
	ok
fi

case_name=dry-run-writing-docs-space
reset_case
add_run_tools
space_src=$case_tmp/my\ sources
write_repo agent-practice-docs "$space_src/agent-practice-docs"
run_installer --practices docs,writing-docs --host none --dry-run --source-dir "$space_src"
assert_status 0
assert_out_has "plan reuse"
assert_out_has "--with-writing-docs"
assert_out_lacks "agent-practice-writing-docs"
assert_log_empty "$install_log"
assert_log_empty "$git_log"
if grep -F -q -- 'my\ sources' <<<"$last_out"; then
	ok
else
	fail "dry-run did not quote the source path"
	printf 'stdout:\n%s\n' "$last_out" >&2
fi
if [[ -e $case_xdg ]]; then
	fail "dry-run created $case_xdg"
else
	ok
fi

harness_finish
