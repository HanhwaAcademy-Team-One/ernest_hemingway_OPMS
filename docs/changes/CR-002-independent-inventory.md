# CR-002 독립 조사 · 'seed' 표지값과 출처 필드 전수 목록

- 작성: opms-db 세션(슈퍼바이저 opms-56 지시), 2026-11-01
- 기준: test/temp `0629f4e`. 코드는 고치지 않았다. 설계서(docs/changes/CR-002-provenance-origin.md, opms-53)와 따로 조사했고,
  설계서가 나오면 이 표와 대조한다(2단계).
- 범위: `:Part.created_by_review`, `REFERS_TO.review_id`·`REFERS_TO.source`, 문자열 `'seed'`(SEED_REVIEW_ID, SEED_SOURCE,
  SEED_REVIEW, ORIGIN_SEED), 계약 필드(PartView.created_by_review, PartSupplierRef.source = SupplierPartSource).
  src/, tests/, web/src/, eval/, scripts/, contracts/, data/ + 개발 Neo4j·ops.sqlite 실데이터(읽기 전용)

## 0. 요약(위험 순)

| # | 위험 | 근거 | 영향 |
|---|---|---|---|
| R1 | **LINK_SUPPLIER_PART가 기존 REFERS_TO의 source·review_id를 덮어쓴다(Neo4j만)** | product_queries.py:42-44 `MERGE (sp)-[r:REFERS_TO]->(p) SET r.source=…, r.review_id=…` — 같은 (sp)→(p) 관계가 있으면 MERGE가 매치하고 SET이 무조건 실행된다 | ① 검토 건이 시드 품목에 같은 협력사 품번으로 연결(link_to)하면 `seed/seed` → `document|input/<ULID>`로 바뀐다. tests/integration/test_register_neo4j.py:248-258(test_spec05)이 바로 이 경로(HB0830→P-00000000001, confirm_doc)를 지나지만 개수만 보고 source는 단언하지 않는다. ② 그 뒤 `seed load`를 다시 돌리면 다시 `seed/seed`로 되돌린다(왕복). ③ 같은 품번을 두 검토 건이 연결하면 나중 건이 이긴다. **메모리 저장소는 `setdefault`라 덮어쓰지 않는다**(memory_product_repo.py:233-235) → 두 구현의 의미가 다르다(데모 백엔드/gold와 운영이 다르게 보인다) |
| R2 | 계약 `PartSupplierRef.source`는 `Literal["input","document","seed"]`이고 null을 받지 않는다 | contracts.py:35, 293 / GET_PART_DETAIL은 `source: r.source`를 그대로 넘긴다(product_queries.py:233) | CR-002가 시드 REFERS_TO의 source를 없애거나(null) 값을 바꾸고 계약을 같이 안 바꾸면 **시드 품목 상세(GET /parts/{part_no})가 검증 오류로 500**. Literal에서 'seed'만 빼도 기존 DB 데이터(`source='seed'` 6건)로 500 |
| R3 | 화면이 `created_by_review === 'seed'` 문자열로 문구를 고른다 | web/src/pages/PartsPage.tsx:257 | null이 되면 views.py:108 `or ""`로 빈 문자열 → 시드 품목에 "연결된 문서가 없습니다"가 뜬다(오류 없이 조용히 틀림). 원칙 '화면에서 판단하지 않는다'에도 걸치는 지점 |
| R4 | 기존 DB 데이터 이전이 필요하다 | 개발 Neo4j 실측: `:Part.created_by_review='seed'` 15건, ULID 1건 / `REFERS_TO {source:'seed', review_id:'seed'}` 6건 | 쿼리에서 `'seed'` 리터럴을 지우고 이전을 안 하면 PARTS_CREATED_BY_REVIEW가 시드 15건을 검토 건으로 보고 reconcile이 `unknown` 15건을 낸다(아래 C4) |
| R5 | `<> 'seed'`·`IS NOT NULL` 필터가 null에서 조용히 거짓이 된다 | product_queries.py:245, 테스트 5곳(아래 D) | null 자체는 지금 코드에서 안전 쪽(제외)으로 떨어지지만, **검토 건이 만든 품목인데 created_by_review가 null이 되는 버그**가 생기면 reconcile·테스트 모두 그 품목을 못 본다. `count == 0` 단언(5곳 중 3곳)은 그런 버그를 숨긴다 |
| R6 | 시드 load가 검토 건이 만든 :Part를 덮어쓸 수 있다(다른 접두어 시드) | loader.py:229-231 UPSERT_PART는 `SET p += $values`를 created_by_review 확인 없이 실행. 같은 번호 충돌 검사는 현재 형식 번호(seqs)에만 있다(loader.py:248-262, MERGE_SEED_RESERVATION) | 현재 형식 번호는 예약 충돌로 SeedError·롤백되어 안전. 다른 접두어(B-10236 같은 data/demo_seed) 번호를 검토 건이 만들 일은 없어서 실제 위험은 낮다. 다만 CR-002가 "출처로 구분"한다면 시드 load도 `origin <> seed`인 :Part에 쓰지 않는 검사가 들어가야 대칭이다 |

