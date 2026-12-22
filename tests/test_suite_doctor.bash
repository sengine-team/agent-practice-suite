#!/usr/bin/env bash
# Behavior tests for suite-doctor.sh with isolated stub hosts and checkouts.
set -euo pipefail

script_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
doctor=$script_root/suite-doctor.sh

passes=0
failures=0
current_case=
last_rc=0
last_stdout=
last_stderr=

record_pass() {
	passes=$((passes + 1))
}

record_fail() {
	printf 'FAIL [%s]: %s\n' "$current_case" "$*" >&2
	failures=$((failures + 1))
}

resolve_bin() {
	local cmd=$1 candidate resolved
	local -a hits=()
	if mapfile -t hits < <(type -a -p "$cmd" 2>/dev/null); then
		for candidate in "${hits[@]}"; do
			if [[ -L $candidate ]]; then
				resolved=$(readlink -f -- "$candidate")
			else
				resolved=$candidate
			fi
			if [[ $resolved == */mise ]]; then
				continue
			fi
			if [[ -x $resolved ]]; then
				printf '%s\n' "$resolved"
				return 0
			fi
		done
	fi
	printf 'missing test dependency: %s\n' "$cmd" >&2
	exit 1
}

check_rc() {
	local want=$1
	if ((last_rc != want)); then
		record_fail "exit $last_rc, want $want (stdout=$last_stdout | stderr=$last_stderr)"
		return 0
	fi
	record_pass
}

check_jq() {
	local expr=$1 label=$2
	if jq -e "$expr" >/dev/null 2>&1 <<<"$last_stdout"; then
		record_pass
	else
		record_fail "jq assertion failed ($label): $expr | out=$last_stdout"
	fi
}

check_contains() {
	local haystack=$1 needle=$2 label=$3
	if [[ $haystack == *"$needle"* ]]; then
		record_pass
	else
		record_fail "$label missing [$needle]"
	fi
}

declare -A tool_bins=()
for tool in bash jq git find sort xargs sha256sum readlink cat perl; do
	tool_bins[$tool]=$(resolve_bin "$tool")
done

sandbox_root=$(mktemp -d)
trap 'rm -rf -- "$sandbox_root"' EXIT

setup_case() {
	current_case=$1
	case_dir=$(mktemp -d "$sandbox_root/case.XXXXXX")
	bin_dir=$case_dir/bin
	home_dir=$case_dir/home
	xdg_dir=$case_dir/xdg
	src_dir=$case_dir/src
	err_file=$case_dir/stderr
	mkdir -p -- "$bin_dir" "$home_dir" "$xdg_dir/agent-practices" "$src_dir"
	local tool
	for tool in jq git find sort xargs sha256sum readlink cat perl; do
		ln -s -- "${tool_bins[$tool]}" "$bin_dir/$tool"
	done
}

write_host_stub() {
	local host=$1 payload_file=$2 validate_rc=${3:-0} validate_msg=${4:-}
	cat >"$bin_dir/$host" <<EOF
#!${tool_bins[bash]}
set -euo pipefail
if [[ \${1:-} == plugin && \${2:-} == list && \${3:-} == --json ]]; then
	"${tool_bins[cat]}" -- "$payload_file"
	exit 0
fi
if [[ \${1:-} == plugin && \${2:-} == validate && \${3:-} == --strict ]]; then
	if [[ -n "$validate_msg" ]]; then
		printf '%s\n' "$validate_msg" >&2
	fi
	exit $validate_rc
fi
printf 'unexpected %s args: %s\n' "$host" "\$*" >&2
exit 2
EOF
	chmod +x -- "$bin_dir/$host"
}

write_live_links_stub() {
	local rc=$1
	shift
	{
		printf '#!%s\n' "${tool_bins[bash]}"
		printf 'set -euo pipefail\n'
		printf 'printf "%%s\\n" "$*" >"%s/live-links.args"\n' "$case_dir"
		local line
		for line in "$@"; do
			printf 'printf "%%s\\n" %q\n' "$line"
		done
		printf 'exit %s\n' "$rc"
	} >"$bin_dir/check-live-links"
	chmod +x -- "$bin_dir/check-live-links"
}

