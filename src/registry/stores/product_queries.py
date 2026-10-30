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

# blocking_key 인덱스로 찾고, 고정 버전의 클래스 목록으로 거른다(현재 그래프의 SUBCLASS_OF를 따라가지 않는다)
FIND_CANDIDATES_BLOCKED = """
MATCH (p:Part {blocking_key: $blocking_key})-[:INSTANCE_OF]->(pc:Class)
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
