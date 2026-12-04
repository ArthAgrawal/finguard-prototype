"""
check_openai.py - check that the attacker's brain works.

    python redteam/check_openai.py                 -> test the model set in campaigns.yaml
    python redteam/check_openai.py gpt-6.2-sol     -> test a specific model
    python redteam/check_openai.py --list          -> list the GPT models your key can use

It reads your API key from .env (never printed), sends ONE tiny request in the same
way red_team.py does, and prints the reply.
"""

import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parent))
from llm import ask_json  # noqa: E402

HERE = Path(__file__).resolve().parent
load_dotenv(HERE.parent / ".env")
key = os.getenv("OPENAI_API_KEY", "")
if not key or "PASTE_YOUR_KEY" in key:
    sys.exit("No API key found. Open .env and paste your key after OPENAI_API_KEY=")
print(f"Key found (starts with {key[:3]}..., {len(key)} characters). Not printing the rest.")
client = OpenAI(api_key=key)

if "--list" in sys.argv:
    names = sorted(m.id for m in client.models.list() if m.id.startswith(("gpt", "o")))
    print("Models your key can use:\n  " + "\n  ".join(names))
    sys.exit()

args = [a for a in sys.argv[1:] if not a.startswith("--")]
model = args[0] if args else yaml.safe_load((HERE / "campaigns.yaml").read_text(encoding="utf-8"))["settings"]["attacker_model"]
print(f"Testing model: {model}")

data, raw, api = ask_json(client, model,
                          "You reply with JSON only.",
                          'Say hello in exactly five words, as {"reply": "..."}')
print(f"API used: {api}")
print(f"Reply:    {data or raw}")
print("The attacker's brain works." if data else "Got a reply, but not valid JSON. Tell Claude.")
