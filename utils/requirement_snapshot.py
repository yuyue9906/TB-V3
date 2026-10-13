"""Insert the requirement-table snapshot into the debug report."""
import os
import tempfile
from pathlib import Path


def _export_requirement_range(xls_path: str, image_path: str) -> tuple[int, bool]:
    import win32com.client

    excel = win32com.client.DispatchEx("Excel.Application")
    excel.Visible = False
    workbook = excel.Workbooks.Open(os.path.abspath(xls_path), ReadOnly=True)
    try:
        target = None
        for sheet in workbook.Worksheets:
            used = sheet.UsedRange
            for row in range(1, used.Rows.Count + 1):
                for col in range(1, used.Columns.Count + 1):
                    value = str(sheet.Cells(row, col).Value or "")
                    if "配件变更" in value:
                        target = (sheet, used, row, col)
                        break
                if target:
                    break
            if target:
                break
        if not target:
            raise ValueError("需求表中未找到“配件变更”行")
        sheet, used, end_row, _ = target
        start_row = used.Row
        start_col = used.Column
        end_col = used.Column + used.Columns.Count - 1
        capture = sheet.Range(sheet.Cells(start_row, start_col), sheet.Cells(end_row, end_col))
        # Count only non-empty cells in the “需求描述” column below its header.
        description_header = None
        for row in range(start_row, end_row + 1):
            for col in range(start_col, end_col + 1):
                value = str(sheet.Cells(row, col).Value or "").replace(" ", "")
                if value == "需求描述":
                    description_header = (row, col)
                    break
            if description_header:
                break
        if not description_header:
            raise ValueError("需求表中未找到“需求描述”列")
        header_row, description_col = description_header
        count = sum(
            1
            for row in range(header_row + 1, end_row)
            if str(sheet.Cells(row, description_col).Value or "").strip()
        )
        capture.CopyPicture(Appearance=1, Format=2)
        chart = sheet.ChartObjects().Add(0, 0, capture.Width, capture.Height)
        chart.Chart.Paste()
        chart.Chart.Export(os.path.abspath(image_path), "PNG")
        chart.Delete()
        return max(0, count), True
    finally:
        workbook.Close(False)
        excel.Quit()


def update_debug_report(requirement_path: str, report_path: str) -> bool:
    from docx import Document
    from docx.shared import Inches

    with tempfile.TemporaryDirectory() as temp_dir:
        image_path = os.path.join(temp_dir, "requirements.png")
        count, _ = _export_requirement_range(requirement_path, image_path)
        document = Document(report_path)
        marker = next((p for p in document.paragraphs if "XX" in p.text), None)
        if marker is None:
            raise ValueError("调试报告中未找到总体需求数量占位文字")
        for run in marker.runs:
            if "XX" in run.text:
                run.text = run.text.replace("XX", str(count))
        following = marker._p.getnext()
        if following is not None and following.xpath('.//wp:inline'):
            following.getparent().remove(following)
        new_p = marker.insert_paragraph_before("")
        marker._p.addnext(new_p._p)
        new_p.add_run().add_picture(image_path, width=Inches(6.5))
        document.save(report_path)
    return True
