# CR-002 출처 기록: 'seed' 표지값 제거와 :Part 출처

- 상태: **v2 승인(슈퍼바이저, 사용자 위임), 2026-11-01.** 슈퍼바이저 opms-56의 검토 결정 1~7과 opms-db 대조 검토(A1~A4, B1~B5, C, D, E)를 반영했다. 사용자는 이 세션에서 opms-56의 지시를 따르라고 직접 확인했다(2026-10-31)
- 작성: 2026-11-01, opms 세션(슈퍼바이저 opms-56의 지시. 사용자가 CR-002 진행을 지시함)
- 기준: docs/PRD.md(앵커로 참조), CLAUDE.md, docs/changes/CR-001-part-no-scheme.md(끝의 '구현 중 달라진 점' 포함)
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'):
  - Neo4j 그래프 모델: `:Part.record_origin`, 시드 `:Part`의 `created_by_review` 없음, `REFERS_TO`의 `source`·`review_id`는 처음 연결할 때만 쓴다
  - Protocol: `ReservationAudit`에 메서드 하나 추가. `ProductRepo`는 시그니처는 그대로이고 `get_part_detail`의 반환 키 하나와 `parts_created_by_review`의 기준이 바뀐다
  - 계약(contracts.py): `PartView`
  - 테스트 기대값(사양 변경): seed load 결과, 계약 예시
  - 컴파일 검사의 예약 키 하나(PRD #storage)
- **바꾸지 않는 것**: State 필드, Issue 코드(롤백 `data`에 키 하나만 더함), interrupt·resume 형식, 운영 DB 스키마, settings.yaml, 의존성, ontology/

---

## 1. 배경과 목표

CR-001은 `:PartReservation`에서 표지값을 없앴다. 시드 예약은 `origin=seed`, `review_id=null`이다(D-a·R1). 하지만 같은 문제가 두 곳에 남았다(CR-001 9절 후속 백로그 'CR-002 후보').
- `:Part.created_by_review = 'seed'`(`stores/seed.py:19` `SEED_REVIEW_ID`, `ontology/loader.py:230`)
- `REFERS_TO.review_id = 'seed'`(`ontology/loader.py:238-239`)

`review_id`는 ULID인 저장소 간 키다(원칙 13). 여기에 표지값을 넣으면, 이 값을 읽는 모든 곳이 예외를 알아야 한다. 지금 그런 곳은 다음과 같다.
- `product_queries.py:245`: `PARTS_CREATED_BY_REVIEW`가 `<> 'seed'`로 시드를 거른다
- `memory_product_repo.py:27·40·165`: `SEED_REVIEW` 기본값으로 시드를 거른다
- `api/views.py:108`: 값을 그대로 응답에 내보낸다
- `contract_examples.py:365`: 예시가 `"created_by_review": "seed"`다
- `web/src/pages/PartsPage.tsx:257`: 화면이 `created_by_review === 'seed'`로 문구를 고른다

**목표**:
- `:Part`의 출처를 `:PartReservation`과 같은 목록(`review`·`seed`·`import`)으로 명시한다.
- `review_id`·`created_by_review` 자리에는 ULID나 null만 둔다.
- 출처를 읽는 모든 비교를 null 안전하게 고정한다.

### 조사 중에 확인한 기존 결함(이 CR에서 고친다)
- **협력사 품번 출처 덮어쓰기**: `LINK_SUPPLIER_PART`(`product_queries.py:33-46`)는 같은 `(:SupplierPart)-[:REFERS_TO]->(:Part)`가 이미 있으면 MERGE가 그 관계에 매치된다. 이어서 `SET r.source = $source, r.review_id = $review_id`로 출처를 덮어쓴다.
  - 버리는 테스트 컨테이너(compose와 같은 이미지)에서 이 쿼리를 그대로 두 번 돌려 확인했다. 처음은 `source='seed'`, `review_id='seed'`, 다음은 `source='document'`와 ULID로 돌렸다. 결과는 관계 1개, `source='document'`, `review_id=<ULID>`였다. 시드라는 기록과 처음 연결한 쪽이 사라진다.
  - 실제 경로는 `test_spec05_document_supplier_part`(`tests/integration/test_register_neo4j.py:245-258`)다. spec_05를 `link_to P-00000000001` + `confirm_doc_supplier_part_no`로 승인하면 시드 `HB-0830`의 출처가 `document`로 바뀐다. 이 테스트는 관계 수(1)만 보고 출처는 보지 않아서 지금까지 드러나지 않았다.
- **두 구현의 의미가 다르다**: `InMemoryProductRepo._link_supplier_part`는 `setdefault`로 처음 값을 지킨다(`memory_product_repo.py:234`). 반면 Neo4j는 덮어쓴다. 두 구현을 비교하는 테스트(`test_part_detail_suppliers_counts_match_memory`)는 시드 적재 직후만 비교해서 이 차이를 잡지 못한다.

### 조사 결과: 'seed'가 남는 곳 전수

| 위치 | 값 | 이 CR |
|---|---|---|
| `stores/seed.py:19` `SEED_REVIEW_ID = "seed"` | `:Part.created_by_review`, `REFERS_TO.review_id` | 지운다(U5) |
| `stores/seed.py:20` `SEED_SOURCE = "seed"` | `REFERS_TO.source` | **유지**(D8. 출처가 아니라 '협력사 품번을 어디서 얻었나'의 값) |
| `ontology/loader.py:230·238-239` | 위 두 상수를 쓴다 | U2·U5 |
| `memory_product_repo.py:27·40·165` | `SEED_REVIEW` 기본값과 거르기 | U2·U5 |
| `product_queries.py:245` | `<> 'seed'` | U2 |
| `api/views.py:108` | `created_by_review or ""` | U3 |
| `contracts.py:35` `SupplierPartSource`의 `"seed"` | 응답 `PartSupplierRef.source` | **유지**(D8) |
| `contract_examples.py:362·365` | `source: "seed"`(유지), `created_by_review: "seed"` | U3·U5 |
| `web/src/pages/PartsPage.tsx:245` | `source` 문구 표 `seed: '초기 데이터'` | 유지(서버 값 표시) |
| `web/src/pages/PartsPage.tsx:257` | `created_by_review === 'seed'` | U3(`origin`으로) |
| `part_no.py:30` `ORIGIN_SEED = "seed"` | `:PartReservation.origin` 값 | 모듈만 옮긴다(D2) |
| 운영 DB(`ops_repo.py`), 체크포인트(State), evidence 이벤트(`history.py`) | 없음. 운영 DB의 키는 모두 ULID이고, State에는 `created_by_review`가 없다 | 변경 없음(D12) |
| `data/gold/` | 없음 | 변경 없음 |
| `eval_db.db_fingerprint` | `RESERVED_KEYS`를 빼고 지문을 만든다 | `record_origin`이 예약 키에 들어가면 지문은 그대로다(D16) |
| 테스트 | `test_seed_load.py:55`(`"by": "seed"`), `test_register_neo4j.py:198·243·357·399·478`(`<> 'seed'`), `test_ontology_sync.py:22`, `test_reconcile_reservations.py:111·118`, `test_product_web_neo4j.py:68`·`test_api.py:90`(`source` 유지) | 7절 표 |
| PRD | 826행(예약 키), 869·871행(#neo4j 표), 897행(seed load), 1004·1007행(등록 순서), 1024~1026행(reconcile·migrate), 2129행(확장: 리비전의 요청자 "seed") | U6 |
| DECISIONS | 592행 'CR-002 후보' | U6 |

---

## 2. 결정 표

출처: **지시** = 슈퍼바이저 opms-56이 전한 범위와 필수 질문(사용자 지시). **설계** = 이 문서에서 정한 구현 세부. 슈퍼바이저 검토 뒤 **검토** 출처가 더해진다.

| # | 결정 | 출처 | 근거 | 버린 대안 |
|---|---|---|---|---|
| D1 | `:Part`에 출처 속성 **`record_origin`**을 둔다. 값은 `review`(검토 건이 신규 등록)·`seed`(seed load)·`import`(값 자리만)다 | 지시 + 설계 | 출처를 null 여부로 추론하면 seed와 import를 가를 수 없고, 'null이면 시드'라는 숨은 규칙이 다시 생긴다. 이름에 밑줄을 넣는 이유: `:Part`에는 메타 필드와 온톨로지 속성값이 같은 노드에 섞인다. 온톨로지 속성은 camelCase이므로 `origin`(원산지)이라는 속성이 생기면 메타 필드와 부딪힌다. 밑줄이 있는 snake_case(`created_by_review`, `blocking_key`처럼)는 camelCase 속성과 겹칠 수 없다 | `origin`(예약과 같은 이름. 온톨로지 속성과 충돌 위험), `created_by_review`가 null이면 시드로 추론 |
| D2 | 출처 목록은 하나다. `ORIGIN_REVIEW`·`ORIGIN_SEED`·`ORIGIN_IMPORT`·`ORIGINS`·`check_origin`을 `part_no.py`에서 새 모듈 `src/registry/origin.py`로 **옮긴다**. `part_no.py`는 다시 내보내지 않는다. 예약의 `origin`과 `:Part.record_origin`이 같은 목록을 쓴다 | 지시 + 설계 | 같은 개념(이 기록을 만든 경로)이다. 두 목록이면 값이 어긋난다. `part_no.py`는 '품번 형식'이라 출처 일반을 담기에 이름이 맞지 않는다. 다시 내보내면 정의 위치가 둘로 보인다(CR-001 R1 '한 모듈에만'). 흩어진 `'seed'` 상수는 세 벌이다: `seed.SEED_REVIEW_ID`, `memory_product_repo.SEED_REVIEW`, `part_no.ORIGIN_SEED`. 앞의 둘은 지우고(U5) 출처는 `origin.ORIGIN_SEED` 하나만 남긴다. `seed.SEED_SOURCE`는 `REFERS_TO.source` 어휘(D8)라서 출처 상수와 합치지 않는다. 이전 모듈의 `LEGACY_SEED_REVIEW_ID`는 옛 데이터를 읽는 용도로만 둔다 | `part_no.py`에 그대로 둠, `:Part`용 목록을 따로 둠 |
| D3 | `record_origin`이 `seed`·`import`인 `:Part`에는 **`created_by_review`가 없다**(null, 속성 자체가 없음). `review`면 `created_by_review`는 ULID다(불변식 P2). **검토 건 품목의 `created_by_review`(ULID)는 그대로 둔다**. 없애는 것은 `'seed'` 표지값뿐이다 | 지시 | 원칙 13. Neo4j는 null을 SET하면 속성을 만들지 않으므로 `ON CREATE SET p.created_by_review = $review_id`에 null을 넘기면 된다(probe로 확인). `created_by_review`는 등록의 소유 확인(D5)과 migrate T9(`p.created_by_review = r.review_id`, `reservation_migration.py:45`)의 근거다. `record_origin`만으로는 '어느 검토 건이 만들었나'를 알 수 없다 | `created_by_review`에 다른 표지값(`'-'` 등) |
| D4 | **null 안전 규칙**: 출처·소유 속성(`created_by_review`, `review_id`, `origin`, `record_origin`, `source`)은 Cypher에서 `<>`로 비교하지 않는다. 걸러 낼 때는 `= $값`(null은 매치되지 않는 것이 의도일 때만), `IS NULL`·`IS NOT NULL`, `coalesce`를 쓴다. 소유 확인(다르면 롤백)은 Cypher가 아니라 Python `!=`로 한다. Python에서는 `None != "<ULID>"`가 참이다. 정적 테스트로 고정한다(7절) | 지시 + 설계 | Cypher에서 `null <> 'x'`는 null이고 WHERE에서 거짓이다(probe: `RETURN null <> 'seed'` → null). `<>`로 '다른 소유자면 막는다'를 쓰면 null 소유자(시드)를 통과시켜 덮어쓴다 | 쿼리마다 리뷰로만 지킴 |
| D5 | 등록의 소유 확인은 **지금처럼** `UPSERT_PART`가 돌려준 `created_by_review`를 Python에서 `!= r.review_id`로 비교한다(`product_repo.py:335`, `memory_product_repo.py:216`). 롤백 `data`에 `record_origin`을 더한다(진단용, 이슈 코드는 그대로) | 지시 + 설계 | 시드(null)는 '다른 검토 건의 품목'으로 판정돼 `part_no_collision`으로 롤백된다. `SET p += $values`는 확인보다 앞이지만 같은 트랜잭션이 롤백되므로 시드 값은 남지 않는다. 이 사실을 테스트로 고정한다(7절) | Cypher 안에서 소유 확인 |
| D6 | reconcile의 '검토 건이 만든 품목'(`parts_created_by_review`)은 `record_origin = review`로 고른다. `'seed'` 리터럴을 없앤다. `record_origin`이 없는 `:Part`는 **추정해 채우지 않고** '이전 전 데이터'로 보고한다(검사 6) | 설계 | CR-001 예약은 'origin이 없으면 review'로 봤다. 그때는 이전 예약이 모두 검토 건에서 나왔기 때문이다. `:Part`는 이전 데이터에 시드와 검토 건이 섞여 있어 그렇게 볼 수 없다 | `coalesce(record_origin, 'review')`, 읽을 때 'seed' 표지값을 해석 |
| D7 | seed load는 `UPSERT_PART`가 돌려준 `record_origin`을 확인한다. 이미 있는 `:Part`의 출처가 `seed`가 아니면 `SeedError`다. 출처가 없으면(이전 전) `registry migrate parts --apply`를 안내한다 | 설계 | 지금 seed load는 소유 확인 없이 `SET p += $values`를 한다. 현재 형식 번호는 T0의 예약 충돌 검사가 막지만, 다른 접두어 번호는 막는 것이 없다. 검토 건·들여온 품목을 시드 값으로 덮어쓰지 않게 한다 | 확인 없음(현행) |
| D8 | `REFERS_TO`에는 `origin`을 두지 않고 `source`를 그대로 쓴다. `source`가 출처를 함께 정한다: `input`·`document` → 검토 건(`review_id`는 ULID), `seed` → 시드(`review_id` 없음). 나중에 들여오기를 만들 때 `source`에 `import`를 더한다(불변식 P3) | 지시 + 설계 | `source`는 '협력사 품번을 어디서 얻었나'이고, 지금 값들은 출처와 일대일로 대응한다. `origin`을 더하면 같은 사실을 두 속성이 말하고, 어긋날 수 있다. 계약 `SupplierPartSource`와 화면 문구도 그대로다 | `REFERS_TO.origin` 추가, `source`를 `input`·`document`로 줄이고 `origin`으로 시드 표시 |
| D9 | `REFERS_TO`의 `source`·`review_id`는 **처음 연결할 때만** 쓴다(`MERGE … ON CREATE SET`). 나중 검토 건이 같은 협력사 품번을 같은 품번에 다시 확인해도 그래프에는 남기지 않는다. 그 확인은 이미 다른 곳에 기록된다: 운영 DB `review_action.payload`(`link_to`, `confirm_doc_supplier_part_no`, `review.record_resume`), 그래프의 `(:SourceDoc)-[:DESCRIBES]->(:Part)` | 지시 + 설계 | 원칙 8(멱등): 같은 쓰기를 다시 해도 결과가 같아야 한다. 지금은 나중 쓰기가 앞 기록을 지운다. 이 때문에 세 가지 문제가 생긴다. ① 검토 건이 시드 협력사 품번을 다시 연결하면 `seed/seed`가 `document·input/<ULID>`로 바뀐다. ② 그 뒤 seed load를 다시 돌리면 `seed/seed`로 되돌아간다(왕복). ③ 두 검토 건이 같은 연결을 하면 나중 건이 이긴다. InMemory 구현은 이미 처음 값을 지키므로, 운영(Neo4j)과 데모·gold(InMemory)의 의미가 같아진다. 기존 테스트 중 덮어쓴 값을 기대하는 것은 없다(7절 '기대값'). `test_spec05_document_supplier_part`에 출처 단언을 더한다 | `last_confirmed_by_review`·`confirmed_at` 속성 추가(관계 하나에 마지막 한 건만 남아 이력이 되지 못한다), 검토 건마다 관계 하나(점유 판단 `other <> p`와 상세 화면이 복잡해진다) |
| D10 | 계약 `PartView`:<br>- `origin: PartOrigin` 필드를 **non-null**로 더한다.<br>- `created_by_review: str \| None`로 바꾼다. 지금은 null을 `""`로 바꿔 보낸다. 시드·들여온 품목에는 실제로 값이 없다.<br>- `PartOrigin = Literal["review", "seed", "import"]`이고, `origin.ORIGINS`와 같음을 테스트로 고정한다.<br>- `PartSummary`(목록)는 바꾸지 않는다.<br><br>출처 기록이 없는 `:Part`(이전 전)의 상세를 만들면:<br>- 저장소는 추정하지 않고 `record_origin: None`을 그대로 돌려준다.<br>- `api/views.part_view`가 전용 예외 `ProvenanceMissing(part_no)`(`api/views.py`)를 낸다.<br>- A-09 라우트(`routes_parts.get_part`)가 그 예외를 기존 오류 형식으로 바꾼다: **409** `PROVENANCE_MISSING`, `details: {part_no, command: "registry migrate parts --apply"}`.<br>- `service.py`는 거치지 않는다(U4와 겹치지 않게).<br>- 코드 이름은 기존 API 오류 코드의 대문자 관례(`PART_NOT_FOUND`, `STALE_ROUND`)를 따른다. `ErrorBody.code`가 `str`이라 스키마는 바뀌지 않는다.<br>- 목록(A-08 `PartSummary`), 내보내기(A-10 `part_export`), 클래스 트리(A-15)는 출처를 쓰지 않으므로 이전 전에도 동작한다 | 지시 + 슈퍼바이저 검토(9-2) | 화면은 판단하지 않고 서버 값의 문구만 고른다(`source` 문구 표와 같은 방식). 빈 문자열은 '없음'을 숨긴 표지값이다. 이전은 문서화된 업그레이드 순서의 필수 단계이므로, 계약에 과도기 상태(null)를 영구히 남기지 않는다.<br><br>상태 코드를 409로 한 근거:<br>- 이 API는 '자원은 있지만 지금 데이터 상태로는 처리할 수 없음'에 이미 409를 쓴다(`INVALID_STATE`, `STALE_ROUND`, `PENDING_EDITS`, `requests.py`).<br>- 409는 `errors.ERROR_RESPONSES` 목록에 이미 있다.<br>- 404는 '없음'으로 잘못 읽힌다. 5xx는 일시 장애로 보여 화면·클라이언트가 재시도한다. 하지만 이 상태는 재시도로 풀리지 않고 운영자의 명령으로만 풀린다 | v1.1의 `origin: PartOrigin \| None`(계약에 과도기 상태가 남음), 응답 검증 실패로 둠(500), 404, 503, `created_by_review`를 계약에서 뺌(검토 건으로 가는 링크 자리) |
| D11 | 이전은 **새 하위 명령 `registry migrate parts`**다. 기본은 dry run이고 `--apply`면 한 트랜잭션에서 쓴다. 멱등하다. 개발 DB 한 곳이 아니라 **기존 데이터가 있는 일반 DB용**으로 만든다. 운영 순서는 `migrate reservations --apply` → `migrate parts --apply` → `reconcile --apply`이고, 도움말과 DECISIONS에 이 한 줄 순서로 적는다. 표지값 `'seed'`는 이 모듈의 `LEGACY_SEED_REVIEW_ID`에만 남는다 | 지시 + 설계 + 독립 조사(R4) | 대상(`:Part`·`REFERS_TO`)이 `migrate reservations`와 달라 명령을 나눈다. 쓰기는 서로 의존하지 않지만 순서는 하나로 고정한다. 개발 DB에는 CR-001 이전 모양의 예약이 아직 남아 있고(독립 조사 7절), 운영자가 따를 순서가 둘이면 헷갈린다 | `migrate reservations` 확장, 이전 없이 초기화만, 순서 무관으로 둠(v1 초안) |
| D12 | 운영 DB·체크포인트·evidence 이벤트는 바꾸지 않는다 | 설계 | 1절 조사 결과 'seed'가 없다 | — |
| D13 | 구현은 **구조 먼저, 값 나중**이다(CR-001 D-f와 같은 방식). U2가 `record_origin`을 쓰고 읽는 기준을 바꾸는 동안 시드의 `created_by_review`·`REFERS_TO.review_id`는 `'seed'` 그대로 둔다. U5가 null로 바꾸고 표지값 상수를 지운다 | 지시 + 설계 | 단위 사이에서 실패 목록이 늘지 않게 한다. 다른 단위가 맡은 테스트의 `'seed'` 기대값을 U2~U4가 깨지 않는다 | U2에서 한 번에 전환 |
| D14 | ERP 기존 품번 들여오기(`import`)는 이 CR에서 만들지 않는다. 방향만 6절에 적는다 | 지시 | CR-001 Q13과 같다 | — |
| D15 | reconcile에 출처 검사 셋을 더한다. 모두 보고만 하고 어긋남 수에 넣는다.<br>- **6**: `record_origin`이 없는 `:Part`(이전 전)<br>- **7**: 출처와 `created_by_review`가 맞지 않음(P2 위반). 두 갈래로 나눠 넣는다.<br>&nbsp;&nbsp;- 7a `review`인데 `created_by_review`가 없음: U4가 넣는다.<br>&nbsp;&nbsp;- 7b `seed`·`import`인데 `created_by_review`가 있음: **U5**가 넣는다. U4 시점에는 시드에 `'seed'` 값이 남아 있기 때문이다(D13).<br>&nbsp;&nbsp;- ULID 형식은 검사하지 않는다. 테스트용 키(`R1`, `SOMEONE`)와 C1 이전 값은 migrate의 unknown 분류(→ 검사 6)가 다룬다.<br>- **8**: 현재 형식의 `:Part`인데, 같은 번호의 `used` 예약 출처가 `record_origin`과 다름. `review`면 예약 `review_id`와 `created_by_review`도 같아야 한다(P5 위반). 범위는 아래와 같다.<br>&nbsp;&nbsp;① 현재 형식이면서 `used` 예약이 있는 `:Part`만 본다. 예약이 없으면 검사 3의 몫이고, 다른 접두어는 건너뛴다.<br>&nbsp;&nbsp;② 예약 `origin`이 null이면 `review`로 본다(CR-001 규칙).<br>&nbsp;&nbsp;③ `review`면 예약 `review_id`와 `created_by_review`를 Python으로 비교한다(D4).<br>&nbsp;&nbsp;InMemory는 `reservations`와 `seed_reservations`를 함께 읽는다.<br><br>읽기는 운영 도구 전용 읽기 객체에 메서드 `part_provenance()`를 더해 하고, 판단은 순수 함수가 한다. 이제 예약만 보는 객체가 아니므로 **이름을 넓힌다**: `ReservationAudit` → `RegistryAudit`, `stores/reservation_audit.py` → `stores/registry_audit.py`, 구현 `Neo4jRegistryAudit`·`InMemoryRegistryAudit`. 주입 지점(`context.Backend.audit`, `service.reconcile(..., audit=)`)은 하나 그대로다. 동작은 바뀌지 않는다 | 설계 + 슈퍼바이저 검토(9-6·9-7) | CR-001 U4b의 구조(운영 도구 전용 읽기 객체 주입 + 순수 판단)를 그대로 쓴다. `ProductRepo`를 넓히지 않는다. 검사 8은 비용이 작다(`:Part`마다 고유 제약 인덱스로 예약 하나). 그리고 CR-001(예약)과 CR-002(품목 출처) 두 상태 기계 사이의 불변식을 지키는 유일한 검사다 | `ProductRepo`에 메서드 추가, 새 Protocol `ProvenanceAudit`(주입 지점이 둘이 된다), 이름 유지(v1.1), P5 검사 없음(v1.1) |
| D16 | `ontology/compile.py`의 `RESERVED_KEYS`에 `record_origin`을 더한다(U1) | 설계 | 예약 키는 `_view`, 목록 검색(`$meta`), `eval_db.db_fingerprint`가 메타 필드를 빼는 기준이다. 빠지면 출처가 속성값처럼 응답에 나가고, 'seed'로 검색하면 시드가 모두 걸리고, 평가 DB 지문이 바뀐다. 쓰기(U2)보다 먼저 들어가야 한다. 현재 ontology와 fixtures에는 `record_origin` 속성이 없다(확인함) | 쓰기와 같은 단위에서 추가 |

---

## 3. 바뀌는 계약

### #state: 없음
State에는 `created_by_review`도 출처도 없다.

### #nodes: 없음
노드의 의존과 `NODE_WRITES`는 바뀌지 않는다. register 노드는 `register_part`의 결과만 본다. 롤백 `data`의 키가 하나 늘어도 노드 코드는 바뀌지 않는다.

### #issues: 이슈 코드 없음. data 키 하나
- `part_no_collision`(D-b가 아닌 소유 불일치 경로): `data`에 `record_origin`을 더한다. 시드 번호면 `{"part_no": …, "created_by_review": null, "record_origin": "seed"}`다.
- 메시지 문구(`issues.py:90`)는 `{part_no}`만 쓰므로 바뀌지 않는다. `IssueView.data`는 `dict | None`이라 스키마도 그대로다.

### #contract: `PartView`
```python
PartOrigin = Literal["review", "seed", "import"]   # origin.ORIGINS와 같다(테스트로 고정)

class PartView(ContractModel):
    ...
    created_at: str
    created_by_review: str | None   # 지금: str(null을 ""로 보냄). 시드·들여온 품목은 None
    origin: PartOrigin              # 새 필드, non-null(D10)
```
- `api/views.py:108`: `created_by_review`를 그대로 넘기고(`or ""` 제거), `origin = detail["record_origin"]`을 넘긴다.
- 이전 전 데이터는 오류로 알린다.
  - `views.part_view`가 `detail["record_origin"] is None`이면 `ProvenanceMissing(part_no)`를 낸다. 서버는 출처를 추정하지 않는다.
  - `routes_parts.get_part`(A-09)가 이 예외를 다음으로 바꾼다.
    ```python
    ApiException(409, "PROVENANCE_MISSING",
                 "부품 출처 기록이 없습니다. 관리자가 `registry migrate parts --apply`를 실행해야 합니다",
                 {"part_no": part_no, "command": "registry migrate parts --apply"})
    ```
  - 라우트는 예외를 응답 형식으로 바꾸기만 하고 판단하지 않는다. 형식은 기존 `ApiError`이고, 409는 이미 `ERROR_RESPONSES`에 있어 OpenAPI 응답 목록이 바뀌지 않는다.
  - 코드 이름은 기존 API 오류 코드의 대문자 관례를 따른다(이슈 코드의 소문자와 다른 어휘). PRD #web-api 오류 표는 U6가 고친다.
  - A-10 내보내기(`_detail` → `part_export`), A-08 목록, A-15 클래스 트리는 출처를 읽지 않으므로 이전 전에도 200이다. 저장소 `get_part_detail`이 예외를 내지 않고 값을 그대로 주기 때문이다.
  - 웹은 기존 오류 표시(`PartDetail`의 `ErrorBanner`가 서버 `message`를 보여 줌)를 쓴다. 새 화면 분기는 없다.
- 경로: `contracts.py` → `uv run registry contracts export` → `pnpm --dir web gen:types`. `contract.gen.ts`의 차이는 **`PartView`의 두 줄뿐**이어야 한다(다르면 결함).
- 예시: `contract_examples.py:365`. U3가 `"origin": "seed"`를 더하고, U5가 `"created_by_review": None`으로 바꾼다. `contracts/examples/PartView.p00000000001.json`을 다시 만든다.
- 웹(`web/src` 전수 조사 결과 `created_by_review`를 읽는 곳은 `PartsPage.tsx:257` 하나): 문구를 `origin` 값으로 고른다. `{ seed: '초기 등록 데이터', import: '들여온 데이터' }[p.origin ?? '']`이고, 그 밖(`review`·null)은 '연결된 문서가 없습니다'다. 판단이 아니라 서버 값의 문구 표다(245행의 `source` 문구 표와 같은 방식). `SupplierPartSource`와 245행은 바뀌지 않는다.

### #storage: 컴파일 예약 키 하나
PRD 826행의 예약 키 목록에 `record_origin`을 더한다(D16). 온톨로지 속성 이름으로 `record_origin`을 쓸 수 없게 된다. 온톨로지 속성은 camelCase이므로 실제로 부딪히지 않는다.

### #neo4j

| 대상 | 전 | 후 |
|---|---|---|
| `:Part` | `{part_no, created_at, updated_at, created_by_review, blocking_key, <속성값>}`. 시드는 `created_by_review='seed'` | `{part_no, created_at, updated_at, record_origin, created_by_review?, blocking_key, <속성값>}`. `record_origin`은 `ON CREATE`로만 쓴다. `created_by_review`는 `record_origin=review`일 때만 있다(ULID) |
| `REFERS_TO` | `{source, review_id}`, MERGE할 때마다 SET(덮어씀). 시드는 `review_id='seed'` | `{source, review_id?}`, `ON CREATE SET`만(D9). `source=seed`면 `review_id`가 없다 |
| `:PartReservation` | CR-001 그대로 | 그대로(출처 상수의 모듈만 옮김) |
| 고유 제약·인덱스 | — | 추가 없음. `record_origin`으로 거르는 쿼리는 reconcile(운영 도구)뿐이고 지금도 `:Part` 전체를 훑는다. 규모가 커지면 일반 인덱스를 검토한다 |

**불변식**(Community에는 속성 값 제약이 없으므로 코드와 reconcile이 지킨다):
- P1: 이전이 끝난 DB에서 모든 `:Part`의 `record_origin ∈ ORIGINS`(검사 6)
- P2: `record_origin=review` ⇔ `created_by_review`가 ULID다. `seed`·`import`면 `created_by_review`가 없다(검사 7)
- P3: `REFERS_TO.source ∈ {input, document}` ⇔ `review_id`가 ULID다. `source=seed`면 `review_id`가 없다(migrate dry run이 보고)
- P4: `REFERS_TO`의 `source`·`review_id`는 처음 연결한 쪽의 값이다(D9)
- P5: 현재 형식의 `:Part`라면 같은 번호의 `used` 예약 출처가 `record_origin`과 같다. `review`면 그 예약의 `review_id`가 `created_by_review`와 같다. 정상 경로가 보장한다(T0와 seed load는 같은 트랜잭션, T3과 신규 등록도 같은 트랜잭션). reconcile 검사 8이 보고한다(D15)

**쿼리 변경**(모두 `product_queries.py`, 상수 + 파라미터 바인딩, 원칙 12):

```cypher
-- UPSERT_PART: 출처를 처음 만들 때만 쓰고, 소유 확인용으로 둘 다 돌려준다
MERGE (p:Part {part_no: $part_no})
ON CREATE SET p.created_at = datetime(), p.created_by_review = $review_id, p.record_origin = $origin
...
RETURN p.created_by_review AS created_by_review, p.record_origin AS record_origin

-- LINK_SUPPLIER_PART: 처음 연결한 쪽만 기록(D9)
FOREACH (_ IN CASE WHEN size(taken) = 0 THEN [1] ELSE [] END |
  MERGE (sp)-[r:REFERS_TO]->(p)
  ON CREATE SET r.source = $source, r.review_id = $review_id)

-- PARTS_CREATED_BY_REVIEW(reconcile): 'seed' 리터럴 없이 출처로
MATCH (p:Part) WHERE p.record_origin = $review_origin
RETURN p.part_no AS part_no, p.created_by_review AS review_id ORDER BY part_no

-- GET_PART_DETAIL: 반환에 p.record_origin AS record_origin 추가
```

### null 비교 지점 전수(D4)

| # | 위치 | 지금 | null(시드·들여옴)일 때 | 판정 | 이 CR |
|---|---|---|---|---|---|
| 1 | `product_repo.py:335` `_create`의 소유 확인 | Python `created["created_by_review"] != r.review_id` | `None != ULID` → 참 → `part_no_collision` 롤백 | **안전** | 유지. `data.record_origin` 추가(D5). 테스트 N1·N2 |
| 2 | `memory_product_repo.py:216` 같은 확인 | Python `existing.created_by_review != r.review_id` | 같음 | **안전** | 유지. 테스트 N1 |
| 3 | `product_queries.py:245` `PARTS_CREATED_BY_REVIEW` | `IS NOT NULL AND <> 'seed'` | `IS NOT NULL`이 먼저 걸러 결과는 맞다. 하지만 `<>` 꼴이고 리터럴이다 | 안전하지만 규칙 위반 | `record_origin = $review_origin`(D6) |
| 4 | `memory_product_repo.py:165` `parts_created_by_review` | Python `p.created_by_review != SEED_REVIEW` | U5 뒤 시드가 `None`이면 `None != "seed"` → 참 → **시드가 reconcile 대상에 들어간다** | **U5에서 위험**(Python 쪽 반대 함정) | `p.record_origin == ORIGIN_REVIEW`로(U2). 테스트 N3 |
| 5 | `reservation_migration.py:45` T9 `p.created_by_review = r.review_id` | `=` 비교. `r.review_id IS NOT NULL`로 거른 뒤 | 시드 `:Part`(null)는 매치되지 않는다 → used로 바꾸지 않음. 의도와 같다 | 안전 | 유지 |
| 6 | `LINK_SUPPLIER_PART` 점유 확인 `other <> p` | 노드 비교 | `OPTIONAL MATCH`가 없으면 `other`가 null이고, `collect`가 null을 빼서 `taken=[]` | 안전(속성이 아니라 노드) | 유지. 쓰기만 `ON CREATE`(D9) |
| 7 | `ALREADY_REGISTERED` | `doc_id`·`part_no` 매치 | 출처·소유 속성을 보지 않는다 | 해당 없음 | 유지 |
| 8 | `TAKE_DEDUPE_LOCK` | `key` 매치 | 해당 없음 | 해당 없음 | 유지 |
| 9 | 예약 쿼리(`GET_REVIEW_RESERVATION`, `VOID_ACTIVE_RESERVATION`, `MARK_RESERVATION_USED`, `HAS_ISSUED_RESERVATIONS`, `MERGE_SEED_RESERVATION`, `reservation_audit.REVIEW_RESERVATIONS`) | `coalesce(r.origin, $review_origin) = $review_origin`, `review_id` 매치 | 시드 예약(`review_id` null)은 `{review_id: $review_id}` 매치에 걸리지 않는다 | 안전 | 유지 |
| 10 | `ontology/loader.py:229-232` seed load의 `UPSERT_PART` 반환 | `record is None`만 본다(클래스 없음) | 소유 확인이 없다 | **결함 아님, 빈틈** | 반환된 `record_origin`이 `seed`가 아니면 `SeedError`(D7). 테스트 N5 |
| 11 | `_PART_FILTER`(목록 검색)의 `NOT k IN $meta`, `_view`, `eval_db.db_fingerprint` | `RESERVED_KEYS`로 메타를 뺀다 | 새 속성 `record_origin`이 예약 키에 없으면 값처럼 새어 나간다 | U1에서 먼저 막음 | D16. 테스트 N6 |
| 12 | `api/views.py:108` | `detail["created_by_review"] or ""` | null을 `""`로 숨긴다 | 표지값 | `str \| None` 그대로(D10) |
| 13 | 테스트 단언 `WHERE p.created_by_review <> 'seed'`(`test_register_neo4j.py` 다섯 곳) | 시드가 null이 되어도 null이 빠져 개수는 같다 | 결과는 맞지만 규칙 위반 꼴이다. `== 0` 단언은 null 소유자 버그를 숨긴다 | — | 7절 '기대값' 표(U5) |
| 14 | `ontology/loader.py:256` 시드 예약 충돌 확인 | Python `record["origin"] != ORIGIN_SEED`. `MERGE_SEED_RESERVATION`이 `coalesce(r.origin, $review_origin)`을 돌려준다 | 돌려주는 값이 null이 될 수 없다(이전 데이터는 `review`로 바뀜) → 충돌로 판정 | 안전 | 유지. D7의 새 확인도 같은 꼴(Python `record["record_origin"] != ORIGIN_SEED`, None이면 이전 안내 메시지)로 둔다 |
| 15 | `service.py:279-283` `_reconcile_registrations` | `ops.get_review_task(row["review_id"])` | `review` 출처인데 `created_by_review`가 null인 행(P2 위반)이 오면 `get_review_task(None)` → unknown으로 보고. 검사 7a와 이중 보고된다 | 이중 보고 | `review_id`가 None인 행은 건너뛰고 검사 7a에 맡긴다(U4). 테스트: 그런 행 하나가 unknown에 없고 7a에만 있다 |
| 16 | `registry_audit.PARTS_WITHOUT_USED_RESERVATION`, `FIRST_FREE_PART_NO` | `part_no`·`status`로만 매치(`NOT EXISTS { … {part_no, status: 'used'} }`) | 출처·소유 속성을 읽지 않는다 | 해당 없음 | 유지. `NOT EXISTS`는 D4 정적 검사의 대상 꼴이 아니다 |

probe 기록(버리는 테스트 컨테이너, 2026-11-01): 시드 `:Part`를 `review_id=None`으로 `UPSERT_PART`하면 `created_by_review` 속성이 생기지 않는다. 같은 번호로 다른 ULID의 `UPSERT_PART`를 하면 `created_by_review=None`이 돌아오고, Python 비교는 참(롤백)이다. `PARTS_CREATED_BY_REVIEW`(현행)는 그 시드를 돌려주지 않는다. `RETURN null <> 'seed'`는 null이다.

### Protocol
- `ProductRepo`: 시그니처는 바뀌지 않는다.
  - `get_part_detail` 반환 dict에 `record_origin: str | None`이 더해진다. None은 이전 전 데이터이고, 저장소는 추정하지 않고 그대로 준다. 오류로 바꾸는 것은 API 층(D10)이다. 반환값 None은 지금처럼 '품목 없음'(404)이다.
  - `parts_created_by_review`의 뜻은 '`record_origin=review`인 품목'이 된다(docstring).
  - 두 구현 모두 바꾼다. InMemory는 `_Part.record_origin`이 필수라 None이 나오지 않는다.
- `ReservationAudit` → **`RegistryAudit`**(`stores/reservation_audit.py` → `stores/registry_audit.py`, D15).
  - 기존 두 메서드는 이름과 동작 그대로 옮긴다. `part_provenance() -> list[PartProvenanceRow]`를 더한다.
  - `PartProvenanceRow(part_no, record_origin, created_by_review, has_used, used_origin, used_review_id)`, 품번순.
    - `has_used`: 같은 번호에 `used` 예약이 있는가. 뒤의 둘은 그 예약의 값이다.
    - 이전 데이터라 `origin`이 없는 예약은 CR-001처럼 `review`로 본다. 이 해석은 Cypher가 아니라 Python 행 변환에서 `ORIGIN_REVIEW`로 한다(D4).
  - Neo4j 읽기:
    ```cypher
    MATCH (p:Part)
    OPTIONAL MATCH (r:PartReservation {part_no: p.part_no, status: 'used'})
    RETURN p.part_no AS part_no, p.record_origin AS record_origin, p.created_by_review AS created_by_review,
           r IS NOT NULL AS has_used, r.origin AS used_origin, r.review_id AS used_review_id
    ORDER BY part_no
    ```
    `part_no` 고유 제약 때문에 예약은 번호마다 최대 하나다.
  - 구현 `Neo4jRegistryAudit`·`InMemoryRegistryAudit`. 판단은 순수 함수 `audit_provenance(rows, fmt) -> ProvenanceFindings`(검사 6·7·8)다.
    - 검사 8은 현재 형식(`fmt.matches`)이고, 출처가 있고, `used` 예약이 있는 행만 본다.
    - 예약이 없으면 검사 3이, 출처가 없으면 검사 6이 이미 보고하므로 겹쳐 세지 않는다.
  - `ReservationFindings`와 `audit_reservations`는 이름 그대로 둔다(예약 검사 1~5).

### 내부 자료형(`InMemoryProductRepo`)
`_Part`에 `record_origin: str = field(kw_only=True)`를 더한다(**필수 키워드 필드**, 기본값 없음). `kw_only`로 못박아, 위치 인자로 `created_by_review`를 넘기는 기존 호출(`test_reservation_flow.py:254` 등)이 출처 자리에 잘못 들어가지 않게 한다. `created_by_review: str | None`도 기본값을 없앤다(U5).
- 숨은 기본값(`SEED_REVIEW`)이 지금 문제의 원인이었기 때문이다.
- `_Part(...)`를 직접 만드는 테스트 다섯 파일은 U2가 출처를 넘기도록 고친다(7절. 준비 코드이고 기대값이 아니다).

### #ops-db: 없음

### #runtime
- `registry migrate parts [--apply]`(새 하위 명령, D11). `migrate` 그룹 도움말의 순서를 `migrate reservations --apply` → `migrate parts --apply` → `reconcile --apply`로 갱신한다.
- reconcile 출력에 검사 6·7·8을 더한다. 6은 `registry migrate parts --apply`를 안내한다.
- API: A-09·A-10이 이전 전 품목에 409 `PROVENANCE_MISSING`(D10).
- 재시도 정책은 바뀌지 않는다. `SeedError`는 CLI 오류이고 노드 경로에 없다.

### #gold: 없음
gold 기대값에는 `created_by_review`도 출처도 없다.

---

## 4. 쓰기 순서와 멱등성

| 경로 | 쓰기 | 트랜잭션 | 재실행 | dry_run |
|---|---|---|---|---|
| `register`(10) 신규 | DedupeLock → `UPSERT_PART`(`ON CREATE` `record_origin=review`, `created_by_review=ULID`) → Python 소유 확인(1) → 값·개념 → 협력사 품번(`ON CREATE`) → SourceDoc → T3 | Neo4j 하나(현행 순서 그대로) | `ALREADY_REGISTERED` → committed. `ON CREATE`라 출처가 바뀌지 않는다 | 통째로 롤백 |
| `register` 연결 | 대상 확인 → 협력사 품번(`ON CREATE`: 이미 있으면 **출처를 바꾸지 않는다**) → SourceDoc → T4 | Neo4j 하나 | 같음 | 통째로 롤백 |
| seed load | 형식 검사 → `:Sequence` 잠금 → 협력사 → 품목마다 `UPSERT_PART`(`record_origin=seed`, `review_id=null`) → **출처 확인**(D7) → 개념 → 협력사 품번(`source=seed`, `review_id=null`, `ON CREATE`) → T0 | Neo4j 하나. 하나라도 실패하면 전부 롤백 | 같은 결과(멱등) | 해당 없음 |
| `migrate parts --apply` | 아래 5절 | Neo4j 하나 | 대상 없음(0건) | 기본이 dry run |

interrupt 앞 부수 효과는 생기지 않는다. 바뀌는 쓰기는 모두 register 노드와 CLI에 있고, review 노드는 건드리지 않는다.

**D9의 효과**:
- 시드 `HB-0830`을 spec_05가 `confirm_doc_supplier_part_no`로 다시 확인해도 `source=seed`가 남는다.
- 그 확인은 운영 DB `review_action`(`ReviewDecisionIn.confirm_doc_supplier_part_no=true`)과 `:SourceDoc`의 `DESCRIBES`로 추적한다.
- 다른 품번을 가리키는 협력사 품번은 지금처럼 `supplier_part_taken`으로 롤백한다(점유 판단은 바뀌지 않음).

---

## 5. 이전(migration)

### 지금 있는 데이터

| 위치 | 내용 | 처리 |
|---|---|---|
| 평가용 Neo4j | 시드 `created_by_review='seed'`, `REFERS_TO.review_id='seed'` | U5 뒤 `registry eval prepare`(지우고 sync + seed)로 새 모양. 이 명령만 쓴다 |
| 개발용 Neo4j(`data/neo4j`) | 독립 조사(opms-db, 읽기 전용 실측): `:Part.created_by_review` 값은 `'seed'` 15건, ULID 1건, null 0건이다. `REFERS_TO (source, review_id)`는 `('seed','seed')` 6건이고 검토 건이 만든 관계는 없다(덮어쓴 흔적 없음). CR-001 이전 모양 예약(origin 없음, active)이 1건 있다 | **사용자가 고른다**: ① `registry migrate reservations`(dry run) → `--apply` → `registry migrate parts`(dry run) → `--apply` → `registry reconcile`, 또는 ② CR-001 D-g의 개발 DB 초기화 절차. 에이전트는 개발 DB에 쓰지 않는다(D-g와 같은 원칙). 이미 덮어쓴 `source`는 이전으로 되살릴 수 없다(아래) |
| 운영 DB, 체크포인트 | 'seed' 없음 | 없음(D12) |
| `data/demo_seed/`·`data/samples/`(미추적) | 시드 YAML뿐이고 `created_by_review`가 없다 | 범위 밖(CR-001 D-h). seed load가 새 모양으로 쓴다 |

### `registry migrate parts`(새 모듈 `src/registry/stores/part_migration.py`)
기본은 dry run이고 아무것도 쓰지 않는다. `--apply`면 한 쓰기 트랜잭션에서 **다시 읽고 분류한 뒤** 쓴다. `migrate reservations`처럼 계획과 적용 사이의 변화를 피한다.

1. **읽기**: `MATCH (p:Part) WHERE p.record_origin IS NULL RETURN p.part_no, p.created_by_review`. 분류는 Cypher가 아니라 Python이 한다(D4: Cypher에서 `<>`를 쓰지 않는다).
   - `== LEGACY_SEED_REVIEW_ID`(`'seed'`) → **seed**
   - ULID로 해석된다(`python-ulid`, 이미 의존성) → **review**
   - 그 밖(null, `rv-0001` 같은 C1 이전 표시 번호, 테스트용 `R-other`) → **unknown**. 쓰지 않고 보고만 한다. 사람이 판단한다
2. **seed 적용**: `UNWIND $part_nos AS no MATCH (p:Part {part_no: no}) WHERE p.record_origin IS NULL SET p.record_origin = $seed_origin, p.migrated_at = datetime() REMOVE p.created_by_review`
3. **review 적용**: 같은 꼴로 `SET p.record_origin = $review_origin, p.migrated_at = datetime()`(`created_by_review`는 그대로)
4. **`REFERS_TO`**: `MATCH (:SupplierPart)-[r:REFERS_TO]->(p:Part) WHERE r.review_id = $legacy_seed RETURN …`. Python으로 나눈다.
   - `source == SEED_SOURCE`면 `REMOVE r.review_id`
   - 다르면(불일치) 보고만 한다
5. 결과 보고: seed n건, review n건, unknown 목록, `REFERS_TO` 정리 n건, 불일치 목록. 다시 돌리면 모두 0이고 unknown만 남는다(unknown은 검사 6이 계속 보고한다).

**되살릴 수 없는 것**: 이미 덮어쓴 `REFERS_TO.source`(시드 → `document`)는 그래프에 이전 값이 남아 있지 않다. 개발 DB 실측에는 덮어쓴 관계가 없다. 시드 파일과 대조해 되살리는 기능은 만들지 않는다. 시드 파일을 읽으려면 스냅샷이 필요하고, 개발 DB에만 있는 일이다. 개발 DB를 정확히 하려면 초기화(②)를 권한다. DECISIONS에 안내로 적는다.

### seed load와 eval prepare
- seed load는 새 모양(`record_origin=seed`, `created_by_review` 없음, `REFERS_TO.review_id` 없음)으로 쓴다.
- 이전 전 DB에서 seed load를 다시 돌리면 D7 때문에 `SeedError`('출처 기록이 없다. `registry migrate parts --apply` 먼저')다. 조용히 덮어쓰지 않는다.
- `eval prepare`는 비운 뒤 적재하므로 항상 새 모양이다. 평가 DB 지문은 `record_origin`이 예약 키라서 바뀌지 않는다(D16).

### 평가 DB 절차(U5 뒤 한 번)
`docker compose up -d neo4j-eval` → `uv run registry eval prepare` → `uv run registry reconcile`(검사 1~8 보고 0건)

---

## 6. ERP·MES 확장성

### 기존 품번 들여오기(나중, `record_origin=import`. 이번에는 만들지 않는다)
이 모델 위에서 들여오기가 들어올 방향:
- **`:Part`**: `record_origin=import`, `created_by_review` 없음. 들여오기 한 번을 가리키는 키는 ULID `import_batch_id`(운영 DB의 들여오기 기록과 잇는 저장소 간 키, 원칙 13)로, `ON CREATE`로만 쓴다.
- **협력사 품번**: `REFERS_TO {source: 'import', import_batch_id}`. 그때 `SupplierPartSource`에 `import`를 더한다(D8).
- **예약**: 현재 형식에 맞는 번호면 `origin=import`인 `used` 예약을 같은 트랜잭션에서 만든다(T0와 같은 꼴). 다른 형식이면 예약 없이 들인다. 접두어가 겹칠 때의 규칙은 CR-001 6절처럼 **그때 정한다**.
- **이 CR이 막지 않는 근거**:
  - 등록의 소유 확인(D5)은 들여온 품목(null)에도 시드처럼 롤백한다.
  - seed load는 출처가 `seed`가 아닌 품목을 덮어쓰지 않는다(D7).
  - reconcile 검사 7은 `import`를 이미 안다(P2).
  - `REFERS_TO`는 처음 연결한 쪽을 지킨다(D9).
- **다시 들여오기의 멱등**: `MERGE (p:Part {part_no})` 뒤 `record_origin`이 `import`이고 `import_batch_id`가 같은지 확인한다. 다르면 쓰지 않는다(D7과 같은 모양).

### outbox(CR-001 6절)
등록 이벤트 대상은 `record_origin=review`인 신규 등록과 연결이다. 시드와 들여온 품목은 `record_origin`으로 바로 뺄 수 있다(지금은 예약의 `origin`을 거쳐야 한다).

### 리비전(CR-001 D-e)
PRD 2129행의 '시드 품목은 rev 1의 요청자를 "seed"로 둔다'를 '요청자 없음(null), 출처는 `record_origin`'으로 바꾼다(U6). 같은 표지값 문제를 미래 설계에 남기지 않는다.
- PRD 2137행 `(:Product {… created_by_review …})`(확장)에도 같은 규칙(`record_origin`, `created_by_review`는 review일 때만)을 적는다.

### MES
영향 없음. 품번과 출처는 MES가 받아 가는 값을 바꾸지 않는다.

---

## 7. 테스트와 완료 기준

### 단위(Neo4j 없이)
- **N1(지시 A)**: 시드 번호(`P-00000000001`)로 신규 `register_part`를 시도하면 `rolled_back`, `part_no_collision`이다.
  - `data`는 `{"part_no": …, "created_by_review": None, "record_origin": "seed"}`다.
  - 시드 값, 협력사 품번, SourceDoc, 예약 상태는 그대로다(`InMemoryProductRepo`).
  - R2 때문에 정상 예약은 이 번호를 내지 않으므로, 요청을 직접 만든다.
- **N3**: `parts_created_by_review`는 `record_origin=review`만 돌려준다. 시드의 `created_by_review`가 `None`이어도 빠진다(1절 표 4의 반대 함정). 두 구현이 같은 결과를 내는지도 본다(Neo4j 판은 아래 '두 구현 비교'). 비교 데이터는 시드, 검토 건 품목, `created_by_review`가 null인 `review` 품목(P2 위반, 손으로 만듦)이다. 지금은 Neo4j 판이 null을 빼고 InMemory 판(`:165`)은 넣어서 결과가 갈린다(독립 조사 B3·B4).
- **N4(지시 B)**: 시드 협력사 품번을 다른 검토 건이 같은 품번에 다시 연결해도 `source=seed`, `review_id`는 처음 값이다. 같은 검토 건이 다시 실행해도 같다.
- **N6**: `record_origin`은 `RESERVED_KEYS`에 있다. `get_part`·`find_candidates`·`list_parts`의 `values`에 나오지 않고, 목록 검색 `q="seed"`가 시드를 걸지 않는다. 컴파일 검사가 `record_origin`이라는 속성을 거부한다(`test_compile.py` 예약 키 행에 추가).
- **origin 모듈**: `ORIGINS == ("review", "seed", "import")`, `check_origin` 거부. 이 검사는 `test_part_no.py`에서 새 `tests/unit/test_origin.py`로 옮긴다. `contracts.PartOrigin`의 값이 `ORIGINS`와 같다(`test_contracts.py`).
- **D4 정적 검사**(새 `tests/unit/test_query_null_safety.py`):
  - 대상은 `product_queries`, `reservation_audit`(U4부터 `registry_audit`), `reservation_migration`, `part_migration`, `eval_db`, `ontology.queries`의 모듈 수준 문자열 상수다.
  - 금지 꼴(속성 `P` = `created_by_review|review_id|origin|record_origin|source`). 아래 정규식에 걸리는 것이 하나도 없어야 한다.
    - `<>` 비교: `\.(P)\s*<>`
    - 부정 같음: `NOT\s+\w+\.(P)\s*=`
    - 부정 포함: `NOT\s+\w+\.(P)\s+IN\b`
    - 괄호 부정: `NOT\s*\(\s*\w+\.(P)\s*=`
    - 세 부정 꼴은 모두 null에서 null(거짓)이 되어 '아님'을 통과시키지 못한다.
  - 실패 메시지에 D4와 `IS NULL`·`coalesce` 사용법을 보인다.
- **reconcile 판단**(`audit_provenance`, 순수 함수). 행마다 하나씩 쓴다.
  - 출처 없음 → 검사 6
  - 검사 7a(U4): `review`인데 `created_by_review`가 없음. 검사 7b(U5): `seed`·`import`인데 `created_by_review`가 있음. `created_by_review`가 ULID 꼴이 아닌 `review`(`R1`)는 7에 걸리지 않는다
  - 검사 8: 현재 형식이고 `used` 예약 출처가 다름(`seed` 품목인데 예약 `review` 등), 또는 `review`인데 예약 `review_id`가 `created_by_review`와 다름. 이전 데이터 예약(`origin` 없음)은 `review`로 비교한다. InMemory 판은 시드 예약(`seed_reservations`)도 읽는다(시드 품목 3건이 검사 8을 통과하는 것으로 확인)
  - 겹쳐 세지 않음: 예약이 없거나 다른 접두어 품번이면 검사 8에서 빠진다(검사 3의 몫)
  - 정상 → 0건
- **`ProvenanceMissing`**: `views.part_view`가 `record_origin=None`인 상세 dict에 이 예외를 낸다. 저장소 `get_part_detail`은 예외 없이 `record_origin: None`을 돌려준다(두 구현 비교 테스트가 Neo4j 판을 본다).
- **API**(`tests/unit/test_api.py`): 가짜 저장소가 `record_origin=None`인 상세를 돌려주면 A-09가 409를 낸다. 본문은 `ApiError` 형식이고 `code="PROVENANCE_MISSING"`, `details.command="registry migrate parts --apply"`다. 같은 품목의 A-10(내보내기)·A-08(목록)은 200이다. 없는 품번은 지금처럼 404다.
- **이름 변경**: `registry_audit`에서 `RegistryAudit`·`Neo4jRegistryAudit`·`InMemoryRegistryAudit`를 가져올 수 있다. 옛 모듈 `reservation_audit`는 남지 않는다(`importlib.util.find_spec`가 None). 기존 reconcile 검사 1~5 테스트는 import 줄만 바뀌고 그대로 통과한다.
- **migrate 분류**(순수 함수): `'seed'` → seed, ULID → review, null·`rv-0001`·`R-other` → unknown. `REFERS_TO`는 `source=seed`면 정리, 아니면 불일치로 나눈다.
- **D7**: InMemory `from_seed`는 처음부터 새 모양이므로 해당 없음. Neo4j 판에서 확인한다.

### Neo4j(`@pytest.mark.neo4j`, testcontainers)
- **N2(지시 A)**: N1의 Neo4j 판. `UPSERT_PART`의 `SET p += $values`가 확인보다 앞이어도 롤백 뒤 시드 값이 그대로임을 단언한다.
- **N4-e2e(지시 B, 독립 조사 R1)**:
  - `test_spec05_document_supplier_part` 끝에 단언을 **더한다**: `HB0830`의 `REFERS_TO`가 1개이고 `source='seed'`, `review_id`가 처음 값이다(U2에서는 `'seed'`, U5부터는 없음). 기존 단언은 그대로 둔다.
  - 이어서 seed load를 다시 돌려도 같은 값이다(왕복 ② 없음). 같은 협력사 품번을 두 번째 검토 건이 같은 품번에 연결해도 같은 값이다(③ 없음). 이 둘은 새 테스트로 더한다.
- **N5**: seed load
  - 새 모양: `record_origin='seed'`, `created_by_review` 없음, `REFERS_TO.source='seed'`, `review_id` 없음. 다시 적재해도 같다.
  - 같은 번호에 `record_origin=review`인 `:Part`가 있으면 `SeedError`이고 아무것도 쓰지 않는다.
  - 출처 없는 `:Part`(이전 전)가 있으면 `SeedError`이고, 메시지에 `migrate parts`가 있다.
- **두 구현 비교**: 기존 `test_part_detail_suppliers_counts_match_memory`(`test_product_web_neo4j.py:64`)는 상세 dict 전체를 비교한다(`created_at`만 뺌). 그래서 U2는 `record_origin`을 **두 구현에 함께** 넣어야 이 테스트가 깨지지 않는다. 여기에 연결 흐름(N4) 뒤 비교를 더한다. 지금 비교는 시드 직후만 본다.
- **migrate parts**:
  - 준비 데이터: 이전 모양(`'seed'` `:Part`, ULID `:Part`, `rv-0001` `:Part`, `REFERS_TO.review_id='seed'`, 불일치 `REFERS_TO`)
  - dry run은 목록만 내고 아무것도 쓰지 않는다
  - `--apply` 뒤 P1·P2·P3을 만족한다(unknown 제외). 두 번째 실행은 0건이다
- **reconcile**: 이전 모양 `:Part`가 있으면 검사 6이 보고하고, `migrate parts --apply` 뒤 0건이다. P2 위반을 손으로 만들면 검사 7이 보고한다. P5 위반을 손으로 만들면 검사 8이 보고한다: 시드 `:Part`의 used 예약을 `origin=review`로 바꾼 경우, 검토 건 `:Part`의 used 예약 `review_id`를 다른 값으로 바꾼 경우. 정상 흐름(seed load, 신규 등록, 연결) 뒤에는 6·7·8 모두 0건이다.
- **이전 전 품목(Neo4j)**: 출처 없는 `:Part`를 손으로 만들면 `get_part_detail`은 `record_origin: None`을 돌려준다(U2). 같은 DB의 API(`test_api_neo4j.py`, U3)는 A-09가 409 `PROVENANCE_MISSING`이고 A-10·A-08은 200이다. `migrate parts --apply` 뒤에는 `get_part_detail`이 `record_origin`을 돌려준다(`test_migrate_parts.py`, U4). U3와 U4가 병렬이라 API와 이전을 한 테스트에 묶지 않는다.
- 코드: 위 Neo4j 테스트는 새 `tests/integration/test_provenance_neo4j.py`·`test_migrate_parts.py`에 두고, N4-e2e만 `test_register_neo4j.py`에 더한다.

### 웹
- 새 `web/src/test/parts.test.tsx`(기존 `appStub`·`fetchStub`): `PartView`의 `origin='seed'`이고 문서 0건이면 '초기 등록 데이터'다. `origin='review'`면 '연결된 문서가 없습니다'다. A-09가 409 `PROVENANCE_MISSING`이면 `ErrorBanner`가 서버 `message`를 보여 준다(새 분기 없이 기존 오류 표시). `contract.test.ts`(예시 스키마 검사)는 다시 만든 예시로 통과한다.

### 기대값·준비 코드 변경 목록(승인된 사양 변경)
근거: D3·D9·D10(이 CR의 결정). 테스트를 통과시키려는 수정이 아니다. DECISIONS에 같은 근거로 적는다.

| 파일 | 바뀌는 것 | 종류 | 단위 |
|---|---|---|---|
| `tests/integration/test_seed_load.py:55` | `"by": "seed"` → `None`, `record_origin='seed'` 단언 추가 | 기대값(D3) | U5 |
| `tests/integration/test_register_neo4j.py:198·243·357·399·478` | `WHERE p.created_by_review <> 'seed'` 단언을 바꾼다(독립 조사 R5). `== 0` 세 곳(198·243·399)은 `<>`를 쓰면 null 소유자 버그를 숨기므로, 리터럴 없는 전체 수 비교 `count(:Part) == 시드 수`로 바꾼다. `== 1` 두 곳(357·478)은 `record_origin = 'review' AND created_by_review = $review_id`가 1건이고, 전체 수가 `시드 수 + 1`이다. 두 경우 모두 공통 도우미로 P2 위반(`record_origin='review'`인데 `created_by_review IS NULL`) 0건을 함께 단언한다 | 단언 쿼리(D4) | U5 |
| `tests/integration/test_ontology_sync.py:22` | `INSERT_TEST_PART`를 새 모양(`record_origin: 'seed'`, `created_by_review` 없음)으로 | 준비 코드 | U5 |
| `tests/integration/test_reconcile_reservations.py:111·118·147·149` | 손으로 만드는 `:Part`에 `record_origin`을 넣는다. 111·118은 `seed`, 147은 `review`. 149(`'SOMEONE'`)는 T9 대상이 아님을 보이는 행이라 `review`로 둔다. 검사 1~5의 기대 개수는 그대로다. 149는 예약(`R2`)이 active로 남으면 검사 8 대상이 아니다(검사 3의 몫). 그 테스트가 reconcile을 돌리는 시점에 used 예약이 있으면, `R2 ≠ SOMEONE`으로 검사 8에 한 건 잡힌다. U4는 실제 상태를 확인해 이 행을 기대 개수에 반영하고 그 근거를 테스트 주석에 적는다. 검사 7a에는 걸리지 않는다(`created_by_review` 있음) | 준비 코드(검사 6이 생겨서) | U4. U5에서 111·118의 `created_by_review` 제거 |
| `tests/unit/test_reconcile.py:185·194·204`, `test_reservation_flow.py:254·334`, `test_reservation_states.py:199·290` | `_Part(...)`에 키워드 인자 `record_origin=` 추가(`kw_only`라 위치 인자로는 못 넣는다) | 준비 코드(필수 필드) | U2 |
| `src/registry/contract_examples.py:365` → `contracts/examples/PartView.p00000000001.json` | `"origin": "seed"`(U3), `"created_by_review": None`(U5) | 예시(D10) | U3·U5 |
| `tests/unit/test_part_no.py:131·137` | 출처 검사를 `test_origin.py`로 옮긴다(내용 같음) | 이동(D2) | U1 |
| 바뀌지 않음 | `test_product_web_neo4j.py:68`·`test_api.py:90`(`source: "seed"`), `test_reservation_*`의 예약 `origin: 'seed'`, `test_spec05_document_supplier_part`의 단언, gold 전부 | — | — |

### 완료 기준(cr-002를 test/temp에 머지하기 전)
- 테스트: `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`, `uv run pytest -q`(Docker) 모두 통과
- 웹: `pnpm --dir web typecheck`, `lint`, `test`, `build` 통과. `contract.gen.ts`의 차이는 `PartView`의 `created_by_review`·`origin` 두 줄뿐이다
- reconcile: `uv run registry eval prepare && uv run registry reconcile`의 검사 1~8 보고가 0건
- 표지값 검색: `grep -rnE "SEED_REVIEW|created_by_review[^\n]*'seed'|review_id=SEED" src tests`가 비어 있다(예외: `part_migration.LEGACY_SEED_REVIEW_ID`와 그 테스트)
- 화면: 데모 백엔드 부품 상세에서 시드 품목이 '초기 등록 데이터'로, 새 등록 품목이 문서 링크로 보인다

---

## 8. 구현 분할과 브랜치

### 브랜치
- `test/temp`(0629f4e 이후)에서 통합 브랜치 `cr-002`를 딴다. 단위마다 worktree 브랜치(`cr-002-u1-origin` 등)에서 일하고 `cr-002`로 머지한다.
- `test/temp`에는 U6까지 끝나고 7절 완료 기준을 통과한 `cr-002`만 머지한다.
- 실패 목록 비교는 CR-001 8절 방법 그대로다(기준선 → 머지 후보에서 같은 명령 → 새 실패가 있으면 머지하지 않음).

### 단위

```
U1 출처 모듈·예약 키 ─▶ U2 저장소(출처 쓰기·읽기) ─┬─▶ U3 계약·웹·API ┐
                                                  └─▶ U4 운영 도구 ───┴─▶ U5 값 전환(표지값 제거) ─▶ U6 문서
                                                       (U3 ‖ U4 병렬)
```

| 단위 | 내용 | 파일 | 선행 |
|---|---|---|---|
| U1 출처 모듈·예약 키 | `origin.py`로 옮기기(D2). 가져오는 곳 갱신(동작 변화 없음). `RESERVED_KEYS`에 `record_origin`(D16) | 새 `src/registry/origin.py`, `src/registry/part_no.py`, `src/registry/stores/product_repo.py`·`memory_product_repo.py`·`reservation_audit.py`·`reservation_migration.py`·`product_queries.py`(주석)의 import, `src/registry/ontology/loader.py`(import), `src/registry/ontology/compile.py`, 새 `tests/unit/test_origin.py`, `tests/unit/test_part_no.py`, `tests/unit/test_compile.py` | 없음 |
| U2 저장소 | `UPSERT_PART`의 `$origin`·반환, `LINK_SUPPLIER_PART`의 `ON CREATE`(D9), `PARTS_CREATED_BY_REVIEW`(D6), `GET_PART_DETAIL`, 롤백 `data.record_origin`(D5), seed load의 출처 확인(D7)과 `origin=seed` 전달. **시드의 `created_by_review`·`REFERS_TO.review_id`는 아직 `'seed'`**(D13). InMemory `_Part.record_origin`(필수), `parts_created_by_review`, 상세의 `record_origin`. 출처 없는 품목은 `record_origin: None`을 그대로 돌려줌(D10). D4 정적 검사 | `src/registry/stores/product_queries.py`, `product_repo.py`, `memory_product_repo.py`, `src/registry/ontology/loader.py`(`_write_seed`), 새 `tests/unit/test_query_null_safety.py`, 새 `tests/unit/test_provenance.py`(N1·N3·N4·N6), 새 `tests/integration/test_provenance_neo4j.py`(N2·N5·비교), `tests/integration/test_register_neo4j.py`(N4-e2e: `test_spec05`에 출처 단언 **추가**와 새 테스트. 기존 단언은 바꾸지 않음), `_Part`를 만드는 단위 테스트 세 파일(준비 코드) | U1 |
| U3 계약·웹·API | `PartOrigin`, `PartView.origin`(non-null)·`created_by_review: str \| None`(D10), views(`ProvenanceMissing` 정의와 발생), A-09의 409 `PROVENANCE_MISSING` 변환(A-10·A-08은 그대로), 예시(`origin`), 계약 생성, `PartsPage.tsx` 문구, 웹 테스트 | `src/registry/contracts.py`, `src/registry/contract_examples.py`, `src/registry/api/views.py`, `src/registry/api/routes_parts.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성), `web/src/pages/PartsPage.tsx`, 새 `web/src/test/parts.test.tsx`, `tests/unit/test_contracts.py`, `tests/unit/test_api.py`(`origin` 단언과 409 테스트 추가), `tests/integration/test_api_neo4j.py`(409 테스트 추가) | U2 |
| U4 운영 도구 | `migrate parts`(D11). reconcile 검사 6·7a·8(D15, 7b는 U5). `_reconcile_registrations`에서 `review_id`가 None인 행 건너뛰기(이중 보고 방지, 3절 표 15행). `ReservationAudit` → `RegistryAudit` 이름 변경(파일 `reservation_audit.py` → `registry_audit.py`, 동작 변화 없음)과 `part_provenance`. CLI 출력·도움말 | 새 `src/registry/stores/part_migration.py`, `src/registry/stores/reservation_audit.py` → `registry_audit.py`(`git mv`), `src/registry/context.py`(import·생성 이름만), `src/registry/service.py`, `src/registry/cli.py`, 새 `tests/integration/test_migrate_parts.py`, 새 `tests/unit/test_part_migration.py`, `tests/unit/test_reconcile.py`(새 테스트와 import), `tests/integration/test_reconcile_reservations.py`(준비 코드와 import), import 줄만 바꾸는 `tests/integration/test_register_neo4j.py`·`tests/unit/test_cli_part_no_ops.py`·`tests/unit/test_context.py`·`tests/unit/test_demo_backend.py`, 대상 모듈 이름만 바꾸는 `tests/unit/test_query_null_safety.py`(U2가 만듦) | U2 |
| U5 값 전환 | 시드 `review_id=None`(UPSERT·LINK), reconcile 검사 7b(`seed`·`import`인데 `created_by_review` 있음), `SEED_REVIEW_ID`·`SEED_REVIEW` 삭제, `_Part.created_by_review` 기본값 삭제, 예시 `created_by_review: None`과 다시 생성, 7절 표의 U5 행, `eval prepare` | `src/registry/stores/seed.py`, `src/registry/ontology/loader.py`, `src/registry/stores/memory_product_repo.py`, `src/registry/stores/registry_audit.py`(7b), `tests/unit/test_reconcile.py`(7b 테스트), `src/registry/contract_examples.py`, `contracts/examples/`(생성), `tests/integration/test_seed_load.py`, `test_register_neo4j.py`, `test_ontology_sync.py`, `test_reconcile_reservations.py` | U3, U4 |
| U6 문서 | PRD: 826(예약 키), 869·871·877(#neo4j 표, 불변식 P1~P5), 897(seed load: 출처 확인과 새 모양), 1004·1007(등록 순서 3·4: `record_origin`, `ON CREATE`), 1024~1026(reconcile 검사 6·7·8, `migrate parts`, 운영 순서, `ReservationAudit` → `RegistryAudit` 이름), A-09 `PartView`와 #web-api 오류 표(`PROVENANCE_MISSING` 409), 2129·2137(확장). DECISIONS: 592행 'CR-002 후보'를 결정으로, D1~D16 요약, 사양 변경 근거, 개발 DB 선택지(이전 또는 초기화, 에이전트는 실행하지 않음), 덮어쓴 `source`는 되살릴 수 없다는 안내, 이전 전 DB에 `data/demo_seed/`를 적재해도 D7 때문에 `SeedError`가 난다는 안내(먼저 `migrate parts --apply`) | `docs/PRD.md`, `docs/DECISIONS.md` | U5 |

### 같은 파일을 여러 단위가 고치는 경우(모두 선후가 정해져 겹치지 않는다)
- `memory_product_repo.py`, `ontology/loader.py`: U1(import) → U2 → U5
- `product_repo.py`: U1(import) → U2
- `reservation_audit.py`(U4에서 `registry_audit.py`로): U1(import) → U4(이름 변경, 검사 6·7a·8) → U5(검사 7b)
- 이름 변경과 함께 바뀌는 파일:
  - `context.py`: U4만
  - `tests/unit/test_context.py`·`test_demo_backend.py`·`test_cli_part_no_ops.py`: U4만(import 줄)
  - `tests/unit/test_query_null_safety.py`: U2(새로 만듦) → U4(대상 모듈 이름)
  - `tests/integration/test_register_neo4j.py`: U2(새 테스트와 `test_spec05` 단언) → U4(import 줄) → U5(단언 쿼리)
- `tests/unit/test_reconcile.py`: U2(`_Part` 준비 코드) → U4(새 테스트와 import) → U5(7b 테스트)
- PRD의 `ReservationAudit` 언급은 U6
- `contract_examples.py`·`contracts/examples/`: U3 → U5
- `test_register_neo4j.py`: U2(새 테스트와 `test_spec05` 단언 추가) → U5(단언 쿼리, `test_spec05`의 `review_id` 기대값을 '없음'으로)
- `test_reconcile_reservations.py`: U4(준비 코드에 `record_origin`) → U5(시드 행의 `created_by_review` 제거)

### U3‖U4 접점 고정
U3와 U4는 서로 다른 파일만 고친다.
- 이름 변경(`RegistryAudit`)이 닿는 파일은 `stores/`, `context.py`, `service.py`, `cli.py`와 테스트 일곱 개다(위 U4 행).
- U3의 파일(`contracts.py`, `contract_examples.py`, `api/views.py`, `api/routes_parts.py`, `contracts/`, `web/`, `test_contracts.py`, `test_api.py`, `test_api_neo4j.py`)과 하나도 겹치지 않는다. API 라우트는 `RegistryAudit`를 쓰지 않는다(reconcile은 CLI만 부른다). 그래서 이름 변경이 U3의 import에 닿지 않는다.
- 둘 다 U2가 정한 계약을 읽기만 한다: `get_part_detail`의 `record_origin` 키(None이면 이전 전), `parts_created_by_review`의 뜻. 병렬로 가는 동안 U2의 이 둘(이름, 값, 뜻)은 바꾸지 않는다. `ProvenanceMissing`은 U3 안(`api/views.py`)에서만 정의하고 쓴다. 바꿀 필요가 생기면 멈추고 슈퍼바이저에게 보고한다.

### 단위 사이에 실패가 늘지 않는 이유(D13)
- U1은 동작을 바꾸지 않는다. `record_origin`은 아직 쓰이지 않는 예약 키다.
- U2는 시드의 `created_by_review='seed'`를 그대로 둔다. 그래서 `test_seed_load.py:55`, `test_register_neo4j.py`의 `<> 'seed'` 단언, 계약 예시가 그대로 통과한다.
  - `PARTS_CREATED_BY_REVIEW`를 `record_origin = review`로 바꾸면, 이전 전 데이터는 거기서 빠진다. 하지만 테스트 DB는 모두 새로 만들어지므로 영향이 없다.
  - 손으로 만든 `:Part`(출처 없음)를 쓰는 reconcile 테스트(`test_reconcile_reservations.py`)는 등록 기록 검사에서 지금도 빠져 있다(`'seed'`이거나 T9 전용). 그러니 결과가 같다.
- U3은 `created_by_review` 값을 그대로 넘기므로 화면 예시(`"seed"`)가 U5까지 그대로다.
- U4는 검사 6을 더하면서 자기가 맡은 준비 코드에 출처를 넣는다.
- 검사 7은 두 갈래로 나눈다(A1).
  - U4는 7a(`review`인데 `created_by_review` 없음)만 넣는다.
  - 7b(`seed`·`import`인데 `created_by_review` 있음)를 U4에서 넣으면, U5 전까지 남은 시드의 `'seed'` 값 때문에 두 테스트가 깨진다. 깨지는 테스트는 `test_reconcile_reservations.py:92`(`test_seeded_db_reports_nothing`)와 `test_reconcile.py:86`(`test_seed_and_in_progress_reservation_report_nothing`)이다.
  - 그래서 7b는 값을 null로 바꾸는 U5가 함께 넣는다.
- 검사 8은 U4 시점에도 시드에서 통과한다. 시드 품목은 `record_origin=seed`이고 같은 번호의 `used` 예약도 `origin=seed`다. `seed`면 `review_id`를 비교하지 않는다.
- U5가 값을 바꾸고 기대값을 함께 바꾼다.

---

## 9. 위험과 미결 사항

### 슈퍼바이저 검토 결과(opms-56, 사용자 위임, 2026-11-01)
v1.1 9절의 판단 요청과 미결을 아래처럼 정했다. 전체 구조(D1~D16, null 비교 지점 전수, 구조 먼저·값 나중, `ON CREATE SET`으로 출처 보존)는 승인됐다.
1. 속성 이름 `record_origin`(D1): **승인**. 근거(camelCase 온톨로지 속성과 겹치지 않음)를 그대로 둔다.
2. `PartView.origin`: **non-null로 바꾼다**(D10 수정). 이전 전 품목은 저장소가 `record_origin: None`을 그대로 주고, `views.part_view`가 `ProvenanceMissing`을 내고, A-09가 409 `PROVENANCE_MISSING`로 알린다. A-10·A-08은 출처를 쓰지 않아 이전 전에도 동작한다. `created_by_review: str | None`은 그대로 둔다.
3. 출처 상수를 `origin.py`로 옮기고 다시 내보내지 않음(D2): **승인**.
4. `REFERS_TO` 재확인을 그래프에 남기지 않음(D9): **승인**. 재확인은 `review_action`과 `:SourceDoc`이 기록한다.
5. 이전 전 DB에서 seed load가 `SeedError`(D7): **승인**.
6. 출처 읽기(`part_provenance`): 기능은 **승인**. 이름은 **이 CR에서 넓힌다**(`RegistryAudit`, `registry_audit.py`). 주입 지점은 하나 그대로이고, U4가 맡는다. U3와 겹치지 않음은 8절에 적었다.
7. P5 검사: **넣는다**. reconcile 검사 8(보고만), U4(D15).

### 미결
- `record_origin` 일반 인덱스: 지금 규모에서는 필요 없다.

### 위험
- **이미 덮어쓴 `REFERS_TO.source`**: 개발 DB에서 spec_05류를 연결했다면 시드 출처가 이미 `document`로 바뀌어 있을 수 있고, 이전으로 되살릴 수 없다(5절). 평가 DB는 `eval prepare`로 새로 만든다.
- **null 함정의 재발**: 새 쿼리에 `<>`가 들어오면 D4 정적 검사가 잡는다. Python 쪽 반대 함정(1절 표 4: `None != "seed"`가 참)은 정적 검사로 잡지 못하므로 N3 테스트가 지킨다.
- **C1 이전 표시 번호**: 아주 이전 데이터에 `created_by_review='rv-0001'` 같은 값이 있으면 migrate가 unknown으로 남긴다. 검사 6이 계속 보고한다. 그런 DB는 초기화가 맞다.
- **계약 변경**: `contract.gen.ts`에서 `PartView` 밖의 차이가 나면 멈추고 보고한다.
- **CR-001 후속(번호 미정)**: `record_committed`의 service 층 이동은 이 CR 범위 밖이다. U4는 그 함수를 부르는 코드를 바꾸지 않는다.

---

## 독립 조사 대조

대조 대상: `docs/changes/CR-002-independent-inventory.md`(opms-db, 2026-11-01) 8절 체크리스트.

| # | 체크 항목 | 이 설계서의 결정 | 반영 위치 |
|---|---|---|---|
| 1 | R1: `LINK_SUPPLIER_PART`를 `ON CREATE SET`으로 바꾸는지, 두 구현이 같아지는지 | 바꾼다(처음 값 유지). InMemory는 이미 `setdefault`라 의미가 같아진다. `test_spec05`에 출처 단언을 더하고, seed load 왕복·두 번째 검토 건 연결 테스트를 새로 둔다 | 1절 '기존 결함', 2절 D9, 3절 #neo4j 쿼리, 4절, 7절 N4·N4-e2e·두 구현 비교 |
| 2 | R2·V2: `SupplierPartSource`에서 'seed'를 지울 때의 이전·계약 변경 | **지우지 않는다**. 시드 연결은 `source='seed'`를 유지하고 `review_id`만 없앤다. `PartSupplierRef`는 `review_id`를 노출하지 않는다(`contracts.py:289-293` 확인). 그래서 이 필드의 계약 변경과 500 위험이 없다 | 2절 D8, 3절 #contract, 1절 '전수' 표 |
| 3 | R3: `PartsPage.tsx:257`의 화면 판단을 서버 값으로 옮기는지 | 옮긴다. `PartView.origin`(서버 값, non-null)으로 문구만 고른다. 이전 전 품목은 A-09가 409 `PROVENANCE_MISSING`이다. `views.py:108`의 `or ""`를 없애고 `created_by_review: str \| None`로 바꾼다 | 2절 D10, 3절 #contract, 7절 웹, 8절 U3 |
| 4 | R4: 이전 명령(dry run 기본, 멱등)과 순서 | `registry migrate parts`(dry run 기본, 멱등, 한 트랜잭션, 일반 DB용). 순서는 `migrate reservations --apply` → `migrate parts --apply` → `reconcile --apply` | 2절 D11, 3절 #runtime, 5절 |
| 5 | B1·B2·C3: `created_by_review`(ULID)를 남기는지 | 남긴다. 없애는 것은 `'seed'` 표지값뿐이다. 소유 확인(D5)과 T9의 근거로 쓴다 | 2절 D3·D5, 3절 'null 비교 지점' 1·2·5행 |
| 6 | B3·B4: Neo4j와 InMemory의 null 처리 일치 | 둘 다 `record_origin = review`로 고른다. null을 포함한 데이터로 두 구현이 같은 결과를 내는지 테스트한다 | 2절 D6, 3절 'null 비교 지점' 3·4행, 7절 N3·두 구현 비교 |
| 7 | C7: `origin`을 `:Part` 속성으로 쓰면 `RESERVED_KEYS`·지문 반영 | 이름은 `record_origin`(D1, 온톨로지 camelCase와 충돌 방지)이고 U1에서 `RESERVED_KEYS`에 먼저 넣는다. `eval_db` 지문은 그대로다 | 2절 D1·D16, 3절 #storage, 'null 비교 지점' 11행, 7절 N6, 8절 U1 |
| 8 | W12: 품목 출처와 예약 출처의 어휘, 'seed' 상수 세 벌 | 한 어휘(`ORIGINS`)를 새 모듈 `origin.py`로 옮긴다. `SEED_REVIEW_ID`·`SEED_REVIEW`는 지운다. `SEED_SOURCE`는 `source` 어휘라서 남긴다 | 2절 D2, 8절 U1·U5 |
| 9 | R5: 테스트의 `<> 'seed'` 다섯 곳, `== 0` 단언이 null 버그를 숨기지 않게 | `== 0` 세 곳은 전체 수 비교로, `== 1` 두 곳은 `record_origin`·`created_by_review` 일치 + 전체 수로 바꾼다. P2 위반 0건을 함께 단언한다. 새 쿼리의 `<>`는 정적 검사가 막는다 | 2절 D4, 7절 '기대값' 표, D4 정적 검사 |
| 10 | R6: seed load가 출처가 seed가 아닌 `:Part`에 쓰지 않는 검사 | 막는다. `UPSERT_PART`가 돌려준 `record_origin`이 `seed`가 아니면 `SeedError`이고 전부 롤백한다. 출처가 없으면(이전 전) `migrate parts`를 안내한다 | 2절 D7, 3절 'null 비교 지점' 10행, 4절, 5절, 7절 N5 |

독립 조사의 나머지 사실도 대조했다.
- 운영 DB에는 `'seed'` 열이 없고, 연결점은 reconcile 조인 하나다 → D12, 1절 표
- `DuplicateView.supplier_part_source`는 다른 개념이다 → 이 CR에서 바꾸지 않는다
- `web/preview/react-mockup.html`은 빌드 밖의 보존본이다 → 바꾸지 않는다

---

## 변경 이력
- **v1**(2026-11-01): 초안. 슈퍼바이저의 사전 조사 A(null 함정)·B(출처 덮어쓰기)를 반영했다. B는 버리는 테스트 컨테이너에서 실제로 덮어쓰는 것을 확인했다
- **v1.1**(2026-11-01): 독립 조사(`CR-002-independent-inventory.md`)를 반영했다
  - R1: D9 근거에 왕복·나중 건 우선을 더했다. `test_spec05`에 출처 단언 추가
  - R4: 이전 순서를 하나로 고정하고(D11), 개발 DB 실측을 넣었다(5절)
  - R5: `== 0` 단언 교체 방법, 두 구현 비교 테스트(7절)
  - B1·C3: `created_by_review`(ULID)를 남기는 근거(D3)
  - W12: 상수 세 벌 정리(D2)
  - 끝에 '독립 조사 대조' 표를 더했다
- **v2**(2026-11-01): 승인본
  - 슈퍼바이저 결정 반영:
    - 9-2: `PartView.origin`을 non-null로. 이전 전 품목은 `views`가 `ProvenanceMissing`을 내고 A-09가 409 `PROVENANCE_MISSING`(D10, 3절, 7절)
    - 9-6: `ReservationAudit` → `RegistryAudit`, 파일 `registry_audit.py`(D15, 3절, 8절 U4)
    - 9-7: reconcile 검사 8(P5) 추가(D15, 3절 불변식, 7절, U4)
    - 9-1·9-3·9-4·9-5: 승인 그대로(9절)
  - opms-db 대조 반영:
    - A1: 검사 7을 7a(U4)·7b(U5)로 나누고, ULID 형식 검사를 뺐다(D15, 8절 '실패가 늘지 않는 이유')
    - A2: 이름 변경과 함께 바뀌는 파일을 U4 행과 '같은 파일' 절에 적었다
    - A3: 예외는 `views`, 변환은 `routes_parts`. A-10·A-08은 그대로이고, 웹 테스트는 409 케이스로
    - A4: 검사 8의 범위 ①②③과 InMemory의 시드 예약 읽기. `test_reconcile_reservations.py:149` 반영
    - B: null 비교 표 14~16행, `_reconcile_registrations`의 None 행 건너뛰기, D4 정적 검사의 부정 꼴 두 개 추가
    - C: 기존 상세 비교 테스트(`test_product_web_neo4j.py:64`)를 두 구현 비교에 명시
    - D: `_Part.record_origin`은 `field(kw_only=True)`. '같은 파일'에 `test_reconcile.py`
    - E: U6 DECISIONS에 `data/demo_seed` 적재 안내
  - 오류 코드 이름: 지시는 `provenance_missing`이었다. 기존 API 오류 코드(`PART_NOT_FOUND`, `STALE_ROUND` 등)의 대문자 관례를 따라 `PROVENANCE_MISSING`으로 적었다. 스키마는 `str`이라 어느 쪽이든 바뀌지 않는다

---

## 구현 중 달라진 점

위 본문은 승인본(v2)이라 고치지 않는다. 구현(U1~U5)에서 본문과 달라진 곳과 본문의 오류를 여기에 적는다. PRD와 `docs/DECISIONS.md`('CR-002 출처 기록' 절)는 구현을 기준으로 썼다.

### 단위 파일 목록에 빠진 준비 코드(7절 표, 8절 U1·U2·U4 행)
- **U1**: `tests/unit/test_reservation_states.py`가 `check_origin`을 `part_no`에서 가져오고 있어, 출처 상수를 옮기면서(D2) import 줄을 `registry.origin`으로 바꿨다. 8절 U1 파일 목록에 없던 파일이다(동작·기대값 변화 없음).
- **U2**: `tests/integration/test_dedupe_neo4j.py`가 `UPSERT_PART`를 직접 부르고 있어, `$origin` 파라미터가 생기면서(D1) 준비 코드에 `origin=ORIGIN_REVIEW`를 넘겼다. 7절 '기대값·준비 코드 변경 목록'과 8절 U2 파일 목록에 없던 파일이다(기대값은 그대로).
- **U4**: 8절 U4 행은 `tests/unit/test_query_null_safety.py`를 '대상 모듈 이름만 바꾸는' 파일로 적었다. 실제로는 이름 변경(`registry_audit`)과 함께 새 모듈 `part_migration`도 정적 검사 대상에 더했다(7절 D4 정적 검사의 대상 목록과는 같다).

### `:Part`에 `migrated_at`을 쓰지 않는다(5절 2·3번)
- 본문: seed·review 적용이 `SET p.record_origin = …, p.migrated_at = datetime()`.
- 구현: `migrated_at`을 쓰지 않는다. `:Part`의 메타 필드는 `compile.RESERVED_KEYS`로 속성값과 가르는데 `migrated_at`은 그 목록에 없어서, 쓰면 속성값처럼 상세 응답·목록 검색·평가 DB 지문·ontology sync의 속성 사용 집계에 새어 나간다. 승인된 3절 #neo4j의 `:Part` 모양에도 없다. 예약 키를 늘리는 대신(D16과 같은 승인이 필요하다) 쓰지 않기로 했다. 이전 여부는 `record_origin`이 있는지로 보인다(검사 6).
- 같이 정한 것: 적용 쿼리는 읽은 뒤 바뀌지 않은 행에만 쓴다(seed는 `record_origin IS NULL AND created_by_review = 'seed'`, review는 `record_origin IS NULL AND created_by_review = 읽은 값`).

### 3절 #runtime의 'A-09·A-10이 409' 오류
- 본문 3절 #runtime: 'API: A-09·A-10이 이전 전 품목에 409 `PROVENANCE_MISSING`(D10)'.
- 이것은 본문 안의 모순이다. D10, 3절 #contract, 7절 API 테스트, 9절 결정 9-2는 모두 **A-09만** 409이고 A-10(내보내기)·A-08(목록)·A-15(클래스 트리)는 출처를 읽지 않아 이전 전에도 200이라고 썼다. 구현은 D10을 따랐다(A-09만 409).

### 계약 버전 2와 `contract.gen.ts` '두 줄' 기준(3절 #contract, 7절 완료 기준, 9절 위험)
- 본문: `contract.gen.ts`의 차이는 `PartView`의 두 줄(`created_by_review`, `origin`)뿐이어야 한다(다르면 결함). 계약 버전은 말하지 않았다.
- 구현: `PartView.origin`이 필수 필드라 이전 예시가 새 스키마를 통과하지 못한다. PRD 9.1절('올리지 않은 변경은 하위 호환')과 `scripts/check_contract_compat.py`(버전이 같으면 기준 커밋의 예시가 현재 모델을 통과해야 한다)를 지키려면 버전을 올려야 해서, U3에서 슈퍼바이저 결정으로 `CONTRACT_VERSION`을 "1"에서 **"2"**로 올렸다.
- 그래서 `contract.gen.ts`의 차이는 `PartView`의 두 줄 **과** `contract_version` 리터럴 세 줄(`ReviewPayload`, `DraftView`, `Health`)이다. 이 다섯 줄 밖의 차이가 결함이라는 뜻으로 기준을 고쳐 읽는다. `contracts/examples/`의 `contract_version`과 PRD 9절 payload 예시도 "2"가 됐다.
- 따라온 결정(본문에 없음):
  - **409 `PAYLOAD_OUTDATED`**(A-04·A-05): 운영 DB에 저장된 검토 payload는 만들 때의 버전을 갖는다. 저장된 버전이 현재와 다르면 읽을 때 몰래 바꾸지 않고 409로 알린다(`details`: `review_id`, `stored_version`, `current_version`, `command`). A-05는 저장하기 전에 멈춘다. 판단은 `api/views.py`, 변환은 라우트(`PROVENANCE_MISSING`과 같은 구조)다.
  - **재개 요청은 검사하지 않는다**: A-06·A-07·A-12·A-13은 저장 payload를 계약 모델로 검증하지 않고(현재 라운드만 읽는다) 체크포인트로 재개하므로 옛 버전이어도 동작한다. 의도한 동작이다.
  - **새 CLI `registry migrate review-payloads`**(U5): 기본 dry run, `--apply`, 멱등. `contract_version`이 현재보다 낮은 행을, 버전 값만 바꾼 결과가 현재 계약 모델로 검증될 때만 올린다. 검증에 실패하는 행은 바꾸지 않고 보고만 한다.

### 운영 순서가 네 단계(D11, 3절 #runtime)
- 본문: `migrate reservations --apply` → `migrate parts --apply` → `reconcile --apply`.
- 구현: `registry migrate reservations --apply` → `registry migrate parts --apply` → `registry migrate review-payloads --apply` → `registry reconcile --apply`. 쓰기는 서로 의존하지 않지만 순서는 하나로 고정한다(D11의 근거 그대로).
- **운영 명령 문자열은 한 모듈에**: 본문은 `routes_parts`의 오류 `details.command`와 CLI 도움말에 명령을 각각 적는 모양이었다. 구현(U5)은 이 순서와 `migrate parts`·`migrate review-payloads` 명령 문자열을 한 모듈에 두고 API(A-09·A-04·A-05의 `details.command`)와 CLI(도움말·안내)가 함께 쓴다. 형식은 기존 CLI 안내처럼 `registry …`(앞의 `uv run` 없이)로 통일했다(U3 시점의 `PAYLOAD_OUTDATED` 안내는 `uv run registry …`였다).

### `migrate parts`가 중간 단계의 시드도 정리한다(5절, D13)
- 본문 5절: 대상은 `record_origin IS NULL`인 `:Part`와 `review_id='seed'`인 `REFERS_TO`.
- 구현(U5 보강): U2~U4 코드로 seed load한 DB에는 `record_origin=seed`이면서 `created_by_review='seed'`인 `:Part`가 남는다(D13 '구조 먼저'의 중간 상태). `migrate parts`가 이 `created_by_review`도 지운다. `source=seed`이고 `review_id='seed'`인 `REFERS_TO`는 본문 4번 그대로 지운다. 옛 표지값 리터럴은 `part_migration`의 `LEGACY_SEED_REVIEW_ID`에만 남는다.

### InMemory에는 `REFERS_TO.review_id`가 없다(D9, 3절 불변식 P4)
- 본문 D9는 'InMemory 구현은 이미 처음 값을 지키므로 운영과 데모·gold의 의미가 같아진다'고 썼다.
- 정확히는 InMemory의 협력사 품번 연결은 `{supplier, supplier_part_no, source}`만 갖고 `review_id`를 두지 않는다. `source`의 처음 값 보존은 두 구현이 같고, P4의 `review_id` 쪽은 Neo4j 테스트(`test_register_neo4j.py`, `test_provenance_neo4j.py`)만 지킨다.

### Protocol 반환 타입(3절 Protocol, U5)
- 본문: `ProductRepo`는 시그니처가 그대로이고 `parts_created_by_review`의 기준만 바뀐다.
- 구현(U5, 슈퍼바이저 후속 목록): `record_origin=review`인데 `created_by_review`가 없는 행(P2 위반, 검사 7a)이 `review_id: None`으로 나올 수 있어 `parts_created_by_review`의 반환 타입 표기를 `list[dict[str, str | None]]`로 고쳤다(Protocol·두 구현). 메서드 이름·인자·뜻은 그대로다.
