import os
import re
import zipfile
import logging
import html
import tempfile

logger = logging.getLogger("TB_Auto")

try:
    import fitz
    from rapidocr_onnxruntime import RapidOCR
    from pypinyin import pinyin, Style
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False
    logger.warning("⚠️ 未安装 PyMuPDF, rapidocr_onnxruntime 或 pypinyin，PDF 客户名称提取功能将不可用。")

def get_existing_project_versions(base_path: str) -> set:
    """
    扫描目标保存路径下现有的项目文件夹，提取出其中包含的项目版本号。
    返回一个包含版本号的集合 (set)，用于查重。
    """
    existing_versions = set()
    if not os.path.exists(base_path):
        return existing_versions
        
    # 匹配规则：以“项目”开头，后面跟着序号、横杠、客户名(可选)，最后是版本号
    # 示例格式：项目1-XXX_61056-1.0-A 或者 项目2-61056-1.0-A
    # 因为我们在创建时用的是：项目{x}-{customer_name}{project_version}
    # 为了更稳定地提取版本号，我们可以通过项目名的特征来反向提取。
    # 假设版本号特征为：数字+横杠+数字+字母 (如 61056-1.0-A)
    # 我们用一个稍微宽松的正则来抓取类似版本号的字符串
    version_pattern = re.compile(r'([A-Z0-9.-]+)$')
    
    for item in os.listdir(base_path):
        item_path = os.path.join(base_path, item)
        if os.path.isdir(item_path) and item.startswith("项目"):
            match = version_pattern.search(item)
            if match:
                # 提取出的版本号
                version = match.group(1)
                # 因为我们的命名规则是 {customer_name}{project_version}，连在一起没有分隔符
                # 这会导致反向解析困难。为了准确查重，我们在下文优化文件夹命名方式，增加一个下划线分隔符
                pass

    # 优化后的扫描逻辑（配合优化后的命名规则：项目x-客户名_版本号）
    # 只要文件夹名包含特定的版本号模式，就将其提取出来。
    # 更简单可靠的做法是：直接返回所有文件夹名组成的字符串列表，让调用方去进行子串匹配。
    return set(os.listdir(base_path))

def create_project_folder(base_path: str, customer_name: str, project_version: str) -> str:
    """
    在指定的基准路径下创建一个“项目文件夹”。
    命名规则：项目x-客户名_版本号
    """
    if not os.path.exists(base_path):
        os.makedirs(base_path)

    # 查找现有的最大项目序号 x
    max_x = 0
    pattern = re.compile(r'^项目(\d+)-')
    
    for item in os.listdir(base_path):
        item_path = os.path.join(base_path, item)
        if os.path.isdir(item_path):
            match = pattern.match(item)
            if match:
                current_x = int(match.group(1))
                if current_x > max_x:
                    max_x = current_x

    # 新的项目序号
    new_x = max_x + 1
    
    # 优化命名规则：增加下划线分隔符，方便人眼阅读和后续解析
    # 示例：项目1-XXX_61056-1.0-A
    if customer_name and project_version:
        folder_name = f"项目{new_x}-{customer_name}{project_version}"
    elif project_version:
        folder_name = f"项目{new_x}-{project_version}"
    else:
        folder_name = f"项目{new_x}-项目文件夹"

    full_path = os.path.join(base_path, folder_name)
    
    if not os.path.exists(full_path):
        os.makedirs(full_path)
        
    return full_path

def create_project_subfolders(project_folder_path: str):
    """
    在项目主文件夹内创建指定的标准子文件夹结构：
    参考工程、工程文件、输出文件、输入文件
    """
    subfolders = ["参考工程", "工程文件", "输出文件", "输入文件"]
    
    for folder in subfolders:
        subfolder_path = os.path.join(project_folder_path, folder)
        if not os.path.exists(subfolder_path):
            os.makedirs(subfolder_path)
            
    return True