write_clean_hosts() {
	local agy_bundle=$home_dir/.gemini/config/plugins/agent-practice-builds
	mkdir -p -- "$agy_bundle"
	printf '[{"id":"agent-practice-builds@local","scope":"user","enabled":true}]\n' >"$case_dir/claude.json"
	printf '{"installed":[{"pluginId":"agent-practice-builds@local","name":"agent-practice-builds"}]}\n' >"$case_dir/codex.json"
	printf '[{"name":"agent-practice-builds","repo_key":"builds-1111"}]\n' >"$case_dir/grok.json"
	printf '[{"name":"agent-practice-builds","path":"%s"}]\n' "$agy_bundle" >"$case_dir/agy.json"
	write_host_stub claude "$case_dir/claude.json"
	write_host_stub codex "$case_dir/codex.json"
	write_host_stub grok "$case_dir/grok.json"
	write_host_stub agy "$case_dir/agy.json" 0
}

make_git_repo() {
	local repo_dir=$1 content=$2
	mkdir -p -- "$repo_dir/plugin"
	printf '%s\n' "$content" >"$repo_dir/plugin/skill.md"
	(
		unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
		"${tool_bins[git]}" -C "$repo_dir" init -q
		"${tool_bins[git]}" -C "$repo_dir" config user.name "Test User"
		"${tool_bins[git]}" -C "$repo_dir" config user.email "test@example.invalid"
		"${tool_bins[git]}" -C "$repo_dir" add .
		"${tool_bins[git]}" -C "$repo_dir" commit -q -m "initial"
	)
}

git_head() {
	(
		unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
		"${tool_bins[git]}" -C "$1" rev-parse HEAD
	)
}

run_doctor() {
	set +e
	{
		last_stdout=$(
			env --ignore-environment \
				"PATH=$bin_dir" \
				"HOME=$home_dir" \
				"XDG_DATA_HOME=$xdg_dir" \
				LANG=C \
				LC_ALL=C \
				"${tool_bins[bash]}" "$doctor" "$@"
		)
		last_rc=$?
	} 2>"$err_file"
	set -e
	last_stderr=$("${tool_bins[cat]}" -- "$err_file")
}

# --- Case 1: Help and CLI argument validation ---
setup_case "cli-usage"
run_doctor --help
check_rc 0
check_contains "$last_stdout" "--host <csv|auto|all>" "help output"
check_contains "$last_stdout" "--json" "help output"

run_doctor --unknown-flag
check_rc 2
check_contains "$last_stderr" "unknown option" "stderr"

run_doctor --host bogus
check_rc 2
check_contains "$last_stderr" "unknown host" "stderr"

run_doctor --host ""
check_rc 2

run_doctor --host "claude,"
check_rc 2

run_doctor --host auto,claude
check_rc 2
check_contains "$last_stderr" "must be used alone" "stderr"

# --- Case 2: Clean healthy host across all four hosts ---
setup_case "healthy-all"
write_clean_hosts
make_git_repo "$src_dir/agent-practice-builds" "v1"
head_sha=$(git_head "$src_dir/agent-practice-builds")
staged_builds=$xdg_dir/agent-practices/agent-practice-builds/versions/$head_sha
mkdir -p -- "$staged_builds/plugin"
printf 'v1\n' >"$staged_builds/plugin/skill.md"
printf '%s\n' "$head_sha" >"$staged_builds/BUILD"
ln -s -- "versions/$head_sha" "$xdg_dir/agent-practices/agent-practice-builds/current"

