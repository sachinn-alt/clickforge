"""Multi-subsystem feature diversity planner powered by Google Gemini."""

from __future__ import annotations

import json
import re
from typing import Iterable

from pydantic import BaseModel, Field

from task_factory.llm_client import generate_structured
from task_factory.models import ClickSubsystem, FeatureIdea, RepoContext


class PlannedFeatureBatch(BaseModel):
    """Structured batch of feature ideas returned by Gemini."""

    ideas: list[FeatureIdea] = Field(..., min_length=1)


def _format_repo_context_for_prompt(ctx: RepoContext) -> str:
    module_lines = []
    for mod in ctx.modules:
        cls_str = " | ".join(mod.classes) if mod.classes else "none"
        fn_str = ", ".join(mod.functions) if mod.functions else "none"
        module_lines.append(
            f"- {mod.rel_path} ({mod.line_count}L):\n  classes: [{cls_str}]\n  funcs: [{fn_str}]"
        )
    recent = "\n".join(f"  * {s}" for s in ctx.recent_commit_subjects[:15])
    return (
        f"Repository: {ctx.repo_name} ({ctx.repo_url})\n"
        f"Baseline ref/commit: {ctx.base_ref} @ {ctx.base_commit}\n"
        f"Baseline passing tests: {ctx.baseline_passed}\n\n"
        f"Public modules (exact existing classes, __init__ params, methods, functions):\n"
        + "\n".join(module_lines)
        + "\n\n"
        f"Recent commit subjects (avoid duplicating already-landed features):\n{recent}"
    )


def _tokenize(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9_]+", text.lower())
        if len(tok) > 2
    }


def audit_diversity(ideas: Iterable[FeatureIdea], expected_count: int) -> list[str]:
    """Validate that planned tasks are substantively distinct across subsystems and rules.

    Returns a list of violation descriptions (empty if all diversity checks pass).
    """
    idea_list = list(ideas)
    violations: list[str] = []

    if len(idea_list) < expected_count:
        violations.append(
            f"Expected {expected_count} tasks, got {len(idea_list)}."
        )

    seen_ids: set[str] = set()
    seen_subsystems: set[ClickSubsystem] = set()
    for idea in idea_list:
        if idea.task_id in seen_ids:
            violations.append(f"Duplicate task_id: {idea.task_id}")
        seen_ids.add(idea.task_id)

        if idea.subsystem in seen_subsystems:
            violations.append(
                f"Duplicate subsystem {idea.subsystem.value!r} in task {idea.task_id!r}; "
                "each task must target a distinct Click subsystem."
            )
        seen_subsystems.add(idea.subsystem)

    # Pairwise behavioral similarity guard to prevent superficial rewordings.
    for i in range(len(idea_list)):
        for j in range(i + 1, len(idea_list)):
            a, b = idea_list[i], idea_list[j]
            toks_a = _tokenize(a.summary + " " + " ".join(a.behavioral_rules))
            toks_b = _tokenize(b.summary + " " + " ".join(b.behavioral_rules))
            if not toks_a or not toks_b:
                continue
            jaccard = len(toks_a & toks_b) / len(toks_a | toks_b)
            if jaccard > 0.45:
                violations.append(
                    f"Tasks {a.task_id!r} and {b.task_id!r} have high rule overlap "
                    f"(Jaccard={jaccard:.2f} > 0.45)."
                )

    return violations


