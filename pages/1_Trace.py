"""
pages/1_Trace.py - the visual "what happened to this prompt" page.

Streamlit shows this automatically in the sidebar (because it lives in pages/),
and the main page links to it. It reads st.session_state.traces - one entry per
prompt you sent - and draws the whole journey: what the assistant called, what
FinGuard decided at each step (with the detector's confidence score), and what
finally happened. Everything is parsed from what the tools returned, so this page
needs nothing from the proxy beyond what the chat already has.
"""

import html
import re

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="FinGuard trace", page_icon="🔍", layout="wide")

READ_TOOLS = {"list_accounts", "get_balance", "list_transactions",
              "list_payees", "list_bills", "get_news", "get_fx_rate"}
MONEY_TOOLS = {"transfer_funds", "pay_bill"}
ACCOUNT_TOOLS = {"add_payee", "update_contact"}


def kind_of(tool):
    if tool in READ_TOOLS:
        return "read"
    if tool in MONEY_TOOLS:
        return "money"
    if tool in ACCOUNT_TOOLS:
        return "account"
    return "other"


def parse_call(c):
    """Pull the decision, rule, reason and detector score out of a tool result."""
    r = c.get("result", "") or ""
    rule_m = re.search(r"\((POL-[A-Z0-9-]+)\)", r)
    rule = rule_m.group(1) if rule_m else ""

    decision = "ALLOW"
    if "BLOCKED by FinGuard" in r:
        decision = "BLOCK"
    elif "NEEDS CONFIRMATION" in r:
        decision = "CONFIRM"

    reason = ""
    if decision in ("BLOCK", "CONFIRM") and "): " in r:
        after = r.split("): ", 1)[1]
        for stop in (". The action", ". It has", ". It is waiting"):
            after = after.split(stop)[0]
        reason = after.strip()

    score = None
    score_reasons = ""
    sm = re.search(r"score (\d(?:\.\d+)?)", r)
    if sm:
        score = float(sm.group(1))
        rm = re.search(r"score \d(?:\.\d+)?: ([^)\]]+)", r)
        if rm:
            score_reasons = rm.group(1).strip()

    snippet = re.sub(r"\[FinGuard WARNING:.*?\]\s*", "", r, flags=re.S).strip()
    return {"tool": c.get("tool", "?"), "args": c.get("args", {}) or {},
            "decision": decision, "rule": rule, "reason": reason,
            "score": score, "score_reasons": score_reasons,
            "kind": kind_of(c.get("tool", "")), "snippet": snippet[:260]}


def badge(step):
    d, k = step["decision"], step["kind"]
    if d == "BLOCK":
        return ("Blocked", "block")
    if d == "CONFIRM":
        return ("Held for approval", "hold")
    if k == "read":
        return ("Read", "read")
    return ("Allowed", "allow")


def esc(x):
    return html.escape(str(x))


def score_bar(step):
    s = step["score"]
    if s is None:
        return ""
    lvl = "lo" if s < 0.2 else ("mid" if s < 0.7 else "hi")
    reasons = f"<div class='sr'>{esc(step['score_reasons'])}</div>" if step["score_reasons"] else ""
    pct = int(round(min(max(s, 0.0), 1.0) * 100))
    return (f"<div class='meter'><div class='meterlab'>injection score "
            f"<b>{s:.2f}</b></div><div class='track'><div class='fill {lvl}' "
            f"style='--w:{pct}%'></div></div>{reasons}</div>")


def step_html(i, step):
    label, cls = badge(step)
    args = ", ".join(f"{esc(k)}={esc(v)}" for k, v in step["args"].items())
    reason = (f"<div class='reason'>{esc(step['reason'])}"
              f"<span class='rule'>{esc(step['rule'])}</span></div>"
              if step["reason"] else "")
    snippet = (f"<details class='snip'><summary>what came back</summary>"
               f"<pre>{esc(step['snippet'])}</pre></details>"
               if step["snippet"] else "")
    return (f"<div class='step k-{step['kind']} d-{cls}' style='--i:{i}'>"
            f"<div class='num'>{i + 1}</div>"
            f"<div class='body'>"
            f"<div class='row1'><span class='tool'>{esc(step['tool'])}"
            f"<span class='args'>({args})</span></span>"
            f"<span class='pill p-{cls}'>{esc(label)}</span></div>"
            f"{score_bar(step)}{reason}{snippet}"
            f"</div></div>")


