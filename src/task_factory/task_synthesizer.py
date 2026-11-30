"""Gemini-powered task synthesis and iterative verification-repair loop."""

from __future__ import annotations

from pathlib import Path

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
    temporary_worktree,
    verify_task_in_worktree,
)


def _read_relevant_sources(repo_dir: Path, target_files: list[str], max_chars: int = 200000) -> str:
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
        if rel == "src/click/core.py" and auto_core:
            lines = content.splitlines()
            excerpt = (
                lines[955:1140]
                + ["", "# ... [middle omitted for brevity] ...", ""]
                + lines[1668:2145]
            )
            content = "\n".join(excerpt) + "\n"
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
1. `instruction_md`: A crystal-clear, unambiguous Markdown requirement specification for an AI coding agent working in `/app`.
   - Describe all new parameters/APIs, exact behavior, defaults, edge cases, and error conditions.
   - Include concrete usage examples.
   - DO NOT mention test file names, Harbor, or patch details.
2. `edits`: A list of exact `SearchReplaceEdit` objects against files in `src/click/`.
   - `search` MUST match an exact contiguous substring in the file shown above (unique match).
   - Keep code idiomatic to Click (type annotations using `import typing as t`, Python >= 3.10, backward-compatible defaults so NO existing tests break!).
   - If your feature adds a new top-level `click.X` symbol or class, also export it in `src/click/__init__.py` (or import it directly from its submodule in tests).
   - If your feature extends a decorator AND changes `Group`/`Command` runtime behavior, edit BOTH `src/click/decorators.py` and `src/click/core.py`.
3. `test_file_path`: MUST be exactly `{test_file_rel}`.
4. `test_file_content`: A standalone pytest file testing ONLY the new feature thoroughly (5 to 8 test functions covering happy paths, edge cases, error handling, and CLI invocation via `click.testing.CliRunner` or the `runner` pytest fixture from `tests/conftest.py`).
   - All tests MUST FAIL on unmodified Click {ctx.base_ref} and ALL MUST PASS once `edits` are applied.
   - Make sure assertions match the EXACT error messages, return values, and behavior implemented in `edits`.
   - Note: Click's `@command` / `@group` decorators strip trailing `_command`, `_cmd`, `_group`, `_grp` from function names (e.g. `def run_cmd()` becomes `"run"`). Name test functions clearly (e.g. `def deploy()`) or pass an explicit command name string.
   - Do not use external network access or OS-specific calls.
5. `fail_to_pass_tests`: List of exact pytest node IDs in `{test_file_rel}`, e.g. `"{test_file_rel}::test_..."` (one for each test function).
"""
    if repair_feedback:
        prompt += (
            "\n\nPREVIOUS ATTEMPT FAILED VERIFICATION. Fix the implementation and/or tests "
            "based on this exact error output:\n"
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
    return payload


def synthesize_and_verify_task(
    ctx: RepoContext,
    idea: FeatureIdea,
    *,
    api_key: str,
    model: str = "gemini-3.8-flash",
    max_repair_attempts: int = 3,
    run_regression: bool = True,
    run_mutations: bool = True,
    max_mutants: int = 5,
    python_exe: str | None = None,
    initial_feedback: str = "",
) -> tuple[SynthesizedTaskPayload, str, SandboxCheckResult, int]:
    """Synthesize a task with Gemini and run the verify-and-repair loop.

    Returns:
        (payload, patch_diff, verification_result, repair_attempts_used)
    """
    repo_dir = Path(ctx.local_path)
    source_context = _read_relevant_sources(repo_dir, idea.target_files)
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
        last_result = result
        if (
            not result.errors
            and result.baseline_reward == 0.0
            and result.baseline_f2p_passed == 0
            and result.baseline_f2p_failed > 0
            and result.baseline_p2p_failed == 0
            and result.oracle_reward == 1.0
            and result.oracle_f2p_failed == 0
            and result.oracle_p2p_failed == 0
        ):
            return payload, patch_diff, result, attempt

        feedback = (
            f"Verification error:\n{diag}\n\n"
            f"Previous patch_diff:\n{patch_diff[:4000]}\n\n"
            f"Previous test_file_content:\n{payload.test_file_content[:4000]}"
        )

    assert last_payload is not None and last_result is not None
    return last_payload, last_patch, last_result, max_repair_attempts
