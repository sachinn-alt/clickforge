"""Harbor v0.25.x task package emitter, schema validator, and Harbor CLI runner."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from harbor.models.task.config import TaskConfig
from harbor.models.task.task import Task

from task_factory.models import (
    FeatureIdea,
    RepoContext,
    SynthesizedTaskPayload,
)


def _render_dockerfile(repo_url: str, base_commit: str) -> str:
    return (
        "FROM python:3.12-slim\n\n"
        "RUN apt-get update \\\n"
        "    && apt-get install -y --no-install-recommends git less \\\n"
        "    && rm -rf /var/lib/apt/lists/*\n\n"
        "WORKDIR /app\n\n"
        f"RUN git clone {repo_url}.git /app \\\n"
        f"    && git checkout {base_commit} \\\n"
        "    && pip install --no-cache-dir -e . pytest\n"
    )


def _render_solve_sh() -> str:
    return (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "cd /app\n"
        "git apply /solution/patch.diff\n"
    )


def _render_test_sh() -> str:
    return (
        "#!/usr/bin/env bash\n"
        "set -uo pipefail\n"
        "mkdir -p /logs/verifier\n"
        "python /tests/grade.py\n"
    )


def _render_grade_py(feature_test_rel: str) -> str:
    feature_basename = Path(feature_test_rel).name
    return f'''"""Harbor verifier grading script for Track 1 reward calculation."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

APP_DIR = Path("/app")
TESTS_DIR = Path("/tests")
VERIFIER_DIR = Path("/logs/verifier")
FEATURE_TEST_NAME = {feature_basename!r}
FEATURE_TEST_REL = {feature_test_rel!r}


def _parse_junit(
    xml_path: Path,
) -> tuple[int, int, int, list[str], set[str], set[str]]:
    if not xml_path.is_file():
        return 0, 1, 0, ["junit_xml_missing"], set(), set()
    tree = ET.parse(xml_path)
    root = tree.getroot()
    passed = 0
    failed = 0
    skipped = 0
    failed_names: list[str] = []
    passed_ids: set[str] = set()
    skipped_ids: set[str] = set()
    for case in root.iter("testcase"):
        classname = case.attrib.get("classname", "")
        name = case.attrib.get("name", "unknown")
        file_attr = case.attrib.get("file", "")
        if file_attr:
            node_id = f"{{file_attr.replace(chr(92), '/')}}::{{name}}"
        elif classname:
            parts = classname.split(".")
            node_id = f"{{'/'.join(parts)}}.py::{{name}}"
        else:
            node_id = name

        if case.find("failure") is not None or case.find("error") is not None:
            failed += 1
            failed_names.append(node_id)
        elif case.find("skipped") is not None:
            skipped += 1
            skipped_ids.add(node_id)
        else:
            passed += 1
            passed_ids.add(node_id)
    return passed, failed, skipped, failed_names, passed_ids, skipped_ids


