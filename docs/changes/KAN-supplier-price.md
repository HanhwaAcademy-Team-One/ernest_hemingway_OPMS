# CR 협력사·단가 설계서 (초안)

> 상태: **초안. 승인 전에는 구현하지 않는다.** 파일 이름의 `KAN-supplier-price`는 임시다(KAN 번호가 정해지면 바꾼다).
> 근거: 읽기 전용 조사 5건(온톨로지, 파이프라인·State, 저장소, API·웹·챗봇, ERP). 아래 "조사 사실"의 파일:줄은 조사 시점 기준이다.
> 이 문서는 CLAUDE.md의 "멈추고 물어볼 것"(State·Issue·계약, Protocol, Neo4j 모델, settings, `ontology/`)을 모두 건드리므로 항목별 승인이 필요하다(8절).

## 1. 목적과 범위

견적서처럼 협력사와 단가가 적힌 문서에서 **(협력사, 부품) 쌍마다 단가 하나와 통화**를 읽어 Neo4j에 등록한다.
협력사·관계·속성의 **정의는 온톨로지**가 맡고(관리자 적용), 협력사 인스턴스와 단가는 **제품 데이터**다.
ERP는 **연동 준비만** 한다(이벤트 정의와 읽기 전용 내보내기). 실제 전송은 만들지 않는다.

범위 밖: 수량 구간 단가, 유효기간, 단가 이력, 환산·합산, 부가세 구분(문서의 "부가세 포함" 문장은 Evidence 메모로만 남긴다), 발주·재고(PRD 범위 밖), ERP 전송.

## 2. 이미 정해진 것(사용자 결정)과 제안의 구분

| 구분 | 내용 |
|---|---|
| 결정 | 단일 단가 + 통화. 협력사·관계·속성 정의는 온톨로지(Neo4j 반영)에, 규칙은 "협력사는 부품을 판다". |
| 결정(추천안 채택) | 협력사 인스턴스는 제품 데이터. 같은 협력사·부품에 다른 단가가 오면 덮어쓰지 않고 이슈로 사람이 확인한 뒤에만 바꾼다. 문서에서 읽은 협력사는 사람 확인. ERP는 연동 준비만. |
| 제안(승인 필요) | 3~7절의 구체 설계, 이슈 코드, 필드 이름, 단계 나눔. |
| 미결 | 9절. |

## 3. 데이터 모델

- Neo4j: `(:Supplier {code, name})-[:SUPPLIES {unitPrice, currency, source, review_id}]->(:Part)`. 같은 쌍에 관계는 하나(MERGE).
- 가격은 부품 속성이 아니다. `:Part`·`normalized`·`edits`에 넣지 않는다(gold spec_12가 "수량·단가·금액은 속성이 아니다"를 함정으로 고정하고 있다). 중복 판정에도 쓰지 않는다.
- `:SupplierPart`에는 가격을 두지 않는다(협력사 품번이 없는 견적서도 받기 위해).
- 단가는 `Decimal`이고 Neo4j에는 **정규형 문자열 하나**로 저장·비교한다(float 금지. Neo4j와 인메모리 구현의 값이 어긋나지 않게). 비교는 Cypher가 아니라 Python에서 한다(`test_query_null_safety`가 Cypher `<>` 비교를 금지한다).
- 통화는 ISO 4217 코드(개념 코드). 문서에 없으면 `null` + 이슈(원칙 4).
- 새 고유 제약은 필요 없다(관계 속성에는 Community가 제약을 지원하지 않는다).

## 4. 온톨로지(`ontology/` → compile → sync → Neo4j)

Neo4j를 직접 고치지 않는다. 원본은 YAML이고 관리자가 적용·머지·`ontology sync`한다(원칙 2).

