"""Gemini-powered task synthesis and iterative verification-repair loop."""

from __future__ import annotations

import ast
from pathlib import Path

from pydantic import BaseModel, Field

from task_factory.llm_client import generate_structured
from task_factory.models import (
    FeatureIdea,
    RepoContext,
    SandboxCheckResult,
    SynthesizedTaskPayload,
)
from task_factory.sandbox_verifier import (
    EditApplicationError,
    apply_edits_and_diff,
    check_mutation_threshold,
    temporary_worktree,
    verify_task_in_worktree,
)

REQUIRED_INSTRUCTION_SECTIONS = (
    "## Overview",
    "## Public API",
    "## Behavioral Requirements",
    "## Edge Cases",
    "## Examples",
)


def validate_instruction_spec(instruction_md: str) -> list[str]:
    """Validate that instruction.md is well-structured, thorough, and spoiler-free."""
    issues: list[str] = []
    stripped = instruction_md.strip()
    if len(stripped) < 250:
        issues.append(
            f"instruction_md is too brief ({len(stripped)} chars < 250); write a thorough multi-section specification."
        )
    lower = stripped.lower()
    for heading in REQUIRED_INSTRUCTION_SECTIONS:
        if heading.lower() not in lower:
            issues.append(f"instruction_md is missing required section heading: '{heading}'")
    for forbidden in ("fail_to_pass", "pass_to_pass", "solve.sh", "patch.diff", "test_feature_"):
        if forbidden in lower:
            issues.append(f"instruction_md contains forbidden benchmark spoiler term: {forbidden!r}")
    return issues


def sync_fail_to_pass_ids(test_file_path: str, test_file_content: str, provided: list[str]) -> list[str]:
    """Ensure fail_to_pass node IDs match all top-level test_* functions in test_file_content."""
    discovered: list[str] = []
    try:
        tree = ast.parse(test_file_content)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                discovered.append(f"{test_file_path}::{node.name}")
    except SyntaxError:
        return provided
    return discovered if discovered else provided


def extract_relevant_core_sections(core_text: str, query_text: str) -> str:
    """Extract imports plus relevant AST class definitions from large core.py files."""
    try:
        tree = ast.parse(core_text)
    except SyntaxError:
        return core_text[:55000]

    lines = core_text.splitlines()
    lower = query_text.lower()
    # Always keep top imports/constants up to the first class definition.
    first_class_line = min(
        (n.lineno for n in tree.body if isinstance(n, ast.ClassDef)),
        default=120,
    )
    chunks: list[str] = ["\n".join(lines[: first_class_line - 1])]

    class_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    selected_names: set[str] = set()
    if any(k in lower for k in ("context", "cleanup", "close", "resource", "exit")):
        selected_names.add("Context")
    if any(k in lower for k in ("command", "group", "alias", "decorator", "invoke", "resolve")):
        selected_names.update({"Command", "Group"})
    if any(k in lower for k in ("parameter", "option", "argument", "parser", "grouping", "delimiter", "type", "annotation")):
        selected_names.update({"Command", "Parameter", "Option", "Argument"})

    if not selected_names:
        selected_names = {"Context", "Command", "Group", "Parameter"}

    for node in class_nodes:
        if node.name in selected_names and node.end_lineno is not None:
            chunks.append(f"# --- class {node.name} ---")
            chunks.append("\n".join(lines[node.lineno - 1 : node.end_lineno]))

    return "\n\n".join(chunks) + "\n"


class SpecAlignmentReport(BaseModel):
    """Audit verifying instruction.md covers every tested contract without spoilers."""

    aligned: bool
    gaps: list[str] = Field(default_factory=list)
    refined_instruction_md: str = ""


def audit_spec_alignment(
    *,
    api_key: str,
    model: str,
    instruction_md: str,
    test_file_content: str,
    patch_diff: str,
) -> str:
    """Ensure instruction.md unambiguously documents every parameter, behavior, and error tested."""
    prompt = f"""Audit the benchmark feature specification (`instruction_md`) against the evaluation tests (`test_file_content`) and reference diff (`patch_diff`).

Your goal: verify that a blind coding engineer reading ONLY `instruction_md` knows EVERY public class/function/parameter name, default value, export path (`click.X` vs submodule), behavioral flag (e.g., `ordered=False`), edge case (e.g., `min=None`), and exact exception type / error message phrase asserted in `test_file_content`.

Rules:
- If `instruction_md` already specifies everything clearly, set `aligned=true` and leave `refined_instruction_md` empty.
- If ANY detail tested in `test_file_content` is omitted or ambiguous in `instruction_md`, set `aligned=false`, list the gaps, and output an improved `refined_instruction_md` keeping all 5 required headings (`# Title`, `## Overview`, `## Public API`, `## Behavioral Requirements`, `## Edge Cases & Error Handling`, `## Examples`).
- NEVER mention test file names, test function names, Harbor, `fail_to_pass`, `pass_to_pass`, or `patch.diff` inside `refined_instruction_md`.

=== CURRENT instruction_md ===
{instruction_md}

=== test_file_content ===
{test_file_content}

=== patch_diff (for parameter/export verification) ===
{patch_diff[:4000]}
"""
    try:
        report, _ = generate_structured(
            api_key=api_key,
            model=model,
            prompt=prompt,
            response_schema=SpecAlignmentReport,
            temperature=0.1,
        )
    except Exception:  # noqa: BLE001
        return instruction_md

    if not report.aligned and report.refined_instruction_md.strip():
        candidate = report.refined_instruction_md.strip()
        if not validate_instruction_spec(candidate):
            return candidate
    return instruction_md


