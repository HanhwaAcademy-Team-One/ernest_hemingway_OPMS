"""문서 계획(CR-012 4.6절)의 저장 형태와 상수. 계산(분할 규칙)은 하지 않는다(split/ 패키지의 몫).

운영 DB의 source_doc 계획 열(plan_*)과 review_task 후보 열을 읽고 쓰는 레코드 타입, 계획 상태·방법 문자열의 한 곳이다.
ops_repo가 이 모듈을 가져와 쓰고, 같은 이름으로 다시 내보낸다(레코드 타입은 ops_repo.* 에서 가져와도 된다).
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict

# source_doc.plan_status. null이면 계획 전(이 CR 전 문서 포함). proposed = 분할 확인 대기(v1.4, M17), confirmed = 확정
PLAN_PROPOSED = "proposed"
PLAN_CONFIRMED = "confirmed"

# source_doc.plan_method(확정일 때만 채운다). split.SplitMethod와 같은 값이다(tests/unit/test_split_decide.py가 get_args로 비교한다)
PLAN_SINGLE = "single"
PLAN_TABLE_ROWS = "table_rows"
PLAN_SECTIONS = "sections"
PLAN_METHODS = (PLAN_TABLE_ROWS, PLAN_SECTIONS, PLAN_SINGLE)

FIRST_CANDIDATE_NO = 1  # 업로드 때 만든 검토 건이 후보 1이다(M1)
AWAITING_FIRST_STATUS = "uploaded"  # 확인 대기(proposed) 문서의 후보 1이 있어야 하는 상태(record_proposal이 돌려놓고 confirm_plan이 요구한다)


class CandidateColumns(TypedDict):
    """review_task의 후보 열 넷. single이면 candidate_no=1만 쓰고 나머지는 None이다(M8)."""

    candidate_no: int
    candidate_block_ids: list[str] | None
    common_block_ids: list[str] | None
    candidate_label: str | None


class SiblingTask(CandidateColumns):
    """계획이 새로 만드는 형제 검토 건(후보 2..N, status=uploaded) 한 건. 키는 호출하는 쪽이 ULID로 발급한다(원칙 13)."""

    review_id: str
    review_no: str
    langsmith_thread: str | None


class DocPlanRecord(TypedDict):
    """source_doc의 계획 열. 앞의 다섯은 record_plan·confirm_plan에 주는 값이고, 뒤의 넷은 읽을 때 채워진다
    (쓸 때는 저장소가 정한다: plan_status=confirmed, plan_proposal.decision, plan_decided_by/at).
    first는 쓸 때만 주는 후보 1(first_review_id)의 후보 열이다. 없으면 candidate_no=1만 쓴다(single, M8)."""

    plan_method: str | None  # PLAN_METHODS. proposed(확정 전)이면 None
    plan_version: str | None  # M5. 계획에 쓴 온톨로지 버전
    candidate_count: int | None
    plan_signals: dict[str, Any] | None  # M14
    supplier_part_no_withheld: bool  # M9
    plan_status: NotRequired[str | None]
    plan_proposal: NotRequired[dict[str, Any] | None]  # 분할안(SplitProposal JSON)과 확인 뒤의 decision
    plan_decided_by: NotRequired[str | None]
    plan_decided_at: NotRequired[str | None]
    first: NotRequired[CandidateColumns]
