"""Trajectory viewer: static HTML pages for a run, built from its traces, predictions and metrics.

    uv run python -m eval.viz runs/<run>            # writes runs/<run>/rep<k>/viz/index.html + one page per session

Each episode page shows the session timeline (truth vs. the agent's final log), where the agent looked turn by
turn, time and tokens per turn, every turn's reasoning, tool calls and images, and the set-by-set outcome.
eval/run.py builds these pages at the end of every run. Images are linked from rep<k>/images/, not copied.
"""

from __future__ import annotations

import json
import re
import sys
from html import escape
from pathlib import Path
from typing import Any

from .score import DEFAULT_GT, load_ground_truth

W = 1080          # SVG width (viewBox units; the SVG scales to the page)
LEFT = 92         # room for row labels
PLOT = W - LEFT - 12

CSS = """
:root{color-scheme:light;--surface:#fcfcfb;--surface-2:#f3f2ef;--border:#e2e1dc;--grid:#e8e7e2;--text:#0b0b0b;
--text-2:#52514e;--muted:#7a7974;--ex:#2a78d6;--setup:#eb6834;--rest:#d6d5cf;--ok:#0ca30c;--ok-t:#006300;--bad:#d03b3b;
--neutral:#a3a29c;--s1:#2a78d6;--s2:#eb6834;--s3:#6250d6;--s4:#1baf7a;--accent:#2a78d6}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#1a1a19;--surface-2:#242422;--border:#383835;
--grid:#2e2e2c;--text:#f0efec;--text-2:#c3c2b7;--muted:#97968e;--ex:#3987e5;--setup:#d95926;--rest:#4a4a46;--ok:#0ca30c;
--ok-t:#5fd35f;--bad:#e66767;--neutral:#6f6e69;--s1:#3987e5;--s2:#d95926;--s3:#9085e9;--s4:#199e70;--accent:#3987e5}}
body{margin:0;background:var(--surface);color:var(--text);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",
Helvetica,Arial,sans-serif}
main{max-width:1120px;margin:0 auto;padding:24px 20px 80px}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:36px 0 8px} a{color:var(--accent)}
.sub{color:var(--text-2);margin:0 0 16px}
code,.mono{font:12.5px ui-monospace,SFMono-Regular,Menlo,monospace}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:8px;margin:12px 0}
.kpi{border:1px solid var(--border);border-radius:8px;padding:8px 10px;background:var(--surface-2)}
.kpi .v{font:600 18px/1.2 sans-serif;font-variant-numeric:tabular-nums} .kpi .n{font-size:11.5px;color:var(--muted)}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12.5px;color:var(--text-2);margin:6px 0}
.legend svg{vertical-align:-2px;margin-right:5px}
svg text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
.lbl{fill:var(--text-2);font-size:12px;text-anchor:end} .tick{fill:var(--muted);font-size:11px;text-anchor:middle}
.grid{stroke:var(--grid);stroke-width:1} .hit{fill:transparent;cursor:pointer}
.seg-exercising{fill:var(--ex)} .seg-setup{fill:var(--setup)} .seg-rest{fill:var(--rest)}
.ok{fill:var(--ok)} .bad{fill:var(--bad)} .abst{fill:var(--neutral)}
.band{fill:var(--ex);opacity:.10} .look-sheet{stroke:var(--text-2);stroke-width:1}
.look-frame{fill:var(--text)} .look-zoom{fill:none;stroke:var(--bad);stroke-width:1.5}
.look-video{fill:var(--surface-2);stroke:var(--text-2);stroke-width:1}
[data-tip]:hover{opacity:.8}
#tip{position:fixed;pointer-events:none;background:var(--surface);border:1px solid var(--border);border-radius:6px;
padding:6px 9px;font-size:12px;color:var(--text-2);box-shadow:0 2px 8px rgba(0,0,0,.15);max-width:360px;display:none;
white-space:pre-line;z-index:9}
table{border-collapse:collapse;width:100%;font-size:13px} th{text-align:left;color:var(--muted);font-weight:600;
font-size:11.5px;text-transform:uppercase;letter-spacing:.04em} th,td{padding:6px 8px;border-bottom:1px solid var(--border);
vertical-align:top} td.num{font-variant-numeric:tabular-nums;text-align:right}
.pill{display:inline-block;border-radius:10px;padding:0 7px;font-size:11.5px;border:1px solid var(--border)}
.pill.correct{color:var(--ok-t);border-color:var(--ok)} .pill.wrong,.pill.wrong_unanswerable{color:var(--bad);border-color:var(--bad)}
.turn{border:1px solid var(--border);border-radius:10px;margin:12px 0;padding:12px 14px;scroll-margin-top:12px}
.turn:target{border-color:var(--accent)}
.turn h3{font-size:14px;margin:0 0 6px} .turn .meta{color:var(--muted);font-size:12px;font-weight:400}
.reason{white-space:pre-wrap;color:var(--text-2);font-size:12.5px;max-height:220px;overflow:auto;background:var(--surface-2);
border-radius:6px;padding:8px 10px;margin:6px 0}
.call{margin:6px 0;font-size:12.5px} .call .res{color:var(--text-2);white-space:pre-wrap} .call.err .res{color:var(--bad)}
.thumbs{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px} .thumbs img{height:130px;border-radius:4px;border:1px solid var(--border)}
.thumbs img.strip{height:auto;max-width:100%}
.note{color:var(--muted);font-size:12px}
"""

