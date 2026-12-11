# Shared installer-test harness. Source this file; do not execute it.
# The caller sets strict mode. This file does not change shell options.

fail() {
	printf 'FAIL %s: %s\n' "$case_name" "$*" >&2
	failures=$((failures + 1))
}

ok() {
	passes=$((passes + 1))
}

need_tool() {
	local name=$1 candidate target
	local -a found=()
	mapfile -t found < <(type -a -p "$name" 2>/dev/null || true)
	for candidate in "${found[@]}"; do
		if [[ -L $candidate ]]; then
			target=$(readlink -f -- "$candidate")
		else
			target=$candidate
		fi
		if [[ $target == */mise ]]; then
			continue
		fi
		if [[ -x $target ]]; then
			printf '%s\n' "$target"
			return 0
		fi
	done
	printf 'missing test tool: %s\n' "$name" >&2
	exit 1
}
reset_case() {
	case_tmp=$(mktemp -d "$work/case.XXXXXX")
	case_bin=$case_tmp/bin
	case_home=$case_tmp/home
	case_xdg=$case_tmp/xdg
	case_src=$case_tmp/src
	case_err=$case_tmp/stderr
	git_log=$case_tmp/git.log
	install_log=$case_tmp/install.log
	mkdir -p -- "$case_bin" "$case_home" "$case_src"
	: >"$git_log"
	: >"$install_log"
	: >"$case_err"
	FAIL_PRACTICE=
	run_cwd=
	run_cdpath=
	run_git_dir=
	keep_home=1
	ln -s -- "$real_jq" "$case_bin/jq"
	ln -s -- "$real_sort" "$case_bin/sort"
}

add_run_tools() {
	local with_uv=${1:-1}
	ln -s -- "$real_mkdir" "$case_bin/mkdir"
	ln -s -- "$real_flock" "$case_bin/flock"
	ln -s -- "$real_cp" "$case_bin/cp"
	ln -s -- "$real_chmod" "$case_bin/chmod"
	cp -- "$git_stub" "$case_bin/git"
	chmod +x -- "$case_bin/git"
	if ((with_uv)); then
		cp -- "$uv_stub" "$case_bin/uv"
		chmod +x -- "$case_bin/uv"
	fi
}

add_exe() {
	local name=$1
	printf '%s\n' '#!/usr/bin/bash' 'exit 0' >"$case_bin/$name"
	chmod +x -- "$case_bin/$name"
}

write_repo() {
	local repo=$1
	local dest=${2:-$case_src/$repo}
	mkdir -p -- "$dest"
	cp -- "$install_stub" "$dest/install.sh"
	chmod +x -- "$dest/install.sh"
}

run_installer() {
	local -a env_cmd=(
		env
		--ignore-environment
		"PATH=$case_bin"
		"XDG_DATA_HOME=$case_xdg"
		"GIT_LOG=$git_log"
		"INSTALL_LOG=$install_log"
		"INSTALL_STUB=$install_stub"
		LANG=C
		LC_ALL=C
	)
	if ((keep_home)); then
		env_cmd+=("HOME=$case_home")
	fi
	if [[ -n ${FAIL_PRACTICE:-} ]]; then
		env_cmd+=("FAIL_PRACTICE=$FAIL_PRACTICE")
	fi
	if [[ -n $run_cdpath ]]; then
		env_cmd+=("CDPATH=$run_cdpath")
	fi
	if [[ -n $run_git_dir ]]; then
		env_cmd+=("GIT_DIR=$run_git_dir")
	fi
	# A redirect on the assignment does not capture command-substitution
	# stderr. The brace group does. Errexit stays off so a failing installer
	# is recorded instead of aborting the harness.
	set +e
	{
		last_out=$(
			if [[ -n $run_cwd ]]; then
				cd -- "$run_cwd" || exit $?
			fi
			"${env_cmd[@]}" "$real_bash" "$installer" "$@"
		)
		last_status=$?
	} 2>"$case_err"
	set -e
	last_err=$(cat -- "$case_err")
}

assert_status() {
	local want=$1
	if [[ $last_status -ne $want ]]; then
		fail "status $last_status, want $want"
		printf 'stdout:\n%s\nstderr:\n%s\n' "$last_out" "$last_err" >&2
		return 0
	fi
	ok
}

assert_out_has() {
	local needle=$1
	if [[ $last_out != *"$needle"* ]]; then
		fail "stdout missing [$needle]"
		printf 'stdout:\n%s\n' "$last_out" >&2
		return 0
	fi
	ok
}

