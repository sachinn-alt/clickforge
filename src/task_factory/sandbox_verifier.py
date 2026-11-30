"""Isolated git-worktree verification and mutation testing for generated tasks."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from task_factory.models import (
    MutationResult,
    SandboxCheckResult,
    SearchReplaceEdit,
)
from task_factory.repo_analyzer import parse_junit_results


class EditApplicationError(RuntimeError):
    """Raised when a SearchReplaceEdit cannot be cleanly applied."""


@contextmanager
def temporary_worktree(repo_dir: Path, base_commit: str) -> Iterator[Path]:
    """Create and clean up an isolated detached git worktree at base_commit."""
    wt_dir = Path(tempfile.gettempdir()) / f"clickforge-wt-{uuid.uuid4().hex[:10]}"
    subprocess.run(
        ["git", "-C", str(repo_dir), "worktree", "add", "--detach", str(wt_dir), base_commit],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        yield wt_dir
    finally:
        subprocess.run(
            ["git", "-C", str(repo_dir), "worktree", "remove", "--force", str(wt_dir)],
            capture_output=True,
            text=True,
        )
        if wt_dir.exists():
            shutil.rmtree(wt_dir, ignore_errors=True)


def apply_edits_and_diff(worktree: Path, edits: list[SearchReplaceEdit]) -> str:
    """Apply SearchReplaceEdit items inside `worktree` and return `git diff`."""
    for edit in edits:
        rel = edit.file_path.lstrip("/").replace("\\", "/")
        target = (worktree / rel).resolve()
        if not target.is_relative_to(worktree.resolve()):
            raise EditApplicationError(f"Edit path escapes worktree: {edit.file_path}")
        if not target.is_file():
            raise EditApplicationError(f"Target file does not exist: {rel}")

        original = target.read_text(encoding="utf-8")
        norm_orig = original.replace("\r\n", "\n")
        norm_search = edit.search.replace("\r\n", "\n")
        norm_replace = edit.replace.replace("\r\n", "\n")

        count = norm_orig.count(norm_search)
        if count == 1:
            updated = norm_orig.replace(norm_search, norm_replace, 1)
        elif count > 1:
            raise EditApplicationError(
                f"Search block matched {count} times in {rel}; include more surrounding context so it is unique."
            )
        else:
            # Fallback: match stripped lines if indentation/trailing spaces differ slightly.
            orig_lines = norm_orig.splitlines()
            search_lines = [ln.strip() for ln in norm_search.splitlines()]
            while search_lines and not search_lines[0]:
                search_lines.pop(0)
            while search_lines and not search_lines[-1]:
                search_lines.pop()

            matches: list[int] = []
            if search_lines:
                n_s = len(search_lines)
                for i in range(len(orig_lines) - n_s + 1):
                    if [orig_lines[i + k].strip() for k in range(n_s)] == search_lines:
                        matches.append(i)

            if len(matches) == 1:
                idx = matches[0]
                new_lines = (
                    orig_lines[:idx]
                    + norm_replace.splitlines()
                    + orig_lines[idx + len(search_lines) :]
                )
                updated = "\n".join(new_lines) + ("\n" if norm_orig.endswith("\n") else "")
            else:
                raise EditApplicationError(
                    f"Search block not found in {rel} (exact and stripped-line match failed):\n"
                    f"{norm_search[:400]}"
                )

        target.write_text(updated, encoding="utf-8", newline="\n")

    diff_proc = subprocess.run(
        ["git", "-C", str(worktree), "diff"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    patch = diff_proc.stdout
    if not patch.strip():
        raise EditApplicationError("Edits produced an empty git diff.")
    return patch


def compute_harbor_reward(
    f2p_passed: int,
    f2p_total: int,
    p2p_failed: int,
) -> float:
    """Compute reward matching the Track 1 Harbor grading specification."""
    if p2p_failed > 0 or f2p_total <= 0:
        return 0.0
    if f2p_passed == f2p_total:
        return 1.0
    return round(f2p_passed / f2p_total, 4)


def _run_pytest_targets(
    worktree: Path,
    targets: list[str],
    *,
    python_exe: str | None = None,
    ignore_paths: list[str] | None = None,
) -> tuple[list[str], list[str], str]:
    """Run pytest inside `worktree` and return (passed_ids, failed_ids, raw_output)."""
    py = python_exe or sys.executable
    env = os.environ.copy()
    src_path = str((worktree / "src").resolve())
    env["PYTHONPATH"] = (
        f"{src_path}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src_path
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        junit_path = Path(tmpdir) / "junit.xml"
        cmd = [py, "-m", "pytest", "-q", f"--junitxml={junit_path}"]
        for ig in ignore_paths or []:
            cmd.append(f"--ignore={ig}")
        cmd.extend(targets)

        proc = subprocess.run(
            cmd,
            cwd=str(worktree),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        raw = f"{proc.stdout}\n{proc.stderr}".strip()
        if not junit_path.exists():
            return [], targets or ["pytest_invocation_error"], raw
        passed, failed, _ = parse_junit_results(junit_path)
        return passed, failed, raw


_MUTATION_RULES: list[tuple[str, str, str]] = [
    (r"\bis not None\b", "is None", "Invert 'is not None' to 'is None'"),
    (r"\bis None\b", "is not None", "Invert 'is None' to 'is not None'"),
    (r"==", "!=", "Flip equality '==' to '!='"),
    (r"!=", "==", "Flip inequality '!=' to '=='"),
    (r">=", "<", "Flip '>=' to '<'"),
    (r"<=", ">", "Flip '<=' to '>'"),
    (r"\bTrue\b", "False", "Flip boolean True to False"),
    (r"\bFalse\b", "True", "Flip boolean False to True"),
    (r"^(\s*)if\s+.+:\s*$", r"\1if False:", "Force conditional branch to False"),
    (r"^(\s*return\s+).+$", r"\1None", "Replace return value with None"),
    (
        r"^(\s*)[A-Za-z_][A-Za-z0-9_\.]*\([^)]*\)\s*$",
        r"\1pass",
        "Delete standalone call statement",
    ),
]


def _extract_changed_lines(patch_diff: str) -> dict[str, set[int]]:
    """Parse unified diff to map modified file -> set of added 1-based line numbers."""
    changed: dict[str, set[int]] = {}
    current_file: str | None = None
    new_line = 0

    for line in patch_diff.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            changed.setdefault(current_file, set())
        elif line.startswith("@@ "):
            m = re.search(r"\+(\d+)(?:,\d+)?", line)
            if m:
                new_line = int(m.group(1))
        elif current_file is not None:
            if line.startswith("+") and not line.startswith("+++"):
                changed[current_file].add(new_line)
                new_line += 1
            elif not line.startswith("-"):
                new_line += 1
    return changed


def run_mutation_testing(
    worktree: Path,
    patch_diff: str,
    test_file_rel: str,
    *,
    max_mutants: int = 5,
    python_exe: str | None = None,
) -> list[MutationResult]:
    """Inject targeted mutants in changed Python lines and verify f2p tests catch them."""
    changed_map = _extract_changed_lines(patch_diff)
    candidates: list[tuple[str, int, str, str, str]] = []

    for rel_path, line_nos in changed_map.items():
        if not rel_path.endswith(".py") or not rel_path.startswith("src/"):
            continue
        file_path = worktree / rel_path
        if not file_path.is_file():
            continue
        lines = file_path.read_text(encoding="utf-8").splitlines()
        for ln in sorted(line_nos):
            idx = ln - 1
            if idx < 0 or idx >= len(lines):
                continue
            orig_line = lines[idx]
            stripped = orig_line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith(('"""', "'''")):
                continue
            for pattern, repl, desc in _MUTATION_RULES:
                mutated_line, n = re.subn(pattern, repl, orig_line, count=1)
                if n > 0 and mutated_line != orig_line:
                    candidates.append((rel_path, ln, orig_line, mutated_line, desc))
                    break

    results: list[MutationResult] = []
    for idx, (rel_path, ln, orig_line, mutated_line, desc) in enumerate(
        candidates[:max_mutants], start=1
    ):
        file_path = worktree / rel_path
        all_lines = file_path.read_text(encoding="utf-8").splitlines()
        saved = list(all_lines)
        all_lines[ln - 1] = mutated_line
        file_path.write_text("\n".join(all_lines) + "\n", encoding="utf-8", newline="\n")
        try:
            passed, failed, _ = _run_pytest_targets(
                worktree, [test_file_rel], python_exe=python_exe
            )
            total = len(passed) + len(failed)
            results.append(
                MutationResult(
                    mutant_id=f"M{idx}",
                    file_path=rel_path,
                    line_no=ln,
                    mutation_description=desc,
                    killed=len(failed) > 0,
                    failing_tests=len(failed),
                    total_f2p_tests=total,
                )
            )
        finally:
            file_path.write_text("\n".join(saved) + "\n", encoding="utf-8", newline="\n")

    return results


