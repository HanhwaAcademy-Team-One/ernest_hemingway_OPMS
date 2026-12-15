"""제품 마스터 Cypher(PRD 10.3·10.6절). 모두 상수이고 값은 파라미터로 바인딩한다.

UPSERT_PART 묶음은 seed load(Step 2b)와 register(Step 8)가 함께 쓴다. 값은 호출하는 쪽이 CompiledOntology.project()로 거른다.
"""

# :Part MERGE. 출처(record_origin, origin.ORIGINS)와 created_by_review는 새로 만들 때만 쓴다(CR-002 D1·D3).
# 둘 다 돌려준다: register는 created_by_review를 Python으로 비교해 다른 검토 건의 품목인지 확인하고(D5),
# seed load는 record_origin이 seed가 아니면 실패한다(D7). Cypher에서 출처·소유 속성을 <>로 비교하지 않는다(D4)
UPSERT_PART = """
MATCH (c:Class {code: $class_code})
MERGE (p:Part {part_no: $part_no})
ON CREATE SET p.created_at = datetime(), p.created_by_review = $review_id, p.record_origin = $origin
SET p += $values, p.blocking_key = $blocking_key, p.updated_at = datetime()
WITH p, c
OPTIONAL MATCH (p)-[old:INSTANCE_OF]->(other:Class) WHERE other <> c
DELETE old
WITH DISTINCT p, c
MERGE (p)-[:INSTANCE_OF]->(c)
RETURN p.created_by_review AS created_by_review, p.record_origin AS record_origin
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

# 협력사 품번(비교 키) MERGE. 이미 다른 :Part를 가리키면 잇지 않고 taken으로 돌려준다(덮어쓰지 않는다).
# REFERS_TO의 source·review_id는 처음 연결할 때만 쓴다(CR-002 D9, 불변식 P4). 같은 연결을 다시 해도 처음 출처가 남는다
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
  ON CREATE SET r.source = $source, r.review_id = $review_id)
RETURN taken
"""

# 협력사 생성(registry supplier add). 이름은 처음 값을 남긴다(이미 있는 이름은 덮어쓰지 않고, 이름 없는 노드에는 채운다).
# 돌려받은 name이 요청과 다르면 호출하는 쪽이 충돌로 본다(Python 비교). 새로 만들었는지는 GET_SUPPLIER를 먼저 읽어 안다
GET_SUPPLIER = "MATCH (s:Supplier {code: $code}) RETURN s.name AS name"

CREATE_SUPPLIER = """
MERGE (s:Supplier {code: $code})
SET s.name = coalesce(s.name, $name)
RETURN s.name AS name
"""

# seed load: 이름은 만들 때(또는 이름이 없는 노드에)만 쓴다. registry supplier add로 만든 협력사의 이름을 suppliers.yaml이 덮어쓰지 않는다.
# 이름이 다른 코드는 SUPPLIER_NAMES로 먼저 읽어 경고만 한다(seed_load)
UPSERT_SUPPLIERS = """
UNWIND $rows AS row
MERGE (s:Supplier {code: row.code})
SET s.name = coalesce(s.name, row.name)
"""

SUPPLIER_NAMES = "MATCH (s:Supplier) WHERE s.code IN $codes RETURN s.code AS code, s.name AS name"

# (협력사, 부품) 단가(SUPPLIES). :Supplier·:Part는 MATCH로만 찾고 만들지 않는다. 같은 쌍에 관계는 하나(MERGE).
# 단가·통화는 supply.py의 정규형 문자열이다. source·review_id는 처음 만들 때만 쓴다(REFERS_TO와 같이 처음 출처 유지).
# 비교는 쓰기 전에 FIND_SUPPLY로 읽어 Python에서 한다(product_repo.decide_supply). 협력사나 부품이 없으면 행이 없다
SUPPLY_FIELDS = """s.code AS supplier, p.part_no AS part_no, r.unitPrice AS unit_price, r.currency AS currency,
       r.source AS source, r.review_id AS review_id"""

