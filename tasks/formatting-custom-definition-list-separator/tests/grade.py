"""Harbor verifier grading script for Track 1 reward calculation."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

APP_DIR = Path("/app")
TESTS_DIR = Path("/tests")
VERIFIER_DIR = Path("/logs/verifier")
FEATURE_TEST_NAME = 'test_feature_formatting_custom_definition_list_separator.py'
FEATURE_TEST_REL = 'tests/test_feature_formatting_custom_definition_list_separator.py'


def _parse_junit(xml_path: Path) -> tuple[int, int, int, list[str]]:
    if not xml_path.is_file():
        return 0, 1, 0, ["junit_xml_missing"]
    tree = ET.parse(xml_path)
    root = tree.getroot()
    passed = 0
    failed = 0
    skipped = 0
    failed_names: list[str] = []
    for case in root.iter("testcase"):
        name = case.attrib.get("name", "unknown")
        if case.find("failure") is not None or case.find("error") is not None:
            failed += 1
            failed_names.append(name)
        elif case.find("skipped") is not None:
            skipped += 1
        else:
            passed += 1
    return passed, failed, skipped, failed_names


def main() -> int:
    VERIFIER_DIR.mkdir(parents=True, exist_ok=True)
    src_feature_test = TESTS_DIR / FEATURE_TEST_NAME
    dst_feature_test = APP_DIR / FEATURE_TEST_REL
    dst_feature_test.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_feature_test, dst_feature_test)

    env = os.environ.copy()
    env["PYTHONPATH"] = str(APP_DIR / "src")

    f2p_targets = json.loads((TESTS_DIR / "fail_to_pass.json").read_text(encoding="utf-8"))
    f2p_xml = Path("/tmp/f2p_junit.xml")
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q", f"--junitxml={f2p_xml}", *f2p_targets],
        cwd=str(APP_DIR),
        env=env,
        check=False,
    )
    f2p_passed, f2p_failed, _, f2p_failed_names = _parse_junit(f2p_xml)
    f2p_total = f2p_passed + f2p_failed

    p2p_xml = Path("/tmp/p2p_junit.xml")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            f"--ignore={FEATURE_TEST_REL}",
            f"--junitxml={p2p_xml}",
        ],
        cwd=str(APP_DIR),
        env=env,
        check=False,
    )
    p2p_passed, p2p_failed, p2p_skipped, p2p_failed_names = _parse_junit(p2p_xml)

    if p2p_failed > 0 or f2p_total == 0:
        reward = 0.0
    elif f2p_passed == f2p_total:
        reward = 1.0
    else:
        reward = round(f2p_passed / f2p_total, 4)

    (VERIFIER_DIR / "reward.txt").write_text(f"{reward}\n", encoding="utf-8")
    (VERIFIER_DIR / "details.json").write_text(
        json.dumps(
            {
                "reward": reward,
                "fail_to_pass": {
                    "passed": f2p_passed,
                    "failed": f2p_failed,
                    "total": f2p_total,
                    "failed_names": f2p_failed_names,
                },
                "pass_to_pass": {
                    "passed": p2p_passed,
                    "failed": p2p_failed,
                    "skipped": p2p_skipped,
                    "failed_names": p2p_failed_names[:20],
                },
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
