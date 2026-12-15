"""온톨로지 sync·diff의 Cypher(PRD 10.3·10.4절). 모두 상수이고 값은 파라미터로 바인딩한다.

온톨로지 노드(Class, Entity, Relation, Property, Scheme, Concept, Term, Rule)와 그 사이 관계만 다룬다. :Part·:SupplierPart·
:Supplier·:SourceDoc·:Sequence·:PartReservation·:DedupeLock은 건드리지 않는다(10.4절 6번). :Entity(온톨로지의 협력사 '종류')와
:Supplier(제품 데이터의 협력사 '인스턴스')는 다른 노드다.
"""

CURRENT_VERSION = """
MATCH (v:OntologyVersion {current: true})
RETURN v.version AS version, v.hash AS hash, v.snapshot AS snapshot
"""

# ---- 제품 보호 검사용 조회(읽기 전용)
CLASS_USAGE = """
MATCH (p:Part)-[:INSTANCE_OF]->(c:Class)
RETURN c.code AS code, collect(p.part_no) AS part_nos
"""
# 개념을 쓰는 품목: 개념형 속성 값(HAS_VALUE)과, 협력사 단가 선(SUPPLIES)의 통화 코드(선의 속성 문자열)가 가리키는 부품
CONCEPT_USAGE = """
CALL {
  MATCH (p:Part)-[:HAS_VALUE]->(x:Concept)
  RETURN x.code AS code, p.part_no AS part_no
  UNION
  MATCH (:Supplier)-[s:SUPPLIES]->(p:Part)
  WHERE s.currency IS NOT NULL
  RETURN s.currency AS code, p.part_no AS part_no
}
RETURN code, collect(DISTINCT part_no) AS part_nos
"""
PROPERTY_USAGE = """
MATCH (p:Part)
UNWIND keys(p) AS key
RETURN key, collect(p.part_no) AS part_nos
"""
PART_VALUES = """
MATCH (p:Part)-[:INSTANCE_OF]->(c:Class)
RETURN p.part_no AS part_no, c.code AS class_code, properties(p) AS values
"""

# ---- 온톨로지 관계 지우기(다시 만들기 전). 관계 유형마다 고정 문장 하나
DELETE_RELATIONSHIPS: tuple[str, ...] = (
    "MATCH (:Class)-[r:SUBCLASS_OF]->(:Class) DELETE r",
    "MATCH (:Property)-[r:VALUES_FROM]->(:Scheme) DELETE r",
    "MATCH (:Class)-[r:HAS_PROPERTY]->(:Property) DELETE r",
    "MATCH (:Class)-[r:KEY_PROPERTY]->(:Property) DELETE r",
    "MATCH (:Class)-[r:DISTINGUISHED_BY]->(:Property) DELETE r",
    "MATCH (:Concept)-[r:IN_SCHEME]->(:Scheme) DELETE r",
    "MATCH (:Concept)-[r:BROADER]->(:Concept) DELETE r",
    "MATCH (:Term)-[r:DENOTES]->() DELETE r",
    "MATCH (:Rule)-[r:APPLIES_TO]->(:Class) DELETE r",
    "MATCH (:Rule)-[r:WITH_CLASS]->(:Class) DELETE r",
    "MATCH (:Relation)-[r:FROM]->() DELETE r",
    "MATCH (:Relation)-[r:TO]->(:Class) DELETE r",
    "MATCH (:Relation)-[r:HAS_ATTRIBUTE]->(:Property) DELETE r",
)

# ---- 노드 MERGE와 원본에 없는 노드 삭제
UPSERT_CLASSES = """
UNWIND $rows AS row
MERGE (n:Class {code: row.code})
SET n.label_ko = row.label_ko, n.label_en = row.label_en, n.definition = row.definition,
    n.leaf = row.leaf, n.family_root = row.family_root
"""
DELETE_STALE_CLASSES = "MATCH (n:Class) WHERE NOT n.code IN $keys DETACH DELETE n"

UPSERT_ENTITIES = """
UNWIND $rows AS row
MERGE (n:Entity {code: row.code})
SET n.label_ko = row.label_ko, n.label_en = row.label_en, n.definition = row.definition
"""
DELETE_STALE_ENTITIES = "MATCH (n:Entity) WHERE NOT n.code IN $keys DETACH DELETE n"

UPSERT_RELATIONS = """
UNWIND $rows AS row
MERGE (n:Relation {code: row.code})
SET n.label_ko = row.label_ko, n.label_en = row.label_en, n.definition = row.definition, n.kind = row.kind,
    n.symmetric = row.symmetric
"""
DELETE_STALE_RELATIONS = "MATCH (n:Relation) WHERE NOT n.code IN $keys DETACH DELETE n"

UPSERT_PROPERTIES = """
UNWIND $rows AS row
MERGE (n:Property {key: row.key})
SET n.label_ko = row.label_ko, n.label_en = row.label_en, n.datatype = row.datatype,
    n.canonical_unit = row.canonical_unit, n.pattern = row.pattern
"""
DELETE_STALE_PROPERTIES = "MATCH (n:Property) WHERE NOT n.key IN $keys DETACH DELETE n"

