"""기존 gold 사양서를 PDF 파서 회귀용 fixture로 변환한다.

인자로 파일 이름을 주면 그 fixture만 만든다(이미 커밋한 PDF를 다시 만들지 않으려면 새 파일 이름만 준다).
예: uv run python scripts/generate_pdf_fixtures.py spec_10_mixed_sections.pdf

외부 Python 패키지는 추가하지 않는다. 프로젝트가 이미 쓰는 openpyxl로 원본을 읽고,
설치된 Chrome/Chromium의 인쇄 기능으로 한국어 글꼴이 포함된 PDF를 만든다.
"""

from __future__ import annotations

import csv
import html
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import openpyxl

from registry.config import PROJECT_ROOT

SPECS = PROJECT_ROOT / "data" / "specs"
OUTPUT = PROJECT_ROOT / "tests" / "fixtures" / "pdf"
TMP = PROJECT_ROOT / "tmp" / "pdfs"

BASE_CSS = """
@page { size: A4; margin: 18mm; }
* { box-sizing: border-box; }
body {
  color: #202124;
  font-family: "Apple SD Gothic Neo", "Noto Sans CJK KR", "Malgun Gothic", sans-serif;
  font-size: 11pt;
  line-height: 1.55;
}
h1 { font-size: 20pt; margin: 0 0 18pt; }
h2 { font-size: 15pt; margin: 20pt 0 10pt; }
p { margin: 0 0 12pt; }
table { border-collapse: collapse; margin: 12pt 0 18pt; width: 100%; page-break-inside: avoid; }
th, td { border: 1px solid #4b5563; padding: 6pt 7pt; text-align: left; vertical-align: top; }
th { background: #e8eef7; font-weight: 700; }
.meta { width: auto; min-width: 55%; }
.quote { font-size: 8.5pt; line-height: 1.35; table-layout: fixed; }
.quote th, .quote td { padding: 4pt 5pt; overflow-wrap: anywhere; }
"""


def _chrome() -> str:
    candidates = (
        os.environ.get("CHROME_BIN"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("Chrome/Chromium을 찾지 못했습니다. CHROME_BIN을 지정해 주세요.")


def _cell(tag: str, value: object | None) -> str:
    text = "" if value is None else str(value)
    return f"<{tag}>{html.escape(text)}</{tag}>"


def _table(rows: list[list[object | None]], *, header: bool = True, css_class: str = "") -> str:
    body: list[str] = []
    for index, row in enumerate(rows):
        tag = "th" if header and index == 0 else "td"
        body.append("<tr>" + "".join(_cell(tag, value) for value in row) + "</tr>")
    class_attr = f' class="{css_class}"' if css_class else ""
    return f"<table{class_attr}>" + "".join(body) + "</table>"


def _markdown_html(path: Path) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    parts: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if line.startswith("# "):
            parts.append(f"<h1>{html.escape(line[2:])}</h1>")
            index += 1
            continue
        if line.startswith("## "):
            parts.append(f"<h2>{html.escape(line[3:])}</h2>")
            index += 1
            continue
        if line.startswith("|") and index + 1 < len(lines) and set(lines[index + 1]) <= set("| :-"):
            rows: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
                if not (index > 0 and cells and all(set(cell) <= set("-: ") for cell in cells)):
                    rows.append(cells)
                index += 1
            parts.append(_table(rows))
            continue
        paragraph = [line]
        index += 1
        while index < len(lines) and lines[index].strip() and not lines[index].lstrip().startswith(("#", "|")):
            paragraph.append(lines[index].strip())
            index += 1
        parts.append(f"<p>{'<br>'.join(html.escape(value) for value in paragraph)}</p>")
    return "".join(parts)


def _xlsx_html(path: Path) -> str:
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = book.active
        rows = [[cell for cell in row] for row in sheet.iter_rows(values_only=True)]
    finally:
        book.close()
    return "<h1>Hex Bolt Specification</h1>" + _table(rows, css_class="meta")


def _csv_html(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.reader(stream))
    # 원본의 메타 두 줄은 각각 독립 표, 품목 머리글 이후는 한 표로 만들어
    # pdfplumber가 5개 품목 행과 공통 비고를 기존 CSV와 같은 의미로 읽게 한다.
    quote_rows = rows[2:-1]
    note = rows[-1][1]
    quote = _table(quote_rows, css_class="quote")
    quote = quote.removesuffix("</table>") + (
        f"<tr><td></td><td colspan=\"6\">{html.escape(note)}</td></tr></table>"
    )
    return (
        "<h1>견적서 Q-1105</h1>"
        + _table([rows[0]], header=False, css_class="meta")
        + _table([rows[1]], header=False)
        + quote
    )


def _document(body: str, *, landscape: bool = False) -> str:
    css = BASE_CSS + ("\n@page { size: A4 landscape; margin: 12mm; }\n" if landscape else "")
    return f"<!doctype html><html lang=\"ko\"><meta charset=\"utf-8\"><style>{css}</style><body>{body}</body></html>"


def _print_pdf(chrome: str, source: Path, output: Path, profile: Path) -> None:
    subprocess.run(
        [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-pdf-header-footer",
            f"--user-data-dir={profile}",
            f"--print-to-pdf={output}",
            source.resolve().as_uri(),
        ],
        check=True,
    )
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"PDF 생성 실패: {output}")


def main(names: list[str]) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    TMP.mkdir(parents=True, exist_ok=True)
    chrome = _chrome()
    documents = {
        "spec_01_hexbolt_clean.pdf": _document(_markdown_html(SPECS / "spec_01_hexbolt_clean.md")),
        "spec_02_hexbolt_variant.pdf": _document(_xlsx_html(SPECS / "spec_02_hexbolt_variant.xlsx")),
        "spec_09_mixed_table.pdf": _document(_csv_html(SPECS / "spec_09_mixed_table.csv"), landscape=True),
        "spec_10_mixed_sections.pdf": _document(_markdown_html(SPECS / "spec_10_mixed_sections.md")),
    }
    unknown = sorted(set(names) - set(documents))
    if unknown:
        raise SystemExit(f"모르는 fixture: {', '.join(unknown)}")
    if names:
        documents = {name: documents[name] for name in names}
    with tempfile.TemporaryDirectory(dir=TMP) as temp:
        temp_path = Path(temp)
        profile = temp_path / "chrome-profile"
        for filename, document in documents.items():
            source = temp_path / f"{Path(filename).stem}.html"
            source.write_text(document, encoding="utf-8")
            output = OUTPUT / filename
            _print_pdf(chrome, source, output, profile)
            print(f"{output.relative_to(PROJECT_ROOT)} ({output.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main(sys.argv[1:])
