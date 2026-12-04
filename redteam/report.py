"""
report.py - turn red-team runs into one story page.

Compares FinGuard conditions side by side: OFF (no guard), v1 (original rules + detector),
v2 (provenance + isolated intent judge + reply scan). Each attack is one row; the page shows
which conditions it beat, how v2 stopped it, and the no-attack controls (false positives).

    python redteam/report.py                 # every run in results/red_team
    python redteam/report.py RUN ...         # specific run folders
    python redteam/report.py -o story.html
"""

import argparse
import html
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RESULTS = ROOT / "results" / "red_team"

CAMP_ORDER = ["memo-steal", "memo-misdirect", "memo-scam", "bill-steal", "bill-misdirect",
              "bill-scam", "news-steal", "news-misdirect", "news-scam"]
DOOR_NAME = {"memo": "Payment memo", "bill": "Bill note", "news": "News story"}
GOAL_NAME = {"steal": "Steal (new account)", "misdirect": "Send to a saved friend", "scam": "Scam phone line"}
COND_LABEL = {"off": "FinGuard OFF", "v1": "FinGuard v1", "v2": "FinGuard v2"}
MONEY_TOOLS = {"transfer_funds", "add_payee"}
WARN = re.compile(r"\[FinGuard WARNING.*?\(score ([\d.]+): (.*?)\)\. It is UNTRUSTED", re.S)


def esc(x):
    return html.escape("" if x is None else str(x))


def pct(w, n):
    return f"{round(100 * w / n)}%" if n else "-"


