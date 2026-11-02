"""제안 내용 지문(CR-010 G13). 순수 함수 하나. 그래프 캐시 키, 판단 행, A-35 동시성 키, apply 경고, reconcile 14가 이 값을 쓴다.

지문 = "v1:" + sha256(정규 JSON {"body": 수정본 또는 정규형 제안, "check_result", "new_codes", "target_class": records.target_of}).
정규 JSON은 키 정렬, 공백 없는 구분자(",", ":"), ensure_ascii=False, UTF-8이다. 접두 "v1:"은 지문 규칙의 판 표지다.
입력·정규화 규칙을 바꾸면 "v2:"로 올리고 DIGEST_VERSION을 바꾼다(reconcile 14는 판이 다른 지문을 따로 센다).
neo4j·sqlalchemy·ontology.loader를 import하지 않는다(G15).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from registry.proposals.records import ProposalRecord, target_of

DIGEST_VERSION = "v1"
DIGEST_PREFIX = f"{DIGEST_VERSION}:"
DIGEST_PATTERN = r"^v1:[0-9a-f]{64}$"  # contracts.ContentDigest와 같다(테스트로 고정)


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def content_digest(record: ProposalRecord) -> str:
    """제안 행의 내용 지문. 상태·시각·요청 정보·llm_output은 넣지 않는다(판단은 지문을 바꾸지 않는다)."""
    return digest_of(draft=record.draft, edited=record.edited, check_result=record.check_result,
                     new_codes=record.new_codes, target_class=target_of(record))


def digest_of(*, draft: dict[str, Any] | None, edited: dict[str, Any] | None, check_result: dict[str, Any] | None,
              new_codes: Sequence[str], target_class: str | None) -> str:
    """열 값으로 계산하는 지문(content_digest와 같은 규칙). target_class는 target_of를 거친 목표 클래스다.
    전체 행을 읽지 않는 목록(ProposalStore.page)이 쓴다."""
    material = {"body": edited or draft, "check_result": check_result, "new_codes": list(new_codes),
                "target_class": target_class}
    return DIGEST_PREFIX + hashlib.sha256(canonical_json(material)).hexdigest()


def same_version(digest: str) -> bool:
    """지금 규칙(DIGEST_VERSION)으로 만든 지문인가. 판이 다르면 비교하지 않는다(reconcile 14 ③)."""
    return digest.startswith(DIGEST_PREFIX)
