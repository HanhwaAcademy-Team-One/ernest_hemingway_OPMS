"""비교용 PDF 세트를 만든다. data/specs 10건을 5가지 모양으로 인쇄한다.

- clean     : 선 있는 표, 한 단 (KAN-116 fixture와 같은 모양)
- noborder  : 표 선을 모두 없앤 판
- twocol    : 본문을 2단으로 편집한 판
- multipage : 제목·표·문단마다 쪽을 넘기는 판(여러 쪽에 걸친 문서)
- scan      : clean을 200dpi 그림으로 바꾼 판(글자 레이어 없음, 스캔본 흉내)

HTML 변환과 Chrome 인쇄는 scripts/generate_pdf_fixtures.py의 함수를 그대로 쓴다.
xlsx·txt는 그 스크립트가 spec_02 전용이라 여기서 일반 변환을 둔다.
실행: prototype/pdf_compare/.venv-docling/bin/python -I prototype/pdf_compare/make_pdfs.py
"""

from __future__ import annotations

import html
import importlib.util
import io
import tempfile
from pathlib import Path

import openpyxl
import pypdfium2
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SPECS = ROOT / "data" / "specs"
OUT = Path(__file__).resolve().parent / "out" / "pdfs"
SCAN_DPI = 200
SCAN_JPEG_QUALITY = 80

_spec = importlib.util.spec_from_file_location("gen", ROOT / "scripts" / "generate_pdf_fixtures.py")
gen = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(gen)

VARIANT_CSS = {
    "clean": "",
    "noborder": "th, td { border: none !important; } th { background: none !important; }",
    "twocol": "body { column-count: 2; column-gap: 10mm; } table { font-size: 9pt; }",
    "multipage": "h1, h2, table, p { break-before: page; } h1:first-child { break-before: auto; }",
}


def _xlsx_html(path: Path) -> str:
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        rows = [list(row) for row in book.active.iter_rows(values_only=True) if any(v is not None for v in row)]
    finally:
        book.close()
    return gen._table(rows, css_class="meta")


def _txt_html(path: Path) -> str:
    paragraphs = path.read_text(encoding="utf-8").split("\n\n")
    return "".join(
        f"<p>{'<br>'.join(html.escape(line) for line in para.strip().splitlines())}</p>"
        for para in paragraphs if para.strip()
    )


def _body(path: Path) -> tuple[str, bool]:
    """(본문 HTML, 가로 인쇄 여부)."""
    ext = path.suffix.lower()
    if ext == ".md":
        return gen._markdown_html(path), False
    if ext == ".xlsx":
        return _xlsx_html(path), False
    if ext == ".csv":
        return gen._csv_html(path), True  # spec_09 전용 변환(fixture와 같은 모양)
    return _txt_html(path), False


def _rasterize(source: Path, output: Path) -> None:
    pdf = pypdfium2.PdfDocument(str(source))
    try:
        pages = [page.render(scale=SCAN_DPI / 72).to_pil().convert("RGB") for page in pdf]
    finally:
        pdf.close()
    buffer = io.BytesIO()
    jpegs = []
    for page in pages:
        one = io.BytesIO()
        page.save(one, format="JPEG", quality=SCAN_JPEG_QUALITY)
        jpegs.append(Image.open(io.BytesIO(one.getvalue())))
    jpegs[0].save(buffer, format="PDF", save_all=True, append_images=jpegs[1:], resolution=SCAN_DPI)
    output.write_bytes(buffer.getvalue())


def main() -> None:
    chrome = gen._chrome()
    specs = sorted(p for p in SPECS.iterdir() if p.suffix.lower() in {".md", ".txt", ".xlsx", ".csv"})
    with tempfile.TemporaryDirectory() as temp:
        temp_path = Path(temp)
        profile = temp_path / "chrome-profile"
        for spec in specs:
            body, landscape = _body(spec)
            for variant, css in VARIANT_CSS.items():
                folder = OUT / variant
                folder.mkdir(parents=True, exist_ok=True)
                document = gen._document(body, landscape=landscape).replace("</style>", css + "</style>")
                source = temp_path / f"{spec.stem}-{variant}.html"
                source.write_text(document, encoding="utf-8")
                gen._print_pdf(chrome, source, folder / f"{spec.stem}.pdf", profile)
            scan = OUT / "scan"
            scan.mkdir(parents=True, exist_ok=True)
            _rasterize(OUT / "clean" / f"{spec.stem}.pdf", scan / f"{spec.stem}.pdf")
            print(spec.stem)


if __name__ == "__main__":
    main()
