"""사이트(웹 API) 조회 도구. 챗봇이 웹 화면과 같은 API를 호출한다. 실험 코드다.

LLM은 도구 이름과 키·값 입력만 고른다. 어떤 입력이 허용되는지, 어느 경로를 부를지, 응답을 어떤 표로 보여 줄지는 이 모듈의 코드가 정한다.
승인 가능 여부·허용 조치는 서버가 준 값(allowed_actions, approve_blockers)을 그대로 옮기고 여기서 판단하지 않는다.
이번 단계는 조회(GET과 부품 검색 POST)만 한다. 데이터를 바꾸는 API는 부르지 않는다.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

SITE_API_URL = os.environ.get("SITE_API_URL", "http://127.0.0.1:8002/api/v1")
TIMEOUT_SECONDS = 10
UPLOAD_TIMEOUT_SECONDS = 60  # 묶음(zip) 업로드는 서버가 압축을 검사하느라 오래 걸릴 수 있다
MAX_ROWS = 50
LOOKUP_PAGE_SIZE = 100  # 표시 번호(rv-·doc-)를 실제 키로 바꿀 때 문서 목록을 이 크기로 넘긴다
MAX_LOOKUP_PAGES = 20
MAX_CELL_CHARS = 300  # 표 칸에 넣는 중첩 값(JSON)의 길이 상한
MAX_AMBIGUOUS = 10  # 파일 이름이 여러 문서에 걸렸을 때 보여 줄 후보 수
ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
REVIEW_NO = re.compile(r"^rv-\d+$")
DOC_NO = re.compile(r"^doc-\d+$")
RANGE = re.compile(r"^\s*(?P<min>[^.<>=]*?)\s*\.\.\s*(?P<max>[^.<>=]*?)\s*$")


class SiteToolRejected(ValueError):
    """도구 입력이 틀렸다. LLM에게 돌려보내 고치게 한다."""


class SiteNotFound(LookupError):
    """사이트 API가 대상을 찾지 못했다(404)."""


class SiteConflict(RuntimeError):
    """사이트 API가 지금 상태로는 할 수 없다고 했다(409: 회차가 바뀜, 저장분 있음 등). 다시 고쳐 낼 문제가 아니라 사람에게 알린다."""


class SiteAmbiguous(LookupError):
    """파일 이름 일부에 문서가 여러 개 걸렸다. 사람에게 고르게 한다."""

    def __init__(self, value: str, candidates: list[dict[str, Any]]) -> None:
        self.candidates = candidates
        names = ", ".join(f"{d['doc_no']}·{d.get('review_no') or '-'}({d['filename']})" for d in candidates)
        super().__init__(f"'{value}'에 맞는 문서가 {len(candidates)}개입니다: {names}. 어느 것인지 골라 주세요.")


@dataclass(frozen=True)
class Tool:
    method: str
    path: str  # {이름}은 경로 입력. review·doc은 표시 번호를 실제 키로 바꾼다
    summary: str  # 프롬프트에 넣는 설명
    path_args: tuple[str, ...] = ()
    query_args: dict[str, tuple[str, ...] | None] = field(default_factory=dict)  # 값 목록이 있으면 그중 하나만 받는다
    project: str = "generic"


# 서버 계약 값(contracts.py DocStatus·ProposalStatus·Verdict). 문구는 웹 화면과 같다(proposalText.ts STATUS_BADGE, QueueRow.tsx VERDICT).
# 값 목록 밖의 값(예: status=pending)은 사이트가 422로 거절해 한 번을 버렸다(11/08)
DOC_STATUSES = ("uploaded", "processing", "in_review", "needs_review", "registered", "rejected", "failed")
PROPOSAL_STATUS_LABELS = {"draft": "판단 대기", "invalid": "검사 실패", "accepted": "등록 승인·반영 대기", "declined": "웹 반려",
                          "approved": "원본 반영됨·sync 대기", "applied": "새 규칙에 반영됨", "rejected": "관리자 반려",
                          "superseded": "다른 제안으로 반영됨", "queued": "생성 대기", "running": "생성 중", "failed": "생성 실패"}
VERDICT_LABELS = {"confirmed": "확정 중복", "suspected": "중복 의심"}


TOOLS: dict[str, Tool] = {
    "review_queue": Tool("GET", "/review-queue",
                         "검토 대기 목록과 묶음별 건수. 탭 approvable(승인 가능) 안에는 묶음 approvable(승인 가능)과 "
                         "link_required(기존 품번 연결 필요)가 함께 있다. 승인할 수 있는 건을 물으면 tab=approvable만 쓰고 group은 비운다",
                         query_args={"tab": ("all", "approvable", "needs_action"),
                                     "group": ("class_pending", "blocked", "pending_edits", "link_required", "approvable"),
                                     "class": None, "supplier": None, "order": ("oldest", "newest")}, project="queue"),
    "review_detail": Tool("GET", "/drafts/{review}", "검토 건 하나의 초안: 분류, 속성 값, 이슈, 중복 후보, 허용 조치, 승인 차단 사유",
                          path_args=("review",), project="draft"),
    "review_history": Tool("GET", "/reviews/{review}/history", "검토 건의 결정 이력", path_args=("review",)),
    "documents": Tool("GET", "/documents", "올린 문서 목록과 처리 상태", query_args={"status": DOC_STATUSES}, project="documents"),
    "document_status": Tool("GET", "/documents/{doc}/status", "문서 하나의 처리 단계와 상태", path_args=("doc",), project="document"),
    "document_text": Tool("GET", "/documents/{doc}/source/text", "문서의 텍스트 원문과 블록", path_args=("doc",)),
    "parts": Tool("GET", "/parts", "등록된 부품 목록. q는 품번·이름의 글자 일부라 속성 조건(나사 규격·재질·길이) 검색에는 쓰지 않는다. "
                  "class는 클래스 코드", query_args={"q": None, "class": None}, project="parts"),
    "part_detail": Tool("GET", "/parts/{part_no}", "부품 하나의 상세(속성 값, 협력사 품번 등)", path_args=("part_no",), project="part"),
    "part_search": Tool("POST", "/parts/search",
                        "속성 값으로 부품 검색. 속성 조건으로 부품을 찾는 질문은 이것을 먼저 쓴다. class_code 필수이고 상위 클래스(Bolt)도 된다. "
                        "개념형 값은 상위 개념(Stainless)으로 줘도 하위 값(SUS304·SUS316)까지 찾는다. mode=all|similar(비슷한 부품). "
                        "그 밖의 키는 속성 key이고 값은 같음(M8), 범위(20..40), 이상(>=30), 이하(<=30)",
                        project="search"),
    "similar_parts": Tool("POST", "/parts/search",
                          "품번 하나와 비슷한 부품 찾기. 그 부품의 속성 값으로 사이트의 비슷한 부품 검색(mode=similar)을 부른다. "
                          "class_code를 주면 그 클래스(상위 클래스 가능) 안에서, 없으면 그 부품의 클래스 안에서 찾는다",
                          path_args=("part_no",), query_args={"class_code": None}, project="search"),
    "search_properties": Tool("GET", "/classes/{class_code}/search-properties", "클래스에서 검색할 수 있는 속성과 선택지",
                              path_args=("class_code",)),
    "classes": Tool("GET", "/classes", "클래스 트리와 클래스별 부품 수", project="classes"),
    "suppliers": Tool("GET", "/suppliers", "협력사 목록"),
    "ontology_versions": Tool("GET", "/ontology/versions", "온톨로지 버전 목록"),
    "ontology_version": Tool("GET", "/ontology/versions/{version}", "온톨로지 버전 하나의 요약", path_args=("version",)),
    "ontology_diff": Tool("GET", "/ontology/versions/{base}/diff/{target}", "두 온톨로지 버전 비교", path_args=("base", "target")),
    "ontology_proposals": Tool("GET", "/ontology-proposals",
                               "온톨로지 제안 목록. status(웹 문구): " + ", ".join(f"{k} {v}" for k, v in PROPOSAL_STATUS_LABELS.items())
                               + ". 비우면 판단 대기·검사 실패·등록 승인·웹 반려만 나온다",
                               query_args={"status": tuple(PROPOSAL_STATUS_LABELS)}),
    "ontology_proposal": Tool("GET", "/ontology-proposals/{proposal_id}", "온톨로지 제안 하나", path_args=("proposal_id",)),
    "action_status": Tool("GET", "/actions/{action_id}", "승인·반려 같은 재개 작업의 결과", path_args=("action_id",)),
    "upload_batch": Tool("GET", "/upload-batches/{batch_id}", "묶음 업로드 하나의 문서·건너뜀", path_args=("batch_id",)),
}
SEARCH_FIXED_ARGS = ("class_code", "mode")


def tool_catalog() -> str:
    """계획 프롬프트에 넣는 도구 목록."""
    lines = ["  (review 입력은 검토 번호 rv-0001, doc 입력은 문서 번호 doc-0001이고, 둘 다 파일 이름 일부로도 줄 수 있다)"]
    for name, tool in TOOLS.items():
        args = list(tool.path_args) + [f"{k}({'|'.join(v)})" if v else k for k, v in tool.query_args.items()]
        lines.append(f"  - {name}: {tool.summary}" + (f". 입력: {', '.join(args)}" if args else ""))
    return "\n".join(lines)


@dataclass
class SiteCall:
    tool: str
    args: dict[str, str]


@dataclass
class SiteResult:
    request: dict[str, Any]  # 실제로 부른 method·path·query·body
    rows: list[dict[str, Any]]
    facts: dict[str, Any]
    raw: Any
    truncated: bool


def check_call(tool: str, args: list[tuple[str, str]]) -> SiteCall:
    """도구 이름과 입력이 허용된 것인지 본다. 경로 입력은 빠지면 안 되고, 값 목록이 있는 입력은 그중 하나여야 한다."""
    if tool not in TOOLS:
        raise SiteToolRejected(f"없는 사이트 도구: {tool}")
    spec = TOOLS[tool]
    given: dict[str, str] = {}
    for key, value in args:
        if key in given:
            raise SiteToolRejected(f"입력 {key}가 두 번 있다")
        given[key] = value.strip()
    # 빈 값은 '조건 없음'으로 본다. LLM이 status=''처럼 빈 거르기를 넣으면 사이트가 422로 거절해 한 번을 버렸다(11/08 로그)
    given = {k: v for k, v in given.items() if v}
    if tool == "part_search":
        if not given.get("class_code"):
            raise SiteToolRejected("part_search에는 class_code가 필요하다")
        if given.get("mode", "all") not in ("all", "similar"):
            raise SiteToolRejected("mode는 all 또는 similar다")
        if not [k for k in given if k not in SEARCH_FIXED_ARGS]:
            raise SiteToolRejected("part_search에는 속성 조건이 하나 이상 필요하다")
        return SiteCall(tool, given)
    allowed = set(spec.path_args) | set(spec.query_args)
    unknown = sorted(set(given) - allowed)
    if unknown:
        raise SiteToolRejected(f"{tool}이 받지 않는 입력: {unknown}. 받는 입력: {sorted(allowed) or '없음'}")
    missing = [k for k in spec.path_args if not given.get(k)]
    if missing:
        raise SiteToolRejected(f"{tool}에 필요한 입력이 없다: {missing}")
    for key, choices in spec.query_args.items():
        if choices and key in given and given[key] not in choices:
            raise SiteToolRejected(f"{key}는 {'|'.join(choices)} 중 하나다")
    return SiteCall(tool, given)


def criterion(prop_key: str, value: str) -> dict[str, Any]:
    """검색 조건 값 표기를 API의 조건으로 바꾼다."""
    if value.startswith(">="):
        return {"kind": "range", "prop_key": prop_key, "min": value[2:].strip()}
    if value.startswith("<="):
        return {"kind": "range", "prop_key": prop_key, "max": value[2:].strip()}
    match = RANGE.match(value)
    if match:
        bounds = {k: v for k, v in match.groupdict().items() if v}
        return {"kind": "range", "prop_key": prop_key, **bounds}
    return {"kind": "equals", "prop_key": prop_key, "value": value}


class SiteClient:
    def __init__(self, base_url: str = SITE_API_URL, client: httpx.Client | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=TIMEOUT_SECONDS)

    def _send(self, method: str, path: str, query: dict[str, str] | None = None, body: Any = None) -> Any:
        response = self.client.request(method, self.base_url + path, params=query or None, json=body)
        if response.status_code == 404:
            raise SiteNotFound(_detail(response))
        if response.status_code in (400, 422):
            raise SiteToolRejected(f"사이트 API가 입력을 거부했다({response.status_code}): {_detail(response)}")
        if response.status_code == 409:
            raise SiteConflict(_detail(response))
        response.raise_for_status()
        return response.json()

    def _send_file(self, path: str, field_name: str, filename: str, data: bytes) -> Any:
        """파일 하나를 multipart로 보낸다(업로드). 파일 이름은 사이트가 검사하는 데이터일 뿐이다."""
        response = self.client.post(self.base_url + path, files={field_name: (filename, data)}, timeout=UPLOAD_TIMEOUT_SECONDS)
        if response.status_code in (400, 413, 415, 422):
            raise SiteToolRejected(f"사이트가 파일을 받지 않았습니다({response.status_code}): {_detail(response)}")
        if response.status_code in (409, 429):
            raise SiteConflict(_detail(response))
        response.raise_for_status()
        return response.json()

    def _find_document(self, field_name: str, value: str) -> dict[str, Any]:
        """표시 번호로 문서 목록에서 찾는다. 표시 번호는 키가 아니라 사람이 부르는 이름이라 경로에는 실제 키(ULID)를 쓴다."""
        for item in self._documents():
            if item.get(field_name) == value:
                return item
        raise SiteNotFound(f"{value}를 문서 목록에서 찾지 못했다")

    def _documents(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for page in range(1, MAX_LOOKUP_PAGES + 1):
            data = self._send("GET", "/documents", {"page": str(page), "size": str(LOOKUP_PAGE_SIZE)})
            items.extend(data["items"])
            if page * LOOKUP_PAGE_SIZE >= data["total"]:
                break
        return items

    def _find_by_filename(self, value: str) -> dict[str, Any]:
        """파일 이름 일부로 문서를 찾는다. 하나만 걸려야 한다(여러 개면 후보를 알려 주고 다시 고르게 한다)."""
        hits = [d for d in self._documents() if value.lower() in d["filename"].lower()]
        if not hits:
            raise SiteNotFound(f"파일 이름에 '{value}'가 들어간 문서가 없다")
        if len(hits) > 1:
            raise SiteAmbiguous(value, hits[:MAX_AMBIGUOUS])
        return hits[0]

    def resolve(self, key: str, value: str) -> str:
        """검토 건·문서는 실제 키(ULID), 표시 번호(rv-·doc-), 파일 이름 일부 중 하나로 받는다. 경로에는 실제 키만 쓴다."""
        if key not in ("review", "doc"):
            return value
        id_field = "review_id" if key == "review" else "doc_id"
        if ULID.match(value):
            return value
        if REVIEW_NO.match(value):
            return self._find_document("review_no", value)[id_field]
        if DOC_NO.match(value):
            return self._find_document("doc_no", value)[id_field]
        return self._find_by_filename(value)[id_field]

    def _similar(self, call: SiteCall) -> tuple[dict[str, Any], Any, list[dict[str, Any]]]:
        """비슷한 부품: 부품 상세 → 검색 칸 정의 → 비슷한 부품 검색을 차례로 부른다. 조건은 그 부품의 값 중 검색할 수 있는 속성이다."""
        part_no = call.args["part_no"]
        part = self._send("GET", f"/parts/{quote(part_no, safe='')}")
        class_code = call.args.get("class_code") or part["class_code"]
        searchable = {p["prop_key"] for p in self._send("GET", f"/classes/{quote(class_code, safe='')}/search-properties")
                      if "equals" in p["kinds"]}
        criteria = [{"kind": "equals", "prop_key": v["prop_key"], "value": str(v["value"])}
                    for v in part.get("values", []) if v["prop_key"] in searchable and v.get("value") not in (None, "")]
        if not criteria:
            raise SiteNotFound(f"{part_no}에는 {class_code}에서 검색할 수 있는 값이 없다")
        body = {"class_code": class_code, "mode": "similar", "criteria": criteria}
        raw = self._send("POST", "/parts/search", None, body)
        raw = {**raw, "items": [h for h in raw["items"] if h["part_no"] != part_no]}  # 기준 부품 자신은 뺀다
        requests = [{"method": "GET", "path": f"/parts/{part_no}"},
                    {"method": "GET", "path": f"/classes/{class_code}/search-properties"},
                    {"method": "POST", "path": "/parts/search", "body": body}]
        return {"기준 부품": f"{part_no} {part.get('label', '')}", "검색 범위 클래스": class_code}, raw, requests

    def run(self, call: SiteCall) -> SiteResult:
        spec = TOOLS[call.tool]
        if call.tool == "similar_parts":
            extra, raw, requests = self._similar(call)
            rows, facts = project_search(raw)
            facts = {**extra, **facts, "전체": len(raw["items"])}
            request = {"method": "POST", "path": "/parts/search", "query": None, "body": requests[-1]["body"], "steps": requests}
            return SiteResult(request=request, rows=rows[:MAX_ROWS], facts=facts, raw=raw, truncated=len(rows) > MAX_ROWS)
        path = spec.path
        for key in spec.path_args:
            # 경로 입력은 LLM이 고른 값이라 경로 문자로 해석되지 않게 모두 이스케이프한다
            path = path.replace("{" + key + "}", quote(self.resolve(key, call.args[key]), safe=""))
        query = {k: v for k, v in call.args.items() if k in spec.query_args}
        body = None
        if call.tool == "part_search":
            body = {"class_code": call.args["class_code"], "mode": call.args.get("mode", "all"),
                    "criteria": [criterion(k, v) for k, v in call.args.items() if k not in SEARCH_FIXED_ARGS]}
        raw = self._send(spec.method, path, query, body)
        rows, facts = PROJECTIONS.get(spec.project, project_generic)(raw)
        request = {"method": spec.method, "path": path, "query": query or None, "body": body}
        return SiteResult(request=request, rows=rows[:MAX_ROWS], facts=facts, raw=raw, truncated=len(rows) > MAX_ROWS)


def _detail(response: httpx.Response) -> str:
    """오류 응답의 사람이 읽을 문장. 사이트 API는 {error: {code, message}}, FastAPI 검사 오류는 {detail}이다."""
    try:
        data = response.json()
        error = data.get("error") if isinstance(data, dict) else None
        detail = f"{error.get('message')} ({error.get('code')})" if isinstance(error, dict) else data.get("detail", response.text)
    except (ValueError, AttributeError):
        detail = response.text
    return json.dumps(detail, ensure_ascii=False)[:MAX_CELL_CHARS] if not isinstance(detail, str) else detail[:MAX_CELL_CHARS]


# ---------------------------------------------------------------- 응답을 표(rows)와 요약(facts)으로

def _cell(value: Any) -> Any:
    if isinstance(value, (dict, list)) and not (isinstance(value, list) and all(isinstance(v, (str, int, float)) for v in value)):
        text = json.dumps(value, ensure_ascii=False)
        return text if len(text) <= MAX_CELL_CHARS else text[:MAX_CELL_CHARS] + "…"
    return value


def project_generic(raw: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """목록이면 행으로, 객체면 요약으로. 객체 안의 첫 번째 객체 목록(items·entries 등)은 행으로 꺼낸다."""
    if isinstance(raw, list):
        return [{k: _cell(v) for k, v in item.items()} if isinstance(item, dict) else {"값": item} for item in raw], {}
    if not isinstance(raw, dict):
        return [], {"값": raw}
    list_key = next((k for k, v in raw.items() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)), None)
    rows = [{k: _cell(v) for k, v in item.items()} for item in raw[list_key]] if list_key else []
    facts = {k: _cell(v) for k, v in raw.items() if k != list_key}
    return rows, facts


# 검토 대기 건수의 이름. 웹 화면(web/src/pages/queue/query.ts의 TAB_LABELS·GROUP_LABELS, ReviewQueuePage의 탭 건수)과 같은 말을 쓴다.
# 이름을 따로 지으면 뜻이 달라진다(예: '바로 승인 가능'이라 부르자 '바로 승인할 수 있는 건'에 묶음 3건으로 답했다). 모르는 키는 그대로 둔다
QUEUE_COUNT_LABELS = {"total": "탭 · 전체", "approvable_total": "탭 · 승인 가능", "needs_action_total": "탭 · 조치 필요",
                      "class_pending": "묶음 · 클래스 지정 필요", "blocked": "묶음 · 오류 해결 필요",
                      "pending_edits": "묶음 · 저장분 반영 필요", "link_required": "묶음 · 기존 품번 연결 필요",
                      "approvable": "묶음 · 승인 가능"}
QUEUE_GROUP_LABELS = {k: v.split(" · ", 1)[1] for k, v in QUEUE_COUNT_LABELS.items() if v.startswith("묶음")}


def project_queue(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = []
    for item in raw["items"]:
        reasons = item.get("review_reasons") or {}
        labels = [f"{r.get('label') or r.get('code')}" + (f" {r['count']}건" if r.get("count") else "") for r in reasons.get("reasons", [])]
        group = reasons.get("group")
        rows.append({"검토 번호": item["review_no"], "파일": item["filename"], "상태": item["status"],
                     "묶음": QUEUE_GROUP_LABELS.get(group, group),
                     "승인 가능": reasons.get("approvable"), "차단 사유 수": reasons.get("blocker_count"),
                     "사유": labels, "중복 후보 수": reasons.get("duplicate_count"), "품번": item.get("part_no"),
                     "문서 번호": item["doc_no"]})
    facts = {"이 목록의 건수": raw["total"]}
    facts.update({f"검토 대기 {QUEUE_COUNT_LABELS.get(k, k)}": v for k, v in raw["counts"].items()})
    return rows, facts


def recheck_hint_text(hint: dict[str, Any] | None) -> str | None:
    """웹 재확인 띠의 품번 목록(recheckParts)과 같은 모양. 없으면 None."""
    if not hint:
        return None
    rest = hint["total"] - len(hint["part_nos"])
    return ", ".join(hint["part_nos"]) + (f" 외 {rest}건" if rest > 0 else "")


def project_draft(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [{"속성": p.get("label") or p["prop_key"], "값": p.get("value"), "단위": p.get("unit"), "원문 값": p.get("raw_value"),
             "근거 원문": p.get("raw_text"), "후보": p.get("candidates"), "방법": p.get("methods")} for p in raw["properties"]]
    klass = raw.get("class") or {}
    facts = {
        "검토 번호": raw["review_no"], "문서 번호": raw["doc_no"], "파일": (raw.get("document") or {}).get("filename"),
        "검토 회차": raw.get("review_round"), "온톨로지 버전": raw.get("ontology_version"),
        "분류": f"{klass.get('label')} ({klass.get('code')})" if klass.get("code") else None, "분류 근거": klass.get("reason"),
        "이슈": [f"[{i['level']}] {i['code']}: {i['message']}" for i in raw.get("issues", [])],
        "중복 후보": [f"{d['part_no']} {d.get('label', '')} ({VERDICT_LABELS.get(d.get('verdict'), d.get('verdict'))}, 점수 {d.get('score')})"
                    for d in raw.get("duplicates", [])],
        "허용 조치(allowed_actions)": raw.get("allowed_actions"), "승인 차단 사유(approve_blockers)": raw.get("approve_blockers"),
        # 중복 다시 확인(recheck)은 allowed_actions가 아니라 resume_actions에 있다(추출 뒤에만). 웹도 이 값으로 버튼을 그린다
        "재개 조치(resume_actions, recheck는 중복 다시 확인)": raw.get("resume_actions"),
        "재확인 필요(검토하는 사이 같은 조회 범위로 등록된 새 품번)": recheck_hint_text((raw.get("document") or {}).get("recheck")),
        "저장된 수정(pending_edits)": raw.get("pending_edits") or None,
    }
    return rows, facts


def project_documents(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [{"문서 번호": d["doc_no"], "파일": d["filename"], "상태": d["status"], "검토 번호": d.get("review_no"),
             "현재 단계": d.get("current_stage"), "품번": d.get("part_no"), "실패 사유": d.get("failed_reason"),
             "올린 시각": d.get("uploaded_at")} for d in raw["items"]]
    return rows, {"전체": raw["total"]}


def project_document(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [{"단계": s["name"], "상태": s["state"]} for s in raw.get("stages", [])]
    facts = {k: _cell(v) for k, v in raw.items() if k != "stages"}
    return rows, facts


def project_parts(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [{"품번": p["part_no"], "이름": p.get("label"), "클래스": p.get("class_label"), "등록 시각": p.get("created_at")}
            for p in raw["items"]]
    return rows, {"전체": raw["total"]}


def project_part(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [{"속성": v.get("label") or v["prop_key"], "값": v.get("display")} for v in raw.get("values", [])]
    facts = {k: _cell(v) for k, v in raw.items() if k not in ("values", "path")}
    return rows, facts


def project_search(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows = [{"품번": h["part_no"], "이름": h.get("label"), "클래스": h.get("class_label"), "점수": h.get("score"),
             "맞은 조건": [f"{m['prop_key']}={m.get('display')}{'' if m.get('hit') else '(불일치)'}" for m in h.get("matched", [])]}
            for h in raw["items"]]
    facts = {"전체": raw["total"], "방식": raw.get("mode"), "조건": [c.get("display") for c in raw.get("criteria", [])],
             "조건 설명": [n for c in raw.get("criteria", []) for n in c.get("notes", [])]}
    return rows, facts


def project_classes(raw: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def walk(node: dict[str, Any], depth: int) -> None:
        rows.append({"클래스": "  " * depth + node["label"], "코드": node["code"], "말단": node.get("leaf"), "부품 수": node.get("part_count")})
        for child in node.get("children", []):
            walk(child, depth + 1)

    for root in raw:
        walk(root, 0)
    return rows, {}


PROJECTIONS: dict[str, Callable[[Any], tuple[list[dict[str, Any]], dict[str, Any]]]] = {
    "generic": project_generic, "queue": project_queue, "draft": project_draft, "documents": project_documents,
    "document": project_document, "parts": project_parts, "part": project_part, "search": project_search, "classes": project_classes,
}