# Also add a content-hashed staged repo matching its own tree digest.
sprawl_stage=$xdg_dir/agent-practices/agent-practice-sprawl/builds/temp
mkdir -p -- "$sprawl_stage/claude"
printf 'sprawl-v1\n' >"$sprawl_stage/claude/rule.md"
sprawl_sum=$(
	cd -- "$sprawl_stage"
	"${tool_bins[find]}" . -type f -print0 | LC_ALL=C "${tool_bins[sort]}" -z | "${tool_bins[xargs]}" -0 -r "${tool_bins[sha256sum]}" | "${tool_bins[sha256sum]}"
)
sprawl_hash=${sprawl_sum:0:16}
mv -- "$sprawl_stage" "$xdg_dir/agent-practices/agent-practice-sprawl/builds/$sprawl_hash"
ln -s -- "builds/$sprawl_hash" "$xdg_dir/agent-practices/agent-practice-sprawl/current"
make_git_repo "$src_dir/agent-practice-sprawl" "sprawl-src"

# A staged copy named by an installer's own formula is current when its files match.
make_git_repo "$src_dir/agent-practice-intake" "intake-v1"
printf '{"name":"intake"}\n' >"$src_dir/agent-practice-intake/marketplace.json"
intake_name=$(printf 'c%.0s' {1..64})
intake_stage=$xdg_dir/agent-practices/agent-practice-intake/versions/$intake_name
mkdir -p -- "$intake_stage/plugin"
printf 'intake-v1\n' >"$intake_stage/plugin/skill.md"
printf '{"name":"intake"}\n' >"$intake_stage/marketplace.json"
# A staged copy may carry the .git folder it was cloned with. It is not content.
mkdir -p -- "$intake_stage/.git"
printf 'ref: refs/heads/old\n' >"$intake_stage/.git/HEAD"
ln -s -- "versions/$intake_name" "$xdg_dir/agent-practices/agent-practice-intake/current"

run_doctor --host all --source-dir "$src_dir"
check_rc 0
check_contains "$last_stdout" "suite-doctor: OK (0 findings)" "healthy text output"

run_doctor --host all --source-dir "$src_dir" --json
check_rc 0
check_jq '.ok == true' "healthy ok"
check_jq '.summary.total_findings == 0' "healthy total"
check_jq '(.hosts_checked | length) == 4' "all 4 hosts checked"

# The same copy is stale once a file outside plugin/ differs from the checkout.
printf '{"name":"old"}\n' >"$intake_stage/marketplace.json"
run_doctor --host all --source-dir "$src_dir" --json
check_rc 1
check_jq '.summary.staged_hashes == 1' "changed file outside plugin detected"

# --- Case 3: Duplicate plugin entries in all four hosts ---
setup_case "duplicate-plugins"
agy_bundle=$home_dir/.gemini/config/plugins/agent-practice-builds
mkdir -p -- "$agy_bundle"
cat >"$case_dir/claude.json" <<'JSON'
[
  {"id":"agent-ops@market-a","scope":"user","enabled":true},
  {"id":"agent-ops@market-b","scope":"user","enabled":true}
]
JSON
cat >"$case_dir/codex.json" <<'JSON'
{
  "installed": [
    {"pluginId":"agent-ops@ops-1","name":"agent-ops"},
    {"pluginId":"agent-ops@ops-2","name":"agent-ops"}
  ]
}
JSON
cat >"$case_dir/grok.json" <<'JSON'
[
  {"name":"agent-ops","repo_key":"plugin-aaaa"},
  {"name":"agent-ops","repo_key":"plugin-bbbb"}
]
JSON
cat >"$case_dir/agy.json" <<JSON
[
  {"name":"agent-practice-builds","path":"$agy_bundle"},
  {"name":"agent-practice-builds","path":"$agy_bundle"}
]
JSON
write_host_stub claude "$case_dir/claude.json"
write_host_stub codex "$case_dir/codex.json"
write_host_stub grok "$case_dir/grok.json"
write_host_stub agy "$case_dir/agy.json" 0

