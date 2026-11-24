"""Build docs/scoring.html: how a workout log is scored, with every scenario drawn and scored live.

    uv run python docs/build_scoring_doc.py

Numbers in the page come from running eval/score.py on eval/examples.py (and on the baselines in
runs/, if they exist), so the doc can't drift from the code. Re-run after changing the scorer.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from eval import metrics as M  # noqa: E402
from eval.examples import DURATION, EXAMPLES, ground_truth, run  # noqa: E402
from eval.score import DEFAULT_GT, load_ground_truth, score  # noqa: E402
from eval.baselines import BASELINES  # noqa: E402

OUT = REPO / "docs" / "scoring.html"
e = html.escape

# ---- timeline SVG ------------------------------------------------------------------------------

W, PAD_L, PAD_R = 760, 92, 16
PLOT_W = W - PAD_L - PAD_R
ROW_H = 26


def x(t: float) -> float:
    return PAD_L + t / DURATION * PLOT_W


def _segments_svg(segments: list[dict], y: float) -> str:
    out = []
    for s in sorted(segments, key=lambda s: s["start"]):
        x0, x1 = x(s["start"]), x(s["end"])
        w = max(0.0, x1 - x0 - 2)  # 2px surface gap between fills
        tip = f"{s['label']} {s['start']:g}–{s['end']:g} s" + (f" · set {s['set_id']}" if s.get("set_id") else "")
        out.append(
            f'<rect class="seg seg-{s["label"]}" x="{x0 + 1:.1f}" y="{y}" width="{w:.1f}" height="{ROW_H}" rx="4">'
            f"<title>{e(tip)}</title></rect>")
        if s.get("set_id") and w > 18:
            out.append(f'<text class="seg-text" x="{(x0 + x1) / 2:.1f}" y="{y + ROW_H / 2 + 4}">{e(s["set_id"])}</text>')
    return "".join(out)


def _gaps_svg(segments: list[dict], y: float) -> str:
    """Uncovered stretches of the prediction: dashed outline."""
    segs = sorted(segments, key=lambda s: s["start"])
    edges = [0.0] + [v for s in segs for v in (s["start"], s["end"])] + [DURATION]
    out = []
    for a, b in zip(edges[::2], edges[1::2]):
        if b - a > 1e-6:
            out.append(f'<rect class="gap" x="{x(a) + 1:.1f}" y="{y}" width="{x(b) - x(a) - 2:.1f}" height="{ROW_H}" rx="4">'
                       f"<title>nothing predicted {a:g}–{b:g} s</title></rect>"
                       f'<text class="gap-text" x="{(x(a) + x(b)) / 2:.1f}" y="{y + ROW_H / 2 + 4}">gap</text>')
    return "".join(out)


def _diff_svg(gt_segs: list[dict], pred_segs: list[dict], y: float) -> str:
    gt_at, pred_at = M._label_lookup(gt_segs), M._label_lookup(pred_segs)
    step = 0.5
    runs, start = [], None
    n = int(DURATION / step)
    for i in range(n + 1):
        t = (i + 0.5) * step
        # headline view: setup and rest are the same label
        bad = i < n and M.BINARY.get(gt_at(t), gt_at(t)) != M.BINARY.get(pred_at(t), pred_at(t))
        if bad and start is None:
            start = i * step
        if not bad and start is not None:
            runs.append((start, i * step))
            start = None
    out = [f'<rect class="diff-track" x="{PAD_L}" y="{y}" width="{PLOT_W}" height="6" rx="3"/>']
    for a, b in runs:
        out.append(f'<rect class="diff" x="{x(a):.1f}" y="{y}" width="{max(2, x(b) - x(a)):.1f}" height="6" rx="3">'
                   f"<title>labels disagree {a:g}–{b:g} s</title></rect>")
    return "".join(out)


def timeline_svg(gt: dict, pred: dict, rows: list[dict] | None) -> str:
    y_gt, y_pred, y_diff = 22, 96, 150
    h = 190
    parts = [f'<svg class="tl" viewBox="0 0 {W} {h}" role="img" aria-label="ground truth vs prediction timeline">']
    parts.append(f'<text class="row-label" x="{PAD_L - 10}" y="{y_gt + ROW_H / 2 + 4}">ground truth</text>')
    parts.append(f'<text class="row-label" x="{PAD_L - 10}" y="{y_pred + ROW_H / 2 + 4}">prediction</text>')
    parts.append(f'<text class="row-label small" x="{PAD_L - 10}" y="{y_diff + 6}">disagree</text>')
    parts.append(_segments_svg(gt["segments"], y_gt))
    parts.append(_gaps_svg(pred["segments"], y_pred))
    parts.append(_segments_svg(pred["segments"], y_pred))
    # matching
    for r in rows or []:
        if r["status"] == "matched":
            gx = x((r["gt_start"] + r["gt_end"]) / 2)
            px = x((r["pred_start"] + r["pred_end"]) / 2)
            parts.append(f'<line class="match" x1="{gx:.1f}" y1="{y_gt + ROW_H + 2}" x2="{px:.1f}" y2="{y_pred - 2}"/>')
            parts.append(f'<text class="iou" x="{(gx + px) / 2 + 6:.1f}" y="{(y_gt + ROW_H + y_pred) / 2 + 4:.1f}">'
                         f'IoU {r["iou"]:.2f}</text>')
        elif r["status"] == "missed":
            cx = x((r["gt_start"] + r["gt_end"]) / 2)
            parts.append(f'<text class="tag tag-missed" x="{cx:.1f}" y="{y_gt + ROW_H + 18}">✗ missed</text>')
        elif r["status"] == "extra":
            cx = x((r["pred_start"] + r["pred_end"]) / 2)
            parts.append(f'<text class="tag tag-extra" x="{cx:.1f}" y="{y_pred + ROW_H + 15}">+ extra</text>')
    parts.append(_diff_svg(gt["segments"], pred["segments"], y_diff))
    for t in range(0, int(DURATION) + 1, 20):
        parts.append(f'<text class="tick" x="{x(t):.1f}" y="{h - 6}">{t}s</text>')
    parts.append("</svg>")
    return "".join(parts)


# ---- outcome cells -----------------------------------------------------------------------------

OUTCOME_UI = {
    "correct": ("ok", "✓", "correct", "+1"),
    "wrong": ("bad", "✗", "wrong", "−1"),
    "wrong_unanswerable": ("bad", "✗", "answered, GT null", "−1"),
    "abstain_ok": ("neutral", "○", "both null", "0"),
    "abstain_missed": ("warn", "–", "abstained, GT known", "0"),
}


def _val(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def outcome_cell(cell: dict) -> str:
    cls, icon, label, pts = OUTCOME_UI[cell["outcome"]]
    return (f'<td><span class="pill {cls}">{icon} {e(label)} <b>{pts}</b></span>'
            f'<div class="gp">GT {e(_val(cell["gt"]))} · pred {e(_val(cell["pred"]))}</div></td>')


RIGHT = '<span class="pill ok">✓ right</span>'
WRONG = '<span class="pill bad">✗ wrong</span>'


def set_table(rows: list[dict]) -> str:
    head = ("<tr><th>set</th><th>match</th><th>exercise</th><th>family</th><th>weight</th>"
            "<th>reps</th><th>log entry</th></tr>")
    body = []
    for r in rows:
        if r["status"] == "matched":
            w_note = " (per side)" if r["weight"]["compared"] == "per_side" else ""
            body.append(
                f"<tr><td><b>{e(r['gt_set_id'])}</b> ↔ {e(r['pred_set_id'])}</td><td>IoU {r['iou']:.2f}</td>"
                f"{outcome_cell(r['exercise'])}{outcome_cell(r['exercise_family'])}"
                f"{outcome_cell(r['weight']).replace('</div>', e(w_note) + '</div>', 1)}"
                f"{outcome_cell(r['reps'])}"
                f"<td>{RIGHT if r['log_correct'] else WRONG}</td></tr>")
        elif r["status"] == "missed":
            body.append(f"<tr><td><b>{e(r['gt_set_id'])}</b></td><td><span class='pill bad'>✗ missed</span></td>"
                        "<td colspan='4' class='muted'>not scored: no matching predicted set</td>"
                        "<td><span class='pill bad'>✗ wrong</span></td></tr>")
        else:
            body.append(f"<tr><td>— ↔ {e(r['pred_set_id'])}</td><td><span class='pill warn'>+ extra</span></td>"
                        "<td colspan='4' class='muted'>not scored: no true set here (lowers precision)</td>"
                        "<td class='muted'>n/a</td></tr>")
    return f'<table class="sets">{head}{"".join(body)}</table>'


def _pct(v: float | None) -> str:
    return "–" if v is None else f"{100 * v:.0f}%"


def _sel(v: float | None) -> str:
    return "–" if v is None else f"{v:+.2f}".replace("+0.00", "0.00").replace("-", "−")


def headline(r: dict, base: dict | None) -> str:
    items = [
        ("Label accuracy", r["segmentation"]["accuracy"], _pct, ("segmentation", "accuracy")),
        ("Set precision", r["sets"]["precision"], _pct, ("sets", "precision")),
        ("Set recall", r["sets"]["recall"], _pct, ("sets", "recall")),
        ("Exercise score", r["fields"]["exercise"]["selective_score"], _sel, ("fields", "exercise", "selective_score")),
        ("Weight score", r["fields"]["weight"]["selective_score"], _sel, ("fields", "weight", "selective_score")),
        ("Reps score", r["fields"]["reps"]["selective_score"], _sel, ("fields", "reps", "selective_score")),
        ("Log accuracy", r["log_accuracy"], _pct, ("log_accuracy",)),
    ]
    out = []
    for name, v, fmt, path in items:
        ref: Any = base
        for p in path:
            ref = None if ref is None else ref[p]
        changed = base is not None and (v is None) != (ref is None) or (v is not None and ref is not None
                                                                          and abs(v - ref) > 1e-9)
        out.append(f'<div class="kpi{" changed" if changed else ""}"><div class="kpi-v">{fmt(v)}</div>'
                   f'<div class="kpi-n">{name}</div></div>')
    return f'<div class="kpis">{"".join(out)}</div>'


# ---- baselines on real data --------------------------------------------------------------------

def baseline_table() -> str:
    truth = load_ground_truth(DEFAULT_GT)
    rows = []
    for name, fn in BASELINES.items():
        preds = {sid: fn(log, d) for sid, (log, d) in truth.items()}
        p = score(truth, preds)["pooled"]
        f = p["fields"]
        rows.append(
            f"<tr><td><code>{name}</code></td><td>{_pct(p['segmentation']['accuracy'])}</td>"
            f"<td>{_pct(p['segmentation']['per_label']['exercising']['f1'])}</td>"
            f"<td>{_pct(p['segmentation_3label']['macro_f1'])}</td><td>{_pct(p['sets']['f1'])}</td>"
            f"<td>{_sel(f['exercise']['selective_score'])}</td><td>{_sel(f['weight']['selective_score'])}</td>"
            f"<td>{_sel(f['reps']['selective_score'])}</td><td>{_pct(f['weight']['coverage'])}</td>"
            f"<td>{_pct(p['log_accuracy'])}</td></tr>")
    n_sets = sum(len(log["sets"]) for log, _ in truth.values())
    return (f"<p>Pooled over the {len(truth)} complete annotated sessions ({n_sets} sets): "
            f"{', '.join(f'<code>{s}</code>' for s in truth)}.</p>"
            "<table class='data'><tr><th>baseline</th><th>label acc.</th><th>exercising F1</th>"
            "<th>3-label macro-F1</th><th>set F1</th>"
            "<th>exercise</th><th>weight</th><th>reps</th><th>weight coverage</th><th>log acc.</th></tr>"
            + "".join(rows) + "</table>")


# ---- page --------------------------------------------------------------------------------------

CSS = """
:root{color-scheme:light;--surface:#fcfcfb;--surface-2:#f3f2ef;--border:#e2e1dc;--text:#0b0b0b;--text-2:#52514e;
--muted:#7a7974;--ex:#2a78d6;--setup:#eb6834;--rest:#d6d5cf;--diff:#d03b3b;--ok:#0ca30c;--ok-t:#006300;--bad:#d03b3b;
--warn:#fab219;--warn-t:#7a5200;--neutral:#a3a29c;--accent:#2a78d6}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#1a1a19;--surface-2:#242422;--border:#383835;
--text:#f0efec;--text-2:#c3c2b7;--muted:#97968e;--ex:#3987e5;--setup:#d95926;--rest:#4a4a46;--diff:#e66767;
--ok:#0ca30c;--ok-t:#5fd35f;--bad:#e66767;--warn:#fab219;--warn-t:#fab219;--neutral:#6f6e69;--accent:#3987e5}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface);color:var(--text);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",
Inter,sans-serif}
main{max-width:980px;margin:0 auto;padding:40px 24px 80px}
h1{font-size:30px;margin:0 0 6px;letter-spacing:-.01em}
h2{font-size:21px;margin:48px 0 10px;padding-top:12px;border-top:1px solid var(--border)}
h3{font-size:16px;margin:0 0 4px}
p,li{color:var(--text-2)} b,strong{color:var(--text)}
code{font:13px ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--surface-2);padding:1px 5px;border-radius:4px}
.lede{font-size:17px;color:var(--text-2);max-width:760px}
nav.toc{display:flex;flex-wrap:wrap;gap:6px 14px;margin:18px 0 0;font-size:14px}
nav.toc a{color:var(--accent);text-decoration:none}
.stages{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:18px 0}
.stage{border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--surface-2)}
.stage .n{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.stage p{margin:4px 0 0;font-size:13.5px}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th{text-align:left;color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
th,td{padding:7px 8px;border-bottom:1px solid var(--border);vertical-align:top}
table.data td{font-variant-numeric:tabular-nums}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:13px;color:var(--text-2);margin:8px 0 4px}
.sw{display:inline-block;width:14px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px}
.card{border:1px solid var(--border);border-radius:12px;padding:18px 20px;margin:16px 0;background:var(--surface)}
.card .q{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
.card h3{font-size:17px;margin:2px 0 8px}
.card .expl{margin:10px 0 12px}
svg.tl{width:100%;height:auto;display:block}
.seg-exercising{fill:var(--ex)} .seg-setup{fill:var(--setup)} .seg-rest{fill:var(--rest)}
.seg:hover{stroke:var(--text);stroke-width:2}
.seg-text{fill:#fff;font:600 12px sans-serif;text-anchor:middle;pointer-events:none}
.gap{fill:none;stroke:var(--diff);stroke-dasharray:4 3;stroke-width:1.5}
.gap-text{fill:var(--diff);font:600 11px sans-serif;text-anchor:middle}
.row-label{fill:var(--text-2);font:12px sans-serif;text-anchor:end} .row-label.small{font-size:11px;fill:var(--muted)}
.tick{fill:var(--muted);font:11px sans-serif;text-anchor:middle}
.match{stroke:var(--text-2);stroke-width:1.5;stroke-dasharray:3 3}
.iou{fill:var(--text);font:600 11px sans-serif}
.tag{font:600 11px sans-serif;text-anchor:middle} .tag-missed{fill:var(--bad)} .tag-extra{fill:var(--warn-t)}
.diff-track{fill:var(--surface-2)} .diff{fill:var(--diff)}
.kpis{display:grid;grid-template-columns:repeat(7,1fr);gap:8px;margin:8px 0 12px}
.kpi{border:1px solid var(--border);border-radius:8px;padding:8px 10px;background:var(--surface-2)}
.kpi.changed{border-color:var(--text-2);background:var(--surface)}
.kpi.changed .kpi-v::after{content:" ●";font-size:9px;vertical-align:3px;color:var(--text-2)}
.kpi-v{font:600 18px/1.2 sans-serif;font-variant-numeric:tabular-nums;color:var(--text)}
.kpi-n{font-size:11.5px;color:var(--muted)}
.kpi:not(.changed) .kpi-v{color:var(--text-2);font-weight:500}
.pill{display:inline-block;border-radius:999px;padding:1px 8px;font-size:12px;white-space:nowrap;border:1px solid}
.pill.ok{color:var(--ok-t);border-color:var(--ok)} .pill.bad{color:var(--bad);border-color:var(--bad)}
.pill.warn{color:var(--warn-t);border-color:var(--warn)} .pill.neutral{color:var(--text-2);border-color:var(--neutral)}
.gp{font-size:11.5px;color:var(--muted);margin-top:2px}
.muted{color:var(--muted)}
table.sets td{font-size:13px} table.sets td:first-child,table.sets td:nth-child(2){white-space:nowrap}
.formula{font:14px ui-monospace,Menlo,monospace;background:var(--surface-2);border-radius:8px;padding:12px 14px;
color:var(--text);margin:10px 0;line-height:1.8}
.tree{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;align-items:center;margin:10px 0;font-size:14px}
.tree .cond{color:var(--text-2)}
.callout{border-left:3px solid var(--accent);padding:8px 14px;background:var(--surface-2);border-radius:0 8px 8px 0;margin:14px 0}
@media (max-width:760px){.stages{grid-template-columns:1fr 1fr}.kpis{grid-template-columns:repeat(4,1fr)}}
"""


def build() -> str:
    gt = ground_truth()
    perfect = run(EXAMPLES[0])
    groups: dict[str, list] = {}
    for ex in EXAMPLES:
        groups.setdefault(ex.group, []).append(ex)

    cards = []
    toc = []
    for group, exs in groups.items():
        gid = group.lower().replace(" & ", "-").replace(" ", "-")
        toc.append(f'<a href="#{gid}">{e(group)}</a>')
        cards.append(f'<h2 id="{gid}">What if… · {e(group)}</h2>')
        for ex in exs:
            r = run(ex)
            issues = "".join(f"<li><code>{e(i['code'])}</code> {e(i['message'])}</li>" for i in r["issues"])
            cards.append(
                f'<section class="card" id="{ex.id}"><div class="q">What happens to the score if…</div>'
                f"<h3>…{e(ex.title)}</h3>"
                f"{timeline_svg(gt, ex.pred, r['per_set'])}"
                f"{headline(r, None if ex.id == 'perfect' else perfect)}"
                f'<p class="expl">{ex.explanation}</p>'
                + (f'<p class="muted">Validator: valid = {"yes" if r["valid"] else "NO"}</p><ul>{issues}</ul>'
                   if r["issues"] else "")
                + f"{set_table(r['per_set'])}</section>")

    try:
        baselines = baseline_table()
    except Exception as exc:  # no data checked out
        baselines = f"<p class='muted'>(baselines unavailable: {e(str(exc))})</p>"

    outcome_rows = "".join(
        f"<tr><td><span class='pill {c}'>{i} {e(l)}</span></td><td><code>{o}</code></td><td><b>{p}</b></td>"
        f"<td>{'counts' if o != 'abstain_ok' and o != 'abstain_missed' else 'no'}</td>"
        f"<td>{'yes' if o in ('correct', 'wrong', 'abstain_missed') else 'no'}</td>"
        f"<td>{'yes' if M.is_right(o) else 'no'}</td></tr>"
        for o, (c, i, l, p) in OUTCOME_UI.items())

    families = json.loads(M.FAMILIES_PATH.read_text())["families"]
    fam_rows = "".join(f"<tr><td><code>{f}</code></td><td>{', '.join(names)}</td></tr>" for f, names in families.items())

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>How a workout log is scored</title><style>{CSS}</style></head><body><main>
<h1>How a workout log is scored</h1>
<p class="lede">The scorer (<code>eval/score.py</code>) compares an agent's workout log with the human ground truth
of the same session. This page explains every rule and shows, scenario by scenario, what happens to the score. All
numbers on this page are produced by the real scorer (<code>docs/build_scoring_doc.py</code>), not written by hand.</p>
<nav class="toc"><a href="#overview">Overview</a><a href="#timeline">Timeline</a><a href="#outcomes">Field outcomes</a><a href="#selective">Selective
score</a><a href="#weight">Weight rules</a>{''.join(toc)}<a href="#baselines">Baselines on real data</a>
<a href="#reference">Metric reference</a></nav>

<h2 id="overview">Overview: four stages</h2>
<div class="stages">
<div class="stage"><div class="n">1 · Timeline</div><b>Label accuracy</b><p>Both timelines are sampled every
~0.1 s. Share of time where both agree on <i>exercising</i> vs. <i>not exercising</i> (setup counts as rest).</p></div>
<div class="stage"><div class="n">2 · Set detection</div><b>Match sets</b><p>Each true set is paired with at most
one predicted set, if their temporal IoU ≥ 0.5. Unpaired = <i>missed</i> or <i>extra</i>.</p></div>
<div class="stage"><div class="n">3 · Set fields</div><b>Exercise, weight, reps</b><p>On paired sets only: each field
is correct (+1), wrong (−1) or abstained (0). Summed into a selective score.</p></div>
<div class="stage"><div class="n">4 · Whole log</div><b>Log accuracy</b><p>Share of <i>true</i> sets that were found
and have all three fields right. Missed sets count as wrong.</p></div>
</div>
<p>Every scenario below uses the same 120-second ground truth: two sets, <b>s1</b> = barbell bench press, 135 lb on a 45 lb
bar (45 lb plates per side), 10 reps; and <b>s2</b> = lat pulldown, 12 reps, with the weight <b>not visible</b> in the
video (null).</p>
<div class="legend"><span><span class="sw" style="background:var(--ex)"></span>exercising</span>
<span><span class="sw" style="background:var(--setup)"></span>setup</span>
<span><span class="sw" style="background:var(--rest)"></span>rest</span>
<span><span class="sw" style="background:var(--diff)"></span>disagree on exercising vs. not</span>
<span>- - - matched pair, with its IoU</span></div>
{timeline_svg(gt, gt, perfect['per_set'])}

<h2 id="timeline">Timeline: why setup counts as rest</h2>
<p>The headline timeline metric has two labels, <b>exercising</b> and <b>not exercising</b>: setup is merged into rest
before label accuracy and F1 are computed. Agents may (and should) still output <code>setup</code> segments; they just
aren't penalized for where those segments start and end.</p>
<ul>
<li>Setup is about 10 % of annotated time but would be one of three labels in macro-F1, so an agent that never
predicts it could never get macro-F1 above ≈ 67 %.</li>
<li>Setup is annotated only when equipment handling is visible, so the amount varies a lot by session (from 2 % to
17 % of the time). Scoring its boundaries mostly measures annotator style.</li>
<li>What setup is useful for, reading the weight, is already scored by the weight field.</li>
</ul>
<p>The three-label numbers (exercising / setup / rest) are still in the JSON as <code>segmentation_3label</code>, as a
diagnostic. A dedicated <i>weight-change</i> metric (did the agent notice when the weight changed between sets?) is
planned for later.</p>

<h2 id="match">Set matching (IoU)</h2>
<p>IoU (intersection over union) of two sets = seconds they overlap ÷ seconds covered by either. A predicted set pairs
with a true set when IoU ≥ 0.5, one-to-one. Since sets in one log never overlap, a set can clear 0.5 with at most one set
of the other log, so the pairing is never ambiguous.</p>
<div class="formula">IoU = overlap / (len(true) + len(pred) − overlap)<br>
2 s late on a 30 s set → 28 / 32 = 0.88 ✓ &nbsp;·&nbsp; 15 s late → 15 / 45 = 0.33 ✗ &nbsp;·&nbsp;
two sets merged → 30 / 70 = 0.43 ✗</div>
<p>Matching is all-or-nothing: a set below the threshold loses <i>all</i> its field scores, even if the exercise,
weight and reps were right. Label accuracy is the forgiving, per-second view of the same errors.</p>

<h2 id="outcomes">Field outcomes</h2>
<p>For a matched pair, each of exercise, weight and reps gets exactly one of five outcomes. <code>null</code> means
“can't tell from the video”, for both the ground truth and the agent.</p>
<div class="tree">
<span class="cond">Agent answered <code>null</code>, truth <code>null</code></span><span><span class="pill neutral">○ both null</span> 0 points; the log entry is right</span>
<span class="cond">Agent answered <code>null</code>, truth has a value</span><span><span class="pill warn">– abstained, GT known</span> 0 points; a missed opportunity</span>
<span class="cond">Agent answered, truth <code>null</code></span><span><span class="pill bad">✗ answered, GT null</span> −1, even if the guess is the real weight</span>
<span class="cond">Agent answered, equals truth</span><span><span class="pill ok">✓ correct</span> +1</span>
<span class="cond">Agent answered, differs from truth</span><span><span class="pill bad">✗ wrong</span> −1</span>
</div>
<table><tr><th>outcome</th><th>code</th><th>points</th><th>counts as answered</th><th>counts as answerable</th>
<th>right for log accuracy</th></tr>{outcome_rows}</table>

<h2 id="selective">The selective score</h2>
<div class="formula">points = #correct − penalty × (#wrong + #answered-but-GT-null)<br>
selective score = points / #answerable &nbsp;&nbsp;(answerable = matched sets whose truth has a value)<br>
coverage = #answered / #matched &nbsp;·&nbsp; accuracy on answered = #correct / #answered</div>
<ul>
<li><b>Range:</b> 1 = every visible value right and every invisible one abstained. 0 = always abstaining. It can go
below 0 (and below −1 if the agent answers many invisible fields).</li>
<li><b>Why divide by answerable sets?</b> In the current data the weight is invisible in about half of the sets. Dividing by
all sets would cap a perfect agent at ≈ 0.5 for weight; this way a perfect log is always 1.</li>
<li><b>When does guessing pay?</b> With penalty 1, answering a visible field helps only if the agent is right more than
50 % of the time (penalty <i>p</i>: more than p / (1 + p)). Answering an invisible field never helps.</li>
<li><b>The penalty</b> is a parameter (<code>--wrong-penalty</code>, default 1) because PROJECT.md leaves its final value
open.</li>
<li>Selective scores are computed on <b>matched</b> sets only. Missed sets are caught by recall and log accuracy.</li>
</ul>

<h2 id="weight">Weight and exercise rules</h2>
<ul>
<li>All weights are in <b>lb</b>. A weight in another unit can't be compared and counts as wrong.</li>
<li><b>Dumbbells:</b> one dumbbell. <b>Machines / cables:</b> the stack or display value.</li>
<li><b>Barbell sets</b> (whenever the ground truth has <code>per_side</code>) are compared on <b>plates per side</b>.
The agent's <code>per_side</code> is used, or <code>(value − bar) / 2</code> if it gave both. A total without the bar
can't be compared and counts as wrong.</li>
<li><b>Exact match</b> is required for points (to 0.01 lb). As extra diagnostics on answered sets with a known truth, the
scorer reports the share <b>within ±5 lb</b> and <b>within ±10 %</b> (of the compared number, so per side for
barbells).</li>
<li><b>Exercise</b> must match the name exactly for points and for log accuracy. A lenient <b>family</b> score reports
the same thing with families (<code>eval/exercise_families.json</code>); an exercise not listed is its own family.</li>
<li><b>Reps</b> are exact-match for points; reps MAE and “within ±1” are reported over sets where both gave a number.</li>
</ul>
<table><tr><th>family</th><th>exercises</th></tr>{fam_rows}</table>

{''.join(cards)}

<h2 id="baselines">Baselines on real data</h2>
<p>Trivial predictions built from the ground truth (<code>eval/baselines.py</code>) that pin down the ends of each scale.
Any real agent should land between <code>all_rest</code> / <code>gt_segments_abstain</code> and <code>gt</code>.</p>
{baselines}
<div class="callout"><code>all_rest</code> already gets most seconds right, because not exercising is about two thirds of
the time. That's why <b>exercising F1</b> is reported next to label accuracy: it is 0 for <code>all_rest</code>.</div>

<h2 id="reference">Metric reference</h2>
<table>
<tr><th>metric</th><th>definition</th><th>JSON path</th></tr>
<tr><td>label accuracy</td><td>seconds where both say exercising, or both say not exercising (setup = rest) ÷ session seconds; uncovered seconds count as wrong</td><td><code>segmentation.accuracy</code></td></tr>
<tr><td>exercising F1</td><td>F1 of the exercising label over seconds</td><td><code>segmentation.per_label.exercising.f1</code></td></tr>
<tr><td>3-label diagnostics</td><td>the same with exercising / setup / rest kept apart, incl. macro-F1 (labels absent from both are skipped)</td><td><code>segmentation_3label.*</code></td></tr>
<tr><td>set precision / recall / F1</td><td>matched ÷ predicted sets, matched ÷ true sets, 2·matched ÷ (true + predicted)</td><td><code>sets.*</code></td></tr>
<tr><td>selective score</td><td>points ÷ answerable matched sets (per field)</td><td><code>fields.&lt;f&gt;.selective_score</code></td></tr>
<tr><td>coverage</td><td>answered ÷ matched sets</td><td><code>fields.&lt;f&gt;.coverage</code></td></tr>
<tr><td>accuracy on answered</td><td>correct ÷ answered</td><td><code>fields.&lt;f&gt;.accuracy_answered</code></td></tr>
<tr><td>right</td><td>(correct + both null) ÷ matched sets</td><td><code>fields.&lt;f&gt;.right</code></td></tr>
<tr><td>weight within ±5 lb / ±10 %</td><td>over matched sets where both gave a comparable weight</td><td><code>fields.weight.within_*</code></td></tr>
<tr><td>reps MAE / within ±1</td><td>over matched sets where both gave a number</td><td><code>fields.reps.mae</code>, <code>within_1</code></td></tr>
<tr><td>log accuracy</td><td>true sets that are matched with exercise, weight and reps all right ÷ true sets</td><td><code>log_accuracy</code></td></tr>
</table>
<p>Fields: <code>exercise</code>, <code>exercise_family</code>, <code>weight</code>, <code>reps</code>.
<b>Pooled</b> results add up the counts (seconds, sets, outcomes) of all sessions before dividing, so longer sessions
and sessions with more sets weigh more. Per-session results are in <code>per_session</code>, with one row per set in
<code>per_set</code> for error analysis.</p>
<p class="muted">Run: <code>uv run python -m eval.score --pred runs/&lt;run&gt;/predictions --out runs/&lt;run&gt;/metrics.json</code>.
Rebuild this page: <code>uv run python docs/build_scoring_doc.py</code>.</p>
</main></body></html>
"""


if __name__ == "__main__":
    OUT.write_text(build(), encoding="utf-8")
    print(f"wrote {OUT}")
