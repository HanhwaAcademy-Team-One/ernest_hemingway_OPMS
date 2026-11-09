"""문서 파서 Protocol과 확장자별 레지스트리(PRD 7절 01 parse, Step 4).

업로드 파일은 신뢰할 수 없는 입력이다. 상한(settings.upload)을 넘거나 읽을 수 없는 파일은 ParseError로 끝낸다.
ParseError는 재시도하지 않는 오류다. 그래프가 멈추면 실행한 쪽(service.py)이 status=failed와 이유를 기록한다(PRD 11절).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from registry.config import SplitSettings, UploadSettings
from registry.state import Block

BlockKind = Literal["text", "kv", "table_row"]


class ParseError(ValueError):
    """읽을 수 없거나 상한을 넘은 문서. 같은 파일로 다시 실행해도 결과가 같으므로 재시도하지 않는다."""


class DocParser(Protocol):
    def parse(self, path: Path) -> list[Block]: ...


@dataclass(frozen=True)
class TableLayout:
    """문서 안의 표 하나(CR-012 4.4절). 데이터 행 블록이 없는 표는 담지 않는다."""

    header: list[str]  # 머리글 칸(빈 칸은 ""). 블록 text에 쓰인 이름이 아니라 문서에 적힌 그대로다
    block_ids: list[str]  # 데이터 행 블록(원문 순서)
    first_cells: list[str]  # 행마다 첫 열 값(부품 목록형 판정)
    item_col: int | None  # 품명 칸 위치(split.item_name_headers에 맞는 왼쪽 첫 머리글 칸). 없으면 None
    item_cells: list[str]  # 행마다 품명 칸 값(빈 칸은 ""). item_col이 None이면 빈 목록
    column_mismatch: int  # 머리글(표)과 칸 수가 다른 행 수(신호)


@dataclass(frozen=True)
class HeadingLayout:
    """제목 블록(블록 첫 줄이 제목 줄인 text 블록)."""

    level: int
    text: str
    block_id: str


@dataclass(frozen=True)
class DocLayout:
    """parse(path)와 같은 블록에 표·제목 구조를 더한 것. 구조는 분할 계획에만 쓴다(Block에 필드를 더하지 않는다)."""

    blocks: list[Block]  # parse(path)와 같은 블록
    tables: list[TableLayout]
    headings: list[HeadingLayout]
    hidden_headings: int  # 블록 중간·kv 블록에서 찾은 제목 줄 수(경계가 될 수 없다)
    extra_signals: dict[str, Any] = field(default_factory=dict)  # csv 인코딩·구분자·머리글 반복 행


@runtime_checkable
class DocLayoutSource(Protocol):
    def layout(self, path: Path) -> DocLayout: ...


class ParserRegistry:
    """확장자로 파서를 고르고, 형식과 상관없는 상한(파일 크기, 블록 수)을 검사한다. 그 자체로 DocParser다."""

    def __init__(self, upload: UploadSettings, parsers: Mapping[str, DocParser]) -> None:
        self.upload = upload
        self.parsers = dict(parsers)

    @property
    def extensions(self) -> list[str]:
        return sorted(self.parsers)

    def parse(self, path: Path) -> list[Block]:
        parser = self._parser_for(path)
        return self._checked(parser.parse(path))

    def layout(self, path: Path) -> DocLayout:
        """parse와 같은 상한 검사 뒤 확장자별 layout을 읽는다. 파이프라인 노드는 부르지 않는다(서비스의 분할 계획만)."""
        parser = self._parser_for(path)
        if not isinstance(parser, DocLayoutSource):
            raise ParseError(f"이 형식은 문서 구조를 읽지 못합니다({Path(path).suffix.lower()})")
        result = parser.layout(Path(path))
        self._checked(result.blocks)
        return result

    def _parser_for(self, path: Path) -> DocParser:
        """확장자로 파서를 고르고 파일이 있는지, 크기 상한 안인지 본다."""
        path = Path(path)
        suffix = path.suffix.lower()
        parser = self.parsers.get(suffix)
        if parser is None:
            raise ParseError(f"지원하지 않는 파일 형식입니다({suffix or '확장자 없음'}). 가능: {', '.join(self.extensions)}")
        if not path.is_file():
            raise ParseError(f"파일이 없습니다: {path.name}")
        size = path.stat().st_size
        if size > self.upload.max_bytes:
            raise ParseError(f"파일 크기 {size:,}바이트가 상한 {self.upload.max_bytes:,}바이트를 넘습니다")
        return parser

    def _checked(self, blocks: list[Block]) -> list[Block]:
        if not blocks:
            raise ParseError("문서에서 읽을 내용이 없습니다")
        if len(blocks) > self.upload.max_blocks:
            raise ParseError(f"블록 {len(blocks)}개가 상한 {self.upload.max_blocks}개를 넘습니다")
        return blocks


def build_parsers(upload: UploadSettings, split: SplitSettings) -> ParserRegistry:
    """운영 파서 조립(build_context가 부른다).
    split의 item_name_headers(품명 칸 머리글 단어)를 표 머리글을 찾는 파서(엑셀·csv·PDF)와 텍스트 layout에 넘긴다."""
    from registry.parsing.csv import CsvParser
    from registry.parsing.excel import ExcelParser
    from registry.parsing.pdf import PdfParser
    from registry.parsing.text import TextParser

    words = split.item_name_headers
    text = TextParser(words)
    return ParserRegistry(upload, {".md": text, ".txt": text, ".xlsx": ExcelParser(upload, words),
                                   ".csv": CsvParser(upload, words), ".pdf": PdfParser(words)})
