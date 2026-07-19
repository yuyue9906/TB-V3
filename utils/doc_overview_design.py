"""
模块功能：自动填写"软件概要设计文档"中的项目信息
详细简介：
  在下载完文件并创建好项目结构后，自动填充"软件概要设计文档.docx"中的
  "项目介绍"字段（项目时间、项目号、PCB号、原程序版本），
  以及将"需求表"中的内容截图嵌入到"规格书变更"章节下方。
作者：余越
开发日期：2026-04-13
"""

import os
import re
import zipfile
import logging
from datetime import date

logger = logging.getLogger("TB_Auto")


# ================================================================
#  数据提取
# ================================================================

def extract_pcb_from_folder_text(folder_text: str) -> str:
    """
    从网页文件列表中文件夹全名提取 PCB 号。
    示例文本: '61363-1.0（PCB=21887-1.3）'
    返回: '21887-1.3'  (括号内全部内容，去掉 'PCB=' 前缀)
    """
    m = re.search(r'（PCB[=＝]([^）]{1,16})）', folder_text or '')
    if m:
        return m.group(1).strip()
    return ''


def _find_requirement_xls(input_dir: str) -> str:
    """在输入文件夹中查找命名含'需求表'的 .xls 文件，返回完整路径。"""
    if not os.path.isdir(input_dir):
        return ''
    for fname in os.listdir(input_dir):
        if fname.endswith('.xls') and '需求表' in fname:
            return os.path.join(input_dir, fname)
    return ''


def _read_requirement_sheet(xls_path: str):
    """
    读取 .xls 中名为 '需求表' 的 sheet，返回 (sheet, workbook)。
    若不存在则返回 (None, None)。
    """
    try:
        import xlrd
    except ImportError:
        logger.warning("xlrd 未安装，无法读取 .xls 需求表")
        return None, None
    wb = xlrd.open_workbook(xls_path)
    for name in wb.sheet_names():
        if '需求表' in name:
            return wb.sheet_by_name(name), wb
    return None, wb


def extract_pcb_from_xls(input_dir: str) -> str:
    """
    备选方案：从输入文件中的'需求表' .xls 文件前 6 行提取 PCB 号。
    查找 'PCB=' 或 'PCB＝' 后面的内容。
    """
    xls_path = _find_requirement_xls(input_dir)
    if not xls_path:
        return ''
    sh, _wb = _read_requirement_sheet(xls_path)
    if sh is None:
        return ''
    for r in range(min(6, sh.nrows)):
        for c in range(sh.ncols):
            val = str(sh.cell_value(r, c))
            m = re.search(r'PCB[=＝]\s*([A-Za-z0-9.\-]+)', val)
            if m:
                return m.group(1).strip()
    return ''


def extract_original_firmware_version(input_dir: str) -> str:
    """
    从输入文件中的'需求表' .xls 文件前 6 行，提取原程序版本。
    规则：以 P 开头（常见 P16S、P8S），包含至少一个 '-' 的版本字符串，
    通常位于 '基于软件' / '在...项目基础上' 之后。
    """
    xls_path = _find_requirement_xls(input_dir)
    if not xls_path:
        return ''
    sh, _wb = _read_requirement_sheet(xls_path)
    if sh is None:
        return ''
    for r in range(min(6, sh.nrows)):
        for c in range(sh.ncols):
            val = str(sh.cell_value(r, c))
            # 匹配 P 开头的版本号字符串（如 P16S200A-LT51298L20BW-IOB-1.5）
            matches = re.findall(r'(P\d+S?\d*A?-[A-Za-z0-9\-\.]+)', val)
            if matches:
                # 取最长（最完整）的那个
                return max(matches, key=len)
    return ''


