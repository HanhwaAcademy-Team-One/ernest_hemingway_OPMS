"""제품 마스터 Cypher(PRD 10.3·10.6절). 모두 상수이고 값은 파라미터로 바인딩한다.

UPSERT_PART 묶음은 seed load(Step 2b)와 register(Step 8)가 함께 쓴다. 값은 호출하는 쪽이 CompiledOntology.project()로 거른다.
"""

# :Part MERGE. 새로 만들 때만 created_by_review를 쓴다(register는 반환값으로 다른 검토 건의 품목인지 확인한다)
UPSERT_PART = """
MATCH (c:Class {code: $class_code})
MERGE (p:Part {part_no: $part_no})
ON CREATE SET p.created_at = datetime(), p.created_by_review = $review_id
SET p += $values, p.blocking_key = $blocking_key, p.updated_at = datetime()
WITH p, c
OPTIONAL MATCH (p)-[old:INSTANCE_OF]->(other:Class) WHERE other <> c
DELETE old
WITH DISTINCT p, c
MERGE (p)-[:INSTANCE_OF]->(c)
RETURN p.created_by_review AS created_by_review
"""

# 개념형 값의 HAS_VALUE를 노드 속성과 같게 다시 잇는다. linked가 개념 수보다 적으면 없는 개념이다
RELINK_CONCEPT_VALUES = """
MATCH (p:Part {part_no: $part_no})
OPTIONAL MATCH (p)-[old:HAS_VALUE]->() WHERE old.prop IN $concept_props
DELETE old
WITH DISTINCT p
UNWIND $concepts AS cv
MATCH (x:Concept {code: cv.code})
MERGE (p)-[:HAS_VALUE {prop: cv.prop}]->(x)
RETURN count(*) AS linked
"""

# 협력사 품번(비교 키) MERGE. 이미 다른 :Part를 가리키면 잇지 않고 taken으로 돌려준다(덮어쓰지 않는다)
LINK_SUPPLIER_PART = """
MATCH (p:Part {part_no: $part_no})
MERGE (s:Supplier {code: $supplier})
MERGE (sp:SupplierPart {key: $key})
ON CREATE SET sp.supplier_part_no = $supplier_part_no
MERGE (sp)-[:OF_SUPPLIER]->(s)
WITH p, sp
OPTIONAL MATCH (sp)-[:REFERS_TO]->(other:Part) WHERE other <> p
WITH p, sp, collect(other.part_no) AS taken
FOREACH (_ IN CASE WHEN size(taken) = 0 THEN [1] ELSE [] END |
  MERGE (sp)-[r:REFERS_TO]->(p)
  SET r.source = $source, r.review_id = $review_id)
RETURN taken
"""

UPSERT_SUPPLIERS = "UNWIND $rows AS row MERGE (s:Supplier {code: row.code}) SET s.name = row.name"

ENSURE_PART_SEQUENCE = "MERGE (s:Sequence {name: 'part'}) ON CREATE SET s.next = 1"

# ---------------------------------------------------------------------------- 조회(dedupe, Step 7)

# 협력사 품번은 비교 키(supplier|normalize_part_no)로 찾는다
FIND_BY_SUPPLIER_PART = """
MATCH (:SupplierPart {key: $key})-[:REFERS_TO]->(p:Part)
RETURN p.part_no AS part_no
"""

# blocking_key 인덱스로 찾고, 고정 버전의 클래스 목록으로 거른다(현재 그래프의 SUBCLASS_OF를 따라가지 않는다).
# USING INDEX: 통계가 작거나 낡으면 계획기가 :Class(code) 고유 제약에서 출발해 INSTANCE_OF를 거꾸로 따라간다(10/30 진단).
# 클래스 하나에 품목이 몰리면 그 계획은 클래스의 품목 전체를 훑으므로, 블로킹 키 인덱스에서 출발하도록 고정한다
FIND_CANDIDATES_BLOCKED = """
MATCH (p:Part {blocking_key: $blocking_key})-[:INSTANCE_OF]->(pc:Class)
USING INDEX p:Part(blocking_key)
WHERE pc.code IN $class_codes
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values
ORDER BY part_no
"""

