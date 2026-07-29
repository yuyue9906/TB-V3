import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from openpyxl import Workbook, load_workbook

from utils.file_handler import (
    extract_chinese_name_and_rename,
    fill_customer_chinese_name_to_svn_table,
)


class CustomerChineseNameFillTests(unittest.TestCase):
    def test_fills_cell_to_the_right_of_customer_chinese_name_label(self):
        with tempfile.TemporaryDirectory() as project_folder:
            output_dir = os.path.join(project_folder, "输出文件")
            os.makedirs(output_dir)
            workbook_path = os.path.join(
                output_dir,
                "31734-1.8-G-SVN路径&软件变更说明.xlsx",
            )

            workbook = Workbook()
            worksheet = workbook.active
            worksheet["B4"] = "客户中文名："
            worksheet.merge_cells("C4:E4")
            workbook.save(workbook_path)
            workbook.close()

            self.assertTrue(
                fill_customer_chinese_name_to_svn_table(
                    project_folder,
                    "元亨",
                )
            )

            workbook = load_workbook(workbook_path)
            self.assertEqual(workbook.active["C4"].value, "元亨")
            workbook.close()

    def test_returns_false_when_svn_table_has_no_target_label(self):
        with tempfile.TemporaryDirectory() as project_folder:
            output_dir = os.path.join(project_folder, "输出文件")
            os.makedirs(output_dir)
            workbook_path = os.path.join(
                output_dir,
                "31734-1.8-G-SVN路径&软件变更说明.xlsx",
            )

            workbook = Workbook()
            workbook.active["A1"] = "其他字段"
            workbook.save(workbook_path)
            workbook.close()

            self.assertFalse(
                fill_customer_chinese_name_to_svn_table(
                    project_folder,
                    "元亨",
                )
            )

    @patch("utils.file_handler.fill_customer_chinese_name_to_svn_table")
    @patch(
        "utils.file_handler._extract_customer_name_from_ocr_result",
        return_value="元亨",
    )
    @patch("utils.file_handler.RapidOCR")
    @patch("utils.file_handler.fitz.open")
    def test_ocr_match_fills_svn_table_before_renaming_folder(
        self,
        open_pdf,
        rapid_ocr,
        _extract_name,
        fill_svn_table,
    ):
        with tempfile.TemporaryDirectory() as base_dir:
            project_folder = os.path.join(base_dir, "项目1-YH31734-1.8-G")
            input_dir = os.path.join(project_folder, "输入文件")
            os.makedirs(input_dir)
            with open(os.path.join(input_dir, "YH规格确认书.pdf"), "wb"):
                pass

            pdf_document = MagicMock()
            pdf_document.__len__.return_value = 1
            pdf_document.__getitem__.return_value.get_pixmap.return_value.tobytes.return_value = b"png"
            open_pdf.return_value = pdf_document
            rapid_ocr.return_value.return_value = ([["box", "text", 1.0]], None)

            renamed_folder = extract_chinese_name_and_rename(
                project_folder,
                "YH",
            )

            fill_svn_table.assert_called_once_with(project_folder, "元亨")
            self.assertEqual(
                os.path.basename(renamed_folder),
                "项目1-元亨YH31734-1.8-G",
            )


if __name__ == "__main__":
    unittest.main()
