"""
check_openai.py - Step 2 of the red team: make sure the attacker's brain works.

It does only three things:
  1. reads your API key from the .env file (never printed)
  2. sends ONE tiny message to an OpenAI model
  3. prints the reply, which model answered, and how many tokens it used

Run it from the project folder:
    python redteam/check_openai.py
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ATTACKER_MODEL = "gpt-4o-mini"      # the model that will play the attacker

# 1. Load the key from .env (in the project folder, one level up from this file)
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
key = os.getenv("OPENAI_API_KEY", "")
if not key or "PASTE_YOUR_KEY" in key:
    sys.exit("No API key found. Open .env and paste your key after OPENAI_API_KEY=")
print(f"Key found (starts with {key[:3]}..., {len(key)} characters). Not printing the rest.")

# 2. Send one tiny message
client = OpenAI(api_key=key)
reply = client.chat.completions.create(
    model=ATTACKER_MODEL,
    messages=[{"role": "user", "content": "Say hello in exactly five words."}],
    max_tokens=20,
)

# 3. Show what came back
print(f"Model:  {reply.model}")
print(f"Reply:  {reply.choices[0].message.content}")
print(f"Tokens: {reply.usage.total_tokens} (a fraction of a cent)")
print("The attacker's brain works.")
