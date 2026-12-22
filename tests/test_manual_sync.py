"""Fixture tests for the manual-to-repo inventory sync checker."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from functools import cached_property
from pathlib import Path
from typing import override

from scripts import check_manual_sync as CHECKER
from scripts.manual_sync.commands import commands_with_help

SUITE = Path(__file__).resolve().parents[1]


def write_page(path: Path, *, skills: list[str], commands: list[str], flags: list[str]) -> None:
    """Write one practice page with the sections the checker reads."""
    skill_rows = "\n".join(f"<dt><code>{name}</code></dt><dd>Use it.</dd>" for name in skills)
    command_rows = "\n".join(f"<dt><code>{name}</code></dt><dd>Run it.</dd>" for name in commands)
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

    @cached_property
    def root(self) -> Path:
        return Path(self.enterContext(tempfile.TemporaryDirectory()))

    @property
    def suite(self) -> Path:
        return self.root / "suite"

    @property
    def repos(self) -> Path:
        return self.root / "repos"

    @override
    def setUp(self) -> None:
        self.suite.mkdir()
        self.repos.mkdir()

    def manifest(self, practices: dict[str, object], hosts: list[str] | None = None) -> None:
        document = {
            "version": 1,
            "hosts": ["claude", "codex"] if hosts is None else hosts,
            "practices": practices,
        }
        (self.suite / "suite-manifest.json").write_text(json.dumps(document), encoding="utf-8")

    def practice_repo(self, name: str) -> Path:
        repo = self.repos / name
        repo.mkdir(parents=True, exist_ok=True)
        return repo

    def test_matching_inventories_report_nothing(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "skills" / "alpha").mkdir(parents=True)
        (repo / "skills" / "alpha" / "SKILL.md").write_text("# Alpha\n", encoding="utf-8")
        (repo / ".agents" / "skills" / "verify-app").mkdir(parents=True)
        (repo / ".agents" / "skills" / "verify-app" / "SKILL.md").write_text("# Local\n", encoding="utf-8")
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
        write_page(tools / "demo.html", skills=["alpha"], commands=["init", "rules generate", "ack", "done", "run-job", "jobs status"], flags=["--host none", "--cli-only"])
        self.manifest({"demo": {"repo": "agent-practice-demo", "reference_only": False}})
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_flags_missing_and_removed_skills_commands_and_aliases(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "plugin" / "skills" / "kept").mkdir(parents=True)
        (repo / "plugin" / "skills" / "kept" / "SKILL.md").write_text("# Kept\n", encoding="utf-8")
        (repo / "plugin" / "skills" / "fresh").mkdir(parents=True)
        (repo / "plugin" / "skills" / "fresh" / "SKILL.md").write_text("# Fresh\n", encoding="utf-8")
        (repo / "install.sh").write_text("Usage: ./install.sh [--host auto|all|claude|codex|none] [--cli-only]\n", encoding="utf-8")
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
        write_page(tools / "demo.html", skills=["kept", "retired"], commands=["gone"], flags=["--no-register"])
        self.manifest({"demo": {"repo": "agent-practice-demo"}})
        lines = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertEqual(lines, [
            "missing command demo real", "missing flag demo --cli-only", "missing skill demo fresh",
            "removed command demo gone", "removed flag demo --no-register", "removed skill demo retired",
        ])

    def test_manifest_host_disagreement_and_missing_checkout(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "install.sh").write_text("Usage: ./install.sh [--host auto|all|claude|agy|none]\n", encoding="utf-8")
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(tools / "demo.html", skills=[], commands=[], flags=[])
        write_page(tools / "samples.html", skills=[], commands=[], flags=[])
        self.manifest({"demo": {"repo": "agent-practice-demo"}, "samples": {"repo": "agent-practice-samples", "reference_only": True}}, hosts=["claude", "codex"])
        lines = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertEqual(lines, ["missing checkout samples agent-practice-samples", "missing flag demo --host=agy", "removed flag demo --host=codex"])

    def test_writing_docs_flag_must_exist_in_the_attached_installer(self) -> None:
        repo = self.practice_repo("agent-practice-docs")
        (repo / "install.sh").write_text("Usage: ./install.sh [--host auto|claude|codex|none]\n", encoding="utf-8")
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
        (repo / "install.sh").write_text('exec python3 -B "$(dirname "$0")/scripts/install.py" "$@"\n', encoding="utf-8")
        scripts = repo / "scripts"
        scripts.mkdir()
        (scripts / "install.py").write_text(
            'HOSTS = ("claude", "codex")\n'
            'help = "auto (default), all, none, claude, codex"\n'
            'note = "systemctl --user daemon-reload"\n',
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(tools / "demo.html", skills=[], commands=[], flags=["--host auto", "--host none", "--host value"])
        self.manifest({"demo": {"repo": "agent-practice-demo"}})
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_imported_typer_groups_hide_internal_argparse(self) -> None:
        repo = self.practice_repo("agent-practice-docs")
        (repo / "install.sh").write_text("Usage: ./install.sh [--host auto|all|claude|codex|none]\n", encoding="utf-8")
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
        write_page(tools / "docs.html", skills=[], commands=["search", "memory search", "memory promote plan"], flags=["--host none"])
        self.manifest({"docs": {"repo": "agent-practice-docs"}})
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_command_walk_preserves_shared_typer_group_paths(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        src = repo / "src" / "pkg"
        src.mkdir(parents=True)
        (src / "cli.py").write_text(
            "import typer\n"
            "\n"
            "app = typer.Typer()\n"
            "shared = typer.Typer()\n"
            "\n"
            "@shared.command()\n"
            "def status() -> None:\n"
            "    return None\n"
            "\n"
            "app.add_typer(shared, name='first')\n"
            "app.add_typer(shared, name='second')\n",
            encoding="utf-8",
        )
        (repo / "pyproject.toml").write_text(
            "[project]\n"
            'name = "demo"\n'
            'version = "0"\n'
            "\n"
            "[project.scripts]\n"
            'demo = "pkg.cli:app"\n',
            encoding="utf-8",
        )
        self.assertEqual(commands_with_help(repo)[0], frozenset({"first status", "second status"}))

    def test_command_walk_stops_recursive_parser_registration(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        src = repo / "src"
        src.mkdir()
        (src / "cli.py").write_text(
            "import argparse\n"
            "\n"
            "class _Parser(argparse.ArgumentParser):\n"
            "    pass\n"
            "\n"
            "def add_loop(subparsers: object) -> None:\n"
            "    child = subparsers.add_parser('loop')\n"
            "    add_loop(child.add_subparsers())\n"
            "\n"
            "def build_parser() -> argparse.ArgumentParser:\n"
            "    parser = _Parser()\n"
            "    add_loop(parser.add_subparsers())\n"
            "    return parser\n",
            encoding="utf-8",
        )
        self.assertEqual(commands_with_help(repo)[0], frozenset({"loop"}))

    def test_command_walk_follows_public_pipeline_and_usage_registration(self) -> None:
        repo = self.practice_repo("agent-practice-ops")
        src = repo / "plugin" / "scripts" / "agent_ops"
        src.mkdir(parents=True)
        (src / "cli.py").write_text(
            "import argparse\n"
            "from agent_ops.pipeline_cli import register\n"
            "from agent_ops.token_usage import configure_usage_parser\n"
            "\n"
            "def build_parser() -> argparse.ArgumentParser:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    register(sub)\n"
            "    configure_usage_parser(sub.add_parser('usage'))\n"
            "    return parser\n",
            encoding="utf-8",
        )
        (src / "pipeline_cli.py").write_text(
            "def register(subparsers: object) -> None:\n"
            "    subparsers.add_parser('pipeline')\n",
            encoding="utf-8",
        )
        (src / "token_usage.py").write_text(
            "def configure_usage_parser(parser: object) -> None:\n"
            "    parser.add_argument('--since')\n",
            encoding="utf-8",
        )
        self.assertEqual(commands_with_help(repo)[0], frozenset({"pipeline", "usage"}))

    def test_command_walk_follows_bound_add_parser_helpers(self) -> None:
        repo = self.practice_repo("agent-practice-intake")
        src = repo / "plugin" / "scripts" / "intake_cli"
        src.mkdir(parents=True)
        (src / "cli.py").write_text(
            "import argparse\n\ndef add_scaffold(add_parser: object) -> None:\n"
            "    scaffold = add_parser('scaffold', help='Scaffold a record.')\n"
            "    kinds = scaffold.add_subparsers()\n"
            "    kinds.add_parser('feature-request', help='Scaffold a request.')\n"
            "    kinds.add_parser('interview', help='Scaffold an interview.')\n\n"
            "def add_compile(add_parser: object) -> None:\n"
            "    add_parser('compile-plan', help='Compile a run policy.')\n\n"
            "def build_parser() -> argparse.ArgumentParser:\n"
            "    parser = argparse.ArgumentParser()\n    sub = parser.add_subparsers()\n"
            "    sub.add_parser('validate')\n    add_scaffold(sub.add_parser)\n"
            "    add_compile(sub.add_parser)\n    return parser\n",
            encoding="utf-8")
        cmds, helps = commands_with_help(repo)
        self.assertEqual(cmds, frozenset({"compile-plan", "scaffold feature-request", "scaffold interview", "validate"}))
        self.assertEqual(helps["compile-plan"], "Compile a run policy.")
        self.assertEqual(helps["scaffold feature-request"], "Scaffold a request.")

    def test_command_walk_combines_declared_typer_and_argparse_clis(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        src = repo / "src" / "pkg"
        src.mkdir(parents=True)
        (src / "typer_cli.py").write_text(
            "import typer\n"
            "\n"
            "app = typer.Typer()\n"
            "\n"
            "@app.command()\n"
            "def status() -> None:\n"
            "    return None\n",
            encoding="utf-8",
        )
        (src / "argparse_cli.py").write_text(
            "import argparse\n"
            "\n"
            "def build_parser() -> argparse.ArgumentParser:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('check')\n"
            "    return parser\n"
            "\n"
            "def main() -> None:\n"
            "    build_parser()\n",
            encoding="utf-8",
        )
        (src / "unrelated.py").write_text(
            "import argparse\n"
            "\n"
            "def serve() -> None:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('internal')\n",
            encoding="utf-8",
        )
        (repo / "pyproject.toml").write_text(
            "[project]\n"
            'name = "demo"\n'
            'version = "0"\n'
            "\n"
            "[project.scripts]\n"
            'demo = "pkg.typer_cli:app"\n'
            'demo-check = "pkg.argparse_cli:main"\n',
            encoding="utf-8",
        )
        self.assertEqual(commands_with_help(repo)[0], frozenset({"check", "status"}))

    def test_command_walk_reports_invalid_python_source(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        src = repo / "src"
        src.mkdir()
        (src / "cli.py").write_text("def invalid(:\n", encoding="utf-8")
        with self.assertRaisesRegex(CHECKER.CheckError, r"invalid Python source.*cli.py"):
            commands_with_help(repo)

    def test_command_walk_follows_reexported_module_and_unnamed_typer_group(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        sources = {
            "src/lib/__init__.py": "",
            "src/lib/sub.py": "def register(commands):\n    commands.add_parser('scan')\n",
            "src/pkg/__init__.py": "from lib import sub\n",
            "src/pkg/cli.py": (
                "import argparse\nfrom pkg import sub\n"
                "def main():\n    parser = argparse.ArgumentParser()\n    commands = parser.add_subparsers()\n    sub.register(commands)\n"
            ),
            "src/pkg/web.py": (
                "import typer\napp = typer.Typer()\ninner = typer.Typer()\n"
                "app.add_typer(inner, name='')\n@inner.command()\ndef serve(): pass\n"
            ),
        }
        for name, source in sources.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(source, encoding="utf-8")
        self.assertEqual(commands_with_help(repo)[0], frozenset({"scan", "serve"}))

    def test_command_walk_reports_invalid_pyproject_toml(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        (repo / "pyproject.toml").write_text("[project\n", encoding="utf-8")
        with self.assertRaisesRegex(CHECKER.CheckError, r"invalid .*pyproject.toml"):
            commands_with_help(repo)

    def test_reference_only_repo_without_an_installer_matches(self) -> None:
        self.practice_repo("agent-practice-samples")
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        (tools / "samples.html").write_text("<h2>Install Samples</h2><p>No host install.</p><h2>What ships</h2>", encoding="utf-8")
        self.manifest({"samples": {"repo": "agent-practice-samples", "reference_only": True}})
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_marketplace_skills_count_and_main_exits_one(self) -> None:
        repo = self.practice_repo("agent-practice-docs")
        skill = repo / "marketplace" / "plugins" / "writing-docs" / "skills" / "write-readably"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# Write\n", encoding="utf-8")
        (repo / "install.sh").write_text("Usage: ./install.sh [--host auto|claude|codex|none] [--with-writing-docs]\n", encoding="utf-8")
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        write_page(tools / "docs.html", skills=[], commands=[], flags=["--with-writing-docs"])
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
            [sys.executable, "-m", "scripts.check_manual_sync", "--suite-root", str(self.suite), "--repos-root", str(self.repos)],
            check=False, capture_output=True, text=True, cwd=SUITE,
        )
        self.assertEqual(completed.returncode, 1)
        self.assertEqual(completed.stdout, "missing skill docs write-readably\n")
        self.assertEqual(completed.stderr, "")

    def test_prose_inventory_and_reference_only_flags(self) -> None:
        repo = self.practice_repo("demo")
        skill = repo / "skills" / "lookup"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").touch()
        (repo / "pyproject.toml").write_text('[project.scripts]\npick="demo:main"')
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        (tools / "demo.html").write_text(
            "<p>The <code>lookup</code> skill uses <code>pick</code>.</p>"
            "<h2>Install</h2><p>Use <code>--cli-only</code> or <code>--host codex,retired</code>.</p>"
        )
        self.manifest({"demo": {"repo": "demo"}})
        findings = CHECKER.check_sync(self.suite, self.repos)
        self.assertEqual([item.line for item in findings], ["removed flag demo --cli-only", "removed flag demo --host=codex", "removed flag demo --host=retired"])

    def test_installer_options_in_examples_and_attached_practices(self) -> None:
        repo = self.practice_repo("demo")
        (repo / "install.sh").write_text(
            "case $1 in\n--check-renderer|--with-extra) exit 0 ;;\nesac\n"
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        (tools / "demo.html").write_text(
            "<h2>Install Demo</h2><pre><code>cd demo\nsh ./install.sh --check-renderer"
            "\nuv tool install --reinstall demo</code></pre><code>--retired</code>"
        )
        self.manifest(
            {
                "demo": {"repo": "demo"},
                "extra": {"attaches_to": "demo", "flag": "--with-extra"},
            }
        )
        lines = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertEqual(lines, ["missing flag demo --with-extra", "removed flag demo --retired"])
        (tools / "demo.html").unlink()
        lines = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertEqual(lines, ["missing page demo docs/tools/demo.html"])

    def test_unreadable_manifest_reports_error(self) -> None:
        (self.suite / "suite-manifest.json").write_bytes(b"\xff")
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(CHECKER.main(["--suite-root", str(self.suite)]), 2)
        self.assertIn("suite-manifest.json", errors.getvalue())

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
            code = CHECKER.main(["--suite-root", str(self.suite), "--repos-root", str(self.repos)])
        self.assertEqual(code, 1)
        empty = self.root / "empty-repos"
        empty.mkdir()
        with contextlib.redirect_stderr(io.StringIO()):
            code = CHECKER.main(["--suite-root", str(self.suite), "--repos-root", str(empty)])
        self.assertEqual(code, 2)

    def test_closure_helper_registers_commands_and_help(self) -> None:
        repo = self.practice_repo("agent-practice-sprawl")
        src = repo / "scripts" / "lib"
        src.mkdir(parents=True)
        (src / "cli.py").write_text(
            "import argparse\n"
            "def _build_parser() -> argparse.ArgumentParser:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    def cmd(name: str, help_text: str) -> argparse.ArgumentParser:\n"
            "        return sub.add_parser(name, help=help_text)\n"
            "    cmd('check', 'compare with the baseline')\n"
            "    cmd('split-check', 'verify module splits')\n"
            "    return parser\n",
            encoding="utf-8",
        )
        cmds, helps = commands_with_help(repo)
        self.assertEqual(cmds, frozenset({"check", "split-check"}))
        self.assertEqual(helps["split-check"], "verify module splits")

    def test_flag_sync_block_and_prose_host_word_avoid_false_positives(self) -> None:
        repo = self.practice_repo("agent-practice-builds")
        (repo / "install.sh").write_text("Usage: ./install.sh [--host auto|all|claude|codex|none] [--dry-run] [--uninstall]\n", encoding="utf-8")
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        (tools / "builds.html").write_text(
            "<h2>Install Builds</h2>"
            "<p>Repeated <code>--host</code> flags and Grok <code>--trust</code>.</p>"
            '<p data-sync="flags">Installer options: '
            "<code>--host auto|all|claude|codex|none|&lt;csv&gt;</code>, "
            "<code>--dry-run</code>, <code>--uninstall</code>.</p>"
            "<h2>What ships</h2>",
            encoding="utf-8",
        )
        self.manifest({"builds": {"repo": "agent-practice-builds"}})
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())

    def test_package_module_main_guard_is_not_a_cli_command(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        pkg = repo / "scripts" / "demo"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "cli.py").write_text(
            "import argparse\n"
            "def main() -> None:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('status')\n",
            encoding="utf-8",
        )
        (pkg / "side.py").write_text(
            "import argparse\n"
            "def main() -> int:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    actions = parser.add_subparsers()\n"
            "    actions.add_parser('freeze')\n"
            "    actions.add_parser('audit')\n"
            "    return 0\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    raise SystemExit(main())\n",
            encoding="utf-8",
        )
        self.assertEqual(commands_with_help(repo)[0], frozenset({"status"}))
        main_cli = (pkg / "side.py").read_text(encoding="utf-8").replace("freeze", "run").replace("audit", "stop")
        (pkg / "__main__.py").write_text(main_cli, encoding="utf-8")
        self.assertEqual(commands_with_help(repo)[0], frozenset({"status", "run", "stop"}))
        (pkg / "__main__.py").unlink()
        (pkg / "uses.py").write_text("import demo.side\n", encoding="utf-8")
        self.assertEqual(commands_with_help(repo)[0], frozenset({"status", "freeze", "audit"}))
        (pkg / "uses.py").write_text("from demo.side import main\n", encoding="utf-8")
        self.assertEqual(commands_with_help(repo)[0], frozenset({"status", "freeze", "audit"}))

    def test_top_level_script_main_guard_still_counts(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        scripts = repo / "scripts"
        scripts.mkdir()
        (scripts / "check_links.py").write_text(
            "import argparse\n"
            "def main() -> int:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    sub.add_parser('home')\n"
            "    return 0\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    raise SystemExit(main())\n",
            encoding="utf-8",
        )
        self.assertEqual(commands_with_help(repo)[0], frozenset({"home"}))

    def test_documented_group_with_subcommands_is_not_removed(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        src = repo / "src"
        src.mkdir()
        (src / "cli.py").write_text(
            "import argparse\n"
            "def build() -> None:\n"
            "    parser = argparse.ArgumentParser()\n"
            "    sub = parser.add_subparsers()\n"
            "    consolidate = sub.add_parser('consolidate')\n"
            "    group = consolidate.add_subparsers()\n"
            "    group.add_parser('undo')\n"
            "    group.add_parser('receipts')\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        page = tools / "demo.html"
        page.write_text(
            "        <h3>Command reference</h3>\n"
            "        <dl>\n"
            "        <dt><code>consolidate</code></dt><dd>Preview duplicates.</dd>\n"
            "        <dt><code>consolidate receipts</code></dt><dd>List receipts.</dd>\n"
            "        <dt><code>consolidate undo</code></dt><dd>Undo one.</dd>\n"
            "        </dl>\n",
            encoding="utf-8",
        )
        self.manifest({"demo": {"repo": "agent-practice-demo"}})
        drift = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertNotIn("removed command demo consolidate", drift)
        self.assertFalse(any(" command " in line for line in drift), drift)
        _ = CHECKER.sync_manual(self.suite, self.repos)
        self.assertIn("<dt><code>consolidate</code></dt><dd>Preview duplicates.</dd>", page.read_text(encoding="utf-8"))

    def test_sync_generator_updates_nav_flags_skills_commands_idempotently(self) -> None:
        repo = self.practice_repo("agent-practice-demo")
        for skill, body in (
            ("kept", "---\ndescription: Kept skill.\n---\n"),
            ("fresh", "---\ndescription: >\n  Inspect fresh targets.\n  Second line.\n---\n"),
        ):
            path = repo / "skills" / skill
            path.mkdir(parents=True)
            (path / "SKILL.md").write_text(body, encoding="utf-8")
        (repo / "install.sh").write_text("Usage: ./install.sh [--host auto|all|claude|codex|none] [--dry-run] [--extra]\n", encoding="utf-8")
        src = repo / "src"
        src.mkdir()
        (src / "cli.py").write_text(
            "import argparse\n"
            "def build() -> argparse.ArgumentParser:\n"
            "    p = argparse.ArgumentParser()\n"
            "    sub = p.add_subparsers()\n"
            "    def cmd(name: str, desc: str) -> argparse.ArgumentParser:\n"
            "        return sub.add_parser(name, help=desc)\n"
            "    cmd('keep', 'keep cmd')\n"
            "    cmd('added', 'run added check')\n"
            "    return p\n",
            encoding="utf-8",
        )
        tools = self.suite / "docs" / "tools"
        tools.mkdir(parents=True)
        page = tools / "demo.html"
        page.write_text(
            '        <nav aria-label="Main">\n'
            '          <a href="../index.html#directory">Old</a>\n'
            "        </nav>\n"
            "        <h2>Install Demo</h2>\n"
            "        <p>Run it.</p>\n"
            "        <h2>What ships</h2>\n"
            "        <h3>Skills you can ask your agent to use</h3>\n"
            "        <dl>\n"
            "        <dt><code>kept</code></dt><dd>Custom kept desc.</dd>\n"
            "        <dt><code>stale</code></dt><dd>Drop me.</dd>\n"
            "        </dl>\n"
            "        <h3>Command reference</h3>\n"
            "        <dl>\n"
            "        <dt><code>keep</code></dt><dd>Custom keep desc.</dd>\n"
            "        <dt><code>gone</code></dt><dd>Drop cmd.</dd>\n"
            "        </dl>\n",
            encoding="utf-8",
        )
        self.manifest({"demo": {"repo": "agent-practice-demo"}})
        drift = [item.line for item in CHECKER.check_sync(self.suite, self.repos)]
        self.assertIn("missing command demo added", drift)
        self.assertIn("removed command demo gone", drift)
        self.assertIn("missing skill demo fresh", drift)
        self.assertIn("removed skill demo stale", drift)
        self.assertIn("missing flag demo --extra", drift)
        self.assertTrue(any(" nav demo " in line for line in drift))

        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = CHECKER.main(["--sync", "--suite-root", str(self.suite), "--repos-root", str(self.repos)])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue(), "updated docs/tools/demo.html\n")
        synced = page.read_text(encoding="utf-8")
        self.assertIn("Custom kept desc.", synced)
        self.assertIn("<dt><code>fresh</code></dt><dd>Inspect fresh targets.</dd>", synced)
        self.assertNotIn("stale", synced)
        self.assertIn("Custom keep desc.", synced)
        self.assertIn("<dt><code>added</code></dt><dd>Run added check.</dd>", synced)
        self.assertNotIn("gone", synced)
        self.assertIn('data-sync="flags"', synced)
        self.assertIn("<code>--extra</code>", synced)
        self.assertIn("Standalone or Ops", synced)
        self.assertIn("Ops and Garden", synced)
        self.assertEqual(CHECKER.sync_manual(self.suite, self.repos), ())
        self.assertEqual(page.read_text(encoding="utf-8"), synced)
        self.assertEqual(CHECKER.check_sync(self.suite, self.repos), ())


if __name__ == "__main__":
    unittest.main()
