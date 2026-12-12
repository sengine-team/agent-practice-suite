#!/usr/bin/env bash
# Run each installer behavior file. A file can also be run on its own.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd -- "$root"

files=(
	tests/test_usage.bash
	tests/test_selection.bash
	tests/test_preflight.bash
	tests/test_dry_run.bash
	tests/test_checkout.bash
	tests/test_uninstall.bash
	tests/test_verify.bash
)

status=0
passes=0
failures=0
for file in "${files[@]}"; do
	if output=$(bash "$file"); then
		file_status=0
	else
		file_status=$?
	fi
	printf '%s\n' "$output"
	if ((file_status != 0)); then
		status=1
	fi
	summary=${output##*$'\n'}
	if [[ $summary =~ ^passes=([0-9]+)\ failures=([0-9]+)$ ]]; then
		passes=$((passes + BASH_REMATCH[1]))
		failures=$((failures + BASH_REMATCH[2]))
	else
		printf 'runner: %s did not report a pass count\n' "$file" >&2
		status=1
	fi
done
printf 'passes=%s failures=%s\n' "$passes" "$failures"
exit "$status"
