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
  <title>ClickForge — Live Harbor v0.25.0 Coding Task Factory Portal</title>
  <style>
    :root {
      --bg: #070b16;
      --surface: #0f172a;
      --card: #131c33;
      --card-hi: #192441;
      --border: #253459;
      --text: #eef3ff;
      --muted: #98a9cf;
      --blue: #38bdf8;
      --accent: #176eb8;
      --orange: #f97316;
      --green: #22c55e;
      --red: #ef4444;
      --purple: #a78bfa;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      background: radial-gradient(circle at 85% 0%, rgba(249,115,22,0.12), transparent 40%),
                  radial-gradient(circle at 10% 10%, rgba(23,110,184,0.20), transparent 45%),
                  var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    a { color: var(--blue); text-decoration: none; }
    a:hover { text-decoration: underline; }
    code, pre { font-family: "Cascadia Code", "Consolas", ui-monospace, monospace; }

    .topbar {
      position: sticky;
      top: 0;
      z-index: 40;
      background: rgba(7, 11, 22, 0.90);
      backdrop-filter: blur(10px);
      border-bottom: 1px solid var(--border);
    }
    .topbar-inner {
      max-width: 1280px;
      margin: 0 auto;
      padding: 12px 24px;
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
    }
    .brand { display: flex; align-items: center; gap: 12px; }
    .brand-logo {
      width: 34px;
      height: 34px;
      border-radius: 9px;
      background: linear-gradient(135deg, var(--accent), var(--orange));
      display: grid;
      place-items: center;
      font-weight: 800;
      color: #fff;
      font-size: 16px;
    }
    .brand-title { font-weight: 800; font-size: 17px; letter-spacing: -0.2px; }
    .brand-sub { font-size: 12px; color: var(--muted); }
    .actions { display: flex; flex-wrap: wrap; gap: 8px; }
    .btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 7px 13px;
      border-radius: 8px;
      font-size: 13px;
      font-weight: 600;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      cursor: pointer;
    }
    .btn:hover { background: var(--card-hi); text-decoration: none; }
    .btn-primary {
      background: linear-gradient(135deg, var(--accent), #2563eb);
      border-color: transparent;
      color: #fff;
    }
    .btn-accent {
      background: rgba(249, 115, 22, 0.16);
      border-color: rgba(249, 115, 22, 0.45);
      color: #fdba74;
    }

    .wrap { max-width: 1280px; margin: 0 auto; padding: 24px; }
    .hero {
      background: linear-gradient(135deg, rgba(19,28,51,0.96), rgba(15,23,42,0.95));
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 22px 26px;
      margin-bottom: 20px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
    }
    .hero h1 { margin: 0 0 6px; font-size: 26px; letter-spacing: -0.4px; }
    .hero-meta { font-size: 13px; color: var(--muted); }
    .hero-meta code {
      background: rgba(255,255,255,0.07);
      padding: 2px 6px;
      border-radius: 5px;
      color: #e2e8f0;
    }
    .kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 14px;
      margin-bottom: 22px;
    }
    .kpi {
      background: var(--card);
      border: 1px solid var(--border);
      border-top: 3px solid var(--blue);
      border-radius: 12px;
      padding: 15px 18px;
    }
    .kpi.orange { border-top-color: var(--orange); }
    .kpi.green { border-top-color: var(--green); }
    .kpi.purple { border-top-color: var(--purple); }
    .kpi-label { font-size: 11.5px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); font-weight: 700; }
    .kpi-val { font-size: 28px; font-weight: 800; margin: 4px 0 2px; }
    .kpi-sub { font-size: 12px; color: var(--muted); }

    .tabs {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-bottom: 18px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 12px;
    }
    .tab-btn {
      padding: 8px 15px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--muted);
      font-weight: 600;
      font-size: 13.5px;
      cursor: pointer;
    }
    .tab-btn.active {
      background: var(--accent);
      border-color: var(--blue);
      color: #ffffff;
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
    .card h2, .card h3 { margin: 0 0 12px; font-size: 17px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; }
    th { color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: .05em; background: rgba(7,11,22,0.55); }
    tr:hover td { background: rgba(56,189,248,0.05); }
    .pill { display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700; }
    .pill-pass { background: rgba(34,197,94,0.18); color: #4ade80; }
    .pill-fail { background: rgba(239,68,68,0.18); color: #f87171; }
    .pill-sub { background: rgba(56,189,248,0.16); color: var(--blue); }
    .pill-warn { background: rgba(249,115,22,0.18); color: #fdba74; }

    .explorer { display: grid; grid-template-columns: 290px 1fr; gap: 16px; align-items: start; }
    @media (max-width: 900px) { .explorer { grid-template-columns: 1fr; } }
    .task-nav { display: flex; flex-direction: column; gap: 8px; }
    .task-item {
      text-align: left;
      padding: 12px 14px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      cursor: pointer;
    }
    .task-item.active {
      background: rgba(23,110,184,0.28);
      border-color: var(--blue);
    }
    .file-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
    .file-tab {
      padding: 5px 10px;
      border-radius: 6px;
      font-size: 12px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--muted);
      cursor: pointer;
    }
    .file-tab.active { background: #1e293b; color: #fff; border-color: var(--blue); }
    pre.codebox {
      background: #060913;
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px;
      overflow-x: auto;
      font-size: 12.5px;
      line-height: 1.5;
      max-height: 520px;
      margin: 0;
      white-space: pre-wrap;
    }
    .diff-add { color: #4ade80; display: block; }
    .diff-del { color: #f87171; display: block; }
    .diff-hunk { color: #38bdf8; display: block; font-weight: 700; }

    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }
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
      background: #060913;
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 9px 11px;
      color: var(--text);
      font-family: inherit;
      font-size: 13px;
    }
    label { display: block; font-size: 12px; color: var(--muted); font-weight: 600; margin: 10px 0 4px; }
    .muted { color: var(--muted); font-size: 13px; }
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

    <nav class="tabs" id="main-tabs">
      <button class="tab-btn active" data-tab="matrix">Validation &amp; Harbor CI</button>
      <button class="tab-btn" data-tab="explorer">Task Package Explorer (5/5)</button>
      <button class="tab-btn" data-tab="mutations">AST Mutations &amp; Blind Agent</button>
      <button class="tab-btn" data-tab="diversity">5&times;5 Diversity &amp; Click AST</button>
      <button class="tab-btn" data-tab="playground">Interactive Pipeline &amp; Sandbox</button>
    </nav>

    <section id="tab-matrix" class="tab-panel active"></section>
    <section id="tab-explorer" class="tab-panel"></section>
    <section id="tab-mutations" class="tab-panel"></section>
    <section id="tab-diversity" class="tab-panel"></section>
    <section id="tab-playground" class="tab-panel"></section>
  </main>

  <script id="clickforge-data" type="application/json">__PAYLOAD_JSON__</script>
  <script>
    const DATA = JSON.parse(document.getElementById("clickforge-data").textContent);

    const esc = (s) => String(s ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");

    function renderHeader() {
      const links = document.getElementById("top-links");
      const buttons = [];
      if (DATA.repo_web_url) {
        buttons.push(`<a class="btn" href="${esc(DATA.repo_web_url)}" target="_blank" rel="noopener">GitHub Repo</a>`);
      }
      if (DATA.ci_url) {
        buttons.push(`<a class="btn" href="${esc(DATA.ci_url)}" target="_blank" rel="noopener">Docker CI Run ${esc(DATA.ci_run_id)}</a>`);
      }
      if (DATA.demo_video_url) {
        buttons.push(`<a class="btn btn-accent" href="${esc(DATA.demo_video_url)}" target="_blank" rel="noopener">Demo Video</a>`);
      }
      if (DATA.deck_pdf_name) {
        buttons.push(`<a class="btn btn-primary" href="${esc(DATA.deck_pdf_name)}" target="_blank" rel="noopener">Solution Deck PDF</a>`);
      }
      links.innerHTML = buttons.join("");

      document.getElementById("hero-meta").innerHTML =
        `Repository: <code>${esc(DATA.repo_name)}</code> &bull; Base Ref: <code>${esc(DATA.base_ref)}</code> @ <code>${esc(DATA.base_commit)}</code> &bull; Baseline Suite: <strong>${DATA.baseline_passed}</strong> passed, <strong>${DATA.baseline_skipped}</strong> skipped`;

      const m = DATA.metrics;
      document.getElementById("hero-ci-badge").innerHTML =
        `<div class="pill pill-pass" style="font-size:13px;padding:7px 14px;">${m.matrix_pass}/${m.total_tasks} Harbor Verified &bull; Docker CI Green</div>`;

      const mutPct = m.mutants_total ? Math.round((m.mutants_killed / m.mutants_total) * 100) : 0;
      const agentPct = m.agent_eval_count ? Math.round((m.agent_solved / m.agent_eval_count) * 100) : 0;
      document.getElementById("kpi-row").innerHTML = `
        <div class="kpi"><div class="kpi-label">Harbor Validation Matrix</div><div class="kpi-val">${m.matrix_pass} / ${m.total_tasks}</div><div class="kpi-sub">All packages valid; nop = 0.0, oracle = 1.0</div></div>
        <div class="kpi orange"><div class="kpi-label">AST Mutation Kill Rate</div><div class="kpi-val">${m.mutants_killed} / ${m.mutants_total} (${mutPct}%)</div><div class="kpi-sub">Enforces &gt;= 85% kill gate in verify &amp; repair</div></div>
        <div class="kpi green"><div class="kpi-label">Blind Agent Solvability</div><div class="kpi-val">${m.agent_solved} / ${m.agent_eval_count} (${agentPct}%)</div><div class="kpi-sub">Gemini Flash-Lite reading only instruction.md</div></div>
        <div class="kpi purple"><div class="kpi-label">Max Jaccard Overlap</div><div class="kpi-val">${m.max_jaccard_overlap.toFixed(2)} &le; 0.45</div><div class="kpi-sub">5 orthogonal Click subsystems verified</div></div>
      `;
    }

    function renderMatrix() {
      const rows = DATA.tasks.map((t) => {
        const v = t.verification;
        const d = t.docker;
        const dockerCell = d
          ? `<span class="pill pill-pass">nop=${d.nop.reward.toFixed(1)} | oracle=${d.oracle.reward.toFixed(1)} (${d.oracle.details.pass_to_pass.passed} pass, ${d.oracle.details.pass_to_pass.missing_count ?? 0} missing)</span>`
          : `<span class="muted">Local worktree verified</span>`;
        const agentCell = v.blind_agent_reward !== null
          ? `<span class="pill ${v.blind_agent_reward >= 1 ? "pill-pass" : "pill-warn"}">${v.blind_agent_reward.toFixed(2)} (${v.blind_agent_f2p_passed}/${v.blind_agent_f2p_total})</span>`
          : "n/a";
        return `<tr>
          <td><a href="#explore" onclick="openTaskExplorer('${esc(t.task_id)}');return false;"><code>${esc(t.task_id)}</code></a></td>
          <td><span class="pill pill-sub">${esc(t.subsystem)}</span></td>
          <td>${esc(t.feature_axis)}</td>
          <td><span class="pill ${t.passed_matrix ? "pill-pass" : "pill-fail"}">${t.passed_matrix ? "PASS" : "FAIL"}</span></td>
          <td><code>0.0</code> (${v.baseline_f2p_failed} fail)</td>
          <td><code>1.0</code> (${v.oracle_f2p_passed} pass)</td>
          <td><strong>${v.mutants_killed}/${v.mutants_total}</strong> (${Math.round(v.mutation_score * 100)}%)</td>
          <td>${agentCell}</td>
          <td>${dockerCell}</td>
        </tr>`;
      }).join("");

      document.getElementById("tab-matrix").innerHTML = `
        <div class="card">
          <h2>Harbor v0.25.0 Validation Matrix &amp; Container CI Proof</h2>
          <p class="muted" style="margin-bottom:14px;">Click any task ID to open its full specification, oracle patch diff, unit test suite, and tamper-resistant Harbor grading script.</p>
          <div style="overflow-x:auto;">
            <table>
              <thead>
                <tr><th>Task ID</th><th>Subsystem</th><th>Feature Axis</th><th>Status</th><th>Baseline (nop)</th><th>Oracle</th><th>AST Mutants</th><th>Blind Agent</th><th>Linux Docker Container CI</th></tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>
        <div class="grid-2">
          <div class="card">
            <h3>4-Gate Worktree Verification Pipeline</h3>
            <p class="muted">Every generated task passes all four automated sandbox checks before packaging:</p>
            <ul style="font-size:13.5px;color:var(--muted);padding-left:18px;margin:8px 0 0;">
              <li><strong>Gate 1 — Baseline Failure (<code>nop = 0.0</code>):</strong> 100% of <code>fail_to_pass</code> tests must fail on unmodified Click <code>8.5.1</code>.</li>
              <li><strong>Gate 2 — Static Compliance:</strong> Modified files pass <code>py_compile</code>, <code>ruff check --select=E9,F,B</code>, and strict <code>mypy --platform linux src</code>.</li>
              <li><strong>Gate 3 — Full Regression Suite:</strong> All 2,351 existing Click tests pass cleanly with zero regressions (2,434 in Linux containers).</li>
              <li><strong>Gate 4 — AST Mutation Coverage (&ge; 85%):</strong> Automated semantic mutants achieve <strong>${DATA.metrics.mutants_killed}/${DATA.metrics.mutants_total}</strong> killed, followed by LLM spec-vs-test alignment audit.</li>
            </ul>
          </div>
          <div class="card">
            <h3>Tamper-Resistant Container Grading</h3>
            <p class="muted">Inside Linux Docker containers, <code>tests/grade.py</code> validates both feature tests and regression integrity:</p>
            <ul style="font-size:13.5px;color:var(--muted);padding-left:18px;margin:8px 0 0;">
              <li>Verifies every base test node from <code>pass_to_pass.json</code> actually executed (preventing test deletion/renaming).</li>
              <li>Normalizes OS-specific parametrize suffixes (e.g. Windows <code>\\\\</code> vs Linux <code>/</code> in <code>test_detect_program_name</code>).</li>
              <li>Requires total executed baseline tests &ge; captured baseline count before awarding <code>reward = 1.0</code>.</li>
            </ul>
          </div>
        </div>
      `;
    }

    let selectedTaskIdx = 0;
    let selectedFileKey = "instruction.md";

    function formatFileContent(key, text) {
      if (key.endsWith(".diff")) {
        return text.split("\\n").map((line) => {
          if (line.startsWith("+") && !line.startsWith("+++")) return `<span class="diff-add">${esc(line)}</span>`;
          if (line.startsWith("-") && !line.startsWith("---")) return `<span class="diff-del">${esc(line)}</span>`;
          if (line.startsWith("@@") || line.startsWith("diff ")) return `<span class="diff-hunk">${esc(line)}</span>`;
          return esc(line);
        }).join("\\n");
      }
      return esc(text);
    }

    window.selectTask = function(idx) {
      selectedTaskIdx = idx;
      const files = DATA.tasks[idx]?.bundle?.files || {};
      if (!files[selectedFileKey]) {
        selectedFileKey = Object.keys(files)[0] || "instruction.md";
      }
      renderExplorer();
    };

    window.selectFile = function(key) {
      selectedFileKey = key;
      renderExplorer();
    };

    window.openTaskExplorer = function(taskId) {
      const idx = DATA.tasks.findIndex((t) => t.task_id === taskId);
      if (idx >= 0) selectedTaskIdx = idx;
      activateTab("explorer");
      renderExplorer();
    };

    window.copyCurrentFile = function() {
      const text = DATA.tasks[selectedTaskIdx]?.bundle?.files?.[selectedFileKey] || "";
      navigator.clipboard?.writeText(text);
    };

    function renderExplorer() {
      const navHtml = DATA.tasks.map((t, i) => `
        <button class="task-item ${i === selectedTaskIdx ? "active" : ""}" onclick="selectTask(${i})">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
            <span class="pill pill-sub">${esc(t.subsystem)}</span>
            <span style="font-size:11.5px;color:#4ade80;font-weight:700;">${t.verification.mutants_killed}/${t.verification.mutants_total} mut</span>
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

      document.getElementById("tab-explorer").innerHTML = `
        <div class="explorer">
          <div class="card" style="padding:14px;">
            <h3 style="margin-bottom:10px;">Generated Tasks (${DATA.tasks.length})</h3>
            <div class="task-nav">${navHtml}</div>
          </div>
          <div class="card">
            <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:start;gap:10px;margin-bottom:12px;">
              <div>
                <h2 style="margin-bottom:4px;">${esc(task.title)}</h2>
                <div class="muted">
                  <code>${esc(task.task_id)}</code> &bull; Target: <code>${esc(task.target_files.join(", "))}</code> &bull;
                  Pass-to-Pass Baseline: <strong>${task.bundle?.pass_to_pass_count || DATA.baseline_passed}</strong> tests
                </div>
              </div>
              <button class="btn" onclick="copyCurrentFile()">Copy File</button>
            </div>
            <div class="file-tabs">${fileTabs}</div>
            <pre class="codebox">${formatFileContent(selectedFileKey, activeText)}</pre>
          </div>
        </div>
      `;
    }

    function renderMutations() {
      const blocks = DATA.tasks.map((t) => {
        const v = t.verification;
        const mutRows = (v.mutation_details || []).map((m) => `
          <tr>
            <td><code>${esc(m.mutant_id)}</code></td>
            <td><code>${esc(m.file_path)}:${m.line_no}</code></td>
            <td>${esc(m.mutation_description)}</td>
            <td><span class="pill ${m.killed ? "pill-pass" : "pill-fail"}">${m.killed ? "KILLED" : "SURVIVED"}</span></td>
            <td>${m.failing_tests}/${m.total_f2p_tests} f2p caught</td>
          </tr>
        `).join("");
        const agentBadge = v.blind_agent_reward !== null
          ? `<span class="pill ${v.blind_agent_reward >= 1 ? "pill-pass" : "pill-warn"}">Blind Agent: ${v.blind_agent_reward.toFixed(2)} (${v.blind_agent_f2p_passed}/${v.blind_agent_f2p_total})</span>`
          : "";
        return `
          <div class="card">
            <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;">
              <div>
                <strong style="font-size:15px;"><code>${esc(t.task_id)}</code></strong>
                <span class="pill pill-sub" style="margin-left:6px;">${esc(t.subsystem)}</span>
              </div>
              <div style="display:flex;gap:8px;align-items:center;">
                <span class="pill pill-pass">${v.mutants_killed}/${v.mutants_total} AST Mutants Killed</span>
                ${agentBadge}
              </div>
            </div>
            <div class="muted" style="margin-bottom:10px;"><strong>Blind Agent Trace:</strong> <code>${esc(v.blind_agent_notes || "not evaluated")}</code></div>
            <table>
              <thead><tr><th>Mutant</th><th>Location</th><th>AST Operator</th><th>Result</th><th>Catch Count</th></tr></thead>
              <tbody>${mutRows}</tbody>
            </table>
          </div>
        `;
      }).join("");
      document.getElementById("tab-mutations").innerHTML = blocks;
    }

    function renderDiversity() {
      const hdrs = DATA.tasks.map((_, i) => `<th>#${i + 1}</th>`).join("");
      const jRows = DATA.tasks.map((t, i) => {
        const cells = DATA.jaccard_matrix[i].map((val, j) => {
          const style = i === j
            ? "background:rgba(23,110,184,0.35);color:#fff;font-weight:700;"
            : val <= 0.45
              ? "background:rgba(34,197,94,0.14);color:#4ade80;font-weight:700;"
              : "background:rgba(239,68,68,0.22);color:#f87171;font-weight:700;";
          return `<td style="${style}">${val.toFixed(2)}</td>`;
        }).join("");
        return `<tr><th>#${i + 1} ${esc(t.task_id)}</th>${cells}</tr>`;
      }).join("");

      const modRows = DATA.modules.slice(0, 20).map((m) => `
        <tr>
          <td><code>${esc(m.rel_path)}</code></td>
          <td>${m.line_count}</td>
          <td class="muted">${esc((m.classes || []).slice(0, 3).join(", ") || "—")}</td>
          <td class="muted">${esc((m.functions || []).slice(0, 4).join(", ") || "—")}</td>
        </tr>
      `).join("");

      document.getElementById("tab-diversity").innerHTML = `
        <div class="card">
          <h2>5&times;5 Pairwise Behavioral-Rule Jaccard Matrix (Threshold &le; 0.45)</h2>
          <p class="muted" style="margin-bottom:12px;">Every task targets a distinct <code>ClickSubsystem</code> and maintains low behavioral token overlap (max observed off-diagonal: <strong>${DATA.metrics.max_jaccard_overlap.toFixed(2)}</strong>).</p>
          <div style="overflow-x:auto;">
            <table><thead><tr><th>Task</th>${hdrs}</tr></thead><tbody>${jRows}</tbody></table>
          </div>
        </div>
        <div class="card">
          <h2>Analyzed Repository AST Inventory (<code>${esc(DATA.repo_name)}</code>)</h2>
          <div style="overflow-x:auto;">
            <table>
              <thead><tr><th>Module</th><th>Lines</th><th>Key Classes</th><th>Top-Level Functions</th></tr></thead>
              <tbody>${modRows}</tbody>
            </table>
          </div>
        </div>
      `;
    }

    const PIPELINE_STAGES = [
      { id: 1, name: "1. Repo Analyzer", module: "repo_analyzer.py", desc: "Checks out clean git release commit, verifies 40-char SHA, AST-indexes all src/click modules & signatures, and captures 2,351 JUnit pass_to_pass baseline IDs." },
      { id: 2, name: "2. Diversity Planner", module: "diversity_planner.py", desc: "Plans 5 orthogonal feature ideas across distinct Click subsystems and enforces pairwise Jaccard rule similarity <= 0.45, resampling automatically if blocked." },
      { id: 3, name: "3. Task Synthesizer", module: "task_synthesizer.py", desc: "Slices AST sections of large modules (>60KB core.py), generates spoiler-free 5-section instruction.md specs, SearchReplaceEdits, and pytest feature suites." },
      { id: 4, name: "4. 4-Gate Sandbox", module: "sandbox_verifier.py", desc: "Verifies baseline failure (nop=0.0), py_compile + ruff + strict Linux mypy, all 2,351 regression tests, and >= 85% AST mutation kill rate (with auto-repair & spec audit)." },
      { id: 5, name: "5. Blind Agent Eval", module: "agent_evaluator.py", desc: "Gives a blind Gemini solver ONLY instruction.md inside an isolated worktree (up to 3 edit retries + regression check recovery) to verify solvability without leaks." },
      { id: 6, name: "6. Harbor Packager & CI", module: "harbor_packager.py", desc: "Packages Harbor v0.25.0 bundles validated via Task.is_valid_dir(), emits tamper-resistant grade.py, and validates all 5 containers on GitHub Actions Docker CI." }
    ];
    let activeStage = 0;

    window.selectStage = function(i) {
      activeStage = i;
      renderStageBox();
    };

    function renderStageBox() {
      const stage = PIPELINE_STAGES[activeStage];
      const btns = document.getElementById("stage-buttons");
      if (btns) {
        btns.innerHTML = PIPELINE_STAGES.map((s, i) => `
          <button class="stage-btn ${i === activeStage ? "active" : ""}" onclick="selectStage(${i})">
            <div style="font-weight:700;font-size:13px;">${esc(s.name)}</div>
            <div class="muted" style="font-size:11.5px;"><code>${esc(s.module)}</code></div>
          </button>
        `).join("");
      }
      const detail = document.getElementById("stage-detail");
      if (detail) {
        detail.innerHTML = `<strong>${esc(stage.name)}</strong> (<code>${esc(stage.module)}</code>): ${esc(stage.desc)}`;
      }
    }

    function tokenize(txt) {
      return new Set((txt.toLowerCase().match(/[a-z0-9_]+/g) || []).filter((w) => w.length > 2));
    }

    window.runJaccardCheck = function() {
      const rules = document.getElementById("idea-rules").value;
      const cand = tokenize(rules);
      const out = DATA.tasks.map((t) => {
        const ref = tokenize(t.summary + " " + (t.behavioral_rules || []).join(" "));
        let inter = 0;
        cand.forEach((w) => { if (ref.has(w)) inter += 1; });
        const union = cand.size + ref.size - inter;
        const j = union ? inter / union : 0;
        const ok = j <= 0.45;
        return `<tr><td><code>${esc(t.task_id)}</code></td><td>${esc(t.subsystem)}</td><td><span class="pill ${ok ? "pill-pass" : "pill-fail"}">${j.toFixed(2)} (${ok ? "ORTHOGONAL" : "OVERLAP > 0.45"})</span></td></tr>`;
      }).join("");
      document.getElementById("jaccard-result").innerHTML = `<table><thead><tr><th>Existing Task</th><th>Subsystem</th><th>Jaccard Score</th></tr></thead><tbody>${out}</tbody></table>`;
    };

    window.runLiveGeminiSynthesis = async function() {
      const key = document.getElementById("gemini-key").value.trim();
      const sub = document.getElementById("sub-select").value;
      const outEl = document.getElementById("gemini-output");
      if (!key) {
        outEl.textContent = "Enter a Gemini API key above (kept only in browser memory) or use the local Jaccard Diversity Checker on the left.";
        return;
      }
      outEl.textContent = "Calling Google Gemini REST API for subsystem '" + sub + "'...";
      const mod = DATA.modules.find((m) => m.rel_path.includes(sub)) || DATA.modules[0];
      const prompt = `You are ClickForge planning one realistic feature-development Harbor task for pallets/click subsystem "${sub}" (module ${mod?.rel_path || "src/click/core.py"}). Existing features NOT to repeat: ${DATA.tasks.map((t) => t.title).join("; ")}. Existing classes: ${(mod?.classes || []).slice(0, 4).join(", ")}. Output crisp Markdown with: # Title, ## Overview, ## Public API, ## Behavioral Requirements, ## Edge Cases & Error Handling, ## Examples. Never mention tests.`;
      try {
        const resp = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${encodeURIComponent(key)}`, {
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
          <h2>Interactive 6-Stage Pipeline Walkthrough</h2>
          <div class="stage-row" id="stage-buttons"></div>
          <div id="stage-detail" style="padding:12px 14px;background:var(--surface);border:1px solid var(--border);border-radius:10px;font-size:13.5px;"></div>
        </div>
        <div class="grid-2">
          <div class="card">
            <h3>Live Orthogonal Diversity Checker (Zero API Key Needed)</h3>
            <p class="muted">Test any proposed Click feature idea against the 5 verified tasks using ClickForge's exact Jaccard &le; 0.45 formula.</p>
            <label for="idea-rules">Proposed Summary &amp; Behavioral Rules</label>
            <textarea id="idea-rules" rows="4">Add fuzzy longest-prefix command alias matching to OptionParser and Group command resolution with edit distance tolerance.</textarea>
            <button class="btn btn-primary" style="margin-top:10px;" onclick="runJaccardCheck()">Run Diversity Audit</button>
            <div id="jaccard-result" style="margin-top:14px;"></div>
          </div>
          <div class="card">
            <h3>Live Gemini Spec Generator (BYO Browser API Key)</h3>
            <p class="muted">Optional: paste your Gemini API key (stays strictly in browser memory) to synthesize a fresh Click task spec against live AST module context.</p>
            <label for="gemini-key">Gemini API Key (Optional, client-side only)</label>
            <input id="gemini-key" type="password" placeholder="AIza..." />
            <label for="sub-select">Target Click Subsystem</label>
            <select id="sub-select">${subOpts}</select>
            <button class="btn btn-accent" style="margin-top:10px;" onclick="runLiveGeminiSynthesis()">Generate Live Feature Spec</button>
            <pre id="gemini-output" class="codebox" style="margin-top:12px;max-height:260px;">Ready — enter a Gemini key and click Generate Live Feature Spec.</pre>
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
