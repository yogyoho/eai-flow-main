"""docx → document_parse 适配（DOC 生产端 P1；消费端契约见 DOC-01/02 指标卡）。

模板约定（与 ``mateval/scripts/seed_doc_template.py`` 生成的模板一致，本文件的
``TEMPLATE_MARKDOWN`` 是模板结构的单一事实源）：

- 一级标题：文档名；
- 「基本信息」章节下的 ``字段名：值`` 行 → ``basic.{title,material_system,process,
  test_standard,version,owner}``（标签在全文任意位置出现均认，别名见 ``BASIC_LABELS``）；
- 「成分 / 工艺 / 性能 / 结论」标题章节的正文 → ``content.{composition,process,
  performance,conclusion}``（章节号前缀如「一、」自动剥离）；
- 标题识别：``w:pStyle`` val 匹配 ``^(?:heading|标题)\\s*([1-6])$``（与 doc-engine
  写入的 Heading1-6 样式一致）。

如实口径：缺字段/空值一律省略键（消费端按 0 分项计，是真实不合格信号），
不补默认值、不猜值；章节正文聚合时截断到 ``MAX_SECTION_CHARS`` 防止极端文档撑爆快照。
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from xml.etree import ElementTree as ET

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
HEADING_STYLE_RE = re.compile(r"^(?:heading|标题)\s*([1-6])$", re.IGNORECASE)
# 与 doc-engine HeadingN 样式同源；正文无 pStyle（或无匹配）视作正文段。
BASIC_SECTION = "基本信息"
MAX_SECTION_CHARS = 2000

BASIC_LABELS: dict[str, str] = {
    "数据集名称": "title",
    "标题": "title",
    "材料体系": "material_system",
    "制备工艺": "process",
    "工艺": "process",
    "测试标准": "test_standard",
    "检测标准": "test_standard",
    "版本": "version",
    "责任人": "owner",
    "负责人": "owner",
}
CONTENT_SECTIONS: dict[str, str] = {
    "成分": "composition",
    "工艺": "process",
    "性能": "performance",
    "结论": "conclusion",
}

# 模板占位提示：整行精确匹配即跳过（占位说明不是数据，不能算"已填"）。
TEMPLATE_PLACEHOLDERS: tuple[str, ...] = (
    "（成分组成、配比与关键约束描述）",
    "（制备工艺流程与关键参数描述）",
    "（关键性能数据与测试结果描述）",
    "（数据适用性与使用限制结论）",
)

# 模板正文（Markdown）：doc-engine `doc_insert_markdown` 一次成文；
# 「：」后留空由撰写人填写，适配器对空值按未声明处理。
TEMPLATE_MARKDOWN = "\n\n".join(
    [
        "# 材料数据说明文档",
        "## 一、基本信息",
        "数据集名称：",
        "材料体系：",
        "制备工艺：",
        "测试标准：",
        "版本：",
        "责任人：",
        "## 二、成分",
        "（成分组成、配比与关键约束描述）",
        "## 三、工艺",
        "（制备工艺流程与关键参数描述）",
        "## 四、性能",
        "（关键性能数据与测试结果描述）",
        "## 五、结论",
        "（数据适用性与使用限制结论）",
    ]
)


@dataclass
class Paragraph:
    """文档中的一个段落：heading=None 表示正文。"""

    text: str
    heading: int | None = None


SECTION_NUMBER_RE = re.compile(
    r"^(?P<paren>[（(])?(?P<num>[0-9一二三四五六七八九十]{1,3})(?P<close>[）)])?(?P<sep>[、.．])?"
)


def strip_numbering(text: str) -> str:
    """剥掉章节号前缀（「一、」「1.」「（一）」「12、」等），便于把标题文本对到契约章节。

    成对括号（（一））或带分隔符（一、/1.）才视作编号；「一线」这类无括号无分隔
    前缀原样保留。
    """
    text = text.strip()
    matched = SECTION_NUMBER_RE.match(text)
    if matched is None:
        return text
    if matched.group("paren") and matched.group("close"):
        return text[matched.end() :].strip()
    if matched.group("sep"):
        return text[matched.end() :].strip()
    return text


def parse_paragraphs(docx_bytes: bytes) -> list[Paragraph]:
    """从 docx 的 word/document.xml 提取段落（顺序 = 文档顺序，含表格内段落）。"""
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as archive:
        xml = archive.read("word/document.xml")
    return list(iter_paragraphs(xml))


def iter_paragraphs(xml: bytes) -> Iterator[Paragraph]:
    root = ET.fromstring(xml)
    for p in root.iter(f"{W_NS}p"):
        text = "".join(t.text or "" for t in p.iter(f"{W_NS}t"))
        heading: int | None = None
        ppr = p.find(f"{W_NS}pPr")
        if ppr is not None:
            style = ppr.find(f"{W_NS}pStyle")
            if style is not None:
                matched = HEADING_STYLE_RE.match(style.get(f"{W_NS}val") or "")
                if matched:
                    heading = int(matched.group(1))
        yield Paragraph(text=text.strip(), heading=heading)


def build_document_parse(paragraphs: list[Paragraph]) -> dict[str, Any]:
    """段落流 → document_parse 结构（basic + content），缺键即未申报。"""
    basic: dict[str, str] = {}
    content: dict[str, str] = {}
    current_content: str | None = None
    buffers: dict[str, list[str]] = {}

    for paragraph in paragraphs:
        text = paragraph.text
        if not text or text in TEMPLATE_PLACEHOLDERS:
            continue
        if paragraph.heading is not None:
            normalized = strip_numbering(text)
            current_content = CONTENT_SECTIONS.get(normalized)
            continue
        # 「字段名：值」行 → basic（标签全文可辨，不限于基本信息章节）
        label, sep, value = text.partition("：")
        if not sep:
            label, sep, value = text.partition(":")
        if sep and label.strip() in BASIC_LABELS:
            value = value.strip()
            if value:
                basic[BASIC_LABELS[label.strip()]] = value
            continue
        if current_content is not None:
            buffers.setdefault(current_content, []).append(text)

    for key, lines in buffers.items():
        content[key] = "\n".join(lines)[:MAX_SECTION_CHARS]

    document_parse: dict[str, Any] = {}
    if basic:
        document_parse["basic"] = basic
    if content:
        document_parse["content"] = content
    return document_parse


def parse_document_parse(docx_bytes: bytes) -> dict[str, Any]:
    """docx 字节 → document_parse 结构。"""
    return build_document_parse(parse_paragraphs(docx_bytes))
