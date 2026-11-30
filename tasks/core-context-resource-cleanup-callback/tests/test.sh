#!/usr/bin/env bash
set -uo pipefail
mkdir -p /logs/verifier
python /tests/grade.py
