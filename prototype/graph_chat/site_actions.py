"""사이트 쓰기 도구(2단계): 승인·반려·수정·클래스 지정·중복 다시 확인. 실험 코드다.

챗봇은 바로 실행하지 않는다. 질문을 받으면 확인 카드만 만들고(쓰기 없음), 사람이 카드의 버튼을 눌러야 웹 API를 부른다.
- 카드는 서버(이 프로세스)에 저장하고 화면에는 카드 번호만 준다. 화면이 경로·본문을 바꿔 보내도 쓰이지 않는다. 한 번만 쓸 수 있다.
- 카드를 만들 때의 검토 회차(review_round)를 본문에 넣는다. 그사이 그 건이 바뀌었으면 사이트 API가 거절한다.
- 버튼을 켤지는 웹 검토 화면(web/src/pages/ReviewPage.tsx의 approveReasons)과 같은 서버 값으로만 정한다. 여기서 새로 판단하지 않는다.
- 실행 결과는 GET /actions/{action_id}로만 판정한다.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from site_tools import QUEUE_GROUP_LABELS, VERDICT_LABELS, SiteClient, SiteNotFound, SiteToolRejected, recheck_hint_text

ACTIONS = ("approve", "reject", "edit", "set_class", "recheck")
UPLOADS = ("upload", "upload_batch")
ACTION_LABELS = {"approve": "승인", "reject": "반려", "edit": "수정 반영", "set_class": "클래스 지정", "recheck": "중복 다시 확인", "upload": "업로드",
                 "upload_batch": "묶음 업로드"}
# 업로드 확장자. CLAUDE.md '단건 실행'과 웹 업로드의 허용(md·txt·xlsx), 묶음은 zip
DOC_EXTENSIONS = (".md", ".txt", ".xlsx")
BATCH_EXTENSIONS = (".zip",)
DOC_DONE = ("in_review", "needs_review", "registered", "rejected", "failed")  # 처리가 끝난 문서 상태
UPLOAD_WAIT_SECONDS = 90  # 업로드 뒤 처리 결과를 기다리는 최대 시간(분류·추출에 LLM을 부른다)
UPLOAD_POLL_SECONDS = 1.0
SKIP_LABELS = {"unsafe_path": "안전하지 않은 경로", "system_file": "시스템 파일", "symlink": "심볼릭 링크", "encrypted": "암호화됨",
               "unsupported_compression": "지원하지 않는 압축", "nested_archive": "압축 안의 압축", "unsupported_type": "지원하지 않는 형식",
               "name_too_long": "이름이 너무 김", "too_large": "너무 큼", "empty": "빈 파일", "not_xlsx": "xlsx가 아님",
               "duplicate_path": "같은 경로가 두 번"}
# 서버의 allowed_actions에서 각 조치를 가리키는 이름. 중복 다시 확인은 웹처럼 resume_actions에서 본다(추출 뒤에만 있다)
ALLOWED_NAME = {"approve": "approve", "reject": "reject", "edit": "edit", "set_class": "set_class", "recheck": "recheck"}
# 재개 API 경로(POST /drafts/{review_id}/<경로>). edit는 PATCH 저장 → apply 두 번이라 따로 부른다
RESUME_PATHS = {"approve": "approve", "reject": "reject", "set_class": "class", "recheck": "recheck"}
# 웹 검토 화면(ReviewPage.tsx)의 중복 다시 확인 문구
RECHECK_NOTE = "값은 그대로 두고 중복 후보만 지금 부품 마스터로 다시 찾습니다"
RECHECK_PENDING = "저장분을 서버에 반영하면 중복도 다시 확인합니다"
# 반려 사유. 웹(web/src/pages/review/types.ts REJECT_REASONS)과 같은 코드·문구
REJECT_REASONS = {"KEY_PROPERTY_GAP": "핵심 속성은 같지만 다른 부품", "LOW_QUALITY": "문서 품질이 낮아 추출 불가",
                  "NOT_PART": "부품 문서가 아님", "DUPLICATE_DOC": "같은 문서를 다시 올림", "OTHER": "기타"}
CARD_TTL_SECONDS = 900
ACTION_WAIT_SECONDS = 60  # 실행 뒤 결과를 기다리는 최대 시간. 넘으면 화면이 다시 확인한다
ACTION_POLL_SECONDS = 0.5
REVIEWER_SUFFIX = " · 챗봇"  # 결정 이력에서 챗봇을 거쳐 실행한 것을 구분한다(사람이 버튼을 눌렀다는 뜻)
MAX_REVIEWER_CHARS = 200 - len(REVIEWER_SUFFIX)
MAX_COMMENT_CHARS = 1000
CLEAR_VALUES = ("", "(비움)", "null", "없음")
ARGS = {"approve": ("review", "link_to", "accept_conflicts", "comment"), "reject": ("review", "reject_reason", "comment"),
        "set_class": ("review", "class_code", "comment"), "recheck": ("review", "comment"),
        "edit": ("review",)}  # edit의 나머지 키는 속성 key


def action_catalog() -> str:
    reasons = ", ".join(f"{k}({v})" for k, v in REJECT_REASONS.items())
    return "\n".join([
        "  - approve: 승인. 입력 review, link_to(기존 품번에 연결할 때 그 품번), accept_conflicts(true: 연결 대상과의 핵심 속성 차이를 확인함. "
        "사용자가 그렇게 말했을 때만), comment",
        f"  - reject: 반려. 입력 review, reject_reason({reasons} 중 하나. 사용자가 사유를 말하지 않았으면 비운다), comment",
        "  - edit: 속성 값 고치기(저장 후 서버에 반영). 입력 review, 그리고 고칠 속성 key=새 값(개념형은 개념 코드, 지우려면 '(비움)')",
        "  - set_class: 클래스 지정. 입력 review, class_code, comment",
        f"  - recheck: 중복 다시 확인('다시 검사·중복 다시 봐줘'). {RECHECK_NOTE}. 입력 review, comment",
    ])


@dataclass
class Card:
    card_id: str
    action: str
    review_id: str
    review_no: str
    review_round: int
    body: dict[str, Any]  # reviewer를 뺀 본문. reviewer는 실행할 때 넣는다
    needs: list[str]  # 실행 전에 사람이 정해야 하는 것(reject_reason)
    created: float = field(default_factory=time.monotonic)
    used: bool = False
    file: tuple[str, bytes] | None = None  # 업로드할 파일(이름, 내용). 카드와 함께 메모리에만 둔다


class CardStore:
    """확인 카드. 이 프로세스 메모리에만 있다(실험). 서버를 다시 띄우면 사라진다."""

    def __init__(self) -> None:
        self._cards: dict[str, Card] = {}

    def add(self, card: Card) -> None:
        now = time.monotonic()
        self._cards = {k: c for k, c in self._cards.items() if now - c.created < CARD_TTL_SECONDS}
        self._cards[card.card_id] = card

    def take(self, card_id: str) -> Card:
        """한 번만 꺼낼 수 있다. 실행 요청이 실패해도 카드는 다시 쓰지 않는다(새로 만들게 한다)."""
        card = self._cards.get(card_id)
        if card is None or time.monotonic() - card.created >= CARD_TTL_SECONDS:
            raise SiteToolRejected("카드가 없거나 시간이 지났습니다. 다시 요청해 주세요")
        if card.used:
            raise SiteToolRejected("이미 실행한 카드입니다")
        card.used = True
        return card


def blocker_text(draft: dict[str, Any], blocker: str) -> str:
    """approve_blockers('code:prop_key')를 그 이슈의 서버 메시지로 바꾼다. 웹의 isFeedback과 같은 짝짓기다."""
    for issue in draft.get("issues", []):
        if f"{issue['code']}:{issue.get('prop_key') or '-'}" == blocker:
            return issue["message"]
    return blocker


def duplicate_lines(draft: dict[str, Any]) -> list[str]:
    """중복 후보 한 줄씩. 판정은 웹 화면의 말로 옮긴다."""
    return [f"{d['part_no']} ({VERDICT_LABELS.get(d.get('verdict'), d.get('verdict'))}"
            + (f", 핵심 속성 다름: {', '.join(d['conflicts'])}" if d.get("conflicts") else "") + ")" for d in draft["duplicates"]]


def approve_reasons(draft: dict[str, Any], link_to: str | None, accept_conflicts: bool) -> list[str]:
    """승인 버튼을 끌 이유. web/src/pages/ReviewPage.tsx의 approveReasons와 같은 서버 값·같은 순서다(입력 중 칸은 챗봇에 없다)."""
    reasons = []
    if "approve" not in draft["allowed_actions"]:
        reasons.append("아직 속성을 추출하지 않았습니다(클래스를 먼저 정하세요)")
    if draft["approve_blockers"]:
        reasons.append(f"해결하지 않은 오류 {len(draft['approve_blockers'])}건: "
                       + " / ".join(blocker_text(draft, b) for b in draft["approve_blockers"]))
    if draft.get("pending_edits"):
        reasons.append(f"서버에 반영하지 않은 저장분 {len(draft['pending_edits'])}건")
    confirmed = [d["part_no"] for d in draft["duplicates"] if d.get("verdict") == "confirmed"]
    chosen = next((d for d in draft["duplicates"] if d["part_no"] == link_to), None)
    if link_to is None and confirmed:
        reasons.append(f"확정 중복 후보가 있어 신규 등록할 수 없습니다. 연결할 품번을 말해 주세요(확정 중복: {', '.join(confirmed)})")
    if link_to is not None and chosen is None:
        reasons.append(f"연결 대상은 중복 후보 중에서 골라야 합니다(후보: {', '.join(d['part_no'] for d in draft['duplicates']) or '없음'})")
    if chosen and chosen.get("conflicts") and not accept_conflicts:
        reasons.append(f"연결 대상 {link_to}와 핵심 속성이 다릅니다({', '.join(chosen['conflicts'])}). 차이를 확인했다고 말해 주세요")
    return reasons


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in ("true", "예", "yes", "1")


def _check_args(action: str, args: dict[str, str]) -> None:
    if action not in ACTIONS:
        raise SiteToolRejected(f"없는 쓰기 도구: {action}. 쓸 수 있는 것: {', '.join(ACTIONS)}")
    if not args.get("review"):
        raise SiteToolRejected(f"{action}에는 review가 필요하다")
    if action != "edit":
        unknown = sorted(set(args) - set(ARGS[action]))
        if unknown:
            raise SiteToolRejected(f"{action}이 받지 않는 입력: {unknown}")
    if len(args.get("comment", "")) > MAX_COMMENT_CHARS:
        raise SiteToolRejected("comment가 너무 길다")


def prepare(client: SiteClient, action: str, args: dict[str, str], class_codes: set[str]) -> tuple[Card | None, dict[str, Any]]:
    """확인 카드를 만든다. 쓰기는 하지 않는다. 버튼을 켤 수 없으면 카드 없이 이유만 돌려준다."""
    _check_args(action, args)
    review_id = client.resolve("review", args["review"])
    draft = client._send("GET", f"/drafts/{quote(review_id, safe='')}")
    view: dict[str, Any] = {"action": action, "label": ACTION_LABELS[action], "review_no": draft["review_no"],
                            "file": (draft.get("document") or {}).get("filename"), "review_round": draft["review_round"],
                            "class": (draft.get("class") or {}).get("label"), "allowed_actions": draft["allowed_actions"],
                            "approve_blockers": draft["approve_blockers"], "changes": [], "reasons": [], "needs": []}
    allowed = draft["resume_actions"] if action == "recheck" else draft["allowed_actions"]
    if ALLOWED_NAME[action] not in allowed:
        view["reasons"].append(f"서버가 지금 이 건에 '{ACTION_LABELS[action]}'을 허용하지 않습니다(허용: {', '.join(allowed)})")
    body: dict[str, Any] = {"review_round": draft["review_round"]}
    comment = args.get("comment", "")
    if action == "approve":
        link_to = args.get("link_to") or None
        accept = _flag(args.get("accept_conflicts"))
        body.update({"link_to": link_to, "accept_conflicts": accept, "confirm_doc_supplier_part_no": False, "comment": comment})
        view["reasons"] += approve_reasons(draft, link_to, accept)
        view["changes"].append(f"기존 품번 {link_to}에 연결해 승인" if link_to else "새 품번으로 등록")
        view["duplicates"] = duplicate_lines(draft)
    elif action == "reject":
        reason = args.get("reject_reason") or None
        if reason is not None and reason not in REJECT_REASONS:
            raise SiteToolRejected(f"reject_reason은 {', '.join(REJECT_REASONS)} 중 하나다")
        body.update({"reject_reason": reason, "comment": comment})
        if reason is None:
            view["needs"].append("reject_reason")
        view["changes"].append(f"반려 사유: {REJECT_REASONS[reason]}" if reason else "반려 사유를 골라 주세요")
    elif action == "set_class":
        code = args.get("class_code") or ""
        if code not in class_codes:
            raise SiteToolRejected(f"없는 클래스 코드: {code}")
        body.update({"class_code": code, "comment": comment})
        view["changes"].append(f"클래스: {view['class'] or '-'} → {code}")
    elif action == "recheck":
        body["comment"] = comment
        hint = (draft.get("document") or {}).get("recheck")
        if hint:
            view["changes"].append(f"검토하는 사이 같은 조회 범위로 새 품번 {recheck_hint_text(hint)}이(가) 등록됐습니다")
        view["changes"].append(RECHECK_NOTE)
        view["duplicates"] = duplicate_lines(draft) or ["없음"]
        if draft.get("pending_edits"):  # 서버도 409 PENDING_EDITS로 막는다
            view["reasons"].append(f"반영하지 않은 저장분 {len(draft['pending_edits'])}건이 있습니다. {RECHECK_PENDING}")
    else:
        props = {p["prop_key"]: p for p in draft["properties"]}
        edits = {k: v for k, v in args.items() if k != "review"}
        unknown = sorted(set(edits) - set(props))
        if not edits or unknown:
            raise SiteToolRejected(f"고칠 속성 key가 없거나 이 건에 없는 key다: {unknown}. 이 건의 key: {sorted(props)}")
        body["edits"] = {k: (None if v.strip() in CLEAR_VALUES else v.strip()) for k, v in edits.items()}
        view["changes"] += [f"{props[k].get('label') or k}: {props[k].get('value') if props[k].get('value') is not None else props[k].get('raw_value') or '-'}"
                            f" → {v if v is not None else '(비움)'}" for k, v in body["edits"].items()]
        if draft.get("pending_edits"):
            view["reasons"].append(f"이미 저장된 수정 {len(draft['pending_edits'])}건이 있습니다. 웹에서 먼저 정리해 주세요")
    view["request"] = _request_preview(action, review_id, body)
    if view["reasons"]:
        return None, view
    card = Card(card_id=secrets.token_urlsafe(16), action=action, review_id=review_id, review_no=draft["review_no"],
                review_round=draft["review_round"], body=body, needs=view["needs"])
    view["card_id"] = card.card_id
    view["reject_reasons"] = REJECT_REASONS if action == "reject" else None
    return card, view


def _request_preview(action: str, review_id: str, body: dict[str, Any]) -> list[dict[str, Any]]:
    base = f"/drafts/{review_id}"
    if action == "edit":
        return [{"method": "PATCH", "path": base, "body": {**body, "reviewer": "(실행할 때 넣음)"}},
                {"method": "POST", "path": f"{base}/apply", "body": {"review_round": body["review_round"], "reviewer": "(실행할 때 넣음)"}}]
    return [{"method": "POST", "path": f"{base}/{RESUME_PATHS[action]}", "body": {**body, "reviewer": "(실행할 때 넣음)"}}]


@dataclass(frozen=True)
class UploadLimits:
    """사이트 settings.upload의 상한. 같은 값으로 먼저 막아 큰 파일을 메모리에 들고 있지 않는다(사이트도 다시 검사한다)."""
    max_bytes: int
    max_name_chars: int
    max_archive_bytes: int


def prepare_upload(filename: str, data: bytes, limits: UploadLimits) -> tuple[Card | None, dict[str, Any]]:
    """업로드 확인 카드. 아직 사이트로 보내지 않는다. 파일 이름은 표시와 multipart 이름에만 쓰는 데이터다."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    action = "upload_batch" if ext in BATCH_EXTENSIONS else "upload"
    cap = limits.max_archive_bytes if action == "upload_batch" else limits.max_bytes
    reasons = []
    if ext not in DOC_EXTENSIONS + BATCH_EXTENSIONS:
        reasons.append(f"올릴 수 있는 파일은 {', '.join(DOC_EXTENSIONS + BATCH_EXTENSIONS)}입니다")
    if not name or len(name) > limits.max_name_chars:
        reasons.append(f"파일 이름은 1~{limits.max_name_chars}자여야 합니다")
    if not data:
        reasons.append("빈 파일입니다")
    if len(data) > cap:
        reasons.append(f"파일이 너무 큽니다({len(data):,}바이트, 상한 {cap:,}바이트)")
    path = "/upload-batches" if action == "upload_batch" else "/documents"
    view: dict[str, Any] = {
        "action": action, "label": ACTION_LABELS[action], "review_no": None, "file": name, "review_round": None, "class": None,
        "allowed_actions": [], "approve_blockers": [], "needs": [], "reasons": reasons, "size": len(data),
        "changes": [f"{name}({len(data):,}바이트)을 사이트에 올립니다",
                    "압축 안의 md·txt·xlsx를 문서로 하나씩 등록하고" if action == "upload_batch" else "문서로 등록하고",
                    "사이트가 대기열에 자리가 나면 자동으로 처리를 시작합니다(분류·추출에 LLM 호출)"],
        "request": [{"method": "POST", "path": path, "body": {"archive" if action == "upload_batch" else "file": name}}],
    }
    if reasons:
        return None, view
    card = Card(card_id=secrets.token_urlsafe(16), action=action, review_id="", review_no="", review_round=0, body={}, needs=[],
                file=(name, data))
    view["card_id"] = card.card_id
    return card, view


