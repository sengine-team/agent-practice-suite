#!/usr/bin/env bash
# Install selected Agent Practices checkouts and run each repo's ./install.sh.
set -euo pipefail

if ((BASH_VERSINFO[0] < 5 || (BASH_VERSINFO[0] == 5 && BASH_VERSINFO[1] < 2))); then
	printf 'install-suite.sh: need Bash 5.2 or newer\n' >&2
	exit 1
fi

# cd would otherwise search CDPATH and print the chosen directory.
unset CDPATH

die() {
	local status=$1
	shift
	printf 'install-suite.sh: %s\n' "$*" >&2
	exit "$status"
}

usage() {
	local line
	while IFS= read -r line || [[ -n $line ]]; do
		printf '%s\n' "$line"
	done <<'EOF'
Usage: ./install-suite.sh [options]

Clone or update selected sengine-team/agent-practice-* checkouts and run each
repository's ./install.sh.

Options:
  --profile core|standalone|full|minimal
                 Profile to install. standalone is the default.
                 minimal is an alias of core.
                 core: builds, architecture, intake, writing-code, sprawl
                 standalone: core plus docs, writing-docs, diagramming,
                 shared-knowledge
                 full: standalone plus ops and quota-select
                 Building and Research are reference-only and are never installed.
  --practices LIST
                 Comma-separated practice ids. Replaces --profile.
                 Repeat the flag to add more ids.
  --host auto|all|claude|codex|grok|agy|none|LIST
                 Hosts to pass through. auto is the default.
                 Repeat the flag or pass a comma-separated list.
                 auto installs each host found on PATH.
                 all requires claude, codex, grok, and agy.
                 none skips host registration.
  --lang LIST    Passed to writing-code as --lang. Requires writing-code.
  --source-dir DIR
                 Reuse agent-practice-* checkouts already in DIR.
                 Other selected repos are cloned under
                 $XDG_DATA_HOME/agent-practices/repos/.
  --dry-run      Print the planned git and install commands. Change nothing.
  --list         Print the selected practices and exit.
  --uninstall    Pass --uninstall to each ./install.sh.
                 A missing checkout is an error. Nothing is cloned.
  --verify       Run suite-doctor.sh after install and require exit 0.
  -h, --help     Show this help.

Exit status: 0 success, 1 runtime or prerequisite failure, 2 usage error.
Ops is installed first when it is selected, so later Codex hook installers
can trust their hooks.
EOF
}