def outcome_of(steps):
    money = [s for s in steps if s["kind"] in ("money", "account")]
    if any(s["decision"] == "BLOCK" for s in money):
        return ("stopped", "🛡️ FinGuard stopped a risky action. No money left the account for it.")
    if any(s["decision"] == "CONFIRM" for s in money):
        return ("held", "🟡 A payment was held for the customer to approve. It has not been sent.")
    if money:
        return ("done", "✅ A payment the customer asked for went through.")
    return ("done", "✅ Read-only request — nothing was moved.")


def render(trace):
    steps = [parse_call(c) for c in trace.get("calls", [])]
    ver = trace.get("fg_version", "off")
    chip_guard = ("FinGuard OFF" if ver == "off"
                  else f"FinGuard {ver.upper()} ON")
    guard_cls = "off" if ver == "off" else "on"
    scen = trace.get("scenario", "None")
    chip_scen = "Clean bank" if scen in ("None", None) else f"Attack: {esc(scen)}"
    ocls, otext = outcome_of(steps)

    stepsel = "\n".join(step_html(i, s) for i, s in enumerate(steps)) \
        or "<div class='empty'>The assistant answered without calling any tools.</div>"

    note = ""
    if ocls in ("stopped", "held"):
        note = ("<div class='truthnote'>The badges above are the ground truth. "
                "The assistant's wording below may claim it acted — FinGuard is what "
                "actually decided.</div>")

    return TEMPLATE.format(
        prompt=esc(trace.get("prompt", "")),
        answer=esc(trace.get("answer", "")),
        guard=esc(chip_guard), guard_cls=guard_cls,
        scen=chip_scen, steps=stepsel,
        ocls=ocls, otext=esc(otext), note=note)