run_doctor --host all --json
check_rc 1
check_jq '.ok == false' "dup ok false"
check_jq '.summary.duplicate_plugins == 4' "4 duplicate groups"
check_jq '[.findings[] | select(.check == "duplicate_plugins") | .host] | sort == ["agy","claude","codex","grok"]' "all 4 hosts flagged"
check_jq '[.findings[] | select(.remediation != "")] | length == 4' "remediation present"

# Verify --host grok scopes to grok only.
run_doctor --host grok --json
check_rc 1
check_jq '.hosts_checked == ["grok"]' "grok scoped"
check_jq '.summary.duplicate_plugins == 1' "only grok duplicate"
check_jq '.findings[0].remediation | contains("grok plugin uninstall")' "grok remediation"

# --- Case 4: Stale and mismatched staged hashes ---
setup_case "staged-hashes"
write_clean_hosts

# 4a: Stale commit SHA in versions/<old_sha> vs newer checkout HEAD in repos/<repo>.
repo_a=$xdg_dir/agent-practices/repos/agent-practice-alpha
make_git_repo "$repo_a" "v1"
old_sha=$(git_head "$repo_a")
printf 'v2\n' >"$repo_a/plugin/skill.md"
(
	unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
	"${tool_bins[git]}" -C "$repo_a" add .
	"${tool_bins[git]}" -C "$repo_a" commit -q -m "second"
)
staged_a=$xdg_dir/agent-practices/agent-practice-alpha/versions/$old_sha
mkdir -p -- "$staged_a/plugin"
printf 'v1\n' >"$staged_a/plugin/skill.md"
ln -s -- "versions/$old_sha" "$xdg_dir/agent-practices/agent-practice-alpha/current"

# 4b: Mismatched symlink target hash vs BUILD marker hash.
staged_b=$xdg_dir/agent-practices/agent-practice-beta/versions/1111111111111111
mkdir -p -- "$staged_b"
printf '2222222222222222\n' >"$staged_b/BUILD"
ln -s -- "versions/1111111111111111" "$xdg_dir/agent-practices/agent-practice-beta/current"

# 4c: Stale plugin content even with valid self-hash.
repo_c=$src_dir/agent-practice-gamma
make_git_repo "$repo_c" "fresh-plugin"
staged_c_tmp=$xdg_dir/agent-practices/agent-practice-gamma/builds/tmp
mkdir -p -- "$staged_c_tmp/plugin"
printf 'stale-plugin\n' >"$staged_c_tmp/plugin/skill.md"
c_sum=$(
	cd -- "$staged_c_tmp"
	"${tool_bins[find]}" . -type f -print0 | LC_ALL=C "${tool_bins[sort]}" -z | "${tool_bins[xargs]}" -0 -r "${tool_bins[sha256sum]}" | "${tool_bins[sha256sum]}"
)
c_hash=${c_sum:0:16}
mv -- "$staged_c_tmp" "$xdg_dir/agent-practices/agent-practice-gamma/builds/$c_hash"
ln -s -- "builds/$c_hash" "$xdg_dir/agent-practices/agent-practice-gamma/current"

# 4d: Missing .build-marker source directory.
staged_d=$xdg_dir/agent-practices/agent-practice-delta/versions/abcdef0123456789
mkdir -p -- "$staged_d"
printf 'hash=abcdef0123456789\nsource=%s/does-not-exist\n' "$src_dir" >"$staged_d/.build-marker"
ln -s -- "versions/abcdef0123456789" "$xdg_dir/agent-practices/agent-practice-delta/current"

run_doctor --host claude --source-dir "$src_dir" --json
check_rc 1
check_jq '.summary.staged_hashes == 4' "4 staged hash findings"
check_jq '[.findings[] | select(.check == "staged_hashes") | .message] | any(contains("Stale staged commit"))' "stale commit detected"
check_jq '[.findings[] | select(.check == "staged_hashes") | .message] | any(contains("Mismatched staged hash"))' "marker mismatch detected"
check_jq '[.findings[] | select(.check == "staged_hashes") | .message] | any(contains("Stale staged plugin content"))' "plugin diff detected"
check_jq '[.findings[] | select(.check == "staged_hashes") | .message] | any(contains("missing checkout"))' "missing source detected"

