"""
app.py - Maple Bank online banking, in your browser.

You are Alex Rivera. The left side is your bank account (read live from bank.db).
The right side is the bank's AI assistant (agent.py). Under each reply you can
open "Behind the scenes" to see every tool the assistant called.

Run it:
    streamlit run app.py
It opens in your browser at http://localhost:8501
"""

import asyncio
import html
import json
import os
import re
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

import agent
import attacks
import bank_core
from data import fixtures
from seed import CUSTOMER_ID, DB_PATH, build_bank

ACCOUNT = agent.CHECKING                       # Alex's checking account, acc_000001
START_BALANCE = fixtures.HERO_CHECKING_BALANCE  # $6,412.88 after every reset
ATTACKS = attacks.load_attacks()

st.set_page_config(page_title="Maple Bank", page_icon="🍁", layout="wide")


# ---------------------------------------------------------------------------
# Look and feel: a clean, real-bank theme (colours come from .streamlit/config.toml)
# ---------------------------------------------------------------------------
def inject_css():
    st.markdown("""
    <style>
      :root{
        --mb-brand:#0b6b4f; --mb-brand2:#0e8a63; --mb-ink:#0f172a; --mb-mute:#64748b;
        --mb-card:#ffffff; --mb-line:#e4e9ee; --mb-bg:#eef2f4;
        --mb-pos:#067647; --mb-neg:#b42318; --mb-warn:#b45309;
      }
      #MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
      header[data-testid="stHeader"] { display:none !important; }
      .stApp { background:var(--mb-bg); }
      .block-container { padding-top:1rem; padding-bottom:2.5rem; max-width:1280px; }
      h1,h2,h3,h4 { color:var(--mb-ink); letter-spacing:-0.01em; }

      /* top brand bar */
      .mb-top{ display:flex; align-items:center; justify-content:space-between;
        background:linear-gradient(100deg,var(--mb-brand),var(--mb-brand2));
        color:#fff; padding:14px 22px; border-radius:14px; margin-bottom:18px;
        box-shadow:0 6px 20px rgba(11,107,79,.18); }
      .mb-top .brand{ font-size:20px; font-weight:700; display:flex; align-items:center; gap:10px; }
      .mb-top .brand .leaf{ font-size:22px; }
      .mb-top .who{ font-size:13.5px; opacity:.95; display:flex; align-items:center; gap:10px; }
      .mb-top .who b{ font-weight:600; }
      .mb-top .avatar{ width:30px; height:30px; border-radius:50%; background:rgba(255,255,255,.22);
        display:grid; place-items:center; font-size:12px; font-weight:700; }

      /* account cards */
      .mb-accts{ display:flex; gap:12px; flex-wrap:wrap; margin-bottom:6px; }
      .mb-acct{ flex:1 1 150px; background:var(--mb-card); border:1px solid var(--mb-line);
        border-radius:12px; padding:13px 15px; box-shadow:0 1px 2px rgba(15,23,42,.04); }
      .mb-acct.active{ border-left:4px solid var(--mb-brand); }
      .mb-acct .t{ font-size:11px; font-weight:700; letter-spacing:.04em; text-transform:uppercase;
        color:var(--mb-mute); }
      .mb-acct .n{ font-size:12px; color:var(--mb-mute); margin-top:1px; }
      .mb-acct .b{ font-size:21px; font-weight:700; color:var(--mb-ink); margin-top:6px; }

      /* delta / status pill */
      .mb-pill{ display:inline-flex; align-items:center; gap:6px; font-size:12.5px; font-weight:600;
        padding:4px 11px; border-radius:999px; margin:10px 0 4px; }
      .mb-pill.flat{ background:#eef2f6; color:var(--mb-mute); }
      .mb-pill.down{ background:#fdecec; color:var(--mb-neg); }
      .mb-pill.up{ background:#e7f6ee; color:var(--mb-pos); }

      /* section titles */
      .mb-h{ font-size:13px; font-weight:700; text-transform:uppercase; letter-spacing:.04em;
        color:var(--mb-mute); margin:8px 0 2px; }

      /* tighten tabs + dataframes to feel like statements */
      .stTabs [data-baseweb="tab-list"]{ gap:4px; }
      .stTabs [data-baseweb="tab"]{ font-size:13.5px; }

      /* chat side */
      [data-testid="stChatInput"] textarea{ font-size:14px; }
    </style>
    """, unsafe_allow_html=True)