def main() -> int:
    VERIFIER_DIR.mkdir(parents=True, exist_ok=True)
    src_feature_test = TESTS_DIR / FEATURE_TEST_NAME
    dst_feature_test = APP_DIR / FEATURE_TEST_REL
    dst_feature_test.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_feature_test, dst_feature_test)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP_DIR / "src")

    f2p_targets = json.loads((TESTS_DIR / "fail_to_pass.json").read_text(encoding="utf-8"))
    tmp_root = Path(tempfile.gettempdir())
    f2p_xml = tmp_root / "f2p_junit.xml"
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", f"--junitxml={{f2p_xml}}", *f2p_targets],
        cwd=str(APP_DIR),
        env=env,
        check=False,
    )
    f2p_passed, f2p_failed, _, f2p_failed_names, _, _ = _parse_junit(f2p_xml)
    f2p_total = f2p_passed + f2p_failed

    p2p_path = TESTS_DIR / "pass_to_pass.json"
    expected_p2p: set[str] = set()
    if p2p_path.is_file():
        expected_p2p = set(json.loads(p2p_path.read_text(encoding="utf-8")))

    p2p_xml = tmp_root / "p2p_junit.xml"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            f"--ignore={{FEATURE_TEST_REL}}",
            f"--junitxml={{p2p_xml}}",
        ],
        cwd=str(APP_DIR),
        env=env,
        check=False,
    )
    p2p_passed, p2p_failed, p2p_skipped, p2p_failed_names, p2p_pass_set, p2p_skip_set = _parse_junit(
        p2p_xml
    )
    # Strip OS-dependent pytest parametrize suffixes (e.g., os.sep in [\\foo vs /foo])
    # and verify executed baseline count >= len(expected_p2p) so cross-OS Docker
    # grading matches Windows-captured baselines while catching deleted/renamed tests.
    expected_base = {{node.split("[", 1)[0] for node in expected_p2p}}
    observed_base = {{node.split("[", 1)[0] for node in (p2p_pass_set | p2p_skip_set)}}
    missing_p2p = sorted(expected_base - observed_base) if expected_base else []
    insufficient_p2p = bool(expected_p2p) and (p2p_passed + p2p_skipped) < len(expected_p2p)

    if (
        p2p_failed > 0
        or missing_p2p
        or insufficient_p2p
        or f2p_total == 0
        or f2p_total < len(f2p_targets)
    ):
        reward = 0.0
    elif f2p_passed == f2p_total:
        reward = 1.0
    else:
        reward = round(f2p_passed / f2p_total, 4)

    (VERIFIER_DIR / "reward.txt").write_text(f"{{reward}}\\n", encoding="utf-8")
    (VERIFIER_DIR / "details.json").write_text(
        json.dumps(
            {{
                "reward": reward,
                "fail_to_pass": {{
                    "passed": f2p_passed,
                    "failed": f2p_failed,
                    "total": f2p_total,
                    "failed_names": f2p_failed_names,
                }},
                "pass_to_pass": {{
                    "passed": p2p_passed,
                    "failed": p2p_failed,
                    "skipped": p2p_skipped,
                    "failed_names": p2p_failed_names[:20],
                    "missing_count": len(missing_p2p),
                    "missing_names": missing_p2p[:20],
                }},
            }},
            indent=2,
        )
        + "\\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


def build_task_toml(
    ctx: RepoContext,
    idea: FeatureIdea,
    *,
    author_name: str = "ClickForge Task Factory",
) -> str:
    """Construct and serialize a Harbor v0.25.x compliant task.toml string."""
    cfg = TaskConfig.model_validate(
        {
            "schema_version": "1.4",
            "task": {
                "name": f"clickforge/{idea.task_id}",
                "version": "0.1.0",
                "description": idea.summary,
                "authors": [{"name": author_name}],
                "keywords": [
                    "pallets/click",
                    "python",
                    "pytest",
                    idea.subsystem.value,
                    idea.feature_axis,
                ],
            },
            "metadata": {
                "repository": ctx.repo_url,
                "repo_name": ctx.repo_name,
                "base_ref": ctx.base_ref,
                "base_commit": ctx.base_commit,
                "license": ctx.license_name,
                "subsystem": idea.subsystem.value,
                "feature_axis": idea.feature_axis,
                "task_type": "feature_development",
            },
            "environment": {
                "os": "linux",
                "workdir": "/app",
                "network_mode": "public",
                "build_timeout_sec": 600.0,
            },
            "agent": {
                "timeout_sec": 600.0,
            },
            "verifier": {
                "timeout_sec": 600.0,
            },
        }
    )
    return cfg.model_dump_toml()


def package_harbor_task(
    output_root: Path,
    ctx: RepoContext,
    idea: FeatureIdea,
    payload: SynthesizedTaskPayload,
    patch_diff: str,
    *,
    author_name: str = "ClickForge Task Factory",
) -> Path:
    """Write a complete Harbor v0.25.x task directory and validate it with Harbor."""
    task_dir = (output_root / idea.task_id).resolve()
    env_dir = task_dir / "environment"
    sol_dir = task_dir / "solution"
    tests_dir = task_dir / "tests"

    for d in (env_dir, sol_dir, tests_dir):
        d.mkdir(parents=True, exist_ok=True)

    (task_dir / "task.toml").write_text(
        build_task_toml(ctx, idea, author_name=author_name),
        encoding="utf-8",
        newline="\n",
    )
    (task_dir / "instruction.md").write_text(
        payload.instruction_md.strip() + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (env_dir / "Dockerfile").write_text(
        _render_dockerfile(ctx.repo_url, ctx.base_commit),
        encoding="utf-8",
        newline="\n",
    )
    (sol_dir / "patch.diff").write_text(
        patch_diff.replace("\r\n", "\n"),
        encoding="utf-8",
        newline="\n",
    )
    (sol_dir / "solve.sh").write_text(
        _render_solve_sh(),
        encoding="utf-8",
        newline="\n",
    )

    feature_basename = Path(payload.test_file_path).name
    (tests_dir / feature_basename).write_text(
        payload.test_file_content.replace("\r\n", "\n"),
        encoding="utf-8",
        newline="\n",
    )

    f2p_list = list(payload.fail_to_pass_tests)
    try:
        tree = ast.parse(payload.test_file_content)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                node_id = f"{payload.test_file_path}::{node.name}"
                if node_id not in f2p_list:
                    f2p_list.append(node_id)
    except SyntaxError:
        pass

    (tests_dir / "fail_to_pass.json").write_text(
        json.dumps(f2p_list, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (tests_dir / "pass_to_pass.json").write_text(
        json.dumps(ctx.pass_to_pass_tests, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (tests_dir / "grade.py").write_text(
        _render_grade_py(payload.test_file_path),
        encoding="utf-8",
        newline="\n",
    )
    (tests_dir / "test.sh").write_text(
        _render_test_sh(),
        encoding="utf-8",
        newline="\n",
    )

    if not validate_harbor_package(task_dir):
        raise ValueError(f"Packaged task failed Harbor Task.is_valid_dir check: {task_dir}")
    return task_dir


def validate_harbor_package(task_dir: Path) -> bool:
    """Validate task structure using Harbor v0.25.x's native Task validator."""
    if not Task.is_valid_dir(task_dir):
        return False
    # Instantiate Task to verify TOML, paths, and instruction parsing end-to-end.
    _ = Task(task_dir)
    required = [
        task_dir / "task.toml",
        task_dir / "instruction.md",
        task_dir / "environment" / "Dockerfile",
        task_dir / "solution" / "solve.sh",
        task_dir / "tests" / "test.sh",
        task_dir / "tests" / "fail_to_pass.json",
        task_dir / "tests" / "pass_to_pass.json",
    ]
    return all(p.is_file() for p in required)


def refresh_harbor_verifier(task_dir: Path) -> bool:
    """Re-render `tests/grade.py` and `tests/test.sh` for an existing packaged task."""
    f2p_path = task_dir / "tests" / "fail_to_pass.json"
    if not f2p_path.is_file():
        return False
    f2p_nodes = json.loads(f2p_path.read_text(encoding="utf-8"))
    if not f2p_nodes:
        return False
    feature_test_rel = f2p_nodes[0].split("::")[0]
    (task_dir / "tests" / "grade.py").write_text(
        _render_grade_py(feature_test_rel),
        encoding="utf-8",
        newline="\n",
    )
    (task_dir / "tests" / "test.sh").write_text(
        _render_test_sh(),
        encoding="utf-8",
        newline="\n",
    )
    return validate_harbor_package(task_dir)


def is_docker_available() -> bool:
    """Return True if Docker daemon is reachable on PATH."""
    docker_exe = shutil.which("docker")
    if not docker_exe:
        return False
    proc = subprocess.run(
        [docker_exe, "info"],
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return proc.returncode == 0


def run_harbor_cli_checks(
    task_dir: Path,
    out_root: Path,
    *,
    harbor_exe: str | None = None,
) -> dict[str, Any]:
    """Run Harbor's `nop` and `oracle` container validation commands."""
    exe = harbor_exe or shutil.which("harbor")
    if not exe:
        candidate = Path(sys.executable).parent / "harbor.exe"
        if candidate.is_file():
            exe = str(candidate)
    if not exe:
        raise FileNotFoundError("harbor CLI executable not found")

    results: dict[str, Any] = {}
    for agent in ("nop", "oracle"):
        agent_out = out_root / task_dir.name / agent
        agent_out.mkdir(parents=True, exist_ok=True)
        cmd = [
            exe,
            "run",
            "-p",
            str(task_dir),
            "-a",
            agent,
            "-k",
            "1",
            "-o",
            str(agent_out),
            "--no-delete",
            "-y",
        ]
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        reward_files = list(agent_out.rglob("reward.txt"))
        reward_val: float | None = None
        if reward_files:
            try:
                reward_val = float(reward_files[0].read_text(encoding="utf-8").strip())
            except ValueError:
                reward_val = None
        results[agent] = {
            "returncode": proc.returncode,
            "reward": reward_val,
            "stdout_tail": proc.stdout[-1000:],
            "stderr_tail": proc.stderr[-1000:],
        }
    return results
