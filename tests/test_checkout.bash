#!/usr/bin/env bash
# Checkout reuse, clone, update, and install execution.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=tests/harness.bash
source "$root/tests/harness.bash"
harness_setup "$root"

case_name=reuse-and-repeat
reset_case
add_run_tools
write_repo agent-practice-builds
run_installer --practices builds --host none --source-dir "$case_src"
assert_status 0
assert_out_has "ok builds"
assert_out_has "summary: 1 installed"
assert_out_has "next builds:"
assert_log_has "$install_log" "agent-practice-builds --host none"
assert_log_empty "$git_log"
: >"$install_log"
run_installer --practices builds --host none --source-dir "$case_src"
assert_status 0
assert_log_has "$install_log" "agent-practice-builds --host none"
assert_log_empty "$git_log"

case_name=clone-then-update
reset_case
add_run_tools
run_installer --practices builds --host none
assert_status 0
assert_log_has "$git_log" "https://github.com/ntwest/agent-practice-builds.git"
assert_log_has "$install_log" "agent-practice-builds --host none"
managed=$case_xdg/agent-practices/repos/agent-practice-builds
if [[ ! -x $managed/install.sh ]]; then
	fail "clone did not leave an executable install.sh"
else
	ok
fi
: >"$git_log"
: >"$install_log"
run_installer --practices builds --host none
assert_status 0
assert_log_has "$git_log" "pull"
assert_log_has "$git_log" "--ff-only"
assert_log_lacks "$git_log" "clone"
assert_log_has "$install_log" "agent-practice-builds --host none"
if [[ ! -f $managed/pulled ]]; then
	fail "update did not pull the managed checkout"
else
	ok
fi

case_name=cdpath-uses-the-local-checkout
reset_case
add_run_tools
work_dir=$case_tmp/work
decoy=$case_tmp/decoy
mkdir -p -- "$work_dir/repos/agent-practice-builds" "$decoy/repos/agent-practice-builds"
printf '%s\n' '#!/usr/bin/bash' "printf '%s\n' local >> \"\$INSTALL_LOG\"" \
	>"$work_dir/repos/agent-practice-builds/install.sh"
printf '%s\n' '#!/usr/bin/bash' "printf '%s\n' decoy >> \"\$INSTALL_LOG\"" \
	>"$decoy/repos/agent-practice-builds/install.sh"
chmod +x -- \
	"$work_dir/repos/agent-practice-builds/install.sh" \
	"$decoy/repos/agent-practice-builds/install.sh"
run_cwd=$work_dir
run_cdpath=$decoy
run_installer --practices builds --host none --source-dir repos
assert_status 0
assert_out_has "ok builds"
assert_out_lacks "$decoy"
assert_log_has "$install_log" "local"
assert_log_lacks "$install_log" "decoy"

case_name=inherited-git-dir-is-ignored
reset_case
add_run_tools
run_git_dir=$case_tmp/other-git
run_installer --practices builds --host none
assert_status 0
assert_log_has "$git_log" "https://github.com/ntwest/agent-practice-builds.git"
assert_err_lacks "git saw inherited git env"

case_name=not-a-git-checkout
reset_case
add_run_tools
mkdir -p -- "$case_xdg/agent-practices/repos/agent-practice-builds"
run_installer --practices builds --host none
assert_status 1
assert_err_has "not a git checkout"
assert_log_empty "$git_log"

case_name=host-codex
reset_case
add_run_tools
add_exe codex
write_repo agent-practice-builds
run_installer --practices builds --host codex --source-dir "$case_src"
assert_status 0
assert_log_has "$install_log" "--host"
assert_log_has "$install_log" "codex"

case_name=host-auto-with-no-hosts
reset_case
add_run_tools
write_repo agent-practice-builds
run_installer --practices builds --host auto --source-dir "$case_src"
assert_status 0
assert_err_has "no agent host is on PATH"
assert_log_has "$install_log" "--host"
assert_log_has "$install_log" "auto"

case_name=lang-passed-through
reset_case
add_run_tools
write_repo agent-practice-writing-code
run_installer --practices writing-code --host none --lang python,rust --source-dir "$case_src"
assert_status 0
assert_log_has "$install_log" "--lang"
assert_log_has "$install_log" 'python\,rust'

case_name=failure-stops
reset_case
add_run_tools
write_repo agent-practice-builds
write_repo agent-practice-sprawl
FAIL_PRACTICE=agent-practice-builds
run_installer --practices builds,sprawl --host none --source-dir "$case_src"
assert_status 1
assert_out_has "failed builds"
assert_err_has "exited"
assert_log_has "$install_log" "agent-practice-builds"
assert_log_lacks "$install_log" "agent-practice-sprawl"

case_name=full-profile-order
reset_case
add_run_tools
add_exe mise
full_repos=(
	agent-practice-ops
	agent-practice-builds
	agent-practice-architecture
	agent-practice-intake
	agent-practice-writing-code
	agent-practice-sprawl
	agent-practice-docs
	agent-practice-diagramming
	agent-practice-shared-knowledge
	agent-practice-quota-select
)
for repo in "${full_repos[@]}"; do
	write_repo "$repo"
done
run_installer --profile full --host none --lang python --source-dir "$case_src"
assert_status 0
assert_out_has "summary: 10 installed"
assert_log_empty "$git_log"
assert_log_lacks "$install_log" "agent-practice-building"
assert_log_lacks "$install_log" "agent-practice-research"
order_text=$(cut -d ' ' -f 1 -- "$install_log")
expected_order=$(
	printf '%s\n' \
		agent-practice-ops \
		agent-practice-builds \
		agent-practice-architecture \
		agent-practice-intake \
		agent-practice-writing-code \
		agent-practice-sprawl \
		agent-practice-docs \
		agent-practice-diagramming \
		agent-practice-shared-knowledge \
		agent-practice-quota-select
)
if [[ $order_text != "$expected_order" ]]; then
	fail "install order mismatch"
	printf 'got:\n%s\nwant:\n%s\n' "$order_text" "$expected_order" >&2
else
	ok
fi
assert_log_has "$install_log" "--with-writing-docs"
assert_log_has "$install_log" "--lang"
assert_log_has "$install_log" "python"
harness_finish
