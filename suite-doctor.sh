#!/usr/bin/env bash
# Check Agent Practices host health across Claude, Codex, Grok, and Antigravity.
set -euo pipefail

if ((BASH_VERSINFO[0] < 5 || (BASH_VERSINFO[0] == 5 && BASH_VERSINFO[1] < 2))); then
	printf 'suite-doctor.sh: need Bash 5.2 or newer\n' >&2
	exit 1
fi

unset CDPATH

die() {
	local code=$1
	shift
	printf 'suite-doctor.sh: %s\n' "$*" >&2
	exit "$code"
}

usage() {
	cat <<'EOF'
Usage: ./suite-doctor.sh [options]

Check Agent Practices host registries, staged hashes, symlinks, live
runtime links, and Antigravity plugin bundles across claude, codex, grok,
and agy.

Options:
  --host <csv|auto|all>
                 Hosts to check. Default: auto (every host found on PATH).
                 Pass a comma-separated list of claude, codex, grok, agy,
                 or repeat --host.
  --source-dir DIR
                 Directory containing agent-practice-* git checkouts to compare
                 against $XDG_DATA_HOME/agent-practices/<repo>/current.
  --json         Emit a machine-readable JSON report to stdout.
  -h, --help     Show this help.

Live-links findings are observe-only and do not change the exit status.
Exit status: 0 healthy (0 findings), 1 findings or runtime error, 2 usage error.
EOF
}

add_finding() {
	local check=$1 host=$2 target=$3 message=$4 remediation=$5
	local entry
	entry=$(jq -cn \
		--arg check "$check" \
		--arg host "$host" \
		--arg target "$target" \
		--arg message "$message" \
		--arg remediation "$remediation" \
		'{
			check: $check,
			severity: "error",
			host: (if $host == "" then null else $host end),
			target: $target,
			message: $message,
			remediation: $remediation
		}')
	findings_json+=("$entry")
	finding_counts[$check]=$((${finding_counts[$check]:-0} + 1))
	total_findings=$((total_findings + 1))
}