안전장치가 null로 풀리는지(질문 2)의 결론: **지금 코드에서 null 때문에 안전장치가 풀리는 곳은 없다.** 다만 아래 B1·B2·C3은 "null이면 우연히 안전 쪽"이라 CR-002가 비교식을 바꿀 때 뒤집히기 쉽다(아래 2절).

## 1. 쓰는 곳

| ID | 파일:줄 | 대상 | 값 | 방식 | null이 되면 |
|---|---|---|---|---|---|
| W1 | src/registry/stores/product_queries.py:10 (UPSERT_PART) | `:Part.created_by_review` | `$review_id` | Cypher `ON CREATE SET` — 처음 만들 때만 | `$review_id=null`이면 속성이 아예 안 생긴다(Neo4j는 null 속성을 저장하지 않는다) |
| W2 | src/registry/stores/product_repo.py:331 (_create) | ↑ 호출 | `r.review_id`(ULID) | Python→Cypher | — |
| W3 | src/registry/ontology/loader.py:229-230 (_write_seed) | ↑ 호출 | `SEED_REVIEW_ID='seed'` | Python→Cypher | CR-002가 null을 넘기면 시드 :Part에 속성 없음 → B1이 그대로 '다른 검토 건' 판정(안전) |
| W4 | src/registry/stores/product_queries.py:42-44 (LINK_SUPPLIER_PART) | `REFERS_TO.source`, `REFERS_TO.review_id` | `$source`, `$review_id` | Cypher `MERGE` 뒤 **무조건 SET(ON CREATE 아님)** | `SET r.x = null`은 속성 삭제. 덮어쓰기는 R1 |
| W5 | src/registry/stores/product_repo.py:347-349 (_link_supplier_part) | ↑ 호출 | `sp["source"]`('input'·'document'), `r.review_id` | Python→Cypher | — |
| W6 | src/registry/ontology/loader.py:238-239 | ↑ 호출 | `SEED_SOURCE`, `SEED_REVIEW_ID` | Python→Cypher | — |
| W7 | src/registry/stores/memory_product_repo.py:27, 40 | `_Part.created_by_review` 기본값 | `SEED_REVIEW='seed'`(seed.py와 별도 상수, 중복 정의) | Python dataclass 기본값 | 기본값을 None으로 바꾸면 `from_seed`(:98)가 그대로 None을 갖는다 |
| W8 | memory_product_repo.py:222 (_create) | `_Part(..., r.review_id)` | ULID | Python | — |
| W9 | memory_product_repo.py:99-102 (from_seed) | `supplier_part_refs[key].source` | `SEED_SOURCE` | Python | review_id는 메모리 저장소에 아예 없다(REFERS_TO.review_id는 Neo4j만 갖는다) |
| W10 | memory_product_repo.py:233-235 (_link_supplier_part) | `supplier_part_refs[key]` | `sp.get("source","input")` | Python **setdefault — 덮어쓰지 않음** | R1 불일치. 주석은 "Neo4j와 같이 ON CREATE"라 하지만 Neo4j는 sp 노드의 supplier_part_no만 ON CREATE이고 관계 속성은 매번 SET |
| W11 | src/registry/stores/seed.py:19-20 | 상수 | `SEED_REVIEW_ID='seed'`, `SEED_SOURCE='seed'` | 정의 | — |
| W12 | src/registry/part_no.py:30, 32 | 상수 `ORIGIN_SEED='seed'`, `ORIGINS` | 예약 출처(CR-001) | 정의 | CR-002의 origin 어휘와 **같은 이름·같은 값**을 쓸지, 예약 origin과 품목 origin을 한 어휘로 묶을지 정해야 한다 |
| W13 | loader.py:251-256, product_queries.py:150-155 (MERGE_SEED_RESERVATION) | `:PartReservation.origin='seed'`, review_id null | `ORIGIN_SEED` | Cypher 파라미터 | 이미 origin 방식(CR-001). CR-002의 모델 기준점 |
| W14 | src/registry/decision.py:265-274 (supplier_part_to_write) | 등록할 협력사 품번의 source | 'input'·'document' | Python 리터럴 | 'seed'는 여기서 안 나온다 |
| W15 | src/registry/stores/reservation_migration.py:50-53 | 예약 used 전환(T9) | — | Cypher(읽고 예약에 씀) | C3 참고 |