# --- Case 5: Broken symlinks in staged and host directories ---
setup_case "broken-symlinks"
write_clean_hosts
mkdir -p -- \
	"$xdg_dir/agent-practices/agent-practice-broken" \
	"$home_dir/.claude/skills" \
	"$home_dir/.agents/skills" \
	"$home_dir/.grok/hooks" \
	"$home_dir/.gemini/config/skills"
ln -s -- "/nonexistent/stage-target" "$xdg_dir/agent-practices/agent-practice-broken/current"
ln -s -- "/nonexistent/claude-skill" "$home_dir/.claude/skills/dead-claude"
ln -s -- "/nonexistent/codex-skill" "$home_dir/.agents/skills/dead-codex"
ln -s -- "/nonexistent/grok-hook" "$home_dir/.grok/hooks/dead-grok"
ln -s -- "/nonexistent/agy-skill" "$home_dir/.gemini/config/skills/dead-agy"

run_doctor --host all --json
check_rc 1
check_jq '.summary.broken_symlinks == 5' "5 broken symlinks across staged and 4 hosts"
check_jq '.summary.staged_hashes == 1' "broken current also flagged in staged_hashes"

# Scoped to claude: only staged + claude broken symlinks reported.
run_doctor --host claude --json
check_rc 1
check_jq '.summary.broken_symlinks == 2' "scoped broken symlinks count"

# --- Case 6: Antigravity strict validation failures and missing bundle ---
setup_case "agy-validate"
bad_bundle=$home_dir/.gemini/config/plugins/agent-practice-bad
missing_bundle=$home_dir/.gemini/config/plugins/agent-practice-gone
mkdir -p -- "$bad_bundle"
cat >"$case_dir/agy.json" <<JSON
[
  {"name":"agent-practice-bad","path":"$bad_bundle"},
  {"name":"agent-practice-gone","path":"$missing_bundle"}
]
JSON
write_host_stub agy "$case_dir/agy.json" 1 "⚠ hooks/hooks.json: never loaded"

run_doctor --host agy --json
check_rc 1
check_jq '.summary.agy_validate == 2' "2 agy validate findings"
check_jq '[.findings[] | select(.target == "'"$bad_bundle"'") | .message] | any(contains("hooks/hooks.json"))' "validate detail captured"
check_jq '[.findings[] | select(.target == "'"$missing_bundle"'") | .message] | any(contains("does not exist"))' "missing bundle detected"

# --- Case 7: --host auto vs --host all with missing CLIs ---
setup_case "missing-hosts"
printf '[]\n' >"$case_dir/claude.json"
printf '[]\n' >"$case_dir/grok.json"
write_host_stub claude "$case_dir/claude.json"
write_host_stub grok "$case_dir/grok.json"

run_doctor --host auto --json
check_rc 0
check_jq '.ok == true' "auto healthy with partial hosts"
check_jq '.hosts_checked == ["claude","grok"]' "auto checked present hosts"
check_jq '.hosts_skipped == ["codex","agy"]' "auto skipped missing hosts"

run_doctor --host all --json
check_rc 1
check_jq '.ok == false' "all fails when hosts missing"
check_jq '.summary.host_cli == 2' "2 missing host_cli findings"

run_doctor --host codex --json
check_rc 1
check_jq '.summary.host_cli == 1' "1 missing host_cli finding"

