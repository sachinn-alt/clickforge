"""Unit tests for ClickForge Task Factory components."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from task_factory.diversity_planner import audit_diversity
from task_factory.harbor_packager import (
    build_task_toml,
    package_harbor_task,
    validate_harbor_package,
)
from task_factory.models import (
    ClickSubsystem,
    FeatureIdea,
    RepoContext,
    SearchReplaceEdit,
    SynthesizedTaskPayload,
)
from task_factory.repo_analyzer import index_python_modules
from task_factory.sandbox_verifier import (
    EditApplicationError,
    apply_edits_and_diff,
    compute_harbor_reward,
    verify_task_in_worktree,
)


def _sample_ctx(local_path: str = "/tmp/click") -> RepoContext:
    return RepoContext(
        repo_url="https://github.com/pallets/click",
        repo_name="pallets/click",
        local_path=local_path,
        base_ref="8.5.1",
        base_commit="cf19179e8e2fd54c601378cec9e0d21bb12b6fb1",
        pass_to_pass_tests=["tests/test_basic.py::test_ensure_object"],
        baseline_passed=1,
    )


def _sample_idea(task_id: str = "help-json-export", subsystem: ClickSubsystem = ClickSubsystem.FORMATTING) -> FeatureIdea:
    return FeatureIdea(
        task_id=task_id,
        title="Add JSON help formatter export",
        subsystem=subsystem,
        feature_axis="help_output_serialization",
        summary="Support rendering command metadata as structured JSON via HelpFormatter.as_json().",
        target_files=["src/click/formatting.py"],
        behavioral_rules=[
            "Add HelpFormatter.as_json() returning JSON string of recorded sections.",
            "Include command usage, options, and nested sections cleanly.",
        ],
        non_overlap_rationale="Only touches HelpFormatter output serialization.",
    )


def test_audit_diversity_accepts_distinct_subsystems() -> None:
    specs = [
        (
            "context-timeout-hook",
            ClickSubsystem.CORE,
            "lifecycle_hooks",
            "Add Context.on_timeout callback invoked when command exceeds execution deadline.",
            ["Register timer hooks on Context lifecycle.", "Propagate deadline exception cleanly."],
        ),
        (
            "option-env-prefix",
            ClickSubsystem.DECORATORS,
            "decorator_binding",
            "Support group-level auto_envvar_prefix inheritance in @click.option decorators.",
            ["Concatenate parent command env prefix.", "Allow explicit override per decorator."],
        ),
        (
            "help-markdown-table",
            ClickSubsystem.FORMATTING,
            "output_rendering",
            "Render HelpFormatter definition lists as GitHub-flavored Markdown tables.",
            ["Escape pipe characters in option descriptions.", "Align columns to terminal width."],
        ),
        (
            "parser-fuzzy-suggest",
            ClickSubsystem.PARSER,
            "argument_parsing",
            "Suggest closest matching long option names using Damerau-Levenshtein distance.",
            ["Rank unknown flags within edit distance two.", "Skip suggestions when disabled."],
        ),
        (
            "duration-param-type",
            ClickSubsystem.TYPES,
            "type_coercion",
            "Introduce DurationParamType converting human strings like 5m30s into timedelta.",
            ["Parse weeks days hours minutes seconds tokens.", "Raise BadParameter on negative spans."],
        ),
    ]
    ideas = [
        FeatureIdea(
            task_id=tid,
            title=tid.replace("-", " ").title(),
            subsystem=sub,
            feature_axis=axis,
            summary=summary,
            target_files=[f"src/click/{sub.value}.py"],
            behavioral_rules=rules,
            non_overlap_rationale=f"Scoped solely to {sub.value}.",
        )
        for tid, sub, axis, summary, rules in specs
    ]
    assert audit_diversity(ideas, expected_count=5) == []


def test_audit_diversity_rejects_duplicate_subsystem_and_similar_rules() -> None:
    a = _sample_idea("task-a", ClickSubsystem.FORMATTING)
    b = _sample_idea("task-b", ClickSubsystem.FORMATTING)
    violations = audit_diversity([a, b], expected_count=2)
    assert any("Duplicate subsystem" in v for v in violations)
    assert any("high rule overlap" in v for v in violations)


def test_compute_harbor_reward_formula() -> None:
    assert compute_harbor_reward(0, 5, 0) == 0.0
    assert compute_harbor_reward(3, 5, 0) == 0.6
    assert compute_harbor_reward(5, 5, 0) == 1.0
    # Any regression failure forces 0.0 regardless of passing feature tests
    assert compute_harbor_reward(5, 5, 1) == 0.0


def test_harbor_packaging_and_native_validation(tmp_path: Path) -> None:
    ctx = _sample_ctx()
    idea = _sample_idea()
    payload = SynthesizedTaskPayload(
        instruction_md="# Feature: JSON Help Export\nImplement `HelpFormatter.as_json()`.",
        edits=[
            SearchReplaceEdit(
                file_path="src/click/formatting.py",
                search="class HelpFormatter:",
                replace="class HelpFormatter:",
            )
        ],
        test_file_path="tests/test_feature_help_json_export.py",
        test_file_content="def test_one(): assert True\ndef test_two(): assert True\ndef test_three(): assert True\n",
        fail_to_pass_tests=[
            "tests/test_feature_help_json_export.py::test_one",
            "tests/test_feature_help_json_export.py::test_two",
            "tests/test_feature_help_json_export.py::test_three",
        ],
    )
    patch_diff = "diff --git a/src/click/formatting.py b/src/click/formatting.py\n"

    task_dir = package_harbor_task(tmp_path, ctx, idea, payload, patch_diff)
    assert validate_harbor_package(task_dir)
    toml_text = (task_dir / "task.toml").read_text(encoding="utf-8")
    assert ctx.base_commit in toml_text
    assert 'schema_version = "1.4"' in toml_text
    assert "\r\n" not in (task_dir / "solution" / "solve.sh").read_text(encoding="utf-8")
    assert "\r\n" not in (task_dir / "tests" / "test.sh").read_text(encoding="utf-8")

    f2p = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text(encoding="utf-8"))
    assert len(f2p) == 3
    p2p = json.loads((task_dir / "tests" / "pass_to_pass.json").read_text(encoding="utf-8"))
    assert p2p == ctx.pass_to_pass_tests


def test_worktree_verification_and_mutation_testing(tmp_path: Path) -> None:
    # Spin up a minimal local git repo mimicking src/click layout to test
    # edit application, baseline failure, oracle pass, and mutant killing.
    repo = tmp_path / "mini_repo"
    (repo / "src" / "mini").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)
    (repo / "src" / "mini" / "__init__.py").write_text(
        "def greet(name: str) -> str:\n    return f'hi {name}'\n",
        encoding="utf-8",
        newline="\n",
    )
    (repo / "tests" / "test_existing.py").write_text(
        "from mini import greet\n\ndef test_greet():\n    assert greet('world') == 'hi world'\n",
        encoding="utf-8",
        newline="\n",
    )

    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()

    from task_factory.sandbox_verifier import temporary_worktree

    edits = [
        SearchReplaceEdit(
            file_path="src/mini/__init__.py",
            search="def greet(name: str) -> str:\n    return f'hi {name}'",
            replace=(
                "def greet(name: str, excited: bool = False) -> str:\n"
                "    if excited == True:\n"
                "        return f'hi {name}!'\n"
                "    return f'hi {name}'"
            ),
        )
    ]
    with temporary_worktree(repo, commit) as wt:
        patch_diff = apply_edits_and_diff(wt, edits)

    feature_test = (
        "from mini import greet\n\n"
        "def test_excited_true():\n    assert greet('ada', excited=True) == 'hi ada!'\n\n"
        "def test_excited_false():\n    assert greet('ada', excited=False) == 'hi ada'\n"
    )
    res, diag = verify_task_in_worktree(
        repo,
        commit,
        "excited-greet",
        patch_diff,
        "tests/test_feature_excited.py",
        feature_test,
        run_regression=True,
        run_mutations=True,
        max_mutants=3,
    )
    assert res.errors == [], diag
    assert res.baseline_reward == 0.0
    assert res.baseline_f2p_failed == 2
    assert res.baseline_p2p_failed == 0
    assert res.oracle_reward == 1.0
    assert res.oracle_f2p_passed == 2
    assert res.oracle_p2p_passed == 1
    assert res.mutants_total >= 1
    assert res.mutants_killed >= 1


def test_apply_edits_raises_on_missing_search(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(EditApplicationError):
        apply_edits_and_diff(
            repo, [SearchReplaceEdit(file_path="a.py", search="not_here", replace="x = 2")]
        )


def test_index_click_modules_if_present() -> None:
    click_dir = Path("repos/click")
    if not (click_dir / "src" / "click").is_dir():
        pytest.skip("repos/click not cloned")
    mods = index_python_modules(click_dir)
    paths = {m.rel_path for m in mods}
    assert "src/click/core.py" in paths
    assert "src/click/formatting.py" in paths
