"""운영자가 실행하는 명령 문자열(CR-002). API 오류 안내(details.command)와 CLI 도움말·안내가 이 모듈만 쓴다.

형식은 `registry …`(uv run 없이)로 통일한다. 이전 운영 순서는 하나로 고정한다(CR-002 D11):
운영 DB 스키마(CR-009) → 예약 모델 → 품목 출처 → 저장된 검토 payload의 계약 버전 → 검토 대기 묶음(CR-004) → 원본 보관 키(CR-006) → 정합 확인.
"""

from __future__ import annotations

# 운영 DB(PostgreSQL) 스키마 개정과 표지 표(CR-009 G29). 운영 순서의 맨 앞(다른 이전이 그 스키마를 쓴다). SQLite면 할 일이 없다
MIGRATE_SCHEMA = "registry migrate schema --apply"
MIGRATE_RESERVATIONS = "registry migrate reservations --apply"  # 예약 노드 이전(CR-001 D20)
MIGRATE_PARTS = "registry migrate parts --apply"  # 품목 출처 이전(CR-002 D11). A-09 409 PROVENANCE_MISSING이 안내한다
MIGRATE_REVIEW_PAYLOADS = "registry migrate review-payloads --apply"  # 옛 계약 버전 payload. A-04·A-05 409 PAYLOAD_OUTDATED
# 검토 대기 묶음(review_task.queue_group, CR-004 D12). review_queue.group_of나 그것이 읽는 규칙(issues.py의 kind,
# lifecycle의 차단 판단, agent_review의 판정)을 바꾸는 변경은 배포 때 이 명령이 필수다(저장된 묶음이 새 규칙보다 늦는다, v2 25 R3)
MIGRATE_REVIEW_QUEUE = "registry migrate review-queue --apply"
# 원본 보관 키 채우기(CR-006 H39). A-24·A-25 404 SOURCE_NOT_STORED와 reconcile 검사 10d가 안내한다
MIGRATE_SOURCES = "registry migrate sources --apply"
# 클래스 고정 값 백필(CR-NEXT H19). 운영 순서(MIGRATE_ORDER)에 넣지 않는다: 온톨로지 0.20.0 sync 뒤 관리자가 따로 한다(dedupe 정합과 무관)
MIGRATE_FIXED_VALUES = "registry migrate fixed-values --apply"
RECONCILE = "registry reconcile --apply"
RECONCILE_REPORT = "registry reconcile"  # 보고만(A-24·A-25 404 SOURCE_MISSING, CR-006)
RECONCILE_VERIFY_SOURCES = "registry reconcile --verify-sources"  # 보관 원본 전체 해시 비교(A-24·A-25 409 SOURCE_MISMATCH)

MIGRATE_ORDER = " → ".join((MIGRATE_SCHEMA, MIGRATE_RESERVATIONS, MIGRATE_PARTS, MIGRATE_REVIEW_PAYLOADS, MIGRATE_REVIEW_QUEUE,
                            MIGRATE_SOURCES, RECONCILE))

# SQLite → PostgreSQL 한 번만 하는 이전(CR-009 G30·G31). 운영 순서(MIGRATE_ORDER)와 별개다. DATABASE_URL이 PostgreSQL이고 비어 있을 때,
# 서버·CLI를 끄고 이 순서로 한다. 서버는 두 이전 명령을 마친 뒤 켠다(사이에 켜면 in_review 건의 승인이 체크포인트가 없어 실패한다)
MIGRATE_OPS_DB = "registry migrate ops-db --from sqlite:///data/ops.sqlite --apply"
MIGRATE_CHECKPOINTS = "registry migrate checkpoints --from data/checkpoints.sqlite --apply"
MIGRATE_FROM_SQLITE = " → ".join((MIGRATE_OPS_DB, MIGRATE_CHECKPOINTS, RECONCILE_REPORT))

# 온톨로지 제안(CR-003 4.3~4.5절). apply·reject·reset·mark-synced는 서버와 같은 DATABASE_URL로 실행한다(E39)
# 안내 문구가 실제로 쓰는 명령만 둔다. apply 명령 자체를 안내하는 곳은 없다(apply의 오류는 이미 apply를 친 사람이 본다, U7)
ONTOLOGY_SYNC = "registry ontology sync"
PROPOSAL_REVERT = "registry ontology proposal apply <proposal_id> --revert"  # 커밋 전 취소(approved → draft)
PROPOSAL_RESET = "registry ontology proposal reset <proposal_id>"  # queued·running → failed(reset)
PROPOSAL_MARK_SYNCED = "registry ontology proposal mark-synced"  # sync 뒤 표시(sync CLI가 성공 뒤 같은 함수를 부른다)
# 웹 등록 승인(accepted)의 반영 대기열(CR-010 J12). reconcile 검사 14가 대기 목록과 함께 안내한다
PROPOSAL_ACCEPTED_QUEUE = "registry ontology proposal list --status accepted"
# 반영 뒤 회귀(E12): 커밋 먼저, 그다음 gold·평가, 마지막에 PR. sync는 머지된 커밋으로 한다
PROPOSAL_REGRESSION = " → ".join((
    "브랜치에 커밋(apply가 출력한 메시지)", "uv run pytest -q tests/gold", "registry eval prepare",
    "uv run python eval/run_eval.py --split smoke", "PR", f"머지 뒤 {ONTOLOGY_SYNC}",
))