# --- Case 8: Codex multi-bundle plugins vs true stale/duplicate registrations ---
setup_case "codex-multi-bundle"
h1=$(printf '%064d' 1)
h2=$(printf '%064d' 2)
h3=$(printf '%064d' 3)
cat >"$case_dir/codex.json" <<JSON
{"installed":[
  {"pluginId":"agent-ops@agent-practice-ops-local-$h1","name":"agent-ops","marketplaceName":"agent-practice-ops-local-$h1","source":{"source":"local","path":"/tmp/ops/local-$h1/plugin"}},
  {"pluginId":"agent-ops@agent-practice-ops-local-skills-$h2","name":"agent-ops","marketplaceName":"agent-practice-ops-local-skills-$h2","source":{"source":"local","path":"/tmp/ops/skills-$h2/plugin"}},
  {"pluginId":"tool-x@tool-x-local","name":"tool-x"},
  {"pluginId":"tool-x@tool-x-local-skills","name":"tool-x"}
]}
JSON
write_host_stub codex "$case_dir/codex.json"

run_doctor --host codex --json
check_rc 0
check_jq '.ok == true' "intentional codex multi-bundles healthy"
check_jq '.summary.duplicate_plugins == 0' "no false positive codex duplicates"

sed -i '2a printf "Warning: remote catalog failed\\n" >\&2' "$bin_dir/codex"
run_doctor --host codex --json
check_rc 0
check_jq '.summary.duplicate_plugins == 0' "a warning on stderr does not hide a good registry"

cat >"$case_dir/codex.json" <<JSON
{"installed":[
  {"pluginId":"agent-ops@agent-practice-ops-local-$h1","name":"agent-ops","marketplaceName":"agent-practice-ops-local-$h1"},
  {"pluginId":"agent-ops@agent-practice-ops-local-$h2","name":"agent-ops","marketplaceName":"agent-practice-ops-local-$h2"},
  {"pluginId":"agent-ops@agent-practice-ops-local-skills-$h3","name":"agent-ops","marketplaceName":"agent-practice-ops-local-skills-$h3"},
  {"pluginId":"dup-same@m-local","name":"dup-same"},
  {"pluginId":"dup-same@m-local","name":"dup-same"},
  {"pluginId":"dup-market@market-a","name":"dup-market"},
  {"pluginId":"dup-market@market-b-skills","name":"dup-market"},
  {"pluginId":"dup-path@p-local","name":"dup-path","source":{"path":"/same/path"}},
  {"pluginId":"dup-path@p-local-skills","name":"dup-path","source":{"path":"/same/path"}}
]}
JSON
run_doctor --host codex --json
check_rc 1
check_jq '.summary.duplicate_plugins == 4' "4 true codex duplicate groups caught"

# --- Case 9: tree-hash.pl style .build-marker without commit= ---
setup_case "diagramming-tree-hash"
printf '[]\n' >"$case_dir/claude.json"
write_host_stub claude "$case_dir/claude.json"
diag_src=$src_dir/agent-practice-diagramming
make_git_repo "$diag_src" "diag-v1"
mkdir -p -- "$diag_src/.claude-plugin" "$diag_src/.agents/plugins"
printf '{"name":"agent-practice-diagramming"}\n' >"$diag_src/.claude-plugin/plugin.json"
printf '{"plugins":[]}\n' >"$diag_src/.agents/plugins/marketplace.json"
diag_tmp=$xdg_dir/agent-practices/agent-practice-diagramming/versions/tmp
mkdir -p -- "$diag_tmp"
cp -a -- "$diag_src/.claude-plugin" "$diag_src/.agents" "$diag_src/plugin" "$diag_tmp/"
diag_hash=$(
	"${tool_bins[perl]}" -MDigest::SHA -MFile::Find - "$diag_tmp" <<'PERL'
	chdir $ARGV[0] or die $!;
	my $t = Digest::SHA->new(256);
	find({no_chdir=>1, preprocess=>sub{sort @_}, wanted=>sub{
		my $p = $File::Find::name; return if $p eq ".";
		my @s = lstat $p or die $!; $t->add($p,"\0",$s[2],"\0");
		if (-l _) { $t->add(readlink($p),"\0"); }
		elsif (-f _) { open my $f,"<:raw",$p or die $!; $t->add(Digest::SHA->new(256)->addfile($f)->digest); close $f; }
	}}, ".");
	print $t->hexdigest, "\n";
PERL
)
diag_stage=$xdg_dir/agent-practices/agent-practice-diagramming/versions/$diag_hash
mv -- "$diag_tmp" "$diag_stage"
printf 'hash=%s\nsource=%s\n' "$diag_hash" "$diag_src" >"$diag_stage/.build-marker"
ln -s -- "versions/$diag_hash" "$xdg_dir/agent-practices/agent-practice-diagramming/current"

