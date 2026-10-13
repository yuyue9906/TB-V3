import os
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET

from utils.doc_overview_design import modify_overview_design_doc
from utils.file_handler import copy_template_files, process_word_title


DOCUMENT_XML_PREFIX = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
            xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <w:body>
"""
DOCUMENT_XML_SUFFIX = """
    <w:sectPr/>
  </w:body>
</w:document>
"""


def make_docx(path, paragraph_xml, extra_parts=None):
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
        for part_name, content in (extra_parts or {}).items():
            archive.writestr(part_name, content)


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
            with open(
                os.path.join(source_dir, "xxxxx-x.x-程序自检表.xlsx"),
                "wb",
            ) as handle:
                handle.write(b"self-check-template")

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
            self.assertFalse(
                os.path.exists(
                    os.path.join(output_dir, "51215-1.3-程序自检表.xlsx")
                )
            )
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

    def test_overview_title_replaces_drawingml_text_and_header_text(self):
        with tempfile.TemporaryDirectory() as directory:
            drawing_path = os.path.join(
                directory,
                "51215-1.3-软件概要设计文档.docx",
            )
            make_docx(
                drawing_path,
                """
    <a:p><a:r><a:t>XXXXX-X.X-软件概要设计文档</a:t></a:r></a:p>""",
            )

            self.assertTrue(
                process_word_title(
                    drawing_path,
                    "51215-1.3-软件概要设计",
                )
            )
            self.assertIn(
                "51215-1.3-软件概要设计",
                read_document_xml(drawing_path),
            )

            header_path = os.path.join(
                directory,
                "header-title.docx",
            )
            make_docx(
                header_path,
                "<w:p><w:r><w:t>封面正文</w:t></w:r></w:p>",
                extra_parts={
                    "word/header1.xml": """
<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p><w:r><w:t>xxxxx-x.x-软件概要设计文档</w:t></w:r></w:p>
</w:hdr>""",
                },
            )

            self.assertTrue(
                process_word_title(
                    header_path,
                    "51215-1.3-软件概要设计",
                )
            )
            with zipfile.ZipFile(header_path, "r") as archive:
                header_xml = archive.read("word/header1.xml").decode("utf-8")
            self.assertIn("51215-1.3-软件概要设计", header_xml)

    def test_overview_body_update_preserves_replaced_cover_title(self):
        with tempfile.TemporaryDirectory() as directory:
            project_dir = os.path.join(directory, "项目1-51215-1.3")
            os.makedirs(os.path.join(project_dir, "输入文件"))
            path = os.path.join(
                project_dir,
                "输出文件-概要设计.docx",
            )
            make_docx(
                path,
                """
    <a:p><a:r><a:t>xxxxx-x.x-软件概要设计文档</a:t></a:r></a:p>""",
            )

            self.assertTrue(
                process_word_title(path, "51215-1.3-软件概要设计")
            )
            self.assertTrue(
                modify_overview_design_doc(
                    docx_path=path,
                    project_folder=project_dir,
                    folder_full_text="51215-1.3（PCB=21887-1.3）",
                )
            )

            xml = read_document_xml(path)
            self.assertIn("51215-1.3-软件概要设计", xml)
            self.assertNotIn("xxxxx-x.x-软件概要设计文档", xml)
            self.assertIn("1  项目介绍", xml)
            self.assertIn("21887-1.3", xml)


if __name__ == "__main__":
    unittest.main()
