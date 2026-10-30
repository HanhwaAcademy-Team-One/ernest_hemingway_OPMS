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

# 검토 건마다 예약 노드 하나(review_id 고유). 폐기한 번호는 voided 목록에 남긴다
GET_ACTIVE_RESERVATION = """
MATCH (r:PartReservation {review_id: $review_id, status: 'active'})
RETURN r.part_no AS part_no
"""

# 순번을 1 올리고 올리기 전 값을 돌려준다. SET이 :Sequence 노드에 쓰기 잠금을 잡아 원자적이다
NEXT_PART_SEQUENCE = """
MERGE (s:Sequence {name: 'part'}) ON CREATE SET s.next = 1
SET s.next = s.next + 1
RETURN s.next - 1 AS value
"""

ACTIVATE_RESERVATION = """
MERGE (r:PartReservation {review_id: $review_id})
ON CREATE SET r.created_at = datetime(), r.voided = []
SET r.part_no = $part_no, r.status = 'active'
"""

VOID_RESERVATION = """
MATCH (r:PartReservation {review_id: $review_id, part_no: $part_no, status: 'active'})
SET r.status = 'void', r.voided = coalesce(r.voided, []) + $part_no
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

# reconcile: 검토 건이 만든 품목(시드 제외)
PARTS_CREATED_BY_REVIEW = """
MATCH (p:Part) WHERE p.created_by_review IS NOT NULL AND p.created_by_review <> 'seed'
RETURN p.part_no AS part_no, p.created_by_review AS review_id
ORDER BY part_no
"""