def _read_relevant_sources(
    repo_dir: Path,
    target_files: list[str],
    query_text: str = "",
    max_chars: int = 160000,
) -> str:
    auto_core = "src/click/decorators.py" in target_files and "src/click/core.py" not in target_files
    expanded = list(target_files)
    if auto_core:
        expanded.append("src/click/core.py")
    if "src/click/__init__.py" not in expanded:
        expanded.append("src/click/__init__.py")

    sections: list[str] = []
    used = 0
    for rel in expanded:
        p = repo_dir / rel.lstrip("/")
        if not p.is_file():
            continue
        content = p.read_text(encoding="utf-8", errors="replace")
        if rel == "src/click/core.py" and len(content) > 60000:
            content = extract_relevant_core_sections(content, query_text)
        elif used + len(content) > max_chars:
            content = content[: max(4000, max_chars - used)] + "\n# ... [truncated]\n"
        sections.append(f"=== {rel} ===\n{content}")
        used += len(content)
        if used >= max_chars:
            break
    return "\n\n".join(sections)


def _find_sample_test(repo_dir: Path, subsystem: str) -> str:
    candidates = [
        repo_dir / "tests" / f"test_{subsystem}.py",
        repo_dir / "tests" / "test_basic.py",
        repo_dir / "tests" / "test_options.py",
    ]
    for c in candidates:
        if c.is_file():
            txt = c.read_text(encoding="utf-8", errors="replace")
            return f"=== {c.relative_to(repo_dir).as_posix()} (reference style) ===\n{txt[:6000]}"
    return ""


def _synthesize_payload(
    api_key: str,
    model: str,
    ctx: RepoContext,
    idea: FeatureIdea,
    source_context: str,
    test_style_context: str,
    repair_feedback: str = "",
) -> SynthesizedTaskPayload:
    test_file_rel = f"tests/test_feature_{idea.task_id.replace('-', '_')}.py"

    prompt = f"""You are building a Harbor v0.25.x feature-development benchmark task for {ctx.repo_name} ({ctx.base_ref} @ {ctx.base_commit}).

Feature specification to implement:
- task_id: {idea.task_id}
- title: {idea.title}
- subsystem: {idea.subsystem.value}
- feature_axis: {idea.feature_axis}
- summary: {idea.summary}
- behavioral_rules:
{chr(10).join(f"  - {r}" for r in idea.behavioral_rules)}

Target source files:
{source_context}

{test_style_context}

Produce a complete task package payload matching the JSON schema:
1. `instruction_md`: A thorough, self-contained Markdown specification for an AI coding agent working in `/app`.
   - MUST include these exact Markdown headings:
     `# <Feature Title>`
     `## Overview`
     `## Public API`
     `## Behavioral Requirements`
     `## Edge Cases & Error Handling`
     `## Examples`
   - Explicitly specify exact class/method/parameter names, module exports (e.g., `click.<Symbol>` vs `click.<module>.<Symbol>`), default values, return types, exact exception types and key error message phrases tested, and edge cases so a blind coding agent can implement the feature unambiguously.
   - DO NOT mention test file names, Harbor, `fail_to_pass`, `pass_to_pass`, `solve.sh`, or patch details.
2. `edits`: A list of exact `SearchReplaceEdit` objects against files in `src/click/`.
   - Keep each `search` block SHORT and VERBATIM (3 to 8 contiguous lines copied directly from the source above; never paraphrase or reorder parameter lists).
   - Keep code idiomatic to Click (type annotations using `import typing as t`, Python >= 3.10, backward-compatible defaults so NO existing tests break!).
   - If your feature adds a new top-level `click.X` symbol or class, also export it in `src/click/__init__.py` (or import it directly from its submodule in tests).
   - If your feature extends a decorator AND changes `Group`/`Command` runtime behavior, edit BOTH `src/click/decorators.py` and `src/click/core.py`.
3. `test_file_path`: MUST be exactly `{test_file_rel}`.
4. `test_file_content`: A standalone pytest file testing ONLY the new feature thoroughly (4 to 7 test functions covering happy paths, edge cases, error handling, and CLI invocation via `click.testing.CliRunner` or the `runner` pytest fixture from `tests/conftest.py`).
   - EVERY test function MUST exercise the new feature (passing new parameters/calling new methods) so ALL tests FAIL on unmodified Click {ctx.base_ref} and ALL PASS once `edits` are applied.
   - Note: `with click.Context(cli):` alone does NOT run `cli`! Either call `CliRunner().invoke(cli, ...)` or call `ctx.new_method(...)` directly on `ctx`.
   - Make sure assertions match the EXACT error messages, return values, and behavior implemented in `edits` AND specified in `instruction_md`.
   - Note: Click's `@command` / `@group` decorators strip trailing `_command`, `_cmd`, `_group`, `_grp` from function names (e.g. `def run_cmd()` becomes `"run"`). Name test functions clearly (e.g. `def deploy()`) or pass an explicit command name string.
   - Do not use external network access or OS-specific calls.
5. `fail_to_pass_tests`: List of exact pytest node IDs in `{test_file_rel}`, e.g. `"{test_file_rel}::test_..."` (one for each test function).
"""
    if repair_feedback:
        prompt += (
            "\n\nPREVIOUS ATTEMPT FAILED VERIFICATION. Fix the implementation, instruction_md, and/or tests "
            "based on this exact feedback:\n"
            f"{repair_feedback[:6000]}"
        )

    payload, _ = generate_structured(
        api_key=api_key,
        model=model,
        prompt=prompt,
        response_schema=SynthesizedTaskPayload,
        temperature=0.2,
    )
    payload.test_file_path = test_file_rel
    payload.fail_to_pass_tests = sync_fail_to_pass_ids(
        test_file_rel, payload.test_file_content, payload.fail_to_pass_tests
    )
    return payload


