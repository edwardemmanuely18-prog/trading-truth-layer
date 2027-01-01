"""Test-only one-shot provider worker used by the LPC process-host regressions."""

import json
import sys
import time
from datetime import datetime, timezone


line = sys.stdin.buffer.readline()
request = json.loads(line)
parameters = request.get("parameters") or {}
mode = parameters.get("mode")

if mode == "sleep":
    time.sleep(float(parameters.get("seconds", 5)))
elif mode == "stderr":
    sys.stderr.write("diagnostic contains TOKEN=never-forward-this-value\n")
    sys.stderr.flush()
elif mode == "stderr-large":
    sys.stderr.write("x" * (70 * 1024))
    sys.stderr.flush()
elif mode == "no-response":
    raise SystemExit(0)
elif mode == "malformed":
    sys.stdout.buffer.write(b"not-json\n")
    sys.stdout.buffer.flush()
    raise SystemExit(0)
elif mode == "oversized-response":
    sys.stdout.buffer.write(b"x" * (300 * 1024) + b"\n")
    sys.stdout.buffer.flush()
    raise SystemExit(0)

request_id = (
    "00000000-0000-4000-8000-000000000001"
    if mode == "wrong-correlation"
    else request["request_id"]
)
response = {
    "schema_version": 1,
    "message_type": "worker.response",
    "request_id": request_id,
    "provider_id": request["provider_id"],
    "operation": request["operation"],
    "outcome": "succeeded",
    "completed_at": datetime.now(timezone.utc).isoformat(),
    "verified": mode == "self-verify",
    "evidence_refs": ["test-evidence-1"],
    "error_code": None,
    "result": {"credential_refs_seen": request.get("credential_refs", [])},
}
encoded = json.dumps(response, separators=(",", ":")).encode("utf-8") + b"\n"
sys.stdout.buffer.write(encoded)
sys.stdout.buffer.flush()

if mode == "exit":
    raise SystemExit(17)
if mode == "extra":
    sys.stdout.buffer.write(encoded)
    sys.stdout.buffer.flush()
