"""demo_relations.yaml(호환 관계·보관 규칙)을 일회용 Neo4j에 넣는다(멱등). 쿼리는 파라미터 바인딩 고정 문자열이다.

팀 개발·평가 Neo4j에는 쓰지 않도록, 설정의 기본 개발 주소나 평가 주소면 멈춘다.
실행: NEO4J_URI=bolt://localhost:7689 NEO4J_PASSWORD=... uv run python prototype/graph_chat/load_demo_relations.py
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import yaml
from neo4j import GraphDatabase

from registry.config import Settings, get_settings

log = logging.getLogger("load_demo_relations")
DATA = Path(__file__).with_name("demo_relations.yaml")
DEMO_ORIGIN = "prototype_demo"

UPSERT_CLASSES = """
UNWIND $rows AS row
MATCH (parent:Class {code: row.parent})
MERGE (c:Class {code: row.code})
SET c.label_ko = row.label_ko, c.leaf = row.leaf, c.demo = true
MERGE (c)-[:SUBCLASS_OF]->(parent)
"""

LINK_PROPERTIES = """
UNWIND $rows AS row
MATCH (c:Class {code: row.class}), (p:Property {key: row.property})
MERGE (c)-[h:HAS_PROPERTY]->(p)
SET h.required = row.required
"""

UPSERT_MATES = """
UNWIND $rows AS row
MATCH (a:Class {code: row.from}), (b:Class {code: row.to})
MERGE (a)-[m:MATES_WITH]->(b)
SET m.match_on = row.match_on, m.prefer_same = row.prefer_same, m.note = row.note, m.demo = true
"""

UPSERT_PARTS = """
UNWIND $rows AS row
MATCH (c:Class {code: row.class})
MERGE (p:Part {part_no: row.part_no})
SET p += row.props, p.record_origin = $origin, p.created_at = coalesce(p.created_at, datetime()), p.updated_at = datetime()
MERGE (p)-[:INSTANCE_OF]->(c)
"""

# 개념형 속성(VALUES_FROM이 있는 속성)의 값만 :Concept에 잇는다. 어느 속성이 개념형인지는 그래프가 정한다
LINK_CONCEPT_VALUES = """
UNWIND $rows AS row
MATCH (p:Part {part_no: row.part_no})
UNWIND keys(row.props) AS key
MATCH (:Property {key: key})-[:VALUES_FROM]->(s:Scheme)<-[:IN_SCHEME]-(c:Concept {code: row.props[key]})
MERGE (p)-[h:HAS_VALUE {prop: key}]->(c)
"""

# 보관 주의 규칙. 개념에 붙여 두면 하위 개념의 부품에도 적용된다(BROADER를 따라 내려가는 것은 서버의 고정 쿼리가 한다)
UPSERT_STORAGE_RULES = """
UNWIND $rows AS row
MATCH (c:Concept {code: row.concept})
MERGE (r:StorageRule {id: row.id})
SET r.factor = row.factor, r.op = row.op, r.threshold = row.threshold, r.risk = row.risk, r.advice = row.advice, r.demo = true
MERGE (r)-[:CONCERNS]->(c)
"""

COUNT = "MATCH (p:Part {record_origin: $origin}) RETURN count(p) AS n"


def refuse_team_databases(settings: Settings) -> None:
    team_uris = {Settings.model_fields["NEO4J_URI"].default, settings.NEO4J_EVAL_URI}
    if settings.NEO4J_URI in team_uris:
        sys.exit(f"{settings.NEO4J_URI}는 팀 개발·평가 Neo4j다. 일회용 Neo4j 주소를 NEO4J_URI로 지정하라")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    refuse_team_databases(settings)
    data: dict[str, Any] = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD.get_secret_value()))
    with driver, driver.session() as session:
        session.execute_write(lambda tx: _write(tx, data))
        count = session.run(COUNT, origin=DEMO_ORIGIN).single()["n"]
    log.info("가상 호환 데이터: 클래스 %d개, 조합 규칙 %d개, 부품 %d건(그래프의 %s 부품 %d건), 보관 규칙 %d개", len(data["classes"]),
             len(data["mates_with"]), len(data["parts"]), DEMO_ORIGIN, count, len(data.get("storage_rules", [])))


def _write(tx: Any, data: dict[str, Any]) -> None:
    # consume(): 트랜잭션 함수 안에서 결과를 다 받아야 다음 문장과 커밋이 그 결과를 본다
    tx.run(UPSERT_CLASSES, rows=data["classes"]).consume()
    tx.run(LINK_PROPERTIES, rows=data["class_properties"]).consume()
    tx.run(UPSERT_MATES, rows=data["mates_with"]).consume()
    tx.run(UPSERT_PARTS, rows=data["parts"], origin=DEMO_ORIGIN).consume()
    tx.run(LINK_CONCEPT_VALUES, rows=data["parts"]).consume()
    tx.run(UPSERT_STORAGE_RULES, rows=data.get("storage_rules", [])).consume()


if __name__ == "__main__":
    main()