# 블로킹 값이 없을 때: 그 클래스 목록 전체
FIND_CANDIDATES_FAMILY = """
MATCH (p:Part)-[:INSTANCE_OF]->(pc:Class)
WHERE pc.code IN $class_codes
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values
ORDER BY part_no
"""

GET_PART = """
MATCH (p:Part {part_no: $part_no})-[:INSTANCE_OF]->(pc:Class)
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values
"""

# ---------------------------------------------------------------------------- 품번 예약·등록(Step 8)

# 예약은 번호마다 노드 하나(D20). part_no 고유, review_id는 일반 인덱스. review_id마다 active는 최대 하나이고 폐기 번호는 재사용하지 않는다.
# 예약 순서(Neo4jProductRepo.reserve_part_no): LOCK_PART_SEQUENCE(순번 읽기) → GET_ACTIVE_RESERVATION → (없으면) FIRST_FREE_PART_NO로
# 순번부터 후보 창에서 예약되지 않은 첫 번호 → SET_PART_SEQUENCE → CREATE_RESERVATION.
# 같은 review_id의 두 예약이 동시에 active를 확인하면 둘 다 '없음'을 보고 번호를 둘 만들 수 있다. 확인보다 먼저 :Sequence에 쓰기 잠금을
# 잡아 두 번째 트랜잭션이 첫 번째의 커밋을 기다린 뒤 확인하게 한다(read committed라 그때는 첫 번째의 active가 보인다)

# :Sequence 노드에 쓰기 잠금을 잡고 순번을 읽는다. 같은 문장에서 쓰고 지워 속성은 남지 않고, 잠금은 트랜잭션 끝까지 간다
LOCK_PART_SEQUENCE = """
MERGE (s:Sequence {name: 'part'}) ON CREATE SET s.next = 1
SET s._lock = true
REMOVE s._lock
RETURN s.next AS next
"""

GET_ACTIVE_RESERVATION = """
MATCH (r:PartReservation {review_id: $review_id, status: 'active'})
RETURN r.part_no AS part_no
"""

# 후보 번호($part_nos, 순번부터 차례로) 중 예약 노드(active·void)가 없는 첫 번호와 그 위치. 순번이 되돌려졌거나(:Sequence 손상)
# 다른 DB를 가리켜도 이미 예약된 번호는 다시 내지 않는다(part_no 고유 제약 앞에서 건너뛴다). 후보마다 고유 제약 인덱스로 찾는다
FIRST_FREE_PART_NO = """
UNWIND range(0, size($part_nos) - 1) AS offset
WITH offset, $part_nos[offset] AS part_no
WHERE NOT EXISTS { MATCH (:PartReservation {part_no: part_no}) }
RETURN offset, part_no
ORDER BY offset
LIMIT 1
"""

SET_PART_SEQUENCE = """
MATCH (s:Sequence {name: 'part'})
SET s.next = $next
"""

CREATE_RESERVATION = """
CREATE (:PartReservation {part_no: $part_no, review_id: $review_id, status: 'active', created_at: datetime()})
"""

# 폐기: 노드는 지우지 않고 status·voided_at·void_reason(이슈 코드)을 남긴다
VOID_RESERVATION = """
MATCH (r:PartReservation {review_id: $review_id, part_no: $part_no, status: 'active'})
SET r.status = 'void', r.voided_at = datetime(), r.void_reason = $reason
"""

# 이전(registry migrate reservations): 예전 모양(review_id마다 노드 하나 + voided 목록)을 번호마다 노드 하나로
LEGACY_RESERVATIONS = """
MATCH (r:PartReservation) WHERE r.voided IS NOT NULL
RETURN r.review_id AS review_id, r.part_no AS part_no, r.status AS status, r.voided AS voided
ORDER BY review_id
"""

RESERVATION_PART_NOS = "MATCH (r:PartReservation) RETURN r.part_no AS part_no"

