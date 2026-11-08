"""사이트 도움말 데이터. LLM은 항목 id만 고르고, 답 문장과 화면 종류는 이 모듈이 정한다."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).parent
GUIDE_PATH = HERE / "site_guide.yaml"
MAX_GUIDE_ITEMS = 5
UNVERIFIED = "확인 필요"

# 검토 건 하나의 화면은 실제 review_id가 있어야 열 수 있다. 일반 안내에서는 검토 대기에서 건을 고르게 한다.
LINK_PAGE = {"review": "review_queue"}


class GuideRejected(ValueError):
    """LLM이 안내서에 없는 id를 골랐거나 입력 상한을 넘겼다."""


@dataclass(frozen=True)
class GuideItem:
    id: str
    label: str
    answer: str
    page: str | None


def _verified(values: list[Any]) -> list[str]:
    """사람이 확인하지 않은 줄은 답과 계획 목록 모두에서 뺀다."""
    return [value for value in values if isinstance(value, str) and UNVERIFIED not in value]


def _bullets(heading: str, values: list[str]) -> str:
    return heading + "\n" + "\n".join(f"• {value}" for value in values)


def _steps(heading: str, values: list[str]) -> str:
    return heading + "\n" + "\n".join(f"{i}. {value}" for i, value in enumerate(values, 1))


@lru_cache(maxsize=1)
def items() -> dict[str, GuideItem]:
    raw = yaml.safe_load(GUIDE_PATH.read_text(encoding="utf-8"))
    found: dict[str, GuideItem] = {}

    flow = raw["flow"]
    flow_lines = _verified(flow.get("steps", []))
    flow_answer = flow["summary"] + ("\n\n" + _steps("전체 순서", flow_lines) if flow_lines else "")
    found["flow"] = GuideItem("flow", flow["title"], flow_answer, "upload")

    for page in raw.get("pages", []):
        page_id, title = page["id"], page["title"]
        link_page = LINK_PAGE.get(page["page"], page["page"])
        summary = page.get("summary")
        if isinstance(summary, str) and UNVERIFIED not in summary:
            item_id = f"{page_id}.summary"
            found[item_id] = GuideItem(item_id, f"{title} 소개", summary, link_page)
        for key, heading, label in (("can", "할 수 있는 것", "기능"), ("how", "이용 방법", "방법")):
            values = _verified(page.get(key, []))
            if values:
                item_id = f"{page_id}.{key}"
                render = _bullets if key == "can" else _steps
                found[item_id] = GuideItem(item_id, f"{title} {label}", render(f"{title} — {heading}", values), link_page)
        for i, faq in enumerate(page.get("faq", [])):
            question, answer = faq.get("q"), faq.get("a")
            if not isinstance(question, str) or not isinstance(answer, str) or UNVERIFIED in question or UNVERIFIED in answer:
                continue
            item_id = f"{page_id}.faq.{i}"
            found[item_id] = GuideItem(item_id, question, answer, link_page)

    chatbot = raw.get("chatbot")
    if chatbot:
        can, cannot = _verified(chatbot.get("can", [])), _verified(chatbot.get("cannot", []))
        sections = [chatbot["summary"]]
        if can:
            sections.append(_bullets("할 수 있는 것", can))
        if cannot:
            sections.append(_bullets("할 수 없는 것", cannot))
        found["chatbot"] = GuideItem("chatbot", chatbot["title"], "\n\n".join(sections), None)
    return found


def catalog() -> str:
    """계획 LLM에 보여 줄 짧은 목록. 답 본문은 프롬프트에 넣지 않는다."""
    return "\n".join(f"  - {item.id}: {item.label}" for item in items().values())


def select(item_ids: list[str]) -> tuple[str, list[str], list[str]]:
    """고른 id의 문장, 실제 사용한 id, 연결할 화면을 돌려준다."""
    selected = list(dict.fromkeys(item_ids))
    if not selected:
        raise GuideRejected("site_guide에는 guide_ids가 하나 이상 필요하다")
    if len(selected) > MAX_GUIDE_ITEMS:
        raise GuideRejected(f"site_guide는 한 번에 {MAX_GUIDE_ITEMS}개 항목까지만 고른다")
    unknown = [item_id for item_id in selected if item_id not in items()]
    if unknown:
        raise GuideRejected(f"사이트 안내에 없는 id다: {unknown}")
    picked = [items()[item_id] for item_id in selected]
    pages = list(dict.fromkeys(item.page for item in picked if item.page))
    return "\n\n".join(item.answer for item in picked), selected, pages


__all__ = ["GuideRejected", "MAX_GUIDE_ITEMS", "catalog", "items", "select"]
