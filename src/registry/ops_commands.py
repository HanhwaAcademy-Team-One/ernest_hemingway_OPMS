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
