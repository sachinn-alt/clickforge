"""Pydantic data models for the ClickForge Task Factory pipeline."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ClickSubsystem(str, Enum):
    """Distinct functional subsystems in pallets/click."""

    CORE = "core"
    DECORATORS = "decorators"
    FORMATTING = "formatting"
    PARSER = "parser"
    SHELL_COMPLETION = "shell_completion"
    TERMUI = "termui"
    TYPES = "types"
    TESTING = "testing"
    UTILS = "utils"


class ModuleSummary(BaseModel):
    """AST-derived summary of a Python module in the target repository."""

    rel_path: str
    classes: list[str] = Field(default_factory=list)
    functions: list[str] = Field(default_factory=list)
    docstring: str = ""
    line_count: int = 0


class RepoContext(BaseModel):
    """Verified baseline metadata and structural index of the target repository."""

    repo_url: str
    repo_name: str
    local_path: str
    base_ref: str
    base_commit: str = Field(..., min_length=40, max_length=40)
    license_name: str = "BSD-3-Clause"
    modules: list[ModuleSummary] = Field(default_factory=list)
    pass_to_pass_tests: list[str] = Field(default_factory=list)
    baseline_passed: int = 0
    baseline_skipped: int = 0
    recent_commit_subjects: list[str] = Field(default_factory=list)


class FeatureIdea(BaseModel):
    """A planned feature-development task targeting a specific subsystem."""

    task_id: str = Field(
        ...,
        pattern=r"^[a-z0-9][a-z0-9_-]{2,60}$",
        description="URL-safe lowercase slug for the task directory.",
    )
    title: str
    subsystem: ClickSubsystem
    feature_axis: str = Field(
        ...,
        description="Behavioral dimension (e.g., parsing rule, help formatting, type validation).",
    )
    summary: str
    target_files: list[str] = Field(..., min_length=1)
    behavioral_rules: list[str] = Field(..., min_length=2)
    non_overlap_rationale: str


class SearchReplaceEdit(BaseModel):
    """Deterministic search-and-replace edit against a repository file."""

    file_path: str = Field(..., description="POSIX relative path, e.g. src/click/formatting.py")
    search: str = Field(..., description="Exact existing snippet to locate in the file")
    replace: str = Field(..., description="Replacement snippet implementing the feature")


class SynthesizedTaskPayload(BaseModel):
    """LLM-generated artifact bundle before patch diffing and verification."""

    instruction_md: str
    edits: list[SearchReplaceEdit] = Field(..., min_length=1)
    test_file_path: str = Field(
        ...,
        description="POSIX relative path under tests/, e.g. tests/test_feature_foo.py",
    )
    test_file_content: str
    fail_to_pass_tests: list[str] = Field(..., min_length=3)
    design_notes: str = ""


class MutationResult(BaseModel):
    """Result of running fail_to_pass tests against one injected mutant."""

    mutant_id: str
    file_path: str
    line_no: int
    mutation_description: str
    killed: bool
    failing_tests: int = 0
    total_f2p_tests: int = 0


class SandboxCheckResult(BaseModel):
    """Verification metrics across baseline (nop), oracle, and mutation passes."""

    task_id: str
    harbor_schema_valid: bool = False
    baseline_f2p_passed: int = 0
    baseline_f2p_failed: int = 0
    baseline_p2p_passed: int = 0
    baseline_p2p_failed: int = 0
    baseline_reward: float = 0.0
    oracle_f2p_passed: int = 0
    oracle_f2p_failed: int = 0
    oracle_p2p_passed: int = 0
    oracle_p2p_failed: int = 0
    oracle_reward: float = 0.0
    mutants_total: int = 0
    mutants_killed: int = 0
    mutation_score: float = 0.0
    mutation_details: list[MutationResult] = Field(default_factory=list)
    blind_agent_reward: float | None = None
    blind_agent_f2p_passed: int = 0
    blind_agent_f2p_total: int = 0
    blind_agent_p2p_failed: int = 0
    blind_agent_notes: str = ""
    errors: list[str] = Field(default_factory=list)

    @property
    def passed_matrix(self) -> bool:
        return (
            self.harbor_schema_valid
            and self.baseline_reward == 0.0
            and self.baseline_f2p_failed > 0
            and self.baseline_p2p_failed == 0
            and self.oracle_reward == 1.0
            and self.oracle_f2p_failed == 0
            and self.oracle_p2p_failed == 0
            and not self.errors
        )


class GeneratedTaskRecord(BaseModel):
    """Complete record for a generated and validated task package."""

    idea: FeatureIdea
    task_dir: str
    patch_diff: str
    repair_attempts: int = 0
    verification: SandboxCheckResult
    harbor_nop_reward: float | None = None
    harbor_oracle_reward: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