def execute_upload(client: SiteClient, card: Card) -> dict[str, Any]:
    """파일을 올리고, 파일 하나면 처리가 끝날 때까지 상태를 본다. 묶음은 등록 결과만 돌려준다(문서마다 따로 처리된다)."""
    if card.file is None:
        raise SiteToolRejected("업로드 카드에 파일이 없습니다")
    name, data = card.file
    if card.action == "upload_batch":
        return {"batch": client._send_file("/upload-batches", "archive", name, data)}
    doc = client._send_file("/documents", "file", name, data)
    # 같은 파일이 이미 있어도 사이트는 정상으로 올리고 처리한다(웹도 경고만 띄운다). 그래서 중복이어도 결과를 기다린다
    return {"document": {**wait_document(client, doc["doc_id"]), "duplicate_of": doc.get("duplicate_of")}}


def wait_document(client: SiteClient, doc_id: str, wait_seconds: float = UPLOAD_WAIT_SECONDS) -> dict[str, Any]:
    deadline = time.monotonic() + wait_seconds
    doc = client._send("GET", f"/documents/{quote(doc_id, safe='')}/status")
    while doc["status"] not in DOC_DONE and time.monotonic() < deadline:
        time.sleep(UPLOAD_POLL_SECONDS)
        doc = client._send("GET", f"/documents/{quote(doc_id, safe='')}/status")
    return doc