# voided의 번호마다 void 노드를 만든다. 그 번호의 노드가 이미 있으면(폐기만 하고 새 예약이 없던 노드 자신 등) 만들지 않는다
MIGRATE_RESERVATION = """
MATCH (r:PartReservation {review_id: $review_id}) WHERE r.voided IS NOT NULL
FOREACH (voided_no IN r.voided |
  MERGE (v:PartReservation {part_no: voided_no})
  ON CREATE SET v.review_id = r.review_id, v.status = 'void', v.void_reason = null, v.migrated_at = datetime())
REMOVE r.voided
"""

# 등록 순서 2: 이 검토 건의 문서가 이미 이 품번에 연결돼 있으면 직전 실행이 커밋까지 끝난 재실행이다
ALREADY_REGISTERED = """
MATCH (:SourceDoc {doc_id: $doc_id})-[:DESCRIBES]->(p:Part {part_no: $part_no})
RETURN p.part_no AS part_no
"""

# 등록 순서 3-1: 신규 등록의 첫 쓰기. 같은 키의 신규 등록을 이 노드의 쓰기 잠금으로 직렬화한다
TAKE_DEDUPE_LOCK = "MERGE (l:DedupeLock {key: $key}) SET l.at = timestamp()"

LINK_SOURCE_DOC = """
MATCH (p:Part {part_no: $part_no})
MERGE (d:SourceDoc {doc_id: $doc_id})
MERGE (d)-[:DESCRIBES]->(p)
"""

# ---------------------------------------------------------------------------- 웹 조회(Step 10). 모두 읽기 전용

# 부품 목록(A-08). class_codes가 null이면 전체, q는 품번이나 속성값에 부분 일치(소문자로 비교, 메타 필드 제외). 최근 등록부터
_PART_FILTER = """
MATCH (p:Part)-[:INSTANCE_OF]->(pc:Class)
WHERE ($class_codes IS NULL OR pc.code IN $class_codes)
  AND ($q IS NULL OR toLower(p.part_no) CONTAINS $q
       OR any(k IN keys(p) WHERE NOT k IN $meta AND toLower(toString(p[k])) CONTAINS $q))
"""

LIST_PARTS = _PART_FILTER + """
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values, toString(p.created_at) AS created_at
ORDER BY p.created_at DESC, part_no
SKIP $skip LIMIT $limit
"""

COUNT_PARTS = _PART_FILTER + "RETURN count(p) AS total"

# 부품 상세(A-09): 값, 협력사 품번(연결 출처 포함), 연결 문서 doc_id
GET_PART_DETAIL = """
MATCH (p:Part {part_no: $part_no})-[:INSTANCE_OF]->(pc:Class)
OPTIONAL MATCH (sp:SupplierPart)-[r:REFERS_TO]->(p)
OPTIONAL MATCH (sp)-[:OF_SUPPLIER]->(s:Supplier)
WITH p, pc, collect(CASE WHEN sp IS NULL THEN null ELSE {supplier: s.code, supplier_name: coalesce(s.name, s.code),
                    supplier_part_no: sp.supplier_part_no, source: r.source} END) AS supplier_parts
OPTIONAL MATCH (d:SourceDoc)-[:DESCRIBES]->(p)
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values, toString(p.created_at) AS created_at,
       p.created_by_review AS created_by_review, supplier_parts, collect(d.doc_id) AS doc_ids
"""

LIST_SUPPLIERS = "MATCH (s:Supplier) RETURN s.code AS code, coalesce(s.name, s.code) AS name ORDER BY code"

COUNT_BY_CLASS = "MATCH (p:Part)-[:INSTANCE_OF]->(c:Class) RETURN c.code AS class_code, count(p) AS n"

# reconcile: 검토 건이 만든 품목(시드 제외)
PARTS_CREATED_BY_REVIEW = """
MATCH (p:Part) WHERE p.created_by_review IS NOT NULL AND p.created_by_review <> 'seed'
RETURN p.part_no AS part_no, p.created_by_review AS review_id
ORDER BY part_no
"""
