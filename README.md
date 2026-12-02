# ClickForge — Automated Harbor v0.25.x Coding Task Factory

Automated task-generation pipeline producing containerized **Harbor v0.25.x** feature-development task packages from a verified baseline commit of [`pallets/click`](https://github.com/pallets/click) (`8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`) using the **Google Gemini API (`google-genai`)**.

## Pipeline Architecture
- `src/task_factory/repo_analyzer.py` — Clones/verifies clean git baseline, indexes `src/click/*.py` via AST (including `__init__` parameters & methods), and runs baseline `pytest` to capture `pass_to_pass` tests.
- `src/task_factory/diversity_planner.py` — Plans 5 substantively distinct feature tasks across unique Click subsystems with Jaccard dissimilarity enforcement (`<= 0.45`).
- `src/task_factory/task_synthesizer.py` — Synthesizes `instruction.md`, search/replace implementation edits, and `fail_to_pass` pytest suites with an iterative verification-and-repair loop.
- `src/task_factory/sandbox_verifier.py` — Validates `nop` (`reward=0.0`), `oracle` (`reward=1.0`), full regression safety, and AST/operator mutation testing in isolated git worktrees.
- `src/task_factory/harbor_packager.py` — Emits Harbor v0.25.x task packages validated directly by `harbor.models.task.task.Task`.
- `src/task_factory/llm_client.py` — Resilient `google-genai` structured output client with automatic model and key failover.
- `src/task_factory/cli.py` — `clickforge` CLI (`analyze`, `run`, `repair`, `verify`).

## Generated Harbor v0.25.x Task Package Structure
```text
tasks/<task_id>/
├── task.toml                # Harbor 1.4 manifest with 40-char base_commit metadata
├── instruction.md           # Complete feature requirement document
├── environment/
│   └── Dockerfile           # Builds pallets/click at base_commit (+ git, less, pytest)
├── solution/
│   ├── patch.diff           # Verified git unified diff
│   └── solve.sh             # Applies patch.diff inside /app
└── tests/
    ├── fail_to_pass.json    # New feature pytest node IDs
    ├── pass_to_pass.json    # Verified baseline regression node IDs
    ├── test_feature_*.py    # Feature test suite
    ├── grade.py             # JUnit XML scorer writing /logs/verifier/reward.txt
    └── test.sh              # Harbor verifier entrypoint
```

## Quick Start (Local)
```powershell
# 1. Activate environment
.\.venv\Scripts\Activate.ps1

# 2. Run Task Factory unit tests
pytest -v

# 3. Verify baseline repository & index AST
clickforge analyze --repo-path repos/click --base-ref 8.5.1

# 4. Set Gemini API key and generate 5 Harbor v0.25.x tasks
$env:GEMINI_API_KEY = "<your-key>"
clickforge run --repo-path repos/click --base-ref 8.5.1 --num-tasks 5

# 5. Re-validate packaged tasks (add --harbor-docker when Docker Desktop is running)
clickforge verify --tasks-dir tasks
```

## Running ClickForge via Docker
```bash
docker build -t clickforge .
docker run --rm -e GEMINI_API_KEY="$GEMINI_API_KEY" -v "$(pwd)/tasks:/workspace/tasks" -v "$(pwd)/validation_evidence:/workspace/validation_evidence" clickforge run --num-tasks 5
```

## Validation Evidence & Documentation
- [Harbor Docker CI Evidence](validation_evidence/HARBOR_DOCKER_EVIDENCE.md) (`5/5` tasks passing `nop=0.0` and `oracle=1.0` across `2,434` Linux container regression tests)
- [Validation Summary](validation_evidence/VALIDATION_SUMMARY.md) (`14/14` mutants killed across all 5 tasks)
- [Technical Explanation](docs/TECHNICAL_EXPLANATION.md)
- [Walkthrough Demo Guide](docs/DEMO_WALKTHROUGH.md)
- GSD Planning State: [.gsd/STATE.md](.gsd/STATE.md), [.gsd/PLAN.md](.gsd/PLAN.md)