JS = """
const tip=document.getElementById('tip');
document.addEventListener('pointermove',e=>{const t=e.target.closest('[data-tip]');
 if(!t){tip.style.display='none';return}
 tip.textContent=t.dataset.tip;tip.style.display='block';
 const x=Math.min(e.clientX+14,innerWidth-tip.offsetWidth-8);tip.style.left=x+'px';tip.style.top=(e.clientY+14)+'px'});
document.addEventListener('click',e=>{const t=e.target.closest('[data-turn]');if(t)location.hash='turn-'+t.dataset.turn});
"""


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            f"<title>{escape(title)}</title><style>{CSS}</style><main>{body}</main><div id='tip'></div>"
            f"<script>{JS}</script></html>")


def _fmt_s(t: float) -> str:
    return f"{t:.1f}s"


def _num(v: float | None, kind: str) -> str:
    if v is None:
        return "–"
    return {"pct": f"{100 * v:.0f}%", "sel": f"{v:+.2f}", "usd": f"${v:.3f}", "s": f"{v:.0f}s", "n": f"{v:,.0f}"}[kind]


def _kpis(items: list[tuple[str, str]]) -> str:
    return "<div class='kpis'>" + "".join(f"<div class='kpi'><div class='v'>{escape(v)}</div><div class='n'>"
                                          f"{escape(n)}</div></div>" for n, v in items) + "</div>"


def _legend(items: list[tuple[str, str]]) -> str:
    """items: (swatch svg, label)."""
    return "<div class='legend'>" + "".join(f"<span><svg width='14' height='12'>{sw}</svg>{escape(lab)}</span>"
                                            for sw, lab in items) + "</div>"


# ---- episode data -----------------------------------------------------------------------------

