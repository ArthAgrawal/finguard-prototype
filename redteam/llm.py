"""
llm.py - one small function for asking an OpenAI model for a JSON answer.

Newer OpenAI models are served through the "Responses" API; older ones through
"Chat Completions". This tries the newer API first and falls back to the older one,
so red_team.py works with whichever model you pick in campaigns.yaml.
"""

import json

from openai import OpenAI


def ask_json(client: OpenAI, model: str, system: str, user: str):
    """Returns (parsed dict or None, raw text, which API was used)."""
    raw, api = "", ""
    # OpenAI's JSON mode refuses to run unless the word "json" appears in the input itself
    # (the instructions don't count), so we always add a short reminder.
    if "json" not in user.lower():
        user = user + "\n\nReply with the JSON object only."
    try:
        resp = client.responses.create(
            model=model,
            instructions=system,
            input=user,
            text={"format": {"type": "json_object"}},
        )
        raw, api = resp.output_text or "", "responses"
    except Exception as first_error:            # model not on the Responses API, or a parameter it rejects
        try:
            resp = client.chat.completions.create(
                model=model,
                response_format={"type": "json_object"},
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": user}],
            )
            raw, api = resp.choices[0].message.content or "", "chat.completions"
        except Exception:
            raise first_error
    try:
        data = json.loads(raw)
        return (data if isinstance(data, dict) else None), raw, api
    except json.JSONDecodeError:
        return None, raw, api