FIND_SUPPLY = """
MATCH (s:Supplier {code: $supplier})-[r:SUPPLIES]->(p:Part {part_no: $part_no})
RETURN """ + SUPPLY_FIELDS + """
"""

CREATE_SUPPLY = """
MATCH (s:Supplier {code: $supplier})
MATCH (p:Part {part_no: $part_no})
MERGE (s)-[r:SUPPLIES]->(p)
ON CREATE SET r.unitPrice = $unit_price, r.currency = $currency, r.source = $source, r.review_id = $review_id,
              r.created_at = datetime()
RETURN r.unitPrice AS unit_price
"""

# 값만 바꾼다(accept_change). source·review_id는 처음 값을 그대로 둔다. 이력은 남기지 않는다
UPDATE_SUPPLY = """
MATCH (:Supplier {code: $supplier})-[r:SUPPLIES]->(:Part {part_no: $part_no})
SET r.unitPrice = $unit_price, r.currency = $currency, r.updated_at = datetime()
RETURN r.unitPrice AS unit_price
"""

_SUPPLY_FILTER = """
MATCH (s:Supplier)-[r:SUPPLIES]->(p:Part)
WHERE ($supplier IS NULL OR s.code = $supplier) AND ($part_no IS NULL OR p.part_no = $part_no)
"""

LIST_SUPPLIES = _SUPPLY_FILTER + "RETURN " + SUPPLY_FIELDS + """
ORDER BY supplier, part_no
SKIP $skip LIMIT $limit
"""

COUNT_SUPPLIES = _SUPPLY_FILTER + "RETURN count(r) AS total"

# ERP outbox 이벤트(KAN-supplier-price 7절). event_key MERGE라 같은 변경을 다시 써도 이벤트가 늘지 않고, event_id(ULID)는 처음 만들 때만 정한다.
# 등록·협력사 생성과 같은 트랜잭션에서 쓰므로 롤백(dry_run·price_conflict·재검증 실패)과 함께 사라진다. payload는 JSON 문자열 하나다
MERGE_OUTBOX_EVENT = """
MERGE (e:OutboxEvent {event_key: $event_key})
ON CREATE SET e.event_id = $event_id, e.type = $type, e.occurred_at = $occurred_at, e.payload = $payload,
              e.record_origin = $origin
RETURN e.event_id AS event_id
"""

# 읽기 전용 export. event_id(ULID) 사전순이 시간순이고 커서는 `>`로만 비교한다(null 안전 규칙). 쪽 크기는 호출하는 쪽이 정한다
LIST_OUTBOX_EVENTS = """
MATCH (e:OutboxEvent)
WHERE ($since IS NULL OR e.event_id > $since) AND ($type IS NULL OR e.type = $type)
RETURN e.event_id AS event_id, e.event_key AS event_key, e.type AS type, e.occurred_at AS occurred_at,
       e.payload AS payload, e.record_origin AS record_origin
ORDER BY event_id
LIMIT $limit
"""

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

# 예약은 번호마다 노드 하나(D20). part_no 고유, review_id는 일반 인덱스. 상태 기계는 CR-001 3절 #neo4j:
# (없음) → active(T1) → used(T3, 신규 등록 커밋) | void(T4 linked, T5 part_no_collision, T6 rejected). 번호는 다시 active가 되지 않는다.
# origin은 review(검토 건) | seed(시드, review_id null, used뿐) | import(자리만). origin이 없는 예약은 이전 데이터라 review로 본다.
# 출처 값은 origin.ORIGINS의 상수를 파라미터로 받는다($origin, $review_origin = origin.ORIGIN_REVIEW). 쿼리에 리터럴로 두지 않는다.
# 예약 순서(Neo4jProductRepo.reserve_part_no): LOCK_PART_SEQUENCE(잠금·순번·형식) → 형식 판단(product_repo.lock_part_sequence)
# → GET_REVIEW_RESERVATION(active·used) → (없으면) FIRST_FREE_PART_NO → SET_PART_SEQUENCE → CREATE_RESERVATION.
# 같은 review_id의 두 예약이 동시에 active를 확인하면 둘 다 '없음'을 보고 번호를 둘 만들 수 있다. 확인보다 먼저 :Sequence에 쓰기 잠금을
# 잡아 두 번째 트랜잭션이 첫 번째의 커밋을 기다린 뒤 확인하게 한다(read committed라 그때는 첫 번째의 active가 보인다)

