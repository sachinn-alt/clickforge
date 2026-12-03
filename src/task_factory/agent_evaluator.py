"""Blind coding-agent solvability evaluator for generated Harbor tasks."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from task_factory.llm_client import generate_structured
from task_factory.models import RepoContext, SearchReplaceEdit
from task_factory.sandbox_verifier import (
    EditApplicationError,
    _run_pytest_targets,
    apply_edits_and_diff,
    compute_harbor_reward,
    temporary_worktree,
)
from task_factory.task_synthesizer import extract_relevant_core_sections


class BlindAgentSolution(BaseModel):
    """Patch edits produced by a coding agent seeing ONLY instruction.md."""

    reasoning: str = ""
    edits: list[SearchReplaceEdit] = Field(..., min_length=1)


def _select_candidate_source_files(instruction_md: str, repo_dir: Path) -> str:
    """Provide relevant Click source modules based ONLY on instruction.md keywords."""
    lower = instruction_md.lower()
    mapping = [
        ("core.py", ("context", "command", "group", "parameter", "option", "argument")),
        ("decorators.py", ("@click", "decorator", "command(", "group(", "option(")),
        ("formatting.py", ("helpformatter", "write_dl", "formatter", "wrap_text")),
        ("parser.py", ("optionparser", "split_arg_string", "parse_args")),
        ("shell_completion.py", ("completion", "shellcomplete", "bash", "zsh", "fish")),
        ("termui.py", ("prompt", "confirm", "progressbar", "echo", "pager", "style")),
        ("_termui_impl.py", ("progressbar", "eta", "progress")),
        ("types.py", ("paramtype", "convert", "choice", "path", "intrange", "floatrange")),
        ("testing.py", ("clirunner", "invoke", "result")),
        ("utils.py", ("echo", "format_filename", "make_str", "lazyfile")),
    ]
    selected: list[str] = ["src/click/__init__.py"]
    for filename, keywords in mapping:
        if any(k in lower for k in keywords):
            rel = f"src/click/{filename}"
            if rel not in selected:
                selected.append(rel)

    if len(selected) == 1:
        selected.extend(["src/click/core.py", "src/click/types.py"])

    sections: list[str] = []
    budget = 140_000
    used = 0
    for rel in selected:
        p = repo_dir / rel
        if not p.is_file():
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        if rel == "src/click/core.py" and len(txt) > 60000:
            txt = extract_relevant_core_sections(txt, instruction_md)
        elif used + len(txt) > budget:
            txt = txt[: max(4000, budget - used)] + "\n# ... [truncated]\n"
        sections.append(f"=== {rel} ===\n{txt}")
        used += len(txt)
        if used >= budget:
            break
    return "\n\n".join(sections)


def evaluate_task_with_blind_agent(
    ctx: RepoContext,
    task_dir: Path,
    *,
    api_key: str,
    model: str = "gemini-3.5-flash-lite",
    python_exe: str | None = None,
    max_edit_retries: int = 3,
) -> tuple[float, int, int, int, str]:
    """Run a blind coding agent given ONLY instruction.md and grade against task tests.

    The agent NEVER sees solution/ or tests/. Returns:
        (reward, f2p_passed, f2p_total, p2p_failed, notes)
    """
    instruction_md = (task_dir / "instruction.md").read_text(encoding="utf-8")
    f2p_nodes = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text(encoding="utf-8"))
    test_rel = f2p_nodes[0].split("::")[0]
    test_src = task_dir / "tests" / Path(test_rel).name
    test_content = test_src.read_text(encoding="utf-8")

    repo_dir = Path(ctx.local_path)
    source_context = _select_candidate_source_files(instruction_md, repo_dir)

    base_prompt = f"""You are a software engineer implementing a feature in {ctx.repo_name} ({ctx.base_ref}).
Read ONLY the specification below and produce exact `SearchReplaceEdit` blocks against `src/click/` files.

=== FEATURE SPECIFICATION (instruction.md) ===
{instruction_md}

=== REPOSITORY SOURCE FILES ===
{source_context}

Requirements:
- Implement the complete specification cleanly and idiomatically for Python >= 3.10.
- Preserve backward compatibility with all existing Click features.
- Keep each `search` block SHORT (4 to 10 contiguous verbatim lines copied directly from the source above, with enough context to match uniquely).
"""

    edit_feedback = ""
    used_model = model
    patch_diff = ""
    solution: BlindAgentSolution | None = None

    with temporary_worktree(repo_dir, ctx.base_commit) as wt:
        for attempt in range(max_edit_retries + 1):
            prompt = base_prompt if not edit_feedback else (
                f"{base_prompt}\n\nYour previous attempt failed:\n{edit_feedback}\n"
                "Fix the `search` block or code/syntax issue cleanly."
            )
            try:
                solution, used_model = generate_structured(
                    api_key=api_key,
                    model=model,
                    prompt=prompt,
                    response_schema=BlindAgentSolution,
                    temperature=0.1,
                )
            except Exception as exc:  # noqa: BLE001
                return 0.0, 0, len(f2p_nodes), 0, f"Blind agent LLM call failed: {exc}"

            try:
                patch_diff = apply_edits_and_diff(wt, solution.edits)
            except EditApplicationError as exc:
                subprocess.run(
                    ["git", "-C", str(wt), "checkout", "--", "."],
                    check=False,
                    capture_output=True,
                )
                edit_feedback = str(exc)
                if attempt == max_edit_retries:
                    return 0.0, 0, len(f2p_nodes), 0, f"Blind agent ({used_model}) edit error: {exc}"
                continue

            # Verify the blind agent's code doesn't break Click's own existing suite / imports
            # before grading; give 1 recovery turn if existing Click tests/imports fail (zero feature-test leakage!).
            p2p_pass, p2p_fail, p2p_out = _run_pytest_targets(
                wt, ["tests"], python_exe=python_exe
            )
            if p2p_fail and attempt < max_edit_retries:
                subprocess.run(
                    ["git", "-C", str(wt), "checkout", "--", "."],
                    check=False,
                    capture_output=True,
                )
                edit_feedback = (
                    f"Existing repository tests/imports failed ({p2p_fail[:5]}):\n{p2p_out[-1500:]}"
                )
                continue
            break

        test_target = wt / test_rel
        test_target.parent.mkdir(parents=True, exist_ok=True)
        test_target.write_text(test_content.replace("\r\n", "\n"), encoding="utf-8", newline="\n")

        f2p_pass, f2p_fail, _ = _run_pytest_targets(
            wt, [test_rel], python_exe=python_exe
        )
        f2p_total = len(f2p_pass) + len(f2p_fail)
        reward = compute_harbor_reward(len(f2p_pass), f2p_total, len(p2p_fail))
        notes = (
            f"model={used_model}; f2p={len(f2p_pass)}/{f2p_total}; "
            f"p2p_passed={len(p2p_pass)}, p2p_failed={len(p2p_fail)}; "
            f"diff_lines={len(patch_diff.splitlines())}"
        )
        if f2p_fail:
            notes += f" | failed={f2p_fail}"
        return reward, len(f2p_pass), f2p_total, len(p2p_fail), notes
