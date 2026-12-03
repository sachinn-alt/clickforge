"""Harbor verifier grading script for Track 1 reward calculation."""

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
FEATURE_TEST_NAME = 'test_feature_formatting_custom_definition_list_separator.py'
FEATURE_TEST_REL = 'tests/test_feature_formatting_custom_definition_list_separator.py'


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
            node_id = f"{file_attr.replace(chr(92), '/')}::{name}"
        elif classname:
            parts = classname.split(".")
            node_id = f"{'/'.join(parts)}.py::{name}"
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
        [sys.executable, "-m", "pytest", "-q", f"--junitxml={f2p_xml}", *f2p_targets],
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
            f"--ignore={FEATURE_TEST_REL}",
            f"--junitxml={p2p_xml}",
        ],
        cwd=str(APP_DIR),
        env=env,
        check=False,
    )
    p2p_passed, p2p_failed, p2p_skipped, p2p_failed_names, p2p_pass_set, p2p_skip_set = _parse_junit(
        p2p_xml
    )
    # Strip OS-dependent pytest parametrize suffixes (e.g., os.sep in [\foo vs /foo])
    # and verify executed baseline count >= len(expected_p2p) so cross-OS Docker
    # grading matches Windows-captured baselines while catching deleted/renamed tests.
    expected_base = {node.split("[", 1)[0] for node in expected_p2p}
    observed_base = {node.split("[", 1)[0] for node in (p2p_pass_set | p2p_skip_set)}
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
                    "missing_count": len(missing_p2p),
                    "missing_names": missing_p2p[:20],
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
