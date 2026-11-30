# ClickForge — Walkthrough Demo Guide

## Prerequisites
1. Python 3.11+ and `git` installed.
2. Virtual environment active with `clickforge` and `harbor==0.25.*` installed:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
3. Set your Gemini API key:
   ```powershell
   $env:GEMINI_API_KEY = "<your-api-key>"
   ```
4. (Optional for container validation) Docker Desktop running on `PATH`.

## Step 1: Verify the Factory & Baseline Repository
```powershell
pytest -v
clickforge analyze --repo-path repos/click --base-ref 8.5.1
```
- Confirms clean checkout at `pallets/click` tag `8.5.1` (`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`).
- Runs all baseline tests and writes `validation_evidence/repo_context.json`.

## Step 2: Generate 5 Diverse Harbor v0.25.x Tasks
```powershell
clickforge run --repo-path repos/click --base-ref 8.5.1 --num-tasks 5 --output-dir tasks --evidence-dir validation_evidence
```
- Plans 5 tasks across 5 distinct Click subsystems.
- Synthesizes `instruction.md`, `solution/patch.diff`, and `tests/test_feature_*.py`.
- Verifies baseline (`reward=0.0`), oracle (`reward=1.0`), regression integrity, and mutation testing in isolated git worktrees.
- Packages each task into `tasks/<task_id>/` and outputs `validation_evidence/VALIDATION_SUMMARY.md`.

## Step 3: Inspect & Run Harbor Validation Matrix (Docker)
```powershell
clickforge verify --tasks-dir tasks --harbor-docker
```
Or run Harbor directly per task:
```powershell
harbor run -p tasks/<task_id> -a nop -k 1 -o out/nop -y
harbor run -p tasks/<task_id> -a oracle -k 1 -o out/oracle -y
```
Expected rewards: `nop` -> `0.0`, `oracle` -> `1.0`.