## 2. 읽는 곳 · 비교

| ID | 파일:줄 | 읽는 것 | 비교 | 방식 | null이 되면 |
|---|---|---|---|---|---|
| B1 | src/registry/stores/product_repo.py:335-336 | UPSERT_PART가 돌려준 created_by_review | `!= r.review_id` → part_no_collision 롤백 | **Python** | `None != ULID` → True → 롤백(안전). 원칙 8의 핵심 안전장치. CR-002에서 이 비교를 Cypher로 옮기거나 `origin='review' AND …`로 바꾸면 null 처리 재확인 필요 |
| B2 | memory_product_repo.py:216-217 | `existing.created_by_review` | `!= r.review_id` | Python | B1과 같음(안전) |
| B3 | product_queries.py:243-247 (PARTS_CREATED_BY_REVIEW) | created_by_review | `IS NOT NULL AND <> 'seed'` | **Cypher, 리터럴 'seed'(원칙 1·12 위반은 아니지만 매직 문자열)** | null → 제외. 'seed'를 지우면 기존 시드 15건이 포함됨(R4) |
| B4 | memory_product_repo.py:162-165 | `p.created_by_review` | `!= SEED_REVIEW` | Python | **None이면 포함됨**(None != 'seed') → B3(Neo4j, null 제외)와 **결과가 갈린다**. 메모리 기본값을 None으로 바꾸면 reconcile 단위 테스트에서 시드가 unknown으로 나온다 |
| B5 | src/registry/service.py:271-292 (_reconcile_registrations) | B3/B4 결과의 review_id | `ops.get_review_task(review_id)` → None이면 unknown | Python | B3/B4가 'seed'나 None을 흘리면 unknown으로 보고(--apply는 손대지 않음, 쓰기 위험 없음) |
| C1 | product_queries.py:228-237 (GET_PART_DETAIL) | `p.created_by_review`, `r.source` | 그대로 반환 | Cypher | null 그대로 → V1·V2 |
| C2 | product_repo.py:268-276 / memory_product_repo.py:258-266 (get_part_detail) | ↑ | 그대로 dict | Python | — |
| C3 | reservation_migration.py:45-51 (_COMMITTED_ACTIVE) | `p.created_by_review` | `= r.review_id`, 앞에 `r.review_id IS NOT NULL` | **Cypher** | `null = x` → null → 거짓 → used로 안 바꾼다(안전: 잘못 used로 바꾸지 않음). created_by_review를 없애고 origin으로만 가면 T9 이전 쿼리가 "그 검토 건이 만들었다"를 판정할 근거가 사라진다 → **CR-002는 created_by_review(검토 건 ULID)는 남기고 'seed' 표지만 없애야** T9·B1이 산다 |
| C4 | src/registry/stores/reservation_audit.py:29-35, 104 | 예약 review_id·origin | `review_id IS NOT NULL AND coalesce(origin,$review_origin)=$review_origin` | Cypher | :Part.created_by_review는 안 읽는다. 시드 예약은 origin으로 이미 빠진다 |
| C5 | product_queries.py:40 (LINK_SUPPLIER_PART) | 다른 :Part를 가리키는 REFERS_TO | `other <> p` | Cypher(노드 비교, null 무관) | — |
| C6 | product_queries.py:54 (FIND_BY_SUPPLIER_PART), eval_db.py:34 | REFERS_TO 존재만 | — | Cypher | source·review_id 안 읽음. 영향 없음 |
| C7 | src/registry/ontology/compile.py:27 (RESERVED_KEYS) | 'created_by_review' 이름 | 온톨로지 속성 이름 금지 목록 | Python | CR-002가 `origin`을 :Part 속성으로 추가하면 **RESERVED_KEYS에 'origin'도 넣어야** 한다(온톨로지 속성 origin이 `p += $values`로 덮어쓸 수 있음). tests/unit/test_compile.py:63 파라미터도 같이 |
| V1 | src/registry/api/views.py:108 | `detail["created_by_review"] or ""` | null→"" | Python | 계약은 `str` 필수 → null이어도 500은 안 나지만 R3 |
| V2 | contracts.py:289-293 PartSupplierRef.source | `SupplierPartSource` Literal | — | Pydantic | null·미등록 값이면 검증 오류 500(R2) |
| V3 | src/registry/contracts.py:334 PartView.created_by_review: str | — | — | 계약 | CR-002가 이 필드를 `origin`으로 바꾸면 contracts.py 변경 = 멈추고 물을 대상(CLAUDE.md) |