def plan_diverse_features(
    ctx: RepoContext,
    *,
    api_key: str,
    model: str = "gemini-3.8-flash",
    num_tasks: int = 5,
) -> list[FeatureIdea]:
    """Use Google Gemini to plan `num_tasks` orthogonal feature-development tasks."""
    repo_summary = _format_repo_context_for_prompt(ctx)

    subsystems = ", ".join(s.value for s in ClickSubsystem)
    prompt = f"""You are designing benchmark feature-development tasks for {ctx.repo_name}.

{repo_summary}

Generate exactly {num_tasks} SUBSTANTIVELY DIFFERENT feature-development task proposals.
Hard requirements:
1. Every task MUST represent a NEW feature or an intentional change/extension to existing public behavior. NO bug fixes!
2. Each task MUST target a DIFFERENT Click subsystem from: [{subsystems}].
3. Each task MUST differ in behavioral rules, public API surface, and user interactions (not reworded variants).
4. Keep each feature realistic, self-contained, testable with `pytest` and `click.testing.CliRunner`, and requiring NO external network access or OS-specific privileges (must work identically on Linux and Windows).
5. Features must NOT already exist in Click {ctx.base_ref}. Carefully inspect the listed classes, `__init__` parameters, methods, and functions above — NEVER propose a parameter or method that already exists (for example, `HelpFormatter.indentation` or `OptionParser.allow_interspersed_args` already exist!).
6. Target files must be real existing paths under `src/click/`. Prefer cleanly modular targets (`termui.py`, `utils.py`, `testing.py`, `shell_completion.py`, `formatting.py`, `types.py`, `parser.py`, `decorators.py`, or `Context` in `core.py`) and avoid fragile features that require `typing.get_type_hints()` over local closures or modifying huge multi-line `Option.__init__` signatures.
7. Keep scope focused so a clean implementation modifies 1-2 source files and can be thoroughly tested with 4-7 deterministic pytest cases.
"""

    feedback = ""
    for attempt in range(3):
        full_prompt = prompt if not feedback else f"{prompt}\n\nFix these diversity issues from your previous attempt:\n{feedback}"
        batch, used_model = generate_structured(
            api_key=api_key,
            model=model,
            prompt=full_prompt,
            response_schema=PlannedFeatureBatch,
            temperature=0.4 if attempt == 0 else 0.2,
        )
        ideas = batch.ideas[:num_tasks]
        violations = audit_diversity(ideas, expected_count=num_tasks)
        if not violations:
            return ideas
        feedback = "\n".join(f"- {v}" for v in violations)

    raise RuntimeError(
        f"Failed to plan {num_tasks} sufficiently diverse features after 3 attempts:\n{feedback}"
    )


def plan_replacement_feature(
    ctx: RepoContext,
    *,
    api_key: str,
    model: str,
    rejected_ideas: list[FeatureIdea],
    accepted_ideas: list[FeatureIdea],
) -> FeatureIdea:
    """Plan a single fresh orthogonal FeatureIdea when a previous candidate failed synthesis."""
    used_subsystems = {i.subsystem for i in accepted_ideas}
    available = [s.value for s in ClickSubsystem if s not in used_subsystems]
    if not available:
        available = [s.value for s in ClickSubsystem]

    accepted_txt = "\n".join(
        f"- {i.task_id} [{i.subsystem.value}]: {i.summary}" for i in accepted_ideas
    ) or "none"
    rejected_txt = "\n".join(
        f"- {i.task_id} [{i.subsystem.value}]: {i.title}" for i in rejected_ideas
    ) or "none"
    repo_summary = _format_repo_context_for_prompt(ctx)

    prompt = f"""{repo_summary}

We need ONE replacement feature-development task for {ctx.repo_name} ({ctx.base_ref}).

Already accepted tasks (DO NOT overlap with these subsystems or behaviors):
{accepted_txt}

Rejected/intractable candidates (DO NOT repeat these):
{rejected_txt}

Allowed subsystems for this replacement: [{', '.join(available)}].

Hard requirements:
1. Must be a realistic NEW feature or public behavior extension (NO bug fixes, NO already-existing Click features).
2. Choose a clean, self-contained feature in one of the allowed subsystems (e.g., `termui.py`, `utils.py`, `testing.py`, `shell_completion.py`, `parser.py`, `decorators.py`, or a `Context` method in `core.py`).
3. Avoid `typing.get_type_hints()` reflection over local closures and avoid altering 40-line `Option.__init__` signatures.
4. Ensure deterministic behavior across Linux and Windows with zero network access.
"""
    feedback = ""
    for attempt in range(3):
        full_prompt = prompt if not feedback else f"{prompt}\n\nFix:\n{feedback}"
        idea, _ = generate_structured(
            api_key=api_key,
            model=model,
            prompt=full_prompt,
            response_schema=FeatureIdea,
            temperature=0.4 if attempt == 0 else 0.2,
        )
        combined = accepted_ideas + [idea]
        violations = audit_diversity(combined, expected_count=len(combined))
        if idea.task_id not in {r.task_id for r in rejected_ideas} and not violations:
            return idea
        feedback = "\n".join(violations) or f"Avoid repeating task_id {idea.task_id}"

    raise RuntimeError(f"Failed to plan valid replacement feature: {feedback}")
