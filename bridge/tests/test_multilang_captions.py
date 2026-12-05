from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from bridge.handlers import HANDLERS


class TestRemovedMultiLangAndRetranscribe(unittest.TestCase):
    def test_captions_retranscribe_not_in_handlers(self) -> None:
        self.assertNotIn("captions.retranscribe", HANDLERS)

    def test_captions_retranscribe_rpc_returns_method_not_found(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent.parent
        req = json.dumps({"jsonrpc": "2.0", "id": 99, "method": "captions.retranscribe", "params": {"language": "hi"}})
        proc = subprocess.run(
            [sys.executable, "-m", "bridge.server"],
            input=req + "\n",
            capture_output=True,
            text=True,
            cwd=str(repo_root),
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, f"bridge.server failed: {proc.stderr}")
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertGreaterEqual(len(lines), 1)
        resp = json.loads(lines[-1])
        self.assertEqual(resp.get("id"), 99)
        self.assertIn("error", resp)
        self.assertEqual(resp["error"]["code"], -32601)
        self.assertIn("Method not found", resp["error"]["message"])


if __name__ == "__main__":
    unittest.main()
