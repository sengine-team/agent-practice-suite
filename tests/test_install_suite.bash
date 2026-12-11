#!/usr/bin/env bash
# Behavioral tests for install-suite.sh. External tools are stubs or symlinks.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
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
cat >"$install_stub" <<'EOF'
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
cat >"$git_stub" <<'EOF'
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

case_name=list-default
reset_case
run_installer --list
assert_status 0
assert_out_has "profile: standalone"
assert_out_has "writing-docs"
assert_out_has "diagramming"
assert_out_lacks "ops"
assert_out_lacks "building"
assert_out_lacks "research"

case_name=list-minimal-matches-core
reset_case
run_installer --profile minimal --list
assert_status 0
minimal_out=$last_out
run_installer --profile core --list
assert_status 0
if [[ $minimal_out != "$last_out" ]]; then
	fail "minimal and core selections differ"
	printf 'minimal:\n%s\ncore:\n%s\n' "$minimal_out" "$last_out" >&2
else
	ok
fi
assert_out_has "builds"
assert_out_has "sprawl"
assert_out_lacks "docs"
assert_out_lacks "diagramming"

case_name=list-full
reset_case
run_installer --profile full --list
assert_status 0
assert_out_has "ops"
assert_out_has "quota-select"
assert_out_has "writing-docs"
assert_out_lacks "building"
assert_out_lacks "research"

case_name=practices-replace-profile
reset_case
run_installer --profile full --practices builds --list
assert_status 0
if [[ $last_out != $'profile: custom\nbuilds' ]]; then
	fail "explicit practices did not replace the profile"
	printf 'stdout:\n%s\n' "$last_out" >&2
else
	ok
fi

case_name=writing-docs-adds-docs
reset_case
run_installer --practices writing-docs --list
assert_status 0
if [[ $last_out != $'profile: custom\ndocs\nwriting-docs' ]]; then
	fail "writing-docs did not attach to docs"
	printf 'stdout:\n%s\n' "$last_out" >&2
else
	ok
fi

case_name=duplicate-practice
reset_case
run_installer --practices docs,docs --list
assert_status 0
docs_count=$(grep -c -x 'docs' <<<"$last_out" || true)
if [[ $docs_count -ne 1 ]]; then
	fail "docs listed $docs_count times"
else
	ok
fi

case_name=unknown-practice
reset_case
run_installer --practices nope --list
assert_status 2
assert_err_has "unknown practice"

case_name=reference-only
reset_case
run_installer --practices building --list
assert_status 2
assert_err_has "reference-only"

case_name=empty-practices
reset_case
run_installer --practices ',' --list
assert_status 2
assert_err_has "empty list entry"

case_name=lang-without-writing-code
reset_case
run_installer --practices builds --lang python --list
assert_status 2
assert_err_has "--lang requires"

case_name=mixed-host-modes
reset_case
run_installer --practices builds --host auto,codex --list
assert_status 2
assert_err_has "must be used alone"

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

case_name=sort-failure
reset_case
rm -f -- "$case_bin/sort"
printf '%s\n' '#!/usr/bin/bash' 'exit 1' >"$case_bin/sort"
chmod +x -- "$case_bin/sort"
run_installer --profile core --list
assert_status 1
assert_err_has "cannot sort selected practices"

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

case_name=not-a-git-checkout
reset_case
add_run_tools
mkdir -p -- "$case_xdg/agent-practices/repos/agent-practice-builds"
run_installer --practices builds --host none
assert_status 1
assert_err_has "not a git checkout"
assert_log_empty "$git_log"

case_name=host-all-missing
reset_case
add_run_tools
write_repo agent-practice-builds
run_installer --practices builds --host all --source-dir "$case_src"
assert_status 1
assert_err_has "missing:"
assert_log_empty "$install_log"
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

case_name=missing-uv
reset_case
add_run_tools 0
write_repo agent-practice-builds
run_installer --practices builds --host none --dry-run --source-dir "$case_src"
assert_status 1
assert_err_has "missing required tool: uv"
assert_log_empty "$install_log"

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
ops_line=${last_out%%run\ builds*}
if [[ $ops_line != *'run ops'* ]]; then
	fail "ops did not run before builds"
else
	ok
fi

printf 'passes=%s failures=%s\n' "$passes" "$failures"
if ((failures > 0)); then
	exit 1
fi
