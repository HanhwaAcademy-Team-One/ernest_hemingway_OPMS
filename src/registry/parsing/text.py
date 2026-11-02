"""텍스트 파서(.md·.txt).

- 빈 줄로 문단을 나눈다. 문단 안에서
  - "키: 값"·"키 = 값" 줄은 그 줄 그대로 kind=kv
  - 마크다운 표는 첫 행을 머리글로 쓰고 구분선(|---|)과 함께 블록으로 내지 않는다.
    데이터 행마다 kind=table_row, text는 "머리글1=값1 | 머리글2=값2"(빈 칸은 뺀다)
  - 나머지 연속된 줄은 하나의 kind=text 블록(줄바꿈으로 잇는다. 마크다운 제목 줄도 그대로)
- block_id는 문서 순서대로 b1, b2 …. 같은 파일이면 같은 id가 나온다
gold(data/gold/*.json의 parse.must_contain)가 이 분할을 기대값으로 고정한다.
"""

from __future__ import annotations

import re
from itertools import zip_longest
from pathlib import Path

from registry.parsing.base import BlockKind, ParseError
from registry.state import Block

ENCODINGS = ("utf-8-sig", "cp949")  # 국내 협력사 문서는 cp949인 경우가 있다
MAX_KEY_LENGTH = 40  # 콜론이 든 긴 문장을 kv로 보지 않게 하는 키 길이 상한
# 키(1~MAX_KEY_LENGTH자)는 공백이 아닌 글자로 끝나고(한 글자 키는 예외) 키 뒤 공백은 소유 수량자로 한 번에 먹는다. 키와 공백,
# 공백과 공백이 같은 글자를 나눠 가질 수 없어 역추적이 줄 길이의 제곱이 되지 않는다(원칙 16). 맞는 줄과 key 그룹은 예전 꼴
# ^(?P<key>[^:=|]{1,40}?)\s*(?::\s+|\s+=\s+)(?P<value>\S.*)$ 와 같다.
KV_LINE = re.compile(rf"^(?P<key>[^:=|](?:[^:=|]{{0,{MAX_KEY_LENGTH - 2}}}[^:=|\s])?)"
                     r"(?:\s*+:|\s++=)\s++(?P<value>\S.*)$")
TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")
PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError(f"텍스트 인코딩을 읽지 못했습니다({', '.join(ENCODINGS)}가 아님)")


def table_cells(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") else inner
    return [cell.strip() for cell in inner.split("|")]


def table_row_text(header: list[str], cells: list[str]) -> str:
    pairs = [(h or f"열{i + 1}", v) for i, (h, v) in enumerate(zip_longest(header, cells, fillvalue=""))]
    return " | ".join(f"{h}={v}" for h, v in pairs if v)


def split_blocks(text: str) -> list[tuple[BlockKind, str]]:
    """(kind, text) 목록."""
    out: list[tuple[BlockKind, str]] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for paragraph in PARAGRAPH_BREAK.split(normalized):
        buffer: list[str] = []
        header: list[str] | None = None

        def flush() -> None:
            if buffer:
                out.append(("text", "\n".join(buffer)))
                buffer.clear()

        for raw in paragraph.split("\n"):
            line = raw.strip()
            if not line:
                continue
            if line.startswith("|"):
                flush()
                if TABLE_SEPARATOR.match(line):
                    continue
                if header is None:
                    header = table_cells(line)
                    continue
                row = table_row_text(header, table_cells(line))
                if row:
                    out.append(("table_row", row))
                continue
            header = None  # 표가 끝났다
            if KV_LINE.match(line):
                flush()
                out.append(("kv", line))
            else:
                buffer.append(line)
        flush()
    return out


class TextParser:
    def parse(self, path: Path) -> list[Block]:
        return [Block(block_id=f"b{i}", kind=kind, text=text, page=None, sheet=None, cell=None)
                for i, (kind, text) in enumerate(split_blocks(read_text(path)), start=1)]


# ---------------------------------------------------------------- 원문 보기(CR-006 H18, A-25 전용. 파이프라인은 부르지 않는다)
# 위의 ENCODINGS·read_text·split_blocks·TextParser는 바꾸지 않는다. 아래는 같은 규칙으로 줄 범위를 함께 내는 별도 함수다.
# 둘이 어긋나면 A-25가 줄 범위를 비운다(투영 비교). 고칠 것은 split_spans이고 split_blocks가 아니다.

TextSpan = tuple[BlockKind, str, int, int]  # (kind, text, line_start, line_end). 줄은 1부터, 포함


def decode_text(data: bytes) -> tuple[str, str]:
    """(텍스트, 쓴 인코딩). read_text와 같은 ENCODINGS 순서로 처음 성공한 것. 모두 실패하면 ParseError.
    A-25 전용이다(read_text는 이것을 부르지 않는다)."""
    for encoding in ENCODINGS:
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    raise ParseError(f"텍스트 인코딩을 읽지 못했습니다({', '.join(ENCODINGS)}가 아님)")


def normalized_lines(text: str) -> list[str]:
    """CRLF·CR을 LF로 맞춘 뒤 나눈 줄(split_blocks와 같은 정규화). 목록의 0번이 1번 줄이다."""
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _paragraphs(normalized: str) -> list[tuple[str, int]]:
    """split_blocks와 같은 PARAGRAPH_BREAK로 나눈 (문단, 문단 첫 줄 번호)."""
    out: list[tuple[str, int]] = []
    start, line = 0, 1
    for match in PARAGRAPH_BREAK.finditer(normalized):
        out.append((normalized[start:match.start()], line))
        line += normalized.count("\n", start, match.end())  # 앞 문단부터 이어 센다(처음부터 세면 문단 수의 제곱)
        start = match.end()
    out.append((normalized[start:], line))
    return out


def split_spans(text: str) -> list[TextSpan]:
    """split_blocks와 같은 규칙으로 (kind, text, line_start, line_end)를 낸다. 빈 줄([ \t]만 있는 줄)이 문단 경계이고,
    문단 안의 다른 공백 줄(전각 공백·폼 피드 등)은 건너뛰기만 한다. kv·table_row는 그 줄, text 블록은 버퍼 첫 줄~끝 줄
    (사이에 건너뛴 공백 줄 포함). 표 머리글·구분선 줄은 블록을 내지 않는다."""
    out: list[TextSpan] = []
    for paragraph, first_line in _paragraphs(text.replace("\r\n", "\n").replace("\r", "\n")):
        buffer: list[tuple[str, int]] = []
        header: list[str] | None = None

        def flush() -> None:
            if buffer:
                out.append(("text", "\n".join(line for line, _ in buffer), buffer[0][1], buffer[-1][1]))
                buffer.clear()

        for offset, raw in enumerate(paragraph.split("\n")):
            line, number = raw.strip(), first_line + offset
            if not line:
                continue
            if line.startswith("|"):
                flush()
                if TABLE_SEPARATOR.match(line):
                    continue
                if header is None:
                    header = table_cells(line)
                    continue
                row = table_row_text(header, table_cells(line))
                if row:
                    out.append(("table_row", row, number, number))
                continue
            header = None
            if KV_LINE.match(line):
                flush()
                out.append(("kv", line, number, number))
            else:
                buffer.append((line, number))
        flush()
    return out
