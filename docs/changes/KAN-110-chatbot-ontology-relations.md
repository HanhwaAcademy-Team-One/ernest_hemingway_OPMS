# KAN-110 챗봇: 온톨로지 관계 정의를 늘릴 때 해야 할 일 (KAN-118, K18)

사용자 요구 11/10: "챗봇으로 온톨로지를 참조해 관계를 추적한 답을 얻고 싶다. 지금은 관계 정의가 적지만 늘려 갈 것이다."
이 문서는 관계가 늘어날 때 무엇을 누가 바꾸는지를 한 장에 정리한다. 스킬 설명은 `docs/PRD-chatbot.md` 5절 `ontology_relations` 행이다.

## 1. 지금 챗봇이 읽는 관계 (9종)

챗봇은 읽기 통로 `ontology_schema(version)`가 돌려주는 스키마 뷰(`OntologySchemaView`)만 본다. 뷰에서 실제로 읽을 수 있는 관계만 그래프(`chat/skills/ontology_graph.py`)의 간선이 된다.

| 코드 | 정방향 라벨 (A → B) | 역방향 라벨 (B → A) | 읽는 곳(스키마 뷰 필드) |
|---|---|---|---|
| `subclass_of` | 상위 클래스 | 하위 클래스 | `SchemaClassView.parent` |
| `broader` | 상위 개념 | 하위 개념 | `SchemaConceptView.broader` |
| `in_scheme` | 개념 체계 | 소속 개념 | `SchemaConceptView.scheme` |
| `uses_scheme` | 값 범위 체계 | 값 범위로 쓰는 속성 | `SchemaPropertyView.scheme` |
| `has_property` | 선언한 속성 | 선언한 클래스 | `SchemaClassView.declared_json`(직접 선언한 것만. 물려받은 속성은 상위 클래스를 따라가면 닿는다) |
| `key_property` | 핵심 속성 | 핵심 속성으로 쓰는 클래스 | `SchemaClassView.key_properties`(상위와 같은 값을 물려받은 것은 뺀다) |
| `distinguished_by` | 구분 속성 | 구분 속성으로 쓰는 클래스 | `SchemaClassView.own_distinguishing` |
| `applies_to` | 적용 클래스 | 적용 규칙 | `SchemaRuleView.applies_to` |
| `rule_property` | 검사하는 속성 | 검사하는 규칙 | `SchemaRuleView.spec_json`의 `prop` 필드(스키마에 있는 속성 코드만) |

노드는 클래스·속성·개념·개념 체계·규칙 5종이다.

못 읽는 것:

- `DENOTES`·`INSTANCE_OF`·`HAS_VALUE`(용어 표기·부품 인스턴스 쪽 관계)는 스키마 뷰에 없다. 부품 인스턴스는 관계 간선이 아니라 **인스턴스 연결**(끝 항목이 개념이면 그 값을 쓰는 등록 부품 수·예시 품번, 클래스면 등록 부품 수)로만 덧붙인다.
- 규칙 본문이 개념 코드를 참조하는 관계(규칙 → 개념)는 뷰가 해석해서 주지 않아 읽지 않는다.
- 부품 사이의 도메인 관계(짝 `matesWith`)는 온톨로지에 정의가 있지만(`relations.yaml`, KAN-126), 이 챗봇의 관계 그래프는 위 9종만 읽고 스키마 뷰에 관계 필드가 없어 읽지 못한다(5절). 챗봇이 추측하지 않는다.

## 2. 관계가 늘면: 먼저 승인이 필요한 변경 (챗봇 밖)

관계 정의를 온톨로지에 넣는 일은 CLAUDE.md의 "멈추고 물어볼 것"에 걸린다. 사용자 승인 뒤 온톨로지 관리자·구현자가 한다. 챗봇은 이 변경들이 끝나 스키마 뷰에 새 필드가 실린 다음에야 읽을 수 있다.

1. `ontology/`에 관계 정의 파일 추가(내용 변경).
2. 컴파일러: `spec.py`·`loader.py`·`compile.py`·`compiled.py`, `COMPILER_VERSION`, 비교·해시 규칙(새 관계가 버전 비교·diff에 반영돼야 한다).
3. Neo4j 그래프 모델(PRD `#neo4j`)과 `registry ontology sync`.
4. `contracts.py`의 스키마 뷰 필드, `api/ontology_views.schema_view`, 계약 생성(`registry contracts export`, `pnpm --dir web gen:types`)·예시, 웹 스키마 화면.
5. 비교 화면 `OntologyDiffSection`.
6. gold·eval 기대값 확인(기대값을 바꿔 통과시키지 않는다. 틀렸다고 판단되면 근거와 함께 보고).

## 3. 승인된 뒤 챗봇 쪽 작업 (2곳)

