"""문서 파서 Protocol과 확장자별 레지스트리(PRD 7절 01 parse, Step 4).

업로드 파일은 신뢰할 수 없는 입력이다. 상한(settings.upload)을 넘거나 읽을 수 없는 파일은 ParseError로 끝낸다.
ParseError는 재시도하지 않는 오류다. 그래프가 멈추면 실행한 쪽(service.py)이 status=failed와 이유를 기록한다(PRD 11절).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Protocol

from registry.config import UploadSettings
from registry.state import Block

BlockKind = Literal["text", "kv", "table_row"]


class ParseError(ValueError):
    """읽을 수 없거나 상한을 넘은 문서. 같은 파일로 다시 실행해도 결과가 같으므로 재시도하지 않는다."""


class DocParser(Protocol):
    def parse(self, path: Path) -> list[Block]: ...


class ParserRegistry:
    """확장자로 파서를 고르고, 형식과 상관없는 상한(파일 크기, 블록 수)을 검사한다. 그 자체로 DocParser다."""

    def __init__(self, upload: UploadSettings, parsers: Mapping[str, DocParser]) -> None:
        self.upload = upload
        self.parsers = dict(parsers)

    @property
    def extensions(self) -> list[str]:
        return sorted(self.parsers)

    def parse(self, path: Path) -> list[Block]:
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
        blocks = parser.parse(path)
        if not blocks:
            raise ParseError("문서에서 읽을 내용이 없습니다")
        if len(blocks) > self.upload.max_blocks:
            raise ParseError(f"블록 {len(blocks)}개가 상한 {self.upload.max_blocks}개를 넘습니다")
        return blocks


def build_parsers(upload: UploadSettings) -> ParserRegistry:
    """운영 파서 조립(build_context가 부른다). PDF·Docling은 뼈대 범위가 아니다."""
    from registry.parsing.excel import ExcelParser
    from registry.parsing.text import TextParser

    text = TextParser()
    return ParserRegistry(upload, {".md": text, ".txt": text, ".xlsx": ExcelParser(upload)})