- `relations.yaml`: 관계마다 `kind: stored | computed`(기본 computed). 저장형 `SUPPLIES`는 `pairs: [{from: Supplier, to: <리프 부품 클래스>}]`, `attributes: {unitPrice, currency}`를 가진다. 현재 스키마는 `match`가 필수인 계산형 관계(`matesWith`)만 표현한다.
- `Supplier`는 `classes.yaml`에 넣지 않는다(리프로 취급되어 분류 후보에 섞이고 lint가 핵심 속성을 강제한다). 별도 `entities` 절 또는 비부품 플래그로 두고 `leaf_classes()`·분류 후보·클래스 트리에서 제외한다.
- `properties.yaml`: `unitPrice`(decimal, 양수. 현재 `ConstraintSpec`에 `min`만 있어 `min_exclusive` 추가 또는 우회 필요), `currency`(concept, scheme `currency`). `unitPrice`에는 `canonical_unit`을 두지 않는다.
- 통화는 `vocab/concepts.csv`의 scheme `currency`(원칙 14). `units.csv`는 고정 환산계수 구조라 환율에 맞지 않는다.
- 컴파일러·뷰: `spec.py`·`compile.py`·`compiled.py`(해시 보존 패턴)·`lint.py`·`naming.py`(관계 코드 `SUPPLIES` 허용)·`diff.py`(현재 relation 절이 없다)·`proposals/check.py: source_of` 복원.
- sync: 현재 relations는 스냅샷 JSON에만 있고 그래프에 쓰지 않는다. `:Relation` 노드와 `FROM`·`TO`·`HAS_ATTRIBUTE`를 새로 쓴다(`loader`·`queries`·`ddl`). `:Part`·`:Supplier`·`:SupplierPart`와 라벨 충돌은 없다. 통화 개념 삭제 보호를 위해 `CONCEPT_USAGE`를 SUPPLIES 엣지까지 넓혀야 한다.
- 계약: `OntologySchemaView`에 relations 필드가 없어 챗봇·A-31에서 `SUPPLIES`가 안 보인다. 새 `SchemaRelationView`와 diff의 relation 절이 필요하다.
- 영향: `tests/fixtures/ontology` 동기 갱신, `test_compile`(버전 고정)·`test_ontology_diff`(속성 수 고정) 등. 온톨로지 버전은 0.15.0으로 올린다.

## 5. 파이프라인

- State(추가, 승인 필요): `doc_supplier`, `doc_quote`(LLM이 읽은 원문 값 + Evidence), `quote`(정규화 결과), `quote_overrides`(사람 수정값). `quote_overrides`는 `edits`가 속성 키만 받기 때문에 생기며 **원칙 5의 예외**다(허락 필요).
- extract: `ExtractionOutput`에 `supplier`·`unit_price`·`currency`·`quantity`·`amount`를 더한다(`supplier_part_no`와 같은 방식, `in_block` 검사, 틀리면 기존 `evidence_mismatch` 재사용). 프롬프트 `extract.md` version을 올리고 `registry prompts lock`. 통화가 문서에 없으면 null(추측 금지).
- validate(순수 함수, 새 모듈 `quote_rules.py`): `currency_unknown`(error), `price_not_positive`(error), `amount_mismatch`(warning, 수량·금액이 모두 있을 때만, 허용오차는 settings).
- dedupe: `supplier_unmatched`(문서 협력사가 마스터에 없음, warning).
- reserve·register: `price_conflict`(feedback, error). 같은 쌍에 다른 단가가 있으면 덮어쓰지 않고 롤백한다. `accept_price_change` 플래그로만 바꾼다.
- 협력사 확인: 이슈가 아니라 결정 플래그. `supplies_to_write(state)`(`supplier_part_to_write`와 같은 순수 함수). 확인 전에는 저장하지 않되 등록은 진행한다. `auto_decide`는 미확인이면 `auto_hold`.
- 등급·허용오차는 `settings.yaml`(`issue_levels`), PRD 6절 표 동시 갱신(`test_config`가 대조한다).
- lifecycle: 새 무효화 행은 필요 없다. `apply_decision`이 `quote_overrides`도 비워야 한다.
- 알려진 함정: `register.returned_issue`는 모르는 코드를 `revalidation_failed`로 바꾼다(`price_conflict` 분기 필수). `ALREADY_REGISTERED` 경로는 3~6단계를 건너뛰어 같은 문서의 다른 후보가 같은 품번에 연결될 때 단가가 빠질 수 있다.

## 6. 저장소·협력사 생성·reconcile

