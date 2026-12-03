"""Isolated git-worktree verification, AST mutation testing, and static checks."""

from __future__ import annotations

import ast
import difflib
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from task_factory.models import (
    MutationResult,
    SandboxCheckResult,
    SearchReplaceEdit,
)
from task_factory.repo_analyzer import parse_junit_results


class EditApplicationError(RuntimeError):
    """Raised when a SearchReplaceEdit cannot be cleanly applied."""


@dataclass(frozen=True)
class _SourceMutant:
    file_path: str
    line_no: int
    start_char: int
    end_char: int
    replacement: str
    description: str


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
            check=False,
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
                # Locate up to 3 closest blocks in the file so multi-class files
                # (like EchoingStdin.__repr__ vs Result.__repr__) show all matches.
                first_tokens = [ln.strip() for ln in search_lines if len(ln.strip()) >= 8]
                anchor_indices: list[int] = []
                if first_tokens:
                    probe = first_tokens[0]
                    for i, line in enumerate(orig_lines):
                        if probe in line:
                            anchor_indices.append(max(0, i - 2))
                            if len(anchor_indices) >= 3:
                                break
                    if not anchor_indices:
                        scored: list[tuple[float, int]] = []
                        for i, line in enumerate(orig_lines):
                            ratio = difflib.SequenceMatcher(None, probe, line.strip()).ratio()
                            if ratio >= 0.45:
                                scored.append((ratio, max(0, i - 2)))
                        scored.sort(reverse=True)
                        for _, idx_cand in scored[:3]:
                            if all(abs(idx_cand - prev) > 15 for prev in anchor_indices):
                                anchor_indices.append(idx_cand)
                if not anchor_indices:
                    anchor_indices = [0]
                snippets = []
                for anchor_idx in anchor_indices:
                    block = "\n".join(
                        f"{anchor_idx + k + 1}: {orig_lines[anchor_idx + k]}"
                        for k in range(min(22, len(orig_lines) - anchor_idx))
                    )
                    snippets.append(block)
                actual_excerpt = "\n---\n".join(snippets)
                raise EditApplicationError(
                    f"Search block not found in {rel} (exact and stripped-line match failed).\n"
                    f"Attempted search:\n{norm_search[:300]}\n\n"
                    f"Actual lines around closest match(es) in {rel}:\n{actual_excerpt}"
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


def check_mutation_threshold(
    result: SandboxCheckResult,
    min_score: float = 0.85,
) -> str | None:
    """Return a diagnostic message if AST mutation score is below `min_score`."""
    if result.mutants_total <= 0 or result.mutation_score >= min_score:
        return None
    surviving = [
        f"L{m.line_no}: {m.mutation_description}"
        for m in result.mutation_details
        if not m.killed
    ]
    pct = round(min_score * 100)
    return (
        f"Mutation testing coverage below {pct}% "
        f"({result.mutants_killed}/{result.mutants_total} killed). "
        f"Add/strengthen assertions in test_file_content to catch surviving mutants: {surviving}"
    )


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
            check=False,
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


def _compute_line_offsets(source: str) -> tuple[list[str], list[int]]:
    """Return (lines_with_endings, char_start_offset_per_line)."""
    lines = source.splitlines(keepends=True)
    offsets: list[int] = []
    pos = 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln)
    return lines, offsets


def _ast_span_to_chars(
    lines: list[str],
    line_offsets: list[int],
    node: ast.AST,
) -> tuple[int, int] | None:
    """Convert AST (lineno, col_offset, end_lineno, end_col_offset) to character offsets."""
    lineno = getattr(node, "lineno", None)
    col = getattr(node, "col_offset", None)
    end_lineno = getattr(node, "end_lineno", None)
    end_col = getattr(node, "end_col_offset", None)
    if lineno is None or col is None or end_lineno is None or end_col is None:
        return None
    if lineno < 1 or end_lineno > len(lines):
        return None
    start_line_bytes = lines[lineno - 1].encode("utf-8")
    end_line_bytes = lines[end_lineno - 1].encode("utf-8")
    start_char = line_offsets[lineno - 1] + len(start_line_bytes[:col].decode("utf-8", errors="ignore"))
    end_char = line_offsets[end_lineno - 1] + len(end_line_bytes[:end_col].decode("utf-8", errors="ignore"))
    return start_char, end_char


