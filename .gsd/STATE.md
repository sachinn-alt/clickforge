# GSD Project State — ClickForge

**Last Updated:** 2026-11-30  
**Repository:** `https://github.com/sachinn-alt/clickforge` (Public)  
**Overall Status:** 5/5 Harbor v0.25.0 tasks verified with 100% baseline (`0.0`), 100% oracle (`1.0`), 0 regressions across 2,351 Click tests, and 14/14 (100%) mutation kill rate. GitHub Actions Harbor Docker CI workflow configured.

## Verified Tasks (`tasks/`)
1. `core-context-resource-cleanup-callback` (`core`) — `nop=0.0`, `oracle=1.0`, mutants `2/2` (100%)
2. `decorators-command-alias-list` (`decorators`) — `nop=0.0`, `oracle=1.0`, mutants `5/5` (100%)
3. `formatting-custom-dl-colspec` (`formatting`) — `nop=0.0`, `oracle=1.0`, mutants `1/1` (100%)
4. `types-ip-address-param-type` (`types`) — `nop=0.0`, `oracle=1.0`, mutants `5/5` (100%)
5. `termui-prompt-validator-callback` (`termui`) — `nop=0.0`, `oracle=1.0`, mutants `1/1` (100%)

## CI Validation
- `.github/workflows/harbor-verify.yml` runs `pytest -v` and the 5-task `harbor run -a nop` / `harbor run -a oracle` Docker matrix on `ubuntu-latest`.
