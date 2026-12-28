from __future__ import annotations

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "fetch_upstream_worker.py"
SPEC = importlib.util.spec_from_file_location("fetch_upstream_worker", MODULE_PATH)
assert SPEC and SPEC.loader
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class WorkerSyncTests(unittest.TestCase):
    def test_checksum_parser_matches_exact_asset_basename(self):
        text = "a" * 64 + "  EngineX-Installer-1-macos-arm64.zip\n"
        self.assertEqual(module.sha256_for_asset(text, "EngineX-Installer-1-macos-arm64.zip"), "a" * 64)

    def test_checksum_parser_rejects_missing_or_ambiguous_entries(self):
        with self.assertRaises(RuntimeError):
            module.sha256_for_asset("", "missing.zip")
        duplicate = "a" * 64 + "  package.zip\n" + "b" * 64 + "  package.zip\n"
        with self.assertRaises(RuntimeError):
            module.sha256_for_asset(duplicate, "package.zip")

    def test_find_stems_directory_in_nested_official_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / "worker.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                for name in module.REQUIRED:
                    archive.writestr(f"EngineX Package/stems/{name}", "test")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertEqual(str(module.find_stems_directory(archive)), "EngineX Package/stems")

    def test_find_stems_directory_returns_none_for_incomplete_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / "worker.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("stems/worker.py", "test")
            with zipfile.ZipFile(archive_path) as archive:
                self.assertIsNone(module.find_stems_directory(archive))

    def test_find_stems_directory_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive_path = Path(tmp) / "worker.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("../stems/worker.py", "test")
            with zipfile.ZipFile(archive_path) as archive:
                with self.assertRaises(RuntimeError):
                    module.find_stems_directory(archive)


if __name__ == "__main__":
    unittest.main()
