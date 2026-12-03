"""Repository cloning, AST indexing, and baseline test verification."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from task_factory.config import FactoryConfig
from task_factory.models import ModuleSummary, RepoContext


def _run_git(repo_dir: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return proc.stdout.strip()


def ensure_clean_checkout(config: FactoryConfig) -> tuple[str, str]:
    """Ensure the repository is cloned, checked out at base_ref, and clean.

    Returns:
        Tuple of (base_ref, 40-char base_commit).
    """
    repo_dir = config.repo_dir
    if not (repo_dir / ".git").exists():
        repo_dir.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "clone", config.repo_url, str(repo_dir)],
            check=True,
            capture_output=True,
            text=True,
        )

    _run_git(repo_dir, "checkout", config.base_ref)
    dirty = _run_git(repo_dir, "status", "--porcelain")
    if dirty:
        raise RuntimeError(
            f"Repository at {repo_dir} has uncommitted modifications:\n{dirty}"
        )

    base_commit = _run_git(repo_dir, "rev-parse", "HEAD")
    if len(base_commit) != 40:
        raise RuntimeError(f"Expected 40-char commit hash, got: {base_commit!r}")
    return config.base_ref, base_commit


def index_python_modules(repo_dir: Path) -> list[ModuleSummary]:
    """Extract compact AST summaries for public source modules in src/click."""
    src_dir = repo_dir / "src" / "click"
    if not src_dir.is_dir():
        src_dir = repo_dir / "src"

    summaries: list[ModuleSummary] = []
    for py_file in sorted(src_dir.rglob("*.py")):
        rel = py_file.relative_to(repo_dir).as_posix()
        text = py_file.read_text(encoding="utf-8", errors="replace")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue

        docstring = (ast.get_docstring(tree) or "").strip().splitlines()[0] if ast.get_docstring(tree) else ""
        classes: list[str] = []
        functions: list[str] = []

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = []
                for m in node.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if m.name == "__init__":
                            init_args = [a.arg for a in m.args.args if a.arg != "self"] + [
                                a.arg for a in m.args.kwonlyargs
                            ]
                            methods.append(f"__init__({', '.join(init_args)})")
                        elif not m.name.startswith("__"):
                            methods.append(m.name)
                classes.append(f"{node.name}({'; '.join(methods)})")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [a.arg for a in node.args.args if a.arg != "self"] + [
                    a.arg for a in node.args.kwonlyargs
                ]
                functions.append(f"{node.name}({', '.join(args[:8])})")

        summaries.append(
            ModuleSummary(
                rel_path=rel,
                classes=classes,
                functions=functions,
                docstring=docstring[:200],
                line_count=len(text.splitlines()),
            )
        )
    return summaries


def parse_junit_results(junit_xml: Path) -> tuple[list[str], list[str], list[str]]:
    """Parse a pytest JUnit XML file into (passed, failed_or_errored, skipped) node IDs."""
    tree = ET.parse(junit_xml)
    root = tree.getroot()
    passed: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []

    for case in root.iter("testcase"):
        classname = case.attrib.get("classname", "")
        name = case.attrib.get("name", "")
        file_attr = case.attrib.get("file", "")
        if file_attr:
            node_id = f"{file_attr.replace(chr(92), '/')}::{name}"
        elif classname:
            parts = classname.split(".")
            node_id = f"{'/'.join(parts)}.py::{name}"
        else:
            node_id = name

        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(node_id)
        elif case.find("skipped") is not None:
            skipped.append(node_id)
        else:
            passed.append(node_id)

    return passed, failed, skipped


def run_baseline_pytest(repo_dir: Path, python_exe: str | None = None) -> tuple[list[str], int]:
    """Run pytest at the baseline commit and collect passing regression test node IDs."""
    py = python_exe or sys.executable
    env = os.environ.copy()
    src_path = str((repo_dir / "src").resolve())
    env["PYTHONPATH"] = (
        f"{src_path}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src_path
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        junit_path = Path(tmpdir) / "baseline_junit.xml"
        proc = subprocess.run(
            [py, "-m", "pytest", "-q", f"--junitxml={junit_path}"],
            cwd=str(repo_dir),
            env=env,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0 or not junit_path.exists():
            raise RuntimeError(
                f"Baseline pytest failed (exit {proc.returncode}):\n"
                f"{proc.stdout[-2000:]}\n{proc.stderr[-1000:]}"
            )
        passed, failed, skipped = parse_junit_results(junit_path)
        if failed:
            raise RuntimeError(f"Baseline commit has failing tests: {failed[:10]}")
        return passed, len(skipped)


def analyze_repository(
    config: FactoryConfig,
    *,
    run_tests: bool = True,
    python_exe: str | None = None,
) -> RepoContext:
    """Analyze the target repository and return a verified RepoContext."""
    config.resolve_paths()
    base_ref, base_commit = ensure_clean_checkout(config)
    modules = index_python_modules(config.repo_dir)

    log_out = _run_git(config.repo_dir, "log", "-n", "20", "--pretty=format:%s")
    recent_subjects = [line.strip() for line in log_out.splitlines() if line.strip()]

    if run_tests:
        passed_tests, skipped_count = run_baseline_pytest(
            config.repo_dir, python_exe=python_exe
        )
    else:
        passed_tests, skipped_count = [], 0

    return RepoContext(
        repo_url=config.repo_url,
        repo_name=config.repo_name,
        local_path=str(config.repo_dir),
        base_ref=base_ref,
        base_commit=base_commit,
        license_name="BSD-3-Clause",
        modules=modules,
        pass_to_pass_tests=passed_tests,
        baseline_passed=len(passed_tests),
        baseline_skipped=skipped_count,
        recent_commit_subjects=recent_subjects,
    )