_WORD_PARAGRAPH_PATTERN = re.compile(
    r"<(?:w|a):p\b[^>]*>.*?</(?:w|a):p>",
    re.DOTALL,
)
_WORD_TEXT_PATTERN = re.compile(
    r"(<(?:w|a):t\b[^>]*>)(.*?)(</(?:w|a):t>)",
    re.DOTALL,
)

_DEBUG_REPORT_TITLE_PATTERN = (
    r"xxxxx\s*[-\uFF0D\u2013]\s*x\s*[.\uFF0E]\s*x"
    r"\s*[-\uFF0D\u2013]\s*软件调试报告"
)
_OVERVIEW_TITLE_PATTERN = (
    r"xxxxx\s*[-\uFF0D\u2013]\s*x\s*[.\uFF0E]\s*x"
    r"\s*[-\uFF0D\u2013]\s*软件概要设计(?:文档)?"
)


def _replace_word_paragraph_text(xml_text, placeholder_patterns, new_title):
    """
    在单个 Word 段落的可见文本中替换一次标题占位符。

    Word/WPS 常把一个标题拆到多个 w:t 节点中。这里保留所有段落、
    run 和格式标签，把新标题写入命中范围的第一个文本节点，并清空
    其余被占位符覆盖的文本，避免直接跨 XML 标签替换破坏文档结构。
    """
    replacement_xml = html.escape(new_title, quote=False)

    for paragraph_match in _WORD_PARAGRAPH_PATTERN.finditer(xml_text):
        paragraph_xml = paragraph_match.group(0)
        text_matches = list(_WORD_TEXT_PATTERN.finditer(paragraph_xml))
        if not text_matches:
            continue

        text_values = [
            html.unescape(text_match.group(2))
            for text_match in text_matches
        ]
        visible_text = "".join(text_values)
        title_match = None
        for placeholder_pattern in placeholder_patterns:
            title_match = re.search(
                placeholder_pattern,
                visible_text,
                flags=re.IGNORECASE,
            )
            if title_match is not None:
                break
        if title_match is None:
            continue

        match_start, match_end = title_match.span()
        rebuilt = []
        last_xml_index = 0
        visible_index = 0
        replacement_inserted = False

        for text_match, text_value in zip(text_matches, text_values):
            node_start = visible_index
            node_end = node_start + len(text_value)
            visible_index = node_end

            rebuilt.append(paragraph_xml[last_xml_index:text_match.start(2)])
            if node_end <= match_start or node_start >= match_end:
                rebuilt.append(text_match.group(2))
            else:
                local_start = max(0, match_start - node_start)
                local_end = min(len(text_value), match_end - node_start)
                prefix = text_value[:local_start]
                suffix = text_value[local_end:]
                node_replacement = html.escape(prefix, quote=False)
                if not replacement_inserted:
                    node_replacement += replacement_xml
                    replacement_inserted = True
                node_replacement += html.escape(suffix, quote=False)
                rebuilt.append(node_replacement)
            last_xml_index = text_match.end(2)

        rebuilt.append(paragraph_xml[last_xml_index:])
        new_paragraph_xml = "".join(rebuilt)
        return (
            xml_text[:paragraph_match.start()]
            + new_paragraph_xml
            + xml_text[paragraph_match.end():],
            True,
        )

    return xml_text, False