UPSERT_SCHEMES = "UNWIND $rows AS row MERGE (:Scheme {code: row.code})"
DELETE_STALE_SCHEMES = "MATCH (n:Scheme) WHERE NOT n.code IN $keys DETACH DELETE n"

UPSERT_CONCEPTS = """
UNWIND $rows AS row
MERGE (n:Concept {code: row.code})
SET n.pref_label = row.pref_label, n.selectable = row.selectable, n.is_none = row.is_none
"""
DELETE_STALE_CONCEPTS = "MATCH (n:Concept) WHERE NOT n.code IN $keys DETACH DELETE n"

UPSERT_TERMS = "UNWIND $rows AS row MERGE (n:Term {norm: row.norm}) SET n.text = row.text"
DELETE_STALE_TERMS = "MATCH (n:Term) WHERE NOT n.norm IN $keys DETACH DELETE n"

UPSERT_RULES = """
UNWIND $rows AS row
MERGE (n:Rule {id: row.id})
SET n.type = row.type, n.spec_json = row.spec_json, n.severity = row.severity, n.message = row.message
"""
DELETE_STALE_RULES = "MATCH (n:Rule) WHERE NOT n.id IN $keys DETACH DELETE n"

# ---- 관계 만들기
LINK_SUBCLASS_OF = """
UNWIND $rows AS row
MATCH (c:Class {code: row.child}), (p:Class {code: row.parent})
MERGE (c)-[:SUBCLASS_OF]->(p)
"""
LINK_VALUES_FROM = """
UNWIND $rows AS row
MATCH (p:Property {key: row.prop}), (s:Scheme {code: row.scheme})
MERGE (p)-[:VALUES_FROM]->(s)
"""
LINK_HAS_PROPERTY = """
UNWIND $rows AS row
MATCH (c:Class {code: row.class_code}), (p:Property {key: row.prop})
MERGE (c)-[r:HAS_PROPERTY]->(p)
SET r += row.props
"""
LINK_KEY_PROPERTY = """
UNWIND $rows AS row
MATCH (c:Class {code: row.class_code}), (p:Property {key: row.prop})
MERGE (c)-[r:KEY_PROPERTY]->(p)
SET r += row.props
"""
LINK_DISTINGUISHED_BY = """
UNWIND $rows AS row
MATCH (c:Class {code: row.class_code}), (p:Property {key: row.prop})
MERGE (c)-[:DISTINGUISHED_BY]->(p)
"""
LINK_IN_SCHEME = """
UNWIND $rows AS row
MATCH (c:Concept {code: row.code}), (s:Scheme {code: row.scheme})
MERGE (c)-[:IN_SCHEME]->(s)
"""
LINK_BROADER = """
UNWIND $rows AS row
MATCH (c:Concept {code: row.code}), (b:Concept {code: row.broader})
MERGE (c)-[:BROADER]->(b)
"""
LINK_DENOTES_CLASS = """
UNWIND $rows AS row
MATCH (t:Term {norm: row.norm}), (x:Class {code: row.code})
MERGE (t)-[:DENOTES]->(x)
"""
LINK_DENOTES_CONCEPT = """
UNWIND $rows AS row
MATCH (t:Term {norm: row.norm}), (x:Concept {code: row.code})
MERGE (t)-[:DENOTES]->(x)
"""
LINK_DENOTES_PROPERTY = """
UNWIND $rows AS row
MATCH (t:Term {norm: row.norm}), (x:Property {key: row.code})
MERGE (t)-[:DENOTES]->(x)
"""
LINK_APPLIES_TO = """
UNWIND $rows AS row
MATCH (r:Rule {id: row.id}), (c:Class {code: row.class_code})
MERGE (r)-[:APPLIES_TO]->(c)
"""
# 두 분류를 잇는 규칙(mates_with)의 반대쪽 분류. 짝 규칙은 (:Class)<-[:APPLIES_TO]-(:Rule)-[:WITH_CLASS]->(:Class)로 읽는다
LINK_WITH_CLASS = """
UNWIND $rows AS row
MATCH (r:Rule {id: row.id}), (c:Class {code: row.class_code})
MERGE (r)-[:WITH_CLASS]->(c)
"""

