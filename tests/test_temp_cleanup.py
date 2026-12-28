import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from modules import utilities


class TempCleanupTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="dlc-cleanup-test-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.target = self.root / "video.mp4"
        self.target.write_bytes(b"source media")
        self.settings = SimpleNamespace(keep_frames=False)
        self.enterContext(patch.object(utilities, "modules", SimpleNamespace(globals=self.settings)))

    def test_unrelated_legacy_temp_directory_survives_cleanup(self):
        unrelated = self.root / "temp" / "video"
        unrelated.mkdir(parents=True)
        sentinel = unrelated / "important.txt"
        sentinel.write_text("keep me")

        utilities.clean_temp(str(self.target))

        self.assertTrue(sentinel.is_file())

    def test_create_does_not_adopt_unrelated_legacy_temp_directory(self):
        unrelated = self.root / "temp" / "video"
        unrelated.mkdir(parents=True)
        sentinel = unrelated / "important.txt"
        sentinel.write_text("keep me")

        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        self.assertNotEqual(owned, unrelated)
        utilities.clean_temp(str(self.target))

        self.assertTrue(sentinel.is_file())

    def test_owned_artifacts_are_removed_without_removing_source(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        (owned / "frame.png").write_bytes(b"frame")

        utilities.clean_temp(str(self.target))

        self.assertFalse(owned.exists())
        self.assertEqual(self.target.read_bytes(), b"source media")

    def test_keep_frames_retains_owned_directory(self):
        self.settings.keep_frames = True
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        (owned / "frame.png").write_bytes(b"frame")

        utilities.clean_temp(str(self.target))

        self.assertTrue((owned / "frame.png").is_file())
        self.assertEqual(Path(utilities.get_temp_directory_path(str(self.target))), owned)

    def test_same_target_reuses_directory_and_output_location(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        utilities.create_temp(str(self.target))

        self.assertEqual(Path(utilities.get_temp_directory_path(str(self.target))), owned)
        self.assertEqual(Path(utilities.get_temp_output_path(str(self.target))).parent, owned)

    def test_same_stem_with_different_extensions_has_separate_directories(self):
        other = self.root / "video.mkv"
        utilities.create_temp(str(self.target))
        utilities.create_temp(str(other))

        self.assertNotEqual(utilities.get_temp_directory_path(str(self.target)),
                            utilities.get_temp_directory_path(str(other)))

    def test_cleanup_before_create_does_not_create_files(self):
        before = set(self.root.iterdir())

        utilities.clean_temp(str(self.target))

        self.assertEqual(set(self.root.iterdir()), before)

    def test_replaced_directory_is_not_owned(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        owned.rename(self.root / "original-owned-directory")
        owned.mkdir()
        sentinel = owned / "important.txt"
        sentinel.write_text("keep me")

        utilities.clean_temp(str(self.target))

        self.assertTrue(sentinel.is_file())

    def test_link_replacing_owned_directory_does_not_delete_link_target(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        owned.rmdir()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        sentinel = elsewhere / "important.txt"
        sentinel.write_text("keep me")
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(owned), str(elsewhere)],
                           check=True, capture_output=True)
        else:
            owned.symlink_to(elsewhere, target_is_directory=True)

        utilities.clean_temp(str(self.target))

        self.assertTrue(sentinel.is_file())

    @unittest.skipUnless(os.name == "nt", "Windows directory sharing semantics")
    def test_owned_root_cannot_be_replaced_at_deletion_boundary(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        (owned / "frame.png").write_bytes(b"frame")
        replacement = self.root / "replacement"
        replacement.mkdir()
        sentinel = replacement / "important.txt"
        sentinel.write_text("keep me")
        scan = os.scandir
        attempted = False
        blocked = False

        def replace_before_scan(path):
            nonlocal attempted, blocked
            if not attempted and os.fspath(path) == str(owned):
                attempted = True
                try:
                    owned.rename(self.root / "moved-owned-directory")
                    replacement.rename(owned)
                except PermissionError:
                    blocked = True
            return scan(path)

        with patch.object(utilities.os, "scandir", side_effect=replace_before_scan):
            utilities.clean_temp(str(self.target))

        self.assertTrue(attempted)
        self.assertTrue(blocked)
        self.assertTrue(sentinel.is_file())

    def test_nested_owned_artifacts_are_removed(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        nested = owned / "face-0"
        nested.mkdir()
        (nested / "frame.png").write_bytes(b"frame")

        utilities.clean_temp(str(self.target))

        self.assertFalse(owned.exists())

    @unittest.skipUnless(os.name == "nt", "Windows directory sharing semantics")
    def test_nonempty_replacement_after_pin_release_is_not_recursively_deleted(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        (owned / "frame.png").write_bytes(b"frame")
        replacement = self.root / "replacement"
        replacement.mkdir()
        (replacement / "important.txt").write_text("keep me")
        remove = os.rmdir
        replaced = False

        def replace_before_remove(path, *args, **kwargs):
            nonlocal replaced
            if not replaced and os.fspath(path) == str(owned):
                replaced = True
                owned.rename(self.root / "moved-owned-directory")
                replacement.rename(owned)
            return remove(path, *args, **kwargs)

        with patch.object(utilities.os, "rmdir", side_effect=replace_before_remove):
            with self.assertRaises(OSError):
                utilities.clean_temp(str(self.target))

        self.assertTrue(replaced)
        self.assertTrue((owned / "important.txt").is_file())

    @unittest.skipUnless(os.name == "nt", "Windows junction semantics")
    def test_nested_junction_target_survives_cleanup(self):
        utilities.create_temp(str(self.target))
        owned = Path(utilities.get_temp_directory_path(str(self.target)))
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        sentinel = elsewhere / "important.txt"
        sentinel.write_text("keep me")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(owned / "external"), str(elsewhere)],
                       check=True, capture_output=True)

        utilities.clean_temp(str(self.target))

        self.assertFalse(owned.exists())
        self.assertTrue(sentinel.is_file())


if __name__ == "__main__":
    unittest.main()