## 3. 계약·생성물·웹

| 파일:줄 | 내용 | 비고 |
|---|---|---|
| src/registry/contracts.py:35 | `SupplierPartSource = Literal["input","document","seed"]` | 'seed'가 계약 어휘. 지우면 기존 데이터 500(R2) |
| src/registry/contracts.py:138 | DuplicateView.supplier_part_source: `Literal["input","document"] \| None` | REFERS_TO.source와 무관(State의 입력 출처). 이름이 비슷해 혼동 주의 |
| src/registry/contracts.py:334 | PartView.created_by_review: str | |
| contracts/registry_api.schema.json:1224-1230, 1345-1360 | 위 두 필드(생성물) | contracts export로만 |
| src/registry/contract_examples.py:362, 365 → contracts/examples/PartView.p00000000001.json:65, 79 | 예시가 `source:"seed"`, `created_by_review:"seed"` | 생성물. 예시 고치면 다시 생성 |
| web/src/contract.gen.ts:381 | `created_by_review: string` | 생성물 |
| web/src/pages/PartsPage.tsx:245 | `{input:'입력값', document:'문서에서 읽음(확인됨)', seed:'초기 데이터'}[s.source]` | 미등록 값이면 undefined → 빈 칸(오류 아님). 표시용 매핑이라 판단은 아님 |
| web/src/pages/PartsPage.tsx:257 | `p.created_by_review === 'seed' ? '초기 등록 데이터' : '연결된 문서가 없습니다'` | **화면 판단(R3)**. 문서가 없는 이유를 서버 값(origin)으로 받는 편이 원칙에 맞다 |
| web/src/pages/review/DuplicatePanel.tsx:47, modals.tsx:18 | `supplier_part_source === 'document'` | DuplicateView 쪽, CR-002 무관 |
| web/src/api/productMock.ts | 확장 기능 목업(`seed()` 함수 이름뿐) | 무관 |
| web/preview/react-mockup.html | created_by_review 1곳 | 팀 목업 보존본, 빌드 밖 |

## 4. 운영 DB(ops.sqlite)

- 스키마(src/registry/stores/ops_repo.py): id_sequence, source_doc, evidence, evidence_event, review_action, review_task, review_payload,
  api_action, draft_edit. **'seed'를 저장하는 열·코드 경로는 없다.** `evidence.source`는 extracted·override(ops_repo.py:249)로
  REFERS_TO.source와 별개 어휘.
- 실데이터(data/ops.sqlite 읽기 전용, 모든 열 `LIKE '%seed%'`): 0건.
- 연결점은 reconcile 하나: :Part.created_by_review(ULID) → review_task.review_id 조인(B5). 'seed'가 새면 unknown.
- review_payload(JSON)에는 PartView가 아니라 검토 화면 payload만 들어가서 created_by_review·REFERS_TO.source가 없다.

## 5. 테스트