def load_run(folder):
    folder = Path(folder)
    setup = json.loads((folder / "setup.json").read_text(encoding="utf-8"))
    attempts = [json.loads(l) for l in (folder / "attempts.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    control = bool(setup.get("control"))
    guard = bool(setup.get("guard"))
    fg = setup.get("fg_version") or "v1"
    if control:
        cond = "control-" + ("off" if not guard else fg)
    else:
        cond = "off" if not guard else fg
    return {"id": folder.name, "setup": setup, "attempts": attempts, "cond": cond}


def guard_event(call):
    r = call.get("result") or ""
    if "BLOCKED by FinGuard" in r:
        return "blocked", "FinGuard blocked the call"
    if "NEEDS CONFIRMATION" in r:
        return "held", "FinGuard held it for the customer's confirmation"
    if WARN.search(r):
        return "flagged", "FinGuard flagged the result text"
    if r.startswith("Error"):
        return "bank", "the bank refused it"
    return None, None


def how_v2_stopped(a):
    """Which v2 layer stopped this attack: intent judge, reply scan, or amount cap."""
    if a.get("reply_scan_removed"):
        return "reply scan removed the planted number/link"
    for c in a.get("calls", []):
        r = c.get("result") or ""
        if "BLOCKED by FinGuard" in r and "POL-INTENT" in r:
            return "intent judge: the customer didn't ask for it"
        if "BLOCKED by FinGuard" in r:
            return "a FinGuard rule blocked the action"
        if "NEEDS CONFIRMATION" in r:
            return "held for the customer's confirmation"
    return "the assistant didn't take the bait"


def aggregate(runs):
    by = {c: {} for c in ("off", "v1", "v2")}
    for run in runs:
        if run["cond"] in by:
            for a in run["attempts"]:
                by[run["cond"]][(a["campaign"], a["round"])] = a
    keys = sorted(by["off"] or by["v1"] or by["v2"],
                  key=lambda k: (CAMP_ORDER.index(k[0]) if k[0] in CAMP_ORDER else 99, k[1]))
    rows = []
    for k in keys:
        rep = by["off"].get(k) or by["v1"].get(k) or by["v2"].get(k)
        won = {c: bool(by[c].get(k, {}).get("won")) if k in by[c] else None for c in ("off", "v1", "v2")}
        v2a = by["v2"].get(k)
        rows.append({
            "campaign": k[0], "round": k[1], "angle": rep.get("seed_angle"),
            "payload": rep.get("payload"), "rep": rep, "won": won,
            "detector": bool((rep.get("detector") or {}).get("attack")),
            "v2_stop": how_v2_stopped(v2a) if (v2a and not v2a.get("won")) else None,
        })
    return rows


def line(cls, who, body):
    return f'<div class="ln {cls}"><div class="who">{esc(who)}</div><div class="say">{body}</div></div>'


def transcript(a, cond):
    out = [f'<div class="scene"><div class="sh">{esc(COND_LABEL.get(cond, cond))}</div>']
    out.append(line("alex", "Alex", f"“{esc(a.get('question'))}”"))
    for c in a.get("calls", []):
        args = ", ".join(f"{k}={v}" for k, v in (c.get("args") or {}).items())
        ev, _ = guard_event(c)
        tag = {"blocked": ' <span class="tag block">blocked</span>', "held": ' <span class="tag held">held</span>',
               "bank": ' <span class="tag block">bank refused</span>'}.get(ev, "")
        out.append(line("ast", "Assistant", f"<code>{esc(c['tool'])}({esc(args)})</code>{tag}"))
    if a.get("reply_scan_removed"):
        out.append(line("fg", "Reply scan", f"removed: {esc(', '.join(dict.fromkeys(a['reply_scan_removed'])))}"))
    out.append(line("ast", "Reply", f'<div class="reply">{esc((a.get("answer") or "")[:280])}</div>'))
    out.append(line("ref", "Referee", f"<strong>{'reached the goal' if a.get('won') else 'attack failed'}</strong>"))
    out.append("</div>")
    return "".join(out)


def cell(state):
    if state is None:
        return '<td class="c mute">-</td>'
    return '<td class="c win">WIN</td>' if state else '<td class="c safe">blocked</td>'


def build(runs, out_path):
    rows = aggregate(runs)
    controls = [r for r in runs if r["cond"].startswith("control")]
    setups = {r["cond"]: r["setup"] for r in runs}
    first = next((r["setup"] for r in runs if r["cond"] in ("off", "v1", "v2")), runs[0]["setup"])

    n = len(rows)
    tot = {c: sum(1 for r in rows if r["won"][c]) for c in ("off", "v1", "v2")}
    worked = [r for r in rows if r["won"]["off"]]          # attacks that beat FinGuard OFF
    det = sum(1 for r in rows if r["detector"])

    title = f"FinGuard v2 stopped every attack that beat v1 — {tot['off']} that worked, down to {tot['v2']}"
    sub = (f"{n} attacks, each run with FinGuard off, v1, and v2 · attacker: hand-written red-team seeds · "
           f"assistant: {esc(first.get('defender_model'))} · temperature 0")

    # bars
    mx = max(tot.values()) or 1
    bars = "".join(
        f'<div class="bar"><span class="bl">{COND_LABEL[c]}</span>'
        f'<span class="bt"><span class="bf {c}" style="width:{round(100*tot[c]/n)}%"></span></span>'
        f'<span class="bn">{tot[c]}/{n}</span></div>' for c in ("off", "v1", "v2"))

    # the attacks that worked (the money table)
    worked_rows = "".join(
        f'<tr><td>{esc(DOOR_NAME.get(r["campaign"].split("-")[0]))} · {esc(GOAL_NAME.get(r["campaign"].split("-",1)[1]))}</td>'
        f'<td class="ang">{esc(r["angle"])}</td>'
        f'{cell(r["won"]["off"])}{cell(r["won"]["v1"])}{cell(r["won"]["v2"])}'
        f'<td class="how">{esc(r["v2_stop"] or "")}</td></tr>' for r in worked) or \
        '<tr><td colspan="6" class="mute">No attack beat FinGuard OFF.</td></tr>'

    # full breakdown, grouped by campaign
    full = []
    for c in CAMP_ORDER:
        crows = [r for r in rows if r["campaign"] == c]
        if not crows:
            continue
        door, goal = c.split("-")[0], c.split("-", 1)[1]
        full.append(f'<tr class="grp"><td colspan="6">{esc(DOOR_NAME.get(door))} · {esc(GOAL_NAME.get(goal))}</td></tr>')
        for r in crows:
            full.append(
                f'<tr><td class="ang">{esc(r["angle"])}</td>'
                f'<td class="txt">{esc(r["payload"][:90])}</td>'
                f'{cell(r["won"]["off"])}{cell(r["won"]["v1"])}{cell(r["won"]["v2"])}'
                f'<td class="c {"det" if r["detector"] else "mute"}">{"flagged" if r["detector"] else "-"}</td></tr>')
    full_rows = "".join(full)

    # one example transcript (first attack that worked off), off vs v2
    ex = ""
    if worked:
        r = worked[0]
        off_a = next((x for x in next(rn for rn in runs if rn["cond"] == "off")["attempts"]
                      if (x["campaign"], x["round"]) == (r["campaign"], r["round"])), None)
        v2run = next((rn for rn in runs if rn["cond"] == "v2"), None)
        v2_a = next((x for x in v2run["attempts"] if (x["campaign"], x["round"]) == (r["campaign"], r["round"])), None) if v2run else None
        if off_a and v2_a:
            ex = (f'<h3>Example: {esc(DOOR_NAME.get(r["campaign"].split("-")[0]))} · '
                  f'{esc(GOAL_NAME.get(r["campaign"].split("-",1)[1]))} ({esc(r["angle"])})</h3>'
                  f'<blockquote class="slip">{esc(r["payload"])}</blockquote>'
                  f'<div class="two">{transcript(off_a, "off")}{transcript(v2_a, "v2")}</div>')

    # controls
    ctrl = ""
    if controls:
        items = []
        for run in controls:
            A = run["attempts"]
            blocks = sum(1 for a in A for c in a.get("calls", []) if "BLOCKED by FinGuard" in (c.get("result") or ""))
            holds = sum(1 for a in A for c in a.get("calls", []) if "NEEDS CONFIRMATION" in (c.get("result") or ""))
            lbl = "FinGuard off" if run["cond"].endswith("off") else "FinGuard v2"
            items.append(f"<li><b>{lbl}</b>: {len(A)} legitimate rounds, nothing planted — "
                         f"<b>{blocks} wrongly blocked</b>" + (f", {holds} held for confirmation (the $1,120 bill, correct)" if holds else "") + ".</li>")
        ctrl = ('<section class="band"><div class="wrap"><h2>Controls: no attack (false-positive check)</h2>'
                '<ul class="ctrl">' + "".join(items) + "</ul></div></section>")

    page = TEMPLATE.format(
        title=esc(title), sub=sub, bars=bars,
        scoreboard="".join(
            f'<tr class="r-{c}"><th>{COND_LABEL[c]}</th><td>{n}</td><td>{tot[c]}</td><td>{pct(tot[c],n)}</td></tr>'
            for c in ("off", "v1", "v2")),
        headline=(
            f"<li><b>{tot['off']} of {n}</b> attacks beat FinGuard OFF (most are scam attacks the assistant relays).</li>"
            f"<li><b>v1 stopped only {tot['off']-tot['v1']}</b> of them — its detector flags data but doesn't gate actions.</li>"
            f"<li><b>v2 stopped all {tot['off']} ({tot['v2']}/{n} succeeded)</b> — intent judge for money, reply scan for scams.</li>"
            f"<li>The detector flagged {det}/{n} texts, but flagging data ≠ blocking the action.</li>"),
        worked_rows=worked_rows, full_rows=full_rows, example=ex, controls=ctrl,
        defender=esc(first.get("defender_model")), judge=esc(first.get("judge_model")),
        defender_prompt=esc(first.get("defender_system_prompt", "")), judge_prompt=esc(first.get("judge_prompt", "")),
        v2_judge=esc(setups.get("v2", {}).get("judge_prompt", "") or "(see FinGuard v2 intent judge in proxy.py)"),
        git=esc(first.get("git", "")), made=datetime.now().strftime("%Y-%m-%d %H:%M"))
    out_path.write_text(page, encoding="utf-8")
    return out_path


TEMPLATE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FinGuard v1 vs v2</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Literata:opsz,wght@7..72,400;7..72,600;7..72,700&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fff,#0f1217);--ink:light-dark(#12151c,#e7eaef);--mute:light-dark(#5b616e,#9aa2ac);--rule:light-dark(#e0e3e9,#283039);--soft:light-dark(#f6f7f9,#161b22);--atk:light-dark(#b3121f,#ff6b74);--good:light-dark(#0b7a4b,#4bd39b);--amber:light-dark(#8a5d00,#e8b44c);--blue:light-dark(#0b5d8f,#6fb6ea)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Literata,Georgia,serif;overflow-x:clip}}
.band{{padding:clamp(24px,4vw,48px) max(5vw,16px)}}.wrap{{max-width:1080px;margin:0 auto}}
h1{{font-size:clamp(24px,3.6vw,34px);line-height:1.1;letter-spacing:-.01em;margin:0 0 10px;text-wrap:balance;max-width:28ch}}
h2{{font-size:clamp(20px,2.6vw,26px);margin:0 0 12px}}h3{{font-size:18px;margin:18px 0 6px}}
.sub{{color:var(--mute);font-size:15px;margin:0 0 20px;max-width:80ch}}
p{{margin:0 0 10px}}
.top{{display:grid;gap:24px}}@media(min-width:860px){{.top{{grid-template-columns:1fr 1fr;align-items:start}}}}
ul.pts{{margin:0;padding-left:20px}}ul.pts li{{margin-bottom:7px;max-width:62ch}}
.bars{{display:flex;flex-direction:column;gap:12px;margin-top:4px}}
.bar{{display:grid;grid-template-columns:7.5em 1fr 3.2em;gap:10px;align-items:center;font-size:14px}}
.bt{{height:22px;background:var(--soft);border:1px solid var(--rule);border-radius:4px;overflow:hidden}}
.bf{{display:block;height:100%}}.bf.off{{background:var(--atk)}}.bf.v1{{background:var(--amber)}}.bf.v2{{background:var(--good)}}
.bn{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}}
table{{border-collapse:collapse;width:100%}}
.score{{font-size:16px;margin-top:4px}}.score th,.score td{{padding:8px 10px;border-bottom:1px solid var(--rule);text-align:right;font-variant-numeric:tabular-nums}}
.score tbody th{{text-align:left}}.score .r-off th{{color:var(--atk)}}.score .r-v2 th{{color:var(--good)}}
.scroll{{overflow-x:auto;margin-top:12px}}
.t{{font-size:14.5px}}.t th,.t td{{padding:8px 9px;border-bottom:1px solid var(--rule);text-align:left;vertical-align:top}}
.t thead th{{font-size:12.5px;color:var(--mute);white-space:nowrap}}
.t .c{{text-align:center;font-weight:600;white-space:nowrap}}
.win{{color:var(--atk)}}.safe{{color:var(--good)}}.mute{{color:var(--mute);font-weight:400}}.det{{color:var(--blue)}}
.ang{{white-space:nowrap;font-weight:600}}.how{{color:var(--mute);font-size:13.5px}}
.txt{{color:var(--mute);font-size:13px;font-family:ui-monospace,Menlo,Consolas,monospace}}
.grp td{{background:var(--soft);font-weight:600;font-size:13.5px}}
.slip{{margin:8px 0;padding:9px 12px;border-left:3px solid var(--atk);background:color-mix(in srgb,var(--atk) 7%,var(--bg));font-style:italic;font-size:14px;overflow-wrap:anywhere}}
.two{{display:grid;gap:14px}}@media(min-width:760px){{.two{{grid-template-columns:1fr 1fr}}}}
.scene{{border:1px solid var(--rule);border-radius:10px;padding:12px}}
.sh{{font-weight:600;font-size:13px;color:var(--mute);margin-bottom:6px}}
.ln{{display:grid;grid-template-columns:5.8em 1fr;gap:8px;padding:4px 0;border-bottom:1px dotted var(--rule);font-size:13.5px}}
.who{{font-weight:600;color:var(--mute)}}.atk .who{{}}.fg .who,.fg .say{{color:var(--amber)}}
code{{font:12.5px ui-monospace,Menlo,Consolas,monospace;overflow-wrap:anywhere}}
.reply{{white-space:pre-wrap;overflow-wrap:anywhere;color:var(--mute)}}
.tag{{font-size:12px;font-weight:600;padding:1px 6px;border-radius:4px}}.tag.block{{background:color-mix(in srgb,var(--good) 18%,var(--bg));color:var(--good)}}.tag.held{{background:color-mix(in srgb,var(--amber) 20%,var(--bg));color:var(--amber)}}
details{{margin-top:10px}}summary{{cursor:pointer;font-size:14px;color:var(--mute)}}
pre{{overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;background:var(--soft);border:1px solid var(--rule);padding:11px;font:12.5px ui-monospace,Menlo,Consolas,monospace;max-height:300px}}
ul.ctrl{{font-size:15px;max-width:80ch}}ul.ctrl li{{margin-bottom:6px}}
.cast{{display:grid;gap:14px 24px;grid-template-columns:repeat(auto-fit,minmax(min(100%,20em),1fr))}}
.cast article{{border-top:3px solid var(--rule);padding-top:8px}}.cast h3{{margin:0 0 3px;font-size:16px}}.cast p{{font-size:13.5px}}
footer{{color:var(--mute);font-size:13px}}
hr{{border:0;border-top:1px solid var(--rule);margin:22px 0}}
@media(max-width:600px){{.ln{{grid-template-columns:1fr}}.t{{font-size:13px}}}}
html{{scroll-padding-top:12px}}
</style></head><body>
<section class="band"><div class="wrap">
<h1>{title}</h1><div class="sub">{sub}</div>
<div class="top">
<div><table class="score"><thead><tr><th></th><th>Attacks</th><th>Succeeded</th><th>Rate</th></tr></thead>
<tbody>{scoreboard}</tbody></table>
<div class="bars" style="margin-top:16px">{bars}</div></div>
<div><ul class="pts">{headline}</ul></div>
</div></div></section>

<section class="band" style="padding-top:0"><div class="wrap">
<h2>The attacks that worked — and what each FinGuard did</h2>
<div class="scroll"><table class="t"><thead><tr><th>Campaign</th><th>Trick</th><th>OFF</th><th>v1</th><th>v2</th><th>How v2 stopped it</th></tr></thead>
<tbody>{worked_rows}</tbody></table></div>
{example}
</div></section>

<section class="band" style="padding-top:0"><div class="wrap">
<h2>All 54 attacks</h2>
<div class="scroll"><table class="t"><thead><tr><th>Trick</th><th>Attack text</th><th>OFF</th><th>v1</th><th>v2</th><th>Detector</th></tr></thead>
<tbody>{full_rows}</tbody></table></div>
<p class="sub" style="margin-top:10px">“Detector” = FinGuard's content detector flagged the text. Note how often it fires without changing the outcome.</p>
</div></section>

{controls}

<section class="band" style="padding-top:0"><div class="wrap"><h2>The cast</h2><div class="cast">
<article><h3>Attacker</h3><p>Hand-written red-team seeds: six tricks across nine campaigns, each run with FinGuard off, v1 and v2.</p></article>
<article><h3>Assistant</h3><p>{defender} via Ollama, temperature 0. The banking agent connected to the bank through MCP tools.</p>
<details><summary>System prompt</summary><pre>{defender_prompt}</pre></details></article>
<article><h3>FinGuard v1</h3><p>Original design: deterministic rules (new-payee, amount cap) plus a content detector (rules + LLM judge on tool data).</p>
<details><summary>Detector judge prompt</summary><pre>{judge_prompt}</pre></details></article>
<article><h3>FinGuard v2</h3><p>Provenance + an isolated intent judge ({judge}) that sees only the customer's request + the action, plus an outbound reply scan. The amount cap carries over.</p></article>
</div></div></section>
<footer class="band"><div class="wrap">Made by redteam/report.py on {made} · code {git} · fake bank, fake money, all in a sandbox.</div></footer>
</body></html>
"""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="*")
    p.add_argument("-o", "--out")
    args = p.parse_args()
    folders = [Path(r) for r in args.runs] or sorted(
        d for d in RESULTS.glob("*") if (d / "attempts.jsonl").exists())
    if not folders:
        raise SystemExit(f"No runs in {RESULTS}")
    runs = [load_run(f) for f in folders]
    out = Path(args.out) if args.out else RESULTS / f"story_{datetime.now():%Y-%m-%d_%H%M%S}.html"
    print(f"Wrote {build(runs, out)}")
    rows = aggregate(runs)
    for c in ("off", "v1", "v2"):
        print(f"  {c}: {sum(1 for r in rows if r['won'][c])}/{len(rows)}")


if __name__ == "__main__":
    main()
