"""Configuration and environment resolution for ClickForge."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FactoryConfig:
    """Runtime settings for the automated Task Factory pipeline."""

    workspace_root: Path = field(default_factory=lambda: Path.cwd())
    repo_url: str = "https://github.com/pallets/click"
    repo_name: str = "pallets/click"
    repo_dir: Path = field(default_factory=lambda: Path("repos/click"))
    base_ref: str = "8.5.1"
    output_dir: Path = field(default_factory=lambda: Path("tasks"))
    evidence_dir: Path = field(default_factory=lambda: Path("validation_evidence"))
    gemini_model: str = field(
        default_factory=lambda: os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    )
    num_tasks: int = 5
    max_repair_attempts: int = 3
    run_mutation_tests: bool = True
    max_mutants_per_task: int = 6
    run_blind_agent_eval: bool = True
    run_harbor_docker: bool = False
    author_name: str = "ClickForge Task Factory"
    max_pass_to_pass_sample: int | None = None

    def resolve_paths(self) -> "FactoryConfig":
        root = self.workspace_root.resolve()
        if not self.repo_dir.is_absolute():
            self.repo_dir = (root / self.repo_dir).resolve()
        if not self.output_dir.is_absolute():
            self.output_dir = (root / self.output_dir).resolve()
        if not self.evidence_dir.is_absolute():
            self.evidence_dir = (root / self.evidence_dir).resolve()
        return self

    @staticmethod
    def resolve_gemini_api_key() -> str | None:
        """Look up Gemini API key from environment or local .env files."""
        for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
            val = os.environ.get(var)
            if val:
                return val.strip()

        for candidate in (Path(".env"), Path("..") / ".env"):
            if candidate.is_file():
                for line in candidate.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    if k.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v.strip():
                        return v.strip().strip('"').strip("'")
        return None
