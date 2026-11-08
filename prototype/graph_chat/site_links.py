"""웹 화면 바로 가기 링크. 실험 코드다.

- 주소는 web/src/App.tsx의 Route와 같고, 이름은 왼쪽 메뉴(web/src/components/Layout.tsx NAV)·화면 제목 문구다.
- 링크는 코드가 서버 값(실제 검토 키, 품번, 이미 검사한 도구 입력)으로만 만든다. LLM은 주소를 쓰지 않는다(없는 화면을 지어내지 않게).
- 경로에 들어가는 값은 모두 URL 이스케이프한다. 화면은 링크 이름을 글자로만 그린다.
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import quote, urlencode

WEB_URL = os.environ.get("SITE_WEB_URL", "http://127.0.0.1:5173").rstrip("/")
MAX_LINKS = 6  # 답 하나에 붙이는 링크 수 상한
MAX_ITEM_LINKS = 4  # 그중 검토 건·부품 하나하나로 가는 링크 수 상한

# 화면 이름과 주소. 이름은 왼쪽 메뉴 문구
PAGES = {
    "upload": ("문서 업로드", "/upload"),
    "documents": ("처리 현황", "/documents"),
    "review_queue": ("검토 대기", "/review"),
    "parts": ("등록 부품 목록", "/parts"),
    "ontology_versions": ("스키마 버전", "/ontology/versions"),
    "ontology_proposals": ("온톨로지 제안", "/ontology/proposals"),
}
# 사이트 도구 입력 중 웹 화면 주소에서도 같은 이름으로 받는 것
# (ReviewQueuePage의 parseQueueParams, StatusPage·PartsPage·ProposalsPage의 searchParams)
PAGE_QUERY = {
    "review_queue": ("tab", "group", "class", "supplier", "order"),
    "documents": ("status",),
    "parts": ("q", "class"),
    "ontology_proposals": ("status",),
}
TOOL_PAGE = {"document_status": "documents", "document_text": "documents", "upload_batch": "documents",
             "part_search": "parts", "classes": "parts", "search_properties": "parts", "ontology_versions": "ontology_versions"}
PROPOSAL_PATH = re.compile(r"^/ontology-proposals/([^/?]+)$")


def link(label: str, path: str, query: dict[str, Any] | None = None) -> dict[str, str]:
    q = {k: v for k, v in (query or {}).items() if v}
    return {"label": label, "href": WEB_URL + path + (f"?{urlencode(q)}" if q else "")}


def page_link(page: str, query: dict[str, Any] | None = None) -> dict[str, str]:
    label, path = PAGES[page]
    return link(f"{label} 화면", path, query)


def review_link(review_no: str, review_id: str) -> dict[str, str]:
    return link(f"{review_no} 검토 화면", "/review/" + quote(review_id, safe=""))


def part_link(part_no: str) -> dict[str, str]:
    return link(f"{part_no} 부품 상세", "/parts/" + quote(part_no, safe=""))


def tool_links(tool: str, args: dict[str, str], request_path: str) -> list[dict[str, str]]:
    """사이트 조회 도구가 보여 준 것과 같은 웹 화면. 검토 건·부품 하나하나는 refs·parts로 따로 붙인다."""
    if tool in PAGE_QUERY:
        return [page_link(tool, {k: args.get(k) for k in PAGE_QUERY[tool]})]
    if tool in TOOL_PAGE:
        return [page_link(TOOL_PAGE[tool])]
    if tool in ("part_detail", "similar_parts") and args.get("part_no"):
        return [part_link(args["part_no"])]
    if tool == "ontology_version" and args.get("version"):
        return [link(f"스키마 {args['version']} 화면", "/ontology/versions/" + quote(args["version"], safe=""))]
    if tool == "ontology_diff" and args.get("base") and args.get("target"):
        return [link(f"스키마 {args['base']} → {args['target']} 비교 화면",
                     f"/ontology/versions/{quote(args['base'], safe='')}/diff/{quote(args['target'], safe='')}")]
    match = PROPOSAL_PATH.match(request_path)
    if tool == "ontology_proposal" and match:
        return [link("온톨로지 제안 화면", "/ontology/proposals/" + match.group(1))]  # 사이트가 이미 이스케이프한 경로 조각
    return []


def collect(*groups: list[dict[str, str]]) -> list[dict[str, str]]:
    """같은 주소는 한 번만, 상한까지."""
    seen: set[str] = set()
    out = []
    for group in groups:
        for item in group:
            if item["href"] not in seen:
                seen.add(item["href"])
                out.append(item)
    return out[:MAX_LINKS]


__all__ = ["MAX_ITEM_LINKS", "WEB_URL", "collect", "page_link", "part_link", "review_link", "tool_links"]