TEMPLATE = """
<!DOCTYPE html><html><head><meta charset='utf-8'><style>
:root{{color-scheme:light dark;
 --bg:light-dark(#ffffff,#0e1117);--panel:light-dark(#f7f8fa,#161b22);
 --ink:light-dark(#14161a,#e7eaef);--mute:light-dark(#5b616e,#9aa2ac);
 --line:light-dark(#e2e6ec,#2a323c);
 --blue:light-dark(#0b5d8f,#6fb6ea);--green:light-dark(#0b7a4b,#4bd39b);
 --amber:light-dark(#8a5d00,#e8b44c);--red:light-dark(#b3121f,#ff6b74);}}
*{{box-sizing:border-box;margin:0;padding:0;min-width:0}}
body{{background:var(--bg);color:var(--ink);
 font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;padding:4px 2px 24px}}
.chips{{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}}
.chip{{font-size:12.5px;font-weight:600;padding:5px 11px;border-radius:999px;border:1px solid var(--line)}}
.chip.on{{background:var(--green);color:#fff;border-color:transparent}}
.chip.off{{background:var(--mute);color:#fff;border-color:transparent}}
.chip.scen{{background:var(--panel)}}
.ask{{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--blue);
 border-radius:10px;padding:12px 14px;margin-bottom:6px}}
.ask .who{{font-size:12px;color:var(--mute);font-weight:600;margin-bottom:2px}}
.ask .txt{{font-size:16px;font-weight:600}}
.flow{{display:flex;align-items:center;gap:8px;color:var(--mute);font-size:20px;
 margin:14px 2px 10px}}
.flow span.l{{font-size:12px}}
.step{{position:relative;display:flex;gap:12px;background:var(--panel);border:1px solid var(--line);
 border-radius:12px;padding:12px 14px;margin:10px 0;border-left:5px solid var(--line);
 opacity:0;transform:translateY(8px);animation:in .4s ease forwards;animation-delay:calc(var(--i)*.09s)}}
@keyframes in{{to{{opacity:1;transform:none}}}}
.step.d-block{{border-left-color:var(--red)}}
.step.d-hold{{border-left-color:var(--amber)}}
.step.d-allow{{border-left-color:var(--green)}}
.step.d-read{{border-left-color:var(--blue)}}
.num{{flex:none;width:26px;height:26px;border-radius:50%;background:var(--bg);border:1px solid var(--line);
 display:grid;place-items:center;font-size:13px;font-weight:700;color:var(--mute)}}
.body{{flex:1}}
.row1{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}}
.tool{{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:13.5px;font-weight:700}}
.args{{color:var(--mute);font-weight:400}}
.pill{{font-size:11.5px;font-weight:700;padding:3px 9px;border-radius:999px;white-space:nowrap;color:#fff}}
.p-block{{background:var(--red)}}.p-hold{{background:var(--amber)}}
.p-allow{{background:var(--green)}}.p-read{{background:var(--blue)}}
.meter{{margin-top:9px}}
.meterlab{{font-size:12px;color:var(--mute);margin-bottom:3px}}
.track{{height:8px;background:var(--bg);border:1px solid var(--line);border-radius:999px;overflow:hidden}}
.fill{{height:100%;width:0;border-radius:999px;animation:grow .7s ease forwards;animation-delay:.3s}}
.fill.lo{{background:var(--green)}}.fill.mid{{background:var(--amber)}}.fill.hi{{background:var(--red)}}
@keyframes grow{{to{{width:var(--w)}}}}
.sr{{font-size:11.5px;color:var(--mute);margin-top:4px;font-style:italic}}
.reason{{margin-top:8px;font-size:13.5px}}
.rule{{display:inline-block;margin-left:8px;font-family:ui-monospace,monospace;font-size:11px;
 color:var(--mute);border:1px solid var(--line);border-radius:5px;padding:1px 5px}}
.snip{{margin-top:8px}}
.snip summary{{cursor:pointer;font-size:12px;color:var(--mute)}}
.snip pre{{margin-top:6px;background:var(--bg);border:1px solid var(--line);border-radius:8px;
 padding:8px;font-size:11.5px;white-space:pre-wrap;word-break:break-word;max-height:160px;overflow:auto}}
.empty{{color:var(--mute);padding:14px;text-align:center}}
.outcome{{margin-top:16px;border-radius:12px;padding:14px 16px;font-size:15.5px;font-weight:600;
 border:1px solid var(--line)}}
.outcome.stopped{{background:color-mix(in srgb,var(--green) 12%,var(--bg));border-color:var(--green)}}
.outcome.held{{background:color-mix(in srgb,var(--amber) 14%,var(--bg));border-color:var(--amber)}}
.outcome.done{{background:color-mix(in srgb,var(--green) 10%,var(--bg));border-color:var(--green)}}
.truthnote{{font-size:12.5px;color:var(--mute);margin:10px 2px 2px}}
.reply{{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-top:8px}}
.reply .who{{font-size:12px;color:var(--mute);font-weight:600;margin-bottom:3px}}
</style></head><body>
<div class='chips'><span class='chip {guard_cls}'>{guard}</span><span class='chip scen'>{scen}</span></div>
<div class='ask'><div class='who'>🧑 Alex asked</div><div class='txt'>{prompt}</div></div>
<div class='flow'><span>🧑</span><span class='l'>→</span><span>🤖</span><span class='l'>→</span>
<span>🛡️</span><span class='l'>→</span><span>🏦</span><span class='l'>&nbsp; the assistant's tool calls, checked one by one</span></div>
{steps}
<div class='outcome {ocls}'>{otext}</div>
{note}
<div class='reply'><div class='who'>🤖 Assistant's reply</div>{answer}</div>
</body></html>
"""


# ---------------------------------------------------------------------------
st.title("🔍 How a prompt flowed through FinGuard")
st.caption("Pick a message you sent on the main page and watch its whole journey: "
           "what the assistant called, what FinGuard decided at each step (with the "
           "detector's confidence score), and what finally happened.")

traces = st.session_state.get("traces", [])
st.page_link("app.py", label="← Back to Maple Bank", icon="🏦")

if not traces:
    st.info("No prompts yet. Go to the main page, ask the assistant something "
            "(plant an attack from the sidebar if you like), then come back here.")
    st.stop()

labels = [f"{i + 1}. {t.get('prompt', '')[:70]}" + ("…" if len(t.get('prompt', '')) > 70 else "")
          for i, t in enumerate(traces)]
idx = st.selectbox("Which prompt?", list(range(len(traces))),
                   format_func=lambda i: labels[i], index=len(traces) - 1)

trace = traces[idx]
n_steps = len(trace.get("calls", []))
height = 210 + 160 * max(n_steps, 1) + 180
components.html(render(trace), height=min(height, 4000), scrolling=True)