- 등록 쓰기 순서: 협력사 품번 연결 직후, 문서 출처 연결 직전에 `SUPPLIES`를 MERGE(같은 트랜잭션이라 재검증 실패·dry_run과 함께 롤백). `ON CREATE`로만 값을 쓰고 기존 값과 다르면 `rolled_back("price_conflict")`. 동시성은 `:DedupeLock`(`supplies:{supplier}|{part_no}`).
- Protocol/`RegisterRequest`(승인 필요): `RegisterRequest.supplies`(기본 None, 기존 호출 무영향), `create_supplier(code, name)`, `find_supply`/`list_supplies`. `InMemoryProductRepo`는 `suppliers`가 `_Master` 밖이라 롤백 대상이 아니므로 `supplies`는 `_Master` 안에 둔다.
- 협력사 생성: `registry supplier add 코드 이름`(CLI, 기존 `seed_app` 옆 typer 서브앱). 같은 코드·같은 이름은 멱등, 다른 이름은 충돌. `UNKNOWN_SUPPLIER` 검사(`check_supplier`)는 수정이 필요 없다. 주의: 같은 코드가 `suppliers.yaml`에도 있으면 seed load가 이름을 덮어쓴다(`UPSERT_SUPPLIERS`) → 9절 미결.
- reconcile: 현재 검사는 1~15이므로 새 검사는 **16**. 보고만 하고 `--apply`로 고치지 않는다.
- 운영 DB: 첫 구현은 스키마 변경 없음(단가 근거는 Neo4j 관계 속성과 기존 `review_action`·`evidence_event`).

## 7. ERP 연동 준비(전송은 만들지 않는다)

- 기존 설계(CR-001 6절, DECISIONS "ERP·MES 방향")를 따른다: 등록과 같은 Neo4j 트랜잭션에서 `(:OutboxEvent {event_key, event_id, type, ..., payload})`를 MERGE. 구현된 outbox 코드는 아직 없다.
- 키 둘: `event_key`(Neo4j 안 중복 방지, 고유 제약)와 `event_id`(`ON CREATE`로 한 번만 만드는 ULID, ERP 멱등 키, 원칙 13).
- 이벤트 후보: `supplier.created`, `supply.created`, `supply.price_changed`. 단가는 decimal 문자열, 통화는 ISO 4217, 협력사 코드·품번은 원래 표기. 대상은 `record_origin=review`뿐(시드 제외).
- 읽기: 읽기 전용 CLI `registry export …`가 `event_id` 커서(`--since`)로 JSON Lines를 낸다(추천. 새 쓰기 경로·계약 변경·의존성 없음). 웹 API는 ERP 계정(KAN-124)과 계약 변경이 해결된 뒤로 미룬다.
- `:OutboxEvent`와 `event_key` 고유 제약은 Neo4j 모델 변경이므로 `SUPPLIES`와 같은 승인에 묶는다.

## 8. API·웹·챗봇

- 계약: `DraftView`·`DocumentView`·`PartView`에 **기본값 있는 필드만** 더하면 하위 호환이라 `contract_version` "5" 유지(저장 `ReviewPayload` 모양을 바꾸면 "6", `migrate review-payloads`와 409 `PAYLOAD_OUTDATED`가 따라오므로 피한다 → 9절). `ReviewDecisionIn`·`ApproveIn`·`state.ReviewDecision`에 협력사 확인·단가 변경 플래그·`quote_edits`를 함께 더한다(동기화 테스트). 생성: `registry contracts export` → `pnpm --dir web gen:types`.
- 업로드: 협력사는 업로드 때 지정(기존)하거나 문서에서 읽는다. 묶음(A-26)은 지금 협력사가 하나뿐이라 행별 협력사는 문서에서 읽는다. 문서에서 읽은 협력사·가격은 신뢰할 수 없는 입력(원칙 16): 근거 블록 확인, 협력사는 마스터 코드와 맞을 때만, 통화는 목록에서만, 길이 상한. LangSmith 마스킹 키 추가.
- 웹: 검토 화면에 새 "협력사·단가" 패널(`PropertyTable`은 속성 전용이라 쓰지 않는다), 부품 상세에 단가 표시. 서버 문자열만 그리고 화면은 합산·환산·검증을 하지 않는다. 새 UI 라이브러리 금지. 데모(gold) 쪽은 추가만 한다.
- 챗봇: 새 읽기 전용 스킬 `supplier_prices`(본보기 `supplier_stats.py`). `ChatReadSource`에 읽기 함수 추가(Protocol 변경). 단가·통화는 facts로만 나가고 코드가 문장을 대조한다(원칙 3). 통화가 다르면 합산·환산 없이 통화별로 따로 보인다. `chat_plan.md` version과 `versions.lock` 갱신, `data/chat/eval`에 새 문항.