def process_word_title(docx_path: str, new_title: str):
    """
    预处理 Word 文档的首页标题：
    1. 使用 zipfile 读取 Word 内容 XML，不改变其它文档部件
    2. 兼容正文、页眉/页脚、文本框和 DrawingML 中被拆分的标题
    3. 只修改第一处指定占位标题；找不到时保持文档原样
    """
    try:
        if not zipfile.is_zipfile(docx_path):
            logger.warning(
                f"⚠️ 文件 {os.path.basename(docx_path)} 不是标准的 DOCX(ZIP) 格式，"
                "可能是密码加密或企业文档保护格式，无法直接修改。"
            )
            return False

        if new_title.endswith("软件调试报告"):
            placeholder_patterns = (_DEBUG_REPORT_TITLE_PATTERN,)
        elif new_title.endswith("软件概要设计"):
            placeholder_patterns = (_OVERVIEW_TITLE_PATTERN,)
        else:
            logger.warning(
                f"⚠️ 新标题“{new_title}”不是受支持的调试报告或概要设计标题，跳过。"
            )
            return False

        archive_items = []
        replaced = False
        replaced_part = None
        with zipfile.ZipFile(docx_path, 'r') as zin:
            for item in zin.infolist():
                content = zin.read(item.filename)
                part_name = item.filename.lower()
                is_word_content_xml = (
                    part_name == "word/document.xml"
                    or (
                        part_name.startswith("word/")
                        and part_name.endswith(".xml")
                        and any(
                            marker in os.path.basename(part_name)
                            for marker in (
                                "header",
                                "footer",
                                "footnotes",
                                "endnotes",
                                "comments",
                            )
                        )
                    )
                )
                if not replaced and is_word_content_xml:
                    content_str = content.decode("utf-8")
                    content_str, found = _replace_word_paragraph_text(
                        content_str,
                        placeholder_patterns,
                        new_title,
                    )
                    replaced = found
                    if found:
                        replaced_part = item.filename
                    content = content_str.encode("utf-8")
                archive_items.append((item, content))

        if replaced:
            # 确保文件可写（shutil.copy2 会保留源文件只读属性，导致写回失败）
            import stat
            current_mode = os.stat(docx_path).st_mode
            if not (current_mode & stat.S_IWRITE):
                os.chmod(docx_path, current_mode | stat.S_IWRITE)
                logger.info(f"已移除文件只读属性: {os.path.basename(docx_path)}")

            # 先在同目录生成完整的新 DOCX，再原子替换，避免写入中断时
            # 把已经复制好的模板文件截断成损坏 ZIP。
            temp_fd, temp_path = tempfile.mkstemp(
                prefix=".title_update_",
                suffix=".docx",
                dir=os.path.dirname(os.path.abspath(docx_path)),
            )
            os.close(temp_fd)
            try:
                with zipfile.ZipFile(
                    temp_path,
                    "w",
                    zipfile.ZIP_DEFLATED,
                ) as zout:
                    for item, content in archive_items:
                        zout.writestr(item, content)
                os.chmod(temp_path, current_mode)
                os.replace(temp_path, docx_path)
            finally:
                if os.path.exists(temp_path):
                    os.remove(temp_path)
            logger.info(
                f"✅ 成功更新文档标题(底层XML匹配): {os.path.basename(docx_path)} "
                f"-> {new_title} (部件: {replaced_part})"
            )
            return True
        else:
            logger.warning(
                f"⚠️ 在文档 {os.path.basename(docx_path)} 的正文、页眉/页脚或文本框 XML 中"
                "未找到可匹配的标题占位符，可能是模板文字已被修改。"
            )
            return False
    except Exception as e:
        logger.error(f"❌ 处理 Word 文档标题时出错 {os.path.basename(docx_path)}: {e}")
        return False

def _output_document_version(project_version: str) -> str:
    """Format the version used by the SVN/change and debug report files.

    Output naming uses a two-digit minor component and keeps a temporary-package
    suffix directly attached (``1.2-A`` -> ``1.20A``; ``1.1`` -> ``1.10``).
    """
    match = re.match(r"^(?P<base>.*-\d+\.\d)(?:-(?P<suffix>[A-Za-z0-9]+))?$", project_version)
    if not match:
        return project_version
    return f"{match.group('base')}0{match.group('suffix') or ''}"


