"""운영자가 실행하는 명령 문자열(CR-002). API 오류 안내(details.command)와 CLI 도움말·안내가 이 모듈만 쓴다.

형식은 `registry …`(uv run 없이)로 통일한다. 이전 운영 순서는 하나로 고정한다(CR-002 D11):
예약 모델 → 품목 출처 → 저장된 검토 payload의 계약 버전 → 정합 확인.
"""

from __future__ import annotations

MIGRATE_RESERVATIONS = "registry migrate reservations --apply"  # 예약 노드 이전(CR-001 D20)
MIGRATE_PARTS = "registry migrate parts --apply"  # 품목 출처 이전(CR-002 D11). A-09 409 PROVENANCE_MISSING이 안내한다
MIGRATE_REVIEW_PAYLOADS = "registry migrate review-payloads --apply"  # 옛 계약 버전 payload. A-04·A-05 409 PAYLOAD_OUTDATED
RECONCILE = "registry reconcile --apply"

MIGRATE_ORDER = " → ".join((MIGRATE_RESERVATIONS, MIGRATE_PARTS, MIGRATE_REVIEW_PAYLOADS, RECONCILE))

# 온톨로지 제안(CR-003 4.3~4.5절). apply·reject·reset·mark-synced는 서버와 같은 DATABASE_URL로 실행한다(E39)
ONTOLOGY_SYNC = "registry ontology sync"
PROPOSAL_APPLY = "registry ontology proposal apply <proposal_id>"  # 원본에 덧붙이고 draft → approved(커밋하지 않는다)
PROPOSAL_REVERT = "registry ontology proposal apply <proposal_id> --revert"  # 커밋 전 취소(approved → draft)
PROPOSAL_RESET = "registry ontology proposal reset <proposal_id>"  # queued·running → failed(reset)
PROPOSAL_MARK_SYNCED = "registry ontology proposal mark-synced"  # sync 뒤 표시(sync CLI가 성공 뒤 같은 함수를 부른다)
# 반영 뒤 회귀(E12): 커밋 먼저, 그다음 gold·평가, 마지막에 PR. sync는 머지된 커밋으로 한다
PROPOSAL_REGRESSION = " → ".join((
    "브랜치에 커밋(apply가 출력한 메시지)", "uv run pytest -q tests/gold", "registry eval prepare",
    "uv run python eval/run_eval.py --split smoke", "PR", f"머지 뒤 {ONTOLOGY_SYNC}",
))
