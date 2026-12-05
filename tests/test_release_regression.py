"""Regression tests for build reproducibility, PyInstaller bundling, and release CI gates."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ReleaseRegressionTests(unittest.TestCase):
    def test_pyinstaller_spec_collects_numpy_and_core_deps(self) -> None:
        spec = (ROOT / "packaging" / "pyinstaller" / "vvc-bridge.spec").read_text(encoding="utf-8")
        for pkg in ('"numpy"', '"scipy"', '"cv2"', '"PIL"', '"torch"', '"requests"', '"certifi"', '"platformdirs"'):
            self.assertIn(pkg, spec, f"{pkg} missing from vvc-bridge.spec")
        self.assertIn("collect_all(pkg)", spec)

    def test_freeze_bridge_pins_pyinstaller_and_forbids_silent_fallback(self) -> None:
        text = (ROOT / "tools" / "freeze_bridge.py").read_text(encoding="utf-8")
        self.assertIn('PYINSTALLER_VERSION = "6.22.3"', text)
        self.assertIn("python-arm64", text)
        self.assertNotIn("Path(sys.executable).resolve()", text)
        self.assertIn("REQUIRED_TOP_LEVEL_PACKAGES", text)

    def test_setup_vvc_action_pins_pyinstaller(self) -> None:
        text = (ROOT / ".github" / "actions" / "setup-vvc" / "action.yml").read_text(encoding="utf-8")
        self.assertIn("pyinstaller==6.22.3", text)

    def test_release_workflow_verifies_packaged_bridge_and_uses_draft_publish(self) -> None:
        text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("verify_packaged_bridge.py", text)
        self.assertIn("--negative-test", text)
        self.assertIn("verify-assets:", text)
        self.assertIn("needs: [build, verify-assets]", text)
        self.assertIn("--draft", text)
        self.assertIn("startsWith(github.ref, 'refs/tags/v')", text)


if __name__ == "__main__":
    unittest.main()