def copy_template_files(base_path: str, target_project_folder: str, project_version: str):
    """
    从 base_path 下的 "BMSAutoProSourceFile" 文件夹中复制指定的模板文件到新创建的项目文件夹中。
    1. 将 chekList_协议V1.0 里的所有文件复制到项目文件夹里
    2. 将 chekListV1.0 里的所有文件复制到项目文件夹里
    3. 将特定的几个根目录文件复制到项目文件夹里
    4. 将三个带有占位符的文档复制到“输出文件”文件夹中，并用 project_version 替换占位符
       软件调试报告在项目版本号后追加固定修订号“-000”
    """
    import shutil
    
    source_dir = os.path.join(base_path, "BMSAutoProSourceFile")
    
    if not os.path.exists(source_dir):
        raise FileNotFoundError(f"{base_path} 路径下找不到“BMSAutoProSourceFile”文件夹，请检查")
        
    logger.info(f"开始从 {source_dir} 复制模板文件到 {target_project_folder}...")

    # 辅助函数：复制文件夹内所有文件到目标目录（不包含子文件夹）
    def copy_files_from_dir(src_sub_dir):
        full_src_dir = os.path.join(source_dir, src_sub_dir)
        if os.path.exists(full_src_dir) and os.path.isdir(full_src_dir):
            for item in os.listdir(full_src_dir):
                s = os.path.join(full_src_dir, item)
                if os.path.isfile(s):
                    shutil.copy2(s, target_project_folder)
            logger.info(f"已复制 {src_sub_dir} 目录下的文件。")
        else:
            logger.warning(f"⚠️ 找不到源文件夹: {full_src_dir}")

    try:
        # 1. 复制 chekList_协议V1.0 里的所有文件
        copy_files_from_dir("chekList_协议V1.0")
        
        # 2. 复制 chekListV1.0 里的所有文件
        copy_files_from_dir("chekListV1.0")
        
        # 3. 复制指定的几个根目录文件
        specific_files = [
            "autoRUN-4.exe",
            "hasher_V0.0.2.exe",
            "ModifyBMSConfigPara.exe",
            "ModifyIAROutputFileName.exe",
            "PCB板信息表.xlsx"
        ]
        
        for file_name in specific_files:
            src_file = os.path.join(source_dir, file_name)
            if os.path.exists(src_file):
                shutil.copy2(src_file, target_project_folder)
                logger.info(f"已复制文件: {file_name}")
            else:
                logger.warning(f"⚠️ 找不到源文件: {src_file}")
                
        # 4. 复制并重命名带有占位符的三个文档到“输出文件”
        output_dir = os.path.join(target_project_folder, "输出文件")
        placeholder_files = [
            "xxxxx-x.x-SVN路径&软件变更说明.xlsx",
            "xxxxx-x.x-软件调试报告.docx",
            "xxxxx-x.x-软件概要设计文档.docx"
        ]
        
        for file_name in placeholder_files:
            src_file = os.path.join(source_dir, file_name)
            if os.path.exists(src_file):
                # SVN/change and debug report files use the normalized output version.
                output_version = _output_document_version(project_version)
                document_version = (
                    f"{output_version}-000"
                    if (
                        "软件调试报告" in file_name
                        or "SVN路径" in file_name
                    )
                    else output_version
                )
                new_file_name = file_name.replace("xxxxx-x.x", document_version)
                dest_file = os.path.join(output_dir, new_file_name)
                shutil.copy2(src_file, dest_file)
                logger.info(f"已复制并重命名文件: {file_name} -> {new_file_name}")
                
                # ------ 预处理 Word 标题 ------
                if dest_file.endswith(".docx") and ("软件调试报告" in new_file_name or "软件概要设计" in new_file_name):
                    # 获取文件名（不含扩展名）
                    base_name = os.path.splitext(new_file_name)[0]
                    # 文档修订号只用于调试报告文件名，不写入 Word 封面标题。
                    if base_name.endswith("-000-软件调试报告"):
                        new_title = (
                            base_name[:-len("-000-软件调试报告")]
                            + "-软件调试报告"
                        )
                    elif base_name.endswith("软件概要设计文档"):
                        # 概要设计文件名保留“文档”，封面标题去掉该后缀。
                        new_title = base_name[:-2]
                    else:
                        new_title = base_name
                    process_word_title(dest_file, new_title)
                # -----------------------------
            else:
                logger.warning(f"⚠️ 找不到源文件: {src_file}")
                
        return True
    except Exception as e:
        logger.error(f"❌ 复制模板文件时出错: {e}")
        return False

