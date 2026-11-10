"""사이트 안내 데이터 로더(PRD-chatbot 5·11절). data/chat/site_guide.yaml은 사람이 검토한 안내이고, 이 모듈이 항목 id를 만든다.

- 항목 id: flow, <page>.summary, <page>.can, <page>.how, <page>.<section>, <page>.faq.<번호>, chatbot
  (<page> 단독은 <page>.summary의 별칭이다. 문답 번호는 파일 순서이고 "확인 필요"로 빠진 문답의 번호도 유지된다)
- "확인 필요"가 든 줄·문답·소개는 답에서 뺀다(항목 목록에도 없다). 사람이 확인한 뒤 표시를 지우면 항목이 생긴다.
- screen은 안내 끝의 이동 버튼 화면이다. id가 필요 없는 목록 화면만 허용한다(검토 건·부품 하나로 가는 링크는 안내가 만들지 않는다).
- 이 파일은 노드가 아니라 챗봇 스킬이 읽는 안내 데이터다(원칙 2의 온톨로지 YAML이 아니다).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from registry.config import PROJECT_ROOT
from registry.contracts import ChatScreen

GUIDE_PATH = PROJECT_ROOT / "data" / "chat" / "site_guide.yaml"
UNVERIFIED = "확인 필요"
GUIDE_ITEMS_MAX = 5  # site_guide 한 번에 고를 수 있는 항목 수(PRD-chatbot 5절)
SUMMARY = "summary"
RESERVED_SECTION_IDS = frozenset({SUMMARY, "can", "how", "faq"})
ITEM_ID_PATTERN = r"^[a-z][a-z0-9_]*$"
# 이동 버튼을 붙일 수 있는 화면: id가 필요 없는 목록 화면
LIST_SCREENS: frozenset[str] = frozenset({"review_queue", "documents", "parts", "ontology_versions", "ontology_proposals"})


class GuideDataError(ValueError):
    """안내 파일이 약속한 모양이 아니다(시작 때 한 번 난다)."""


def _list_screen(value: str | None) -> str | None:
    if value is not None and value not in LIST_SCREENS:
        raise ValueError(f"안내 화면은 목록 화면만 쓸 수 있습니다: {sorted(LIST_SCREENS)}")
    return value


Screen = Annotated[ChatScreen | None, AfterValidator(_list_screen)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Faq(_Model):
    q: str
    a: str


class _Section(_Model):
    id: str = Field(pattern=ITEM_ID_PATTERN)
    title: str
    lines: list[str]


class _Flow(_Model):
    title: str
    summary: str
    steps: list[str] = Field(default_factory=list)
    screen: Screen = None
    source: str | None = None


class _Page(_Model):
    id: str = Field(pattern=ITEM_ID_PATTERN)
    title: str
    screen: Screen = None
    summary: str | None = None
    can: list[str] = Field(default_factory=list)
    how: list[str] = Field(default_factory=list)
    sections: list[_Section] = Field(default_factory=list)
    faq: list[_Faq] = Field(default_factory=list)
    source: str | None = None


class _Chatbot(_Model):
    title: str
    summary: str
    can: list[str] = Field(default_factory=list)
    cannot: list[str] = Field(default_factory=list)
    source: str | None = None


class _File(_Model):
    flow: _Flow
    pages: list[_Page]
    chatbot: _Chatbot


@dataclass(frozen=True)
class GuideItem:
    """안내 항목 하나. text는 답에 그대로 나가는 사람이 검토한 문장이다."""

    item_id: str
    title: str
    text: str
    screen: ChatScreen | None


@dataclass(frozen=True)
class GuideData:
    """로드한 안내. items는 파일 순서다."""

    items: dict[str, GuideItem]

    def resolve(self, item_id: str) -> str | None:
        """항목 id 또는 쪽 id(= <page>.summary)를 항목 id로 바꾼다. 없으면 None."""
        if item_id in self.items:
            return item_id
        alias = f"{item_id}.{SUMMARY}"
        return alias if alias in self.items else None

    def ids(self) -> list[str]:
        return list(self.items)

    def catalog_lines(self) -> list[str]:
        """계획 LLM에 보이는 목록: '<id>: <제목>'."""
        return [f"{item.item_id}: {item.title}" for item in self.items.values()]


def _verified(values: Iterable[str]) -> list[str]:
    """사람이 확인하지 않은 줄은 뺀다."""
    return [value for value in values if UNVERIFIED not in value]


def _bullets(heading: str, lines: Sequence[str]) -> str:
    return heading + "\n" + "\n".join(f"• {line}" for line in lines)


def _steps(heading: str, lines: Sequence[str]) -> str:
    return heading + "\n" + "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))


def _flow_item(flow: _Flow) -> GuideItem:
    steps = _verified(flow.steps)
    text = flow.summary + ("\n\n" + _steps("전체 순서", steps) if steps else "")
    return GuideItem("flow", flow.title, text, flow.screen)


def _page_items(page: _Page) -> list[GuideItem]:
    out: list[GuideItem] = []
    if page.summary and UNVERIFIED not in page.summary:
        out.append(GuideItem(f"{page.id}.{SUMMARY}", f"{page.title} 소개", page.summary, page.screen))
    can, how = _verified(page.can), _verified(page.how)
    if can:
        out.append(GuideItem(f"{page.id}.can", f"{page.title} 기능", _bullets(f"{page.title} - 할 수 있는 것", can), page.screen))
    if how:
        out.append(GuideItem(f"{page.id}.how", f"{page.title} 방법", _steps(f"{page.title} - 이용 방법", how), page.screen))
    for section in page.sections:
        if section.id in RESERVED_SECTION_IDS:
            raise GuideDataError(f"{page.id}: 절 id '{section.id}'는 예약어입니다")
        lines = _verified(section.lines)
        if lines:
            out.append(GuideItem(f"{page.id}.{section.id}", f"{page.title} - {section.title}",
                                 _bullets(f"{page.title} - {section.title}", lines), page.screen))
    for number, faq in enumerate(page.faq):
        if UNVERIFIED not in faq.q and UNVERIFIED not in faq.a:
            out.append(GuideItem(f"{page.id}.faq.{number}", faq.q, faq.a, page.screen))
    return out


def _chatbot_item(chatbot: _Chatbot) -> GuideItem:
    can, cannot = _verified(chatbot.can), _verified(chatbot.cannot)
    parts = [chatbot.summary]
    if can:
        parts.append(_bullets("할 수 있는 것", can))
    if cannot:
        parts.append(_bullets("할 수 없는 것", cannot))
    return GuideItem("chatbot", chatbot.title, "\n\n".join(parts), None)


def parse_guide(raw: object) -> GuideData:
    """읽은 YAML 값에서 안내 항목을 만든다. 모양이 틀리거나 id가 겹치면 GuideDataError."""
    try:
        data = _File.model_validate(raw)
    except ValidationError as exc:
        raise GuideDataError(f"안내 파일 모양이 틀립니다: {exc.error_count()}건 ({exc.errors(include_input=False)[0]['loc']})") from None
    items: dict[str, GuideItem] = {}
    built = [_flow_item(data.flow), *(i for page in data.pages for i in _page_items(page)), _chatbot_item(data.chatbot)]
    for item in built:
        if item.item_id in items:
            raise GuideDataError(f"안내 항목 id가 겹칩니다: {item.item_id}")
        items[item.item_id] = item
    return GuideData(items=items)


def load_guide(path: Path | None = None) -> GuideData:
    """안내 파일(기본 data/chat/site_guide.yaml)을 읽는다."""
    target = path or GUIDE_PATH
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    return parse_guide(raw)


__all__ = ["GUIDE_ITEMS_MAX", "GUIDE_PATH", "LIST_SCREENS", "UNVERIFIED", "GuideData", "GuideDataError", "GuideItem",
           "load_guide", "parse_guide"]
