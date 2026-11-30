# ClickForge — Technical Explanation (Innodata AI Hackathon Track 1)

## 1. Architecture Overview
**ClickForge** is an automated Coding Task Factory pipeline that ingests a clean, verified release commit of [`pallets/click`](https://github.com/pallets/click) (`8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`) and synthesizes 5 substantively distinct, Harbor `v0.25.x` compliant feature-development task packages.

```text
pallets/click @ 8.5.1 (cf19179e8e2fd54c601378cec9e0d21bb12b6fb1)
   │
   ▼  [1] repo_analyzer.py
   │   • Clean git checkout check + 40-char commit capture
   │   • AST module/class/__init__/method indexing across src/click/*.py
   │   • Full baseline pytest run (2,351 passed) -> verified pass_to_pass node IDs
   ▼  [2] diversity_planner.py (Google Gemini)
   │   • Plans 5 tasks across 5 distinct ClickSubsystem enums
   │   • Enforces Jaccard behavioral-rule dissimilarity <= 0.45
   │   • Cross-checks recent git commit subjects & existing symbols to prevent duplication
   ▼  [3] task_synthesizer.py + sandbox_verifier.py
   │   • Reads full target module(s), cross-module helpers (__init__.py / core.py), & test style
   │   • Generates instruction.md, search/replace edits, & pytest suite
   │   • Isolated git worktree verification:
   │       (a) Fast Baseline (nop) gate: ALL fail_to_pass tests MUST fail
   │       (b) Fast Oracle gate: ALL fail_to_pass tests MUST pass
   │       (c) Full Regression gate: all 2,351 existing Click tests MUST pass
   │       (d) Mutation Testing: injects AST/operator mutants on changed lines
   │   • Auto-repair loop feeds exact tracebacks, previous patch_diff, and test code back to Gemini
   ▼  [4] harbor_packager.py + CI (.github/workflows/harbor-verify.yml)
       • Emits Harbor v0.25.x task package (task.toml, instruction.md,
         environment/Dockerfile, solution/solve.sh + patch.diff, tests/*)
       • Validates package via native harbor.models.task.task.Task.is_valid_dir()
       • Executes containerized `harbor run -a nop` & `-a oracle` matrix in GitHub Actions
```

## 2. Key Design Decisions & Observed Failure Cases Resolved
1. **Search-and-Replace Edits + Deterministic `git diff`:**
   - Asking LLMs to emit raw unified diffs frequently causes hunk line-offset mismatches. Instead, `task_synthesizer.py` generates structured `SearchReplaceEdit` blocks applied in an isolated `git worktree` (with a stripped-line unique-match fallback for minor whitespace variance), then runs `git diff` to emit an exact LF `solution/patch.diff`.
2. **Eliminating False Upstream Duplication (`repo_analyzer.py`):**
   - Early planning runs proposed features that already existed in Click (e.g., `HelpFormatter.indentation()` and `OptionParser.allow_interspersed_args`) because initial AST indexing truncated method lists. Expanding AST indexing to include full `__init__` parameter signatures and all public methods eliminated duplicate proposals.
3. **Cross-File Context & Targeted Excerpts (`task_synthesizer.py`):**
   - Adding top-level symbols like `click.IPAddress` requires updating `src/click/__init__.py` in addition to `src/click/types.py`; similarly, `@click.command(aliases=...)` requires updating both `src/click/decorators.py` and `Command`/`Group` in `src/click/core.py`. Automatically injecting `__init__.py` and a focused ~660-line `Command`/`Group` excerpt from `core.py` solved cross-file failures while avoiding oversized prompt timeouts.
4. **Strict Baseline `0.0` Gate & Repair Seeding:**
   - Any `fail_to_pass` test that passed on the unmodified baseline commit (such as testing default behavior without the new parameter) is immediately rejected in `sandbox_verifier.py` before running the full 2,351-test regression suite, keeping repair cycles under ~2–5 seconds and strictly enforcing `nop` reward `= 0.0`.
   - `clickforge repair` seeds prior error tracebacks, `patch_diff`, and `test_file_content` so repairs converge quickly (`0–4` repairs across all 5 tasks).
5. **Resilient Gemini Model & Key Failover (`llm_client.py`):**
   - Uses Google's `google-genai` SDK with Pydantic `response_schema` structured outputs and fast failover across `gemini-3.5-flash-lite`, `gemini-3.8-flash`, `gemini-3.7-flash`, `gemini-3.6-flash`, and `gemini-3.1-flash-lite` with `HttpRetryOptions(attempts=1)` and backoff rounds to survive transient `503`/`504` spikes.
6. **Harbor v0.25.x Native Fidelity & Container Validation:**
   - `task.toml` is serialized via `harbor.models.task.config.TaskConfig.model_dump_toml()` (`schema_version = "1.4"`) and validated with `harbor.models.task.task.Task`.
   - `tests/test.sh` invokes `tests/grade.py` without `set -e` early exit so `/logs/verifier/reward.txt` is always written (`0.0` if any regression fails, `1.0` if all feature tests pass, fractional otherwise).
   - `.github/workflows/harbor-verify.yml` runs the containerized `harbor run -a nop` and `-a oracle` matrix on `ubuntu-latest` Docker runners.
7. **Mutation Testing (`sandbox_verifier.py`):**
   - Mutates added/modified lines in `src/click/` (boolean flips, equality/inequality inversions, `is None` / `is not None`, conditional `if False:`, `return None`, standalone call deletion) and verifies that `fail_to_pass` tests catch the broken implementations.

## 3. Reused Components & Declared Models/Tools
- **Harbor (`harbor==0.25.0`)**: `TaskConfig`, `Task`, and `harbor run` CLI.
- **Google GenAI SDK (`google-genai`)**: `gemini-3.5-flash-lite` (with automatic failover across `gemini-3.8-flash`, `gemini-3.7-flash`, `gemini-3.6-flash`, `gemini-3.1-flash-lite`).
- **Pytest (`pytest`) & Git Worktrees**: Isolated sandbox evaluation and JUnit XML reporting.