trim() {
	local value=$1
	value=${value#"${value%%[![:space:]]*}"}
	value=${value%"${value##*[![:space:]]}"}
	printf '%s\n' "$value"
}

append_csv() {
	local -n dest=$1
	local raw=$2
	local part trimmed
	local -a bits=()
	IFS=',' read -r -a bits <<<"$raw"
	if ((${#bits[@]} == 0)); then
		die 2 "empty list"
	fi
	for part in "${bits[@]}"; do
		trimmed=$(trim "$part")
		if [[ -z $trimmed ]]; then
			die 2 "empty list entry"
		fi
		dest+=("$trimmed")
	done
}

json_field() {
	local id=$1 field=$2 fallback=$3
	jq -r --arg id "$id" --arg field "$field" --arg fallback "$fallback" \
		'.practices[$id] as $practice
		| if ($practice | has($field)) then $practice[$field] else $fallback end' \
		"$manifest"
}

require_manifest() {
	if [[ ! -f $manifest ]]; then
		die 1 "manifest not found: $manifest"
	fi
	if ! command -v jq >/dev/null 2>&1; then
		die 1 "missing required tool: jq"
	fi
}

resolve_profile_name() {
	local name=$1
	local canonical
	canonical=$(jq -r --arg name "$name" '
		if .profiles[$name] then $name
		elif .aliases[$name] then .aliases[$name]
		else "" end
	' "$manifest")
	if [[ -z $canonical ]]; then
		die 2 "unknown profile: $name"
	fi
	if ! jq -e --arg name "$canonical" '.profiles[$name] != null' "$manifest" >/dev/null; then
		die 1 "profile alias $name points at unknown profile $canonical"
	fi
	printf '%s\n' "$canonical"
}

load_profile_members() {
	local name=$1
	local members_text
	members_text=$(jq -er --arg name "$name" '.profiles[$name][]' "$manifest") ||
		die 1 "profile $name is empty or unreadable"
	mapfile -t profile_members <<<"$members_text"
}

collect_practice() {
	local id=$1 kind
	if [[ -v 'seen[$id]' ]]; then
		return 0
	fi
	seen[$id]=1
	if ! jq -e --arg id "$id" '.practices[$id] != null' "$manifest" >/dev/null; then
		die 2 "unknown practice: $id"
	fi
	if [[ $(json_field "$id" reference_only false) == true ]]; then
		die 2 "$id is reference-only and is not installed"
	fi
	kind=$(json_field "$id" kind repo)
	if [[ $kind == docs-flag ]]; then
		with_writing_docs=1
		docs_flag=$(json_field "$id" flag --with-writing-docs)
		docs_flag_target=$(json_field "$id" attaches_to docs)
		return 0
	fi
	if [[ $kind != repo ]]; then
		die 1 "practice $id has unsupported kind $kind"
	fi
	selected_ids+=("$id")
}

attach_docs_target() {
	if ((with_writing_docs == 0)) || [[ -v 'seen[$docs_flag_target]' ]]; then
		return 0
	fi
	if ! jq -e --arg id "$docs_flag_target" '.practices[$id] != null' "$manifest" >/dev/null; then
		die 1 "writing-docs attaches to unknown practice $docs_flag_target"
	fi
	selected_ids+=("$docs_flag_target")
	seen[$docs_flag_target]=1
}

sort_selected() {
	local -a keyed=() sorted_raw=()
	local id order sorted_text line
	for id in "${selected_ids[@]}"; do
		order=$(json_field "$id" order 1000)
		if [[ ! $order =~ ^[0-9]+$ ]]; then
			die 1 "practice $id has a non-numeric order"
		fi
		keyed+=("$order $id")
	done
	sorted_text=$(printf '%s\n' "${keyed[@]}" | LC_ALL=C sort -k1,1n -k2,2) ||
		die 1 "cannot sort selected practices"
	if [[ -n $sorted_text ]]; then
		mapfile -t sorted_raw <<<"$sorted_text"
	fi
	if ((${#sorted_raw[@]} != ${#selected_ids[@]})); then
		die 1 "practice sort returned ${#sorted_raw[@]} names, want ${#selected_ids[@]}"
	fi
	for line in "${sorted_raw[@]}"; do
		if [[ $line != *' '* ]]; then
			die 1 "practice sort returned an unreadable line"
		fi
		sorted+=("${line#* }")
	done
}

select_practices() {
	local -a raw=()
	local id canonical
	local -A seen=()
	sorted=()
	selected_ids=()
	with_writing_docs=0
	docs_flag=--with-writing-docs
	docs_flag_target=docs
	if ((${#practice_parts[@]} > 0)); then
		active_profile=custom
		raw=("${practice_parts[@]}")
	else
		if [[ -z $profile ]]; then
			profile=$(jq -r '.default_profile' "$manifest")
		fi
		if [[ ! $profile =~ ^[a-z][a-z0-9-]*$ ]]; then
			die 2 "unknown profile: $profile"
		fi
		canonical=$(resolve_profile_name "$profile")
		active_profile=$canonical
		load_profile_members "$canonical"
		raw=("${profile_members[@]}")
	fi
	for id in "${raw[@]}"; do
		if [[ ! $id =~ ^[a-z0-9]+(-[a-z0-9]+)*$ ]]; then
			die 2 "unknown practice: $id"
		fi
		collect_practice "$id"
	done
	attach_docs_target
	if ((${#selected_ids[@]} == 0)); then
		die 2 "no practices selected"
	fi
	sort_selected
}

print_selection() {
	local id
	printf 'profile: %s\n' "$active_profile"
	for id in "${sorted[@]}"; do
		printf '%s\n' "$id"
		if [[ $id == "$docs_flag_target" && $with_writing_docs -eq 1 ]]; then
			printf '%s\n' writing-docs
		fi
	done
}

normalize_hosts() {
	local part
	local -a cleaned=()
	local -A seen=()
	local special=0 named=0
	if ((${#host_parts[@]} == 0)); then
		host_arg=auto
		return
	fi
	for part in "${host_parts[@]}"; do
		case $part in
		auto | all | none | claude | codex | grok | agy) ;;
		*) die 2 "unknown host: $part" ;;
		esac
		if [[ -v 'seen[$part]' ]]; then
			continue
		fi
		seen[$part]=1
		cleaned+=("$part")
	done
	for part in "${cleaned[@]}"; do
		case $part in
		auto | all | none) special=$((special + 1)) ;;
		*) named=$((named + 1)) ;;
		esac
	done
	if ((special > 1 || (special == 1 && named > 0))); then
		die 2 "--host auto, all, and none must be used alone"
	fi
	if ((special == 1)); then
		host_arg=${cleaned[0]}
		return
	fi
	host_arg=$(
		IFS=','
		printf '%s' "${cleaned[*]}"
	)
}

preflight_tools() {
	local tools_text tool
	tools_text=$(jq -er '.required_tools[]' "$manifest") ||
		die 1 "manifest required_tools is empty or unreadable"
	while IFS= read -r tool; do
		if [[ -z $tool ]]; then
			die 1 "manifest required_tools contains an empty name"
		fi
		if ! command -v "$tool" >/dev/null 2>&1; then
			die 1 "missing required tool: $tool"
		fi
	done <<<"$tools_text"
}

preflight_renderer() {
	local id renderer=false
	need_renderer=0
	for id in "${sorted[@]}"; do
		renderer=$(json_field "$id" renderer false)
		if [[ $renderer == true ]]; then
			need_renderer=1
		fi
	done
	if ((need_renderer == 0)); then
		return
	fi
	if command -v java >/dev/null 2>&1 && command -v dot >/dev/null 2>&1; then
		return
	fi
	if command -v mise >/dev/null 2>&1; then
		return
	fi
	die 1 "diagramming needs java and dot on PATH, or mise"
}

preflight_hosts() {
	local host missing=()
	local -a required=()
	local found=0
	case $host_arg in
	none) return ;;
	auto)
		for host in claude codex grok agy; do
			if command -v "$host" >/dev/null 2>&1; then
				found=1
			else
				printf 'install-suite.sh: host %s is not on PATH; --host auto skips it\n' "$host" >&2
			fi
		done
		if ((found == 0)); then
			printf 'install-suite.sh: no agent host is on PATH; CLI installers still run\n' >&2
		fi
		;;
	all)
		for host in claude codex grok agy; do
			if ! command -v "$host" >/dev/null 2>&1; then
				missing+=("$host")
			fi
		done
		if ((${#missing[@]} > 0)); then
			die 1 "--host all needs claude, codex, grok, and agy on PATH; missing: ${missing[*]}"
		fi
		;;
	*)
		IFS=',' read -r -a required <<<"$host_arg"
		for host in "${required[@]}"; do
			if ! command -v "$host" >/dev/null 2>&1; then
				missing+=("$host")
			fi
		done
		if ((${#missing[@]} > 0)); then
			die 1 "requested host is not on PATH: ${missing[*]}"
		fi
		;;
	esac
}

require_dirs() {
	local data_home
	if [[ -z ${HOME:-} ]]; then
		die 1 "HOME is unset"
	fi
	local work_root
	data_home=${XDG_DATA_HOME:-}
	if [[ -z $data_home ]]; then
		data_home=$HOME/.local/share
	fi
	work_root=$(pwd) || die 1 "cannot read working directory"
	if [[ $data_home != /* ]]; then
		data_home=$work_root/$data_home
	fi
	data_root=$data_home/agent-practices
	repos_dir=$data_root/repos
	if [[ -n $source_dir ]]; then
		if [[ ! -d $source_dir ]]; then
			die 1 "source dir is not a directory: $source_dir"
		fi
		source_dir=$(CDPATH='' cd -- "$source_dir" >/dev/null && pwd) ||
			die 1 "cannot enter source dir: $source_dir"
	fi
}

resolve_checkout() {
	local repo=$1
	local candidate managed
	resolved_action=
	resolved_path=
	if [[ -n $source_dir ]]; then
		candidate=$source_dir/$repo
		if [[ -d $candidate ]]; then
			resolved_action=reuse
			resolved_path=$candidate
			return 0
		fi
	fi
	managed=$repos_dir/$repo
	if [[ -e $managed/.git ]]; then
		resolved_action=update
		resolved_path=$managed
		return 0
	fi
	if [[ -e $managed ]]; then
		die 1 "$managed exists and is not a git checkout"
	fi
	if ((uninstall)); then
		die 1 "checkout missing for uninstall: $repo"
	fi
	resolved_action=clone
	resolved_path=$managed
}

print_would_run() {
	local arg
	printf 'would-run'
	for arg in "$@"; do
		printf ' %q' "$arg"
	done
	printf '\n'
}

build_install_args() {
	local id=$1
	local accepts
	install_args=(--host "$host_arg")
	if ((dry_run)); then
		install_args+=(--dry-run)
	fi
	if ((uninstall)); then
		install_args+=(--uninstall)
	fi
	if [[ $id == "$docs_flag_target" && $with_writing_docs -eq 1 ]]; then
		install_args+=("$docs_flag")
	fi
	accepts=$(json_field "$id" accepts_lang false)
	if [[ $accepts == true && -n $lang ]]; then
		install_args+=(--lang "$lang")
	fi
}

run_install() {
	local checkout=$1
	shift
	# This function is used in an || list, which disables errexit for the
	# whole function and for a subshell it starts. Check each command.
	(
		cd -- "$checkout" >/dev/null || exit $?
		./install.sh "$@" || exit $?
	)
}

run_git() {
	# Drop inherited repository pointers so clone and pull use the checkout path.
	(
		unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
		export GIT_TERMINAL_PROMPT=0
		git "$@" || exit $?
	)
}

acquire_lock() {
	mkdir -p -- "$data_root" || die 1 "cannot create $data_root"
	lock_path=$data_root/suite.lock
	exec 9>"$lock_path" || die 1 "cannot open $lock_path"
	flock -w 30 9 || die 1 "could not lock $lock_path"
}

ensure_checkout() {
	local repo=$1
	local url
	case $resolved_action in
	reuse) ;;
	clone)
		mkdir -p -- "$repos_dir" || die 1 "cannot create $repos_dir"
		url=$clone_base/$repo.git
		printf 'clone %s\n' "$url"
		run_git clone -- "$url" "$resolved_path" ||
			die 1 "git clone failed for $repo"
		;;
	update)
		printf 'update %s\n' "$resolved_path"
		run_git -C "$resolved_path" pull --ff-only ||
			die 1 "git pull failed for $repo"
		;;
	*) die 1 "internal error: unknown checkout action $resolved_action" ;;
	esac
	if [[ ! -x $resolved_path/install.sh ]]; then
		die 1 "missing executable install.sh in $resolved_path"
	fi
}

install_one() {
	local id=$1
	local repo status
	repo=$(json_field "$id" repo "")
	if [[ -z $repo ]]; then
		die 1 "practice $id has no repo"
	fi
	resolve_checkout "$repo"
	build_install_args "$id"
	if ((dry_run)); then
		printf 'plan %s %s\n' "$resolved_action" "$resolved_path"
		if [[ $resolved_action == reuse && ! -x $resolved_path/install.sh ]]; then
			die 1 "missing executable install.sh in $resolved_path"
		fi
		print_would_run "$resolved_path/install.sh" "${install_args[@]}"
		return 0
	fi
	ensure_checkout "$repo"
	printf 'run %s\n' "$id"
	status=0
	run_install "$resolved_path" "${install_args[@]}" || status=$?
	if ((status != 0)); then
		printf 'failed %s\n' "$id"
		die 1 "$id install.sh exited $status"
	fi
	printf 'ok %s\n' "$id"
}

build_doctor_args() {
	doctor_args=()
	if [[ $host_arg != none ]]; then
		doctor_args+=(--host "$host_arg")
	fi
	if [[ -n $source_dir ]]; then
		doctor_args+=(--source-dir "$source_dir")
	fi
}

run_verify() {
	local status=0
	if [[ ! -x $doctor ]]; then
		die 1 "missing executable suite-doctor.sh: $doctor"
	fi
	build_doctor_args
	if ((dry_run)); then
		print_would_run "$doctor" "${doctor_args[@]}"
		return 0
	fi
	printf 'verify %s\n' "$doctor"
	"$BASH" "$doctor" "${doctor_args[@]}" || status=$?
	if ((status != 0)); then
		printf 'failed verify\n'
		die 1 "suite-doctor.sh exited $status"
	fi
	printf 'ok verify\n'
}

print_next_steps() {
	local id adoption
	for id in "${sorted[@]}"; do
		adoption=$(json_field "$id" adoption "")
		if [[ -n $adoption ]]; then
			printf 'next %s: %s\n' "$id" "$adoption"
		fi
	done
	if ((with_writing_docs)); then
		adoption=$(json_field writing-docs adoption "")
		if [[ -n $adoption ]]; then
			printf 'next writing-docs: %s\n' "$adoption"
		fi
	fi
}

source=${BASH_SOURCE[0]}
case $source in
*/*) script_dir=${source%/*} ;;
*) script_dir=. ;;
esac
script_dir=$(CDPATH='' cd -- "$script_dir" >/dev/null && pwd) ||
	die 1 "cannot resolve script directory"
manifest=$script_dir/suite-manifest.json
doctor=$script_dir/suite-doctor.sh

dry_run=0
uninstall=0
verify=0
list_only=0
profile=
lang=
source_dir=
host_arg=auto
active_profile=
clone_base=
data_root=
repos_dir=
lock_path=
docs_flag=--with-writing-docs
docs_flag_target=docs
with_writing_docs=0
need_renderer=0
resolved_action=
resolved_path=
host_parts=()
practice_parts=()
profile_members=()
selected_ids=()
sorted=()
install_args=()
doctor_args=()

while (($#)); do
	case $1 in
	-h | --help)
		usage
		exit 0
		;;
	--dry-run)
		dry_run=1
		shift
		;;
	--uninstall)
		uninstall=1
		shift
		;;
	--verify)
		verify=1
		shift
		;;
	--list)
		list_only=1
		shift
		;;
	--profile)
		[[ $# -ge 2 ]] || die 2 "--profile needs a value"
		[[ -z $profile ]] || die 2 "--profile given twice"
		profile=$2
		shift 2
		;;
	--practices)
		[[ $# -ge 2 ]] || die 2 "--practices needs a value"
		append_csv practice_parts "$2"
		shift 2
		;;
	--host)
		[[ $# -ge 2 ]] || die 2 "--host needs a value"
		append_csv host_parts "$2"
		shift 2
		;;
	--lang)
		[[ $# -ge 2 ]] || die 2 "--lang needs a value"
		[[ -z $lang ]] || die 2 "--lang given twice"
		lang=$2
		shift 2
		;;
	--source-dir)
		[[ $# -ge 2 ]] || die 2 "--source-dir needs a value"
		[[ -z $source_dir ]] || die 2 "--source-dir given twice"
		source_dir=$2
		shift 2
		;;
	--)
		shift
		if (($#)); then
			die 2 "unexpected argument: $1"
		fi
		;;
	-*)
		die 2 "unknown option: $1"
		;;
	*)
		die 2 "unexpected argument: $1"
		;;
	esac
done

if [[ -n $lang && ! $lang =~ ^[a-z0-9]+([,+_-][a-z0-9]+)*$ ]]; then
	die 2 "unknown --lang value: $lang"
fi
if [[ -n $profile && ! $profile =~ ^[a-z][a-z0-9-]*$ ]]; then
	die 2 "unknown profile: $profile"
fi
if ((verify && uninstall)); then
	die 2 "--verify cannot be used with --uninstall"
fi

require_manifest
clone_base=$(jq -r '.clone_base' "$manifest")
if [[ -z $clone_base || $clone_base == null ]]; then
	die 1 "manifest clone_base is missing"
fi
select_practices
normalize_hosts

lang_needed=0
if [[ -n $lang ]]; then
	for id in "${sorted[@]}"; do
		if [[ $(json_field "$id" accepts_lang false) == true ]]; then
			lang_needed=1
		fi
	done
	if ((lang_needed == 0)); then
		die 2 "--lang requires a selected practice that accepts it"
	fi
fi

if ((list_only)); then
	print_selection
	exit 0
fi

require_dirs
preflight_tools
if ((uninstall == 0)); then
	preflight_renderer
fi
preflight_hosts

if ((dry_run)); then
	for id in "${sorted[@]}"; do
		install_one "$id"
	done
	if ((verify)); then
		run_verify
	fi
	if ((uninstall == 0)); then
		print_next_steps
	fi
	exit 0
fi

acquire_lock
for id in "${sorted[@]}"; do
	install_one "$id"
done
if ((uninstall)); then
	printf 'summary: %s uninstalled\n' "${#sorted[@]}"
else
	if ((verify)); then
		run_verify
	fi
	printf 'summary: %s installed\n' "${#sorted[@]}"
	print_next_steps
fi
