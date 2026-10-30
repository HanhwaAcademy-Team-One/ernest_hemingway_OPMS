"""고유 제약과 인덱스(PRD 10.3절). 모두 고정 문자열이다. 쿼리 문자열을 조립하지 않는다(CLAUDE.md 원칙 12).

Neo4j는 스키마 변경과 데이터 쓰기를 한 트랜잭션에 섞지 못한다. 그래서 sync는 이 문장들을 각각 자동 커밋으로 먼저 실행하고
(IF NOT EXISTS라 멱등), 온톨로지 쓰기는 그 뒤 트랜잭션 하나로 한다.
"""

CONSTRAINTS: tuple[str, ...] = (
    "CREATE CONSTRAINT class_code IF NOT EXISTS FOR (n:Class) REQUIRE n.code IS UNIQUE",
    "CREATE CONSTRAINT property_key IF NOT EXISTS FOR (n:Property) REQUIRE n.key IS UNIQUE",
    "CREATE CONSTRAINT scheme_code IF NOT EXISTS FOR (n:Scheme) REQUIRE n.code IS UNIQUE",
    "CREATE CONSTRAINT concept_code IF NOT EXISTS FOR (n:Concept) REQUIRE n.code IS UNIQUE",
    "CREATE CONSTRAINT term_norm IF NOT EXISTS FOR (n:Term) REQUIRE n.norm IS UNIQUE",
    "CREATE CONSTRAINT rule_id IF NOT EXISTS FOR (n:Rule) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT part_no IF NOT EXISTS FOR (n:Part) REQUIRE n.part_no IS UNIQUE",
    "CREATE CONSTRAINT supplier_code IF NOT EXISTS FOR (n:Supplier) REQUIRE n.code IS UNIQUE",
    "CREATE CONSTRAINT supplier_part_key IF NOT EXISTS FOR (n:SupplierPart) REQUIRE n.key IS UNIQUE",
    "CREATE CONSTRAINT source_doc_id IF NOT EXISTS FOR (n:SourceDoc) REQUIRE n.doc_id IS UNIQUE",
    "CREATE CONSTRAINT ontology_version IF NOT EXISTS FOR (n:OntologyVersion) REQUIRE n.version IS UNIQUE",
    "CREATE CONSTRAINT sequence_name IF NOT EXISTS FOR (n:Sequence) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT part_reservation_review IF NOT EXISTS FOR (n:PartReservation) REQUIRE n.review_id IS UNIQUE",
    "CREATE CONSTRAINT dedupe_lock_key IF NOT EXISTS FOR (n:DedupeLock) REQUIRE n.key IS UNIQUE",
)

INDEXES: tuple[str, ...] = (
    "CREATE INDEX part_blocking_key IF NOT EXISTS FOR (n:Part) ON (n.blocking_key)",
)

ALL: tuple[str, ...] = CONSTRAINTS + INDEXES
