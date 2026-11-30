# ClickForge Validation Evidence Report

- **Repository:** `pallets/click` (`https://github.com/pallets/click`)
- **Base Ref / Commit:** `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`
- **Baseline Regression Suite:** 2351 passed, 108 skipped
- **Generated Tasks:** 5

| Task ID | Subsystem | Feature Axis | Harbor Valid | Baseline (`nop`) | Oracle | Mutation Kill | Repairs |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `core-context-resource-cleanup-callback` | `core` | context resource lifecycle management | PASS | 0.0 (3 fail) | 1.0 (3 pass) | 2/2 (100%) | 1 |
| `decorators-command-alias-list` | `decorators` | command decoration and registration convenience | PASS | 0.0 (3 fail) | 1.0 (3 pass) | 5/5 (100%) | 3 |
| `formatting-custom-dl-colspec` | `formatting` | help formatting definition list layout | PASS | 0.0 (4 fail) | 1.0 (4 pass) | 1/1 (100%) | 4 |
| `types-ip-address-param-type` | `types` | parameter type validation and parsing | PASS | 0.0 (6 fail) | 1.0 (6 pass) | 5/5 (100%) | 2 |
| `termui-prompt-validator-callback` | `termui` | terminal user prompt input validation | PASS | 0.0 (4 fail) | 1.0 (4 pass) | 1/1 (100%) | 0 |
