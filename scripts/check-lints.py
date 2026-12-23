import json, subprocess
from collections import Counter
from pathlib import Path

for src in ("src/main.rs", "src/lib.rs"):
    path = Path(src)
    original = path.read_bytes()
    try:
        path.write_bytes(Path("fixtures/rejected.rs").read_bytes())
        r = subprocess.run(["cargo","clippy","--locked","--offline","--keep-going",
                            "--message-format=json","--","-D","warnings"],
                            capture_output=True, text=True, timeout=90)
        codes = Counter(row["message"]["code"]["code"] for row in map(json.loads, r.stdout.splitlines())
                        if row["reason"] == "compiler-message" and row["message"]["code"]
                        and row["message"]["level"] == "error")
        if r.returncode != 101 or codes != {"clippy::unwrap_used":2, "clippy::expect_used":2, "clippy::panic":1}:
            raise SystemExit(f"unexpected lints {codes}")
    finally:
        path.write_bytes(original)
