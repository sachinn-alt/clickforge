# ClickForge Validation Evidence Report

- **Repository:** `pallets/click` (`https://github.com/pallets/click`)
- **Base Ref / Commit:** `8.5.1` @ `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1`
- **Baseline Regression Suite:** 2351 passed, 108 skipped
- **Generated Tasks:** 5

| Task ID | Subsystem | Feature Axis | Harbor Valid | Baseline (`nop`) | Oracle | AST Mutation Kill | Blind Agent | Repairs |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `core-context-resource-cleanup-callback` | `core` | Lifecycle resource management and cleanup callbacks | PASS | 0.0 (4 fail) | 1.0 (4 pass) | 6/6 (100%) | 1.00 (4/4) | 0 |
| `termui-progress-bar-eta-formatter` | `termui` | progress bar display and formatting | PASS | 0.0 (3 fail) | 1.0 (3 pass) | 5/5 (100%) | 0.00 (0/3) | 0 |
| `formatting-custom-definition-list-separator` | `formatting` | Help text layout and custom definition list formatting | PASS | 0.0 (3 fail) | 1.0 (3 pass) | 6/6 (100%) | 1.00 (3/3) | 3 |
| `testing-cli-runner-mixed-stream-assertion` | `testing` | CLI execution test assertion helpers | PASS | 0.0 (4 fail) | 1.0 (4 pass) | 6/6 (100%) | 1.00 (4/4) | 0 |
| `types-bounded-numeric-histogram-type` | `types` | Numerical parameter validation with discrete step constraints | PASS | 0.0 (7 fail) | 1.0 (7 pass) | 6/6 (100%) | 0.00 (0/1) | 4 |
