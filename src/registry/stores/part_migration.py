"""품목 출처 이전(CR-002 D11·5절, registry migrate parts). 기존 데이터가 있는 일반 DB용이다.

운영 순서(하나로 고정, ops_commands.MIGRATE_ORDER): migrate reservations → migrate parts → migrate review-payloads →
reconcile. 이전들의 쓰기는 서로 의존하지 않지만, 운영자가 따를 순서가 둘이면 헷갈리므로 한 줄로 고정한다.

예전 모양: :Part에 record_origin이 없고, 시드 품목은 created_by_review='seed', 시드 협력사 품번은 REFERS_TO.review_id='seed'.
새 모양: :Part.record_origin(origin.ORIGINS). seed면 created_by_review가 없고, review면 created_by_review(ULID)를 그대로 둔다.
source=seed인 REFERS_TO에는 review_id가 없다(불변식 P1·P2·P3).

기본은 dry run이고 아무것도 쓰지 않는다. apply면 한 쓰기 트랜잭션 안에서 다시 읽고 분류한 뒤 쓴다(계획과 적용 사이의 변화를 피한다).
1. record_origin이 없는 :Part를 읽어 created_by_review로 분류한다. 분류는 Cypher가 아니라 Python이 한다(D4)
   - 'seed'(LEGACY_SEED_REVIEW_ID) → seed: record_origin=seed, created_by_review를 지운다
   - ULID로 해석된다 → review: record_origin=review, created_by_review는 그대로
   - 그 밖(null, rv-0001 같은 표시 번호, 테스트용 키) → unknown: 쓰지 않고 보고만 한다(reconcile 검사 6이 계속 보고한다)
2. 출처가 이미 seed인데 created_by_review='seed'가 남은 :Part(CR-002 U2~U4 코드로 seed load한 DB)는 created_by_review를 지운다
3. REFERS_TO.review_id='seed'인 관계: source=seed면 review_id를 지우고, 아니면 불일치로 보고만 한다
다시 돌리면 대상이 없어 바뀌는 것이 없다(unknown만 남는다). 이미 덮어쓴 REFERS_TO.source는 되살리지 않는다(5절).
:Part에는 migrated_at을 쓰지 않는다. :Part의 메타 필드는 compile.RESERVED_KEYS로 속성값과 가르는데 migrated_at은 그 목록에 없어
속성값처럼 응답·목록 검색·평가 DB 지문·ontology sync의 속성 사용 집계에 새어 나간다(승인된 #neo4j :Part 모양에도 없다).
표지값 'seed'는 이 모듈의 LEGACY_SEED_REVIEW_ID에만 남긴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from ulid import ULID

from registry.origin import ORIGIN_REVIEW, ORIGIN_SEED
from registry.stores.neo4j_client import Neo4jClient
from registry.stores.seed import SEED_SOURCE

LEGACY_SEED_REVIEW_ID = "seed"  # CR-002 이전 시드의 created_by_review·REFERS_TO.review_id 표지값. 옛 데이터를 읽는 데만 쓴다

PartClass = Literal["seed", "review", "unknown"]

# 1 대상: 출처가 없는 :Part(이전 전)
PARTS_WITHOUT_ORIGIN = """
MATCH (p:Part) WHERE p.record_origin IS NULL
RETURN p.part_no AS part_no, p.created_by_review AS created_by_review
ORDER BY part_no
"""

# 1 seed 적용: 읽은 뒤 바뀌지 않았을 때만(출처 없음, 표지값 그대로) 쓴다
SET_SEED_ORIGIN = """
UNWIND $part_nos AS no
MATCH (p:Part {part_no: no})
WHERE p.record_origin IS NULL AND p.created_by_review = $legacy_seed
SET p.record_origin = $seed_origin
REMOVE p.created_by_review
RETURN p.part_no AS part_no
ORDER BY part_no
"""

# 1 review 적용: created_by_review(ULID)는 그대로 두고 출처만 채운다
SET_REVIEW_ORIGIN = """
UNWIND $rows AS row
MATCH (p:Part {part_no: row.part_no})
WHERE p.record_origin IS NULL AND p.created_by_review = row.created_by_review
SET p.record_origin = $review_origin
RETURN p.part_no AS part_no
ORDER BY part_no
"""

# 2 대상·적용: 출처는 seed인데 옛 표지값이 남은 :Part(U2~U4 코드의 seed load). 표지값일 때만 지운다
SEED_PARTS_WITH_LEGACY_CREATOR = """
MATCH (p:Part) WHERE p.record_origin = $seed_origin AND p.created_by_review = $legacy_seed
RETURN p.part_no AS part_no
ORDER BY part_no
"""

CLEAR_SEED_PART_CREATOR = """
UNWIND $part_nos AS no
MATCH (p:Part {part_no: no})
WHERE p.record_origin = $seed_origin AND p.created_by_review = $legacy_seed
REMOVE p.created_by_review
RETURN p.part_no AS part_no
ORDER BY part_no
"""

# 3 대상: review_id가 표지값인 협력사 품번 연결
LEGACY_SEED_LINKS = """
MATCH (sp:SupplierPart)-[r:REFERS_TO]->(p:Part)
WHERE r.review_id = $legacy_seed
RETURN sp.key AS key, p.part_no AS part_no, r.source AS source
ORDER BY part_no, key
"""

# 3 적용: source=seed인 연결의 review_id를 지운다
CLEAR_SEED_LINK_REVIEW_ID = """
UNWIND $links AS link
MATCH (:SupplierPart {key: link.key})-[r:REFERS_TO]->(:Part {part_no: link.part_no})
WHERE r.review_id = $legacy_seed AND r.source = $seed_source
REMOVE r.review_id
RETURN link.part_no AS part_no, link.key AS key
ORDER BY part_no, key
"""


def is_ulid(value: object) -> bool:
    """python-ulid가 해석하는 26자 ULID인가(대소문자 무관)."""
    if not isinstance(value, str):
        return False
    try:
        ULID.from_str(value)
    except ValueError:
        return False
    return True


def classify_part(created_by_review: object) -> PartClass:
    """출처가 없는 :Part 하나를 created_by_review로 분류한다(5절 1). 추정해 채우지 않는다: 모르는 값은 unknown."""
    if created_by_review == LEGACY_SEED_REVIEW_ID:
        return "seed"
    return "review" if is_ulid(created_by_review) else "unknown"


@dataclass(frozen=True)
class PartPlan:
    seed: list[str] = field(default_factory=list)  # record_origin=seed로 바꿀 품번
    review: list[dict[str, str]] = field(default_factory=list)  # record_origin=review로 바꿀 [{part_no, created_by_review}]
    unknown: list[dict[str, Any]] = field(default_factory=list)  # 쓰지 않음 [{part_no, created_by_review}]


def plan_parts(rows: list[dict[str, Any]]) -> PartPlan:
    """PARTS_WITHOUT_ORIGIN 행을 나눈다(순수 함수)."""
    plan = PartPlan()
    for row in rows:
        kind = classify_part(row["created_by_review"])
        if kind == "seed":
            plan.seed.append(row["part_no"])
        elif kind == "review":
            plan.review.append({"part_no": row["part_no"], "created_by_review": row["created_by_review"]})
        else:
            plan.unknown.append({"part_no": row["part_no"], "created_by_review": row["created_by_review"]})
    return plan


def split_links(rows: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """LEGACY_SEED_LINKS 행을 (정리할 연결, 불일치)로 나눈다(순수 함수). source=seed만 정리하고 나머지는 보고만 한다."""
    clear = [{"key": r["key"], "part_no": r["part_no"]} for r in rows if r["source"] == SEED_SOURCE]
    mismatch = [dict(r) for r in rows if r["source"] != SEED_SOURCE]
    return clear, mismatch


@dataclass(frozen=True)
class PartMigration:
    applied: bool
    seed: list[str] = field(default_factory=list)  # record_origin=seed로 바꿀(바꾼) 품번
    review: list[str] = field(default_factory=list)  # record_origin=review로 바꿀(바꾼) 품번
    seed_creator_cleared: list[str] = field(default_factory=list)  # 출처가 seed인데 남은 표지값을 지울(지운) 품번
    unknown: list[dict[str, Any]] = field(default_factory=list)  # 분류하지 못해 쓰지 않은 [{part_no, created_by_review}]
    links_cleared: list[dict[str, str]] = field(default_factory=list)  # review_id를 지울(지운) 시드 연결 [{key, part_no}]
    link_mismatch: list[dict[str, Any]] = field(default_factory=list)  # review_id='seed'인데 source가 seed가 아님(보고만)

    @property
    def changes(self) -> int:
        """바뀌는(바뀐) 수. 다시 돌리면 0이다(unknown·불일치는 쓰지 않으므로 세지 않는다)."""
        return len(self.seed) + len(self.review) + len(self.seed_creator_cleared) + len(self.links_cleared)

    def lines(self) -> list[str]:
        head = "적용" if self.applied else "dry run(쓰지 않음)"
        out = [f"{head}: 출처를 seed로 채울 품목 {len(self.seed)}건, review로 채울 품목 {len(self.review)}건, "
               f"created_by_review 표지값을 지울 시드 품목 {len(self.seed_creator_cleared)}건, "
               f"review_id를 지울 시드 협력사 품번 연결 {len(self.links_cleared)}건, "
               f"분류하지 못한 품목 {len(self.unknown)}건, 협력사 품번 연결 불일치 {len(self.link_mismatch)}건"]
        out += [f"  record_origin=seed {part_no}" for part_no in self.seed]
        out += [f"  record_origin=review {part_no}" for part_no in self.review]
        out += [f"  created_by_review 제거(record_origin=seed) {part_no}" for part_no in self.seed_creator_cleared]
        out += [f"  REFERS_TO review_id 제거 {link['part_no']} ← {link['key']}" for link in self.links_cleared]
        out += [f"  ? 분류하지 못함(쓰지 않음, 사람이 판단) {row['part_no']} created_by_review={row['created_by_review']!r}"
                for row in self.unknown]
        out += [f"  ? 연결 불일치(쓰지 않음) {row['part_no']} ← {row['key']} source={row['source']!r}"
                for row in self.link_mismatch]
        return out


@dataclass(frozen=True)
class _Read:
    plan: PartPlan
    seed_creator: list[str]  # 출처가 seed인데 표지값이 남은 품번
    clear: list[dict[str, str]]
    mismatch: list[dict[str, Any]]


def _read(tx: Any) -> _Read:
    plan = plan_parts([r.data() for r in tx.run(PARTS_WITHOUT_ORIGIN)])
    seed_creator = [str(r["part_no"]) for r in tx.run(SEED_PARTS_WITH_LEGACY_CREATOR, seed_origin=ORIGIN_SEED,
                                                      legacy_seed=LEGACY_SEED_REVIEW_ID)]
    clear, mismatch = split_links([r.data() for r in tx.run(LEGACY_SEED_LINKS, legacy_seed=LEGACY_SEED_REVIEW_ID)])
    return _Read(plan, seed_creator, clear, mismatch)


def _apply(tx: Any) -> PartMigration:
    """같은 트랜잭션에서 다시 읽고 분류한 뒤 쓴다. 실제로 바꾼 것을 돌려준다."""
    read = _read(tx)
    plan, clear, mismatch = read.plan, read.clear, read.mismatch
    creator = [str(r["part_no"]) for r in tx.run(CLEAR_SEED_PART_CREATOR, part_nos=read.seed_creator,
                                                 seed_origin=ORIGIN_SEED, legacy_seed=LEGACY_SEED_REVIEW_ID)]
    seed = [str(r["part_no"]) for r in tx.run(SET_SEED_ORIGIN, part_nos=plan.seed, legacy_seed=LEGACY_SEED_REVIEW_ID,
                                              seed_origin=ORIGIN_SEED)]
    review = [str(r["part_no"]) for r in tx.run(SET_REVIEW_ORIGIN, rows=plan.review, review_origin=ORIGIN_REVIEW)]
    cleared = [{"key": str(r["key"]), "part_no": str(r["part_no"])}
               for r in tx.run(CLEAR_SEED_LINK_REVIEW_ID, links=clear, legacy_seed=LEGACY_SEED_REVIEW_ID,
                               seed_source=SEED_SOURCE)]
    return PartMigration(applied=True, seed=seed, review=review, seed_creator_cleared=creator, unknown=plan.unknown,
                         links_cleared=cleared, link_mismatch=mismatch)


def migrate_parts(client: Neo4jClient, *, apply: bool) -> PartMigration:
    """기본은 dry run(읽기만). apply면 한 쓰기 트랜잭션에서 이전한다. 멱등하다."""
    if apply:
        return client.write(_apply)
    read = client.read(_read)
    return PartMigration(applied=False, seed=read.plan.seed, review=[r["part_no"] for r in read.plan.review],
                         seed_creator_cleared=read.seed_creator, unknown=read.plan.unknown, links_cleared=read.clear,
                         link_mismatch=read.mismatch)
