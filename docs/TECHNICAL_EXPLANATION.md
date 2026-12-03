# ClickForge — Technical Explanation (Innodata AI Hackathon Track 1)

## 1. Architecture Overview
**ClickForge** is a fully automated Coding Task Factory pipeline that ingests a clean, verified release commit of [`pallets/click`](https://github.com/pallets/click) (`8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`) and manufactures 5 substantively distinct, Harbor `v0.25.x` compliant feature-development task packages with zero manual corrections.

```text
pallets/click @ 8.5.1 (cf19179e8e2fd54c601378cec9e0d21bb12b6fb1)
   │
   ▼  [1] repo_analyzer.py
   │   • Clean git checkout check + 40-char commit capture
   │   • AST module/class/__init__/method indexing across src/click/*.py
   │   • Full baseline pytest run (2,351 passed) -> verified pass_to_pass node IDs
   ▼  [2] diversity_planner.py (Google Gemini)
   │   • Plans 5 tasks across 5 distinct ClickSubsystem enums
   │   • Enforces pairwise Jaccard behavioral-rule dissimilarity <= 0.45
   │   • Automatically resamples replacement subsystems if a candidate proves intractable
   ▼  [3] task_synthesizer.py + sandbox_verifier.py
   │   • AST-excerpted cross-module context (__init__.py / core.py classes)
   │   • Enforces 5-section spoiler-free instruction.md specification schema
   │   • Isolated git worktree 4-gate verification:
   │       (a) Baseline (nop) gate: ALL fail_to_pass tests MUST fail (reward = 0.0)
   │       (b) Static compile + lint/types (`py_compile`, `ruff check --select=E9,F,B`, `mypy --platform linux src`) + Oracle gate: ALL fail_to_pass tests MUST pass
   │       (c) Full Regression gate: all 2,351 existing Click tests MUST pass (and Harbor `grade.py` verifies `0` deleted/missing baseline tests)
   │       (d) AST Mutation Testing: Python AST mutations on changed lines with `>= 85%` automated gate (29/29 killed = 100%)
   │   • Automated spec-alignment audit (`audit_spec_alignment`) ensures `instruction.md` covers all tested flags/errors cleanly without spoilers
   ▼  [4] agent_evaluator.py (Blind Agent Solvability Check)
   │   • Evaluates a blind Gemini coding agent given ONLY instruction.md + unmodified repo
   │   • Empirically validates specification clarity & non-triviality (3/5 solved by flash-lite vs 5/5 oracle)
   ▼  [5] harbor_packager.py + report_generator.py + Docker CI
       • Emits Harbor v0.25.x packages validated via harbor.models.task.task.Task.is_valid_dir()
       • Emits interactive HTML validation dashboard (report.html), Markdown, & JSON evidence
       • Dynamically executes containerized `harbor run -a nop` & `-a oracle` matrix in GitHub Actions
```

## 2. Key Design Decisions & Observed Failure Cases Resolved
1. **Search-and-Replace Edits + Closest-Match Diagnostics (`sandbox_verifier.py`):**
   - Asking LLMs for raw unified diffs leads to hunk line-offset mismatches. `ClickForge` generates structured `SearchReplaceEdit` blocks applied in an isolated `git worktree` (with a stripped-line unique-match fallback and `difflib` closest-line excerpts on error), then runs `git diff` to emit an exact LF `solution/patch.diff`.
2. **Eliminating Upstream Feature Duplication (`repo_analyzer.py`):**
   - Early planning runs proposed features that already existed in Click (e.g., `HelpFormatter.indentation()` and `OptionParser.allow_interspersed_args`) because initial AST summaries truncated method lists. Expanding AST indexing to include full `__init__` signatures and all public methods eliminated duplicate proposals.
3. **AST Class Excerpting & Cross-File Context (`task_synthesizer.py`):**
   - `src/click/core.py` exceeds 3,800 lines (~150 KB), triggering `503` / `ReadTimeout` failures when sent raw alongside `decorators.py`. AST class excerpting (`extract_relevant_core_sections`) extracts only relevant class ASTs (`Context`, `Command`, `Group`, `Parameter`, `Option`, `Argument`) while auto-including `src/click/__init__.py` for top-level exports.
4. **Linux Container Parity Discovery (`harbor-verify.yml`):**
   - Running real Harbor `v0.25.0` Docker containers on `ubuntu-latest` revealed that `python:3.12-slim` lacked the `less` binary, causing 24 existing Click `test_echo_via_pager` regression tests to fail inside containers despite passing locally. Adding `less` to `_render_dockerfile()` in `harbor_packager.py` resolved all 2,434 Linux container regression tests (`0` failures across all 10 `nop`/`oracle` runs).
5. **Candidate Resampling & Strict Baseline `0.0` Gate:**
   - Any `fail_to_pass` test passing on unmodified Click is rejected before full regression runs, keeping repair loops fast (~2–5s) and strictly enforcing `nop = 0.0`.
   - When an idea proves overly brittle for the generator model (e.g., closure-scoped `typing.get_type_hints()` or 40-line `Option.__init__` edits), `plan_replacement_feature()` automatically resamples an unused subsystem (`termui`, `testing`), ensuring 5/5 verified tasks without manual edits.
6. **AST-Level Mutation Testing (`generate_ast_mutants` & `check_mutation_threshold`):**
   - Parses modified files with Python's `ast` module and applies character-offset semantic mutations inside modified function bodies (`==`/`!=`, `is`/`is not`, `and`/`or`, `not`, `if False`/`True`, integer perturbation, `return None`, call deletion), automatically rejecting and repairing any task below an **85%** kill rate. Across all 5 generated tasks, **29 of 29 AST mutants (100%)** were killed by `fail_to_pass` suites.
7. **Blind Agent Solvability & Difficulty Discrimination (`agent_evaluator.py`):**
   - Running a blind `gemini-3.5-flash-lite` agent seeing **only** `instruction.md` yielded **3/5 (`60%`) full solves** (`core-context-resource-cleanup-callback`: `1.00`, `formatting-custom-definition-list-separator`: `1.00`, `testing-cli-runner-mixed-stream-assertion`: `1.00`, zero regressions) vs **`0.0` for `nop`** and **`1.0` across all 5 for `oracle`** — demonstrating both requirement clarity and genuine non-trivial task difficulty.

## 3. Reused Components & Declared Models/Tools
- **Harbor (`harbor==0.25.0`)**: `TaskConfig`, `Task`, and `harbor run` CLI.
- **Google GenAI SDK (`google-genai`)**: `gemini-3.5-flash-lite` with automatic failover across `gemini-3.1-flash-lite`, `gemini-3.8-flash`, and `gemini-3.7-flash`.
- **Pytest (`pytest`), Python `ast`, & Git Worktrees**: Isolated sandbox evaluation, AST mutation testing, and JUnit XML reporting.