def synthesize_and_verify_task(
    ctx: RepoContext,
    idea: FeatureIdea,
    *,
    api_key: str,
    model: str = "gemini-3.5-flash-lite",
    max_repair_attempts: int = 3,
    run_regression: bool = True,
    run_mutations: bool = True,
    max_mutants: int = 6,
    python_exe: str | None = None,
    initial_feedback: str = "",
) -> tuple[SynthesizedTaskPayload, str, SandboxCheckResult, int]:
    """Synthesize a task with Gemini and run the verify-and-repair loop.

    Returns:
        (payload, patch_diff, verification_result, repair_attempts_used)
    """
    repo_dir = Path(ctx.local_path)
    query = f"{idea.title} {idea.summary} {' '.join(idea.behavioral_rules)}"
    source_context = _read_relevant_sources(repo_dir, idea.target_files, query_text=query)
    test_style_context = _find_sample_test(repo_dir, idea.subsystem.value)

    feedback = initial_feedback
    last_payload: SynthesizedTaskPayload | None = None
    last_patch = ""
    last_result: SandboxCheckResult | None = None

    for attempt in range(max_repair_attempts + 1):
        payload = _synthesize_payload(
            api_key,
            model,
            ctx,
            idea,
            source_context,
            test_style_context,
            repair_feedback=feedback,
        )
        last_payload = payload

        spec_issues = validate_instruction_spec(payload.instruction_md)
        if spec_issues:
            feedback = "Specification quality check failed:\n" + "\n".join(
                f"- {issue}" for issue in spec_issues
            )
            last_result = SandboxCheckResult(task_id=idea.task_id, errors=spec_issues)
            continue

        try:
            with temporary_worktree(repo_dir, ctx.base_commit) as wt:
                patch_diff = apply_edits_and_diff(wt, payload.edits)
                last_patch = patch_diff
        except EditApplicationError as exc:
            feedback = f"Edit application error:\n{exc}"
            last_result = SandboxCheckResult(task_id=idea.task_id, errors=[feedback])
            continue

        result, diag = verify_task_in_worktree(
            repo_dir,
            ctx.base_commit,
            idea.task_id,
            patch_diff,
            payload.test_file_path,
            payload.test_file_content,
            run_regression=run_regression,
            run_mutations=run_mutations,
            max_mutants=max_mutants,
            python_exe=python_exe,
        )
        mut_msg = check_mutation_threshold(result, min_score=0.85) if run_mutations else None
        if mut_msg is not None:
            result.errors.append(mut_msg)
            diag = f"{diag}\n\n{mut_msg}".strip()

        last_result = result
        if result.baseline_reward == 0.0 and result.oracle_reward == 1.0 and not result.errors:
            payload.instruction_md = audit_spec_alignment(
                api_key=api_key,
                model=model,
                instruction_md=payload.instruction_md,
                test_file_content=payload.test_file_content,
                patch_diff=patch_diff,
            )
            return payload, patch_diff, result, attempt

        feedback = (
            f"Verification error:\n{diag}\n\n"
            f"Previous patch_diff:\n{patch_diff[:4000]}\n\n"
            f"Previous test_file_content:\n{payload.test_file_content[:4000]}"
        )

    assert last_payload is not None and last_result is not None
    return last_payload, last_patch, last_result, max_repair_attempts
