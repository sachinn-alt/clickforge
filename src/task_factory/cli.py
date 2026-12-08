"""CLI and orchestration entrypoint for ClickForge Task Factory."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

from task_factory.agent_evaluator import evaluate_task_with_blind_agent
from task_factory.config import FactoryConfig
from task_factory.diversity_planner import (
    audit_diversity,
    plan_diverse_features,
    plan_replacement_feature,
)
from task_factory.harbor_packager import (
    is_docker_available,
    package_harbor_task,
    refresh_harbor_verifier,
    run_harbor_cli_checks,
    validate_harbor_package,
)
from task_factory.models import (
    FeatureIdea,
    GeneratedTaskRecord,
    RepoContext,
    SandboxCheckResult,
)
from task_factory.repo_analyzer import analyze_repository
from task_factory.report_generator import generate_html_report
from task_factory.sandbox_verifier import (
    check_mutation_threshold,
    verify_task_in_worktree,
)
from task_factory.task_synthesizer import (
    audit_spec_alignment,
    synthesize_and_verify_task,
)
from task_factory.web_portal import build_static_portal


def _write_evidence_summary(
    evidence_dir: Path,
    ctx: RepoContext,
    records: list[GeneratedTaskRecord],
) -> None:
    evidence_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "repository": ctx.repo_name,
        "base_ref": ctx.base_ref,
        "base_commit": ctx.base_commit,
        "baseline_passed": ctx.baseline_passed,
        "baseline_skipped": ctx.baseline_skipped,
        "tasks": [r.model_dump(mode="json") for r in records],
    }
    (evidence_dir / "validation_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )

    lines = [
        "# ClickForge Validation Evidence Report",
        "",
        f"- **Repository:** `{ctx.repo_name}` (`{ctx.repo_url}`)",
        f"- **Base Ref / Commit:** `{ctx.base_ref}` @ `{ctx.base_commit}`",
        f"- **Baseline Regression Suite:** {ctx.baseline_passed} passed, {ctx.baseline_skipped} skipped",
        f"- **Generated Tasks:** {len(records)}",
        "",
        "| Task ID | Subsystem | Feature Axis | Harbor Valid | Baseline (`nop`) | Oracle | AST Mutation Kill | Blind Agent | Repairs |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in records:
        v = r.verification
        mut_str = (
            f"{v.mutants_killed}/{v.mutants_total} ({v.mutation_score:.0%})"
            if v.mutants_total > 0
            else "n/a"
        )
        agent_str = (
            f"{v.blind_agent_reward:.2f} ({v.blind_agent_f2p_passed}/{v.blind_agent_f2p_total})"
            if v.blind_agent_reward is not None
            else "n/a"
        )
        lines.append(
            f"| `{r.idea.task_id}` | `{r.idea.subsystem.value}` | {r.idea.feature_axis} | "
            f"{'PASS' if v.harbor_schema_valid else 'FAIL'} | "
            f"{v.baseline_reward:.1f} ({v.baseline_f2p_failed} fail) | "
            f"{v.oracle_reward:.1f} ({v.oracle_f2p_passed} pass) | "
            f"{mut_str} | {agent_str} | {r.repair_attempts} |"
        )
    (evidence_dir / "VALIDATION_SUMMARY.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )
    generate_html_report(evidence_dir / "report.html", ctx, records)


def run_factory(config: FactoryConfig) -> list[GeneratedTaskRecord]:
    """Execute the full automated Task Factory pipeline."""
    config.resolve_paths()
    api_key = config.resolve_gemini_api_key()
    if not api_key:
        raise RuntimeError(
            "No Gemini API key found. Set GEMINI_API_KEY or GOOGLE_API_KEY in your environment or .env file."
        )

    print(f"[1/4] Analyzing {config.repo_name} at {config.base_ref}...")
    ctx = analyze_repository(config)
    config.evidence_dir.mkdir(parents=True, exist_ok=True)
    (config.evidence_dir / "repo_context.json").write_text(
        ctx.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"      Verified clean commit {ctx.base_commit} "
        f"({ctx.baseline_passed} passing tests, {len(ctx.modules)} modules indexed)."
    )

    print(f"[2/4] Planning {config.num_tasks} substantively distinct features via {config.gemini_model}...")
    ideas = plan_diverse_features(
        ctx,
        api_key=api_key,
        model=config.gemini_model,
        num_tasks=config.num_tasks,
    )
    violations = audit_diversity(ideas, expected_count=config.num_tasks)
    if violations:
        raise RuntimeError(f"Diversity audit failed: {violations}")
    for idx, idea in enumerate(ideas, start=1):
        print(f"      {idx}. {idea.task_id} [{idea.subsystem.value}] — {idea.title}")

    docker_ok = config.run_harbor_docker and is_docker_available()
    records: list[GeneratedTaskRecord] = []
    rejected: list[FeatureIdea] = []

    print("[3/4] Synthesizing, verifying, mutation-testing, and packaging tasks...")
    for idx, initial_idea in enumerate(ideas, start=1):
        current_idea = initial_idea
        accepted_ideas = [r.idea for r in records]
        for resample_idx in range(3):
            print(f"  --> ({idx}/{len(ideas)}) Synthesizing {current_idea.task_id}...")
            try:
                payload, patch_diff, verification, repairs = synthesize_and_verify_task(
                    ctx,
                    current_idea,
                    api_key=api_key,
                    model=config.gemini_model,
                    max_repair_attempts=config.max_repair_attempts,
                    run_mutations=config.run_mutation_tests,
                    max_mutants=config.max_mutants_per_task,
                )
            except Exception as exc:  # noqa: BLE001
                verification = SandboxCheckResult(task_id=current_idea.task_id, errors=[str(exc)])
                patch_diff = ""
                repairs = config.max_repair_attempts
                payload = None

            if payload is not None and verification.baseline_reward == 0.0 and verification.oracle_reward == 1.0 and not verification.errors:
                task_dir = package_harbor_task(
                    config.output_dir,
                    ctx,
                    current_idea,
                    payload,
                    patch_diff,
                    author_name=config.author_name,
                )
                verification.harbor_schema_valid = validate_harbor_package(task_dir)
                break

            if resample_idx < 2:
                print(f"      [resample] {current_idea.task_id} failed verification; planning replacement...")
                rejected.append(current_idea)
                current_idea = plan_replacement_feature(
                    ctx,
                    api_key=api_key,
                    model=config.gemini_model,
                    rejected_ideas=rejected,
                    accepted_ideas=accepted_ideas,
                )
                continue

            if payload is not None:
                task_dir = package_harbor_task(
                    config.output_dir,
                    ctx,
                    current_idea,
                    payload,
                    patch_diff,
                    author_name=config.author_name,
                )
                verification.harbor_schema_valid = validate_harbor_package(task_dir)
            else:
                task_dir = config.output_dir / current_idea.task_id

        if config.run_blind_agent_eval and verification.passed_matrix:
            b_rew, b_pass, b_tot, b_p2p_fail, b_notes = evaluate_task_with_blind_agent(
                ctx,
                task_dir,
                api_key=api_key,
                model=config.gemini_model,
            )
            verification.blind_agent_reward = b_rew
            verification.blind_agent_f2p_passed = b_pass
            verification.blind_agent_f2p_total = b_tot
            verification.blind_agent_p2p_failed = b_p2p_fail
            verification.blind_agent_notes = b_notes

        nop_reward = None
        oracle_reward = None
        if docker_ok and verification.harbor_schema_valid:
            harbor_res = run_harbor_cli_checks(task_dir, config.evidence_dir / "harbor_runs")
            nop_reward = harbor_res["nop"]["reward"]
            oracle_reward = harbor_res["oracle"]["reward"]

        records.append(
            GeneratedTaskRecord(
                idea=current_idea,
                task_dir=str(task_dir),
                patch_diff=patch_diff,
                repair_attempts=repairs,
                verification=verification,
                harbor_nop_reward=nop_reward,
                harbor_oracle_reward=oracle_reward,
            )
        )
        agent_msg = (
            f", blind_agent={verification.blind_agent_reward:.2f}"
            if verification.blind_agent_reward is not None
            else ""
        )
        print(
            f"      Done: baseline={verification.baseline_reward:.1f}, "
            f"oracle={verification.oracle_reward:.1f}, "
            f"mutants={verification.mutants_killed}/{verification.mutants_total}"
            f"{agent_msg}, repairs={repairs}"
        )

    print("[4/4] Writing validation evidence report (JSON, Markdown, HTML)...")
    _write_evidence_summary(config.evidence_dir, ctx, records)
    return records


def repair_failed_tasks(
    config: FactoryConfig,
    *,
    fresh: bool = False,
    refresh_passing: bool = False,
) -> list[GeneratedTaskRecord]:
    """Re-synthesize only failed tasks from validation_report.json, keeping passing tasks."""
    config.resolve_paths()
    report_path = config.evidence_dir / "validation_report.json"
    ctx_path = config.evidence_dir / "repo_context.json"
    if not report_path.is_file() or not ctx_path.is_file():
        raise FileNotFoundError("Run `clickforge run` first before `clickforge repair`.")

    api_key = config.resolve_gemini_api_key()
    if not api_key:
        raise RuntimeError("No Gemini API key found.")

    ctx = RepoContext.model_validate_json(ctx_path.read_text(encoding="utf-8"))
    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    existing_records = [GeneratedTaskRecord.model_validate(t) for t in report_data["tasks"]]
    updated: list[GeneratedTaskRecord] = []
    rejected: list[FeatureIdea] = [
        r.idea for r in existing_records if not r.verification.passed_matrix
    ]

    for idx, rec in enumerate(existing_records, start=1):
        if rec.verification.passed_matrix:
            print(f"  --> ({idx}/{len(existing_records)}) Keeping verified passing task {rec.idea.task_id}.")
            if refresh_passing:
                keep_dir = Path(rec.task_dir)
                refresh_harbor_verifier(keep_dir)
                inst_path = keep_dir / "instruction.md"
                f2p_path = keep_dir / "tests" / "fail_to_pass.json"
                if inst_path.is_file() and f2p_path.is_file():
                    f2p_nodes = json.loads(f2p_path.read_text(encoding="utf-8"))
                    test_path = keep_dir / "tests" / Path(f2p_nodes[0].split("::")[0]).name
                    if test_path.is_file():
                        aligned = audit_spec_alignment(
                            api_key=api_key,
                            model=config.gemini_model,
                            instruction_md=inst_path.read_text(encoding="utf-8"),
                            test_file_content=test_path.read_text(encoding="utf-8"),
                            patch_diff=rec.patch_diff,
                        )
                        inst_path.write_text(aligned.strip() + "\n", encoding="utf-8", newline="\n")
                rec.verification.harbor_schema_valid = validate_harbor_package(keep_dir)
            updated.append(rec)
            continue

        accepted_ideas = [r.idea for r in updated] + [
            r.idea for r in existing_records[idx:] if r.verification.passed_matrix
        ]
        current_idea = rec.idea
        old_dir = Path(rec.task_dir)

        for resample_idx in range(3):
            print(f"  --> ({idx}/{len(existing_records)}) Repairing task {current_idea.task_id}...")
            if fresh or resample_idx > 0:
                seed_feedback = ""
            else:
                prev_test_path = old_dir / "tests" / f"test_feature_{current_idea.task_id.replace('-', '_')}.py"
                prev_test = prev_test_path.read_text(encoding="utf-8") if prev_test_path.is_file() else ""
                seed_feedback = (
                    "Previous attempt failed verification:\n"
                    + "\n".join(rec.verification.errors)
                    + f"\n\nPrevious patch_diff:\n{rec.patch_diff[:4000]}"
                    + f"\n\nPrevious test_file_content:\n{prev_test[:4000]}"
                )
            try:
                payload, patch_diff, verification, repairs = synthesize_and_verify_task(
                    ctx,
                    current_idea,
                    api_key=api_key,
                    model=config.gemini_model,
                    max_repair_attempts=config.max_repair_attempts,
                    run_mutations=config.run_mutation_tests,
                    max_mutants=config.max_mutants_per_task,
                    initial_feedback=seed_feedback,
                )
            except Exception as exc:  # noqa: BLE001
                verification = SandboxCheckResult(task_id=current_idea.task_id, errors=[str(exc)])
                patch_diff = ""
                repairs = config.max_repair_attempts
                payload = None

            if payload is not None and verification.baseline_reward == 0.0 and verification.oracle_reward == 1.0 and not verification.errors:
                if old_dir.exists() and old_dir.name != current_idea.task_id:
                    shutil.rmtree(old_dir, ignore_errors=True)
                task_dir = package_harbor_task(
                    config.output_dir,
                    ctx,
                    current_idea,
                    payload,
                    patch_diff,
                    author_name=config.author_name,
                )
                verification.harbor_schema_valid = validate_harbor_package(task_dir)
                break

            if resample_idx < 2:
                print(f"      [resample] {current_idea.task_id} failed; planning replacement...")
                if old_dir.exists() and current_idea.task_id == old_dir.name:
                    shutil.rmtree(old_dir, ignore_errors=True)
                rejected.append(current_idea)
                current_idea = plan_replacement_feature(
                    ctx,
                    api_key=api_key,
                    model=config.gemini_model,
                    rejected_ideas=rejected,
                    accepted_ideas=accepted_ideas,
                )
                continue

            if payload is not None:
                task_dir = package_harbor_task(
                    config.output_dir,
                    ctx,
                    current_idea,
                    payload,
                    patch_diff,
                    author_name=config.author_name,
                )
                verification.harbor_schema_valid = validate_harbor_package(task_dir)
            else:
                task_dir = config.output_dir / current_idea.task_id

        if config.run_blind_agent_eval and verification.passed_matrix:
            b_rew, b_pass, b_tot, b_p2p_fail, b_notes = evaluate_task_with_blind_agent(
                ctx,
                task_dir,
                api_key=api_key,
                model=config.gemini_model,
            )
            verification.blind_agent_reward = b_rew
            verification.blind_agent_f2p_passed = b_pass
            verification.blind_agent_f2p_total = b_tot
            verification.blind_agent_p2p_failed = b_p2p_fail
            verification.blind_agent_notes = b_notes

        updated.append(
            GeneratedTaskRecord(
                idea=current_idea,
                task_dir=str(task_dir),
                patch_diff=patch_diff,
                repair_attempts=repairs,
                verification=verification,
            )
        )
        print(
            f"      Done: baseline={verification.baseline_reward:.1f}, "
            f"oracle={verification.oracle_reward:.1f}, "
            f"mutants={verification.mutants_killed}/{verification.mutants_total}, "
            f"repairs={repairs}"
        )

    _write_evidence_summary(config.evidence_dir, ctx, updated)
    return updated


def run_blind_agent_eval_suite(config: FactoryConfig) -> list[GeneratedTaskRecord]:
    """Run blind-agent solvability evaluation on all tasks in validation_report.json."""
    config.resolve_paths()
    report_path = config.evidence_dir / "validation_report.json"
    ctx_path = config.evidence_dir / "repo_context.json"
    if not report_path.is_file() or not ctx_path.is_file():
        raise FileNotFoundError("Missing validation_report.json or repo_context.json.")

    api_key = config.resolve_gemini_api_key()
    if not api_key:
        raise RuntimeError("No Gemini API key found.")

    ctx = RepoContext.model_validate_json(ctx_path.read_text(encoding="utf-8"))
    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    records = [GeneratedTaskRecord.model_validate(t) for t in report_data["tasks"]]

    for idx, rec in enumerate(records, start=1):
        print(f"  --> ({idx}/{len(records)}) Blind agent solving {rec.idea.task_id}...")
        b_rew, b_pass, b_tot, b_p2p_fail, b_notes = evaluate_task_with_blind_agent(
            ctx,
            Path(rec.task_dir),
            api_key=api_key,
            model=config.gemini_model,
        )
        rec.verification.blind_agent_reward = b_rew
        rec.verification.blind_agent_f2p_passed = b_pass
        rec.verification.blind_agent_f2p_total = b_tot
        rec.verification.blind_agent_p2p_failed = b_p2p_fail
        rec.verification.blind_agent_notes = b_notes
        print(f"      Blind Agent reward={b_rew:.2f} ({b_notes})")

    _write_evidence_summary(config.evidence_dir, ctx, records)
    return records


def verify_existing_tasks(config: FactoryConfig) -> list[SandboxCheckResult]:
    """Re-validate existing packaged tasks in `config.output_dir`."""
    config.resolve_paths()
    ctx = analyze_repository(config, run_tests=False)
    results: list[SandboxCheckResult] = []
    docker_ok = config.run_harbor_docker and is_docker_available()

    for task_dir in sorted(config.output_dir.iterdir()):
        if not task_dir.is_dir():
            continue
        print(f"  --> Verifying {task_dir.name}...", flush=True)
        harbor_ok = validate_harbor_package(task_dir)
        patch_path = task_dir / "solution" / "patch.diff"
        f2p_path = task_dir / "tests" / "fail_to_pass.json"
        if not patch_path.is_file() or not f2p_path.is_file():
            results.append(
                SandboxCheckResult(
                    task_id=task_dir.name,
                    harbor_schema_valid=harbor_ok,
                    errors=["Missing solution/patch.diff or tests/fail_to_pass.json"],
                )
            )
            continue

        f2p_nodes = json.loads(f2p_path.read_text(encoding="utf-8"))
        test_rel = f2p_nodes[0].split("::")[0]
        test_src = task_dir / "tests" / Path(test_rel).name
        res, _ = verify_task_in_worktree(
            config.repo_dir,
            ctx.base_commit,
            task_dir.name,
            patch_path.read_text(encoding="utf-8"),
            test_rel,
            test_src.read_text(encoding="utf-8"),
            run_mutations=config.run_mutation_tests,
            max_mutants=config.max_mutants_per_task,
        )
        mut_err = check_mutation_threshold(res, min_score=0.85) if config.run_mutation_tests else None
        if mut_err is not None:
            res.errors.append(mut_err)
        res.harbor_schema_valid = harbor_ok
        if docker_ok:
            run_harbor_cli_checks(task_dir, config.evidence_dir / "harbor_runs")
        results.append(res)

    report_path = config.evidence_dir / "validation_report.json"
    ctx_path = config.evidence_dir / "repo_context.json"
    if report_path.is_file() and ctx_path.is_file():
        full_ctx = RepoContext.model_validate_json(ctx_path.read_text(encoding="utf-8"))
        report_data = json.loads(report_path.read_text(encoding="utf-8"))
        by_id = {r.task_id: r for r in results}
        updated_records: list[GeneratedTaskRecord] = []
        for raw in report_data.get("tasks", []):
            rec = GeneratedTaskRecord.model_validate(raw)
            if rec.idea.task_id in by_id:
                prev_agent = (
                    rec.verification.blind_agent_reward,
                    rec.verification.blind_agent_f2p_passed,
                    rec.verification.blind_agent_f2p_total,
                    rec.verification.blind_agent_p2p_failed,
                    rec.verification.blind_agent_notes,
                )
                rec.verification = by_id[rec.idea.task_id]
                (
                    rec.verification.blind_agent_reward,
                    rec.verification.blind_agent_f2p_passed,
                    rec.verification.blind_agent_f2p_total,
                    rec.verification.blind_agent_p2p_failed,
                    rec.verification.blind_agent_notes,
                ) = prev_agent
            updated_records.append(rec)
        _write_evidence_summary(config.evidence_dir, full_ctx, updated_records)

    return results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="clickforge",
        description="Automated Harbor v0.25.x Coding Task Factory for pallets/click",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run the end-to-end automated task factory pipeline")
    run_p.add_argument("--repo-path", type=Path, default=Path("repos/click"))
    run_p.add_argument("--base-ref", default="8.5.1")
    run_p.add_argument("--output-dir", type=Path, default=Path("tasks"))
    run_p.add_argument("--evidence-dir", type=Path, default=Path("validation_evidence"))
    run_p.add_argument("--num-tasks", type=int, default=5)
    run_p.add_argument("--model", default="gemini-3.5-flash-lite")
    run_p.add_argument("--max-repairs", type=int, default=3)
    run_p.add_argument("--no-mutations", action="store_true")
    run_p.add_argument("--no-eval-agent", action="store_true")
    run_p.add_argument("--harbor-docker", action="store_true")

    ana_p = sub.add_parser("analyze", help="Clone/verify baseline commit and index AST symbols")
    ana_p.add_argument("--repo-path", type=Path, default=Path("repos/click"))
    ana_p.add_argument("--base-ref", default="8.5.1")
    ana_p.add_argument("--evidence-dir", type=Path, default=Path("validation_evidence"))
    ana_p.add_argument("--skip-tests", action="store_true")

    ver_p = sub.add_parser("verify", help="Validate packaged Harbor tasks in output directory")
    ver_p.add_argument("--repo-path", type=Path, default=Path("repos/click"))
    ver_p.add_argument("--base-ref", default="8.5.1")
    ver_p.add_argument("--tasks-dir", type=Path, default=Path("tasks"))
    ver_p.add_argument("--evidence-dir", type=Path, default=Path("validation_evidence"))
    ver_p.add_argument("--no-mutations", action="store_true")
    ver_p.add_argument("--harbor-docker", action="store_true")

    rep_p = sub.add_parser("repair", help="Re-synthesize only failed tasks from validation_report.json")
    rep_p.add_argument("--repo-path", type=Path, default=Path("repos/click"))
    rep_p.add_argument("--base-ref", default="8.5.1")
    rep_p.add_argument("--output-dir", type=Path, default=Path("tasks"))
    rep_p.add_argument("--evidence-dir", type=Path, default=Path("validation_evidence"))
    rep_p.add_argument("--model", default="gemini-3.5-flash-lite")
    rep_p.add_argument("--max-repairs", type=int, default=4)
    rep_p.add_argument("--no-mutations", action="store_true")
    rep_p.add_argument("--no-eval-agent", action="store_true")
    rep_p.add_argument("--fresh", action="store_true")
    rep_p.add_argument("--refresh-passing", action="store_true")

    ev_p = sub.add_parser("eval-agent", help="Run blind agent solvability check across tasks")
    ev_p.add_argument("--repo-path", type=Path, default=Path("repos/click"))
    ev_p.add_argument("--base-ref", default="8.5.1")
    ev_p.add_argument("--tasks-dir", type=Path, default=Path("tasks"))
    ev_p.add_argument("--evidence-dir", type=Path, default=Path("validation_evidence"))
    ev_p.add_argument("--model", default="gemini-3.5-flash-lite")

    site_p = sub.add_parser("build-site", help="Build static deployable web portal from verified evidence")
    site_p.add_argument("--tasks-dir", type=Path, default=Path("tasks"))
    site_p.add_argument("--evidence-dir", type=Path, default=Path("validation_evidence"))
    site_p.add_argument("--out-dir", type=Path, default=Path("_site"))
    site_p.add_argument("--deck-pdf", type=Path, default=Path("docs/ClickForge_Solution_Deck.pdf"))
    site_p.add_argument("--repo-web-url", default="https://github.com/sachinn-alt/clickforge")
    site_p.add_argument(
        "--demo-video-url",
        default="https://drive.google.com/file/d/1gvoM8n2Sf8jLMZjw96P6TwAx7ra0EUzS/view?usp=sharing",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "analyze":
        cfg = FactoryConfig(
            repo_dir=args.repo_path,
            base_ref=args.base_ref,
            evidence_dir=args.evidence_dir,
        ).resolve_paths()
        ctx = analyze_repository(cfg, run_tests=not args.skip_tests)
        cfg.evidence_dir.mkdir(parents=True, exist_ok=True)
        out_path = cfg.evidence_dir / "repo_context.json"
        out_path.write_text(ctx.model_dump_json(indent=2) + "\n", encoding="utf-8")
        print(f"Analyzed {ctx.repo_name} @ {ctx.base_commit} -> {out_path}")
        return 0

    if args.command == "verify":
        cfg = FactoryConfig(
            repo_dir=args.repo_path,
            base_ref=args.base_ref,
            output_dir=args.tasks_dir,
            evidence_dir=args.evidence_dir,
            run_mutation_tests=not args.no_mutations,
            run_harbor_docker=args.harbor_docker,
        )
        results = verify_existing_tasks(cfg)
        for r in results:
            print(
                f"{r.task_id}: valid_harbor={r.harbor_schema_valid} "
                f"nop={r.baseline_reward} oracle={r.oracle_reward} "
                f"mutants={r.mutants_killed}/{r.mutants_total}"
            )
        return 0 if all(r.passed_matrix for r in results) else 1

    if args.command == "repair":
        cfg = FactoryConfig(
            repo_dir=args.repo_path,
            base_ref=args.base_ref,
            output_dir=args.output_dir,
            evidence_dir=args.evidence_dir,
            gemini_model=args.model,
            max_repair_attempts=args.max_repairs,
            run_mutation_tests=not args.no_mutations,
            run_blind_agent_eval=not args.no_eval_agent,
        )
        records = repair_failed_tasks(
            cfg,
            fresh=args.fresh,
            refresh_passing=args.refresh_passing,
        )
        all_ok = all(r.verification.passed_matrix for r in records)
        return 0 if all_ok else 1

    if args.command == "eval-agent":
        cfg = FactoryConfig(
            repo_dir=args.repo_path,
            base_ref=args.base_ref,
            output_dir=args.tasks_dir,
            evidence_dir=args.evidence_dir,
            gemini_model=args.model,
        )
        run_blind_agent_eval_suite(cfg)
        return 0

    if args.command == "build-site":
        out_index = build_static_portal(
            evidence_dir=args.evidence_dir.resolve(),
            tasks_dir=args.tasks_dir.resolve(),
            out_dir=args.out_dir.resolve(),
            deck_pdf_path=args.deck_pdf.resolve() if args.deck_pdf else None,
            repo_web_url=args.repo_web_url,
            demo_video_url=args.demo_video_url,
        )
        print(f"Built live web portal -> {out_index}")
        return 0

    if args.command == "run":
        cfg = FactoryConfig(
            repo_dir=args.repo_path,
            base_ref=args.base_ref,
            output_dir=args.output_dir,
            evidence_dir=args.evidence_dir,
            gemini_model=args.model,
            num_tasks=args.num_tasks,
            max_repair_attempts=args.max_repairs,
            run_mutation_tests=not args.no_mutations,
            run_blind_agent_eval=not args.no_eval_agent,
            run_harbor_docker=args.harbor_docker,
        )
        records = run_factory(cfg)
        all_ok = all(r.verification.passed_matrix for r in records)
        return 0 if all_ok else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
