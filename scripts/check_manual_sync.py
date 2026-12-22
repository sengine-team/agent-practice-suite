"""Compare practice manuals and suite-manifest.json with sibling checkouts.

The checker reads suite-manifest.json, each practice page under docs/tools, and
the sibling repository named by that practice. It reports skills, commands, and
install.sh host flags that one side has and the other does not. Output lines
are sorted and contain no timestamps.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from scripts.manual_sync.compare import check_sync
from scripts.manual_sync.model import CheckError, default_repos_root
from scripts.manual_sync.render import sync_manual


def main(argv: list[str] | None = None) -> int:
    """Run the checker or fragment generator from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--suite-root", type=Path, default=None)
    _ = parser.add_argument("--repos-root", type=Path, default=None)
    _ = parser.add_argument("--sync", action="store_true", help="sync generated HTML fragments")
    args = parser.parse_args(argv)
    suite_arg: object = args.suite_root
    suite_root = suite_arg.resolve() if isinstance(suite_arg, Path) else Path(__file__).resolve().parents[1]
    repos_arg: object = args.repos_root
    repos_root = repos_arg if isinstance(repos_arg, Path) else default_repos_root(suite_root)
    try:
        if bool(args.sync):
            for path in sync_manual(suite_root, repos_root):
                _ = sys.stdout.write(f"updated {path.relative_to(suite_root).as_posix()}\n")
        findings = check_sync(suite_root, repos_root)
    except (CheckError, OSError, UnicodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not findings:
        return 0
    _ = sys.stdout.write("".join(f"{item.line}\n" for item in findings))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
