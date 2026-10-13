import os
import unittest


class BuildReleaseScriptTests(unittest.TestCase):
    def test_playwright_version_is_pinned_and_chromium_is_packaged(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "requirements.txt"), encoding="utf-8") as handle:
            requirements = handle.read()
        with open(os.path.join(root, "build_lite.ps1"), encoding="utf-8") as handle:
            script = handle.read()

        self.assertIn("playwright==1.61.0", requirements)
        self.assertIn('$playwrightVersion = "1.61.0"', script)
        self.assertIn("playwright install chromium", script)

    def test_release_zip_contains_only_current_top_level_executable(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(
            os.path.join(root, "build_lite.ps1"),
            encoding="utf-8",
        ) as handle:
            script = handle.read()

        for legacy_name in (
            "TB_Auto_Assistant_Lite.exe",
            "TBTool_V3.01-000.exe",
            "TBTool_V3.02-000.exe",
            "V4.00-000.exe",
        ):
            self.assertNotIn(legacy_name, script)

        self.assertIn('Get-ChildItem -LiteralPath $dist_path', script)
        self.assertIn('$_.Name -ne "$app_name.exe"', script)
        self.assertIn(
            'Compress-Archive -Path "$dist_path\\*"',
            script,
        )


if __name__ == "__main__":
    unittest.main()