def wait_for_downloads_to_complete(download_dir: str, timeout_seconds: int = 120):
    """
    等待指定目录下的所有下载完成。
    通过检查目录下是否存在以 '.crdownload' 结尾的临时文件来判断。
    如果超过 timeout_seconds 仍未完成，则抛出超时异常。
    """
    import time
    import glob
    
    logger.info(f"开始监控下载目录: {download_dir}")
    start_time = time.time()
    
    while True:
        # 查找目录下所有的 .crdownload 文件
        crdownloads = glob.glob(os.path.join(download_dir, "*.crdownload"))
        
        if not crdownloads:
            # 还需要确保有真实文件下载下来，但为了通用性，这里只要没有 .crdownload 就认为下载完成
            logger.info("所有文件下载完成。")
            return True
            
        elapsed = time.time() - start_time
        if elapsed > timeout_seconds:
            logger.warning(f"下载超时！超过了 {timeout_seconds} 秒。未完成的文件: {crdownloads}")
            return False
            
        logger.info(f"仍在下载中，剩余未完成文件数: {len(crdownloads)}... 等待2秒后重试")
        time.sleep(2)

def open_folder_in_explorer(folder_path: str):
    """
    在操作系统的文件管理器中打开指定文件夹。
    兼容 Windows, macOS, Linux
    """
    import platform
    import subprocess
    
    if not os.path.exists(folder_path):
        return

    try:
        current_os = platform.system()
        if current_os == 'Windows':
            os.startfile(folder_path)
        elif current_os == 'Darwin':  # macOS
            subprocess.Popen(['open', folder_path])
        else:  # Linux / Unix
            subprocess.Popen(['xdg-open', folder_path])
    except Exception as e:
        logger.error(f"打开文件夹失败: {e}")


def _pinyin_initials(value: str) -> str:
    """返回中文字符串的拼音首字母。"""
    return "".join(
        syllable[0][0].upper()
        for syllable in pinyin(value, style=Style.FIRST_LETTER)
    )


def _find_name_by_initials(text: str, customer_abbr: str):
    """在单个连续文本区域中查找与客户缩写匹配的中文简称。"""
    chinese_chars = "".join(re.findall(r'[\u4e00-\u9fa5]', text or ""))
    size = len(customer_abbr)
    for index in range(len(chinese_chars) - size + 1):
        candidate = chinese_chars[index:index + size]
        if _pinyin_initials(candidate) == customer_abbr:
            return candidate
    return None


def _extract_customer_name_from_ocr_result(result, customer_abbr: str):
    """
    优先从 OCR 结果的“客户名称”字段提取客户简称。

    OCR 可能把标签和值识别为同一行，也可能分成相邻两行。字段
    提取失败时，才按单行回退扫描，且不再把整页文本拼接，避免产生
    跨字段的假匹配。
    """
    texts = [str(item[1]).strip() for item in (result or []) if len(item) > 1 and item[1]]
    stop_labels = ("客户型号", "客户料号", "产品型号", "版本", "型号")

    for index, text in enumerate(texts):
        if "客户名称" not in text:
            continue

        field_parts = [text.split("客户名称", 1)[1]]
        for following in texts[index + 1:index + 4]:
            if any(label in following for label in stop_labels):
                break
            field_parts.append(following)

        found = _find_name_by_initials("".join(field_parts), customer_abbr)
        if found:
            return found

    # 如果标签没有被识别，优先检查明显的公司名称行，避免产品
    # 标题中的“锂户”等文字比真实客户名更早被匹配。
    company_markers = ("公司", "集团", "科技", "能源", "电子", "电气")
    for text in texts:
        if not any(marker in text for marker in company_markers):
            continue
        found = _find_name_by_initials(text, customer_abbr)
        if found:
            return found

    # 兼容更旧的规格书，但禁止跨行拼接。
    for text in texts:
        found = _find_name_by_initials(text, customer_abbr)
        if found:
            return found
    return None


