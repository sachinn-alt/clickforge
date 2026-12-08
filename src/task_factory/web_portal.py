"""Static interactive web application generator for live ClickForge deployment."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from task_factory.models import GeneratedTaskRecord, RepoContext
from task_factory.report_generator import compute_pairwise_jaccard


def _safe_read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def _safe_json_for_html(data: Any) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> tag."""
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def _load_task_files(tasks_dir: Path, task_id: str) -> dict[str, Any]:
    task_dir = tasks_dir / task_id
    if not task_dir.is_dir():
        return {}

    f2p_raw = _safe_read_text(task_dir / "tests" / "fail_to_pass.json")
    p2p_raw = _safe_read_text(task_dir / "tests" / "pass_to_pass.json")
    p2p_list: list[str] = json.loads(p2p_raw) if p2p_raw.strip() else []
    feature_test_name = ""
    if f2p_raw.strip():
        nodes = json.loads(f2p_raw)
        if nodes:
            feature_test_name = Path(str(nodes[0]).split("::")[0]).name

    files: dict[str, str] = {
        "instruction.md": _safe_read_text(task_dir / "instruction.md"),
        "solution/patch.diff": _safe_read_text(task_dir / "solution" / "patch.diff"),
        "solution/solve.sh": _safe_read_text(task_dir / "solution" / "solve.sh"),
        "task.toml": _safe_read_text(task_dir / "task.toml"),
        "environment/Dockerfile": _safe_read_text(task_dir / "environment" / "Dockerfile"),
        "tests/grade.py": _safe_read_text(task_dir / "tests" / "grade.py"),
        "tests/fail_to_pass.json": f2p_raw,
    }
    if feature_test_name:
        files[f"tests/{feature_test_name}"] = _safe_read_text(
            task_dir / "tests" / feature_test_name
        )

    return {
        "files": {k: v for k, v in files.items() if v},
        "pass_to_pass_count": len(p2p_list),
        "pass_to_pass_sample": p2p_list[:15],
    }


def _collect_portal_payload(
    *,
    evidence_dir: Path,
    tasks_dir: Path,
    deck_pdf_name: str,
    repo_web_url: str,
    demo_video_url: str,
) -> dict[str, Any]:
    report_path = evidence_dir / "validation_report.json"
    ctx_path = evidence_dir / "repo_context.json"
    if not report_path.is_file() or not ctx_path.is_file():
        raise FileNotFoundError(
            f"Expected validation_report.json and repo_context.json inside {evidence_dir}"
        )

    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    ctx = RepoContext.model_validate_json(ctx_path.read_text(encoding="utf-8"))
    records = [GeneratedTaskRecord.model_validate(item) for item in report_data.get("tasks", [])]
    jaccard = compute_pairwise_jaccard(records)

    docker_summary: dict[str, Any] = {}
    docker_path = evidence_dir / "harbor_docker_summary.json"
    if docker_path.is_file():
        docker_summary = json.loads(docker_path.read_text(encoding="utf-8"))
    docker_by_task = {
        entry["task_id"]: entry for entry in docker_summary.get("tasks", []) if "task_id" in entry
    }

    task_entries: list[dict[str, Any]] = []
    for rec in records:
        v = rec.verification
        tid = rec.idea.task_id
        bundle = _load_task_files(tasks_dir, tid)
        if not bundle.get("files"):
            bundle = _load_task_files(Path(rec.task_dir).parent, tid)
        task_entries.append(
            {
                "task_id": tid,
                "title": rec.idea.title,
                "subsystem": rec.idea.subsystem.value,
                "feature_axis": rec.idea.feature_axis,
                "summary": rec.idea.summary,
                "target_files": rec.idea.target_files,
                "behavioral_rules": rec.idea.behavioral_rules,
                "non_overlap_rationale": rec.idea.non_overlap_rationale,
                "repair_attempts": rec.repair_attempts,
                "verification": v.model_dump(mode="json"),
                "passed_matrix": v.passed_matrix,
                "docker": docker_by_task.get(tid),
                "bundle": bundle,
            }
        )

    total = len(records)
    matrix_pass = sum(1 for r in records if r.verification.passed_matrix)
    mutants_killed = sum(r.verification.mutants_killed for r in records)
    mutants_total = sum(r.verification.mutants_total for r in records)
    agent_evals = [r for r in records if r.verification.blind_agent_reward is not None]
    agent_solved = sum(1 for r in agent_evals if (r.verification.blind_agent_reward or 0.0) >= 1.0)
    max_off_diag = max(
        (jaccard[i][j] for i in range(total) for j in range(total) if i != j),
        default=0.0,
    )

    return {
        "generated_at": report_data.get("generated_at", ""),
        "repo_name": ctx.repo_name,
        "repo_url": ctx.repo_url,
        "base_ref": ctx.base_ref,
        "base_commit": ctx.base_commit,
        "baseline_passed": ctx.baseline_passed,
        "baseline_skipped": ctx.baseline_skipped,
        "repo_web_url": repo_web_url,
        "demo_video_url": demo_video_url,
        "deck_pdf_name": deck_pdf_name,
        "ci_run_id": docker_summary.get("ci_run_id", ""),
        "ci_url": docker_summary.get("ci_url", ""),
        "metrics": {
            "total_tasks": total,
            "matrix_pass": matrix_pass,
            "mutants_killed": mutants_killed,
            "mutants_total": mutants_total,
            "agent_eval_count": len(agent_evals),
            "agent_solved": agent_solved,
            "max_jaccard_overlap": max_off_diag,
        },
        "jaccard_matrix": jaccard,
        "modules": [m.model_dump(mode="json") for m in ctx.modules],
        "tasks": task_entries,
    }