`src/registry/chat/skills/ontology_graph.py`에서:

1. `EdgeExtractor` 1개를 쓴다. 스키마 뷰를 받아 `Edge(출발 노드, 관계 코드, 도착 노드, 값)`을 내는 함수이고 `EDGE_EXTRACTORS` 튜플에 더한다. 뷰에 없는 필드는 읽지 않는다(추측 금지).
2. `RELATION_TYPE_LIST`에 `RelationType` 1줄을 더한다(코드, 정방향·역방향 라벨, 동의어).

그러면 아래가 자동으로 따라온다. 코드·프롬프트·데모 계획표·평가 문항을 따로 고치지 않아도 된다.

- 이웃 모드의 관계 종류별 묶음, 경로 모드의 관계 이름이 붙은 사슬
- `relations` 거르기(코드·한국어 이름·동의어)와 `direction`
- 계획 LLM이 보는 `args_schema`의 가능한 관계 설명(`RELATION_HELP`가 목록에서 만든다)

시험이 가짜 추출기로 이 약속을 고정한다: `tests/unit/test_chat_ontology_graph.py::test_a_new_extractor_and_one_catalog_line_make_the_relation_work_everywhere`, `tests/unit/test_chat_skills_ontology_relations.py::test_new_relation_definition_flows_into_filter_neighbors_and_paths`.

## 4. 끝낸 뒤 확인

- 시험: `uv run pytest -q tests/unit/test_chat_*.py`
- 카탈로그 길이 시험(`test_plan_prompt_with_the_real_catalog_stays_within_a_reasonable_size`): 관계 종류가 늘면 `args_schema` 설명이 길어진다. 상한을 올리기 전에 설명을 줄인다.
- 먼 경로가 필요해지면 `chat_settings.yaml`의 `skills.relation_max_depth`(지금 5)를 평가로 확인하고 올린다. `relation_max_nodes`(500)는 탐색이 훑는 항목 수의 안전장치다.
- 평가 문항(`data/chat/eval/site.yaml`의 `onto-rel-*`)에 새 관계를 쓰는 문항을 더할 때는 데모 실제 실행값만 기대값으로 쓴다.

## 5. 온톨로지 0.22.0 기준 관계 정의 현황과 챗봇이 읽는 범위 (D45, 11/12)

1절의 9종은 **스키마 뷰에서 읽을 수 있는 구조 관계**다. 온톨로지에는 부품 사이의 관계 정의가 따로 있고, 이 둘은 다른 것이다.

| 정의 | 위치 | 내용(0.22.0) | 챗봇이 읽는가 |
|---|---|---|---|
| 체결 짝 관계 `matesWith` | `ontology/relations.yaml` | 볼트-너트(`threadSize`·`pitch`·`threadDirection`), 볼트-와셔(`threadSize`), 너트-와셔(`threadSize`), **케이블-커넥터(`pinCount`, 0.22.0)**. 하위 클래스가 상속하므로 소켓·버튼·접시 머리 볼트는 볼트 쌍을 그대로 얻는다 | **읽지 못한다.** 계약의 스키마 뷰(`OntologySchemaView`)에 관계 필드가 없고 관계 그래프는 1절 9종만 만든다. 컴파일러의 `related_classes`·`relation_match`가 판정을 제공하지만 API·챗봇이 부르는 곳은 소스에서 찾지 못했다 |
| 짝 규칙 `mates_with` | `ontology/rules.yaml` | `bolt_nut`·`bolt_washer`·`nut_washer`. **케이블-커넥터는 없다**: 필수 일치(`blocking`)가 문자열·개념형만 받아 숫자형 `pinCount`를 쓸 수 없다 | 읽는다. `part_mates` 스킬이 스키마 뷰의 규칙(`mates_with`)으로 짝을 찾는다 |
| 구조·적합성 규칙 | `ontology/rules.yaml` | `composed_of`(로봇 팔 ← 관절 모듈), `process_flow`(제조 단계 순서), `fit_check`(볼트 길이 vs 홈 깊이, 문맥값) | 규칙은 스키마 뷰에 실려 `applies_to`·`rule_property` 간선으로 읽는다. 규칙 본문 안의 참조는 1절대로 읽지 않는다 |

그래서 **챗봇에게 케이블과 짝이 되는 커넥터를 물어도 지금은 답하지 못한다.** 읽게 하려면 2절의 승인 변경(스키마 뷰에 관계 필드를 싣는 계약·화면 변경)을 한 뒤 3절의 두 곳(`EdgeExtractor`, `RELATION_TYPE_LIST`)을 더하면 된다. 접시머리볼트와 와셔의 짝 제외는 관계 구조 자체의 한계라 별도 설계가 있다(`CR-NEXT-relation-exclusions.md`).
