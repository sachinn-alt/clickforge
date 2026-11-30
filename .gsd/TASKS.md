# Tasks — ClickForge

## Active Phase: Phase 1 — Harbor v0.25.x Spec Verification & Baseline Setup
- [x] Create `.gsd/` context, project, roadmap, state, and task files
- [ ] Verify `harbor==0.25.*` installation and inspect `TaskConfig`, `Verifier`, `OracleAgent` source schemas
- [ ] Clone `pallets/click` into `repos/click` (gitignored) at a recent stable release tag and run full `pytest` suite
- [ ] Scaffold `pyproject.toml` and `src/task_factory/`

## Upcoming: Phase 2 — Build Automated Task Factory Pipeline
- [ ] Implement `models.py` and `config.py`
- [ ] Implement `repo_analyzer.py` (git operations, AST symbol indexing, pytest collection)
- [ ] Implement `diversity_planner.py` (5-subsystem orthogonal feature planner via `google-genai`)
- [ ] Implement `task_synthesizer.py` (feature spec, patch generation, test generation + repair loop)
- [ ] Implement `sandbox_verifier.py` (baseline check, oracle check, mutation testing)
- [ ] Implement `harbor_packager.py` & `cli.py`
