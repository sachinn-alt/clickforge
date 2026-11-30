# ClickForge — Technical Explanation (Innodata AI Hackathon Track 1)

## 1. Architecture Overview
**ClickForge** is an automated Coding Task Factory pipeline that ingests a clean, verified release commit of [`pallets/click`](https://github.com/pallets/click) and synthesizes 5 substantively distinct, Harbor v0.25.x compliant feature-development task packages.

```text
pallets/click @ 8.5.1 (cf19179e8e2fd54c601378cec9e0d21bb12b6fb1)
   │
   ▼  [1] repo_analyzer.py
   │   • Clean git checkout check + 40-char commit capture
   │   • AST module/class/function indexing across src/click/*.py
   │   • Full baseline pytest run -> verified pass_to_pass node IDs
   ▼  [2] diversity_planner.py (Google Gemini)
   │   • Plans 5 tasks across 5 distinct ClickSubsystem enums
   │   • Enforces Jaccard behavioral-rule dissimilarity <= 0.45
   │   • Cross-checks recent git commit subjects to avoid upstream duplication
   ▼  [3] task_synthesizer.py + sandbox_verifier.py
   │   • Reads full target module(s) & Click test conventions
   │   • Generates instruction.md, search/replace edits, & pytest suite
   │   • Isolated git worktree verification:
   │       (a) Baseline (nop): fail_to_pass MUST fail, pass_to_pass MUST pass
   │       (b) Oracle (patch): fail_to_pass & pass_to_pass MUST all pass
   │       (c) Mutation Testing: injects AST/operator mutants on changed lines
   │   • Auto-repair loop (up to 3 iterations) feeds exact tracebacks back to Gemini
   ▼  [4] harbor_packager.py
       • Emits Harbor v0.25.x task package (task.toml, instruction.md,
         environment/Dockerfile, solution/solve.sh + patch.diff, tests/*)
       • Validates package via native harbor.models.task.task.Task.is_valid_dir()
```

## 2. Key Design Decisions & Assumptions
1. **Target Repository (`pallets/click` @ `8.5.1`):**
   - Clean, dependency-light Python CLI library with fast `pytest` execution (~9s for 2,351 tests) and well-separated subsystems (`core`, `decorators`, `formatting`, `parser`, `shell_completion`, `termui`, `types`, `testing`, `utils`).
2. **Search-and-Replace Edits + Deterministic `git diff`:**
   - Asking LLMs to emit raw unified diffs frequently causes hunk line-offset mismatches. Instead, `task_synthesizer.py` generates structured `SearchReplaceEdit` blocks verified for unique match in an isolated `git worktree`, then runs `git diff` to produce an exact, guaranteed-applicable `solution/patch.diff`.
3. **Harbor v0.25.x Native Schema Fidelity:**
   - `task.toml` is serialized directly via `harbor.models.task.config.TaskConfig.model_dump_toml()` (`schema_version = "1.4"`) and validated with `harbor.models.task.task.Task`.
   - `tests/test.sh` delegates to `tests/grade.py`, which parses JUnit XML outputs for both `fail_to_pass.json` and the regression suite, writing `/logs/verifier/reward.txt` (`0.0` if any regression fails; `1.0` if all feature tests pass; fractional `passed / total` otherwise) without aborting early when `fail_to_pass` fails on the `nop` baseline.
   - All `.sh` and `.diff` files are forced to Unix LF (`\n`) line endings even when generated on Windows.
4. **Model Choice (`google-genai`):**
   - Uses Google's `google-genai` SDK with Pydantic `response_schema` structured outputs (`gemini-2.5-flash` default, overridable via `--model` or `GEMINI_MODEL`) for deterministic JSON conformance and low-latency repair loops.
5. **Task Variation Strategy:**
   - `diversity_planner.py` constrains each task to a unique `ClickSubsystem`, a unique `feature_axis`, non-overlapping `target_files`, and a lexical Jaccard similarity ceiling (`<= 0.45`) over behavioral rules, automatically retrying if any overlap is detected.
6. **Mutation Testing:**
   - `sandbox_verifier.py` mutates added/modified Python lines in `src/click/` (inverting `==`/`!=`, `is None`/`is not None`, `>=`/`<=`, `True`/`False`, and return values) to verify that the generated `fail_to_pass` suite actually detects broken implementations rather than trivially passing.

## 3. Reused Components
- **Harbor (`harbor==0.25.0`)**: `TaskConfig`, `Task`, and `harbor run` CLI.
- **Google GenAI SDK (`google-genai`)**: Structured JSON schema generation.
- **Pytest (`pytest`) & Git Worktrees**: Isolated sandbox evaluation and JUnit XML reporting.
