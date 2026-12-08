"""Unit tests for ClickForge Task Factory components."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from task_factory import agent_evaluator
from task_factory.agent_evaluator import (
    BlindAgentSolution,
    evaluate_task_with_blind_agent,
)
from task_factory.diversity_planner import audit_diversity
from task_factory.harbor_packager import (
    _render_grade_py,
    package_harbor_task,
    validate_harbor_package,
)
from task_factory.models import (
    ClickSubsystem,
    FeatureIdea,
    GeneratedTaskRecord,
    RepoContext,
    SandboxCheckResult,
    SearchReplaceEdit,
    SynthesizedTaskPayload,
)
from task_factory.repo_analyzer import index_python_modules
from task_factory.report_generator import compute_pairwise_jaccard, generate_html_report
from task_factory.sandbox_verifier import (
    EditApplicationError,
    apply_edits_and_diff,
    compute_harbor_reward,
    generate_ast_mutants,
    run_static_checks,
    verify_task_in_worktree,
)
from task_factory.task_synthesizer import (
    sync_fail_to_pass_ids,
    validate_instruction_spec,
)
from task_factory.web_portal import build_static_portal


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


def _sample_idea(
    task_id: str = "help-json-export",
    subsystem: ClickSubsystem = ClickSubsystem.FORMATTING,
) -> FeatureIdea:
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


def _rich_instruction(title: str = "Feature: JSON Help Export") -> str:
    return (
        f"# {title}\n\n"
        "## Overview\nAdd `HelpFormatter.as_json()` to serialize recorded help sections.\n\n"
        "## Public API\n- `HelpFormatter.as_json(indent: int | None = None) -> str`\n\n"
        "## Behavioral Requirements\n- Serialize sections deterministically as JSON.\n\n"
        "## Edge Cases & Error Handling\n- Empty buffer returns `{}`.\n\n"
        "## Examples\n```python\nformatter.as_json()\n```\n"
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
    assert compute_harbor_reward(5, 5, 1) == 0.0


def test_validate_instruction_spec_and_sync_ids() -> None:
    assert validate_instruction_spec(_rich_instruction()) == []
    bad = validate_instruction_spec("Short text mentioning fail_to_pass.")
    assert len(bad) >= 3

    code = "def helper(): pass\ndef test_alpha(): pass\ndef test_beta(): pass\n"
    synced = sync_fail_to_pass_ids("tests/test_x.py", code, ["tests/test_x.py::test_alpha"])
    assert synced == ["tests/test_x.py::test_alpha", "tests/test_x.py::test_beta"]


def test_generate_ast_mutants_produces_valid_python() -> None:
    src = (
        "def check(x: int, flag: bool = False) -> int:\n"
        "    if x > 0 and flag:\n"
        "        return x + 1\n"
        "    return 0\n"
    )
    mutants = generate_ast_mutants(src, "src/mod.py", {2, 3})
    descs = {m.description for m in mutants}
    assert any("Flip comparison" in d for d in descs)
    assert any("Mutate boolean 'and'" in d for d in descs)
    assert any("Replace return value" in d for d in descs)
    for m in mutants:
        mutated = src[: m.start_char] + m.replacement + src[m.end_char :]
        compile(mutated, "<mutant>", "exec")


def test_harbor_packaging_and_native_validation(tmp_path: Path) -> None:
    ctx = _sample_ctx()
    idea = _sample_idea()
    payload = SynthesizedTaskPayload(
        instruction_md=_rich_instruction(),
        edits=[
            SearchReplaceEdit(
                file_path="src/click/formatting.py",
                search="class HelpFormatter:",
                replace="class HelpFormatter:",
            )
        ],
        test_file_path="tests/test_feature_help_json_export.py",
        test_file_content="def test_one(): assert True\ndef test_two(): assert True\ndef test_three(): assert True\ndef test_four(): assert True\n",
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
    assert "less" in (task_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")

    f2p = json.loads((task_dir / "tests" / "fail_to_pass.json").read_text(encoding="utf-8"))
    assert len(f2p) == 4
    p2p = json.loads((task_dir / "tests" / "pass_to_pass.json").read_text(encoding="utf-8"))
    assert p2p == ctx.pass_to_pass_tests


def test_worktree_verification_ast_mutation_and_blind_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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
                "    if excited:\n"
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
        "def test_excited_false():\n    assert greet('ada', excited=False) == 'hi ada'\n\n"
        "def test_excited_empty():\n    assert greet('', excited=True) == 'hi !'\n"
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
        max_mutants=5,
    )
    assert res.errors == [], diag
    assert res.baseline_reward == 0.0
    assert res.baseline_f2p_failed == 3
    assert res.baseline_p2p_failed == 0
    assert res.oracle_reward == 1.0
    assert res.oracle_f2p_passed == 3
    assert res.oracle_p2p_passed == 1
    assert res.mutants_total >= 2
    assert res.mutants_killed >= 2

    # Package and run blind agent evaluator with stubbed LLM response.
    task_root = tmp_path / "out_tasks"
    idea = _sample_idea("excited-greet", ClickSubsystem.CORE)
    payload = SynthesizedTaskPayload(
        instruction_md=_rich_instruction("Excited Greet"),
        edits=edits,
        test_file_path="tests/test_feature_excited.py",
        test_file_content=feature_test,
        fail_to_pass_tests=[
            "tests/test_feature_excited.py::test_excited_true",
            "tests/test_feature_excited.py::test_excited_false",
            "tests/test_feature_excited.py::test_excited_empty",
        ],
    )
    task_dir = package_harbor_task(task_root, _sample_ctx(str(repo)), idea, payload, patch_diff)

    monkeypatch.setattr(
        agent_evaluator,
        "generate_structured",
        lambda **kwargs: (BlindAgentSolution(reasoning="ok", edits=edits), "mock-model"),
    )
    ctx = RepoContext(
        repo_url="https://example.com/mini",
        repo_name="mini/mini",
        local_path=str(repo),
        base_ref="HEAD",
        base_commit=commit,
    )
    b_rew, b_pass, b_tot, b_p2p, _ = evaluate_task_with_blind_agent(
        ctx, task_dir, api_key="fake"
    )
    assert b_rew == 1.0
    assert b_pass == 3
    assert b_tot == 3
    assert b_p2p == 0

    res.harbor_schema_valid = True
    res.blind_agent_reward = b_rew
    res.blind_agent_f2p_passed = b_pass
    res.blind_agent_f2p_total = b_tot
    records = [
        GeneratedTaskRecord(
            idea=idea,
            task_dir=str(task_dir),
            patch_diff=patch_diff,
            verification=res,
        )
    ]
    assert compute_pairwise_jaccard(records) == [[1.0]]
    html_path = generate_html_report(tmp_path / "report.html", ctx, records)
    html_txt = html_path.read_text(encoding="utf-8")
    assert "ClickForge" in html_txt
    assert "excited-greet" in html_txt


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


def test_apply_edits_reports_multiple_candidate_blocks(tmp_path: Path) -> None:
    repo = tmp_path / "multi"
    repo.mkdir()
    src = (
        "class Alpha:\n"
        "    def __repr__(self) -> str:\n"
        "        return 'alpha'\n\n"
        "class Beta:\n"
        "    def __repr__(self) -> str:\n"
        "        return 'beta'\n"
    )
    (repo / "m.py").write_text(src, encoding="utf-8", newline="\n")
    with pytest.raises(EditApplicationError) as exc_info:
        apply_edits_and_diff(
            repo,
            [
                SearchReplaceEdit(
                    file_path="m.py",
                    search="def __repr__(self) -> str:\n    return 'missing'",
                    replace="def __repr__(self) -> str:\n    return 'updated'",
                )
            ],
        )
    msg = str(exc_info.value)
    assert "---" in msg
    assert "alpha" in msg
    assert "beta" in msg


def test_run_static_checks_catches_ruff_lint_issue(tmp_path: Path) -> None:
    wt = tmp_path / "wt"
    (wt / "src").mkdir(parents=True)
    (wt / "tests").mkdir(parents=True)
    (wt / "src" / "mod.py").write_text(
        "def demo() -> int:\n    unused_var = 1\n    return 2\n",
        encoding="utf-8",
        newline="\n",
    )
    (wt / "tests" / "test_demo.py").write_text(
        "def test_ok() -> None:\n    assert True\n",
        encoding="utf-8",
        newline="\n",
    )
    diff = "+++ b/src/mod.py\n@@ -1,2 +1,3 @@\n def demo() -> int:\n+    unused_var = 1\n"
    errors = run_static_checks(wt, diff, "tests/test_demo.py")
    assert any("Ruff lint error" in err and "unused_var" in err for err in errors)


def test_rendered_grade_py_enforces_pass_to_pass_set(tmp_path: Path) -> None:
    import importlib.util

    app_dir = tmp_path / "app"
    tests_dir = tmp_path / "tests"
    verifier_dir = tmp_path / "verifier"
    (app_dir / "src").mkdir(parents=True)
    (app_dir / "tests").mkdir(parents=True)
    tests_dir.mkdir(parents=True)

    (app_dir / "tests" / "test_existing.py").write_text(
        "import pytest\n\n"
        "@pytest.mark.parametrize('sample', ['a/b'])\n"
        "def test_kept(sample: str) -> None:\n"
        "    assert sample\n",
        encoding="utf-8",
        newline="\n",
    )
    (tests_dir / "test_feature_demo.py").write_text(
        "def test_new_feat() -> None:\n    assert True\n",
        encoding="utf-8",
        newline="\n",
    )
    (tests_dir / "fail_to_pass.json").write_text(
        json.dumps(["tests/test_feature_demo.py::test_new_feat"]),
        encoding="utf-8",
    )

    grade_path = tests_dir / "grade.py"
    grade_path.write_text(
        _render_grade_py("tests/test_feature_demo.py"),
        encoding="utf-8",
        newline="\n",
    )
    spec = importlib.util.spec_from_file_location("grade_test_mod", grade_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.APP_DIR = app_dir
    mod.TESTS_DIR = tests_dir
    mod.VERIFIER_DIR = verifier_dir

    # Cross-OS parametrize IDs (e.g. a\\b on Windows vs a/b on Linux) must still match baseline.
    (tests_dir / "pass_to_pass.json").write_text(
        json.dumps(["tests/test_existing.py::test_kept[a\\\\b]"]),
        encoding="utf-8",
    )
    assert mod.main() == 0
    ok_details = json.loads((verifier_dir / "details.json").read_text(encoding="utf-8"))
    assert ok_details["reward"] == 1.0
    assert ok_details["pass_to_pass"]["missing_count"] == 0

    # Deleted/renamed baseline test must force reward 0.0.
    (tests_dir / "pass_to_pass.json").write_text(
        json.dumps(
            [
                "tests/test_existing.py::test_kept[a/b]",
                "tests/test_existing.py::test_deleted_by_agent",
            ]
        ),
        encoding="utf-8",
    )
    assert mod.main() == 0
    details = json.loads((verifier_dir / "details.json").read_text(encoding="utf-8"))
    assert details["reward"] == 0.0
    assert details["pass_to_pass"]["missing_count"] == 1
    assert "tests/test_existing.py::test_deleted_by_agent" in details["pass_to_pass"]["missing_names"]


def test_build_static_portal_generates_deployable_site(tmp_path: Path) -> None:
    ctx = _sample_ctx()
    idea = _sample_idea("help-json-export", ClickSubsystem.FORMATTING)
    tasks_dir = tmp_path / "tasks"
    evidence_dir = tmp_path / "evidence"
    out_dir = tmp_path / "site"
    evidence_dir.mkdir(parents=True)

    payload = SynthesizedTaskPayload(
        instruction_md=_rich_instruction("JSON Help Export") + "\n</script>\n",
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
    task_dir = package_harbor_task(tasks_dir, ctx, idea, payload, patch_diff)

    rec = GeneratedTaskRecord(
        idea=idea,
        task_dir=str(task_dir),
        patch_diff=patch_diff,
        verification=SandboxCheckResult(
            task_id=idea.task_id,
            harbor_schema_valid=True,
            baseline_reward=0.0,
            baseline_f2p_failed=3,
            oracle_reward=1.0,
            oracle_f2p_passed=3,
            mutants_total=2,
            mutants_killed=2,
            mutation_score=1.0,
        ),
    )
    (evidence_dir / "repo_context.json").write_text(
        ctx.model_dump_json(indent=2), encoding="utf-8", newline="\n"
    )
    (evidence_dir / "validation_report.json").write_text(
        json.dumps({"generated_at": "2026-12-08T00:00:00Z", "tasks": [rec.model_dump(mode="json")]}),
        encoding="utf-8",
        newline="\n",
    )
    deck_pdf = tmp_path / "Deck.pdf"
    deck_pdf.write_bytes(b"%PDF-1.4\n")

    index_path = build_static_portal(
        evidence_dir=evidence_dir,
        tasks_dir=tasks_dir,
        out_dir=out_dir,
        deck_pdf_path=deck_pdf,
    )
    assert index_path.is_file()
    assert (out_dir / "Deck.pdf").is_file()
    html_text = index_path.read_text(encoding="utf-8")
    assert "help-json-export" in html_text
    assert "<\\/script>" in html_text
    assert "clickforge-data" in html_text
