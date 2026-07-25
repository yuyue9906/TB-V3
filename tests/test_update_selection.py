import os
import shutil
import tempfile
import unittest
import zipfile

from gui.update_dialog import UpdateDialog
from utils.backend_client import is_update_for_current_version


class DummyUpdatePackage:
    _expected_update_executable_name = UpdateDialog._expected_update_executable_name

    def __init__(self, version):
        self.update_info = {"version": version}
        self._target_exe_name = None


class UpdateSelectionTests(unittest.TestCase):
    def test_same_version_is_not_pushed(self):
        self.assertFalse(
            is_update_for_current_version(
                {"version": "TB_Auto_V4.00"}, "TB_Auto_V4.00"
            )
        )
        self.assertFalse(
            is_update_for_current_version(
                {"version": "tb_auto_v4.00"}, "TB_Auto_V4.00"
            )
        )

    def test_different_or_lower_version_is_pushed(self):
        release = {"version": "TB_Auto_V4.00"}
        self.assertTrue(is_update_for_current_version(release, "TBTool_V3.02-000"))
        self.assertTrue(is_update_for_current_version(release, "TB_Auto_V4.01"))

    def test_missing_target_version_is_not_pushed(self):
        self.assertFalse(is_update_for_current_version({}, "TB_Auto_V4.00"))
        self.assertFalse(is_update_for_current_version(None, "TB_Auto_V4.00"))

    def test_upgrade_package_selects_target_version_exe_not_legacy_alias(self):
        with tempfile.TemporaryDirectory() as directory:
            package = os.path.join(directory, "TB_Auto_V4.00.zip")
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("TB_Auto_V4.00.exe", b"new-version")
                archive.writestr("TBTool_V3.02-000.exe", b"compatibility-alias")

            dialog = DummyUpdatePackage("TB_Auto_V4.00")
            source_dir = UpdateDialog._prepare_update_source(dialog, package)
            try:
                self.assertEqual(dialog._target_exe_name, "TB_Auto_V4.00.exe")
                self.assertTrue(
                    os.path.isfile(os.path.join(source_dir, "TB_Auto_V4.00.exe"))
                )
            finally:
                shutil.rmtree(source_dir, ignore_errors=True)

    def test_unsafe_release_version_is_rejected(self):
        dialog = DummyUpdatePackage("TB_Auto_V4.00 & calc")
        with self.assertRaisesRegex(Exception, "非法字符"):
            dialog._expected_update_executable_name()


if __name__ == "__main__":
    unittest.main()
