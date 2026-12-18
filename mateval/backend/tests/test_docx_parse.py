"""docx → document_parse 适配（DOC 生产端 P1）：解析与映射的纯函数口径。

docx 字节用最小 OOXML 手工构造（zipfile + document.xml），不依赖 doc-engine；
模板契约（TEMPLATE_MARKDOWN / 占位符 / 标签映射）与 seed 脚本单一事实源一致。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from app.common.docx_parse import (
    TEMPLATE_MARKDOWN,
    TEMPLATE_PLACEHOLDERS,
    Paragraph,
    build_document_parse,
    parse_document_parse,
    parse_paragraphs,
    strip_numbering,
)

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOC_NS = W_NS[1:-1]  # 不带花括号的 URI，供 xmlns 声明使用
TEMPLATE_ASSET = Path(__file__).resolve().parents[2] / "deploy" / "doc-template" / "材料数据说明文档模板.docx"


def _paragraph_xml(text: str, heading: int | None = None) -> str:
    style = f'<w:pStyle w:val="Heading{heading}"/>' if heading else ""
    return f'<w:p><w:pPr>{style}</w:pPr><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>'


def _docx(paragraph_xmls: list[str]) -> bytes:
    body = "".join(paragraph_xmls)
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{DOC_NS}"><w:body>{body}</w:body></w:document>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


def _filled_template_paragraphs() -> list[str]:
    return [
        _paragraph_xml("材料数据说明文档", 1),
        _paragraph_xml("一、基本信息", 2),
        _paragraph_xml("数据集名称：镍基高温合金力学性能数据集"),
        _paragraph_xml("材料体系：镍基高温合金"),
        _paragraph_xml("制备工艺：热等静压"),
        _paragraph_xml("测试标准：GB/T 228.1-2021"),
        _paragraph_xml("版本：V1.0"),
        _paragraph_xml("责任人：张三"),
        _paragraph_xml("二、成分", 2),
        _paragraph_xml("镍基，Cr 18%，总量约 100%"),
        _paragraph_xml("三、工艺", 2),
        _paragraph_xml("热等静压 1150℃/120MPa/4h"),
        _paragraph_xml("四、性能", 2),
        _paragraph_xml("室温拉伸强度 1250MPa"),
        _paragraph_xml("五、结论", 2),
        _paragraph_xml("数据适用于室温力学性能评价"),
    ]


class TestTemplateContract:
    def test_template_markdown_contains_all_contract_fields(self):
        for label in ("数据集名称", "材料体系", "制备工艺", "测试标准", "版本", "责任人"):
            assert label in TEMPLATE_MARKDOWN, label
        for section in ("成分", "工艺", "性能", "结论"):
            assert "## " in TEMPLATE_MARKDOWN and section in TEMPLATE_MARKDOWN

    def test_placeholders_are_skipped_so_empty_template_parses_empty(self):
        """空模板只有占位提示 → 解析为空产物（占位说明不是数据）。"""
        empty_template = [
            _paragraph_xml("材料数据说明文档", 1),
            _paragraph_xml("一、基本信息", 2),
            *[line for line in TEMPLATE_PLACEHOLDERS],
        ]

        assert parse_document_parse(_docx(empty_template)) == {}, "占位提示不得计入已填字段"


class TestBuildDocumentParse:
    def test_full_template_maps_basic_and_content(self):
        parse = build_document_parse(parse_paragraphs(_docx(_filled_template_paragraphs())))

        assert parse["basic"] == {
            "title": "镍基高温合金力学性能数据集",
            "material_system": "镍基高温合金",
            "process": "热等静压",
            "test_standard": "GB/T 228.1-2021",
            "version": "V1.0",
            "owner": "张三",
        }
        assert parse["content"]["composition"] == "镍基，Cr 18%，总量约 100%"
        assert parse["content"]["process"] == "热等静压 1150℃/120MPa/4h"
        assert parse["content"]["performance"] == "室温拉伸强度 1250MPa"
        assert parse["content"]["conclusion"] == "数据适用于室温力学性能评价"

    def test_empty_labels_are_omitted_not_zero(self):
        """「字段：」后留空 = 未申报，省略键（消费端按 0 分项计）。"""
        paragraphs = [
            Paragraph(text="数据集名称："),
            Paragraph(text="责任人： 李四"),
        ]

        parse = build_document_parse(paragraphs)

        assert parse["basic"] == {"owner": "李四"}, "空值不得写成空字符串"

    def test_section_numbering_prefix_is_stripped(self):
        assert strip_numbering("一、基本信息") == "基本信息"
        assert strip_numbering("1. 成分") == "成分"
        assert strip_numbering("（三）性能") == "性能"
        assert strip_numbering("12、结论") == "结论"

    def test_partial_sections_only_declared_keys(self):
        paragraphs = [
            Paragraph(text="二、成分", heading=2),
            Paragraph(text="Cr 18%"),
            Paragraph(text="责任人：王五"),
        ]

        parse = build_document_parse(paragraphs)

        assert parse["basic"] == {"owner": "王五"}
        assert set(parse["content"]) == {"composition"}

    def test_section_text_is_truncated(self):
        long_line = "很长的描述" * 500  # 2500 字 > MAX_SECTION_CHARS

        parse = build_document_parse([Paragraph(text="五、结论", heading=2), Paragraph(text=long_line)])

        assert len(parse["content"]["conclusion"]) <= 2000

    def test_empty_parse_has_no_keys(self):
        assert build_document_parse([Paragraph(text="随便一段文字")]) == {}


class TestParseParagraphs:
    def test_heading_and_plain_paragraphs_in_order(self):
        paragraphs = parse_paragraphs(_docx(_filled_template_paragraphs()))

        assert paragraphs[0].heading == 1 and paragraphs[0].text == "材料数据说明文档"
        assert paragraphs[1].heading == 2 and paragraphs[1].text == "一、基本信息"
        assert paragraphs[2].heading is None
        assert paragraphs[-1].text == "数据适用于室温力学性能评价"

    def test_real_template_from_engine_round_trip(self):
        """若引擎生成的模板 docx 存在（部署资产），用真件回归解析为空产物。"""
        if not TEMPLATE_ASSET.exists():
            import pytest

            pytest.skip("模板资产尚未生成（seed_doc_template.py）")
        parse = parse_document_parse(TEMPLATE_ASSET.read_bytes())
        assert parse == {}, "空模板（只有占位与空标签）应解析为空产物"
