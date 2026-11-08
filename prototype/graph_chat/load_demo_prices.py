"""demo_prices.yaml의 가상 가격 이력을 일회용 Neo4j에 넣는다(멱등)."""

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

UPSERT = """
UNWIND $rows AS row
MATCH (p:Part {part_no: row.part_no}), (s:Supplier {code: row.supplier})
MERGE (sp:SupplierPart {key: row.key})
ON CREATE SET sp.supplier_part_no = row.supplier_part_no, sp.demo = true
MERGE (sp)-[:OF_SUPPLIER]->(s)
WITH row, p, sp
OPTIONAL MATCH (sp)-[:REFERS_TO]->(other:Part) WHERE other <> p
WITH row, p, sp, collect(other.part_no) AS taken
FOREACH (_ IN CASE WHEN size(taken) = 0 THEN [1] ELSE [] END |
  MERGE (sp)-[r:REFERS_TO]->(p)
  ON CREATE SET r.source = $origin, r.demo = true
  MERGE (q:PriceObservation {id: row.id})
  SET q.observed_on = date(row.observed_on), q.unit_price = row.unit_price, q.currency = row.currency,
      q.min_order_qty = row.min_order_qty, q.lead_time_days = row.lead_time_days,
      q.record_origin = $origin, q.demo = true
  MERGE (sp)-[h:HAS_PRICE]->(q)
  SET h.demo = true)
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
        written = session.execute_write(
            lambda tx: tx.run(UPSERT, rows=price_rows, origin=DEMO_ORIGIN).single()["written"])
        if written != len(price_rows):
            raise RuntimeError(f"가상 가격 {len(price_rows)}건 중 {written}건만 연결됨. 부품·협력사·협력사 품번 충돌을 확인한다")
        count = session.run(COUNT, origin=DEMO_ORIGIN).single()["n"]
    log.info("가상 가격: 협력사 품번 %d개, 관측 %d건(그래프의 %s 가격 %d건)",
             len(data["supplier_parts"]), len(price_rows), DEMO_ORIGIN, count)


if __name__ == "__main__":
    main()
