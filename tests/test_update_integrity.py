import hashlib
import os
import tempfile
import unittest
import zipfile

from utils.update_integrity import (
    extract_upgrade_zip,
    safe_upgrade_download_path,
    verify_file_sha256,
    verify_or_remove_upgrade,
)
from gui.update_dialog import UpdateDialog


class DummyControl:
    def __init__(self):
        self.value = None

    def setValue(self, value):
        self.value = value

    def setText(self, value):
        self.value = value

    def setEnabled(self, value):
        self.value = value


class DummyUpdateDialog:
    def __init__(self, update_info):
        self.update_info = update_info
        self.progress_bar = DummyControl()
        self.progress_text = DummyControl()
        self.btn_update = DummyControl()
        self.btn_skip = DummyControl()
        self.events = []
        self.errors = []
        self.prepared = False
        self.launched = False
        self._downloaded_path = None

    def _download_duration_ms(self):
        return 10

    def _report_event(self, *args, **kwargs):
        self.events.append((args, kwargs))

    def _report_error(self, *args, **kwargs):
        self.errors.append((args, kwargs))

    def _prepare_update_source(self, path):
        self.prepared = True
        return os.path.dirname(path)

    def _launch_updater_and_restart(self, source_dir):
        self.launched = True


class UpdateIntegrityTests(unittest.TestCase):
    def test_encoded_windows_separators_cannot_escape_download_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            for url in (
                "https://example.test/files/%2e%2e%5coutside.zip",
                "https://example.test/files/C%3a%5coutside.zip",
            ):
                result = safe_upgrade_download_path(url, directory)
                self.assertEqual(os.path.commonpath([directory, result]), directory)
                self.assertEqual(os.path.basename(result), "outside.zip")

    def test_non_http_upgrade_url_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                safe_upgrade_download_path("file:///tmp/update.zip", directory)

    def test_zip_traversal_and_backslash_traversal_are_rejected(self):
        for member in ("../outside.exe", "..\\outside.exe"):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as directory:
                package = os.path.join(directory, "upgrade.zip")
                destination = os.path.join(directory, "extract")
                with zipfile.ZipFile(package, "w") as archive:
                    archive.writestr(member, b"malicious")
                with self.assertRaises(ValueError):
                    extract_upgrade_zip(package, destination)
                self.assertFalse(os.path.exists(os.path.join(directory, "outside.exe")))

    def test_safe_nested_zip_extracts_inside_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            destination = os.path.join(directory, "extract")
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("release/TBTool.exe", b"binary")
            extract_upgrade_zip(package, destination)
            self.assertTrue(os.path.isfile(os.path.join(destination, "release", "TBTool.exe")))

    def test_matching_sha256_is_verified_with_streaming_reader(self):
        content = (b"tb-v3-upgrade-content" * 100000) + b"tail"
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            with open(package, "wb") as handle:
                handle.write(content)
            expected = hashlib.sha256(content).hexdigest().upper()
            result = verify_file_sha256(package, expected)
            self.assertTrue(result.provided)
            self.assertTrue(result.verified)

    def test_mismatched_sha256_is_not_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            with open(package, "wb") as handle:
                handle.write(b"tampered")
            result = verify_file_sha256(package, "0" * 64)
            self.assertTrue(result.provided)
            self.assertFalse(result.verified)

    def test_mismatched_package_is_deleted_before_install_can_continue(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            with open(package, "wb") as handle:
                handle.write(b"tampered")
            with self.assertRaises(ValueError):
                verify_or_remove_upgrade(package, "0" * 64)
            self.assertFalse(os.path.exists(package))

    def test_missing_sha256_remains_backward_compatible_but_unverified(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            with open(package, "wb") as handle:
                handle.write(b"legacy")
            result = verify_file_sha256(package, "")
            self.assertFalse(result.provided)
            self.assertFalse(result.verified)

    def test_invalid_sha256_format_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            with open(package, "wb") as handle:
                handle.write(b"upgrade")
            with self.assertRaises(ValueError):
                verify_or_remove_upgrade(package, "not-a-sha256")
            self.assertFalse(os.path.exists(package))

    def test_dialog_mismatch_deletes_file_reports_failure_and_never_launches(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            with open(package, "wb") as handle:
                handle.write(b"tampered")
            dialog = DummyUpdateDialog({"version": "v2", "sha256": "0" * 64})
            UpdateDialog._on_download_finished(dialog, package)
            self.assertFalse(os.path.exists(package))
            self.assertFalse(dialog.prepared)
            self.assertFalse(dialog.launched)
            self.assertEqual(dialog.events[0][0][0], "update_download_failed")
            self.assertFalse(dialog.events[0][1]["metadata"]["verified"])
            self.assertEqual(dialog.errors[0][0][1], "UPDATE_INTEGRITY_CHECK_FAILED")

    def test_dialog_legacy_response_continues_and_records_unverified(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "upgrade.zip")
            with open(package, "wb") as handle:
                handle.write(b"legacy-package")
            dialog = DummyUpdateDialog({"version": "legacy-v2"})
            UpdateDialog._on_download_finished(dialog, package)
            self.assertTrue(os.path.exists(package))
            self.assertTrue(dialog.prepared)
            self.assertTrue(dialog.launched)
            self.assertEqual(dialog.events[0][0][0], "update_downloaded")
            metadata = dialog.events[0][1]["metadata"]
            self.assertFalse(metadata["verified"])
            self.assertFalse(metadata["sha256_provided"])


if __name__ == "__main__":
    unittest.main()