def upload_text(out: dict[str, Any]) -> tuple[str, list[str]]:
    """업로드 결과 문장과 이어 물을 번호(검토 번호 우선). 서버 값만 옮긴다."""
    if "batch" in out:
        batch = out["batch"]
        docs = batch["documents"]
        lines = [f"{batch['filename']}에서 문서 {len(docs)}개를 올렸습니다. 문서마다 따로 처리됩니다."]
        lines += [f"• {d['doc_no']} {d.get('relative_path') or d['filename']}"
                  + (f" (같은 파일이 이미 있음: {d['duplicate_of']['doc_no']})" if d.get("duplicate_of") else "") for d in docs]
        if batch["skipped"]:
            lines.append("건너뜀: " + ", ".join(f"{s['path']}({SKIP_LABELS.get(s['reason'], s['reason'])})" for s in batch["skipped"]))
        return "\n".join(lines), [d.get("review_no") or d["doc_no"] for d in docs]
    doc = out["document"]
    who = f"{doc['doc_no']}({doc['filename']})"
    dup = doc.get("duplicate_of")
    warn = f"\n주의: 같은 파일이 이미 올라와 있습니다: {dup['doc_no']}({dup['filename']})." if dup else ""
    refs = [doc.get("review_no") or doc["doc_no"]] + ([dup["doc_no"]] if dup else [])
    status = doc["status"]
    if status in ("uploaded", "processing"):
        return f"{who}을 올렸고 아직 처리 중입니다(단계: {doc.get('current_stage') or status}). '결과 다시 확인'을 눌러 주세요.{warn}", refs
    if status == "failed":
        return f"{who}을 올렸지만 처리가 실패했습니다: {doc.get('failed_reason') or '이유 없음'}{warn}", refs
    # 묶음 이름은 웹 화면과 같은 말로 옮긴다('바로 승인' 같은 말을 새로 짓지 않는다. approvable은 '기존 품번 연결 필요'에서도 참이다)
    group = (doc.get("review_reasons") or {}).get("group")
    tail = f" 검토 대기 묶음: {QUEUE_GROUP_LABELS.get(group, group)}." if group else ""
    return f"{who}을 올렸고 처리가 끝났습니다(상태 {status}, 검토 번호 {doc.get('review_no') or '-'}).{tail}{warn}", refs