assert_out_lacks() {
	local needle=$1
	if [[ $last_out == *"$needle"* ]]; then
		fail "stdout unexpectedly contains [$needle]"
		printf 'stdout:\n%s\n' "$last_out" >&2
		return 0
	fi
	ok
}

assert_err_has() {
	local needle=$1
	if [[ $last_err != *"$needle"* ]]; then
		fail "stderr missing [$needle]"
		printf 'stderr:\n%s\n' "$last_err" >&2
		return 0
	fi
	ok
}

assert_err_lacks() {
	local needle=$1
	if [[ $last_err == *"$needle"* ]]; then
		fail "stderr unexpectedly contains [$needle]"
		printf 'stderr:\n%s\n' "$last_err" >&2
		return 0
	fi
	ok
}

assert_log_has() {
	local file=$1 needle=$2
	local body
	body=$(cat -- "$file")
	if [[ $body != *"$needle"* ]]; then
		fail "log $file missing [$needle]"
		printf 'log:\n%s\n' "$body" >&2
		return 0
	fi
	ok
}

assert_log_empty() {
	local file=$1
	if [[ -s $file ]]; then
		fail "log $file is not empty"
		printf 'log:\n%s\n' "$(cat -- "$file")" >&2
		return 0
	fi
	ok
}

assert_log_lacks() {
	local file=$1 needle=$2
	local body
	body=$(cat -- "$file")
	if [[ $body == *"$needle"* ]]; then
		fail "log $file unexpectedly contains [$needle]"
		printf 'log:\n%s\n' "$body" >&2
		return 0
	fi
	ok
}

harness_setup() {
	local root=$1
	installer=$root/install-suite.sh
	passes=0
	failures=0
	case_name=
	keep_home=1
	FAIL_PRACTICE=
	run_cwd=
	run_cdpath=
	run_git_dir=
	last_status=0
	last_out=
	last_err=
	case_tmp=
	case_bin=
	case_home=
	case_xdg=
	case_src=
	case_err=
	git_log=
	install_log=
	real_bash=$(need_tool bash)
	real_jq=$(need_tool jq)
	real_sort=$(need_tool sort)
	real_mkdir=$(need_tool mkdir)
	real_flock=$(need_tool flock)
	real_cp=$(need_tool cp)
	real_chmod=$(need_tool chmod)

	work=$(mktemp -d)
	trap 'rm -rf -- "$work"' EXIT

	install_stub=$work/install-stub.sh
	cat >"$install_stub" <<-'EOF'
		#!/usr/bin/bash
		set -euo pipefail
		name=${PWD##*/}
		{
			printf '%s' "$name"
			for arg in "$@"; do
				printf ' %q' "$arg"
			done
			printf '\n'
		} >>"${INSTALL_LOG:?}"
		if [[ ${FAIL_PRACTICE:-} == "$name" ]]; then
			exit 1
		fi
	EOF
	chmod +x -- "$install_stub"

	uv_stub=$work/uv
	printf '%s\n' '#!/usr/bin/bash' 'exit 0' >"$uv_stub"
	chmod +x -- "$uv_stub"

	git_stub=$work/git
	cat >"$git_stub" <<-'EOF'
		#!/usr/bin/bash
		set -euo pipefail
		if [[ -n ${GIT_DIR:-} || -n ${GIT_WORK_TREE:-} || -n ${GIT_INDEX_FILE:-} ]]; then
			printf 'git saw inherited git env\n' >&2
			exit 1
		fi
		log=${GIT_LOG:?}
		{
			first=1
			for arg in "$@"; do
				if ((first)); then
					printf '%q' "$arg"
					first=0
				else
					printf ' %q' "$arg"
				fi
			done
			printf '\n'
		} >>"$log"
		if [[ ${1-} == clone ]]; then
			dest=${4:?}
			mkdir -p -- "$dest/.git"
			cp -- "${INSTALL_STUB:?}" "$dest/install.sh"
			chmod +x -- "$dest/install.sh"
		elif [[ ${1-} == -C ]]; then
			dest=${2:?}
			if [[ ${3-} != pull || ${4-} != --ff-only ]]; then
				printf 'unexpected git update args\n' >&2
				exit 1
			fi
			printf 'pulled\n' >"$dest/pulled"
		else
			printf 'unexpected git args: %s\n' "$*" >&2
			exit 1
		fi
	EOF
	chmod +x -- "$git_stub"
}

harness_finish() {
	printf 'passes=%s failures=%s\n' "$passes" "$failures"
	if ((failures > 0)); then
		exit 1
	fi
}