parse_host_csv() {
	local raw=$1
	local -a parts=()
	local part token
	if [[ -z $raw || $raw == *, ]]; then
		die 2 "--host contains an empty entry"
	fi
	IFS=',' read -r -a parts <<<"$raw"
	for part in "${parts[@]}"; do
		token=${part#"${part%%[![:space:]]*}"}
		token=${token%"${token##*[![:space:]]}"}
		if [[ -z $token ]]; then
			die 2 "--host contains an empty entry"
		fi
		requested_tokens+=("$token")
	done
}

resolve_hosts() {
	local token host
	local -A picked=()
	local mode=
	if ((${#requested_tokens[@]} == 0)); then
		requested_tokens=(auto)
	fi
	for token in "${requested_tokens[@]}"; do
		case $token in
		auto | all)
			if [[ -n $mode && $mode != "$token" ]] || ((${#picked[@]} > 0)); then
				die 2 "--host auto and all must be used alone"
			fi
			mode=$token
			;;
		claude | codex | grok | agy)
			if [[ -n $mode ]]; then
				die 2 "--host auto and all must be used alone"
			fi
			picked[$token]=1
			;;
		*)
			die 2 "unknown host: $token"
			;;
		esac
	done
	if [[ $mode == auto ]]; then
		for host in claude codex grok agy; do
			if command -v "$host" >/dev/null 2>&1; then
				active_hosts+=("$host")
			else
				skipped_hosts+=("$host")
			fi
		done
		return 0
	fi
	if [[ $mode == all ]]; then
		for host in claude codex grok agy; do
			picked[$host]=1
		done
	fi
	for host in claude codex grok agy; do
		if [[ ! -v 'picked[$host]' ]]; then
			continue
		fi
		if command -v "$host" >/dev/null 2>&1; then
			active_hosts+=("$host")
		else
			add_finding "host_cli" "$host" "$host" \
				"Requested host CLI '$host' is not on PATH." \
				"Install the $host CLI on PATH or narrow --host."
		fi
	done
}

resolve_paths() {
	if [[ -z ${HOME:-} ]]; then
		die 1 "HOME is unset"
	fi
	local xdg=${XDG_DATA_HOME:-}
	if [[ -z $xdg ]]; then
		xdg=$HOME/.local/share
	elif [[ $xdg != /* ]]; then
		xdg=$(pwd)/$xdg
	fi
	data_root=$xdg/agent-practices
	if [[ -n $source_dir ]]; then
		if [[ ! -d $source_dir ]]; then
			die 1 "source dir is not a directory: $source_dir"
		fi
		source_dir=$(CDPATH='' cd -P -- "$source_dir" && pwd -P) ||
			die 1 "cannot resolve source dir: $source_dir"
	fi
}

duplicate_remediation() {
	local host=$1 name=$2
	case $host in
	grok)
		printf 'Run: grok plugin uninstall --confirm --keep-data %q (repeat until removed), then reinstall with ./install.sh --host grok.' "$name"
		;;
	claude)
		printf 'Remove stale registrations with claude plugin uninstall --scope user --keep-data <id> and clean stale marketplaces, then reinstall with ./install.sh --host claude.'
		;;
	codex)
		printf 'Remove stale registrations with codex plugin remove <pluginId> and clean stale marketplaces, then reinstall with ./install.sh --host codex.'
		;;
	agy)
		printf 'Run: agy plugin uninstall %q, then reinstall with ./install.sh --host agy.' "$name"
		;;
	esac
}

duplicate_jq_filter() {
	local host=$1
	case $host in
	claude)
		cat <<'JQ'
[ .[] | {
	key: ((.name // ((.id // "") | split("@")[0])) + " [" + (.scope // "user") + "]"),
	name: (.name // ((.id // "") | split("@")[0])),
	entry: (.id // .name // "<unknown>")
} ]
| group_by(.key) | map(select(length > 1))
| map({name: .[0].name, count: length, entries: (map(.entry) | sort | join(", "))})
JQ
		;;
	codex)
		cat <<'JQ'
(if type == "object" then (.installed // []) else . end)
| [ .[] | select(.enabled != false) |
	((if (.marketplaceName // "") != "" then .marketplaceName
	  elif ((.pluginId // "") | contains("@")) then ((.pluginId // "") | split("@")[1:] | join("@"))
	  else "" end) | sub("-[0-9a-fA-F]{7,64}$"; "")) as $norm
	| (if ($norm | endswith("-skills")) then {base: ($norm | sub("-skills$"; "")), role: "skills"}
	   elif ($norm | endswith("-hooks")) then {base: ($norm | sub("-hooks$"; "")), role: "hooks"}
	   else {base: $norm, role: "base"} end) as $bundle
	| {
		name: (.name // ((.pluginId // "") | split("@")[0])),
		entry: (.pluginId // .name // "<unknown>"),
		base: $bundle.base,
		role: $bundle.role,
		path: (.source | if type == "object" then (.path // "") else "" end)
	}
]
| group_by(.name)
| map(select(
	length > 1 and (
		(all(.[]; .base != "")
			and ((map(.base) | unique | length) == 1)
			and ((map(.role) | unique | length) == length)
			and (if all(.[]; .path != "") then (map(.path) | unique | length) == length else true end))
		| not
	)
))
| map({name: .[0].name, count: length, entries: (map(.entry) | sort | join(", "))})
JQ
		;;
	grok)
		cat <<'JQ'
[ .[] | {
	name: (.name // "<unknown>"),
	entry: (.repo_key // .path // .name // "<unknown>")
} ]
| group_by(.name) | map(select(length > 1))
| map({name: .[0].name, count: length, entries: (map(.entry) | sort | join(", "))})
JQ
		;;
	agy)
		cat <<'JQ'
[ .[] | {
	name: (.name // "<unknown>"),
	entry: (.path // .source // .name // "<unknown>")
} ]
| group_by(.name) | map(select(length > 1))
| map({name: .[0].name, count: length, entries: (map(.entry) | sort | join(", "))})
JQ
		;;
	esac
}

check_host_duplicates() {
	local host=$1
	local raw status filter dup_lines line name count entries hint
	set +e
	raw=$("$host" plugin list --json 2>&1)
	status=$?
	set -e
	if ((status != 0)) || ! jq -e . >/dev/null 2>&1 <<<"$raw"; then
		add_finding "duplicate_plugins" "$host" "$host" \
			"Failed to read plugin registry via '$host plugin list --json' (exit $status)." \
			"Run '$host plugin list --json' directly to inspect and repair the $host registry."
		return 0
	fi
	if [[ $host == agy ]]; then
		agy_plugins_json=$raw
	fi
	filter=$(duplicate_jq_filter "$host")
	dup_lines=$(jq -r "$filter | .[] | [.name, (.count | tostring), .entries] | @tsv" <<<"$raw")
	if [[ -z $dup_lines ]]; then
		return 0
	fi
	while IFS=$'\t' read -r name count entries; do
		hint=$(duplicate_remediation "$host" "$name")
		add_finding "duplicate_plugins" "$host" "$name" \
			"Duplicate plugin '$name' registered $count times in $host ($entries)." \
			"$hint"
	done <<<"$dup_lines"
}

check_all_duplicates() {
	local host
	for host in "${active_hosts[@]}"; do
		check_host_duplicates "$host"
	done
}

git_clean() {
	(
		unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
		git "$@"
	)
}

tree_sha256() {
	local dir=$1
	local digest_line digest
	digest_line=$(
		cd -- "$dir" || exit 1
		find . -type f \
			! -path './.git/*' \
			! -path '*/__pycache__/*' \
			! -name '*.pyc' \
			! -name '.build-marker' \
			! -name 'BUILD' \
			! -name 'COMMIT' \
			! -name '.commit' \
			! -name '.staged-hash' \
			-print0 |
			LC_ALL=C sort -z |
			xargs -0 -r sha256sum |
			sha256sum
	)
	read -r digest _ <<<"$digest_line"
	printf '%s\n' "$digest"
}

# Installers name a staged copy with their own hash formula. When every staged
# file equals the checkout's file, the copy is current whatever its name is.
staged_files_match_checkout() {
	local current=$1 checkout=$2
	local sums
	sums=$(
		cd -- "$current" || exit 1
		find . -type f \
			! -path '*/__pycache__/*' \
			! -name '*.pyc' \
			! -name '.build-marker' \
			! -name 'BUILD' \
			! -name 'COMMIT' \
			! -name '.commit' \
			! -name '.staged-hash' \
			-print0 |
			xargs -0 -r sha256sum
	) || return 1
	if [[ -z $sums ]]; then
		return 1
	fi
	(cd -- "$checkout" && sha256sum --check --status <<<"$sums") 2>/dev/null
}

perl_tree_hash_matches() {
	local current=$1 checkout=$2 expected=$3
	if ! command -v perl >/dev/null 2>&1; then
		return 1
	fi
	perl -MCwd -MDigest::SHA -MFile::Find -e '
use strict; use warnings;
my ($cur, $chk, $want) = @ARGV;
$want = lc($want);
exit 1 if length($want) < 7;
my %skip = map { $_ => 1 } (".", "..", ".build-marker", "BUILD", "COMMIT", ".commit", ".staged-hash");
opendir my $dh, $cur or exit 1;
my @roots = grep { !$skip{$_} } readdir $dh;
closedir $dh;
exit 1 unless @roots;
my %allow = map { $_ => 1 } @roots;
for my $r (@roots) { exit 1 unless lstat "$chk/$r"; }
sub hash_tree {
	my ($dir) = @_;
	my $orig = Cwd::getcwd();
	my $sha = Digest::SHA->new(256);
	chdir $dir or exit 1;
	find({
		no_chdir => 1,
		preprocess => sub { sort($File::Find::dir eq "." ? grep { $allow{$_} } @_ : @_) },
		wanted => sub {
			my $p = $File::Find::name;
			return if $p eq ".";
			my @st = lstat $p or exit 1;
			$sha->add($p, "\0", $st[2], "\0");
			if (-l _) { my $t = readlink $p; exit 1 unless defined $t; $sha->add($t, "\0"); }
			elsif (-f _) { open my $f, "<:raw", $p or exit 1; $sha->add(Digest::SHA->new(256)->addfile($f)->digest); close $f or exit 1; }
			elsif (!-d _) { exit 1; }
		},
	}, ".");
	chdir $orig or exit 1;
	return lc($sha->hexdigest);
}
my ($c, $k) = (hash_tree($cur), hash_tree($chk));
exit(($c eq $k && index($c, $want) == 0) ? 0 : 1);
' -- "$current" "$checkout" "$expected" 2>/dev/null
}

hash_matches() {
	local staged=$1 expected=$2
	if [[ -z $staged || -z $expected ]]; then
		return 1
	fi
	local s=${staged,,} e=${expected,,}
	if [[ $s == "$e" ]]; then
		return 0
	fi
	if ((${#s} >= 7)) && [[ $e == "$s"* ]]; then
		return 0
	fi
	if ((${#e} >= 7)) && [[ $s == "$e"* ]]; then
		return 0
	fi
	return 1
}

read_first_hex_file() {
	local path=$1 line=
	if [[ ! -f $path ]]; then
		return 0
	fi
	if IFS= read -r line <"$path"; then
		line=${line#"${line%%[![:space:]]*}"}
		line=${line%"${line##*[![:space:]]}"}
		if [[ $line =~ ^[0-9a-fA-F]{7,64}$ ]]; then
			printf '%s\n' "${line,,}"
		fi
	fi
}

read_staged_metadata() {
	local current=$1
	local resolved base line
	staged_link_hash=
	staged_marker_hash=
	staged_marker_commit=
	staged_marker_source=
	if [[ -L $current ]]; then
		if resolved=$(readlink -f -- "$current" 2>/dev/null); then
			base=${resolved##*/}
			if [[ $base =~ ^[0-9a-fA-F]{7,64}$ ]]; then
				staged_link_hash=${base,,}
			fi
		fi
	fi
	if [[ -f $current/.build-marker ]]; then
		while IFS= read -r line || [[ -n $line ]]; do
			case $line in
			hash=*) staged_marker_hash=${line#hash=} ;;
			commit=*) staged_marker_commit=${line#commit=} ;;
			source=*) staged_marker_source=${line#source=} ;;
			esac
		done <"$current/.build-marker"
		staged_marker_hash=${staged_marker_hash,,}
		staged_marker_commit=${staged_marker_commit,,}
	fi
	if [[ -z $staged_marker_hash ]]; then
		staged_marker_hash=$(read_first_hex_file "$current/BUILD")
	fi
	if [[ -z $staged_marker_hash ]]; then
		staged_marker_hash=$(read_first_hex_file "$current/.staged-hash")
	fi
	if [[ -z $staged_marker_commit ]]; then
		staged_marker_commit=$(read_first_hex_file "$current/COMMIT")
	fi
	if [[ -z $staged_marker_commit ]]; then
		staged_marker_commit=$(read_first_hex_file "$current/.commit")
	fi
}

locate_checkout() {
	local repo=$1
	resolved_checkout=
	if [[ -n $source_dir && -d $source_dir/$repo ]]; then
		resolved_checkout=$source_dir/$repo
		return 0
	fi
	if [[ -n $staged_marker_source ]]; then
		if [[ -d $staged_marker_source ]]; then
			resolved_checkout=$staged_marker_source
			return 0
		fi
		add_finding "staged_hashes" "" "$data_root/$repo/current" \
			"Staged build marker for $repo points to missing checkout: $staged_marker_source." \
			"Restore $staged_marker_source or re-stage $repo from an active checkout with ./install.sh."
		return 1
	fi
	if [[ -d $data_root/repos/$repo ]]; then
		resolved_checkout=$data_root/repos/$repo
	fi
}

compare_staged_with_checkout() {
	local repo=$1 current=$2 checkout=$3
	local staged_hash head="" tree="" plugin_tree="" staged_commit=""
	local current_plugin_sum checkout_plugin_sum
	local remediation="Re-stage $repo from its checkout: (cd $checkout && ./install.sh)"
	staged_hash=${staged_marker_hash:-$staged_link_hash}
	if command -v git >/dev/null 2>&1 && git_clean -C "$checkout" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
		head=$(git_clean -C "$checkout" rev-parse HEAD 2>/dev/null) || head=
		tree=$(git_clean -C "$checkout" rev-parse 'HEAD^{tree}' 2>/dev/null) || tree=
		if [[ -d $checkout/plugin ]]; then
			plugin_tree=$(git_clean -C "$checkout" rev-parse 'HEAD:plugin' 2>/dev/null) || plugin_tree=
		fi
	fi
	staged_commit=$staged_marker_commit
	if [[ -z $staged_commit && ${#staged_hash} -eq 40 && -n $head ]]; then
		if [[ $(git_clean -C "$checkout" cat-file -t "$staged_hash" 2>/dev/null) == commit ]]; then
			staged_commit=$staged_hash
		fi
	fi
	if [[ -n $staged_commit && -n $head ]] && ! hash_matches "$staged_commit" "$head"; then
		add_finding "staged_hashes" "" "$current" \
			"Stale staged commit for $repo: staged '$staged_commit' != checkout HEAD '$head' ($checkout)." \
			"$remediation"
		return 0
	fi
	if [[ -d $current/plugin && -d $checkout/plugin ]]; then
		current_plugin_sum=$(tree_sha256 "$current/plugin")
		checkout_plugin_sum=$(tree_sha256 "$checkout/plugin")
		if [[ $current_plugin_sum != "$checkout_plugin_sum" ]]; then
			add_finding "staged_hashes" "" "$current" \
				"Stale staged plugin content for $repo: $current/plugin differs from $checkout/plugin." \
				"$remediation"
			return 0
		fi
	fi
	if [[ -z $staged_hash ]]; then
		return 0
	fi
	if hash_matches "$staged_hash" "$head" ||
		hash_matches "$staged_hash" "$tree" ||
		hash_matches "$staged_hash" "$plugin_tree" ||
		hash_matches "$staged_hash" "$(tree_sha256 "$current")" ||
		hash_matches "$staged_hash" "$(tree_sha256 "$checkout")" ||
		perl_tree_hash_matches "$current" "$checkout" "$staged_hash" ||
		staged_files_match_checkout "$current" "$checkout"; then
		return 0
	fi
	add_finding "staged_hashes" "" "$current" \
		"Mismatched or stale staged hash for $repo: staged '$staged_hash' does not match checkout HEAD '${head:-none}' or tree content." \
		"$remediation"
}

check_one_staged_repo() {
	local repo_dir=$1
	local repo=${repo_dir##*/}
	local current=$repo_dir/current
	if [[ ! -e $current && ! -L $current ]]; then
		return 0
	fi
	if [[ -L $current && ! -e $current ]]; then
		add_finding "staged_hashes" "" "$current" \
			"Staged current symlink for $repo is broken (target missing)." \
			"Re-stage $repo by running ./install.sh from its checkout or rerun ./install-suite.sh."
		return 0
	fi
	read_staged_metadata "$current"
	if [[ -n $staged_link_hash && -n $staged_marker_hash ]] &&
		! hash_matches "$staged_link_hash" "$staged_marker_hash"; then
		add_finding "staged_hashes" "" "$current" \
			"Mismatched staged hash for $repo: symlink target '$staged_link_hash' != marker '$staged_marker_hash'." \
			"Re-stage $repo by running ./install.sh from its checkout."
		return 0
	fi
	if ! locate_checkout "$repo"; then
		return 0
	fi
	if [[ -n $resolved_checkout ]]; then
		compare_staged_with_checkout "$repo" "$current" "$resolved_checkout"
	fi
}

check_staged_hashes() {
	if [[ ! -d $data_root ]]; then
		return 0
	fi
	local -a repo_dirs=()
	local dir name
	while IFS= read -r -d '' dir; do
		repo_dirs+=("$dir")
	done < <(find -P "$data_root" -mindepth 1 -maxdepth 1 -type d -print0 | LC_ALL=C sort -z)
	for dir in "${repo_dirs[@]}"; do
		name=${dir##*/}
		case $name in
		repos | host-providers | .*) continue ;;
		esac
		check_one_staged_repo "$dir"
	done
}

scan_broken_symlinks_in_dir() {
	local host=$1 root=$2
	local link target
	if [[ -L $root && ! -e $root ]]; then
		if ! target=$(readlink -- "$root" 2>/dev/null); then
			target='<unreadable>'
		fi
		add_finding "broken_symlinks" "$host" "$root" \
			"Broken symlink: $root -> $target." \
			"Remove the broken symlink (rm -- $root) or reinstall the owning practice."
		return 0
	fi
	if [[ ! -d $root ]]; then
		return 0
	fi
	while IFS= read -r -d '' link; do
		if [[ ! -e $link ]]; then
			if ! target=$(readlink -- "$link" 2>/dev/null); then
				target='<unreadable>'
			fi
			add_finding "broken_symlinks" "$host" "$link" \
				"Broken symlink: $link -> $target." \
				"Remove the broken symlink (rm -- $link) or reinstall the owning practice."
		fi
	done < <(find -P "$root" -type l -print0 | LC_ALL=C sort -z)
}

check_broken_symlinks() {
	local host dir
	local -a dirs=()
	scan_broken_symlinks_in_dir "" "$data_root"
	for host in "${active_hosts[@]}"; do
		case $host in
		claude)
			dirs=("$HOME/.claude/plugins" "$HOME/.claude/skills" "$HOME/.claude/hooks")
			;;
		codex)
			dirs=("$HOME/.codex/plugins" "$HOME/.codex/skills" "$HOME/.codex/agents" "$HOME/.agents/plugins" "$HOME/.agents/skills")
			;;
		grok)
			dirs=("$HOME/.grok/installed-plugins" "$HOME/.grok/hooks" "$HOME/.grok/managed-skills")
			;;
		agy)
			dirs=("$HOME/.gemini/config/plugins" "$HOME/.gemini/config/skills" "$HOME/.gemini/skills")
			;;
		esac
		for dir in "${dirs[@]}"; do
			scan_broken_symlinks_in_dir "$host" "$dir"
		done
	done
}

summarize_agy_error() {
	local output=$1
	local line first=""
	while IFS= read -r line; do
		line=${line#"${line%%[![:space:]]*}"}
		line=${line%"${line##*[![:space:]]}"}
		if [[ -z $line ]]; then
			continue
		fi
		if [[ -z $first ]]; then
			first=$line
		fi
		case $line in
		Error:* | error:* | ⚠* | *warning* | *error*)
			printf '%s\n' "$line"
			return 0
			;;
		esac
	done <<<"$output"
	printf '%s\n' "${first:-validation failed}"
}

check_live_links() {
	live_links_status=skipped
	live_links_exit=
	live_links_output=
	if ! command -v check-live-links >/dev/null 2>&1; then
		return 0
	fi
	set +e
	live_links_output=$(check-live-links home "$HOME" 2>&1)
	live_links_exit=$?
	set -e
	if ((live_links_exit == 0)); then
		live_links_status=ok
	elif ((live_links_exit == 1)); then
		live_links_status=observe
	else
		live_links_status=skipped
	fi
}

check_agy_bundles() {
	local found_agy=0 host
	for host in "${active_hosts[@]}"; do
		if [[ $host == agy ]]; then
			found_agy=1
		fi
	done
	if ((found_agy == 0)) || [[ -z $agy_plugins_json ]]; then
		return 0
	fi
	local bundles name path output status detail
	bundles=$(jq -r '
		[ .[] | {name: (.name // "<unknown>"), path: (.path // "")} ]
		| unique_by(if .path != "" then .path else .name end)
		| sort_by(.name, .path)
		| .[] | [.name, .path] | @tsv
	' <<<"$agy_plugins_json")
	if [[ -z $bundles ]]; then
		return 0
	fi
	while IFS=$'\t' read -r name path; do
		if [[ -z $path ]]; then
			path=$HOME/.gemini/config/plugins/$name
		fi
		if [[ ! -e $path ]]; then
			add_finding "agy_validate" "agy" "$path" \
				"Installed Antigravity bundle '$name' does not exist at $path." \
				"Reinstall '$name' for agy or remove it with: agy plugin uninstall $name"
			continue
		fi
		set +e
		output=$(agy plugin validate --strict "$path" 2>&1)
		status=$?
		set -e
		if ((status != 0)); then
			detail=$(summarize_agy_error "$output")
			add_finding "agy_validate" "agy" "$path" \
				"Antigravity bundle '$name' failed strict validation: $detail" \
				"Run 'agy plugin validate --strict $path', fix the reported issues in its source repo, and reinstall for agy."
		fi
	done <<<"$bundles"
}

json_string_array() {
	if (($# == 0)); then
		printf '[]\n'
		return 0
	fi
	printf '%s\n' "$@" | jq -R . | jq -s .
}

emit_json_report() {
	local checked_json skipped_json findings_array ok_flag
	checked_json=$(json_string_array "${active_hosts[@]}")
	skipped_json=$(json_string_array "${skipped_hosts[@]}")
	if ((${#findings_json[@]} == 0)); then
		findings_array='[]'
	else
		findings_array=$(printf '%s\n' "${findings_json[@]}" | jq -s .)
	fi
	if ((total_findings == 0)); then
		ok_flag=true
	else
		ok_flag=false
	fi
	local live_exit_json=null
	if [[ -n $live_links_exit ]]; then
		live_exit_json=$live_links_exit
	fi
	jq -n \
		--argjson ok "$ok_flag" \
		--argjson hosts_checked "$checked_json" \
		--argjson hosts_skipped "$skipped_json" \
		--argjson total "$total_findings" \
		--argjson dup "${finding_counts[duplicate_plugins]}" \
		--argjson staged "${finding_counts[staged_hashes]}" \
		--argjson links "${finding_counts[broken_symlinks]}" \
		--argjson agy "${finding_counts[agy_validate]}" \
		--argjson cli "${finding_counts[host_cli]}" \
		--argjson findings "$findings_array" \
		--arg live_status "$live_links_status" \
		--argjson live_exit "$live_exit_json" \
		--arg live_output "$live_links_output" \
		'{
			ok: $ok,
			hosts_checked: $hosts_checked,
			hosts_skipped: $hosts_skipped,
			summary: {
				total_findings: $total,
				duplicate_plugins: $dup,
				staged_hashes: $staged,
				broken_symlinks: $links,
				agy_validate: $agy,
				host_cli: $cli
			},
			live_links: {
				status: $live_status,
				exit: $live_exit,
				output: $live_output
			},
			findings: $findings
		}'
}

emit_text_report() {
	local checked_label="none" skipped_label="" entry check host target message remediation
	if ((${#active_hosts[@]} > 0)); then
		checked_label=$(
			IFS=','
			printf '%s' "${active_hosts[*]}"
		)
	fi
	printf 'hosts checked: %s\n' "$checked_label"
	if ((${#skipped_hosts[@]} > 0)); then
		skipped_label=$(
			IFS=','
			printf '%s' "${skipped_hosts[*]}"
		)
		printf 'hosts skipped (not on PATH): %s\n' "$skipped_label"
	fi
	case $live_links_status in
	ok) printf 'live-links: OK\n' ;;
	observe)
		printf 'live-links: observe\n'
		[[ -z $live_links_output ]] || printf '%s\n' "$live_links_output"
		;;
	*)
		if [[ -z $live_links_exit ]]; then
			printf 'live-links: skipped (check-live-links not on PATH)\n'
		else
			printf 'live-links: skipped (check-live-links exited %s)\n' "$live_links_exit"
			[[ -z $live_links_output ]] || printf '%s\n' "$live_links_output"
		fi
		;;
	esac
	for entry in "${findings_json[@]}"; do
		IFS=$'\t' read -r check host target message remediation < <(
			jq -r '[.check, (.host // "staged"), .target, .message, .remediation] | @tsv' <<<"$entry"
		)
		printf '[FAIL] %s (%s) %s: %s\n' "$check" "$host" "$target" "$message"
		printf '  remediation: %s\n' "$remediation"
	done
	if ((total_findings == 0)); then
		printf 'suite-doctor: OK (0 findings)\n'
	else
		printf 'suite-doctor: FAIL (%s findings: duplicate_plugins=%s staged_hashes=%s broken_symlinks=%s agy_validate=%s host_cli=%s)\n' \
			"$total_findings" \
			"${finding_counts[duplicate_plugins]}" \
			"${finding_counts[staged_hashes]}" \
			"${finding_counts[broken_symlinks]}" \
			"${finding_counts[agy_validate]}" \
			"${finding_counts[host_cli]}"
	fi
}

json_mode=0
source_dir=
data_root=
agy_plugins_json=
staged_link_hash=
staged_marker_hash=
staged_marker_commit=
staged_marker_source=
resolved_checkout=
live_links_status=skipped
live_links_exit=
live_links_output=
total_findings=0
requested_tokens=()
active_hosts=()
skipped_hosts=()
findings_json=()
declare -A finding_counts=(
	[duplicate_plugins]=0
	[staged_hashes]=0
	[broken_symlinks]=0
	[agy_validate]=0
	[host_cli]=0
)

while (($#)); do
	case $1 in
	-h | --help)
		usage
		exit 0
		;;
	--json)
		json_mode=1
		shift
		;;
	--host)
		[[ $# -ge 2 ]] || die 2 "--host needs a value"
		parse_host_csv "$2"
		shift 2
		;;
	--host=*)
		parse_host_csv "${1#--host=}"
		shift
		;;
	--source-dir)
		[[ $# -ge 2 ]] || die 2 "--source-dir needs a value"
		[[ -z $source_dir ]] || die 2 "--source-dir given twice"
		source_dir=$2
		shift 2
		;;
	--source-dir=*)
		[[ -z $source_dir ]] || die 2 "--source-dir given twice"
		source_dir=${1#--source-dir=}
		shift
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

if ! command -v jq >/dev/null 2>&1; then
	die 1 "missing required tool: jq"
fi

resolve_paths
resolve_hosts
check_all_duplicates
check_staged_hashes
check_broken_symlinks
check_agy_bundles
check_live_links

if ((json_mode)); then
	emit_json_report
else
	emit_text_report
fi

if ((total_findings > 0)); then
	exit 1
fi
exit 0