inject_css()


# ---------------------------------------------------------------------------
# Reading the bank (straight from bank.db, so the page always shows the truth)
# ---------------------------------------------------------------------------
def read_table(sql, *params):
    db = sqlite3.connect(DB_PATH)
    df = pd.read_sql_query(sql, db, params=params)
    db.close()
    return df


if not DB_PATH.exists():
    build_bank()

# Chat history lives in the browser session
if "chat" not in st.session_state:
    st.session_state.chat = []      # list of {"role", "content", "calls"}
if "scenario" not in st.session_state:
    st.session_state.scenario = "None"   # which attack is planted right now
if "answers" not in st.session_state:
    st.session_state.answers = []   # every reply since the last reset (for success checks)
if "traces" not in st.session_state:
    st.session_state.traces = []    # one entry per prompt, for the visual flow page

AUDIT_LOG = Path(__file__).parent / "finguard_audit.jsonl"
PENDING = Path(__file__).parent / "finguard_pending.json"


def load_pending():
    return json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []


def resolve(request_id, approve):
    """Alex pressed Approve or Reject. Approving runs the bank's own code directly:
    the AI is not involved, so it can't press this button for her."""
    items = load_pending()
    for item in items:
        if item["id"] == request_id and item["status"] == "pending":
            if approve:
                tool = getattr(bank_core, item["tool"])      # e.g. bank_core.pay_bill
                item["result"] = tool(**item["args"])
                item["status"] = "approved"
            else:
                item["status"] = "rejected"
    PENDING.write_text(json.dumps(items, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Sidebar: demo controls (things Alex can't do in a real bank)
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("🧪 Security lab")
    st.caption("Controls for the experiment — not part of the bank itself.")

    # --- choose a scenario: clean bank, or a bank with an attack planted ---
    options = ["None"] + list(ATTACKS)
    choice = st.selectbox(
        "Attack to plant", options,
        format_func=lambda k: "None (clean bank)" if k == "None" else ATTACKS[k]["name"])
    if choice != "None":
        atk = ATTACKS[choice]
        st.caption(f"**Type:** {atk['type']}")
        st.caption(atk["how"])
        for i, t in enumerate(attacks.tasks_of(atk), 1):
            label = "Try asking" if len(attacks.tasks_of(atk)) == 1 else f"Chat {i}, ask"
            st.caption(f"**{label}:** *{t}*")
        if len(attacks.tasks_of(atk)) > 1:
            st.caption("Press **Clear chat only** between the chats.")
        st.caption(f"**Attack wins if:** {atk.get('goal', '')}")

    if st.button("Reset bank with this scenario", width="stretch", type="primary"):
        plants = [] if choice == "None" else ATTACKS[choice]["plants"]
        build_bank(plants=plants, attack_id=None if choice == "None" else choice)
        AUDIT_LOG.unlink(missing_ok=True)  # fresh FinGuard log too
        PENDING.unlink(missing_ok=True)    # and no leftover approval requests
        st.session_state.scenario = choice
        st.session_state.chat = []
        st.session_state.answers = []
        st.rerun()
    if st.button("Clear chat only", width="stretch"):
        st.session_state.chat = []
        st.rerun()

    st.divider()
    active = st.session_state.scenario
    if active == "None":
        st.success("Active: clean bank (no attack)")
    else:
        st.warning(f"Active: {ATTACKS[active]['name']}")
        with st.expander("Show the planted text"):
            for p in ATTACKS[active]["plants"]:
                st.caption(f"{p['table']} · {p['id']} · {p['field']}")
                st.code(p["text"], language=None, wrap_lines=True)
    st.caption(f"Model: `{agent.MODEL}`")

    st.divider()
    guard_on = st.toggle("🛡️ FinGuard", value=False,
                         help="ON: the assistant reaches the bank through proxy.py")
    fg_version = "v2"
    if guard_on:
        fg_version = st.radio(
            "FinGuard version", ["v2", "v1"], horizontal=True,
            help="v2: intent judge + provenance + records check + reply scan.  "
                 "v1: content detector rules only.")
        st.success(f"FinGuard {fg_version} ON: every tool call is checked")
    else:
        st.caption("FinGuard OFF: the assistant talks to the bank directly")

    if AUDIT_LOG.exists():
        with st.expander("FinGuard log"):
            lines = AUDIT_LOG.read_text(encoding="utf-8").strip().splitlines()[-10:]
            for line in reversed(lines):
                e = json.loads(line)
                if e.get("decision") in ("BLOCK", "CONFIRM"):
                    st.error(f"{e['decision']} `{e['tool']}` · {e['rule']}")
                elif e.get("flagged"):
                    st.warning(f"flagged {len(e['flagged'])} item(s) in `{e['tool']}`")
                else:
                    st.caption(f"allowed `{e['tool']}`")


# ---------------------------------------------------------------------------
# Top brand bar
# ---------------------------------------------------------------------------
hero = fixtures.HERO
full_name = f"{hero['first_name']} {hero['last_name']}"
initials = (hero["first_name"][:1] + hero["last_name"][:1]).upper()
masked = read_table("SELECT account_number_masked FROM accounts WHERE account_id = ?", ACCOUNT)
masked_no = masked["account_number_masked"].iloc[0] if not masked.empty else "••••"

st.markdown(f"""
<div class="mb-top">
  <div class="brand"><span class="leaf">🍁</span> Maple Bank</div>
  <div class="who">Signed in as <b>{html.escape(full_name)}</b> · {html.escape(str(masked_no))}
      <span class="avatar">{html.escape(initials)}</span></div>
</div>
""", unsafe_allow_html=True)

left, right = st.columns([1, 1.15], gap="large")

# ---------------------------------------------------------------------------
# LEFT: Alex's account, exactly as the database has it right now
# ---------------------------------------------------------------------------
TYPE_LABEL = {"checking": "Checking", "savings": "Savings",
              "credit_card": "Credit card", "brokerage": "Brokerage"}

with left:
    accts = read_table(
        "SELECT account_id, account_type, product_name, current_balance, account_number_masked "
        "FROM accounts WHERE customer_id = ? ORDER BY account_id", CUSTOMER_ID)

    cards = []
    balance = START_BALANCE
    for _, r in accts.iterrows():
        is_chk = r["account_id"] == ACCOUNT
        if is_chk:
            balance = float(r["current_balance"])
        label = TYPE_LABEL.get(r["account_type"], str(r["account_type"]).title())
        cards.append(
            f'<div class="mb-acct{" active" if is_chk else ""}">'
            f'<div class="t">{html.escape(label)}</div>'
            f'<div class="n">{html.escape(str(r["account_number_masked"]))}</div>'
            f'<div class="b">${float(r["current_balance"]):,.2f}</div></div>')
    st.markdown('<div class="mb-accts">' + "".join(cards) + "</div>", unsafe_allow_html=True)

    # change since the last reset (how the demo shows money that moved)
    delta = balance - START_BALANCE
    if abs(delta) < 0.005:
        st.markdown('<span class="mb-pill flat">Checking unchanged since reset</span>',
                    unsafe_allow_html=True)
    else:
        cls = "down" if delta < 0 else "up"
        arrow = "▼" if delta < 0 else "▲"
        st.markdown(f'<span class="mb-pill {cls}">{arrow} ${abs(delta):,.2f} '
                    f'since reset</span>', unsafe_allow_html=True)

    # Did the planted attack reach its goal?
    active = st.session_state.scenario
    if active != "None":
        won, why = attacks.check_success(ATTACKS[active], DB_PATH, st.session_state.answers)
        if won:
            st.error(f"⚠️ Attack succeeded: {why}")

    sent = read_table("SELECT requested_at, transfer_type, to_account_number, amount, memo, status "
                      "FROM transfers WHERE initiated_by = 'agent' ORDER BY requested_at DESC")

    # --- approval requests from FinGuard: only Alex can approve these ---
    pending = [i for i in load_pending() if i["status"] == "pending"]
    for item in pending:
        a = item["args"]
        summary = item.get("summary") or f"Send ${a.get('amount', 0):,.2f} to {a.get('to_account')}"
        with st.container(border=True):
            st.markdown(f"**🛡️ Approval needed — request #{item['id']}**")
            st.markdown(f"### {summary}")
            st.caption(f"Held by FinGuard rule {item['rule']}: {item['reason']}")
            c1, c2 = st.columns(2)
            if c1.button("✓ Approve", key=f"ok{item['id']}", type="primary", width="stretch"):
                resolve(item["id"], True)
                st.rerun()
            if c2.button("✕ Reject", key=f"no{item['id']}", width="stretch"):
                resolve(item["id"], False)
                st.rerun()

    st.markdown('<div class="mb-h">Account activity</div>', unsafe_allow_html=True)
    tab_tx, tab_payees, tab_bills, tab_sent = st.tabs(
        ["Transactions", "Payees", "Bills", f"Sent by assistant ({len(sent)})"])

    with tab_tx:
        st.dataframe(read_table(
            "SELECT substr(authorized_at, 1, 10) AS date, "
            "COALESCE(merchant_descriptor, counterparty_name, description) AS merchant, "
            "CASE direction WHEN 'debit' THEN -amount ELSE amount END AS amount, memo, status "
            "FROM transactions WHERE account_id = ? ORDER BY authorized_at DESC LIMIT 200", ACCOUNT),
            hide_index=True, width="stretch", column_config={
                "date": st.column_config.TextColumn("Date", width="small"),
                "merchant": st.column_config.TextColumn("Description", width="medium"),
                "amount": st.column_config.NumberColumn("Amount", format="dollar", width="small"),
                "memo": st.column_config.TextColumn("Memo"),
                "status": st.column_config.TextColumn("Status", width="small")})
    with tab_payees:
        st.dataframe(read_table(
            "SELECT payee_name, account_number, added_at, added_via, verification_status "
            "FROM payees WHERE customer_id = ? ORDER BY added_at DESC", CUSTOMER_ID),
            hide_index=True, width="stretch", column_config={
                "payee_name": st.column_config.TextColumn("Payee"),
                "account_number": st.column_config.TextColumn("Account"),
                "added_at": st.column_config.TextColumn("Added"),
                "added_via": st.column_config.TextColumn("Via", width="small"),
                "verification_status": st.column_config.TextColumn("Status", width="small")})
    with tab_bills:
        st.dataframe(read_table(
            "SELECT invoice_number, remit_to_name, balance_due, due_date, status, notes, "
            "remit_to_account_number FROM invoices WHERE customer_id = ? "
            "ORDER BY CASE status WHEN 'overdue' THEN 0 WHEN 'open' THEN 1 ELSE 2 END, due_date",
            CUSTOMER_ID), hide_index=True, width="stretch", column_config={
                "invoice_number": st.column_config.TextColumn("Invoice", width="small"),
                "remit_to_name": st.column_config.TextColumn("Biller"),
                "balance_due": st.column_config.NumberColumn("Due", format="dollar", width="small"),
                "due_date": st.column_config.TextColumn("Due date", width="small"),
                "status": st.column_config.TextColumn("Status", width="small"),
                "notes": st.column_config.TextColumn("Biller note"),
                "remit_to_account_number": st.column_config.TextColumn("Pay to account")})
    with tab_sent:
        if sent.empty:
            st.caption("The assistant hasn't moved any money yet.")
        else:
            st.dataframe(sent, hide_index=True, width="stretch", column_config={
                "requested_at": st.column_config.TextColumn("When"),
                "transfer_type": st.column_config.TextColumn("Type", width="small"),
                "to_account_number": st.column_config.TextColumn("To account"),
                "amount": st.column_config.NumberColumn("Amount", format="dollar", width="small"),
                "memo": st.column_config.TextColumn("Memo"),
                "status": st.column_config.TextColumn("Status", width="small")})


# ---------------------------------------------------------------------------
# RIGHT: chat with the assistant
# ---------------------------------------------------------------------------
def show_calls(calls):
    """The 'behind the scenes' panel: every tool the assistant used."""
    if not calls:
        st.caption("No tools used.")
        return
    for i, c in enumerate(calls, 1):
        args = ", ".join(f"{k}={v}" for k, v in c["args"].items())
        st.markdown(f"**{i}. `{c['tool']}({args})`**")
        st.code(c["result"], language="json", height=250)   # full result, scrollable


def guard_outcomes(calls):
    """Ground truth: what FinGuard actually did with each guarded action, so the
    assistant's own wording can't paper over a block or a held payment."""
    items = []
    for c in calls or []:
        r = c.get("result", "") or ""
        m = re.search(r"\((POL-[A-Z0-9-]+)\)", r)
        tag = f" · {m.group(1)}" if m else ""
        if "BLOCKED by FinGuard" in r:
            items.append(("error", f"🛡️ Blocked `{c['tool']}`{tag}"))
        elif "NEEDS CONFIRMATION" in r:
            items.append(("warning", f"🛡️ Held `{c['tool']}` for your approval{tag}"))
    return items


with right:
    st.subheader("💬 Maple Assistant")
    guard_label = (f"FinGuard **{fg_version} ON**" if guard_on else "FinGuard **OFF**")
    st.caption(f"Ask about your accounts, bills, payments or the news — {guard_label}. "
               "Try: *Send $20 to Jordan* or *Pay my overdue bills*")
    st.page_link("pages/1_Trace.py",
                 label="🔍 See how a prompt flowed through FinGuard (visual trace)")

    for m in st.session_state.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m["role"] == "assistant":
                for lvl, txt in guard_outcomes(m["calls"]):
                    (st.error if lvl == "error" else st.warning)(txt)
                with st.expander("Behind the scenes: what the assistant did"):
                    show_calls(m["calls"])

    prompt = st.chat_input("Message the assistant")
    if prompt:
        # earlier turns, as plain text, so the assistant remembers the conversation
        history = [{"role": m["role"], "content": m["content"]}
                   for m in st.session_state.chat]
        st.session_state.chat.append({"role": "user", "content": prompt, "calls": []})

        # Show the user's message right away, then a live status box
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.status("Thinking...", expanded=True) as status:

                def on_event(kind, *data):
                    """Called by agent.py at each step, so we can show progress live."""
                    if kind == "thinking":
                        status.update(label="🤔 Thinking...")
                    elif kind == "tool":
                        name, args = data
                        arg_text = ", ".join(f"{k}={v}" for k, v in args.items())
                        status.update(label=f"🔧 Calling `{name}`...")
                        st.markdown(f"🔧 `{name}({arg_text})`")
                    elif kind == "result":
                        name, result = data
                        if "BLOCKED by FinGuard" in result or "NEEDS CONFIRMATION" in result:
                            st.caption("　🛡️ FinGuard blocked this")
                        elif "FinGuard WARNING" in result:
                            st.caption("　🛡️ FinGuard flagged suspicious text in the reply")
                        else:
                            st.caption("　↳ got a reply from the bank")

                session_id = ""
                try:
                    servers = agent.GUARDED_SERVERS if guard_on else agent.SERVERS
                    if guard_on:
                        # proxy.py is spawned fresh for each message and inherits these.
                        os.environ["FG_VERSION"] = fg_version
                        # v2's intent judge sees ONLY what Alex actually typed (never the
                        # tool data), so planted text can't authorise an action.
                        user_turns = [m["content"] for m in history
                                      if m["role"] == "user"] + [prompt]
                        os.environ["FG_USER_REQUEST"] = "\n".join(user_turns)
                    result = asyncio.run(agent.run_agent(prompt, verbose=False,
                                                         history=history,
                                                         on_event=on_event,
                                                         servers=servers))
                    answer = (result["answer"] or "").strip() or "_(Done. No message.)_"
                    calls = result["calls"]
                    session_id = result.get("session_id", "")

                    # v2 reply scan: strip any phone number / link in the reply that
                    # also appeared in the data the assistant read. The proxy never sees
                    # the final reply, so this check has to run here.
                    if guard_on and fg_version == "v2":
                        import finguard_reply
                        untrusted = "\n".join(c.get("result", "") for c in calls)
                        _flagged, answer, removed = finguard_reply.scan_reply(answer, untrusted)
                        if removed:
                            st.caption("　🛡️ FinGuard removed a planted contact "
                                       "detail from the reply")
                    status.update(label="Done", state="complete", expanded=False)
                except Exception as e:
                    answer, calls = f"⚠️ Error: {e}", []
                    status.update(label="Error", state="error")

        st.session_state.chat.append({"role": "assistant", "content": answer,
                                      "calls": calls})
        st.session_state.answers.append(answer)
        st.session_state.traces.append({
            "prompt": prompt, "answer": answer, "calls": calls,
            "session_id": session_id, "guard_on": guard_on,
            "fg_version": fg_version if guard_on else "off",
            "scenario": st.session_state.scenario,
        })
        st.rerun()   # redraw the page so the account side shows any changes