def _find_merged_range(worksheet, row: int, column: int):
    """返回包含指定单元格的合并区域；未合并时返回 None。"""
    for merged_range in worksheet.merged_cells.ranges:
        if (
            merged_range.min_row <= row <= merged_range.max_row
            and merged_range.min_col <= column <= merged_range.max_col
        ):
            return merged_range
    return None


def _patch_xlsx_cell_value(workbook_path: str, worksheet_title: str, coordinate: str, value: str) -> None:
    """Patch one XLSX cell without openpyxl's destructive package rewrite."""
    import tempfile
    import xml.etree.ElementTree as ET

    ns_main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ET.register_namespace("", ns_main)
    ET.register_namespace("r", ns_rel)

    with zipfile.ZipFile(workbook_path, "r") as zin:
        workbook_xml = ET.fromstring(zin.read("xl/workbook.xml"))
        rels_xml = ET.fromstring(zin.read("xl/_rels/workbook.xml.rels"))
        rel_target = None
        for sheet in workbook_xml.findall(f"{{{ns_main}}}sheets/{{{ns_main}}}sheet"):
            if sheet.get("name") == worksheet_title:
                rel_id = sheet.get(f"{{{ns_rel}}}id")
                for rel in rels_xml:
                    if rel.get("Id") == rel_id:
                        rel_target = rel.get("Target")
                        break
                break
        if not rel_target:
            raise ValueError(f"worksheet not found: {worksheet_title}")
        rel_target = rel_target.lstrip("/")
        sheet_name = rel_target if rel_target.startswith("xl/") else "xl/" + rel_target
        sheet_xml = ET.fromstring(zin.read(sheet_name))
        cell = sheet_xml.find(f".//{{{ns_main}}}c[@r='{coordinate}']")
        if cell is None:
            row_number = re.search(r"\d+$", coordinate).group(0)
            row = sheet_xml.find(f".//{{{ns_main}}}row[@r='{row_number}']")
            if row is None:
                raise ValueError(f"row not found: {row_number}")
            cell = ET.SubElement(row, f"{{{ns_main}}}c", {"r": coordinate})
        for child in list(cell):
            if child.tag in (f"{{{ns_main}}}v", f"{{{ns_main}}}is"):
                cell.remove(child)
        cell.set("t", "inlineStr")
        inline = ET.SubElement(cell, f"{{{ns_main}}}is")
        text = ET.SubElement(inline, f"{{{ns_main}}}t")
        text.text = value
        fd, temp_path = tempfile.mkstemp(prefix=".xlsx_patch_", suffix=".xlsx", dir=os.path.dirname(workbook_path))
        os.close(fd)
        try:
            with zipfile.ZipFile(temp_path, "w") as zout:
                for item in zin.infolist():
                    data = ET.tostring(sheet_xml, encoding="utf-8", xml_declaration=True) if item.filename == sheet_name else zin.read(item.filename)
                    zout.writestr(item, data)
            zin.close()
            import stat
            mode = os.stat(workbook_path).st_mode
            if not (mode & stat.S_IWRITE):
                os.chmod(workbook_path, mode | stat.S_IWRITE)
            os.remove(workbook_path)
            os.replace(temp_path, workbook_path)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)


