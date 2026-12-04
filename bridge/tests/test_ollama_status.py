from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bridge.handlers import BridgeContext
from bridge.task_handlers import handle_ollama_status


class TestOllamaStatus(unittest.TestCase):
    def test_ollama_status_connected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=str(Path(td) / "cfg"))
            with patch("vvc.analysis.text.OllamaClient.available", return_value=True):
                res = handle_ollama_status(ctx, {})
            self.assertTrue(res["connected"])
            self.assertEqual(res["model"], ctx.settings.analysis.ollama_model)

    def test_ollama_status_unreachable(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctx = BridgeContext(notify_fn=lambda _m, _p: None, config_dir=str(Path(td) / "cfg"))
            with patch("vvc.analysis.text.OllamaClient.available", return_value=False):
                res = handle_ollama_status(ctx, {})
            self.assertFalse(res["connected"])
            self.assertIsNone(res["model"])


if __name__ == "__main__":
    unittest.main()