def _video_turns(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """video_windows traces: windows run in parallel, so events are grouped by their turn id ("<window>" or
    "<window>.<round>"), not by trace order. A round's closer looks belong to it; the closing video_window
    event goes to the window's first round (which watched the clip). Tool calls are the final log."""
    by: dict[str, dict[str, Any]] = {}
    log: dict[str, Any] = {"n": "log", "model": None, "tools": [], "memory": [], "errors": []}
    def turn(n: Any) -> dict[str, Any]:
        n = str(n)
        w, _, r = n.partition(".")
        return by.setdefault(n, {"n": n, "w": int(w), "round": int(r or 1), "model": None, "tools": [],
                                 "memory": [], "errors": []})
    for e in events:
        k = e["kind"]
        if k == "model_call":
            turn(e["turn"])["model"] = e
        elif k == "video_look":
            turn(e["turn"])["tools"].append(e)
        elif k == "video_window":
            w, dot, _ = str(e["turn"]).partition(".")
            turn(f"{w}.1" if dot else w)["video"] = e
        elif k == "model_error" and e.get("turn") is not None:
            turn(e["turn"])["errors"].append(e)
        elif k == "tool_call":
            log["tools"].append(e)
        elif k in ("budget", "crash", "model_error"):
            log["errors"].append(e)
    turns = sorted(by.values(), key=lambda t: (t["w"], t["round"]))
    first = {t["w"]: t for t in turns if t.get("video")}
    for t in turns:
        t["n_rounds"] = sum(1 for u in turns if u["w"] == t["w"])
        if t["round"] == t["n_rounds"] and t["w"] in first:
            t["answer"] = first[t["w"]]["video"]
    return turns + ([log] if log["tools"] or log["errors"] else [])


def turns_of(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group the trace into turns: a model call and the tool calls that follow it. Tool calls before the first
    model call (a scripted schedule) form turn 0."""
    if any(e["kind"] == "video_window" for e in events):
        return _video_turns(events)
    turns: list[dict[str, Any]] = []
    cur: dict[str, Any] = {"n": 0, "model": None, "tools": [], "memory": [], "errors": []}
    for e in events:
        k = e["kind"]
        if k == "model_call":
            if cur["model"] is not None or cur["tools"]:
                turns.append(cur)
            cur = {"n": e.get("turn", len(turns) + 1), "model": e, "tools": [], "memory": [], "errors": []}
        elif k == "tool_call":
            cur["tools"].append(e)
        elif k == "memory":
            cur["memory"].append(e)
        elif k in ("model_error", "budget", "crash"):
            cur["errors"].append(e)
    if cur["model"] is not None or cur["tools"] or cur["errors"]:
        turns.append(cur)
    return turns


def tool_span(tools: list[dict[str, Any]]) -> float:
    """Wall-clock of a turn's tool calls (they run in parallel, so not the sum of their durations)."""
    if not tools:
        return 0.0
    return max(c["t"] for c in tools) - min(c["t"] - c["duration_s"] for c in tools)


def _set_added_turn(turns: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for t in turns:
        for c in t["tools"]:
            m = re.match(r"Added (s\d+)", c.get("result") or "")
            if c["name"] == "add_set" and m:
                out.setdefault(m.group(1), t["n"])
    return out


# ---- charts -----------------------------------------------------------------------------------

def _x(t: float, duration: float) -> float:
    return LEFT + PLOT * t / duration


def _axis(duration: float, y0: float, y1: float) -> str:
    step = next(s for s in (30, 60, 120, 300, 600) if duration / s <= 12)
    out = []
    for i in range(int(duration // step) + 1):
        x = _x(i * step, duration)
        m, s = divmod(i * step, 60)
        out.append(f"<line class='grid' x1='{x:.1f}' x2='{x:.1f}' y1='{y0}' y2='{y1}'/>"
                   f"<text class='tick' x='{x:.1f}' y='{y1 + 14}'>{m}:{s:02d}</text>")
    return "".join(out)


def _segments(segs: list[dict[str, Any]], duration: float, y: float, h: float, tips: dict[str, str]) -> str:
    out = []
    for s in segs:
        x0, x1 = _x(s["start"], duration), _x(s["end"], duration)
        tip = tips.get(s.get("set_id") or "", f"{s['label']} {_fmt_s(s['start'])}–{_fmt_s(s['end'])}")
        out.append(f"<rect class='seg-{s['label']}' x='{x0:.2f}' y='{y}' width='{max(0.5, x1 - x0 - 1):.2f}' "
                   f"height='{h}' rx='2' data-tip='{escape(tip)}'/>")
    return "".join(out)


def timeline_svg(gt: dict[str, Any], pred: dict[str, Any], per_set: list[dict[str, Any]], turns: list[dict[str, Any]],
                 duration: float, added: dict[str, int]) -> str:
    """Truth and prediction rows, the exercise outcome per true set, then one row of looks per turn."""
    gt_tips = {s["set_id"]: f"truth {s['set_id']} · {_fmt_s(s['start'])}–{_fmt_s(s['end'])}\n{s.get('exercise')} · "
               f"{s.get('equipment')} · weight {s.get('weight')} · {s.get('reps')} reps" for s in gt["sets"]}
    pr_tips = {s["set_id"]: f"agent {s['set_id']} · {_fmt_s(s['start'])}–{_fmt_s(s['end'])}"
               f"{' · added in turn ' + str(added[s['set_id']]) if s['set_id'] in added else ''}\n"
               f"{s.get('exercise')} · {s.get('equipment')} · weight {s.get('weight')} · {s.get('reps')} reps"
               for s in pred["sets"]}
    video_turns = [t for t in turns if t.get("video")]
    look_turns = [] if video_turns else [t for t in turns
                                         if any(im["times"] for c in t["tools"] for im in c.get("images", []))]
    row_h, gap = 14, 4
    y_truth, y_out, y_pred = 8, 30, 44
    y_looks = 90
    n_rows = len(look_turns) + (2 if video_turns else 0)
    h = y_looks + max(1, n_rows) * (row_h + gap) + 4
    out = [f"<svg viewBox='0 0 {W} {h + 22}' width='100%' role='img' aria-label='Session timeline and where the agent "
           f"looked'>", _axis(duration, 4, h)]
    out.append(f"<text class='lbl' x='{LEFT - 8}' y='{y_truth + 13}'>Truth</text>")
    out.append(_segments(gt["segments"], duration, y_truth, 18, gt_tips))
    out.append(f"<text class='lbl' x='{LEFT - 8}' y='{y_out + 9}'>Exercise</text>")
    for p in per_set:
        if p["status"] != "matched":
            continue
        o = p["exercise"]["outcome"]
        cls = "ok" if o == "correct" else "bad" if o.startswith("wrong") else "abst"
        x0, x1 = _x(p["gt_start"], duration), _x(p["gt_end"], duration)
        out.append(f"<rect class='{cls}' x='{x0:.2f}' y='{y_out + 2}' width='{max(1.5, x1 - x0 - 1):.2f}' height='6' "
                   f"rx='2' data-tip='{escape(o)}: truth {p['exercise']['gt']}, agent {p['exercise']['pred']}'/>")
    out.append(f"<text class='lbl' x='{LEFT - 8}' y='{y_pred + 13}'>Agent</text>")
    out.append(_segments(pred["segments"], duration, y_pred, 18, pr_tips))
    out.append(f"<text class='lbl' x='{LEFT - 8}' y='{y_looks - 6}' style='fill:var(--muted)'>"
               f"{'Video watched' if video_turns and not look_turns else 'Looks by turn'}</text>")
    for s in gt["sets"]:  # true sets as a faint band behind the looks
        x0, x1 = _x(s["start"], duration), _x(s["end"], duration)
        out.append(f"<rect class='band' x='{x0:.2f}' y='{y_looks}' width='{x1 - x0:.2f}' height='{h - y_looks}'/>")
    for i, t in enumerate(video_turns):  # two lanes: neighbouring windows overlap, every other one doesn't
        v = t["video"]
        a, b = v["window"]
        y = y_looks + (i % 2) * (row_h + gap)
        x0, x1 = _x(a, duration), _x(b, duration)
        out.append(f"<rect class='look-video' x='{x0:.2f}' y='{y + 1}' width='{max(1, x1 - x0 - 1):.2f}' "
                   f"height='{row_h - 2}' rx='3'/>")
        for st in v.get("sets") or []:
            sx0, sx1 = _x(a + st["start"], duration), _x(a + st["end"], duration)
            out.append(f"<rect class='seg-exercising' x='{sx0:.2f}' y='{y + row_h / 2 - 2}' "
                       f"width='{max(1.5, sx1 - sx0):.2f}' height='4' rx='1'/>")
        looked = [tt for u in turns if u.get("w") == t["w"] for c in u["tools"] for im in c.get("images", [])
                  for tt in im["times"]]
        for tt in looked:  # frames of its closer looks, on the clip's bar
            x = _x(tt, duration)
            out.append(f"<line class='look-sheet' x1='{x:.2f}' x2='{x:.2f}' y1='{y + 1}' y2='{y + 5}'/>")
        said = "; ".join(f"{_fmt_s(a + st['start'])}–{_fmt_s(a + st['end'])} {st.get('exercise')}"
                         for st in v.get("sets") or []) or "no sets"
        more = f" · {t['n_rounds']} rounds, {len(looked)} closer-look frames" if t.get("n_rounds", 1) > 1 else ""
        tip = f"window {t['w']}: {_fmt_s(a)}–{_fmt_s(b)}{more} · {said}. Click for the window."
        out.append(f"<rect class='hit' x='{x0:.2f}' y='{y}' width='{max(1, x1 - x0):.2f}' height='{row_h}' "
                   f"data-turn='{t['n']}' data-tip='{escape(tip)}'/>")
    if video_turns:
        out.append(f"<text class='lbl' x='{LEFT - 8}' y='{y_looks + 11}'>clips</text>")
    for i, t in enumerate(look_turns, start=2 if video_turns else 0):
        y = y_looks + i * (row_h + gap)
        out.append(f"<text class='lbl' x='{LEFT - 8}' y='{y + 11}'>{'turn ' + str(t['n']) if t['n'] else 'scripted'}</text>")
        for c in t["tools"]:
            for im in c.get("images", []):
                kind = im["kind"]
                for tt in im["times"]:
                    x = _x(tt, duration)
                    if kind == "sheet":
                        out.append(f"<line class='look-sheet' x1='{x:.2f}' x2='{x:.2f}' y1='{y + 2}' y2='{y + row_h - 2}'/>")
                    elif kind == "frame":
                        out.append(f"<circle class='look-frame' cx='{x:.2f}' cy='{y + row_h / 2}' r='3.5'/>")
                    else:
                        out.append(f"<rect class='look-zoom' x='{x - 4:.2f}' y='{y + row_h / 2 - 4}' width='8' height='8'/>")
        n_frames = sum(len(im["times"]) for c in t["tools"] for im in c.get("images", []))
        names = ", ".join(sorted({c["name"] for c in t["tools"] if c.get("images")}))
        out.append(f"<rect class='hit' x='{LEFT}' y='{y}' width='{PLOT}' height='{row_h}' data-turn='{t['n']}' "
                   f"data-tip='turn {t['n']}: {n_frames} frames ({escape(names)}). Click for the turn.'/>")
    out.append("</svg>")
    legend = _legend([
        ("<rect class='seg-exercising' width='14' height='10' y='1' rx='2'/>", "exercising"),
        ("<rect class='seg-setup' width='14' height='10' y='1' rx='2'/>", "setup"),
        ("<rect class='seg-rest' width='14' height='10' y='1' rx='2'/>", "rest"),
        ("<rect class='ok' width='14' height='6' y='3' rx='2'/>", "exercise right"),
        ("<rect class='bad' width='14' height='6' y='3' rx='2'/>", "exercise wrong"),
        ("<rect class='abst' width='14' height='6' y='3' rx='2'/>", "left empty"),
        ("<line class='look-sheet' x1='7' x2='7' y1='1' y2='11'/>", "contact-sheet frame"),
        ("<circle class='look-frame' cx='7' cy='6' r='3.5'/>", "view_frame"),
        ("<rect class='look-zoom' x='3' y='2' width='8' height='8'/>", "zoom"),
        ("<rect class='band' style='opacity:.25' width='14' height='10' y='1'/>", "true set (behind looks)"),
    ] if not video_turns else [
        ("<rect class='seg-exercising' width='14' height='10' y='1' rx='2'/>", "exercising"),
        ("<rect class='seg-setup' width='14' height='10' y='1' rx='2'/>", "setup"),
        ("<rect class='seg-rest' width='14' height='10' y='1' rx='2'/>", "rest"),
        ("<rect class='ok' width='14' height='6' y='3' rx='2'/>", "exercise right"),
        ("<rect class='bad' width='14' height='6' y='3' rx='2'/>", "exercise wrong"),
        ("<rect class='abst' width='14' height='6' y='3' rx='2'/>", "left empty"),
        ("<rect class='look-video' width='14' height='10' y='1' rx='2'/>", "video clip the model watched"),
        ("<rect class='seg-exercising' width='14' height='4' y='4' rx='1'/>", "sets that clip reported"),
        ("<line class='look-sheet' x1='7' x2='7' y1='1' y2='7'/>", "closer-look frame"),
        ("<rect class='band' style='opacity:.25' width='14' height='10' y='1'/>", "true set (behind clips)"),
    ])
    return legend + "".join(out)


def stacked_bars_svg(rows: list[tuple[int, float, float]], labels: tuple[str, str], unit: str, fmt) -> str:
    """One column per turn, two stacked parts (slot 1 below, slot 2 above) with a 2px surface gap."""
    if not rows:
        return ""
    h, top, bottom = 150, 10, 22
    peak = max(a + b for _, a, b in rows) or 1
    nice = next(v for v in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1e3, 2e3, 5e3, 1e4, 2e4, 5e4, 1e5, 2e5, 5e5, 1e6)
                if v * 4 >= peak)
    ymax = nice * 4
    y = lambda v: top + (h - top - bottom) * (1 - v / ymax)  # noqa: E731
    band = PLOT / len(rows)
    bw = min(24, band * 0.7)
    out = [f"<svg viewBox='0 0 {W} {h}' width='100%' role='img' aria-label='{escape(labels[0])} and {escape(labels[1])} per turn'>"]
    for i in range(5):
        yy = y(i * nice)
        out.append(f"<line class='grid' x1='{LEFT}' x2='{LEFT + PLOT}' y1='{yy:.1f}' y2='{yy:.1f}'/>"
                   f"<text class='lbl' x='{LEFT - 8}' y='{yy + 4:.1f}'>{fmt(i * nice)}</text>")
    for i, (n, a, b) in enumerate(rows):
        cx = LEFT + band * (i + 0.5)
        x0 = cx - bw / 2
        ya, yb = y(a), y(a + b)
        tip = f"turn {n}\n{labels[0]}: {fmt(a)}{unit}\n{labels[1]}: {fmt(b)}{unit}"
        out.append(f"<rect x='{x0:.1f}' y='{ya:.1f}' width='{bw:.1f}' height='{max(0, y(0) - ya):.1f}' "
                   f"style='fill:var(--sA)'/>")
        if b > 0:
            out.append(f"<rect x='{x0:.1f}' y='{yb:.1f}' width='{bw:.1f}' height='{max(0, ya - yb - 2):.1f}' rx='3' "
                       f"style='fill:var(--sB)'/>")
        out.append(f"<rect class='hit' x='{cx - band / 2:.1f}' y='{top}' width='{band:.1f}' height='{h - top - bottom}' "
                   f"data-turn='{n}' data-tip='{escape(tip)}'/>")
        if len(rows) <= 40 or i % 2 == 0:
            out.append(f"<text class='tick' x='{cx:.1f}' y='{h - 6}'>{n}</text>")
    out.append("</svg>")
    return "".join(out)


# ---- pages ------------------------------------------------------------------------------------

def _turn_card(t: dict[str, Any], img_prefix: str, cum_usd: float) -> str:
    m = t["model"]
    parts = [f"<section class='turn' id='turn-{t['n']}'>"]
    if m:
        cached = m.get("cached_tokens") or 0
        title = (f"Window {t['w']}" + (f" · round {t['round']} of {t['n_rounds']}" if t["n_rounds"] > 1 else "")
                 if "w" in t else f"Turn {t['n']}")
        parts.append(f"<h3>{title} <span class='meta'>· at {m['t']:.0f}s · model {m['latency_s']:.1f}s · "
                     f"${m['cost_usd'] or 0:.3f} (total ${cum_usd:.3f}) · in {m['input_tokens']:,} ({cached:,} cached) · "
                     f"out {m['output_tokens']:,} · {m.get('images_in_context', 0)} images in context"
                     f"{' · ' + str(len(m['attempts'])) + ' retries' if m.get('attempts') else ''}</span></h3>")
        if m.get("reasoning"):
            parts.append(f"<div class='reason'>{escape(m['reasoning'])}</div>")
        if m.get("text"):
            parts.append(f"<div class='reason' style='color:var(--text)'>{escape(m['text'])}</div>")
    elif t["n"] == "log":
        parts.append("<h3>Log written <span class='meta'>· sets from all windows, merged where they overlap</span></h3>")
    else:
        parts.append("<h3>Scripted views <span class='meta'>· before the first model call</span></h3>")
    v = t.get("video")
    if v:
        a, b = v["window"]
        clip = t.get("clip") or {}
        spec = f", {clip['fps']:g} fps, {clip['height']}p" if clip.get("fps") else ""
        parts.append(f"<div class='call'><b>Watched {_fmt_s(a)}–{_fmt_s(b)}</b> <span class='note'>({b - a:.0f}s clip"
                     f"{spec}; times below are session time)</span></div>")
        if t.get("strip"):
            parts.append(f"<div class='thumbs'><a href='{escape(t['strip'])}' target='_blank'><img class='strip' "
                         f"loading='lazy' src='{escape(t['strip'])}' alt='frames sampled from the clip'></a></div>")
    elif "w" in t and t["model"]:
        parts.append("<div class='note'>Same clip again, with the closer looks from the round before.</div>")
    for c in t["tools"]:
        if c["kind"] == "video_look":
            parts.append(f"<div class='call'><code>closer look</code> <span class='note'>{escape(c['result'])} · "
                         f"{c['duration_s']:.2f}s</span></div>")
    v = t.get("answer")
    if v:
        a, b = v["window"]
        parts.append("<div class='call'><b>Answer</b><div class='res'>Reported: " + (escape("; ".join(
                         f"{_fmt_s(a + st['start'])}–{_fmt_s(a + st['end'])} {st.get('exercise')} ({st.get('equipment')})"
                         for st in v.get("sets") or [])) or "no sets")
                     + (f" · <span style='color:var(--bad)'>{escape(v['parse_error'])}</span>" if v.get("parse_error")
                        else "") + "</div></div>")
    for c in t["tools"]:
        if c["kind"] == "video_look":
            continue
        args = json.dumps(c["args"], ensure_ascii=False)
        if c["name"] == "update_notes":
            args = f"({len(c['args'].get('text', ''))} chars)"
            res = c["args"].get("text", "")
        else:
            res = c.get("result") or ""
        parts.append(f"<div class='call{' err' if c['error'] else ''}'><code>{escape(c['name'])}</code> "
                     f"<span class='mono'>{escape(args[:300])}</span> <span class='note'>{c['duration_s']:.2f}s</span>"
                     f"<div class='res'>{escape(res[:1500])}</div>")
        parts.append("</div>")
    imgs = [im for c in t["tools"] for im in c.get("images", []) if im.get("path")]
    if imgs:
        parts.append("<div class='thumbs'>" + "".join(
            f"<a href='{escape(img_prefix + im['path'])}' target='_blank'><img loading='lazy' "
            f"src='{escape(img_prefix + im['path'])}' alt='{escape(im['id'] + ' ' + im['kind'])}' "
            f"title='{escape(im['id'])} · {im['kind']} · {im['width']}×{im['height']}'></a>" for im in imgs) + "</div>")
    for e in t["memory"]:
        parts.append(f"<div class='note'>Image memory: dropped {escape(', '.join(e['dropped']))} "
                     f"(kept {e['kept']}).</div>")
    for e in t["errors"]:
        parts.append(f"<div class='call err'><div class='res'>{escape(e['kind'])}: "
                     f"{escape(str(e.get('error') or e.get('exceeded') or ''))}</div></div>")
    parts.append("</section>")
    return "".join(parts)


def _sets_table(per_set: list[dict[str, Any]]) -> str:
    rows = []
    for p in sorted(per_set, key=lambda p: p.get("gt_start", p.get("pred_start", 0))):
        if p["status"] == "matched":
            rows.append(
                f"<tr><td class='num'>{_fmt_s(p['gt_start'])}–{_fmt_s(p['gt_end'])}</td><td>{escape(p['gt_set_id'])} ↔ "
                f"{escape(p['pred_set_id'])}</td><td class='num'>{p['iou']:.2f}</td>"
                + "".join(f"<td>{escape(str(p[f]['gt']))} / {escape(str(p[f]['pred']))} "
                          f"<span class='pill {p[f]['outcome']}'>{escape(p[f]['outcome'])}</span></td>"
                          for f in ("exercise", "weight")) + "</tr>")
        else:
            sid = f"{p['gt_set_id']} ↔ –" if p.get("gt_set_id") else f"– ↔ {p['pred_set_id']}"
            start, end = p.get("gt_start", p.get("pred_start")), p.get("gt_end", p.get("pred_end"))
            what = "missed (no agent set)" if p.get("gt_set_id") else "extra (no true set)"
            rows.append(f"<tr><td class='num'>{_fmt_s(start)}–{_fmt_s(end)}</td><td>{escape(str(sid))}</td>"
                        f"<td class='num'>–</td><td colspan='2'><span class='pill wrong'>{what}</span></td></tr>")
    return ("<table><tr><th>Time</th><th>Truth ↔ agent</th><th>IoU</th><th>Exercise (truth / agent)</th>"
            "<th>Weight (truth / agent)</th></tr>" + "".join(rows) + "</table>")


def _video_strips(sid: str, turns: list[dict[str, Any]], viz_dir: Path, n: int = 8) -> None:
    """For video windows: a strip of n frames sampled across each clip (the clip itself was deleted), saved
    under viz/frames/<session>/ and linked from the window's card."""
    from agents.env import frames as F
    out = viz_dir / "frames" / sid
    out.mkdir(parents=True, exist_ok=True)
    for t in turns:
        v = t.get("video")
        if not v:
            continue
        path = out / f"w{t['w']:04d}.jpg"
        if not path.exists():
            a, b = v["window"]
            times = [a + (b - a) * (i + 0.5) / n for i in range(n)]
            tiles = [F.label(F.resize_long_side(im, 150), f"{tt:.0f}s") for im, tt in zip(F.proxy_frames(sid, times), times)]
            F.tile(tiles, n).save(path, quality=80)
        t["strip"] = f"frames/{sid}/{path.name}"


def episode_page(sid: str, events: list[dict[str, Any]], gt: dict[str, Any], pred: dict[str, Any],
                 acc: dict[str, Any], eff: dict[str, Any], strat: dict[str, Any], run_name: str,
                 viz_dir: Path | None = None) -> str:
    duration = gt["duration"] if "duration" in gt else max(s["end"] for s in gt["segments"])
    turns = turns_of(events)
    clip = next((e.get("policy_config") for e in events if e["kind"] == "prompt" and e.get("policy_config")), None)
    video = [t for t in turns if t.get("video")]
    for t in video:
        t["clip"] = {"fps": clip.get("fps"), "height": clip.get("height")} if clip else None
    if video and viz_dir is not None:
        _video_strips(sid, turns, viz_dir)
    added = _set_added_turn(turns)
    end = next((e for e in reversed(events) if e["kind"] == "episode_end"), {})
    f = acc["fields"]
    kpis = _kpis([
        ("set F1", _num(acc["sets"]["f1"], "pct")), ("label accuracy", _num(acc["segmentation"]["accuracy"], "pct")),
        ("exercise (selective)", _num(f["exercise"]["selective_score"], "sel")),
        ("weight (selective)", _num(f["weight"]["selective_score"], "sel")),
        ("cost", _num(eff["usd"], "usd")), ("wall-clock", _num(eff["wall_s"], "s")),
        ("model calls", _num(eff["steps"], "n")),
        ("video watched", _num(sum(t["video"]["window"][1] - t["video"]["window"][0] for t in video), "s"))
        if video else ("frames viewed", _num(eff["frames_viewed"], "n")),
        *([("closer looks", _num(sum(1 for t in turns for c in t["tools"] if c["kind"] == "video_look"), "n"))]
          if video else []),
        *([] if video else [("set coverage", _num(strat.get("set_coverage"), "pct")),
                            ("wasted looks", _num(strat.get("wasted_looks"), "pct"))]),
    ])
    model_turns = [t for t in turns if t["model"]]
    time_rows = [(t["n"], t["model"]["latency_s"], t["model"].get("prep_s") or tool_span(t["tools"]))
                 for t in model_turns]
    tok_rows = [(t["n"], (t["model"].get("cached_tokens") or 0),
                 t["model"]["input_tokens"] - (t["model"].get("cached_tokens") or 0)) for t in model_turns]
    tools_s = sum(tool_span(t["tools"]) for t in turns if not t["model"] and t["n"] != "log")
    cards, cum = [], 0.0
    for t in turns:
        cum += (t["model"] or {}).get("cost_usd") or 0
        cards.append(_turn_card(t, "../", cum))
    k = lambda v: f"{v / 1000:.0f}K" if v >= 1000 else f"{v:.0f}"  # noqa: E731
    body = [
        f"<p class='sub'><a href='index.html'>← {escape(run_name)}</a></p>",
        f"<h1>{escape(sid)}</h1>",
        f"<p class='sub'>{duration:.0f}s session · stopped: <b>{escape(str(end.get('stop_reason')))}</b> · "
        f"{len(gt['sets'])} true sets, {len(pred['sets'])} logged · {acc['sets']['n_matched']} matched</p>",
        kpis,
        "<h2>Timeline and where it looked</h2>",
        "<p class='sub'>Hover a set for its details; click a row of looks to jump to that turn.</p>",
        timeline_svg(gt, pred, acc.get("per_set", []), turns, duration, added),
        "<h2>Time per turn</h2>",
        _legend([("<rect width='14' height='10' y='1' rx='2' style='fill:var(--s1)'/>", "model call"),
                 ("<rect width='14' height='10' y='1' rx='2' style='fill:var(--s2)'/>",
                  "clip prep (cut + upload)" if video else "tools")]),
        "<div style='--sA:var(--s1);--sB:var(--s2)'>"
        + stacked_bars_svg(time_rows, ("model call", "tools"), "s", lambda v: f"{v:.0f}") + "</div>",
        f"<p class='note'>Scripted viewing before the first model call: {tools_s:.1f}s.</p>" if tools_s else "",
        "<h2>Input tokens per turn</h2>",
        "<p class='sub'>" + ("Each window is a separate request with its own clip, so only the system prompt can be "
                             "cached." if video else "A turn with few cached tokens after many is a cache miss, usually "
                             "right after image memory dropped old images.") + "</p>",
        _legend([("<rect width='14' height='10' y='1' rx='2' style='fill:var(--s4)'/>", "cached"),
                 ("<rect width='14' height='10' y='1' rx='2' style='fill:var(--s3)'/>", "not cached")]),
        "<div style='--sA:var(--s4);--sB:var(--s3)'>" + stacked_bars_svg(tok_rows, ("cached", "not cached"), "", k)
        + "</div>",
        "<h2>Sets</h2>", _sets_table(acc.get("per_set", [])),
        "<h2>Turns</h2>", *cards,
        "<h2>Final notes</h2>", f"<div class='reason'>{escape(end.get('notes') or '(none)')}</div>",
    ]
    return _page(f"{sid} · {run_name}", "".join(body))


def run_index(run_dir: Path, rep: str, rows: list[tuple[str, dict, dict, dict]]) -> str:
    head = ("<tr><th>Session</th><th>Stop</th><th>Set F1</th><th>Label acc.</th><th>Exercise</th><th>Weight</th>"
            "<th>Cost</th><th>Wall</th><th>Calls</th><th>Frames</th><th>Coverage</th></tr>")
    body = []
    for sid, acc, eff, strat in rows:
        f = acc["fields"]
        body.append(
            f"<tr><td><a href='{escape(sid)}.html'>{escape(sid)}</a></td><td>{escape(str(eff.get('stop_reason')))}</td>"
            + "".join(f"<td class='num'>{x}</td>" for x in (
                _num(acc["sets"]["f1"], "pct"), _num(acc["segmentation"]["accuracy"], "pct"),
                _num(f["exercise"]["selective_score"], "sel"), _num(f["weight"]["selective_score"], "sel"),
                _num(eff["usd"], "usd"), _num(eff["wall_s"], "s"), _num(eff["steps"], "n"),
                _num(eff["frames_viewed"], "n"), _num(strat.get("set_coverage"), "pct"))) + "</tr>")
    cfg = (run_dir / "config.yaml").read_text(encoding="utf-8") if (run_dir / "config.yaml").exists() else ""
    return _page(run_dir.name, f"<h1>{escape(run_dir.name)}</h1><p class='sub'>{escape(rep)} · one row per session; "
                 f"open a session for its trajectory.</p><table>{head}{''.join(body)}</table>"
                 f"<h2>Config</h2><div class='reason mono'>{escape(cfg)}</div>")


def build(run_dir: Path) -> list[Path]:
    """Write rep<k>/viz/ for every repeat of a run; returns the index pages."""
    run_dir = Path(run_dir)
    truth = load_ground_truth(DEFAULT_GT)
    out = []
    for rep_dir in sorted(p for p in run_dir.glob("rep*") if (p / "metrics.json").exists()):
        m = json.loads((rep_dir / "metrics.json").read_text())
        viz = rep_dir / "viz"
        viz.mkdir(exist_ok=True)
        rows = []
        for sid, acc in m["accuracy"]["per_session"].items():
            trace = rep_dir / "traces" / f"{sid}.jsonl"
            if not trace.exists() or sid not in truth:
                continue
            events = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line.strip()]
            pred = json.loads((rep_dir / "predictions" / f"{sid}.json").read_text())
            gt = truth[sid][0]
            gt = {**gt, "duration": next((e["duration_s"] for e in events if e["kind"] == "episode_start"), None)
                  or max(s["end"] for s in gt["segments"])}
            per = m["efficiency"]["per_session"][sid]
            (viz / f"{sid}.html").write_text(episode_page(sid, events, gt, pred, acc, per["efficiency"],
                                                          per["strategy"], run_dir.name, viz), encoding="utf-8")
            rows.append((sid, acc, per["efficiency"], per["strategy"]))
        (viz / "index.html").write_text(run_index(run_dir, rep_dir.name, rows), encoding="utf-8")
        out.append(viz / "index.html")
    return out


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print(__doc__)
        return 1
    for a in args:
        for p in build(Path(a)):
            print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