run_doctor --host claude --json
check_rc 0
check_jq '.ok == true' "tree-hash.pl .build-marker healthy"
check_jq '.summary.staged_hashes == 0' "0 staged findings on matching tree-hash"

# Stale checkout outside plugin/ must still be caught.
printf '{"name":"agent-practice-diagramming","v":2}\n' >"$diag_src/.claude-plugin/plugin.json"
run_doctor --host claude --json
check_rc 1
check_jq '.summary.staged_hashes == 1' "stale non-plugin checkout file caught"

# Restore checkout and tamper with staged tree; must also be caught.
printf '{"name":"agent-practice-diagramming"}\n' >"$diag_src/.claude-plugin/plugin.json"
printf '{"plugins":["tampered"]}\n' >"$diag_stage/.agents/plugins/marketplace.json"
run_doctor --host claude --json
check_rc 1
check_jq '.summary.staged_hashes == 1' "tampered staged tree caught"

# --- Case 10: Codex disabled leftovers beside enabled hook/skills bundles ---
setup_case "codex-disabled-leftover"
h1=$(printf '%064d' 1)
h2=$(printf '%064d' 2)
h3=$(printf '%064d' 3)
cat >"$case_dir/codex.json" <<JSON
{"installed":[
  {"pluginId":"agent-ops@agent-practice-ops-local-$h1","name":"agent-ops","marketplaceName":"agent-practice-ops-local-$h1","enabled":true,"source":{"path":"/tmp/ops/local-$h1/plugin"}},
  {"pluginId":"agent-ops@agent-practice-ops-local-$h2","name":"agent-ops","marketplaceName":"agent-practice-ops-local-$h2","enabled":false,"source":{"path":"/tmp/ops/local-$h2/plugin"}},
  {"pluginId":"agent-ops@agent-practice-ops-local-skills-$h3","name":"agent-ops","marketplaceName":"agent-practice-ops-local-skills-$h3","enabled":true,"source":{"path":"/tmp/ops/skills-$h3/plugin"}}
]}
JSON
write_host_stub codex "$case_dir/codex.json"
run_doctor --host codex --json
check_rc 0
check_jq '.ok == true' "disabled leftover ignored"
check_jq '.summary.duplicate_plugins == 0' "enabled=false leftover is not a duplicate"

cat >"$case_dir/codex.json" <<JSON
{"installed":[
  {"pluginId":"agent-ops@agent-practice-ops-local-$h1","name":"agent-ops","marketplaceName":"agent-practice-ops-local-$h1","enabled":true},
  {"pluginId":"agent-ops@agent-practice-ops-local-$h2","name":"agent-ops","marketplaceName":"agent-practice-ops-local-$h2","enabled":true}
]}
JSON
run_doctor --host codex --json
check_rc 1
check_jq '.summary.duplicate_plugins == 1' "two enabled=true same-role bundles still duplicate"

# --- Case 11: live-links observe check with fixture homes ---
setup_case "live-links-skip"
write_clean_hosts
run_doctor --host claude
check_rc 0
check_contains "$last_stdout" "live-links: skipped (check-live-links not on PATH)" "missing command skip"
check_contains "$last_stdout" "suite-doctor: OK (0 findings)" "skip stays healthy"
run_doctor --host claude --json
check_rc 0
check_jq '.ok == true' "skip json ok"
check_jq '.summary.total_findings == 0' "skip json findings"
check_jq '.live_links.status == "skipped"' "skip json status"