def derive_project_number(project_folder: str) -> str:
    """
    从项目文件夹名推导出"项目号"（如 LT61363-1.0）。
    文件夹名格式：'项目7-立泰LT61363-1.0' 或 '项目5-SR51962-1.1-A'
    提取规则：去掉 '项目X-' 前缀与中文客户名，剩余部分即为项目号。
    """
    folder_name = os.path.basename(project_folder)
    # 去掉 '项目X-' 前缀
    rest = re.sub(r'^项目\d+-', '', folder_name)
    # 去掉开头连续中文字符（客户中文名）
    rest = re.sub(r'^[\u4e00-\u9fa5]+', '', rest)
    # 只取第一个 '-' 前面的部分，即纯项目号（如 SR51962）
    project_id = rest.strip().split('-')[0]
    return project_id


# ================================================================
#  需求表截图（规格书变更）
# ================================================================

def capture_requirement_table_image(input_dir: str, output_image_path: str) -> bool:
    """
    使用 Win32 COM 自动化打开 .xls 需求表，截取从第 1 行（产品开发需求表）
    到"配件变更"行的区域，保存为图片。
    返回 True/False 表示是否成功。
    """
    xls_path = _find_requirement_xls(input_dir)
    if not xls_path:
        logger.warning("未找到需求表 .xls 文件，跳过规格书变更截图")
        return False

    # 先确定截图区域的行范围
    sh, _wb = _read_requirement_sheet(xls_path)
    if sh is None:
        logger.warning("需求表 sheet 未找到，跳过截图")
        return False

    end_row = sh.nrows  # 默认到最后一行
    for r in range(sh.nrows):
        for c in range(sh.ncols):
            if '配件变更' in str(sh.cell_value(r, c)):
                end_row = r + 1  # 包含"配件变更"这一行
                break
        else:
            continue
        break

    # 确定列范围（产品开发需求表 标题所占的列宽做为水平范围）
    # 通常是 A~H 列 (8 列)
    max_col = min(sh.ncols, 8)

    try:
        return _com_export_range_as_image(xls_path, '需求表', end_row, max_col, output_image_path)
    except Exception as e:
        logger.warning(f"COM 截图失败: {e}，尝试 PIL 渲染备选方案")
        return _pil_render_table_image(sh, end_row, max_col, output_image_path)