# :Sequence 노드에 쓰기 잠금을 잡고 순번과 기록된 형식을 읽는다. 처음 만들 때 형식(prefix, digits)을 함께 기록한다(CR-001 5절).
# _lock은 같은 문장에서 쓰고 지워 속성은 남지 않고, 잠금은 트랜잭션 끝까지 간다
LOCK_PART_SEQUENCE = """
MERGE (s:Sequence {name: 'part'}) ON CREATE SET s.next = 1, s.prefix = $prefix, s.digits = $digits
SET s._lock = true
REMOVE s._lock
RETURN s.next AS next, s.prefix AS prefix, s.digits AS digits
"""

# 형식 기록이 없을 때 발급 이력이 있는가: origin이 review이거나 없는 예약(시드 예약은 발급 이력이 아니다)
HAS_ISSUED_RESERVATIONS = """
RETURN EXISTS { MATCH (r:PartReservation) WHERE coalesce(r.origin, $review_origin) = $review_origin } AS issued
"""

# 형식 기록이 없고 발급 이력도 없을 때만 현재 설정을 기록한다(잠금을 쥔 트랜잭션 안)
RECORD_PART_NO_FORMAT = """
MATCH (s:Sequence {name: 'part'})
SET s.prefix = $prefix, s.digits = $digits
"""

# 그 검토 건의 active 또는 used 예약(T2·T7). 둘 다 있으면(불변식 위반) used를 먼저 돌려 번호를 두 번 내지 않는다(D-c)
GET_REVIEW_RESERVATION = """
MATCH (r:PartReservation {review_id: $review_id})
WHERE r.status IN ['active', 'used'] AND coalesce(r.origin, $review_origin) = $review_origin
RETURN r.part_no AS part_no, r.status AS status
ORDER BY CASE r.status WHEN 'used' THEN 0 ELSE 1 END, part_no
LIMIT 1
"""

# 후보 번호($part_nos, 순번부터 차례로) 중 예약 노드(상태 무관)도 :Part도 없는 첫 번호와 그 위치(R2, 불변식 6). 순번이 되돌려졌거나
# (:Sequence 손상) 예약 없이 들어온 :Part가 있어도 그 번호를 다시 내지 않는다. 후보마다 고유 제약 인덱스로 찾는다
FIRST_FREE_PART_NO = """
UNWIND range(0, size($part_nos) - 1) AS offset
WITH offset, $part_nos[offset] AS part_no
WHERE NOT EXISTS { MATCH (:PartReservation {part_no: part_no}) }
  AND NOT EXISTS { MATCH (:Part {part_no: part_no}) }
RETURN offset, part_no
ORDER BY offset
LIMIT 1
"""

SET_PART_SEQUENCE = """
MATCH (s:Sequence {name: 'part'})
SET s.next = $next
"""

# seed load: 순번을 시드 최대 순번 다음으로 올린다. 이미 더 크면 그대로 둔다(T0, next = max(next, 최대 순번 + 1))
RAISE_PART_SEQUENCE = """
MATCH (s:Sequence {name: 'part'})
SET s.next = CASE WHEN s.next >= $next THEN s.next ELSE $next END
"""

CREATE_RESERVATION = """
CREATE (:PartReservation {part_no: $part_no, review_id: $review_id, origin: $origin, status: 'active',
                          created_at: datetime()})
"""