## 9. 미결(사용자 결정이 필요한 것)

1. **통화 목록**: 어떤 통화를 `ontology/vocab`에 둘까(예: KRW·USD·EUR·JPY·CNY). 이 목록이 곧 `ontology/` 내용 변경이다.
2. **`quote_overrides`**(원칙 5 예외)와 **`contract_version` "5" 유지**(기본값 있는 필드만 추가)를 승인할지.
3. **협력사 이름 충돌**: `supplier add`로 만든 협력사와 `suppliers.yaml`의 같은 코드에서 seed load가 이름을 덮는 것을 막을지(seed는 create-only로 바꾸는 안).
4. **단가 변경의 키**: `supply.price_changed`의 `event_key`에 넣을 변경 단위 ULID를 무엇으로 할지, 이벤트에 `rev`를 넣을지.
5. **협력사 생성 주체**: 관리자 CLI만(권장)인지, 웹 화면도 둘지(웹이면 계약 변경이 늘어난다).
6. **gold 영향 처리**: 아래 10절 두 건을 어떻게 풀지.

## 10. gold·테스트 충돌(그냥 고치지 않는다)

- `ExtractionOutput`에 필드를 더하면 `data/gold/*.llm.json` 14개의 `model_validate`가 실패한다. `data/gold`는 수정 금지이므로 `GoldLLM`이 빠진 키를 `None`으로 채우는 쪽(코드 변경)이나 별도 승인이 필요하다.
- `spec_12`는 단가·금액은 있고 통화가 없어 `currency_unknown`이 추가되면 `expected_issue_codes`(`unresolved_concept:material`뿐)와 어긋난다. 기대값을 바꿔서 통과시키지 않고 근거와 함께 보고한다. 통화가 명시된 견적서는 **새 gold 파일을 추가**한다. `spec_09`·`spec_06`·`spec_14`도 영향 가능성이 있다.
- 그 밖에 갱신·추가: `test_prompt_versions`, `test_config`(PRD 표 대조), `test_issues`, `test_lifecycle`, `test_agent_review`(모든 `ISSUE_CODES` 순회), `test_node_writes`·`test_graph_paths`, `test_contracts`, `test_decision`, 온톨로지 컴파일·diff·sync 테스트, 두 저장소 구현의 동치·경합 테스트(Neo4j는 `@pytest.mark.neo4j`).

## 11. 구현 단계 제안(승인 후)

CLAUDE.md는 "한 번에 한 Step만"을 요구하므로 한 브랜치 안에서는 순서대로 한다. 파일 영역이 겹치지 않는 단계만 별도 worktree에서 병렬로 한다.

| Step | 내용 | 선행 | 병렬 |
|---|---|---|---|
| 1 | 온톨로지(4절) | 승인 | 2와 병렬 |
| 2 | 저장소·협력사 생성 CLI·reconcile 16(6절) | 승인 | 1과 병렬 |
| 3 | 파이프라인(5절) + gold 처리(10절) | 1·2의 인터페이스 | 단독 |
| 4 | 계약·API·웹(8절) | 3 | 5·6과 병렬 |
| 5 | 챗봇 스킬(8절) | 2 | 4·6과 병렬 |
| 6 | ERP outbox·export CLI(7절) | 2 | 4·5와 병렬 |

각 Step은 완료 기준을 실제로 실행해 보고한 뒤 멈춘다(단위 테스트, gold, Neo4j가 필요한 것은 testcontainers).

## 12. 승인 요청 항목(8절 대응)

State 필드(`doc_supplier`·`doc_quote`·`quote`·`quote_overrides`) / Issue 코드(`currency_unknown`·`price_not_positive`·`amount_mismatch`·`price_conflict`·`supplier_unmatched`) / 계약 필드 추가 / Protocol(`create_supplier`·`find_supply`·`list_supplies`·`ChatReadSource` 읽기 함수) / Neo4j 모델(`SUPPLIES`·`:OutboxEvent`·`:Relation`) / settings(`issue_levels`·허용오차·통화 한도·chat 마스킹) / `ontology/`(관계 stored·속성·통화 개념) / 원칙 5 예외 / 프롬프트 version(허락 불필요, 알림만) / 의존성 없음 / 운영 DB 스키마 없음.
