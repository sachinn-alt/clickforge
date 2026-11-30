# ClickForge — Post-Generation Execution & Submission Plan

**Goal:** Take our working, verified 5-task `pallets/click` Task Factory (`ClickForge`) to a submission-ready, judge-proof Innodata AI Hackathon Track 1 package.

---

## Phase A — Containerized Harbor Validation (Highest Priority)
*Judges execute `harbor run -p <task_dir> -a nop` (`0.0`) and `-a oracle` (`1.0`) inside Docker.*

1. **Enable Docker execution (two paths):**
   - **Local Windows:** Enable WSL2 (`wsl --install`) + install Docker Desktop, then run:
     ```powershell
     .\.venv\Scripts\clickforge.exe verify --tasks-dir tasks --harbor-docker
     ```
   - **Cloud / CI fallback (zero local setup):** Add `.github/workflows/harbor-verify.yml` on `ubuntu-latest` (which has Docker pre-installed) to run `harbor run -a nop` and `harbor run -a oracle` on all 5 tasks in `tasks/` and upload the Harbor trial logs as CI artifacts.
2. **Verify Linux container parity:** Confirm `environment/Dockerfile` builds cleanly, `solution/solve.sh` applies `patch.diff` with zero errors, and `tests/test.sh` writes `/logs/verifier/reward.txt` (`0.0` for `nop`, `1.0` for `oracle`).

---

## Phase B — Task Quality, Diversity & Mutation Hardening
*Judging weight emphasizes task quality, requirement clarity, and validation evidence.*

1. **Audit all 5 `instruction.md` files** for ambiguity, missing edge-case specs, or unintended hints:
   - `tasks/core-context-resource-cleanup-callback/instruction.md`
   - `tasks/decorators-command-alias-list/instruction.md`
   - `tasks/formatting-custom-dl-colspec/instruction.md`
   - `tasks/types-ip-address-param-type/instruction.md`
   - `tasks/termui-prompt-validator-callback/instruction.md`
2. **Harden mutation kill rate on `types-ip-address-param-type`:**
   - Currently `2/5` (`40%`) mutants killed. Expand `tests/test_feature_types_ip_address_param_type.py` (e.g., whitespace stripping, pre-constructed `IPv4Address`/`IPv6Address` pass-through, invalid non-string input, `allow_ipv6=False` with `IPv6Address` object) so killed mutants rise toward `80–100%`.
3. **Run Click style/type checks (`ruff` / `mypy`)** on the patched `repos/click` worktrees to ensure generated patches conform cleanly to `pallets/click` coding standards.

---

## Phase C — Pipeline Repeatability & Packaging Audit
*Judges test automated pipeline reliability from a clean checkout.*

1. **Clean reproducibility dry-run:** Sync `pyproject.toml` and `README.md` instructions with verified `.venv` setup, verify `clickforge run --num-tasks 5` runs deterministically with `--model gemini-3.5-flash-lite` (defaulting `config.py` / `cli.py` to the fastest live model chain), and containerize `ClickForge` itself if desired (`Dockerfile.factory`).
2. **Audit `.gitignore` & clean repo state:** Initialize `git` in `innodata-ai-hackathon/`, verify `.env` and `repos/` are excluded so no API keys or cloned upstream repos bloat the submission archive.

---

## Phase D — Final Deliverables & Walkthrough Demo
1. **Enrich `docs/TECHNICAL_EXPLANATION.md`:** Document actual failure modes observed & solved during build (e.g., `core.py` context slicing, Click `_cmd` suffix stripping, cross-file `__init__.py` exports, `503`/`504` LLM failover, and mutation testing results).
2. **Capture Validation Evidence:** Save final `harbor run` logs (`nop` & `oracle` rewards) alongside `validation_evidence/VALIDATION_SUMMARY.md` and `validation_evidence/validation_report.json`.
3. **Record Walkthrough Demo:** Follow `docs/DEMO_WALKTHROUGH.md` to record an end-to-end demo showing `pytest`, `clickforge analyze`, `clickforge run` / `verify`, and `harbor run` results.
