"""Self-contained HTML validation & diversity evidence report generator."""

from __future__ import annotations

import html
import re
from pathlib import Path

from task_factory.models import GeneratedTaskRecord, RepoContext


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9_]+", text.lower()) if len(t) > 2}


def compute_pairwise_jaccard(records: list[GeneratedTaskRecord]) -> list[list[float]]:
    """Compute NxN pairwise Jaccard similarity matrix across behavioral rules."""
    tokens = [
        _tokenize(r.idea.summary + " " + " ".join(r.idea.behavioral_rules))
        for r in records
    ]
    n = len(records)
    matrix: list[list[float]] = []
    for i in range(n):
        row: list[float] = []
        for j in range(n):
            a, b = tokens[i], tokens[j]
            if i == j:
                row.append(1.0)
            elif not a or not b:
                row.append(0.0)
            else:
                row.append(round(len(a & b) / len(a | b), 2))
        matrix.append(row)
    return matrix


def generate_html_report(
    output_path: Path,
    ctx: RepoContext,
    records: list[GeneratedTaskRecord],
) -> Path:
    """Write a self-contained HTML validation & diversity report."""
    total = len(records)
    matrix_pass = sum(1 for r in records if r.verification.passed_matrix)
    mutants_killed = sum(r.verification.mutants_killed for r in records)
    mutants_total = sum(r.verification.mutants_total for r in records)
    mut_rate = f"{(mutants_killed / mutants_total):.0%}" if mutants_total else "n/a"

    agent_evals = [r for r in records if r.verification.blind_agent_reward is not None]
    agent_mean = (
        f"{(sum(r.verification.blind_agent_reward or 0.0 for r in agent_evals) / len(agent_evals)):.2f}"
        if agent_evals
        else "n/a"
    )

    jaccard = compute_pairwise_jaccard(records)
    max_off_diag = max(
        (jaccard[i][j] for i in range(total) for j in range(total) if i != j),
        default=0.0,
    )

    task_rows = []
    task_cards = []
    for r in records:
        v = r.verification
        mut_str = (
            f"{v.mutants_killed}/{v.mutants_total} ({v.mutation_score:.0%})"
            if v.mutants_total
            else "0/0"
        )
        agent_str = (
            f"{v.blind_agent_reward:.2f} ({v.blind_agent_f2p_passed}/{v.blind_agent_f2p_total})"
            if v.blind_agent_reward is not None
            else "n/a"
        )
        badge = '<span class="pill pass">PASS</span>' if v.passed_matrix else '<span class="pill fail">FAIL</span>'
        task_rows.append(
            f"<tr><td><code>{html.escape(r.idea.task_id)}</code></td>"
            f"<td><span class='sub'>{html.escape(r.idea.subsystem.value)}</span></td>"
            f"<td>{html.escape(r.idea.feature_axis)}</td>"
            f"<td>{badge}</td>"
            f"<td>{v.baseline_reward:.1f} ({v.baseline_f2p_failed} fail)</td>"
            f"<td>{v.oracle_reward:.1f} ({v.oracle_f2p_passed} pass)</td>"
            f"<td>{mut_str}</td>"
            f"<td>{agent_str}</td>"
            f"<td>{r.repair_attempts}</td></tr>"
        )

        task_dir = Path(r.task_dir)
        inst_path = task_dir / "instruction.md"
        inst_text = inst_path.read_text(encoding="utf-8") if inst_path.is_file() else ""
        mut_items = "".join(
            f"<li><code>{html.escape(m.mutant_id)}</code> L{m.line_no} "
            f"({html.escape(m.mutation_description)}) — "
            f"{'<b>KILLED</b>' if m.killed else 'SURVIVED'} "
            f"({m.failing_tests}/{m.total_f2p_tests} f2p failed)</li>"
            for m in v.mutation_details
        )
        task_cards.append(
            f"""
            <details class="card">
              <summary>
                <strong>{html.escape(r.idea.task_id)}</strong>
                <span class="sub">{html.escape(r.idea.subsystem.value)}</span>
                — {html.escape(r.idea.title)}
              </summary>
              <div class="card-body">
                <p><strong>Feature Axis:</strong> {html.escape(r.idea.feature_axis)} |
                   <strong>Target Files:</strong> <code>{html.escape(', '.join(r.idea.target_files))}</code> |
                   <strong>Blind Agent:</strong> {html.escape(v.blind_agent_notes or 'not run')}</p>
                <h4>Specification (<code>instruction.md</code>)</h4>
                <pre>{html.escape(inst_text)}</pre>
                <h4>Oracle Patch (<code>solution/patch.diff</code>)</h4>
                <pre>{html.escape(r.patch_diff)}</pre>
                <h4>AST Mutation Testing ({mut_str})</h4>
                <ul>{mut_items or '<li>No mutants generated</li>'}</ul>
              </div>
            </details>
            """
        )

    jaccard_headers = "".join(f"<th>{i+1}</th>" for i in range(total))
    jaccard_rows = []
    for i, r in enumerate(records):
        cells = "".join(
            f"<td class='{'diag' if i == j else 'ok' if val <= 0.45 else 'warn'}'>{val:.2f}</td>"
            for j, val in enumerate(jaccard[i])
        )
        jaccard_rows.append(f"<tr><th>{i+1}. {html.escape(r.idea.task_id)}</th>{cells}</tr>")

    doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ClickForge — Validation & Diversity Report</title>
  <style>
    :root {{ --bg: #020305; --card: #0c0f16; --border: #1d2230; --text: #f3f6fc; --muted: #8b95ad; --green: #10b981; --red: #f43f5e; --blue: #38bdf8; }}
    body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--text); margin: 0; padding: 28px; line-height: 1.5; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; }}
    h1, h2 {{ margin: 0 0 12px; }}
    .meta {{ color: var(--muted); margin-bottom: 24px; font-size: 14px; }}
    .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px; margin-bottom: 28px; }}
    .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }}
    .kpi .label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }}
    .kpi .val {{ font-size: 24px; font-weight: 700; margin-top: 4px; color: var(--blue); }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--border); border-radius: 10px; overflow: hidden; margin-bottom: 28px; font-size: 13px; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; }}
    th {{ background: #06080c; color: var(--muted); font-weight: 600; }}
    .pill {{ padding: 2px 8px; border-radius: 999px; font-weight: 600; font-size: 11px; }}
    .pill.pass {{ background: rgba(34,197,94,.16); color: var(--green); }}
    .pill.fail {{ background: rgba(239,68,68,.16); color: var(--red); }}
    .sub {{ background: rgba(96,165,250,.15); color: var(--blue); padding: 2px 7px; border-radius: 6px; font-size: 12px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; margin-bottom: 12px; }}
    .card summary {{ cursor: pointer; padding: 14px 16px; font-size: 14px; }}
    .card-body {{ padding: 0 16px 16px; border-top: 1px solid var(--border); }}
    pre {{ background: #040508; border: 1px solid var(--border); border-radius: 8px; padding: 12px; overflow-x: auto; font-size: 12px; white-space: pre-wrap; }}
    .diag {{ color: var(--muted); }}
    .ok {{ color: var(--green); }}
    .warn {{ color: var(--red); font-weight: 700; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>ClickForge — Automated Harbor v0.25.x Validation Dashboard</h1>
    <div class="meta">
      Repository: <code>{html.escape(ctx.repo_name)}</code> ({html.escape(ctx.base_ref)} @ <code>{html.escape(ctx.base_commit)}</code>)
      &bull; Baseline Suite: <strong>{ctx.baseline_passed}</strong> passing tests
    </div>
    <div class="kpis">
      <div class="kpi"><div class="label">Harbor Validation Matrix</div><div class="val">{matrix_pass}/{total}</div></div>
      <div class="kpi"><div class="label">AST Mutation Kill Rate</div><div class="val">{mutants_killed}/{mutants_total} ({mut_rate})</div></div>
      <div class="kpi"><div class="label">Blind Agent Mean Reward</div><div class="val">{agent_mean}</div></div>
      <div class="kpi"><div class="label">Max Rule Jaccard Overlap</div><div class="val">{max_off_diag:.2f} &le; 0.45</div></div>
    </div>
    <h2>Validation Matrix Summary</h2>
    <table>
      <thead>
        <tr><th>Task ID</th><th>Subsystem</th><th>Feature Axis</th><th>Status</th><th>Baseline (nop)</th><th>Oracle</th><th>AST Mutants</th><th>Blind Agent</th><th>Repairs</th></tr>
      </thead>
      <tbody>
        {''.join(task_rows)}
      </tbody>
    </table>
    <h2>Diversity Audit (Pairwise Behavioral Rule Jaccard Similarity)</h2>
    <table>
      <thead><tr><th>Task</th>{jaccard_headers}</tr></thead>
      <tbody>{''.join(jaccard_rows)}</tbody>
    </table>
    <h2>Task Package Inspector</h2>
    {''.join(task_cards)}
  </div>
</body>
</html>
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(doc, encoding="utf-8", newline="\n")
    return output_path
