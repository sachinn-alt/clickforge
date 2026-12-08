# ClickForge — Automated Harbor v0.25.x Coding Task Factory

Automated task-generation pipeline producing containerized **Harbor v0.25.x** feature-development task packages from a verified baseline commit of [`pallets/click`](https://github.com/pallets/click) (`8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`) using the **Google Gemini API (`google-genai`)**.

## Highlights
- **5/5 Containerized Harbor `v0.25.0` Passes:** Verified inside Linux Docker containers (`nop = 0.0`, `oracle = 1.0`, `2,434/2,434` existing Click regression tests passing with `0` missing tests per run).
- **100% AST Mutation Kill Rate (`29/29`):** In-place Python `ast` mutation engine + enforced `>= 85%` automated threshold proves generated `fail_to_pass` suites catch broken implementations.
- **Strict Static + Spec-Alignment Gates:** Every task passes `py_compile`, `ruff check --select=E9,F,B`, `mypy --platform linux src`, and LLM specification-vs-test alignment audit (`audit_spec_alignment`).
- **Blind Coding-Agent Solvability Evaluation:** Tests every task using a blind LLM agent seeing *only* `instruction.md` (`60%` / `3/5` solve rate for lightweight `flash-lite` vs `0%` `nop` and `100%` `oracle`).
- **Self-Healing Pipeline:** Automated verify-and-repair loop + orthogonal subsystem resampling (`plan_replacement_feature`) + resilient Gemini model/key failover.
- **Interactive Dashboard:** Generates `validation_evidence/report.html` with pairwise Jaccard diversity matrix and task package inspector.

## Pipeline Architecture
- `src/task_factory/repo_analyzer.py` — Clean git baseline checkout, full `__init__` + method AST indexing, and JUnit XML `pass_to_pass` capture.
- `src/task_factory/diversity_planner.py` — 5-subsystem orthogonal feature planner & candidate resampler with Jaccard dissimilarity guard (`<= 0.45`).
- `src/task_factory/task_synthesizer.py` — AST-excerpted synthesis of 5-section `instruction.md`, `SearchReplaceEdit` blocks, and `fail_to_pass` suites.
- `src/task_factory/sandbox_verifier.py` — Isolated git worktree validator for `nop`, static compile, `oracle`, regression integrity, and AST mutation testing.
- `src/task_factory/agent_evaluator.py` — Blind coding-agent solvability evaluator (`clickforge eval-agent`).
- `src/task_factory/harbor_packager.py` — Emits Harbor `v0.25.x` packages validated via `harbor.models.task.task.Task`.
- `src/task_factory/report_generator.py` — Generates self-contained `validation_evidence/report.html`.
- `src/task_factory/web_portal.py` — Builds the static interactive live web portal (`clickforge build-site`) deployed via GitHub Pages.
- `src/task_factory/cli.py` — `clickforge` CLI (`analyze`, `run`, `repair`, `eval-agent`, `verify`, `build-site`).

## Quick Start (Local & Docker)
```powershell
# Local setup & unit tests
.\.venv\Scripts\Activate.ps1
pytest -v

# Analyze baseline & generate 5 verified tasks
$env:GEMINI_API_KEY = "<your-key>"
clickforge run --repo-path repos/click --base-ref 8.5.1 --num-tasks 5

# Or run ClickForge inside its standardized Docker container
docker build -t clickforge .
docker run --rm -e GEMINI_API_KEY="$env:GEMINI_API_KEY" -v "$(pwd)/tasks:/workspace/tasks" -v "$(pwd)/validation_evidence:/workspace/validation_evidence" clickforge run --num-tasks 5
```

## Live Deployment, Demo & Validation Evidence
- **Live Interactive Web Portal:** https://sachinn-alt.github.io/clickforge/
- **Walkthrough Demo Video:** https://drive.google.com/file/d/1gvoM8n2Sf8jLMZjw96P6TwAx7ra0EUzS/view?usp=sharing
- **Solution Deck PDF:** [ClickForge_Solution_Deck.pdf](docs/ClickForge_Solution_Deck.pdf)
- [Harbor Docker CI Evidence](validation_evidence/HARBOR_DOCKER_EVIDENCE.md) (CI Run `47128033498`: `5/5` tasks passing `nop=0.0` and `oracle=1.0` across `2,434` container tests with `0` missing baseline checks)
- [Validation Summary](validation_evidence/VALIDATION_SUMMARY.md) & [Interactive HTML Report](validation_evidence/report.html)
- [Technical Explanation](docs/TECHNICAL_EXPLANATION.md)
- [Walkthrough Demo Guide](docs/DEMO_WALKTHROUGH.md)