| 파일:줄 | 내용 | CR-002에서 |
|---|---|---|
| tests/integration/test_register_neo4j.py:198, 243, 357, 399, 478 | `WHERE p.created_by_review <> 'seed' RETURN count(p)` (==0 세 곳, ==1 두 곳) | 리터럴 의존. ==0 단언은 null 버그를 숨김(R5). origin 기준으로 바뀌어야 함 |
| tests/integration/test_register_neo4j.py:433, 442, 535 | created_by_review='R-other' 충돌, ULID 일치 | B1 경로. 유지되어야 할 안전장치 테스트 |
| tests/integration/test_register_neo4j.py:248-258 (test_spec05) | 시드 HB0830을 같은 품번 P-00000000001에 document로 연결 | **R1 경로를 지나지만 source를 단언하지 않음.** CR-002에 "연결 뒤 시드 출처가 남는가" 단언 추가 권장 |
| tests/integration/test_seed_load.py:54-58 | `p.created_by_review == 'seed'`, `r.source == 'seed'` | 기대값 변경 대상(사람 승인 필요 — 테스트 기대값) |
| tests/integration/test_product_web_neo4j.py:68 | supplier_parts source 'seed' | 계약 값 |
| tests/integration/test_reconcile_reservations.py:111, 118, 147, 149 | 픽스처로 `:Part {created_by_review:'seed'}` 직접 CREATE | 픽스처 갱신 대상. 111은 '예약 없는 현재 형식 :Part'를 만들려고 seed를 빌려 씀 |
| tests/integration/test_ontology_sync.py:22 | 픽스처 `created_by_review:'seed'` | 픽스처 |
| tests/unit/test_api.py:90 | source == 'seed' | 계약 값 |
| tests/unit/test_reservation_flow.py:263, test_reservation_states.py:199, 290, test_runner_reservation.py:45 | 메모리 `_Part(created_by_review=...)` | B2 경로 |
| tests/unit/test_part_no.py:131, 137, test_reservation_states.py:64, 304, test_reconcile.py:203 | 예약 origin 'seed' | CR-001 어휘. CR-002가 어휘를 합치면 영향 |
| tests/unit/test_compile.py:63 | RESERVED_KEYS 파라미터 | origin 추가 시(C7) |
| tests/gold/, data/gold/ | 해당 없음(created_by_review·source를 안 봄) | — |

## 6. eval·scripts·data

- eval/run_eval.py:62, scripts/check_gold.py:84-86, scripts/try_issues.py:32: `data/seed` 디렉터리 경로만. 표지값 안 읽음.
- src/registry/eval_db.py:31-36, 65-69 (PARTS_FOR_FINGERPRINT, db_fingerprint): `properties(p)`에서 **compile.RESERVED_KEYS를 빼고**
  지문을 만든다(created_by_review가 빠지는 이유). CR-002가 :Part에 `origin` 속성을 새로 쓰면서 RESERVED_KEYS에 넣지 않으면
  평가 DB 지문이 시드와 어긋나 `run_eval`이 시작부터 거부된다 → C7과 한 묶음.
- data/seed/*.yaml, data/demo_seed/*.yaml: 표지값 없음(시드 품목 목록뿐). data/demo_seed는 git 추적 밖(`??`)이고 B-·F- 다른 접두어라
  예약 없이 들어간다(R6).
- data/gold/: 해당 없음.

## 7. 실데이터(개발 Neo4j, 읽기 전용 조회)

| 대상 | 결과 |
|---|---|
| :Part.created_by_review | 'seed' 15, ULID 1, null 0 |
| REFERS_TO (source, review_id) | ('seed','seed') 6. 검토 건이 만든 관계 0 |
| :PartReservation | origin 없음·active·review_id 있음 1건 — **CR-001 이전 모양 그대로**(migrate reservations 미적용). CR-002 이전 순서를 CR-001 이전 뒤로 둬야 함 |

평가 Neo4j는 `registry eval prepare`로 다시 만들어지므로 이전 대상 아님.

## 8. 2단계 대조 때 볼 항목(체크리스트)

1. R1: LINK_SUPPLIER_PART를 `ON CREATE SET`으로 바꾸는지(또는 덮어쓰기를 의도로 정하고 메모리 저장소를 맞추는지). 두 구현이 같아지는지
2. R2·V2: SupplierPartSource에서 'seed'를 지울 때 기존 데이터 이전·계약 변경(멈추고 물을 대상)이 설계서에 있는지
3. R3: PartsPage.tsx:257의 화면 판단을 서버 값으로 옮기는지
4. R4: 이전 스크립트(dry run 기본, 멱등, `registry migrate`류)와 순서(CR-001 migrate reservations → CR-002 이전 → reconcile)
5. B1·B2·C3: created_by_review(ULID)는 남기는지. 없애면 part_no_collision·T9 판정 근거를 무엇으로 대신하는지
6. B3·B4: Neo4j와 메모리의 null 처리 일치(지금 이미 다름)
7. C7: `origin`을 :Part 속성으로 쓰면 RESERVED_KEYS·지문(eval_db) 반영
8. W12: 품목 origin과 예약 origin(part_no.ORIGINS)의 어휘를 합칠지 나눌지, 상수 위치(seed.py·memory_product_repo.py·part_no.py에 흩어진 'seed' 세 벌)
9. R5: 테스트의 `<> 'seed'` 다섯 곳을 origin 기준으로 바꾸고, ==0 단언이 null 버그를 숨기지 않게 하는지
10. R6: 시드 load가 origin≠seed인 :Part에 쓰지 않는 검사
