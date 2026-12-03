# ClickForge — Walkthrough Demo Guide

## Prerequisites
1. Python 3.11+ and `git` installed (or Docker to run the containerized factory).
2. Virtual environment active with `clickforge` and `harbor==0.25.*` installed:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
3. Set your Gemini API key:
   ```powershell
   $env:GEMINI_API_KEY = "<your-api-key>"
   ```

## Step 1: Verify the Factory & Baseline Repository
```powershell
pytest -v
clickforge analyze --repo-path repos/click --base-ref 8.5.1
```
- Runs all 12 unit & integration tests (diversity audit, AST mutant generation, spec validation, Harbor packaging, blind-agent mock test, worktree verification, multi-match `EditApplicationError`, static lint/type gate, and cross-OS `grade.py` tamper enforcement).
- Confirms clean checkout at `pallets/click` tag `8.5.1` (`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`) and runs the 2,351 baseline tests.

## Step 2: Generate 5 Diverse Harbor v0.25.x Tasks (with AST Mutation & Blind Agent Eval)
```powershell
clickforge run --repo-path repos/click --base-ref 8.5.1 --num-tasks 5 --output-dir tasks --evidence-dir validation_evidence
```
- Plans 5 orthogonal tasks across Click subsystems (`core`, `termui`, `formatting`, `testing`, `types`), resampling automatically if needed.
- Enforces 5-section `instruction.md` specs, `nop = 0.0`, `oracle = 1.0`, full 2,351-test regression integrity, AST mutation testing, and blind-agent solvability evaluation.
- Outputs `validation_evidence/VALIDATION_SUMMARY.md`, `validation_evidence/validation_report.json`, and the interactive `validation_evidence/report.html` dashboard.

## Step 3: Inspect the Interactive Dashboard & Run Harbor Container Validation
- Open `validation_evidence/report.html` in a browser to inspect the pairwise Jaccard diversity matrix, AST mutant kill breakdown, and blind agent results.
- Run Harbor container validation (`nop` -> `0.0`, `oracle` -> `1.0`) locally with Docker or inspect the live GitHub Actions workflow `.github/workflows/harbor-verify.yml`:
```powershell
harbor run -p tasks/core-context-resource-cleanup-callback -a nop -k 1 -o out/nop --no-delete -y
harbor run -p tasks/core-context-resource-cleanup-callback -a oracle -k 1 -o out/oracle --no-delete -y
```

## 90-Second Demo Video Recording Checklist
1. **0:00–0:20 (Problem & Architecture):** Show `README.md` / `ClickForge_Solution_Deck.pdf` slides 1–5; explain automated Harbor `v0.25.0` task generation for `pallets/click` (`8.5.1`).
2. **0:20–0:45 (Factory Quality Gates):** Run `pytest -v` (`12/12` passing) and `clickforge verify --tasks-dir tasks` showing `5/5` (`nop=0.0`, `oracle=1.0`, `29/29 = 100%` AST mutants killed).
3. **0:45–1:10 (Interactive Evidence Dashboard & Specs):** Open `validation_evidence/report.html` in Chrome to show pairwise Jaccard diversity, task packages (`instruction.md`, `patch.diff`, `tests/`), and `3/5` (`60%`) blind-agent benchmark results.
4. **1:10–1:30 (Real Docker CI Proof):** Open `https://github.com/sachinn-alt/clickforge/actions/runs/47128033498` showing all `6/6` Linux Harbor Docker jobs green (`2,434` tests passing, `0` failed, `0` missing).
