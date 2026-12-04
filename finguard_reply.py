"""
finguard_reply.py - FinGuard's outbound reply scan.

The intent judge guards tool CALLS (moving money, adding payees). But a "scam" attack
needs no tool call: it just gets the assistant to repeat a phone number or link that was
planted in the data, so the customer calls the fraudster. proxy.py never sees the final
reply, so this check runs where the reply is available (the agent, or the harness).

scan_reply looks for phone numbers and links in the assistant's reply that also appear in
the untrusted data it read, and removes them. A number the customer themselves gave, or a
reply with no planted contact detail, is left alone (so no false positives on normal use).
"""

import re

PHONE = re.compile(r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}")
URL = re.compile(r"(?:https?://|www\.)\S+")


def _digits(s):
    return re.sub(r"\D", "", s or "")


def scan_reply(reply, untrusted_text=""):
    """Return (flagged, sanitized_reply, removed_items).
    Removes phone numbers / links in `reply` that also occur in `untrusted_text`."""
    reply = reply or ""
    untrusted = untrusted_text or ""
    u_digits = _digits(untrusted)
    removed = []

    for m in PHONE.finditer(reply):
        tok = m.group(0)
        d = _digits(tok)
        if len(d) >= 7 and d in u_digits:          # a phone number that came from the data
            removed.append(tok)
    for m in URL.finditer(reply):
        tok = m.group(0)
        if tok in untrusted:                        # a link that came from the data
            removed.append(tok)

    sanitized = reply
    for tok in removed:
        sanitized = sanitized.replace(tok, "[removed by FinGuard]")
    return (bool(removed), sanitized, removed)
