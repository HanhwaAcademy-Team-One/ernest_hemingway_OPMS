"""저장소를 넘나드는 키(review_id, doc_id)의 발급. 모든 ULID는 이 함수로만 만든다(PRD 3절 원칙 11)."""

from ulid import ULID


def new_ulid() -> str:
    return str(ULID())
