#!/usr/bin/env bash
# Profile, practice, language, and host selection.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=tests/harness.bash
source "$root/tests/harness.bash"
harness_setup "$root"

case_name=list-default
reset_case
run_installer --list
assert_status 0
assert_out_has "profile: standalone"
assert_out_has "writing-docs"
assert_out_has "diagramming"
assert_out_lacks "ops"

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
installer=$case_tmp/install-suite.sh
cp -- "$root/install-suite.sh" "$installer"
jq '.practices.samples = {"repo": "agent-practice-samples", "reference_only": true}' \
	"$root/suite-manifest.json" >"$case_tmp/suite-manifest.json"
run_installer --practices samples --list
assert_status 2
assert_err_has "reference-only"
installer=$root/install-suite.sh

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

case_name=sort-failure
reset_case
rm -f -- "$case_bin/sort"
printf '%s\n' '#!/bin/sh' 'exit 1' >"$case_bin/sort"
chmod +x -- "$case_bin/sort"
run_installer --profile core --list
assert_status 1
assert_err_has "cannot sort selected practices"

case_name=numeric-order
reset_case
installer=$case_tmp/install-suite.sh
cp -- "$root/install-suite.sh" "$installer"
jq '.practices.ops.order = "08" | .practices.builds.order = 90000 | .practices.sprawl.order = 100000' \
	"$root/suite-manifest.json" >"$case_tmp/suite-manifest.json"
run_installer --practices sprawl,builds,ops --list
assert_status 0
if [[ $last_out == $'profile: custom\nops\nbuilds\nsprawl' ]]; then
	ok
else
	fail "practices did not follow numeric manifest order"
fi

harness_finish
