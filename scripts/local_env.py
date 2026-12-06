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

# Existing environments also need a stable key for encrypted local object storage.
# Never rotate this automatically: previously stored objects depend on it.
import base64

env_path = root / ".env"
if not any(line.startswith("MINIO_KMS_SECRET_KEY=") for line in env_path.read_text().splitlines()):
    key = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    with env_path.open("a") as file:
        file.write(f"\nMINIO_KMS_SECRET_KEY=documind-local:{key}\n")