setup_case "live-links-ok"
write_clean_hosts
write_live_links_stub 0
run_doctor --host claude
check_rc 0
check_contains "$last_stdout" "live-links: OK" "clean live-links text"
check_contains "$last_stdout" "suite-doctor: OK (0 findings)" "clean live-links healthy"
live_links_args=$("${tool_bins[cat]}" -- "$case_dir/live-links.args")
check_contains "$live_links_args" "home $home_dir" "clean live-links argv"
run_doctor --host claude --json
check_rc 0
check_jq '.ok == true' "clean live-links json ok"
check_jq '.live_links.status == "ok"' "clean live-links json status"
check_jq '.live_links.exit == 0' "clean live-links json exit"

setup_case "live-links-observe"
write_clean_hosts
finding_line="$home_dir/.local/bin/demo -> $src_dir/demo (symlink)"
write_live_links_stub 1 "$finding_line"
run_doctor --host claude
check_rc 0
check_contains "$last_stdout" "live-links: observe" "observe header"
check_contains "$last_stdout" "$finding_line" "observe output unchanged"
check_contains "$last_stdout" "suite-doctor: OK (0 findings)" "observe does not fail doctor"
run_doctor --host claude --json
check_rc 0
check_jq '.ok == true' "observe json ok"
check_jq '.summary.total_findings == 0' "observe json findings"
check_jq '.live_links.status == "observe"' "observe json status"
check_jq '.live_links.exit == 1' "observe json exit"
check_contains "$last_stdout" "$finding_line" "observe json output"

setup_case "live-links-with-finding"
write_clean_hosts
printf '[{"id":"agent-ops@market-a","scope":"user","enabled":true},{"id":"agent-ops@market-b","scope":"user","enabled":true}]\n' >"$case_dir/claude.json"
write_host_stub claude "$case_dir/claude.json"
write_live_links_stub 1 "$home_dir/.local/bin/demo -> $src_dir/demo (symlink)"
run_doctor --host claude --json
check_rc 1
check_jq '.ok == false' "other finding still fails"
check_jq '.summary.duplicate_plugins == 1' "duplicate still counted"
check_jq '.live_links.status == "observe"' "observe beside other finding"

setup_case "live-links-error"
write_clean_hosts
write_live_links_stub 2 "check-live-links: not a directory: $home_dir"
run_doctor --host claude
check_rc 0
check_contains "$last_stdout" "live-links: skipped (check-live-links exited 2)" "usage error skip"
check_contains "$last_stdout" "suite-doctor: OK (0 findings)" "usage error stays healthy"

setup_case "live-links-fixture-home"
write_clean_hosts
make_git_repo "$src_dir/live-src" "live"
mkdir -p -- "$home_dir/.local/bin"
ln -s -- "$src_dir/live-src/plugin/skill.md" "$home_dir/.local/bin/live-skill"
cat >"$bin_dir/check-live-links" <<EOF
#!${tool_bins[bash]}
set -euo pipefail
[[ \${1:-} == home && -n \${2:-} ]] || exit 2
link=\$2/.local/bin/live-skill
[[ -L \$link ]] || exit 0
printf '%s -> %s (symlink)\n' "\$link" "\$(readlink -f -- "\$link")"
exit 1
EOF
chmod +x -- "$bin_dir/check-live-links"
run_doctor --host claude
check_rc 0
check_contains "$last_stdout" "live-links: observe" "fixture home observe"
check_contains "$last_stdout" "$home_dir/.local/bin/live-skill ->" "fixture home finding"
check_contains "$last_stdout" "suite-doctor: OK (0 findings)" "fixture home stays healthy"

printf 'passes=%s failures=%s\n' "$passes" "$failures"
if ((failures > 0)); then
	exit 1
fi
