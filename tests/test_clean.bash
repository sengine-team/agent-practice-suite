#!/usr/bin/env bash
set -euo pipefail
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d "${TMPDIR:-/tmp}/suite-clean.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
cp -- "$root/justfile" "$work/justfile"
printf 'tracked\n' >"$work/README.md"
mkdir -p -- "$work/__pycache__" "$work/.pytest_cache" "$work/.venv" "$work/.worktrees"
printf 'pyc\n' >"$work/__pycache__/mod.pyc"
printf 'cache\n' >"$work/.pytest_cache/README.md"
printf 'venv\n' >"$work/.venv/keep"
printf 'tree\n' >"$work/.worktrees/keep"
git -C "$work" init -q
git -C "$work" add README.md justfile
test -d "$work/.git"
for _ in 1 2; do
	just --justfile "$work/justfile" --working-directory "$work" clean
	test ! -e "$work/__pycache__" && test ! -e "$work/.pytest_cache"
	test -f "$work/README.md" && test -f "$work/justfile"
	test -f "$work/.venv/keep" && test -f "$work/.worktrees/keep"
done
printf 'passes=6 failures=0\n'