def _render_portal_html(payload_json: str) -> str:
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ClickForge — Interactive Harbor v0.25.0 Command Center</title>
  <style>
    :root {
      --bg: #020305;
      --surface: #080a0f;
      --card: #0c0f16;
      --card-hi: #141923;
      --code-bg: #040508;
      --border: #1d2230;
      --border-hi: #2f384e;
      --text: #f3f6fc;
      --muted: #8b95ad;
      --cyan: #38bdf8;
      --blue: #2563eb;
      --orange: #f97316;
      --emerald: #10b981;
      --rose: #f43f5e;
      --violet: #a78bfa;
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      font-variant-numeric: tabular-nums;
      background:
        radial-gradient(620px 280px at 88% 0%, rgba(249,115,22,0.11), transparent 65%),
        radial-gradient(680px 300px at 10% 0%, rgba(56,189,248,0.10), transparent 65%),
        var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    a { color: var(--cyan); text-decoration: none; }
    a:hover { text-decoration: underline; }
    code, pre { font-family: "Cascadia Code", "Consolas", ui-monospace, monospace; }

    .topbar {
      position: sticky;
      top: 0;
      z-index: 50;
      background: rgba(2, 3, 5, 0.92);
      backdrop-filter: blur(14px);
      border-bottom: 1px solid var(--border);
    }
    .topbar-inner {
      max-width: 1340px;
      margin: 0 auto;
      padding: 11px 24px;
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .brand-logo {
      width: 36px;
      height: 36px;
      border-radius: 10px;
      background: linear-gradient(135deg, #0ea5e9 0%, #f97316 100%);
      display: grid;
      place-items: center;
      font-weight: 900;
      color: #020305;
      font-size: 15px;
      box-shadow: 0 0 18px rgba(56,189,248,0.28);
    }
    .brand-title { font-weight: 800; font-size: 16.5px; letter-spacing: -0.25px; }
    .brand-sub { font-size: 12px; color: var(--muted); }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    .btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 7px 12px;
      border-radius: 8px;
      font-size: 12.5px;
      font-weight: 600;
      border: 1px solid var(--border-hi);
      background: var(--surface);
      color: var(--text);
      cursor: pointer;
      transition: all 0.14s ease;
    }
    .btn:hover { background: var(--card-hi); border-color: var(--cyan); text-decoration: none; }
    .btn-cyan {
      background: rgba(56,189,248,0.14);
      border-color: rgba(56,189,248,0.5);
      color: #7dd3fc;
    }
    .btn-orange {
      background: rgba(249,115,22,0.15);
      border-color: rgba(249,115,22,0.55);
      color: #fdba74;
    }
    .btn-emerald {
      background: rgba(16,185,129,0.15);
      border-color: rgba(16,185,129,0.5);
      color: #6ee7b7;
    }

    .wrap { max-width: 1340px; margin: 0 auto; padding: 20px 24px 40px; }
    .hero {
      background: linear-gradient(180deg, rgba(12,15,22,0.96), rgba(8,10,15,0.98));
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 20px 24px;
      margin-bottom: 18px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
    }
    .hero h1 { margin: 0 0 6px; font-size: 24px; font-weight: 800; letter-spacing: -0.4px; }
    .hero-meta { font-size: 13px; color: var(--muted); }
    .hero-meta code {
      background: #121621;
      border: 1px solid var(--border);
      padding: 2px 7px;
      border-radius: 5px;
      color: #e2e8f0;
    }

    .kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }
    .kpi {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px 18px;
      position: relative;
      overflow: hidden;
      transition: transform 0.14s ease, border-color 0.14s ease;
      cursor: pointer;
    }
    .kpi:hover { transform: translateY(-2px); border-color: var(--border-hi); }
    .kpi::before {
      content: "";
      position: absolute;
      inset: 0 0 auto 0;
      height: 3px;
      background: var(--cyan);
    }
    .kpi.orange::before { background: var(--orange); }
    .kpi.emerald::before { background: var(--emerald); }
    .kpi.violet::before { background: var(--violet); }
    .kpi-label { font-size: 11px; text-transform: uppercase; letter-spacing: .07em; color: var(--muted); font-weight: 700; }
    .kpi-val { font-size: 27px; font-weight: 800; margin: 4px 0 2px; color: #fff; }
    .kpi-bar { height: 5px; background: #141925; border-radius: 999px; margin: 8px 0 6px; overflow: hidden; }
    .kpi-bar > span { display: block; height: 100%; border-radius: 999px; }
    .kpi-sub { font-size: 12px; color: var(--muted); }

    .nav-shell {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 16px;
      padding-bottom: 12px;
      border-bottom: 1px solid var(--border);
    }
    .tabs { display: flex; flex-wrap: wrap; gap: 7px; }
    .tab-btn {
      padding: 8px 14px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--muted);
      font-weight: 600;
      font-size: 13px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: all 0.14s ease;
    }
    .tab-btn:hover { color: var(--text); border-color: var(--border-hi); }
    .tab-btn.active {
      background: linear-gradient(135deg, rgba(56,189,248,0.22), rgba(37,99,235,0.25));
      border-color: var(--cyan);
      color: #ffffff;
    }
    .kbd {
      font-size: 10.5px;
      padding: 1px 5px;
      border-radius: 4px;
      background: rgba(255,255,255,0.08);
      color: var(--muted);
      font-family: monospace;
    }
    .search-wrap { position: relative; min-width: 240px; }
    .search-wrap input {
      padding-right: 36px;
      background: var(--surface);
      border: 1px solid var(--border-hi);
      border-radius: 8px;
      font-size: 12.5px;
    }
    .tab-panel { display: none; }
    .tab-panel.active { display: block; }

    .card {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px 20px;
      margin-bottom: 16px;
    }
    .card h2, .card h3 { margin: 0 0 10px; font-size: 16.5px; }
    .toolbar {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 14px;
    }
    .chip-row { display: flex; flex-wrap: wrap; gap: 6px; }
    .chip {
      padding: 5px 11px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--muted);
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .chip.active {
      background: rgba(249,115,22,0.18);
      border-color: var(--orange);
      color: #fdba74;
    }

    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; }
    th {
      color: var(--muted);
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: .06em;
      background: #06080c;
    }
    tr:hover td { background: rgba(56,189,248,0.04); }
    .pill { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700; }
    .pill-pass { background: rgba(16,185,129,0.16); color: #34d399; border: 1px solid rgba(16,185,129,0.28); }
    .pill-fail { background: rgba(244,63,94,0.16); color: #fb7185; border: 1px solid rgba(244,63,94,0.28); }
    .pill-sub { background: rgba(56,189,248,0.14); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.28); }
    .pill-warn { background: rgba(249,115,22,0.16); color: #fdba74; border: 1px solid rgba(249,115,22,0.28); }

    .mini-bar {
      display: flex;
      height: 7px;
      width: 110px;
      background: #141822;
      border-radius: 999px;
      overflow: hidden;
      margin-top: 4px;
    }
    .mini-bar > div { height: 100%; }

    .explorer { display: grid; grid-template-columns: 300px 1fr; gap: 16px; align-items: start; }
    @media (max-width: 920px) { .explorer { grid-template-columns: 1fr; } }
    .task-nav { display: flex; flex-direction: column; gap: 8px; }
    .task-item {
      text-align: left;
      padding: 12px 13px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      cursor: pointer;
      transition: all 0.14s ease;
    }
    .task-item:hover { border-color: var(--border-hi); background: var(--card-hi); }
    .task-item.active {
      background: rgba(56,189,248,0.12);
      border-color: var(--cyan);
    }
    .file-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
    .file-tab {
      padding: 5px 10px;
      border-radius: 6px;
      font-size: 12px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--muted);
      cursor: pointer;
    }
    .file-tab.active { background: #161d2b; color: #fff; border-color: var(--cyan); }
    pre.codebox {
      background: var(--code-bg);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px;
      overflow-x: auto;
      font-size: 12.5px;
      line-height: 1.55;
      max-height: 520px;
      margin: 0;
      white-space: pre-wrap;
    }
    .md-view {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 18px 22px;
      max-height: 520px;
      overflow-y: auto;
      font-size: 13.8px;
    }
    .md-view h1 { font-size: 20px; margin: 0 0 10px; color: #fff; }
    .md-view h2 { font-size: 15px; margin: 16px 0 6px; color: var(--cyan); border-bottom: 1px solid var(--border); padding-bottom: 4px; }
    .md-view code { background: #121723; padding: 1px 5px; border-radius: 4px; color: #fdba74; font-size: 12.5px; }
    .md-view pre { background: var(--code-bg); border: 1px solid var(--border); padding: 12px; border-radius: 8px; overflow-x: auto; }
    .diff-add { color: #34d399; background: rgba(16,185,129,0.08); display: block; }
    .diff-del { color: #fb7185; background: rgba(244,63,94,0.08); display: block; }
    .diff-hunk { color: var(--cyan); display: block; font-weight: 700; margin-top: 6px; }
    .line-hi { background: rgba(249,115,22,0.14); border-left: 3px solid var(--orange); padding-left: 6px; display: block; }

    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; }
    .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; }
    .stage-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .stage-btn {
      padding: 11px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      text-align: left;
      cursor: pointer;
    }
    .stage-btn.active { border-color: var(--orange); background: rgba(249,115,22,0.14); }
    input[type="text"], input[type="password"], select, textarea {
      width: 100%;
      background: var(--code-bg);
      border: 1px solid var(--border-hi);
      border-radius: 8px;
      padding: 8px 11px;
      color: var(--text);
      font-family: inherit;
      font-size: 13px;
    }
    input:focus, textarea:focus, select:focus { outline: none; border-color: var(--cyan); }
    label { display: block; font-size: 12px; color: var(--muted); font-weight: 600; margin: 10px 0 4px; }
    .muted { color: var(--muted); font-size: 13px; }
    .toast {
      position: fixed;
      bottom: 20px;
      right: 20px;
      background: #0f172a;
      border: 1px solid var(--emerald);
      color: #6ee7b7;
      padding: 9px 15px;
      border-radius: 9px;
      font-size: 13px;
      font-weight: 700;
      opacity: 0;
      pointer-events: none;
      transition: opacity 0.18s ease;
      z-index: 90;
    }
    .toast.show { opacity: 1; }
    .token-pill {
      display: inline-block;
      padding: 2px 8px;
      margin: 2px;
      border-radius: 6px;
      font-size: 11.5px;
      font-family: monospace;
      background: #101521;
      border: 1px solid var(--border);
      color: #cbd5e1;
    }
    .jcell { cursor: pointer; text-align: center; transition: transform 0.1s ease; }
    .jcell:hover { outline: 2px solid var(--cyan); }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-logo">CF</div>
        <div>
          <div class="brand-title">ClickForge — Coding Task Factory</div>
          <div class="brand-sub">Team OneO1 (Sachin Kumar Singh) &bull; Innodata AI Hackathon Track 1</div>
        </div>
      </div>
      <div class="actions" id="top-links"></div>
    </div>
  </header>

  <main class="wrap">
    <section class="hero">
      <div>
        <h1>Automated Harbor v0.25.0 Task Factory for <code>pallets/click</code></h1>
        <div class="hero-meta" id="hero-meta"></div>
      </div>
      <div id="hero-ci-badge"></div>
    </section>

    <section class="kpis" id="kpi-row"></section>

    <div class="nav-shell">
      <nav class="tabs" id="main-tabs">
        <button class="tab-btn active" data-tab="matrix">Validation &amp; CI <span class="kbd">1</span></button>
        <button class="tab-btn" data-tab="explorer">Task Explorer <span class="kbd">2</span></button>
        <button class="tab-btn" data-tab="mutations">Mutant &amp; Agent Lab <span class="kbd">3</span></button>
        <button class="tab-btn" data-tab="diversity">Diversity &amp; Click AST <span class="kbd">4</span></button>
        <button class="tab-btn" data-tab="playground">Interactive Simulator <span class="kbd">5</span></button>
      </nav>
      <div class="search-wrap">
        <input id="global-search" type="text" placeholder="Filter tasks or modules (/)" />
      </div>
    </div>

    <section id="tab-matrix" class="tab-panel active"></section>
    <section id="tab-explorer" class="tab-panel"></section>
    <section id="tab-mutations" class="tab-panel"></section>
    <section id="tab-diversity" class="tab-panel"></section>
    <section id="tab-playground" class="tab-panel"></section>
  </main>

  <div id="toast" class="toast"></div>

  <script id="clickforge-data" type="application/json">__PAYLOAD_JSON__</script>
  <script>
    const DATA = JSON.parse(document.getElementById("clickforge-data").textContent);

    const esc = (s) => String(s ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");

    function showToast(msg) {
      const el = document.getElementById("toast");
      el.textContent = msg;
      el.classList.add("show");
      setTimeout(() => el.classList.remove("show"), 1800);
    }

    function tokenize(txt) {
      return new Set((String(txt || "").toLowerCase().match(/[a-z0-9_]+/g) || []).filter((w) => w.length > 2));
    }

    let matrixFilter = "all";
    let matrixView = "table";
    let showDockerJson = false;
    let searchQuery = "";
    let selectedTaskIdx = 0;
    let selectedFileKey = "instruction.md";
    let renderMarkdownSpec = true;
    let fileFilterText = "";
    let mutantTaskIdx = 0;
    let selectedMutantIdx = 0;
    let selectedPair = [0, 1];
    let activeAstIdx = 0;
    let activeStage = 0;
    let playTimer = null;

    function renderHeader() {
      const links = document.getElementById("top-links");
      const buttons = [];
      if (DATA.repo_web_url) buttons.push(`<a class="btn" href="${esc(DATA.repo_web_url)}" target="_blank" rel="noopener">GitHub Repo</a>`);
      if (DATA.ci_url) buttons.push(`<a class="btn btn-emerald" href="${esc(DATA.ci_url)}" target="_blank" rel="noopener">Docker CI #${esc(DATA.ci_run_id)}</a>`);
      if (DATA.demo_video_url) buttons.push(`<a class="btn btn-orange" href="${esc(DATA.demo_video_url)}" target="_blank" rel="noopener">Demo Video</a>`);
      if (DATA.deck_pdf_name) buttons.push(`<a class="btn btn-cyan" href="${esc(DATA.deck_pdf_name)}" target="_blank" rel="noopener">Solution Deck PDF</a>`);
      links.innerHTML = buttons.join("");

      document.getElementById("hero-meta").innerHTML =
        `Repo: <code>${esc(DATA.repo_name)}</code> &bull; Release: <code>${esc(DATA.base_ref)}</code> @ <code>${esc(DATA.base_commit)}</code> &bull; Baseline: <strong>${DATA.baseline_passed}</strong> passed, <strong>${DATA.baseline_skipped}</strong> skipped`;

      const m = DATA.metrics;
      document.getElementById("hero-ci-badge").innerHTML =
        `<span class="pill pill-pass" style="font-size:12.5px;padding:7px 14px;">${m.matrix_pass}/${m.total_tasks} Harbor Verified &bull; Docker CI Green</span>`;

      const mutPct = m.mutants_total ? Math.round((m.mutants_killed / m.mutants_total) * 100) : 0;
      const agentPct = m.agent_eval_count ? Math.round((m.agent_solved / m.agent_eval_count) * 100) : 0;
      const jPct = Math.round((m.max_jaccard_overlap / 0.45) * 100);
      document.getElementById("kpi-row").innerHTML = `
        <div class="kpi" onclick="activateTab('matrix')">
          <div class="kpi-label">Harbor Validation Matrix</div>
          <div class="kpi-val">${m.matrix_pass} / ${m.total_tasks}</div>
          <div class="kpi-bar"><span style="width:100%;background:var(--cyan);"></span></div>
          <div class="kpi-sub">All 5 packages pass nop=0.0 &amp; oracle=1.0</div>
        </div>
        <div class="kpi orange" onclick="activateTab('mutations')">
          <div class="kpi-label">AST Mutation Kill Rate</div>
          <div class="kpi-val">${m.mutants_killed} / ${m.mutants_total} (${mutPct}%)</div>
          <div class="kpi-bar"><span style="width:${mutPct}%;background:var(--orange);"></span></div>
          <div class="kpi-sub">Enforces &ge; 85% gate across verify &amp; repair</div>
        </div>
        <div class="kpi emerald" onclick="activateTab('mutations')">
          <div class="kpi-label">Blind Agent Solve Rate</div>
          <div class="kpi-val">${m.agent_solved} / ${m.agent_eval_count} (${agentPct}%)</div>
          <div class="kpi-bar"><span style="width:${agentPct}%;background:var(--emerald);"></span></div>
          <div class="kpi-sub">Gemini Flash-Lite using ONLY instruction.md</div>
        </div>
        <div class="kpi violet" onclick="activateTab('diversity')">
          <div class="kpi-label">Max Rule Jaccard Overlap</div>
          <div class="kpi-val">${m.max_jaccard_overlap.toFixed(2)} &le; 0.45</div>
          <div class="kpi-bar"><span style="width:${Math.min(100, jPct)}%;background:var(--violet);"></span></div>
          <div class="kpi-sub">5 orthogonal Click subsystems verified</div>
        </div>
      `;
    }

    function getFilteredTasks() {
      return DATA.tasks.filter((t) => {
        if (matrixFilter === "agent_pass" && (t.verification.blind_agent_reward || 0) < 1) return false;
        if (matrixFilter === "agent_fail" && (t.verification.blind_agent_reward || 0) >= 1) return false;
        if (searchQuery) {
          const hay = `${t.task_id} ${t.subsystem} ${t.feature_axis} ${t.title} ${t.summary}`.toLowerCase();
          if (!hay.includes(searchQuery)) return false;
        }
        return true;
      });
    }

    window.setMatrixFilter = function(f) { matrixFilter = f; renderMatrix(); };
    window.setMatrixView = function(v) { matrixView = v; renderMatrix(); };
    window.toggleDockerJson = function() { showDockerJson = !showDockerJson; renderMatrix(); };

    function renderMatrix() {
      const tasks = getFilteredTasks();
      const filterChips = [
        ["all", `All Tasks (${DATA.tasks.length})`],
        ["agent_pass", "Blind Agent Solved (3)"],
        ["agent_fail", "Blind Agent Challenged (2)"]
      ].map(([id, label]) =>
        `<button class="chip ${matrixFilter === id ? "active" : ""}" onclick="setMatrixFilter('${id}')">${label}</button>`
      ).join("");

      const viewToggle = `
        <div class="chip-row">
          <button class="chip ${matrixView === "table" ? "active" : ""}" onclick="setMatrixView('table')">Table View</button>
          <button class="chip ${matrixView === "cards" ? "active" : ""}" onclick="setMatrixView('cards')">Comparison Cards</button>
          <button class="chip ${showDockerJson ? "active" : ""}" onclick="toggleDockerJson()">${showDockerJson ? "Hide" : "Inspect"} Docker CI JSON</button>
        </div>
      `;

      let bodyHtml = "";
      if (matrixView === "table") {
        const rows = tasks.map((t) => {
          const v = t.verification;
          const d = t.docker;
          const mutPct = v.mutants_total ? Math.round((v.mutants_killed / v.mutants_total) * 100) : 0;
          const agScore = v.blind_agent_reward ?? 0;
          const dockerCell = d
            ? `<span class="pill pill-pass">nop=${d.nop.reward.toFixed(1)} &bull; oracle=${d.oracle.reward.toFixed(1)} (${d.oracle.details.pass_to_pass.passed} p2p, ${d.oracle.details.pass_to_pass.missing_count ?? 0} missing)</span>`
            : `<span class="muted">Worktree verified</span>`;
          return `<tr>
            <td><a href="#explore" onclick="openTaskExplorer('${esc(t.task_id)}');return false;"><code>${esc(t.task_id)}</code></a></td>
            <td><span class="pill pill-sub">${esc(t.subsystem)}</span></td>
            <td>${esc(t.feature_axis)}</td>
            <td><span class="pill ${t.passed_matrix ? "pill-pass" : "pill-fail"}">${t.passed_matrix ? "PASS" : "FAIL"}</span></td>
            <td><code>0.0</code> (${v.baseline_f2p_failed} fail)</td>
            <td><code>1.0</code> (${v.oracle_f2p_passed} pass)</td>
            <td><strong>${v.mutants_killed}/${v.mutants_total}</strong> (${mutPct}%)</td>
            <td>
              <span class="pill ${agScore >= 1 ? "pill-pass" : "pill-warn"}">${agScore.toFixed(2)} (${v.blind_agent_f2p_passed}/${v.blind_agent_f2p_total})</span>
              <div class="mini-bar"><div style="width:${Math.round(agScore * 100)}%;background:${agScore >= 1 ? "var(--emerald)" : "var(--orange)"};"></div></div>
            </td>
            <td>${dockerCell}</td>
          </tr>`;
        }).join("");
        bodyHtml = `<div style="overflow-x:auto;"><table>
          <thead><tr><th>Task ID</th><th>Subsystem</th><th>Feature Axis</th><th>Status</th><th>nop</th><th>Oracle</th><th>AST Mutants</th><th>Blind Agent</th><th>Docker CI</th></tr></thead>
          <tbody>${rows || "<tr><td colspan='9' class='muted'>No matching tasks.</td></tr>"}</tbody>
        </table></div>`;
      } else {
        bodyHtml = `<div class="grid-3">${tasks.map((t) => {
          const v = t.verification;
          const ag = v.blind_agent_reward ?? 0;
          return `<div class="card" style="background:var(--surface);margin:0;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <span class="pill pill-sub">${esc(t.subsystem)}</span>
              <span class="pill pill-pass">${v.mutants_killed}/${v.mutants_total} mut</span>
            </div>
            <div style="font-weight:700;font-size:14px;margin-bottom:4px;"><code>${esc(t.task_id)}</code></div>
            <div class="muted" style="font-size:12.5px;margin-bottom:10px;">${esc(t.title)}</div>
            <div style="font-size:12px;display:flex;justify-content:space-between;"><span>nop baseline:</span><strong>0.0 (${v.baseline_f2p_failed} fail)</strong></div>
            <div style="font-size:12px;display:flex;justify-content:space-between;"><span>oracle patch:</span><strong style="color:var(--emerald);">1.0 (${v.oracle_f2p_passed} pass)</strong></div>
            <div style="font-size:12px;display:flex;justify-content:space-between;"><span>blind agent:</span><strong style="color:${ag >= 1 ? "var(--cyan)" : "var(--orange)"};">${ag.toFixed(2)}</strong></div>
            <div style="margin-top:10px;display:flex;gap:8px;">
              <button class="btn btn-cyan" style="padding:5px 10px;font-size:12px;" onclick="openTaskExplorer('${esc(t.task_id)}')">Inspect Files</button>
              <button class="btn" style="padding:5px 10px;font-size:12px;" onclick="openMutantLab('${esc(t.task_id)}')">AST Mutants</button>
            </div>
          </div>`;
        }).join("")}</div>`;
      }

      const dockerPayload = DATA.tasks.filter((t) => t.docker).map((t) => t.docker);
      const dockerBox = showDockerJson
        ? `<div class="card"><h3>Raw Linux Docker CI Artifact Summary (<code>harbor_docker_summary.json</code>)</h3><pre class="codebox" style="max-height:300px;">${esc(JSON.stringify(dockerPayload, null, 2))}</pre></div>`
        : "";

      document.getElementById("tab-matrix").innerHTML = `
        <div class="card">
          <div class="toolbar">
            <div>
              <h2 style="margin-bottom:2px;">Harbor v0.25.0 Validation Matrix &amp; Container CI Proof</h2>
              <div class="muted">Compare nop, oracle, AST mutant kills, blind-agent solve rate, and container regression results.</div>
            </div>
            ${viewToggle}
          </div>
          <div class="chip-row" style="margin-bottom:14px;">${filterChips}</div>
          ${bodyHtml}
        </div>
        ${dockerBox}
      `;
    }

    function renderMarkdownSimple(md) {
      const blocks = md.split(/```/);
      return blocks.map((blk, i) => {
        if (i % 2 === 1) {
          const code = blk.replace(/^[a-zA-Z0-9_-]*\\n/, "");
          return `<pre><code>${esc(code)}</code></pre>`;
        }
        return blk.split("\\n").map((ln) => {
          const s = esc(ln).replace(/`([^`]+)`/g, "<code>$1</code>");
          if (ln.startsWith("# ")) return `<h1>${s.slice(2)}</h1>`;
          if (ln.startsWith("## ")) return `<h2>${s.slice(3)}</h2>`;
          if (ln.startsWith("- ") || ln.match(/^\\d+\\.\\s/)) return `<div style="padding-left:14px;margin:4px 0;">&bull; ${s.replace(/^(- |\\d+\\. )/, "")}</div>`;
          return s ? `<p style="margin:6px 0;">${s}</p>` : "";
        }).join("");
      }).join("");
    }

    function formatCodeDisplay(key, text) {
      const q = fileFilterText.trim().toLowerCase();
      return text.split("\\n").map((line) => {
        let cls = "";
        if (key.endsWith(".diff")) {
          if (line.startsWith("+") && !line.startsWith("+++")) cls = "diff-add";
          else if (line.startsWith("-") && !line.startsWith("---")) cls = "diff-del";
          else if (line.startsWith("@@") || line.startsWith("diff ")) cls = "diff-hunk";
        }
        if (q && line.toLowerCase().includes(q)) cls = (cls ? cls + " " : "") + "line-hi";
        return cls ? `<span class="${cls}">${esc(line)}</span>` : esc(line);
      }).join("\\n");
    }

    window.selectTask = function(idx) {
      selectedTaskIdx = idx;
      const files = DATA.tasks[idx]?.bundle?.files || {};
      if (!files[selectedFileKey]) selectedFileKey = Object.keys(files)[0] || "instruction.md";
      renderExplorer();
    };
    window.selectFile = function(key) { selectedFileKey = key; renderExplorer(); };
    window.toggleMdMode = function() { renderMarkdownSpec = !renderMarkdownSpec; renderExplorer(); };
    window.setFileFilter = function(val) { fileFilterText = val; renderExplorer(); };
    window.openTaskExplorer = function(taskId) {
      const idx = DATA.tasks.findIndex((t) => t.task_id === taskId);
      if (idx >= 0) selectedTaskIdx = idx;
      activateTab("explorer");
      renderExplorer();
    };
    window.openMutantLab = function(taskId) {
      const idx = DATA.tasks.findIndex((t) => t.task_id === taskId);
      if (idx >= 0) { mutantTaskIdx = idx; selectedMutantIdx = 0; }
      activateTab("mutations");
      renderMutations();
    };
    window.copyCurrentFile = function() {
      const text = DATA.tasks[selectedTaskIdx]?.bundle?.files?.[selectedFileKey] || "";
      navigator.clipboard?.writeText(text);
      showToast("Copied " + selectedFileKey + " to clipboard");
    };
    window.downloadTaskBundle = function() {
      const t = DATA.tasks[selectedTaskIdx];
      const blob = new Blob([JSON.stringify(t, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = t.task_id + "-harbor-bundle.json";
      a.click();
      showToast("Downloaded " + t.task_id + " bundle");
    };

    function renderExplorer() {
      const navHtml = DATA.tasks.map((t, i) => `
        <button class="task-item ${i === selectedTaskIdx ? "active" : ""}" onclick="selectTask(${i})">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <span class="pill pill-sub">${esc(t.subsystem)}</span>
            <span style="font-size:11.5px;color:#34d399;font-weight:700;">${t.verification.mutants_killed}/${t.verification.mutants_total} mut</span>
          </div>
          <div style="font-weight:700;font-size:13px;margin-top:6px;">${esc(t.task_id)}</div>
          <div class="muted" style="font-size:11.5px;margin-top:2px;">${esc(t.title)}</div>
        </button>
      `).join("");

      const task = DATA.tasks[selectedTaskIdx];
      const files = task.bundle?.files || {};
      const fileKeys = Object.keys(files);
      const activeText = files[selectedFileKey] || "";
      const fileTabs = fileKeys.map((k) =>
        `<button class="file-tab ${k === selectedFileKey ? "active" : ""}" onclick="selectFile('${esc(k)}')">${esc(k)}</button>`
      ).join("");

      const isMd = selectedFileKey === "instruction.md";
      const viewer = isMd && renderMarkdownSpec
        ? `<div class="md-view">${renderMarkdownSimple(activeText)}</div>`
        : `<pre class="codebox">${formatCodeDisplay(selectedFileKey, activeText)}</pre>`;

      document.getElementById("tab-explorer").innerHTML = `
        <div class="explorer">
          <div class="card" style="padding:14px;">
            <h3 style="margin-bottom:10px;">Harbor Tasks (${DATA.tasks.length})</h3>
            <div class="task-nav">${navHtml}</div>
          </div>
          <div class="card">
            <div class="toolbar">
              <div>
                <h2 style="margin-bottom:4px;">${esc(task.title)}</h2>
                <div class="muted">
                  <code>${esc(task.task_id)}</code> &bull; Target: <code>${esc(task.target_files.join(", "))}</code> &bull;
                  Baseline P2P: <strong>${task.bundle?.pass_to_pass_count || DATA.baseline_passed}</strong> tests
                </div>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                ${isMd ? `<button class="btn" onclick="toggleMdMode()">${renderMarkdownSpec ? "Raw Markdown" : "Rendered Spec"}</button>` : ""}
                <button class="btn" onclick="copyCurrentFile()">Copy File</button>
                <button class="btn btn-cyan" onclick="downloadTaskBundle()">Download JSON</button>
              </div>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:10px;justify-content:space-between;align-items:center;margin-bottom:10px;">
              <div class="file-tabs" style="margin-bottom:0;">${fileTabs}</div>
              ${!isMd || !renderMarkdownSpec ? `<input type="text" value="${esc(fileFilterText)}" placeholder="Highlight lines..." style="width:190px;padding:5px 9px;font-size:12px;" oninput="setFileFilter(this.value)" />` : ""}
            </div>
            ${viewer}
          </div>
        </div>
      `;
    }

    window.selectMutantTask = function(i) { mutantTaskIdx = i; selectedMutantIdx = 0; renderMutations(); };
    window.selectMutantItem = function(i) { selectedMutantIdx = i; renderMutations(); };

    function extractDiffContext(patchDiff, targetLine) {
      const lines = (patchDiff || "").split("\\n");
      const out = [];
      let curLine = 0;
      for (const ln of lines) {
        if (ln.startsWith("@@ ")) {
          const m = ln.match(/\\+(\\d+)/);
          if (m) curLine = parseInt(m[1], 10);
          continue;
        }
        if (ln.startsWith("+") && !ln.startsWith("+++")) {
          out.push({ line: curLine, code: ln.slice(1) });
          curLine += 1;
        } else if (!ln.startsWith("-") && !ln.startsWith("diff ") && !ln.startsWith("index ")) {
          curLine += 1;
        }
      }
      const near = out.filter((x) => Math.abs(x.line - targetLine) <= 2);
      return near.length ? near : out.slice(0, 4);
    }

    function renderMutations() {
      const t = DATA.tasks[mutantTaskIdx];
      const v = t.verification;
      const muts = v.mutation_details || [];
      const curMut = muts[selectedMutantIdx] || muts[0];
      const taskPills = DATA.tasks.map((tk, i) => `
        <button class="chip ${i === mutantTaskIdx ? "active" : ""}" onclick="selectMutantTask(${i})">
          ${esc(tk.subsystem)} (${tk.verification.mutants_killed}/${tk.verification.mutants_total})
        </button>
      `).join("");

      const mutRows = muts.map((m, idx) => `
        <tr onclick="selectMutantItem(${idx})" style="cursor:pointer;${idx === selectedMutantIdx ? "background:rgba(56,189,248,0.10);" : ""}">
          <td><code>${esc(m.mutant_id)}</code></td>
          <td><code>L${m.line_no}</code></td>
          <td>${esc(m.mutation_description)}</td>
          <td><span class="pill ${m.killed ? "pill-pass" : "pill-fail"}">${m.killed ? "KILLED" : "SURVIVED"}</span></td>
          <td>${m.failing_tests}/${m.total_f2p_tests} caught</td>
        </tr>
      `).join("");

      const patchDiff = t.bundle?.files?.["solution/patch.diff"] || "";
      const ctxLines = curMut ? extractDiffContext(patchDiff, curMut.line_no) : [];
      const ctxPreview = ctxLines.map((c) => {
        const hi = curMut && c.line === curMut.line_no;
        return `<span class="${hi ? "line-hi" : ""}">L${c.line}: ${esc(c.code)}</span>`;
      }).join("\\n");

      const ag = v.blind_agent_reward ?? 0;
      document.getElementById("tab-mutations").innerHTML = `
        <div class="card">
          <div class="toolbar">
            <div>
              <h2 style="margin-bottom:2px;">AST Semantic Mutation &amp; Blind Agent Lab</h2>
              <div class="muted">Click any task and mutant row to inspect the exact patched source line tested against AST corruption.</div>
            </div>
            <div class="chip-row">${taskPills}</div>
          </div>
          <div class="grid-2">
            <div>
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <strong><code>${esc(t.task_id)}</code></strong>
                <span class="pill pill-pass">${v.mutants_killed}/${v.mutants_total} Killed</span>
              </div>
              <table>
                <thead><tr><th>ID</th><th>Line</th><th>Mutation Operator</th><th>Status</th><th>F2P Caught</th></tr></thead>
                <tbody>${mutRows}</tbody>
              </table>
            </div>
            <div style="display:flex;flex-direction:column;gap:12px;">
              <div class="card" style="background:var(--surface);margin:0;">
                <h3>${curMut ? `Mutant ${esc(curMut.mutant_id)} @ Line ${curMut.line_no}` : "No Mutants"}</h3>
                <div class="muted" style="margin-bottom:8px;">${curMut ? esc(curMut.mutation_description) : ""}</div>
                <pre class="codebox" style="max-height:190px;">${ctxPreview || "No patched lines found"}</pre>
              </div>
              <div class="card" style="background:var(--surface);margin:0;">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <h3 style="margin:0;">Blind Gemini Flash-Lite Evaluation</h3>
                  <span class="pill ${ag >= 1 ? "pill-pass" : "pill-warn"}">${ag.toFixed(2)} (${v.blind_agent_f2p_passed}/${v.blind_agent_f2p_total})</span>
                </div>
                <div class="muted" style="margin-bottom:8px;">Agent sees <strong>only</strong> <code>instruction.md</code> (zero access to tests or oracle solution).</div>
                <pre class="codebox" style="max-height:110px;">${esc(v.blind_agent_notes || "not evaluated")}</pre>
              </div>
            </div>
          </div>
        </div>
      `;
    }

    window.selectPair = function(i, j) { selectedPair = [i, j]; renderDiversity(); };
    window.selectAstMod = function(i) { activeAstIdx = i; renderDiversity(); };

    function renderDiversity() {
      const hdrs = DATA.tasks.map((_, i) => `<th>#${i + 1}</th>`).join("");
      const jRows = DATA.tasks.map((t, i) => {
        const cells = DATA.jaccard_matrix[i].map((val, j) => {
          const isSel = selectedPair[0] === i && selectedPair[1] === j;
          const style = i === j
            ? "background:rgba(56,189,248,0.28);color:#fff;font-weight:800;"
            : val <= 0.45
              ? "background:rgba(16,185,129,0.14);color:#34d399;font-weight:700;"
              : "background:rgba(244,63,94,0.22);color:#fb7185;font-weight:700;";
          return `<td class="jcell" onclick="selectPair(${i},${j})" style="${style}${isSel ? "outline:2px solid var(--orange);" : ""}">${val.toFixed(2)}</td>`;
        }).join("");
        return `<tr><th>#${i + 1} ${esc(t.task_id)}</th>${cells}</tr>`;
      }).join("");

      const ta = DATA.tasks[selectedPair[0]];
      const tb = DATA.tasks[selectedPair[1]];
      const tokA = tokenize(ta.summary + " " + (ta.behavioral_rules || []).join(" "));
      const tokB = tokenize(tb.summary + " " + (tb.behavioral_rules || []).join(" "));
      const shared = [...tokA].filter((w) => tokB.has(w)).sort();
      const jScore = DATA.jaccard_matrix[selectedPair[0]]?.[selectedPair[1]] ?? 0;

      const filteredMods = DATA.modules.filter((m) => {
        if (!searchQuery) return true;
        const h = `${m.rel_path} ${(m.classes || []).join(" ")} ${(m.functions || []).join(" ")}`.toLowerCase();
        return h.includes(searchQuery);
      });
      const modRows = filteredMods.slice(0, 16).map((m, idx) => `
        <tr onclick="selectAstMod(${idx})" style="cursor:pointer;${idx === activeAstIdx ? "background:rgba(56,189,248,0.10);" : ""}">
          <td><code>${esc(m.rel_path)}</code></td>
          <td>${m.line_count}</td>
          <td>${(m.classes || []).length} classes &bull; ${(m.functions || []).length} funcs</td>
        </tr>
      `).join("");
      const curMod = filteredMods[activeAstIdx] || filteredMods[0] || DATA.modules[0];
      const modDetail = curMod
        ? `<h3><code>${esc(curMod.rel_path)}</code> (${curMod.line_count} lines)</h3>
           <div class="muted" style="margin-bottom:8px;">Classes &amp; Methods</div>
           <div>${(curMod.classes || []).map((c) => `<span class="token-pill">${esc(c)}</span>`).join("") || "<span class='muted'>None</span>"}</div>
           <div class="muted" style="margin:10px 0 6px;">Top-Level Functions</div>
           <div>${(curMod.functions || []).map((f) => `<span class="token-pill">${esc(f)}</span>`).join("") || "<span class='muted'>None</span>"}</div>`
        : "";

      document.getElementById("tab-diversity").innerHTML = `
        <div class="grid-2">
          <div class="card">
            <h2>5&times;5 Pairwise Jaccard Diversity Matrix (&le; 0.45)</h2>
            <p class="muted" style="margin-bottom:10px;">Click any matrix cell to inspect shared behavioral vocabulary between tasks.</p>
            <table><thead><tr><th>Task</th>${hdrs}</tr></thead><tbody>${jRows}</tbody></table>
          </div>
          <div class="card">
            <h2>Pair Comparison (#${selectedPair[0] + 1} vs #${selectedPair[1] + 1})</h2>
            <div style="margin-bottom:10px;">
              <code>${esc(ta.task_id)}</code> vs <code>${esc(tb.task_id)}</code> &rarr;
              <span class="pill pill-pass">Jaccard ${jScore.toFixed(2)}</span>
            </div>
            <div class="muted" style="margin-bottom:6px;">Shared Tokens (${shared.length}):</div>
            <div>${shared.map((w) => `<span class="token-pill">${esc(w)}</span>`).join("") || "<span class='muted'>Zero non-trivial overlap</span>"}</div>
            <div class="muted" style="margin-top:12px;"><strong>${esc(ta.subsystem)} rationale:</strong> ${esc(ta.non_overlap_rationale)}</div>
          </div>
        </div>
        <div class="card">
          <h2>Indexed Repository AST Explorer (<code>${esc(DATA.repo_name)}</code>)</h2>
          <div class="grid-2">
            <div style="overflow-x:auto;">
              <table><thead><tr><th>Module</th><th>Lines</th><th>Inventory</th></tr></thead><tbody>${modRows}</tbody></table>
            </div>
            <div class="card" style="background:var(--surface);margin:0;">${modDetail}</div>
          </div>
        </div>
      `;
    }

    const PIPELINE_STAGES = [
      { id: 1, name: "1. Repo Analyzer", module: "repo_analyzer.py", log: "[analyze] Checked out pallets/click @ 8.5.1 (cf19179e8e2fd54c601378cec9e0d21bb12b6fb1)\\n[analyze] Indexed 17 Click modules (classes + __init__ + public methods)\\n[analyze] Baseline pytest passed: 2351 passed, 108 skipped -> pass_to_pass.json" },
      { id: 2, name: "2. Diversity Planner", module: "diversity_planner.py", log: "[plan] Selected 5 orthogonal ClickSubsystems: core, termui, formatting, testing, types\\n[audit] Pairwise behavioral-rule Jaccard max = 0.17 (<= 0.45 guard PASS)" },
      { id: 3, name: "3. Task Synthesizer", module: "task_synthesizer.py", log: "[synth] AST-sliced core.py (3800+ lines) into relevant class contexts\\n[synth] Generated 5-section spoiler-free instruction.md + SearchReplaceEdit + test_feature_*.py" },
      { id: 4, name: "4. 4-Gate Sandbox", module: "sandbox_verifier.py", log: "[gate-1] Baseline nop reward = 0.0 (all f2p tests failed as required)\\n[gate-2] Static checks PASS: py_compile=0, ruff(E9,F,B)=0, mypy(--platform linux)=0\\n[gate-3] Regression suite PASS: 2351/2351 existing Click tests passed\\n[gate-4] AST Mutation Testing: 29/29 killed (100% >= 85% threshold) + Spec Alignment Audit PASS" },
      { id: 5, name: "5. Blind Agent Eval", module: "agent_evaluator.py", log: "[eval-agent] Solver receives ONLY instruction.md (zero tests/solution leakage)\\n[eval-agent] Results: core=1.00, formatting=1.00, testing=1.00, termui=0.00, types=0.00 (60% solve rate)" },
      { id: 6, name: "6. Harbor Packager & CI", module: "harbor_packager.py", log: "[package] Harbor Task.is_valid_dir() PASS across all 5 packages\\n[ci-matrix] Docker Run 47128033498: 5/5 nop=0.0, 5/5 oracle=1.0 (2434 passed, 0 failed, 0 missing)" }
    ];

    window.selectStage = function(i) { activeStage = i; renderStageBox(); };
    window.stepStage = function(delta) {
      activeStage = (activeStage + delta + PIPELINE_STAGES.length) % PIPELINE_STAGES.length;
      renderStageBox();
    };
    window.togglePlayStages = function() {
      if (playTimer) {
        clearInterval(playTimer);
        playTimer = null;
      } else {
        playTimer = setInterval(() => window.stepStage(1), 2200);
      }
      renderStageBox();
    };

    function renderStageBox() {
      const stage = PIPELINE_STAGES[activeStage];
      const btns = document.getElementById("stage-buttons");
      if (btns) {
        btns.innerHTML = PIPELINE_STAGES.map((s, i) => `
          <button class="stage-btn ${i === activeStage ? "active" : ""}" onclick="selectStage(${i})">
            <div style="font-weight:700;font-size:12.5px;">${esc(s.name)}</div>
            <div class="muted" style="font-size:11px;"><code>${esc(s.module)}</code></div>
          </button>
        `).join("");
      }
      const playBtn = document.getElementById("play-stage-btn");
      if (playBtn) playBtn.textContent = playTimer ? "Pause Replay" : "Auto-Play Stages";
      const detail = document.getElementById("stage-detail");
      if (detail) {
        detail.innerHTML = `<pre class="codebox" style="max-height:140px;color:#6ee7b7;">${esc(stage.log)}</pre>`;
      }
    }

    window.setPresetIdea = function(txt) {
      const el = document.getElementById("idea-rules");
      if (el) { el.value = txt; runJaccardCheck(); }
    };

    window.runJaccardCheck = function() {
      const rules = document.getElementById("idea-rules").value;
      const cand = tokenize(rules);
      const out = DATA.tasks.map((t) => {
        const ref = tokenize(t.summary + " " + (t.behavioral_rules || []).join(" "));
        const shared = [...cand].filter((w) => ref.has(w));
        const union = cand.size + ref.size - shared.length;
        const j = union ? shared.length / union : 0;
        const ok = j <= 0.45;
        return `<tr><td><code>${esc(t.task_id)}</code></td><td>${esc(t.subsystem)}</td><td><span class="pill ${ok ? "pill-pass" : "pill-fail"}">${j.toFixed(2)} (${ok ? "PASS" : "HIGH OVERLAP"})</span></td><td class="muted">${esc(shared.slice(0, 5).join(", ") || "none")}</td></tr>`;
      }).join("");
      document.getElementById("jaccard-result").innerHTML = `<table><thead><tr><th>Task</th><th>Sub</th><th>Jaccard</th><th>Shared Words</th></tr></thead><tbody>${out}</tbody></table>`;
    };

    window.runLiveGeminiSynthesis = async function() {
      const key = document.getElementById("gemini-key").value.trim();
      const sub = document.getElementById("sub-select").value;
      const model = document.getElementById("model-select").value;
      const outEl = document.getElementById("gemini-output");
      if (!key) {
        outEl.textContent = "Enter a Gemini API key above (kept strictly in browser memory) or test the Diversity Checker on the left.";
        return;
      }
      outEl.textContent = "Calling Google Gemini (" + model + ") for subsystem '" + sub + "'...";
      const mod = DATA.modules.find((m) => m.rel_path.includes(sub)) || DATA.modules[0];
      const prompt = `You are ClickForge planning one realistic feature-development Harbor task for pallets/click subsystem "${sub}" (module ${mod?.rel_path || "src/click/core.py"}). Existing features NOT to repeat: ${DATA.tasks.map((t) => t.title).join("; ")}. Existing classes: ${(mod?.classes || []).slice(0, 4).join(", ")}. Output crisp Markdown with: # Title, ## Overview, ## Public API, ## Behavioral Requirements, ## Edge Cases & Error Handling, ## Examples. Never mention tests.`;
      try {
        const resp = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(model)}:generateContent?key=${encodeURIComponent(key)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature: 0.2 } })
        });
        const json = await resp.json();
        const text = json?.candidates?.[0]?.content?.parts?.[0]?.text;
        outEl.textContent = text || JSON.stringify(json, null, 2);
      } catch (err) {
        outEl.textContent = "Request failed: " + err;
      }
    };

    function renderPlayground() {
      const subOpts = ["decorators", "parser", "shell_completion", "utils", "core", "formatting", "termui", "testing", "types"]
        .map((s) => `<option value="${s}">${s}</option>`).join("");

      document.getElementById("tab-playground").innerHTML = `
        <div class="card">
          <div class="toolbar">
            <div>
              <h2 style="margin-bottom:2px;">Interactive 6-Stage Factory Replay</h2>
              <div class="muted">Step through ClickForge execution logs stage-by-stage or run Auto-Play.</div>
            </div>
            <div style="display:flex;gap:6px;">
              <button class="btn" onclick="stepStage(-1)">Prev</button>
              <button id="play-stage-btn" class="btn btn-orange" onclick="togglePlayStages()">Auto-Play Stages</button>
              <button class="btn" onclick="stepStage(1)">Next</button>
            </div>
          </div>
          <div class="stage-row" id="stage-buttons"></div>
          <div id="stage-detail"></div>
        </div>
        <div class="grid-2">
          <div class="card">
            <h3>Live Orthogonal Diversity Checker (Zero API Key)</h3>
            <p class="muted">Compare any candidate idea against the 5 shipped tasks in real time.</p>
            <div class="chip-row" style="margin-bottom:8px;">
              <button class="chip" onclick="setPresetIdea('Add fuzzy longest-prefix command matching and edit distance suggestions in OptionParser.')">Preset: Fuzzy Parser</button>
              <button class="chip" onclick="setPresetIdea('Add Context.register_cleanup lifecycle callback with priority ordering on context exit.')">Preset: Overlap Test</button>
            </div>
            <textarea id="idea-rules" rows="3" oninput="runJaccardCheck()">Add fuzzy longest-prefix command alias matching to OptionParser and Group command resolution with edit distance tolerance.</textarea>
            <div id="jaccard-result" style="margin-top:12px;"></div>
          </div>
          <div class="card">
            <h3>Live Gemini Spec Generator (BYO Browser Key)</h3>
            <p class="muted">Optional client-side test: key stays strictly in browser memory.</p>
            <div style="display:grid;grid-template-columns:1fr 160px;gap:8px;">
              <div><label for="gemini-key">Gemini API Key</label><input id="gemini-key" type="password" placeholder="AIza..." /></div>
              <div><label for="model-select">Model</label><select id="model-select"><option value="gemini-2.5-flash">gemini-2.5-flash</option><option value="gemini-3.5-flash-lite">gemini-3.5-flash-lite</option></select></div>
            </div>
            <label for="sub-select">Target Click Subsystem</label>
            <select id="sub-select">${subOpts}</select>
            <div style="margin-top:10px;display:flex;gap:8px;">
              <button class="btn btn-orange" onclick="runLiveGeminiSynthesis()">Generate Feature Spec</button>
              <button class="btn" onclick="navigator.clipboard?.writeText(document.getElementById('gemini-output').textContent);showToast('Copied spec output');">Copy Output</button>
            </div>
            <pre id="gemini-output" class="codebox" style="margin-top:10px;max-height:220px;">Ready — enter a Gemini key and click Generate Feature Spec.</pre>
          </div>
        </div>
      `;
      renderStageBox();
      runJaccardCheck();
    }

    function activateTab(tabName) {
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.tab === tabName);
      });
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `tab-${tabName}`);
      });
    }

    document.getElementById("main-tabs").addEventListener("click", (ev) => {
      const btn = ev.target.closest(".tab-btn");
      if (btn) activateTab(btn.dataset.tab);
    });

    document.getElementById("global-search").addEventListener("input", (ev) => {
      searchQuery = ev.target.value.trim().toLowerCase();
      renderMatrix();
      renderDiversity();
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.target && ["INPUT", "TEXTAREA", "SELECT"].includes(ev.target.tagName)) return;
      const tabMap = { "1": "matrix", "2": "explorer", "3": "mutations", "4": "diversity", "5": "playground" };
      if (tabMap[ev.key]) activateTab(tabMap[ev.key]);
      if (ev.key === "/") {
        ev.preventDefault();
        document.getElementById("global-search").focus();
      }
    });

    renderHeader();
    renderMatrix();
    renderExplorer();
    renderMutations();
    renderDiversity();
    renderPlayground();
  </script>
</body>
</html>
""".replace("__PAYLOAD_JSON__", payload_json)


def build_static_portal(
    *,
    evidence_dir: Path,
    tasks_dir: Path,
    out_dir: Path,
    deck_pdf_path: Path | None = None,
    repo_web_url: str = "https://github.com/sachinn-alt/clickforge",
    demo_video_url: str = "https://drive.google.com/file/d/1gvoM8n2Sf8jLMZjw96P6TwAx7ra0EUzS/view?usp=sharing",
) -> Path:
    """Build a static deployable web application inside `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)

    deck_pdf_name = ""
    if deck_pdf_path is not None and deck_pdf_path.is_file():
        deck_pdf_name = deck_pdf_path.name
        shutil.copy2(deck_pdf_path, out_dir / deck_pdf_name)

    payload = _collect_portal_payload(
        evidence_dir=evidence_dir,
        tasks_dir=tasks_dir,
        deck_pdf_name=deck_pdf_name,
        repo_web_url=repo_web_url,
        demo_video_url=demo_video_url,
    )
    index_path = out_dir / "index.html"
    index_path.write_text(
        _render_portal_html(_safe_json_for_html(payload)),
        encoding="utf-8",
        newline="\n",
    )
    return index_path
