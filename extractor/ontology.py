"""온톨로지 클래스 후보 및 속성 정의 조회 (설계안 8·10절).

초기에는 임시 JSON(data/demo_ontology.json)을 사용한다.
GraphDB 연동 시 같은 두 메서드를 구현한 소스로 교체하면 02·03 노드는 수정하지 않아도 된다.

[처음 보는 사람을 위한 설명]
- 온톨로지: "모터라는 클래스가 있고, 모터에는 정격 전압·정격 출력 같은 속성이 있다"처럼
  개념과 관계를 정해 둔 지식 구조. 여기서는 02에 줄 클래스 후보와 03에 줄 속성 목록의 출처다.
- IRI: 온톨로지에서 개념을 가리키는 고유 주소. "ex:Motor"는 접두어(ex:)를 쓴 줄임 표기다.
- SPARQL: 온톨로지(그래프 DB)를 조회하는 질의 언어. SQL의 그래프 버전이라고 보면 된다.
  아래 쿼리는 아직 쓰지 않고, GraphDB를 붙일 때 참고하려고 둔 것이다.
- Protocol: "이 메서드들만 있으면 된다"는 약속(인터페이스). JsonOntology든 나중의 GraphDB 구현이든
  class_candidates()와 properties_of()만 있으면 graph.py가 그대로 쓸 수 있다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

DEFAULT_ONTOLOGY = Path(__file__).resolve().parent.parent / "data" / "demo_ontology.json"

# GraphDB 연동 시 사용할 클래스 후보 조회 쿼리 (설계안 8.3). 실제 IRI에 맞춰 변경 필요.
CLASS_CANDIDATES_SPARQL = """
PREFIX ex: <http://example.org/ontology#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?class ?label ?description WHERE {
  VALUES ?class { ex:Motor ex:Bolt ex:Cable ex:Bearing }
  ?class a owl:Class .
  OPTIONAL { ?class rdfs:label ?label . }
  OPTIONAL { ?class rdfs:comment ?description . }
}
"""


class OntologySource(Protocol):
    def class_candidates(self) -> list[dict]: ...

    def properties_of(self, class_id: str) -> list[dict]: ...


# 임시 구현: JSON 파일 하나에 클래스와 클래스별 속성 정의를 모두 둔다.
class JsonOntology:
    def __init__(self, path: str | Path = DEFAULT_ONTOLOGY):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self._classes = {c["id"]: c for c in data["classes"]}

    # 02에 넘길 후보 목록. 속성 정의는 빼고 판단에 필요한 이름·설명·동의어만 담아 토큰을 줄인다.
    def class_candidates(self) -> list[dict]:
        return [
            {
                "id": c["id"],
                "label": c["label"],
                "description": c.get("description", ""),
                "synonyms": c.get("synonyms", []),
            }
            for c in self._classes.values()
        ]

    # 03에 넘길 속성 정의. 호출한 쪽이 고쳐도 원본이 바뀌지 않게 복사본(dict(p))을 돌려준다.
    def properties_of(self, class_id: str) -> list[dict]:
        if class_id not in self._classes:
            raise KeyError(f"정의되지 않은 클래스: {class_id}")
        return [dict(p) for p in self._classes[class_id]["properties"]]