# 관계의 쌍: (:Relation)-[:FROM {pair, match, prefer}]->(from)와 (:Relation)-[:TO {pair}]->(:Class). 쌍 번호(pair)가 같은 쌍의
# FROM·TO를 이어 준다. 저장형 관계의 from은 :Entity(협력사), 계산형은 :Class다. 관계 유형 FROM·TO는 Cypher 예약어가 아니다
LINK_RELATION_FROM_CLASS = """
UNWIND $rows AS row
MATCH (r:Relation {code: row.code}), (c:Class {code: row.target})
MERGE (r)-[f:FROM {pair: row.pair}]->(c)
SET f.match = row.match, f.prefer = row.prefer
"""
LINK_RELATION_FROM_ENTITY = """
UNWIND $rows AS row
MATCH (r:Relation {code: row.code}), (e:Entity {code: row.target})
MERGE (r)-[f:FROM {pair: row.pair}]->(e)
SET f.match = row.match, f.prefer = row.prefer
"""
LINK_RELATION_TO = """
UNWIND $rows AS row
MATCH (r:Relation {code: row.code}), (c:Class {code: row.target})
MERGE (r)-[:TO {pair: row.pair}]->(c)
"""
# 저장형 관계가 가진 속성. props = 그 관계에서의 필수 여부와 값의 범위(required, min, min_exclusive, max)
LINK_HAS_ATTRIBUTE = """
UNWIND $rows AS row
MATCH (r:Relation {code: row.code}), (p:Property {key: row.prop})
MERGE (r)-[a:HAS_ATTRIBUTE]->(p)
SET a += row.props
"""

# ---- 버전 기록
RETIRE_CURRENT_VERSION = "MATCH (v:OntologyVersion {current: true}) SET v.current = false"
RECORD_VERSION = """
MERGE (v:OntologyVersion {version: $version})
SET v.hash = $hash, v.snapshot = $snapshot, v.git_commit = $git_commit, v.git_dirty = $git_dirty,
    v.compiler_version = $compiler_version, v.applied_at = datetime(), v.applied_by = $applied_by, v.current = true
"""

# ---- OntologySource(Neo4jOntologySource)
CURRENT_VERSION_ONLY = "MATCH (v:OntologyVersion {current: true}) RETURN v.version AS version"
VERSION_SNAPSHOT = "MATCH (v:OntologyVersion {version: $version}) RETURN v.snapshot AS snapshot"

# ---- 버전 열람(CR-007 V3·V4·V5, OntologyCatalog). 메타데이터만. 스냅샷 속성을 참조하지 않는다. 쓰기 키워드가 없다(정적 테스트)
# 정렬은 semver(split·toInteger)이고, 동률·비semver(키 null, 내림차순에서 앞쪽)는 끝의 v.version으로 결정적이다
# 한 문장이라 total과 rows가 같은 시점이다(read committed에서 두 문장은 어긋날 수 있다). 범위 밖 조각은 빈 목록이다
VERSION_LIST = """
MATCH (v:OntologyVersion)
WITH v, [part IN split(v.version, '.') | toInteger(part)] AS key
ORDER BY key[0] DESC, key[1] DESC, key[2] DESC, v.version DESC
WITH collect({version: v.version, hash: v.hash, current: coalesce(v.current, false), applied_at: v.applied_at,
              applied_by: v.applied_by, git_commit: v.git_commit, git_dirty: v.git_dirty,
              compiler_version: v.compiler_version}) AS rows
RETURN size(rows) AS total, rows[$offset..$end] AS rows
"""
VERSION_META = """
MATCH (v:OntologyVersion {version: $version})
RETURN v.version AS version, v.hash AS hash, coalesce(v.current, false) AS current, v.applied_at AS applied_at,
       v.applied_by AS applied_by, v.git_commit AS git_commit, v.git_dirty AS git_dirty,
       v.compiler_version AS compiler_version
"""
VERSION_PREVIOUS = """
MATCH (v:OntologyVersion)
WITH v, [part IN split(v.version, '.') | toInteger(part)] AS key
WHERE key[0] < $major OR (key[0] = $major AND (key[1] < $minor OR (key[1] = $minor AND key[2] < $patch)))
RETURN v.version AS version
ORDER BY key[0] DESC, key[1] DESC, key[2] DESC, v.version DESC
LIMIT 1
"""

# ---- sync·등록 잠금(CR-003 E8). 현재 :OntologyVersion에 쓰기 잠금만 잡는다(속성은 같은 문장에서 쓰고 지워 남지 않고,
# 잠금은 트랜잭션 끝까지 간다. LOCK_PART_SEQUENCE와 같은 기법). RETURN이 없다: 잠금을 기다린 뒤에도 MATCH가 잡은 행은
# 옛 노드일 수 있으므로, 잠근 뒤 CURRENT_VERSION_ONLY(또는 CURRENT_VERSION)를 별도 문장으로 다시 읽어 판정한다.
# 잠금 순서: register는 이 잠금 → :DedupeLock(신규 경로), sync는 이 잠금만. 순서가 고정이라 교착이 없다
LOCK_CURRENT_VERSION = """
MATCH (v:OntologyVersion {current: true})
SET v._lock = true
REMOVE v._lock
"""

# ---- 코드 이력(CR-003 E18·E19). 모든 버전의 스냅샷(되살린 코드 경고, OntologyHistory)
# 순서에 기대지 않는다. 최신은 current:true로 찾는다(version 문자열 순은 "0.10.0" < "0.9.0"이라 버전 순이 아니다)
ALL_VERSION_SNAPSHOTS = "MATCH (v:OntologyVersion) RETURN v.version AS version, v.snapshot AS snapshot"
