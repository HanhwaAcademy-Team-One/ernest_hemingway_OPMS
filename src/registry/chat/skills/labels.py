"""스킬이 답에 쓰는 화면 문구 표(PRD-chatbot 5절). 서버 값(코드) -> 화면에 적힌 한국어 문구.

웹의 문구(components/ui.tsx, pages/queue/query.ts, pages/ontology/proposals/proposalText.ts, pages/SplitPage.tsx)를 옮겼다.
판단이 아니라 이름 붙이기다. 표에 없는 코드는 코드 그대로 낸다(label_of). 각 표의 키가 계약 Literal과 같음은 시험이 고정한다
(계약에 값이 늘면 시험이 먼저 깨진다).
"""

from __future__ import annotations

from collections.abc import Mapping

from registry.contracts import ChatScreen

DOC_STATUS_LABELS: Mapping[str, str] = {
    "uploaded": "업로드됨", "processing": "처리 중", "in_review": "검토 대기", "needs_review": "보류(평가)",
    "failed": "실패", "rejected": "반려", "registered": "등록 완료",
}
STAGE_LABELS: Mapping[str, str] = {
    "upload": "업로드", "parse": "파싱", "map_class": "분류", "extract": "속성 추출",
    "validate": "정규화·검증", "dedupe": "중복 판정", "review": "담당자 검토", "register": "등록",
}
# 이슈를 낸 단계(IssueStage). 웹에는 이 표가 없어(이슈를 단계 코드로 보인다) 처리 현황의 단계 이름에 맞춰 붙인 이름이다
ISSUE_STAGE_LABELS: Mapping[str, str] = {
    "map_class": "분류", "extract": "속성 추출", "normalize": "정규화", "validate": "검증", "dedupe": "중복 판정",
    "review": "담당자 검토", "reserve": "품번 예약", "register": "등록",
}
STAGE_STATE_LABELS: Mapping[str, str] = {"done": "완료", "running": "진행 중", "failed": "실패", "waiting": "대기"}
QUEUE_GROUP_LABELS: Mapping[str, str] = {
    "class_pending": "클래스 지정 필요", "blocked": "오류 해결 필요", "pending_edits": "저장분 반영 필요",
    "agent_approved": "에이전트 승인", "link_required": "기존 품번 연결 필요", "approvable": "승인 가능",
}
# 검토 대기 화면의 탭 이름(web/src/pages/queue/query.ts TAB_LABELS). 이동 링크 라벨에 쓴다. 키가 QueueTab과 같음은 시험이 고정한다
QUEUE_TAB_LABELS: Mapping[str, str] = {"all": "전체", "approvable": "승인 가능", "needs_action": "조치 필요"}
# 처리 현황 화면의 상태 필터(web/src/pages/status/DocsView.tsx FILTERS). 화면이 걸 수 있는 상태만 있다(보류 needs_review는 필터가 없다)
DOC_FILTER_LABELS: Mapping[str, str] = {
    "uploaded": "시작 대기", "processing": "처리 중", "in_review": "검토 대기", "registered": "등록 완료", "rejected": "반려", "failed": "실패",
}
ACTION_LABELS: Mapping[str, str] = {
    "approve": "승인", "edit": "수정", "set_class": "클래스 지정", "reject": "반려", "recheck": "중복 다시 확인",
}
# 결정 이력(ReviewHistoryEntry)의 행동·결과. 이력 화면의 문구에 맞췄다. 키가 계약 HistoryAction·HistoryOutcome과 같음은 시험이 고정한다
HISTORY_ACTION_LABELS: Mapping[str, str] = {**ACTION_LABELS, "auto_hold": "자동 보류"}
HISTORY_OUTCOME_LABELS: Mapping[str, str] = {
    "applied": "반영됨", "returned": "되돌아옴", "not_applied": "반영 안 됨", "pending": "처리 중", "failed": "실패",
}
# 헤드라인에서 '무엇을 한 건'을 말하는 이름(행동 → 명사구). 키가 HistoryAction과 같음은 시험이 고정한다
HISTORY_ACTION_NOUNS: Mapping[str, str] = {
    "approve": "승인된 건", "reject": "반려된 건", "edit": "수정한 건", "set_class": "클래스를 지정한 건",
    "recheck": "중복을 다시 확인한 건", "auto_hold": "자동 보류된 건",
}
DUPLICATE_VERDICT_LABELS: Mapping[str, str] = {"confirmed": "확정 중복", "suspected": "중복 의심"}
LEVEL_LABELS: Mapping[str, str] = {"error": "오류", "warning": "경고"}
DATATYPE_LABELS: Mapping[str, str] = {"string": "문자열", "decimal": "수치", "concept": "개념"}
AGENT_VERDICT_LABELS: Mapping[str, str] = {"agent_approved": "에이전트 승인", "needs_human": "사람 검토 필요"}
PLAN_STATE_LABELS: Mapping[str, str] = {"proposed": "분할 확인 대기", "confirmed": "분할 확인 완료"}
SPLIT_RECOMMENDED_LABELS: Mapping[str, str] = {
    "table_rows": "표의 행 단위로 나누기", "sections": "절 단위로 나누기", "single": "나누지 않기",
}
SPLIT_ALLOWED_LABELS: Mapping[str, str] = {
    "split_proposal": "권장 분할로 나누기", "split_alternative": "나눠 보기 안으로 나누기", "no_split": "나누지 않기",
}
SPLIT_DECISION_LABELS: Mapping[str, str] = {"split": "나누기", "no_split": "나누지 않기"}
SPLIT_USE_LABELS: Mapping[str, str] = {"proposal": "권장 안", "alternative": "나눠 보기 안"}
PROPOSAL_STATUS_LABELS: Mapping[str, str] = {
    "queued": "생성 대기", "running": "생성 중", "failed": "생성 실패", "draft": "판단 대기", "invalid": "검사 실패",
    "accepted": "등록 승인 · 반영 대기", "declined": "웹 반려", "approved": "원본 반영됨 · sync 대기",
    "applied": "새 규칙에 반영됨", "rejected": "관리자 반려", "superseded": "다른 제안으로 반영됨",
}
YES, NO = "예", "아니오"

# 안내·링크 버튼에 쓰는 화면 이름(왼쪽 메뉴와 화면 제목 문구, web/src/components/Layout.tsx NAV)
SCREEN_TITLES: Mapping[ChatScreen, str] = {
    "upload": "메인", "review_queue": "검토 대기", "review": "검토 화면", "documents": "처리 현황", "document_split": "분할 확인",
    "parts": "등록 부품 목록", "part": "부품 상세", "ontology_versions": "스키마 버전", "ontology_version": "스키마 버전 상세",
    "ontology_proposals": "온톨로지 제안", "ontology_proposal": "온톨로지 제안 상세",
}


def label_of(table: Mapping[str, str], code: str | None) -> str:
    """표에 있으면 화면 문구, 없으면 코드 그대로. None은 빈 값 표시('-')."""
    if code is None:
        return "-"
    return table.get(code, code)


def yes_no(flag: bool) -> str:
    return YES if flag else NO