def verify_task_in_worktree(
    repo_dir: Path,
    base_commit: str,
    task_id: str,
    patch_diff: str,
    test_file_rel: str,
    test_file_content: str,
    *,
    run_regression: bool = True,
    run_mutations: bool = True,
    max_mutants: int = 5,
    python_exe: str | None = None,
) -> tuple[SandboxCheckResult, str]:
    """Verify baseline (`nop`), oracle (`patch`), and mutation testing in an isolated worktree.

    Returns:
        (SandboxCheckResult, diagnostic_failure_text)
    """
    result = SandboxCheckResult(task_id=task_id)
    diagnostics: list[str] = []

    with temporary_worktree(repo_dir, base_commit) as wt:
        test_target = wt / test_file_rel
        test_target.parent.mkdir(parents=True, exist_ok=True)
        test_target.write_text(
            test_file_content.replace("\r\n", "\n"), encoding="utf-8", newline="\n"
        )

        # 1. Fast baseline (nop) check on fail_to_pass tests first.
        f2p_pass, f2p_fail, f2p_out = _run_pytest_targets(
            wt, [test_file_rel], python_exe=python_exe
        )
        result.baseline_f2p_passed = len(f2p_pass)
        result.baseline_f2p_failed = len(f2p_fail)
        result.baseline_reward = compute_harbor_reward(
            result.baseline_f2p_passed,
            result.baseline_f2p_passed + result.baseline_f2p_failed,
            result.baseline_p2p_failed,
        )

        if result.baseline_f2p_passed > 0:
            msg = (
                f"Baseline check invalid: {result.baseline_f2p_passed} feature test(s) already "
                f"passed on unmodified baseline ({f2p_pass}); ALL fail_to_pass tests MUST fail on baseline! "
                "Remove or tighten any test that only tests existing default behavior."
            )
            result.errors.append(msg)
            diagnostics.append(msg)
            return result, "\n\n".join(diagnostics)

        # 2. Apply oracle patch and fast-check fail_to_pass tests before full regression.
        patch_file = wt / ".clickforge_oracle.patch"
        patch_file.write_text(patch_diff.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        apply_proc = subprocess.run(
            ["git", "-C", str(wt), "apply", str(patch_file)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        patch_file.unlink(missing_ok=True)
        if apply_proc.returncode != 0:
            msg = f"Oracle patch failed to apply cleanly:\n{apply_proc.stderr}"
            result.errors.append(msg)
            diagnostics.append(msg)
            return result, "\n\n".join(diagnostics)

        o_f2p_pass, o_f2p_fail, o_f2p_out = _run_pytest_targets(
            wt, [test_file_rel], python_exe=python_exe
        )
        result.oracle_f2p_passed = len(o_f2p_pass)
        result.oracle_f2p_failed = len(o_f2p_fail)

        if o_f2p_fail:
            msg = (
                f"Oracle feature tests failed ({len(o_f2p_fail)} failed): {o_f2p_fail}\n"
                f"{o_f2p_out[-2500:]}"
            )
            result.errors.append(msg)
            diagnostics.append(msg)
            return result, "\n\n".join(diagnostics)

        # 3. Full regression checks (only after fast f2p gates pass!).
        if run_regression:
            o_p2p_pass, o_p2p_fail, o_p2p_out = _run_pytest_targets(
                wt,
                ["tests"],
                python_exe=python_exe,
                ignore_paths=[test_file_rel],
            )
            result.oracle_p2p_passed = len(o_p2p_pass)
            result.oracle_p2p_failed = len(o_p2p_fail)
            if o_p2p_fail:
                msg = (
                    f"Oracle regression tests failed ({len(o_p2p_fail)} failed): {o_p2p_fail[:10]}\n"
                    f"{o_p2p_out[-2000:]}"
                )
                result.errors.append(msg)
                diagnostics.append(msg)

            # Also verify baseline regression count cleanly by reverting patch temporarily.
            subprocess.run(
                ["git", "-C", str(wt), "checkout", "--", "."],
                capture_output=True,
                check=True,
            )
            b_p2p_pass, b_p2p_fail, b_p2p_out = _run_pytest_targets(
                wt,
                ["tests"],
                python_exe=python_exe,
                ignore_paths=[test_file_rel],
            )
            result.baseline_p2p_passed = len(b_p2p_pass)
            result.baseline_p2p_failed = len(b_p2p_fail)
            if b_p2p_fail:
                msg = f"Baseline regression tests failed: {b_p2p_fail[:5]}\n{b_p2p_out[-1000:]}"
                result.errors.append(msg)
                diagnostics.append(msg)

            # Re-apply oracle patch for mutation testing below.
            patch_file.write_text(patch_diff.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
            subprocess.run(
                ["git", "-C", str(wt), "apply", str(patch_file)],
                capture_output=True,
                check=True,
            )
            patch_file.unlink(missing_ok=True)

        result.oracle_reward = compute_harbor_reward(
            result.oracle_f2p_passed,
            result.oracle_f2p_passed + result.oracle_f2p_failed,
            result.oracle_p2p_failed,
        )

        # 3. Mutation testing (only if oracle tests passed cleanly).
        if run_mutations and result.oracle_f2p_failed == 0 and result.oracle_f2p_passed > 0:
            mutants = run_mutation_testing(
                wt,
                patch_diff,
                test_file_rel,
                max_mutants=max_mutants,
                python_exe=python_exe,
            )
            result.mutation_details = mutants
            result.mutants_total = len(mutants)
            result.mutants_killed = sum(1 for m in mutants if m.killed)
            result.mutation_score = (
                round(result.mutants_killed / result.mutants_total, 4)
                if result.mutants_total > 0
                else 0.0
            )

    return result, "\n\n".join(diagnostics)