_COMPARE_INVERSIONS: dict[type[ast.cmpop], tuple[str, str]] = {
    ast.Eq: ("!=", "Flip comparison '==' to '!='"),
    ast.NotEq: ("==", "Flip comparison '!=' to '=='"),
    ast.Is: ("is not", "Flip identity 'is' to 'is not'"),
    ast.IsNot: ("is", "Flip identity 'is not' to 'is'"),
    ast.Lt: (">=", "Flip comparison '<' to '>='"),
    ast.LtE: (">", "Flip comparison '<=' to '>'"),
    ast.Gt: ("<=", "Flip comparison '>' to '<='"),
    ast.GtE: ("<", "Flip comparison '>=' to '<'"),
    ast.In: ("not in", "Flip membership 'in' to 'not in'"),
    ast.NotIn: ("in", "Flip membership 'not in' to 'in'"),
}


def generate_ast_mutants(
    source: str,
    rel_path: str,
    target_lines: set[int],
) -> list[_SourceMutant]:
    """Generate targeted AST mutations touching lines introduced/modified by the patch."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    lines, line_offsets = _compute_line_offsets(source)
    mutants: list[_SourceMutant] = []
    seen_spans: set[tuple[int, int, str]] = set()

    def _add(node: ast.AST, repl: str, desc: str) -> None:
        span = _ast_span_to_chars(lines, line_offsets, node)
        if span is None:
            return
        start, end = span
        if source[start:end] == repl:
            return
        key = (start, end, repl)
        if key not in seen_spans:
            seen_spans.add(key)
            mutants.append(
                _SourceMutant(
                    file_path=rel_path,
                    line_no=getattr(node, "lineno", 0),
                    start_char=start,
                    end_char=end,
                    replacement=repl,
                    description=desc,
                )
            )

    # Identify function/method body nodes so we do not mutate signature defaults unless intended.
    body_node_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for stmt in node.body:
                for sub in ast.walk(stmt):
                    body_node_ids.add(id(sub))

    for node in ast.walk(tree):
        lineno = getattr(node, "lineno", None)
        if lineno is None or lineno not in target_lines:
            continue
        if id(node) not in body_node_ids:
            continue

        if isinstance(node, ast.If):
            _add(node.test, "False", "Force conditional branch to False")
            _add(node.test, "True", "Force conditional branch to True")
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
            op_type = type(node.ops[0])
            if op_type in _COMPARE_INVERSIONS:
                inv_op, desc = _COMPARE_INVERSIONS[op_type]
                left_src = ast.get_source_segment(source, node.left)
                right_src = ast.get_source_segment(source, node.comparators[0])
                if left_src and right_src:
                    _add(node, f"{left_src} {inv_op} {right_src}", desc)
        elif isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                parts = [ast.get_source_segment(source, v) for v in node.values]
                if all(parts):
                    _add(node, " or ".join(p for p in parts if p), "Mutate boolean 'and' to 'or'")
            elif isinstance(node.op, ast.Or):
                parts = [ast.get_source_segment(source, v) for v in node.values]
                if all(parts):
                    _add(node, " and ".join(p for p in parts if p), "Mutate boolean 'or' to 'and'")
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            inner = ast.get_source_segment(source, node.operand)
            if inner:
                _add(node, inner, "Remove unary 'not'")
        elif isinstance(node, ast.Return) and node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                _add(node, "return None", "Replace return value with None")
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                _add(node, str(not node.value), f"Flip boolean {node.value} to {not node.value}")
            elif isinstance(node.value, int) and not isinstance(node.value, bool):
                _add(node, str(node.value + 1), f"Perturb integer constant {node.value} -> {node.value + 1}")
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            _add(node, "pass", "Delete standalone call statement")

    # Prioritize semantic logic mutations before broad branch overrides for richer variety.
    priority = {
        "Flip comparison": 0,
        "Flip identity": 0,
        "Flip membership": 0,
        "Mutate boolean": 1,
        "Remove unary": 1,
        "Replace return": 2,
        "Flip boolean": 2,
        "Perturb integer": 3,
        "Delete standalone": 3,
        "Force conditional": 4,
    }

    def _rank(m: _SourceMutant) -> tuple[int, int]:
        for prefix, p in priority.items():
            if m.description.startswith(prefix):
                return (p, m.line_no)
        return (5, m.line_no)

    mutants.sort(key=_rank)
    return mutants


def run_mutation_testing(
    worktree: Path,
    patch_diff: str,
    test_file_rel: str,
    *,
    max_mutants: int = 6,
    python_exe: str | None = None,
) -> list[MutationResult]:
    """Inject AST mutants in changed Python lines and verify fail_to_pass tests catch them."""
    changed_map = _extract_changed_lines(patch_diff)
    candidates: list[_SourceMutant] = []

    for rel_path, line_nos in changed_map.items():
        if not rel_path.endswith(".py") or not rel_path.startswith("src/"):
            continue
        file_path = worktree / rel_path
        if not file_path.is_file():
            continue
        source = file_path.read_text(encoding="utf-8")
        candidates.extend(generate_ast_mutants(source, rel_path, line_nos))

    results: list[MutationResult] = []
    for idx, mutant in enumerate(candidates[:max_mutants], start=1):
        file_path = worktree / mutant.file_path
        saved = file_path.read_text(encoding="utf-8")
        mutated = (
            saved[: mutant.start_char]
            + mutant.replacement
            + saved[mutant.end_char :]
        )
        file_path.write_text(mutated, encoding="utf-8", newline="\n")
        try:
            # Verify mutated file still parses cleanly; syntax errors shouldn't count as semantic kills.
            try:
                ast.parse(mutated)
            except SyntaxError:
                continue

            passed, failed, _ = _run_pytest_targets(
                worktree, [test_file_rel], python_exe=python_exe
            )
            total = len(passed) + len(failed)
            results.append(
                MutationResult(
                    mutant_id=f"M{idx}",
                    file_path=mutant.file_path,
                    line_no=mutant.line_no,
                    mutation_description=mutant.description,
                    killed=len(failed) > 0,
                    failing_tests=len(failed),
                    total_f2p_tests=total,
                )
            )
        finally:
            file_path.write_text(saved, encoding="utf-8", newline="\n")

    return results


def run_static_checks(
    worktree: Path,
    patch_diff: str,
    test_file_rel: str,
    *,
    python_exe: str | None = None,
) -> list[str]:
    """Verify syntax, critical ruff rules, and strict mypy on modified source files."""
    errors: list[str] = []
    changed_src = sorted(
        rel for rel in _extract_changed_lines(patch_diff) if rel.endswith(".py")
    )
    files_to_check = set(changed_src)
    files_to_check.add(test_file_rel)

    for rel in sorted(files_to_check):
        if not rel.endswith(".py"):
            continue
        path = worktree / rel
        if not path.is_file():
            continue
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"Static compile error in {rel}: {exc}")

    if errors:
        return errors

    scripts_dir = Path(python_exe or sys.executable).parent
    ruff_exe = shutil.which("ruff") or (
        str(scripts_dir / "ruff.exe") if (scripts_dir / "ruff.exe").is_file() else None
    )
    if ruff_exe and changed_src:
        ruff_proc = subprocess.run(
            [ruff_exe, "check", "--select=E9,F,B", *changed_src],
            cwd=str(worktree),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if ruff_proc.returncode != 0:
            errors.append(f"Ruff lint error in modified files:\n{ruff_proc.stdout.strip()}")

    mypy_exe = shutil.which("mypy") or (
        str(scripts_dir / "mypy.exe") if (scripts_dir / "mypy.exe").is_file() else None
    )
    if mypy_exe and any(rel.startswith("src/") for rel in changed_src):
        mypy_proc = subprocess.run(
            [mypy_exe, "--platform", "linux", "src"],
            cwd=str(worktree),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if mypy_proc.returncode != 0:
            errors.append(f"Mypy strict type error:\n{mypy_proc.stdout.strip()[:1200]}")

    return errors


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
    max_mutants: int = 6,
    python_exe: str | None = None,
) -> tuple[SandboxCheckResult, str]:
    """Verify baseline (`nop`), oracle (`patch`), static checks, and AST mutation testing.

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
        f2p_pass, f2p_fail, _f2p_out = _run_pytest_targets(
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

        # 2. Apply oracle patch, run static check, and fast-check fail_to_pass tests.
        patch_file = wt / ".clickforge_oracle.patch"
        patch_file.write_text(patch_diff.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        apply_proc = subprocess.run(
            ["git", "-C", str(wt), "apply", str(patch_file)],
            check=False,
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

        static_errs = run_static_checks(
            wt, patch_diff, test_file_rel, python_exe=python_exe
        )
        if static_errs:
            msg = "\n".join(static_errs)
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

        # 4. AST Mutation testing (only if oracle tests passed cleanly).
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