def _com_export_range_as_image(xls_path: str, sheet_name: str,
                                end_row: int, max_col: int,
                                output_path: str) -> bool:
    """通过 Excel/WPS COM 自动化导出指定区域为图片。"""
    import win32com.client
    from PIL import ImageGrab
    import pythoncom
    import time

    pythoncom.CoInitialize()
    excel = None
    wb = None
    try:
        excel = win32com.client.Dispatch("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False

        wb = excel.Workbooks.Open(os.path.abspath(xls_path))
        ws = wb.Sheets(sheet_name)

        # 选定区域：第 1 行到 end_row 行，A 列到 max_col 列
        col_letter = chr(ord('A') + max_col - 1)
        range_addr = f"A1:{col_letter}{end_row}"
        rng = ws.Range(range_addr)
        rng.CopyPicture(Appearance=1, Format=2)  # xlScreen=1, xlBitmap=2

        # 短暂等待剪贴板写入
        time.sleep(0.5)

        img = ImageGrab.grabclipboard()
        if img is not None:
            img.save(output_path)
            logger.info(f"✅ 需求表截图已保存: {output_path}")
            return True
        else:
            logger.warning("剪贴板中未获取到图片")
            return False
    except Exception as e:
        logger.error(f"Excel COM 导出图片失败: {e}")
        return False
    finally:
        try:
            if wb:
                wb.Close(False)
            if excel:
                excel.Quit()
        except Exception:
            pass
        pythoncom.CoUninitialize()


def _pil_render_table_image(sh, end_row: int, max_col: int, output_path: str) -> bool:
    """
    备选方案：用 PIL 简易渲染表格为图片。
    不保证格式完美，但能保证基本可读性。
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        logger.warning("PIL 未安装，无法渲染表格图片")
        return False

    cell_w, cell_h = 120, 28
    font_size = 12
    try:
        font = ImageFont.truetype("simsun.ttc", font_size)
    except Exception:
        try:
            font = ImageFont.truetype("msyh.ttc", font_size)
        except Exception:
            font = ImageFont.load_default()

    img_w = cell_w * max_col + 2
    img_h = cell_h * end_row + 2
    img = Image.new("RGB", (img_w, img_h), "white")
    draw = ImageDraw.Draw(img)

    for r in range(end_row):
        for c in range(max_col):
            x0, y0 = c * cell_w, r * cell_h
            x1, y1 = x0 + cell_w, y0 + cell_h
            draw.rectangle([x0, y0, x1, y1], outline="black")
            val = str(sh.cell_value(r, c))
            if val:
                # 截断过长文本
                display = val[:12] + ".." if len(val) > 14 else val
                draw.text((x0 + 4, y0 + 6), display, fill="black", font=font)

    img.save(output_path)
    logger.info(f"✅ PIL 渲染需求表截图已保存: {output_path}")
    return True


# ================================================================
#  DOCX 写入（底层 XML 操作）
# ================================================================

def _build_heading_xml(text: str, level: int = 1) -> str:
    """构造一级/二级标题段落 XML。"""
    size = 32 if level == 1 else 28  # 半点单位，32=16pt，28=14pt
    return (
        f'<w:p><w:pPr>'
        f'<w:pStyle w:val="Heading{level}"/>'
        f'<w:spacing w:before="240" w:after="120" w:line="360" w:lineRule="auto"/>'
        f'</w:pPr>'
        f'<w:r><w:rPr>'
        f'<w:rFonts w:hint="eastAsia" w:ascii="宋体" w:hAnsi="宋体" w:eastAsia="宋体"/>'
        f'<w:b/><w:bCs/>'
        f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
        f'</w:rPr>'
        f'<w:t>{_xml_escape(text)}</w:t></w:r></w:p>'
    )


def _build_text_paragraph_xml(text: str, bold_label: str = '') -> str:
    """
    构造普通文本段落 XML。
    如果提供了 bold_label，则 bold_label 部分会加粗，后跟 text。
    """
    runs = ''
    if bold_label:
        runs += (
            '<w:r><w:rPr>'
            '<w:rFonts w:hint="eastAsia" w:ascii="宋体" w:hAnsi="宋体" w:eastAsia="宋体"/>'
            '<w:b/><w:bCs/>'
            '<w:sz w:val="24"/><w:szCs w:val="24"/>'
            '</w:rPr>'
            f'<w:t xml:space="preserve">{_xml_escape(bold_label)}</w:t></w:r>'
        )
    runs += (
        '<w:r><w:rPr>'
        '<w:rFonts w:hint="eastAsia" w:ascii="宋体" w:hAnsi="宋体" w:eastAsia="宋体"/>'
        '<w:sz w:val="24"/><w:szCs w:val="24"/>'
        '</w:rPr>'
        f'<w:t xml:space="preserve">{_xml_escape(text)}</w:t></w:r>'
    )
    return (
        '<w:p><w:pPr>'
        '<w:spacing w:before="60" w:after="60" w:line="360" w:lineRule="auto"/>'
        '<w:ind w:firstLine="480"/>'
        '</w:pPr>'
        f'{runs}</w:p>'
    )


def _build_image_paragraph_xml(rId: str, width_emu: int, height_emu: int, img_id: int = 100) -> str:
    """构造内联图片段落 XML。"""
    return (
        f'<w:p><w:pPr>'
        f'<w:spacing w:before="120" w:after="120"/>'
        f'<w:jc w:val="center"/>'
        f'</w:pPr>'
        f'<w:r><w:drawing>'
        f'<wp:inline distT="0" distB="0" distL="0" distR="0" '
        f'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
        f'<wp:extent cx="{width_emu}" cy="{height_emu}"/>'
        f'<wp:effectExtent l="0" t="0" r="0" b="0"/>'
        f'<wp:docPr id="{img_id}" name="RequirementTable"/>'
        f'<wp:cNvGraphicFramePr>'
        f'<a:graphicFrameLocks xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" noChangeAspect="1"/>'
        f'</wp:cNvGraphicFramePr>'
        f'<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f'<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
        f'<pic:nvPicPr><pic:cNvPr id="{img_id}" name="RequirementTable"/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{rId}" '
        f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>'
        f'<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{width_emu}" cy="{height_emu}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        f'</pic:pic></a:graphicData></a:graphic>'
        f'</wp:inline></w:drawing></w:r></w:p>'
    )


def _xml_escape(text: str) -> str:
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _empty_paragraph_xml() -> str:
    return '<w:p><w:pPr><w:spacing w:line="360" w:lineRule="auto"/></w:pPr></w:p>'


# ================================================================
#  主入口
# ================================================================

def modify_overview_design_doc(
    docx_path: str,
    project_folder: str,
    folder_full_text: str = '',
):
    """
    修改"软件概要设计文档.docx"的项目介绍与规格书变更章节。

    参数:
        docx_path       : 输出文件中的文档完整路径
        project_folder  : 项目主文件夹路径（用于定位输入文件）
        folder_full_text: 网页上文件夹的完整原始文本（含 PCB 括号），用于提取 PCB 号
    """
    if not os.path.isfile(docx_path):
        logger.error(f"概要设计文档不存在: {docx_path}")
        return False

    input_dir = os.path.join(project_folder, "输入文件")

    # ---------- 1. 项目时间 ----------
    today = date.today()
    project_date = f"{today.year}年{today.month}月{today.day}日"

    # ---------- 2. 项目号 ----------
    project_number = derive_project_number(project_folder)

    # ---------- 3. PCB 号 ----------
    pcb_number = extract_pcb_from_folder_text(folder_full_text)
    if not pcb_number:
        logger.info("从文件夹文本未提取到 PCB 号，尝试从需求表中读取...")
        pcb_number = extract_pcb_from_xls(input_dir)
    if not pcb_number:
        pcb_number = "（未识别）"

    # ---------- 4. 原程序版本（开发）----------
    original_firmware = extract_original_firmware_version(input_dir)
    if not original_firmware:
        original_firmware = "（未识别）"

    logger.info(
        f"概要设计文档填充信息 -> 项目时间: {project_date}, 项目号: {project_number}, "
        f"PCB号: {pcb_number}, 原程序版本: {original_firmware}"
    )

    # ---------- 5. 规格书变更截图 ----------
    table_img_path = os.path.join(project_folder, "输出文件", "_requirement_table.png")
    has_table_image = capture_requirement_table_image(input_dir, table_img_path)

    # ---------- 写入 DOCX ----------
    try:
        return _inject_content_into_docx(
            docx_path,
            project_date=project_date,
            project_number=project_number,
            pcb_number=pcb_number,
            original_firmware=original_firmware,
            table_image_path=table_img_path if has_table_image else None,
        )
    except Exception as e:
        logger.error(f"写入概要设计文档失败: {e}")
        return False


def _inject_content_into_docx(
    docx_path: str,
    project_date: str,
    project_number: str,
    pcb_number: str,
    original_firmware: str,
    table_image_path: str = None,
) -> bool:
    """
    通过直接操作 DOCX 内部 XML 来插入项目介绍和规格书变更内容。
    在 </w:body> 之前插入新的段落。
    """
    if not zipfile.is_zipfile(docx_path):
        logger.error(f"文件不是合法的 DOCX(ZIP) 格式: {docx_path}")
        return False

    # ---------- 构造要插入的 XML 片段 ----------
    new_paragraphs = []

    # 空行
    new_paragraphs.append(_empty_paragraph_xml())

    # 1 项目介绍
    new_paragraphs.append(_build_heading_xml("1  项目介绍", level=1))
    new_paragraphs.append(_build_text_paragraph_xml(project_date, bold_label="项目时间："))
    new_paragraphs.append(_build_text_paragraph_xml(project_number, bold_label="项目号："))
    new_paragraphs.append(_build_text_paragraph_xml(pcb_number, bold_label="PCB 号："))
    new_paragraphs.append(_build_text_paragraph_xml(original_firmware, bold_label="原程序版本（开发）：   "))

    # 空行
    new_paragraphs.append(_empty_paragraph_xml())

    # 2 规格书变更
    new_paragraphs.append(_build_heading_xml("2  规格书变更", level=1))

    # 需求表截图将在写入时单独处理（需要添加 relationship 和嵌入图片文件）
    xml_to_insert = ''.join(new_paragraphs)

    # ---------- 读取、修改并写回 DOCX ----------
    item_dict = {}
    with zipfile.ZipFile(docx_path, 'r') as zin:
        for item in zin.infolist():
            item_dict[item.filename] = zin.read(item.filename)

    # 修改 document.xml：在 </w:body> 前追加
    doc_xml = item_dict['word/document.xml'].decode('utf-8')

    # 如果有表格截图，需要嵌入图片并添加 relationship
    img_xml = ''
    img_rId = ''
    if table_image_path and os.path.exists(table_image_path):
        # 读取图片尺寸
        try:
            from PIL import Image
            with Image.open(table_image_path) as img:
                img_w_px, img_h_px = img.size
        except Exception:
            img_w_px, img_h_px = 800, 600

        # 将图片按页面宽度缩放（A4 页面正文宽约 15.8cm ≈ 5670000 EMU）
        max_width_emu = 5670000
        scale = max_width_emu / (img_w_px * 9525) if img_w_px > 0 else 1
        if scale > 1:
            scale = 1
        width_emu = int(img_w_px * 9525 * scale)
        height_emu = int(img_h_px * 9525 * scale)

        # 确定新的 rId
        rels_xml = item_dict.get('word/_rels/document.xml.rels', b'').decode('utf-8')
        existing_ids = re.findall(r'Id="(rId\d+)"', rels_xml)
        max_id = max((int(rid.replace('rId', '')) for rid in existing_ids), default=0)
        img_rId = f"rId{max_id + 1}"

        # 添加图片文件到 docx
        img_internal_path = 'word/media/requirement_table.png'
        with open(table_image_path, 'rb') as f:
            item_dict[img_internal_path] = f.read()

        # 更新 relationship
        new_rel = f'<Relationship Id="{img_rId}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/requirement_table.png"/>'
        rels_xml = rels_xml.replace('</Relationships>', f'{new_rel}</Relationships>')
        item_dict['word/_rels/document.xml.rels'] = rels_xml.encode('utf-8')

        # 更新 [Content_Types].xml 确保 png 类型注册
        ct_xml = item_dict.get('[Content_Types].xml', b'').decode('utf-8')
        if 'Extension="png"' not in ct_xml:
            ct_xml = ct_xml.replace('</Types>', '<Default Extension="png" ContentType="image/png"/></Types>')
            item_dict['[Content_Types].xml'] = ct_xml.encode('utf-8')

        img_xml = _build_image_paragraph_xml(img_rId, width_emu, height_emu)

    # 在 </w:body> 前插入所有新内容
    insert_content = xml_to_insert + img_xml
    doc_xml = doc_xml.replace('</w:body>', f'{insert_content}</w:body>')
    item_dict['word/document.xml'] = doc_xml.encode('utf-8')

    # 写回 docx
    # 确保文件可写（shutil.copy2 会保留源文件只读属性，导致写回失败）
    import stat
    current_mode = os.stat(docx_path).st_mode
    if not (current_mode & stat.S_IWRITE):
        os.chmod(docx_path, current_mode | stat.S_IWRITE)
        logger.info(f"已移除文件只读属性: {os.path.basename(docx_path)}")
    with zipfile.ZipFile(docx_path, 'w', zipfile.ZIP_DEFLATED) as zout:
        for filename, content in item_dict.items():
            zout.writestr(filename, content)

    logger.info(f"✅ 概要设计文档已更新: {os.path.basename(docx_path)}")

    # 清理临时截图文件
    if table_image_path and os.path.exists(table_image_path):
        try:
            os.remove(table_image_path)
        except Exception:
            pass

    return True