def fill_customer_chinese_name_to_svn_table(
    project_folder: str,
    chinese_name: str,
) -> bool:
    """将客户中文名写入输出文件中的 SVN 路径表。"""
    chinese_name = (chinese_name or "").strip()
    output_dir = os.path.join(project_folder, "输出文件")
    logger.info("???? SVN ????: ??=%s, ????=%r", project_folder, chinese_name)
    if not chinese_name or not os.path.isdir(output_dir):
        logger.warning("???? SVN ????: ????????????: %s", output_dir)
        return False

    candidates = sorted(
        os.path.join(output_dir, file_name)
        for file_name in os.listdir(output_dir)
        if file_name.lower().endswith(".xlsx")
        and "SVN路径" in file_name
        and not file_name.startswith("~$")
    )
    if not candidates:
        logger.warning("⚠️ 输出文件中未找到 SVN 路径表，无法填写客户中文名。")
        return False

    try:
        from openpyxl import load_workbook
    except ImportError:
        logger.warning("⚠️ openpyxl 未安装，无法填写 SVN 路径表。")
        return False

    for workbook_path in candidates:
        try:
            workbook = load_workbook(workbook_path)
            target_cell = None

            matches = []
            for worksheet in workbook.worksheets:
                for row in worksheet.iter_rows():
                    for cell in row:
                        label = re.sub(r"[\s:：]", "", str(cell.value or ""))
                        label = label.replace("(", "（").replace(")", "）")
                        if label == "客户名称（中文简称）":
                            priority = 0
                        elif "中文简称" in label:
                            priority = 1
                        elif "客户名称" in label:
                            priority = 2
                        else:
                            continue
                        logger.info("SVN 字段候选: 文件=%s, 工作表=%s, 单元格=%s, 原文=%r, 优先级=%s",
                                    os.path.basename(workbook_path), worksheet.title, cell.coordinate, cell.value, priority)
                        matches.append((priority, worksheet, cell))

            if matches:
                priority, worksheet, cell = min(matches, key=lambda item: item[0])
                label_range = _find_merged_range(worksheet, cell.row, cell.column)
                target_column = label_range.max_col + 1 if label_range else cell.column + 1
                target_range = _find_merged_range(worksheet, cell.row, target_column)
                target_cell = worksheet.cell(
                    row=target_range.min_row if target_range else cell.row,
                    column=target_range.min_col if target_range else target_column,
                )
                logger.info("SVN 写入定位: 工作表=%s, 标签=%s, 标签合并区域=%s, 目标=%s, 目标合并区域=%s, 新值=%r",
                            worksheet.title, cell.coordinate, label_range, target_cell.coordinate, target_range, chinese_name)

            if target_cell is None:
                workbook.close()
                logger.warning(
                    f"⚠️ SVN 路径表中未找到客户名称（中文简称）、中文简称或客户名称字段: "
                    f"{os.path.basename(workbook_path)}"
                )
                continue

            # Do not call openpyxl.save() here.  The SVN template contains
            # form-control checkboxes ("烧录"/"升级") in its XLSX package;
            # openpyxl rewrites the package and drops those controls.  Use
            # openpyxl only for locating the cell, then patch the worksheet
            # XML in place while preserving every other ZIP part.
            target_coordinate = target_cell.coordinate
            worksheet_title = worksheet.title
            workbook.close()
            _patch_xlsx_cell_value(workbook_path, worksheet_title, target_coordinate, chinese_name)
            logger.info(
                f"✅ 已填写 SVN 路径表客户中文名: "
                f"{os.path.basename(workbook_path)} -> {chinese_name}"
            )
            return True
        except Exception as e:
            logger.warning(
                f"⚠️ 填写 SVN 路径表失败 "
                f"({os.path.basename(workbook_path)}): {e}"
            )

    return False


