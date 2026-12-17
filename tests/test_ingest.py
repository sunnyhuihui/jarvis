"""Synthetic, in-memory files only. No fixtures from a personal vault."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from PIL import Image

from jarvis.ingest import EXTENSIONS, MAX_BYTES, extract


def office(**files: str) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for filename, text in files.items():
            archive.writestr(filename, text)
    return buffer.getvalue()


def test_markdown_is_data():
    text = "---\nid: foreign\nstatus: active\n---\n# 水培笔记\n每周更换清水。\n#植物 #植物 #日常\n"
    result = extract("笔记.MD", text.encode("utf-8-sig"))
    assert set(result) == {"title", "body", "summary", "tags", "mime"}
    assert result["title"] == "水培笔记"
    assert result["body"] == text
    assert "每周更换清水。" in result["summary"]
    assert "foreign" not in result["summary"]
    assert result["tags"].count("植物") == 1
    assert "日常" in result["tags"]
    assert result["mime"] == "text/markdown"


def test_summary_limits():
    body = "每天锻炼身体。" * 500
    result = extract("日记.txt", body.encode())
    assert 0 < len(result["summary"]) <= 200
    assert result["body"] == body


@pytest.mark.parametrize(
    ("filename", "content", "encoding"),
    [
        ("零件.CSV", "品名,数量\n零件,12", "gb18030"),
        ("memo.txt", "一二三", "utf-16"),
        ("data.json", '{"count":4}', "utf-8"),
        ("example.py", "def test():\n    return 1\n", "utf-8"),
    ],
)
def test_text(filename, content, encoding):
    assert extract(filename, content.encode(encoding))["body"] == content


@pytest.mark.parametrize(
    "name", ["../../test.md", r"C:\test.txt", "/test.txt", ".md", "a☃\x00.md", "x.exe"]
)
def test_invalid_filename(name):
    with pytest.raises(ValueError):
        extract(name, b"hello")


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("x.txt", b" "),
        ("a.md", b"\x00binary"),
        ("x.json", b"{oops"),
        ("x.pdf", b"plain text"),
        ("x.txt", b"a" * 1_000_001),
        ("x.pdf", b"a" * (MAX_BYTES + 1)),
        ("x.docx", b"bad zip"),
        ("x.png", b"bad png"),
    ],
    ids=["empty", "binary", "json", "pdf", "body-limit", "upload-limit", "zip", "png"],
)
def test_invalid_input(name, data):
    with pytest.raises(ValueError):
        extract(name, data)


def test_office_documents():
    word = office(
        **{"word/document.xml": '<w:body xmlns:w="x"><w:p><w:t>贾</w:t><w:t>维斯</w:t></w:p></w:body>'}
    )
    assert "贾维斯" in extract("test.docx", word)["body"]
    slides = office(
        **{
            f"ppt/slides/slide{n}.xml": f'<a:sld xmlns:a="x"><a:p><a:t>s{n}</a:t></a:p></a:sld>'
            for n in [10, 2]
        }
    )
    text = extract("test.pptx", slides)["body"]
    assert text.index("s2") < text.index("s10")


def test_sheet_text_values_without_formula_execution():
    workbook = office(
        **{
            "xl/sharedStrings.xml": '<sst xmlns="x"><si><r><t>露营</t></r><r><t>清单</t></r></si></sst>',
            "xl/worksheets/sheet1.xml": """
            <sheet xmlns="x"><row>
            <c t="s"><v>0</v></c><c t="inlineStr"><is><t>帐篷</t></is></c>
            <c><f>SUM(A2:A3)</f><v>23</v></c></row></sheet>
        """,
        }
    )
    text = extract("test.xlsx", workbook)["body"]
    assert "露营清单" in text and "帐篷" in text and "23" in text
    assert "SUM(" not in text


@pytest.mark.parametrize(
    "files",
    [
        {"word/document.xml": '<!DOCTYPE x [<!ENTITY e "bad">]><p><t>&e;</t></p>'},
        {"word/document.xml": "<p><t>text</t></p>", "../outside": "oops"},
        {"xl/worksheets/sheet1.xml": "<sheet/>"},
    ],
)
def test_reject_bad_archives(files):
    with pytest.raises(ValueError):
        extract("test.docx", office(**files))


@pytest.mark.parametrize("ext", ["png", "jpg", "webp", "gif", "tiff"])
def test_images(ext):
    data = BytesIO()
    Image.new("RGB", (20, 35)).save(data, format="jpeg" if ext == "jpg" else ext)
    result = extract("demo." + ext, data.getvalue())
    assert "20" in result["body"] and "35" in result["body"]
    assert result["mime"].startswith("image/")
    with pytest.raises(ValueError):
        extract("wrong." + ("jpg" if ext == "png" else "png"), data.getvalue())


def test_pdf():
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        }
    )
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 11 Tf 10 100 Td (Jarvis notes) Tj ET")
    page[NameObject("/Contents")] = content
    data = BytesIO()
    writer.write(data)
    assert "Jarvis notes" in extract("test.pdf", data.getvalue())["body"]


def test_extension_contract():
    assert MAX_BYTES == 20 * 1024 * 1024
    assert all(ext.startswith(".") and ext == ext.lower() for ext in EXTENSIONS)


def test_negative_numbers_are_not_markdown_bullets():
    assert extract("loss.txt", b"-25%")["summary"] == "-25%"


def test_sheet_keeps_missing_columns():
    workbook = office(
        **{
            "xl/worksheets/sheet1.xml": """
        <sheet><row><c r="B1"><v>1</v></c><c r="D1"><v>3</v></c></row></sheet>
        """,
        }
    )
    assert extract("test.xlsx", workbook)["body"] == "\t1\t\t3"


def test_sheet_limits_shared_string_expansion():
    workbook = office(
        **{
            "xl/worksheets/sheet1.xml": "<sheet><row>"
            + '<c t="s"><v>0</v></c>' * 1001
            + "</row></sheet>",
            "xl/sharedStrings.xml": "<sst><si><t>" + "a" * 1000 + "</t></si></sst>",
        }
    )
    with pytest.raises(ValueError, match="100 万"):
        extract("large.xlsx", workbook)
