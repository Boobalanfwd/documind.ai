"""Create a private development env file once, without printing its values."""
import os
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
template = (root / ".env.example").read_text().splitlines()
lines = [line + secrets.token_hex(32) if line.endswith("=") else line for line in template]
try:
    descriptor = os.open(root / ".env", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    print("Using existing .env")
else:
    with os.fdopen(descriptor, "w") as file:
        file.write("\n".join(lines) + "\n")
