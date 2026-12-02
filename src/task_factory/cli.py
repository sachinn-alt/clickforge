"""CLI and orchestration entrypoint for ClickForge Task Factory."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from task_factory.config import FactoryConfig
from task_factory.diversity_planner import audit_diversity, plan_diverse_features
from task_factory.harbor_packager import (
    is_docker_available,
    package_harbor_task,
    run_harbor_cli_checks,
    validate_harbor_package,
)
from task_factory.models import GeneratedTaskRecord, RepoContext, SandboxCheckResult
from task_factory.repo_analyzer import analyze_repository
from task_factory.sandbox_verifier import verify_task_in_worktree
from task_factory.task_synthesizer import synthesize_and_verify_task


def _write_evidence_summary(
    evidence_dir: Path,
    ctx: RepoContext,
    records: list[GeneratedTaskRecord],
) -> None:
    evidence_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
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
        "| Task ID | Subsystem | Feature Axis | Harbor Valid | Baseline (`nop`) | Oracle | Mutation Kill | Repairs |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in records:
        v = r.verification
        mut_str = (
            f"{v.mutants_killed}/{v.mutants_total} ({v.mutation_score:.0%})"
            if v.mutants_total > 0
            else "n/a"
        )
        lines.append(
            f"| `{r.idea.task_id}` | `{r.idea.subsystem.value}` | {r.idea.feature_axis} | "
            f"{'PASS' if v.harbor_schema_valid else 'FAIL'} | "
            f"{v.baseline_reward:.1f} ({v.baseline_f2p_failed} fail) | "
            f"{v.oracle_reward:.1f} ({v.oracle_f2p_passed} pass) | "
            f"{mut_str} | {r.repair_attempts} |"
        )
    (evidence_dir / "VALIDATION_SUMMARY.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )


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

    print("[3/4] Synthesizing, verifying, mutation-testing, and packaging tasks...")
    for idx, idea in enumerate(ideas, start=1):
        print(f"  --> ({idx}/{len(ideas)}) Synthesizing {idea.task_id}...")
        payload, patch_diff, verification, repairs = synthesize_and_verify_task(
            ctx,
            idea,
            api_key=api_key,
            model=config.gemini_model,
            max_repair_attempts=config.max_repair_attempts,
            run_mutations=config.run_mutation_tests,
            max_mutants=config.max_mutants_per_task,
        )
        task_dir = package_harbor_task(
            config.output_dir,
            ctx,
            idea,
            payload,
            patch_diff,
            author_name=config.author_name,
        )
        verification.harbor_schema_valid = validate_harbor_package(task_dir)

        nop_reward = None
        oracle_reward = None
        if docker_ok:
            harbor_res = run_harbor_cli_checks(task_dir, config.evidence_dir / "harbor_runs")
            nop_reward = harbor_res["nop"]["reward"]
            oracle_reward = harbor_res["oracle"]["reward"]

        records.append(
            GeneratedTaskRecord(
                idea=idea,
                task_dir=str(task_dir),
                patch_diff=patch_diff,
                repair_attempts=repairs,
                verification=verification,
                harbor_nop_reward=nop_reward,
                harbor_oracle_reward=oracle_reward,
            )
        )
        print(
            f"      Done: baseline={verification.baseline_reward:.1f}, "
            f"oracle={verification.oracle_reward:.1f}, "
            f"mutants={verification.mutants_killed}/{verification.mutants_total}, "
            f"repairs={repairs}"
        )

    print("[4/4] Writing validation evidence report...")
    _write_evidence_summary(config.evidence_dir, ctx, records)
    return records


def repair_failed_tasks(config: FactoryConfig) -> list[GeneratedTaskRecord]:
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

    for idx, rec in enumerate(existing_records, start=1):
        if rec.verification.passed_matrix:
            print(f"  --> ({idx}/{len(existing_records)}) Keeping verified passing task {rec.idea.task_id}.")
            updated.append(rec)
            continue

        print(f"  --> ({idx}/{len(existing_records)}) Repairing failed task {rec.idea.task_id}...")
        prev_test_path = Path(rec.task_dir) / "tests" / f"test_feature_{rec.idea.task_id.replace('-', '_')}.py"
        prev_test = prev_test_path.read_text(encoding="utf-8") if prev_test_path.is_file() else ""
        seed_feedback = (
            "Previous attempt failed verification:\n"
            + "\n".join(rec.verification.errors)
            + f"\n\nPrevious patch_diff:\n{rec.patch_diff[:4000]}"
            + f"\n\nPrevious test_file_content:\n{prev_test[:4000]}"
        )
        payload, patch_diff, verification, repairs = synthesize_and_verify_task(
            ctx,
            rec.idea,
            api_key=api_key,
            model=config.gemini_model,
            max_repair_attempts=config.max_repair_attempts,
            run_mutations=config.run_mutation_tests,
            max_mutants=config.max_mutants_per_task,
            initial_feedback=seed_feedback,
        )
        task_dir = package_harbor_task(
            config.output_dir,
            ctx,
            rec.idea,
            payload,
            patch_diff,
            author_name=config.author_name,
        )
        verification.harbor_schema_valid = validate_harbor_package(task_dir)
        updated.append(
            GeneratedTaskRecord(
                idea=rec.idea,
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


def verify_existing_tasks(config: FactoryConfig) -> list[SandboxCheckResult]:
    """Re-validate existing packaged tasks in `config.output_dir`."""
    config.resolve_paths()
    ctx = analyze_repository(config, run_tests=False)
    results: list[SandboxCheckResult] = []
    docker_ok = config.run_harbor_docker and is_docker_available()

    for task_dir in sorted(config.output_dir.iterdir()):
        if not task_dir.is_dir():
            continue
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
                rec.verification = by_id[rec.idea.task_id]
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
        )
        records = repair_failed_tasks(cfg)
        all_ok = all(r.verification.passed_matrix for r in records)
        return 0 if all_ok else 1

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
            run_harbor_docker=args.harbor_docker,
        )
        records = run_factory(cfg)
        all_ok = all(r.verification.passed_matrix for r in records)
        return 0 if all_ok else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
