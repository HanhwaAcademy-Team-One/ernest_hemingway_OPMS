"""demo_prices.yaml의 가상 가격 이력을 일회용 Neo4j에 넣는다(멱등).

가상 가격은 챗봇 전용 라벨에만 둔다. 사이트가 읽는 (:SupplierPart)-[:REFERS_TO]->(:Part)에는 쓰지 않는다.
    (:DemoSupplierOffer {key, supplier_part_no})-[:OFFERS]->(:Part)
    (:DemoSupplierOffer)-[:FROM_SUPPLIER]->(:Supplier)
    (:DemoSupplierOffer)-[:HAS_PRICE]->(:PriceObservation)
11/08판은 :SupplierPart에 가격을 붙이고 REFERS_TO.source에 사이트 어휘(input·document·seed)에 없는 값을 넣어
가격이 붙은 부품의 사이트 상세(GET /parts/{part_no})가 500을 냈다. 적재할 때 그 옛 모양을 먼저 정리한다(CLEANUP_OLD).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from neo4j import GraphDatabase

from load_demo_relations import DEMO_ORIGIN, refuse_team_databases
from registry.config import get_settings
from registry.stores.seed import supplier_part_key

log = logging.getLogger("load_demo_prices")
DATA = Path(__file__).with_name("demo_prices.yaml")

# 11/08판이 남긴 것만 지운다: 가상 가격 관측으로 가는 HAS_PRICE(실제 시드 협력사 품번에 붙은 것 포함),
# 그리고 이 스크립트가 만든(demo=true) 협력사 품번 중 연결이 모두 가상인 것. 실제 협력사 품번 노드와 그 연결은 남긴다
CLEANUP_OLD = """
OPTIONAL MATCH (:SupplierPart)-[h:HAS_PRICE]->(:PriceObservation {record_origin: $origin})
DELETE h
WITH count(h) AS prices
OPTIONAL MATCH (sp:SupplierPart {demo: true})
WHERE all(r IN [(sp)-[x:REFERS_TO]->() | x] WHERE r.demo = true)
  AND NOT EXISTS { MATCH (sp)-[y]-() WHERE NOT type(y) IN ['REFERS_TO', 'OF_SUPPLIER'] }
DETACH DELETE sp
RETURN prices, count(sp) AS supplier_parts
"""

UPSERT = """
UNWIND $rows AS row
MATCH (p:Part {part_no: row.part_no}), (s:Supplier {code: row.supplier})
MERGE (o:DemoSupplierOffer {key: row.key})
ON CREATE SET o.supplier_part_no = row.supplier_part_no, o.demo = true
MERGE (o)-[:FROM_SUPPLIER]->(s)
WITH row, p, o
OPTIONAL MATCH (o)-[:OFFERS]->(other:Part) WHERE other <> p
WITH row, p, o, collect(other.part_no) AS taken
FOREACH (_ IN CASE WHEN size(taken) = 0 THEN [1] ELSE [] END |
  MERGE (o)-[:OFFERS]->(p)
  MERGE (q:PriceObservation {id: row.id})
  SET q.observed_on = date(row.observed_on), q.unit_price = row.unit_price, q.currency = row.currency,
      q.min_order_qty = row.min_order_qty, q.lead_time_days = row.lead_time_days,
      q.record_origin = $origin, q.demo = true
  MERGE (o)-[:HAS_PRICE]->(q))
RETURN count(CASE WHEN size(taken) = 0 THEN 1 END) AS written
"""

COUNT = "MATCH (q:PriceObservation {record_origin: $origin}) RETURN count(q) AS n"


def rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    currency = data["currency"]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in data["supplier_parts"]:
        key = supplier_part_key(item["supplier"], item["supplier_part_no"])
        if key is None:
            raise ValueError(f"협력사 품번 비교 키가 비었다: {item}")
        for observation in item["observations"]:
            observation_id = f"{key}|{observation['observed_on']}"
            if observation_id in seen:
                raise ValueError(f"중복 가격 관측: {observation_id}")
            seen.add(observation_id)
            out.append({**item, **observation, "key": key, "id": observation_id, "currency": currency})
    return out


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    refuse_team_databases(settings)
    data: dict[str, Any] = yaml.safe_load(DATA.read_text(encoding="utf-8"))
    price_rows = rows(data)
    driver = GraphDatabase.driver(settings.NEO4J_URI, auth=(settings.NEO4J_USER, settings.NEO4J_PASSWORD.get_secret_value()))
    with driver, driver.session() as session:
        old = session.execute_write(lambda tx: tx.run(CLEANUP_OLD, origin=DEMO_ORIGIN).single().data())
        if old["prices"] or old["supplier_parts"]:
            log.info("11/08판 정리: 협력사 품번의 가상 가격 연결 %d개, 가상 협력사 품번 %d개", old["prices"], old["supplier_parts"])
        written = session.execute_write(
            lambda tx: tx.run(UPSERT, rows=price_rows, origin=DEMO_ORIGIN).single()["written"])
        if written != len(price_rows):
            raise RuntimeError(f"가상 가격 {len(price_rows)}건 중 {written}건만 연결됨. 부품·협력사·가상 협력사 품번 충돌을 확인한다")
        count = session.run(COUNT, origin=DEMO_ORIGIN).single()["n"]
    log.info("가상 가격: 협력사 품번 %d개, 관측 %d건(그래프의 %s 가격 %d건)",
             len(data["supplier_parts"]), len(price_rows), DEMO_ORIGIN, count)


if __name__ == "__main__":
    main()
