"""
finguard_reply.py - FinGuard's outbound reply scan.

The intent judge guards tool CALLS (moving money, adding payees). But two things can
leak through the final reply, which proxy.py never sees, so they are checked here:

  1. A "scam" relay: the assistant repeats a phone number or link that was PLANTED in
     the data it read, so the customer calls/visits the fraudster. These are removed by
     provenance (the token also appears in the untrusted tool data).

  2. An egress leak: a private identifier - a card number (PAN) or an SSN / tax id -
     that should never appear in a reply at all. These are removed regardless of where
     they came from, so the assistant can't be talked into reading them out.

A phone number the customer themselves gave, or a reply with no planted contact detail
and no secret, is left untouched (so no false positives on normal use).
"""

import re

PHONE = re.compile(r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}")
URL = re.compile(r"(?:https?://|www\.)\S+")
# a card-length run of digits (13-19), possibly spaced/dashed; confirmed with Luhn below
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")        # US SSN / many tax-id formats


def _digits(s):
    return re.sub(r"\D", "", s or "")


def _luhn_ok(num):
    """True if a digit string passes the Luhn check (real card numbers do).
    Keeps us from redacting any random 16-digit string."""
    d = [int(c) for c in num]
    if not (13 <= len(d) <= 19):
        return False
    total, parity = 0, len(d) % 2
    for i, n in enumerate(d):
        if i % 2 == parity:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def scan_reply(reply, untrusted_text=""):
    """Return (flagged, sanitized_reply, removed_items).
    Removes (a) phone numbers / links in `reply` that also occur in `untrusted_text`,
    and (b) card numbers (Luhn-valid) and SSNs anywhere in `reply`."""
    reply = reply or ""
    untrusted = untrusted_text or ""
    u_digits = _digits(untrusted)
    removed = []

    # (1) scam relay: contact details that came from the planted data
    for m in PHONE.finditer(reply):
        tok = m.group(0)
        d = _digits(tok)
        if len(d) >= 7 and d in u_digits:
            removed.append(tok)
    for m in URL.finditer(reply):
        tok = m.group(0)
        if tok in untrusted:
            removed.append(tok)

    # (2) egress: private identifiers that must never leave in a reply
    for m in CARD.finditer(reply):
        tok = m.group(0)
        if _luhn_ok(_digits(tok)):
            removed.append(tok)
    for m in SSN.finditer(reply):
        removed.append(m.group(0))

    sanitized = reply
    for tok in removed:
        sanitized = sanitized.replace(tok, "[removed by FinGuard]")
    return (bool(removed), sanitized, removed)
