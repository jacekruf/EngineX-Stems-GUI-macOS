from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "prepare_gui_worker.py"
SPEC = importlib.util.spec_from_file_location("prepare_gui_worker", MODULE_PATH)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class PrepareGuiWorkerTests(unittest.TestCase):
    def test_wrapper_redirects_only_the_drive_entrypoint(self):
        official = (
            'python3 "$here/drive_stems.py" --offer\n'
            'set -- "$py" "$here/drive_stems.py" --drive "$drive"\n'
            'exec "$@"\n'
        )
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "run-home-worker.sh"
            output = Path(temp) / "run-home-worker-gui.sh"
            source.write_text(official, encoding="utf-8")
            module.prepare_wrapper(source, output)
            generated = output.read_text(encoding="utf-8")
            original = source.read_text(encoding="utf-8")
        self.assertIn('python3 "$here/drive_stems.py" --offer', generated)
        self.assertIn(
            'set -- "$py" "$here/${ENGINEX_GUI_DRIVE_SCRIPT_NAME:-drive_stems.py}" --drive "$drive"',
            generated,
        )
        self.assertEqual(original, official)

    def test_wrapper_refuses_unrecognised_upstream_launcher(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "run-home-worker.sh"
            output = Path(temp) / "run-home-worker-gui.sh"
            source.write_text("exec drive_stems.py\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                module.prepare_wrapper(source, output)

    def test_wrapper_refuses_ambiguous_multiple_entrypoints(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "run-home-worker.sh"
            output = Path(temp) / "run-home-worker-gui.sh"
            source.write_text(module.NEEDLE + "\n" + module.NEEDLE, encoding="utf-8")
            with self.assertRaises(RuntimeError):
                module.prepare_wrapper(source, output)


if __name__ == "__main__":
    unittest.main()