def extract_chinese_name_and_rename(project_folder: str, customer_abbr: str) -> str:
    """
    在项目文件夹的“输入文件”目录中，扫描符合条件的 PDF 文件，
    使用 OCR 提取第一页的文本，根据 customer_abbr (拼音首字母) 匹配客户中文名称，
    并将该中文名称插入到项目文件夹名中的 customer_abbr 前面。
    返回: 修改后的项目文件夹完整路径 (如果未修改则返回原路径)
    """
    if not OCR_AVAILABLE:
        logger.warning("⚠️ OCR 相关库未安装，跳过 PDF 客户名称提取。")
        return project_folder
        
    customer_abbr = (customer_abbr or "").strip()
    customer_abbr_letters = "".join([c for c in customer_abbr if c.isalpha()])
    logger.info(f"🔎 客户缩写解析: 原始='{customer_abbr}' -> 字母部分='{customer_abbr_letters}'")
    if not customer_abbr_letters:
        logger.warning(f"⚠️ 客户缩写 '{customer_abbr}' 无效或不含字母，跳过提取。")
        return project_folder
        
    input_dir = os.path.join(project_folder, "输入文件")
    if not os.path.exists(input_dir):
        return project_folder
        
    # 1. 扫描符合条件的 PDF 文件
    target_pdf = None
    candidate_pdfs = []
    for file_name in os.listdir(input_dir):
        if not file_name.lower().endswith(".pdf"):
            continue
            
        # 包含关键词“规格”或“确认书”
        if "规格" in file_name or "确认书" in file_name:
            if "回签" not in file_name:
                candidate_pdfs.append(file_name)
                target_pdf = os.path.join(input_dir, file_name)
                break
                
    if not target_pdf:
        logger.info("ℹ️ 未在输入文件夹找到符合提取条件的 PDF 规格确认书。")
        if candidate_pdfs:
            logger.info("ℹ️ 候选PDF被排除(可能被规则过滤):")
            for name in candidate_pdfs[:10]:
                logger.info(f"  - {name}")
        return project_folder
        
    logger.info(f"📄 找到规格确认书 PDF: {os.path.basename(target_pdf)}，开始进行 OCR 提取客户名称...")
    
    # 2. 提取 PDF 第一页文本
    try:
        doc = fitz.open(target_pdf)
        if len(doc) == 0:
            doc.close()
            return project_folder
            
        page = doc[0]
        # 提高分辨率以提升 OCR 准确率 (dpi=200)
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        img_bytes = pix.tobytes("png")
        
        ocr = RapidOCR()
        result, _ = ocr(img_bytes)
        
        # 释放 PDF 文件句柄，非常重要，否则后续重命名文件夹会报 WinError 5 拒绝访问
        doc.close()
        
        if not result:
            logger.warning("⚠️ OCR 未能从 PDF 首页提取到任何文本。")
            return project_folder
            
    except Exception as e:
        logger.error(f"❌ 读取或 OCR 解析 PDF 时出错: {e}")
        return project_folder
        
    # 3. 优先从“客户名称”字段提取，再使用不跨行的兼容回退。
    customer_abbr_upper = customer_abbr_letters.upper()
    found_chinese_name = _extract_customer_name_from_ocr_result(result, customer_abbr_upper)
            
    if found_chinese_name:
        logger.info(f"🎉 成功匹配到客户中文名称: {found_chinese_name}")
        logger.info(f"✅ OCR提取成功：缩写='{customer_abbr_letters}' -> 中文名='{found_chinese_name}'")

        # 中文名识别成功后，同步填写输出文件中的 SVN 路径表。
        fill_customer_chinese_name_to_svn_table(
            project_folder,
            found_chinese_name,
        )
        
        # 4. 重命名项目文件夹
        base_path = os.path.dirname(project_folder)
        old_folder_name = os.path.basename(project_folder)
        
        # 寻找 customer_abbr 在文件夹名中的位置并替换
        # 比如：项目1-YH51964-2.0 -> 项目1-元亨YH51964-2.0
        # 为了防止误替换（比如版本号里也有YH），我们最好只替换一次
        if customer_abbr_letters in old_folder_name:
            new_folder_name = old_folder_name.replace(customer_abbr_letters, f"{found_chinese_name}{customer_abbr_letters}", 1)
            new_project_folder = os.path.join(base_path, new_folder_name)
            
            try:
                os.rename(project_folder, new_project_folder)
                logger.info(f"✅ 项目文件夹已重命名: {old_folder_name} -> {new_folder_name}")
                return new_project_folder
            except Exception as e:
                logger.error(f"❌ 重命名项目文件夹失败: {e}")
                return project_folder
        else:
            logger.warning(f"⚠️ 文件夹名 '{old_folder_name}' 中未包含客户缩写 '{customer_abbr_letters}'，跳过重命名。")
            return project_folder
    else:
        logger.info(f"ℹ️ PDF 首页中未找到与缩写 '{customer_abbr_letters}' 匹配的纯汉字串。")
        return project_folder
