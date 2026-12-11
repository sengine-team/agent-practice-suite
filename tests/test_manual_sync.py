"""Fixture tests for the manual-to-repo inventory sync checker."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from types import ModuleType

SUITE = Path(__file__).resolve().parents[1]
SCRIPT = SUITE / "scripts" / "check_manual_sync.py"


def load_checker() -> ModuleType:
    """Load the checker module from its script path."""
    spec = importlib.util.spec_from_file_location("check_manual_sync", SCRIPT)
    if spec is None or spec.loader is None:
        message = f"cannot load {SCRIPT}"
        raise AssertionError(message)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECKER = load_checker()


def write_page(
    path: Path, *, skills: list[str], commands: list[str], flags: list[str]
) -> None:
    """Write one practice page with the sections the checker reads."""
    skill_rows = "\n".join(
        f"<dt><code>{name}</code></dt><dd>Use it.</dd>" for name in skills
    )
    command_rows = "\n".join(
        f"<dt><code>{name}</code></dt><dd>Run it.</dd>" for name in commands
    )
    flag_codes = " ".join(f"<code>{flag}</code>" for flag in flags)
    path.write_text(
        "\n".join(
            [
                "<h2>Install Demo</h2>",
                f"<p>{flag_codes}</p>",
                "<h2>What ships</h2>",
                "<h3>Skills you can ask your agent to use</h3>",
                f"<dl>{skill_rows}</dl>",
                "<h3>Command reference</h3>",
                f"<dl>{command_rows}</dl>",
                "<h3>Tools an agent can call over MCP</h3>",
                "<dl><dt><code>not-a-command</code></dt></dl>",
            ],
        ),
        encoding="utf-8",
    )


class ManualSyncTests(unittest.TestCase):
    """The checker reports drift and stays quiet when inventories match."""

    _tmp: tempfile.TemporaryDirectory[str]
    root: Path
    suite: Path
    repos: Path

    @override
    def __init__(self, methodName: str = "runTest") -> None:
        super().__init__(methodName)
        self._prepare()

    @override
    def setUp(self) -> None:
        self._prepare()

    def _prepare(self) -> None:
        if hasattr(self, "_tmp"):
            self._tmp.cleanup()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.suite = self.root / "suite"
        self.repos = self.root / "repos"
        self.suite.mkdir()
        self.repos.mkdir()

    @override
    def tearDown(self) -> None:
        self._tmp.cleanup()

    def manifest(
        self, practices: dict[str, object], hosts: list[str] | None = None
    ) -> None:
        document = {
            "version": 1,
            "hosts": ["claude", "codex"] if hosts is None else hosts,
            "practices": practices,
        }
        (self.suite / "suite-manifest.json").write_text(
            json.dumps(document),
            encoding="utf-8",
        )

    def practice_repo(self, name: str) -> Path:
        repo = self.repos / name
        repo.mkdir(parents=True, exist_ok=True)
        return repo

    def test_matching_inventories_report_nothing(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "skills" / "alpha").mkdir(parents=True)
        (repo / "skills" / "alpha" / "SKILL.md").write_text(
            "# Alpha\n", encoding="utf-8"
        )
        (repo / ".agents" / "skills" / "verify-app").mkdir(parents=True)
        (repo / ".agents" / "skills" / "verify-app" / "SKILL.md").write_text(
            "# Local\n",
            encoding="utf-8",
        )
        hidden = repo / ".worktrees" / "other" / "skills" / "secret"
        hidden.mkdir(parents=True)
        (hidden / "SKILL.md").write_text("# Secret\n", encoding="utf-8")
        (repo / "install.sh").write_text(
            "# Usage: ./install.sh [--host auto|all|claude|codex|none|<csv>] [--cli-only]\n"
            "# --cli-only is --host none.\n",
            encoding="utf-8",
        )
        source = repo / "src"
        source.mkdir()
        (source / "cli.py").write_text(
            "import argparse\n"
            "import rules_cli as rules\n"
            "\n"
            "def build_parser() -> None:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('init')\n"
            "    rules.add_arguments(sub.add_parser('rules'))\n"
            "    for name in ('ack', 'done'):\n"
            "        sub.add_parser(name)\n",
            encoding="utf-8",
        )
        (source / "rules_cli.py").write_text(
            "def add_arguments(parser: object) -> None:\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('generate')\n",
            encoding="utf-8",
        )
        (source / "typer_app.py").write_text(
            "import typer\n"
            "\n"
            "app = typer.Typer()\n"
            "\n"
            "@app.command()\n"
            "def run_job() -> None:\n"
            "    return None\n"
            "\n"
            "child = typer.Typer()\n"
            "\n"
            "@child.command('status')\n"
            "def child_status() -> None:\n"
            "    return None\n"
            "\n"
            "app.add_typer(child, name='jobs')\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(
            tools / "demo.html",
            skills=["alpha"],
            commands=[
                "init",
                "rules generate",
                "ack",
                "done",
                "run-job",
                "jobs status",
            ],
            flags=["--host none", "--cli-only"],
        )
        self.manifest(
            {"demo": {"repo": "agent-practice-demo", "reference_only": False}},
        )
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_flags_missing_and_removed_skills_commands_and_aliases(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "plugin" / "skills" / "kept").mkdir(parents=True)
        (repo / "plugin" / "skills" / "kept" / "SKILL.md").write_text(
            "# Kept\n", encoding="utf-8"
        )
        (repo / "plugin" / "skills" / "fresh").mkdir(parents=True)
        (repo / "plugin" / "skills" / "fresh" / "SKILL.md").write_text(
            "# Fresh\n", encoding="utf-8"
        )
        (repo / "install.sh").write_text(
            "Usage: ./install.sh [--host auto|all|claude|codex|none] [--cli-only]\n",
            encoding="utf-8",
        )
        (repo / "src").mkdir()
        (repo / "src" / "cli.py").write_text(
            "import argparse\n"
            "def build_parser() -> None:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('real')\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(
            tools / "demo.html",
            skills=["kept", "retired"],
            commands=["gone"],
            flags=["--no-register"],
        )
        self.manifest({"demo": {"repo": "agent-practice-demo"}})
        lines = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertEqual(
            lines,
            [
                "missing command demo real",
                "missing flag demo --cli-only",
                "missing skill demo fresh",
                "removed command demo gone",
                "removed flag demo --no-register",
                "removed skill demo retired",
            ],
        )

    def test_manifest_host_disagreement_and_missing_checkout(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "install.sh").write_text(
            "Usage: ./install.sh [--host auto|all|claude|agy|none]\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(tools / "demo.html", skills=[], commands=[], flags=[])
        write_page(tools / "building.html", skills=[], commands=[], flags=[])
        self.manifest(
            {
                "demo": {"repo": "agent-practice-demo"},
                "building": {"repo": "agent-practice-building", "reference_only": True},
            },
            hosts=["claude", "codex"],
        )
        lines = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertEqual(
            lines,
            [
                "missing checkout building agent-practice-building",
                "missing flag demo --host=agy",
                "removed flag demo --host=codex",
            ],
        )

    def test_writing_docs_flag_must_exist_in_the_attached_installer(self) -> None:
        repo = self.practice_repo("agent-practice-docs")
        (repo / "install.sh").write_text(
            "Usage: ./install.sh [--host auto|claude|codex|none]\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(tools / "docs.html", skills=[], commands=[], flags=[])
        self.manifest(
            {
                "docs": {"repo": "agent-practice-docs"},
                "writing-docs": {
                    "kind": "docs-flag",
                    "attaches_to": "docs",
                    "flag": "--with-writing-docs",
                },
            },
            hosts=["claude", "codex"],
        )
        lines = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertEqual(lines, ["removed flag writing-docs --with-writing-docs"])

    def test_exec_wrapper_reads_delegated_hosts_and_ignores_prose(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "install.sh").write_text(
            'exec python3 -B "$(dirname "$0")/scripts/install.py" "$@"\n',
            encoding="utf-8",
        )
        scripts = repo / "scripts"
        scripts.mkdir()
        (scripts / "install.py").write_text(
            'HOSTS = ("claude", "codex")\n'
            'help = "auto (default), all, none, claude, codex"\n'
            "systemctl --user daemon-reload\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(
            tools / "demo.html",
            skills=[],
            commands=[],
            flags=["--host auto", "--host none", "--host value"],
        )
        self.manifest({"demo": {"repo": "agent-practice-demo"}})
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_imported_typer_groups_hide_internal_argparse(self) -> None:
        repo = self.practice_repo("agent-practice-docs")
        (repo / "install.sh").write_text(
            "Usage: ./install.sh [--host auto|all|claude|codex|none]\n",
            encoding="utf-8",
        )
        src = repo / "src" / "pkg"
        src.mkdir(parents=True)
        (src / "child.py").write_text(
            "import typer\n"
            "memory_app = typer.Typer()\n"
            "promotion = typer.Typer()\n"
            "\n"
            "@memory_app.command('search')\n"
            "def memory_search() -> None:\n"
            "    return None\n"
            "\n"
            "@promotion.command('plan')\n"
            "def promote_plan() -> None:\n"
            "    return None\n",
            encoding="utf-8",
        )
        (src / "cli.py").write_text(
            "import typer\n"
            "from pkg.child import memory_app, promotion\n"
            "\n"
            "app = typer.Typer()\n"
            "\n"
            "@app.command()\n"
            "def search() -> None:\n"
            "    return None\n"
            "\n"
            "app.add_typer(memory_app, name='memory')\n"
            "memory_app.add_typer(promotion, name='promote')\n",
            encoding="utf-8",
        )
        (src / "server.py").write_text(
            "import argparse\n"
            "\n"
            "def serve() -> None:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('serve')\n",
            encoding="utf-8",
        )
        (repo / "pyproject.toml").write_text(
            "[project]\n"
            'name = "docs"\n'
            'version = "0"\n'
            "\n"
            "[project.scripts]\n"
            'docs = "pkg.cli:app"\n',
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(
            tools / "docs.html",
            skills=[],
            commands=["search", "memory search", "memory promote plan"],
            flags=["--host none"],
        )
        self.manifest({"docs": {"repo": "agent-practice-docs"}})
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_reference_only_repo_without_an_installer_matches(self) -> None:
        self.practice_repo("agent-practice-building")
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        (tools / "building.html").write_text(
            "<h2>Install Building</h2><p>No host install.</p><h2>What ships</h2>",
            encoding="utf-8",
        )
        self.manifest(
            {"building": {"repo": "agent-practice-building", "reference_only": True}},
        )
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_marketplace_skills_count_and_main_exits_one(self) -> None:
        repo = self.practice_repo("agent-practice-docs")
        skill = (
            repo
            / "marketplace"
            / "plugins"
            / "writing-docs"
            / "skills"
            / "write-readably"
        )
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Write\n", encoding="utf-8")
        (repo / "install.sh").write_text(
            "Usage: ./install.sh [--host auto|claude|codex|none] [--with-writing-docs]\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(
            tools / "docs.html", skills=[], commands=[], flags=["--with-writing-docs"]
        )
        self.manifest(
            {
                "docs": {"repo": "agent-practice-docs"},
                "writing-docs": {
                    "kind": "docs-flag",
                    "attaches_to": "docs",
                    "flag": "--with-writing-docs",
                },
            },
            hosts=["claude", "codex"],
        )
        completed = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--suite-root",
                str(self.suite),
                "--repos-root",
                str(self.repos),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(completed.stdout, "missing skill docs write-readably\n")
        self.assertEqual(completed.stderr, "")

    def test_default_repos_root_is_the_parent_of_agent_practice_suite(self) -> None:
        suite = Path("/tmp/agent-practice-suite/.worktrees/dispatch-example")
        self.assertEqual(CHECKER.default_repos_root(suite), Path("/tmp"))

    def test_main_exits_two_when_no_sibling_checkout_exists(self) -> None:
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(tools / "demo.html", skills=["alpha"], commands=[], flags=[])
        self.manifest({"demo": {"repo": "agent-practice-demo"}})
        self.practice_repo("agent-practice-demo")
        with contextlib.redirect_stdout(io.StringIO()):
            code = CHECKER.main(
                ["--suite-root", str(self.suite), "--repos-root", str(self.repos)],
            )
        self.assertEqual(code, 1)
        empty = self.root / "empty-repos"
        empty.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            code = CHECKER.main(
                ["--suite-root", str(self.suite), "--repos-root", str(empty)],
            )
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
