# Innodata AI Hackathon — Track 1 Context

## Hackathon Specifications
- **Track:** Track 1 — Coding Task Factory
- **Target Repository:** `https://github.com/pallets/click` (Python / `pytest`)
- **Framework:** Harbor `v0.25.x` (`harbor==0.25.*`)
- **LLM Provider:** Google Gemini API (`google-genai`)
- **Goal:** Build an automated task-generation pipeline that reads a local clone of `pallets/click` checked out at a verified baseline commit and produces 5 distinct, substantively different feature-development Harbor v0.25.x task packages.

## Strict Compliance Rules
1. **Feature-development only:** Tasks must introduce new features or change existing behavior. Bug fixes are out of scope.
2. **Verified clean baseline commit:** Every task starts from a real, stable commit (release tag ideal) of `pallets/click` where all existing tests pass, recorded as a 40-char hash under `base_commit` in `task.toml`.
3. **Substantive variation:** The 5 generated tasks must differ in behavior, rules, or interactions — not simple rewording/renaming.
4. **Harbor v0.25.x Validation Matrix:**
   - `nop` run (`harbor run -p <task_dir> -a nop -k 1 -o <out_dir> --no-delete -y`) -> Reward `0.0` (existing regression tests pass, new feature tests fail).
   - `oracle` run (`harbor run -p <task_dir> -a oracle -k 1 -o <out_dir> --no-delete -y`) -> Reward `1.0` (both existing regression and new feature tests pass).
5. **Security & Isolation:** No tasks creating/exploiting vulnerabilities, no malicious code, no tests requiring external network access or real credentials.
6. **Submission Deliverables:**
   - Runnable source code + setup/execution instructions
   - 5 inspectable sample task packages tagged to the starting commit
   - Validation evidence (logs, metrics, failure cases, mutation testing evidence)
   - Technical explanation (design decisions, assumptions, model choices, variation strategy)
   - Walkthrough demo guide