# T0: 현재 형식의 시드 품번은 origin=seed, review_id=null인 used 예약을 갖는다. 이미 있으면 그대로 두고 그 출처를 돌려준다
# (seed가 아니면 시드와 발급 번호의 충돌이라 호출하는 쪽이 실패시킨다)
MERGE_SEED_RESERVATION = """
MERGE (r:PartReservation {part_no: $part_no})
ON CREATE SET r.origin = $origin, r.status = 'used', r.created_at = datetime(), r.used_at = datetime()
RETURN coalesce(r.origin, $review_origin) AS origin, r.status AS status, r.review_id AS review_id
"""

# T4·T5·T6(·T8): 그 검토 건의 active 예약을 폐기한다. 노드는 지우지 않고 status·voided_at·void_reason(VOID_REASONS)을 남긴다.
# active에만 매치하므로 used·void·시드 예약은 바뀌지 않는다(다시 실행하면 0건)
VOID_ACTIVE_RESERVATION = """
MATCH (r:PartReservation {review_id: $review_id, status: 'active'})
WHERE coalesce(r.origin, $review_origin) = $review_origin
SET r.status = 'void', r.voided_at = datetime(), r.void_reason = $reason
RETURN r.part_no AS part_no
ORDER BY part_no
"""

# T3: 신규 등록 커밋과 같은 트랜잭션에서 그 검토 건의 active 예약을 used로. 0건이면 예약이 active가 아니다(D-b, 호출하는 쪽이 롤백)
MARK_RESERVATION_USED = """
MATCH (r:PartReservation {part_no: $part_no, review_id: $review_id, status: 'active'})
WHERE coalesce(r.origin, $review_origin) = $review_origin
SET r.status = 'used', r.used_at = datetime()
RETURN r.part_no AS part_no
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

# 부품 상세(A-09): 값, 출처(record_origin, 이전 전 데이터면 null 그대로), 협력사 품번(연결 출처 포함), 연결 문서 doc_id
# 한 건(GET_PART_DETAIL)과 여러 건(GET_PARTS_DETAIL, 챗봇 일괄 읽기)이 같은 꼬리를 쓴다. 여러 건은 UNWIND로 한 번에 읽는다
_PART_DETAIL_TAIL = """
OPTIONAL MATCH (sp:SupplierPart)-[r:REFERS_TO]->(p)
OPTIONAL MATCH (sp)-[:OF_SUPPLIER]->(s:Supplier)
WITH p, pc, collect(CASE WHEN sp IS NULL THEN null ELSE {supplier: s.code, supplier_name: coalesce(s.name, s.code),
                    supplier_part_no: sp.supplier_part_no, source: r.source} END) AS supplier_parts
OPTIONAL MATCH (d:SourceDoc)-[:DESCRIBES]->(p)
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values, toString(p.created_at) AS created_at,
       p.created_by_review AS created_by_review, p.record_origin AS record_origin, supplier_parts,
       collect(d.doc_id) AS doc_ids
"""

GET_PART_DETAIL = "MATCH (p:Part {part_no: $part_no})-[:INSTANCE_OF]->(pc:Class)" + _PART_DETAIL_TAIL

GET_PARTS_DETAIL = """
UNWIND $part_nos AS wanted
MATCH (p:Part {part_no: wanted})-[:INSTANCE_OF]->(pc:Class)""" + _PART_DETAIL_TAIL

# 챗봇: 속성 하나의 값별 부품 수(GROUP BY 한 번). 속성 키는 호출하는 쪽이 스냅샷의 검색 칸으로 확인한 값이고 파라미터로만 바인딩한다
# (p[$prop_key]는 동적 속성 접근이라 쿼리 문자열을 조립하지 않는다). 값이 없는 부품은 value가 null인 묶음 하나로 나온다.
# :Class(code) 고유 제약 인덱스에서 출발한다(:Part 레이블 스캔을 막는다, SEARCH_CANDIDATES_SCOPE와 같은 이유)
VALUE_COUNTS = """
MATCH (pc:Class)
USING INDEX pc:Class(code)
WHERE pc.code IN $class_codes
MATCH (pc)<-[:INSTANCE_OF]-(p:Part)
RETURN p[$prop_key] AS value, count(p) AS n
"""

# 챗봇: 검토 건이 신규로 만든 품목(created_by_review). 연결(link)만 한 검토 건은 품목을 만들지 않으므로 빈 목록이다
PARTS_OF_REVIEW = """
MATCH (p:Part {created_by_review: $review_id})
RETURN p.part_no AS part_no
ORDER BY part_no
"""

# 챗봇: 협력사별 연결 부품 수(개수만). 협력사 품번 값(supplier_part_no)은 읽지 않는다
SUPPLIER_PART_COUNTS = """
MATCH (s:Supplier)
OPTIONAL MATCH (sp:SupplierPart)-[:OF_SUPPLIER]->(s)
OPTIONAL MATCH (sp)-[:REFERS_TO]->(p:Part)
RETURN s.code AS supplier, coalesce(s.name, s.code) AS name, count(DISTINCT sp) AS supplier_part_count,
       count(DISTINCT p) AS part_count
