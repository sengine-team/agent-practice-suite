#!/usr/bin/env bash
# --verify option behavior for install-suite.sh.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=tests/harness.bash
source "$root/tests/harness.bash"
harness_setup "$root"

real_readlink=$(need_tool readlink)
real_find=$(need_tool find)
real_sha256sum=$(need_tool sha256sum)
real_mktemp=$(need_tool mktemp)
real_rm=$(need_tool rm)

setup_verify_copy() {
	local doctor_exit=$1
	verify_dir=$case_tmp/suite
	doctor_log=$case_tmp/doctor.log
	: >"$doctor_log"
	mkdir -p -- "$verify_dir"
	cp -- "$root/install-suite.sh" "$verify_dir/install-suite.sh"
	cp -- "$root/suite-manifest.json" "$verify_dir/suite-manifest.json"
	chmod +x -- "$verify_dir/install-suite.sh"
	cat >"$verify_dir/suite-doctor.sh" <<-EOF
		#!/usr/bin/env bash
		printf '%s\n' "\$*" >>"$doctor_log"
		exit $doctor_exit
	EOF
	chmod +x -- "$verify_dir/suite-doctor.sh"
	installer=$verify_dir/install-suite.sh
}

case_name=help-mentions-verify
reset_case
run_installer --help
assert_status 0
assert_out_has "--verify"

case_name=verify-rejects-uninstall
reset_case
run_installer --uninstall --verify
assert_status 2
assert_err_has "--verify cannot be used with --uninstall"

case_name=verify-dry-run-plans-doctor
reset_case
add_run_tools
add_exe claude
write_repo agent-practice-builds
setup_verify_copy 0
run_installer --practices builds --host claude --source-dir "$case_src" --dry-run --verify
assert_status 0
assert_out_has "would-run $verify_dir/suite-doctor.sh --host claude --source-dir $case_src"
assert_log_empty "$doctor_log"

case_name=verify-passes-when-doctor-exits-zero
reset_case
add_run_tools
add_exe claude
write_repo agent-practice-builds
setup_verify_copy 0
run_installer --practices builds --host claude --source-dir "$case_src" --verify
assert_status 0
assert_out_has "verify $verify_dir/suite-doctor.sh"
assert_out_has "ok verify"
assert_out_has "summary: 1 installed"
assert_log_has "$doctor_log" "--host claude --source-dir $case_src"

case_name=verify-fails-when-doctor-exits-nonzero
reset_case
add_run_tools
add_exe claude
write_repo agent-practice-builds
setup_verify_copy 1
run_installer --practices builds --host claude --source-dir "$case_src" --verify
assert_status 1
assert_out_has "failed verify"
assert_out_lacks "summary: 1 installed"
assert_err_has "suite-doctor.sh exited 1"

case_name=verify-with-host-none-omits-host-none-flag
reset_case
add_run_tools
write_repo agent-practice-builds
setup_verify_copy 0
run_installer --practices builds --host none --source-dir "$case_src" --verify
assert_status 0
assert_out_has "ok verify"
assert_log_lacks "$doctor_log" "--host none"
assert_log_has "$doctor_log" "--source-dir $case_src"

case_name=verify-runs-real-suite-doctor
reset_case
add_run_tools
ln -s -- "$real_readlink" "$case_bin/readlink"
ln -s -- "$real_find" "$case_bin/find"
ln -s -- "$real_sha256sum" "$case_bin/sha256sum"
ln -s -- "$real_mktemp" "$case_bin/mktemp"
ln -s -- "$real_rm" "$case_bin/rm"
write_repo agent-practice-builds
installer=$root/install-suite.sh
run_installer --practices builds --host none --source-dir "$case_src" --verify
assert_status 0
assert_out_has "ok verify"
assert_out_has "summary: 1 installed"

harness_finish
