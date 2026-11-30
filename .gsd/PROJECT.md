# Project: ClickForge — Automated Harbor v0.25.x Task Factory for `pallets/click`

## Vision
**ClickForge** is an automated, repeatable Coding Task Factory pipeline built in Python that analyzes a verified baseline commit of `pallets/click`, plans diverse non-upstream feature-development specifications across distinct subsystems of Click, synthesizes reference implementations (`solution/solve.sh` + git patch), constructs isolated feature + regression test suites (`tests/fail_to_pass.json`, `tests/pass_to_pass.json`, `tests/test.sh`), packages Harbor v0.25.x task directories (`task.toml`, `instruction.md`, `environment/Dockerfile`), and runs automated local + mutation + Harbor validation.

## Target Architecture
```text
innodata-ai-hackathon/
├── .gsd/                       # GSD project state, roadmap, context, and tasks
├── src/task_factory/           # Core automated Task Factory package
│   ├── cli.py                  # CLI entrypoint (`clickforge`)
│   ├── config.py               # Settings, paths, Gemini & Harbor configs
│   ├── repo_analyzer.py        # Git clone/checkout, AST/module indexer, pass_to_pass discovery
│   ├── diversity_planner.py    # 5-axis feature variation & deduplication planner (Gemini)
│   ├── task_synthesizer.py     # Generates instruction.md, reference patch, & fail_to_pass tests
│   ├── sandbox_verifier.py     # Local pytest + git patch + mutation testing validator
│   ├── harbor_packager.py      # Emits Harbor v0.25.x task packages & runs harbor CLI checks
│   └── models.py               # Pydantic schemas for specs, tasks, validation reports
├── tests/                      # Unit & integration tests for the Task Factory itself
├── tasks/                      # Generated Harbor v0.25.x task packages (5 distinct tasks)
├── docs/                       # Technical Explanation & Walkthrough Demo guide
├── validation_evidence/        # Collected test logs, mutation reports, Harbor metrics
├── pyproject.toml
└── README.md
```

## Key Technical Choices
- **Target Repo:** `pallets/click` (Python, `pytest`, fast test execution, clean modular architecture across `core.py`, `decorators.py`, `formatting.py`, `parser.py`, `shell_completion.py`, `termui.py`, `types.py`, `testing.py`, `utils.py`).
- **LLM Engine:** `google-genai` (`gemini-2.5-pro` / `gemini-2.5-flash` configurable) with structured JSON outputs and deterministic verification loops (auto-repair on patch/test failures).
- **Harbor Spec:** Exact match to installed `harbor==0.25.*` schemas.