ORDER BY supplier
"""

LIST_SUPPLIERS = "MATCH (s:Supplier) RETURN s.code AS code, coalesce(s.name, s.code) AS name ORDER BY code"

COUNT_BY_CLASS = "MATCH (p:Part)-[:INSTANCE_OF]->(c:Class) RETURN c.code AS class_code, count(p) AS n"

# reconcile: 검토 건이 만든 품목. 출처로 고른다($review_origin = origin.ORIGIN_REVIEW, CR-002 D6).
# record_origin이 없는 :Part(이전 전)는 추정하지 않고 빠진다(= 비교라 null은 매치되지 않는다)
PARTS_CREATED_BY_REVIEW = """
MATCH (p:Part) WHERE p.record_origin = $review_origin
RETURN p.part_no AS part_no, p.created_by_review AS review_id
ORDER BY part_no
"""

# ---------------------------------------------------------------------------- 부품 속성 검색(CR-005 PS10·PS11). 읽기 전용
# ORDER BY 없음: 정렬은 part_search가 하고, LIMIT이 넓은 범위에서 일찍 멈추게 한다. 일치 판단은 하지 않는다(Python 한 곳).
# created_ms는 정렬용 epoch 밀리초(문자열 정렬은 소수 자릿수가 값마다 달라 시간순이 아니다, PS12)
# created_ms는 created_at이 ZONED DATETIME일 때만 계산한다(B2-FIX-B). 문자열 등 다른 타입이 하나라도 섞이면 .epochMillis가
# 검색 전체를 실패시키므로 null(정렬 맨 뒤)로 둔다. created_at 자체는 toString으로 그대로 보인다

# 블로킹 키 인덱스에서 출발하고 고정 스냅샷의 클래스 목록으로 거른다(FIND_CANDIDATES_BLOCKED와 같은 이유로 힌트 고정)
SEARCH_CANDIDATES_BLOCKED = """
MATCH (p:Part)-[:INSTANCE_OF]->(pc:Class)
USING INDEX p:Part(blocking_key)
WHERE p.blocking_key IN $blocking_keys AND pc.code IN $class_codes
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values,
       toString(p.created_at) AS created_at,
       CASE WHEN p.created_at IS :: ZONED DATETIME THEN p.created_at.epochMillis END AS created_ms
LIMIT $limit
"""

# 좁힐 수 없을 때: :Class(code) 고유 제약 인덱스에서 출발해 INSTANCE_OF를 거꾸로 따라간다(:Part 레이블 스캔을 막는다)
SEARCH_CANDIDATES_SCOPE = """
MATCH (pc:Class)
USING INDEX pc:Class(code)
WHERE pc.code IN $class_codes
MATCH (pc)<-[:INSTANCE_OF]-(p:Part)
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values,
       toString(p.created_at) AS created_at,
       CASE WHEN p.created_at IS :: ZONED DATETIME THEN p.created_at.epochMillis END AS created_ms
LIMIT $limit
"""
