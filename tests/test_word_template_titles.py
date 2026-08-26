import os
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

from utils.file_handler import copy_template_files, process_word_title


DOCUMENT_XML_PREFIX = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
"""
DOCUMENT_XML_SUFFIX = """
    <w:sectPr/>
  </w:body>
</w:document>
"""


def make_docx(path, paragraph_xml):
    document_xml = (
        DOCUMENT_XML_PREFIX
        + paragraph_xml
        + DOCUMENT_XML_SUFFIX
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="xml" ContentType="application/xml"/>
</Types>""",
        )
        archive.writestr("word/document.xml", document_xml)


def read_document_xml(path):
    with zipfile.ZipFile(path, "r") as archive:
        content = archive.read("word/document.xml")
    ET.fromstring(content)
    return content.decode("utf-8")


class WordTemplateTitleTests(unittest.TestCase):
    def test_template_copy_renames_files_and_updates_both_cover_titles(self):
        with tempfile.TemporaryDirectory() as directory:
            source_dir = os.path.join(directory, "BMSAutoProSourceFile")
            project_dir = os.path.join(directory, "项目1-51215-1.3")
            output_dir = os.path.join(project_dir, "输出文件")
            os.makedirs(source_dir)
            os.makedirs(output_dir)

            make_docx(
                os.path.join(
                    source_dir,
                    "xxxxx-x.x-软件调试报告.docx",
                ),
                """
    <w:p><w:r><w:t>XXXXX-X.X-软件调试报告</w:t></w:r></w:p>""",
            )
            make_docx(
                os.path.join(
                    source_dir,
                    "xxxxx-x.x-软件概要设计文档.docx",
                ),
                """
    <w:p><w:r><w:t>XXXXX-X.X-软件概要设计</w:t></w:r></w:p>""",
            )

            self.assertTrue(
                copy_template_files(directory, project_dir, "51215-1.3")
            )

            debug_path = os.path.join(
                output_dir,
                "51215-1.3-000-软件调试报告.docx",
            )
            overview_path = os.path.join(
                output_dir,
                "51215-1.3-软件概要设计文档.docx",
            )
            self.assertTrue(os.path.isfile(debug_path))
            self.assertTrue(os.path.isfile(overview_path))
            self.assertIn(
                "51215-1.3-软件调试报告",
                read_document_xml(debug_path),
            )
            self.assertNotIn(
                "51215-1.3-000-软件调试报告",
                read_document_xml(debug_path),
            )
            overview_xml = read_document_xml(overview_path)
            self.assertIn("51215-1.3-软件概要设计", overview_xml)
            self.assertNotIn("51215-1.3-软件概要设计文档", overview_xml)

    def test_temporary_package_debug_report_appends_initial_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            source_dir = os.path.join(directory, "BMSAutoProSourceFile")
            project_dir = os.path.join(directory, "项目1-42018-1.3-D")
            output_dir = os.path.join(project_dir, "输出文件")
            os.makedirs(source_dir)
            os.makedirs(output_dir)

            make_docx(
                os.path.join(
                    source_dir,
                    "xxxxx-x.x-软件调试报告.docx",
                ),
                """
    <w:p><w:r><w:t>xxxxx-x.x-软件调试报告</w:t></w:r></w:p>""",
            )

            self.assertTrue(
                copy_template_files(directory, project_dir, "42018-1.3-D")
            )

            debug_path = os.path.join(
                output_dir,
                "42018-1.3-D-000-软件调试报告.docx",
            )
            self.assertTrue(os.path.isfile(debug_path))
            self.assertIn(
                "42018-1.3-D-软件调试报告",
                read_document_xml(debug_path),
            )
            self.assertNotIn(
                "42018-1.3-D-000-软件调试报告",
                read_document_xml(debug_path),
            )

    def test_debug_report_replaces_uppercase_placeholder_across_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "51215-1.3-软件调试报告.docx")
            make_docx(
                path,
                """
    <w:p>
      <w:r><w:rPr><w:b/></w:rPr><w:t>XXXXX-X.</w:t></w:r>
      <w:r><w:t>X-软件调试</w:t></w:r>
      <w:r><w:t>报告</w:t></w:r>
    </w:p>""",
            )

            self.assertTrue(
                process_word_title(path, "51215-1.3-软件调试报告")
            )

            xml = read_document_xml(path)
            self.assertIn("51215-1.3-软件调试报告", xml)
            self.assertNotIn("XXXXX-X.", xml)
            self.assertIn("<w:rPr><w:b/></w:rPr>", xml)

    def test_overview_title_drops_document_suffix(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(
                directory,
                "51215-1.3-软件概要设计文档.docx",
            )
            make_docx(
                path,
                """
    <w:p>
      <w:r><w:t>xxxxx-x.x-软件概要设计文档</w:t></w:r>
    </w:p>""",
            )

            self.assertTrue(
                process_word_title(path, "51215-1.3-软件概要设计")
            )

            xml = read_document_xml(path)
            self.assertIn("51215-1.3-软件概要设计", xml)
            self.assertNotIn("51215-1.3-软件概要设计文档", xml)

    def test_missing_placeholder_keeps_document_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "51215-1.3-软件调试报告.docx")
            make_docx(
                path,
                """
    <w:p><w:r><w:t>已经修改过的标题</w:t></w:r></w:p>""",
            )
            with open(path, "rb") as handle:
                before = handle.read()

            self.assertFalse(
                process_word_title(path, "51215-1.3-软件调试报告")
            )

            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), before)


if __name__ == "__main__":
    unittest.main()