def check_reviewer(name: str) -> str:
    name = name.strip()
    if not name or len(name) > MAX_REVIEWER_CHARS or any(ord(ch) < 32 or 127 <= ord(ch) < 160 for ch in name):
        raise SiteToolRejected(f"검토자 이름을 1~{MAX_REVIEWER_CHARS}자로 넣어 주세요")
    return name + REVIEWER_SUFFIX


def execute(client: SiteClient, card: Card, reviewer: str, reject_reason: str | None) -> dict[str, Any]:
    """카드대로 웹 API를 부르고 결과를 기다린다. 결과는 GET /actions/{action_id}로만 판정한다."""
    who = check_reviewer(reviewer)
    body = {**card.body, "reviewer": who}
    if card.action == "reject":
        reason = body.get("reject_reason") or reject_reason
        if reason not in REJECT_REASONS:
            raise SiteToolRejected("반려 사유를 골라 주세요")
        body["reject_reason"] = reason
    base = f"/drafts/{quote(card.review_id, safe='')}"
    if card.action == "edit":
        client._send("PATCH", base, None, body)  # A-05 저장(재개하지 않음)
        accepted = client._send("POST", f"{base}/apply", None, {"reviewer": who, "review_round": card.review_round})  # A-12
    else:
        accepted = client._send("POST", f"{base}/{RESUME_PATHS[card.action]}", None, body)
    return wait_action(client, accepted["action_id"])


def wait_action(client: SiteClient, action_id: str, wait_seconds: float = ACTION_WAIT_SECONDS) -> dict[str, Any]:
    deadline = time.monotonic() + wait_seconds
    view = client._send("GET", f"/actions/{quote(action_id, safe='')}")
    while view["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(ACTION_POLL_SECONDS)
        view = client._send("GET", f"/actions/{quote(action_id, safe='')}")
    return view


def duplicates_now(client: SiteClient, review_id: str) -> list[str]:
    """실행 뒤 지금의 중복 후보(중복 다시 확인 결과 문장에 쓴다). 초안을 다시 읽는다."""
    return duplicate_lines(client._send("GET", f"/drafts/{quote(review_id, safe='')}"))


def result_text(card_action: str, review_no: str, view: dict[str, Any], duplicates: list[str] | None = None) -> str:
    """실행 결과 문장. 서버의 ActionView 값(중복 다시 확인은 다시 읽은 초안의 중복 후보도)만 옮긴다."""
    label = ACTION_LABELS[card_action]
    if view["status"] in ("queued", "running"):
        return f"{review_no} {label}을 실행했고 아직 처리 중입니다. '결과 다시 확인'을 눌러 주세요."
    if view["status"] == "failed" or not view.get("result"):
        return f"{review_no} {label}이 실패했습니다: {view.get('error') or '이유 없음'}"
    r = view["result"]
    if r["review_status"] == "registered":
        return f"{review_no}을 {r['part_no']}로 등록했습니다."
    if r["review_status"] == "rejected":
        return f"{review_no}을 반려했습니다."
    returned = r.get("returned_issues") or []
    texts = [i.get("message") or i.get("code") if isinstance(i, dict) else str(i) for i in returned]
    if card_action == "recheck":  # 다시 확인은 늘 다음 회차로 검토에 돌아온다(웹: '중복을 다시 확인했습니다')
        found = ("\n" + "\n".join(f"• {d}" for d in duplicates)) if duplicates else \
            "없음" if duplicates == [] else "다시 읽지 못했습니다. 그 검토 건을 다시 물어봐 주세요"
        tail = ("\n검토로 되돌아온 이슈: " + " / ".join(texts)) if texts else ""
        return f"{review_no} 중복을 다시 확인했습니다. 지금 검토 회차는 {r['review_round']}입니다.\n지금 중복 후보: {found}{tail}"
    if returned:
        return f"{review_no} {label}을 반영했지만 검토로 되돌아왔습니다(회차 {r['review_round']}): " + " / ".join(texts)
    return f"{review_no} {label}을 반영했습니다. 지금 검토 회차는 {r['review_round']}입니다."


__all__ = ["ACTIONS", "Card", "CardStore", "SiteNotFound", "action_catalog", "approve_reasons", "duplicates_now", "execute",
           "prepare", "result_text", "wait_action"]
