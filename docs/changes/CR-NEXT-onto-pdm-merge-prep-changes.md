# CR-NEXT Onto_PDM 연동: 같은 DB·품번 참조 확인 결과와 `merge-prep` 반영 변경안

- 상태: **확인 결과 + 변경안 초안. 아래 4개 결정은 확정(11/11, 사용자 "추천대로"를 `main-07`이 전달), 구현은 모두 미구현.** `CR-NEXT-onto-pdm-merge-prep.md`는 **수정하지 않았다**(요청: 초안만). `ontology/`·`src/`·`tests/`도 바꾸지 않았다. 아래 조사는 모두 읽기였다(코드·파일 읽기, 개발 Neo4j는 `MATCH … RETURN` 조회만).
- 작성: 2026-11-11, 브랜치 `PDM`. 요청: `main-07`(사용자 추가 요구 전달): "두 레포는 품번 형식만이 아니라 같은 DB의 OPMS `:Part`를 직접 참조해야 하고, PDM은 품번을 복사하지 않고 `(:PdmItem)-[:OF_PART]->(:Part)`로 읽는다."

## 0. 확정한 결정(11/11, 미구현)

| # | 결정 |
|---|---|
| 1 | PDM의 자체 품번 발급기는 실제 연동 모드에서 끄고 단독 시연 모드에만 남긴다(PDM 쪽) |
| 2 | PDM이 미보유 OPMS `:Part`를 가져오는 것은 사람 확인 후에 한다(PDM 쪽) |
| 3 | 신규 품번은 `record_origin='pdm'` 입구를 만들지 않고 기존 검토 경로(A-01~A-10)로 받는다(OPMS 코드 변경 없음). **PDM의 신규 부품 요청 흐름은 보류**(PDM이 관리 기능을 삭제하고 조회 중심으로 바뀌는 중, 삭제 영향 정리 전) |
| 4 | **[보류]** OPMS에 `POST /parts/match`(+ batch)를 추가한다. `fit_check`와 같은 계약 버전 5 → 6 승인 절차에 묶는다. 계약 초안과 `doc_id`↔`part_no` 전달 약속은 `CR-NEXT-parts-match-api.md` |
| — | 온톨로지 관리자가 사용자 본인인지는 미답. `main` 병합·PR은 보류. 개발 DB `ontology sync`는 보류할 이유가 없다(PDM 라벨 0개, 삭제문이 라벨·키 한정) |
| — | **PDM이 이 DB에 실제로 쓰기 전에** `PROFILE_OF` 관계 보존 Neo4j 통합 시험을 추가해야 한다(`tests/` 변경, 승인 필요. 4장·`CR-NEXT-parts-match-api.md` 5절) |

## 1. 지금 실제로 같은 DB를 쓰나

| 항목 | 확인 |
|---|---|
| OPMS 개발 Neo4j | `bolt://localhost:7687`, 사용자 `neo4j`, DB 이름 `neo4j`(기본. `.env`에 `NEO4J_DATABASE` 없음). `docker-compose.yml`의 `neo4j` 서비스(`neo4j:5.26.32-community`, `127.0.0.1:7474·7687`, 데이터 `./data/neo4j`), 지금 컨테이너 `ernest_hemingway_opms-neo4j-1`. 평가용은 `7688`. 비밀번호는 적지 않았다 |
| Onto_PDM이 가리키는 곳 | Onto_PDM `.env.example`에 "Neo4j: **OPMS와 같은 DB를 공유한다. 값은 OPMS의 `.env`와 같게**"라고 되어 있고 URI가 `bolt://localhost:7687`이다. **설계상은 같은 DB다** |
| 그 DB에 PDM 라벨이 있나 | **없다.** 개발 DB의 라벨은 `Term 159`, `Part 45`, `PartReservation 45`, `SupplierPart 29`, `Concept 18`, `Rule 18`, `Class 17`, `Property 15`, `Scheme 6`, `DedupeLock 6`, `Supplier 4`, `SourceDoc 2`, `OntologyVersion 1`, `Sequence 1`뿐이다. `PdmItem`·`ItemRevision`·`ProductModel`·`PartIdentifier`·`MaterialProfile`은 0개, LPG 라벨(`ItemClass`·`Item`)도 0개다. 즉 **아직 PDM이 이 DB에 쓴 적이 없다**(PDM 쪽 `neo4j-lpg-design.md` 7장도 발행기가 아직 없다고 적었다) |
| 별개 컨테이너 | `onto-pdm-lpg-verify-…`(PDM 시험용 임시), `hcr-lpg-check`(LPG 검증용)가 따로 떠 있다. OPMS 개발 DB와는 다른 컨테이너다 |
| OPMS 개발 DB 상태 | 온톨로지 **0.13.0**(0.14.0·0.15.0은 아직 sync 전), `Part` 45개(`record_origin`: `seed` 38, `review` 7), `Sequence`의 다음 번호 46 |

## 2. 품번은 어디서 나오나(읽은 코드)

- **발급**: `:Sequence(name='part')` 한 노드가 순번의 주인이다. `ProductRepo.reserve_part_no(review_id)`가 Neo4j 트랜잭션 안에서 `:Sequence`를 잠그고 `:PartReservation`을 만든다(`stores/product_repo.py` 97~120줄·296~348줄). 형식(`P-` + 11자리)은 `:Sequence`에 기록된 값과 설정을 비교해 고정한다.
- **등록**: `register_part(RegisterRequest)`는 `review_id`·`doc_id`·고정된 `pinned_version`·`:DedupeLock` 키를 요구하고, 현재 온톨로지 버전이 고정 버전과 다르면 롤백한다(`_register`). 즉 **검토 건(review) 없이 `:Part`를 만드는 진입점이 없다.**
- **출처 어휘**: `origin.py`의 `ORIGINS = (review, seed, import)`. `import`는 "자리만 둔다(ERP 기존 품번 들여오기)"이고 **`pdm`은 `src/` 어디에도 없다**(대소문자 무시 검색 0건). `seed`는 CLI `seed load` 경로(`ontology/loader.py`)다.

## 3. 요청 1: PDM이 새 품번을 요청할 입구(현황과 빈 곳)

| 구성 | 지금 | 빈 곳 | 승인 필요 |
|---|---|---|---|
| 품번 순번 | `:Sequence` 발급(있음) | — | 없음 |
| 검토 경로로 요청 | **있다.** PDM이 클라이언트로 `POST /documents`(A-01, 사양서·CSV 업로드) → `POST /documents/{id}/process`(A-02) → 상태 `GET …/status`(A-03) → 사람 검토·승인 → `GET /parts/{part_no}`(A-09)·`/export`(A-10, 표준 JSON) | 요청과 품번을 **프로그램이 이어 받는 약속**(문서 `doc_id` ↔ `part_no` 대응을 PDM이 읽는 방법, 완료 통지). 폴링은 지금도 가능 | 계약 변경이 필요하면 CR |
| 검토 없는 직접 생성 | **없다.** `register_part`는 검토 건에 묶여 있다 | `record_origin='pdm'` 어휘와 별도 진입점 | **`origin.py` 어휘 추가(그래프 모델 값, CR-002 D2)**, 새 진입점(원칙 8·13·15와 충돌 가능: 검토 없는 등록은 `created_by_review` 불변식을 깬다) |
| 기존 부품 연결 | `(:PdmItem)-[:OF_PART]->(:Part)` 는 **PDM 소유 관계**(OPMS 코드는 이 관계를 모른다) | `:Part`가 먼저 있어야 이을 수 있다 | 없음(PDM 쪽) |

**확정(결정 3)**: `record_origin='pdm'`을 추가하지 않고 **검토 경로를 그대로 쓴다**(PDM이 만든 요청도 OPMS의 검토·승인을 거쳐 `review` 출처로 등록). 직접 생성이 꼭 필요해지면 그때 별도 CR로 승인받는다. Onto_PDM 설계의 결정 3("`:Part`는 OPMS 등록 경로가 만든다")과도 맞는다.

## 4. 요청 2: sync가 PDM 노드·`OF_PART`를 지우지 않는다는 보장

| 근거 | 내용 |
|---|---|
| 코드(보장 있음) | 노드 삭제는 `MATCH (n:Class|Property|Scheme|Concept|Term|Rule) WHERE NOT n.<키> IN $keys DETACH DELETE n`처럼 **라벨과 키로 한정**돼 있다(`ontology/queries.py` 52~80줄). 관계 삭제도 `(:Class)-[:SUBCLASS_OF]->(:Class)` 식으로 **양 끝 라벨까지 한정**이다(32~43줄). `PdmItem`·`ItemRevision`·`PartIdentifier`·`OF_PART`는 이 문장에 걸리지 않는다 |
| 주의 1 | `DETACH DELETE`는 지워지는 노드에 걸린 **모든 관계**를 함께 지운다. PDM이 `(:MaterialProfile)-[:PROFILE_OF]->(:Concept)`로 OPMS 개념을 가리키는데 그 `Concept`이 YAML에서 빠지면 그 관계가 사라진다. PDM 노드는 남는다 |
| 주의 2 | `:Term` 삭제는 `n.norm`으로 비교한다. 키가 없는 `:Term`(LPG)은 `NOT null IN …`이 null이라 삭제에서 빠질 가능성이 높다(**실행 확인 안 함**) |
| 시험(**없다**) | "sync가 외부 라벨·관계를 보존한다"를 확인하는 시험이 없다(`tests/`에서 `PdmItem`·외부 라벨 검색 0건. 기존 sync 시험은 OPMS 라벨만 본다) |

→ **보장은 쿼리의 한정 방식에 있고 시험은 없다.** 추가 제안: Neo4j 통합 시험 하나(sync 전후로 임의 라벨 `PdmItem`·`(:PdmItem)-[:OF_PART]->(:Part)`가 그대로인지). **`tests/` 변경이라 승인 필요.** `reconcile`이 외부 라벨을 오류로 세는지는 읽지 못했다(미확인).

## 5. 요청 3: PDM이 CAD 부품을 기존 `:Part`와 맞출 때 OPMS가 내줄 수 있는 것

| 재사용 가능(코드가 이미 있다) | 내용 |
|---|---|
| 점수·판정 | `similarity.score_candidates(snapshot, class, values, candidates, cfg, decimal_places)`(순수 함수. `confirmed` 0.95·`suspected` 0.70, 핵심 속성이 비면 `capped`로 후보까지만, 형제 분류는 `class_capped`) |
| 후보 조회 범위 | `similarity.dedupe_scope(snapshot, class, values)`, `ProductRepo.find_candidates(class_codes, blocking_key)` — **Protocol 시그니처가 늘지 않는다** |
| 값 정규화 | `nodes/normalize.normalize_value`, `snapshot.convert_unit`(단위 변환 포함) |
| 속성 조건 검색 | `POST /parts/search`(A-22, 같음·범위 조건, **점수·판정 없음**) |

| 비어 있는 것 | 내용 |
|---|---|
| 외부용 판정 API | 같음/후보 판정은 파이프라인 `dedupe` 노드 안에서만 나온다. 외부가 부를 수 있는 곳이 없다. **같은 DB를 직접 조회해 PDM이 점수를 다시 계산하면 규칙이 두 곳이 되므로 하지 않는다**(원칙 1·"화면에서 판단하지 않는다") |

**필요한 계약 변경(확정된 방향, 자세한 초안은 `CR-NEXT-parts-match-api.md`)**: 읽기 전용 `POST /parts/match`(가칭 A-44)와 `POST /parts/match-batch`. 요청 `PartMatchIn`(`class_code`, `values`(속성 키 → 값·단위), 선택 `supplier`·`supplier_part_no`), 응답 `PartMatchView`(후보 목록: `part_no`, `verdict`=`confirmed`/`suspected`(PDM 화면 표시는 같음/후보), `score`, `capped`, `class_capped`, 속성별 `matched`·`conflicts`, `ontology_version`). `CONTRACT_VERSION` 5 → 6, `contracts/`·웹 타입 재생성, `settings.api`의 배치 상한. service 함수 하나(정규화 → `dedupe_scope` → `find_candidates` → `score_candidates`)로 구현하고 라우트는 부르기만 한다. **`contracts.py`·`settings.yaml` 변경이라 승인 필요.** `data/samples/robot/R04_expected_matching.csv`가 이 응답이 어떻게 나올지의 예시다.

## 6. 요청 4: `CR-NEXT-onto-pdm-merge-prep.md`에 반영할 변경안(초안)

| # | 위치 | 변경안 |
|---|---|---|
| M1 | **1장** 표 '품번' 행 | "PDM은 품번을 복사하지 않고 `(:PdmItem)-[:OF_PART]->(:Part)`로 OPMS `:Part`를 읽는다(Onto_PDM `neo4j-lpg-design.md` 6장 결정 1·2, 사용자 확인 11/11)"를 한 문장 더한다 |
| M2 | **2장** 소유 표 | 줄 추가: "관계 `OF_PART`·`PdmItem` 계열 = PDM 소유. OPMS `sync`의 삭제 문장은 라벨·키로 한정돼 이들을 지우지 않는다(`ontology/queries.py` 32~80줄). 단 지워지는 `Concept`에 걸린 PDM 관계는 `DETACH DELETE`로 사라진다" |
| M3 | **6장** '낡은 서술' | LPG 매핑 문서의 "품번 주인은 OntoPDM(`P`+7자리)"에 더해, "OPMS `origin.py`에 `pdm` 출처가 없다"를 같은 항목에 적는다 |
| M4 | **새 13장** '같은 DB·품번 연동 확인(11/11)' | 이 문서 1~5장의 표를 요약해 넣는다(DB 접속 대상, PDM 라벨 0개, 품번 발급 경로, 입구 현황, sync 보장과 시험 공백, 매칭 재사용 가능 범위) |
| M5 | **7장** 합치는 순서 | 2단계 앞에 "sync 보존 시험(통합)"을, 5단계(품목 연결) 앞에 "매칭 API(`POST /parts/match`)와 요청·품번 대응 방식"을 더한다 |
| M6 | **9장·11장** 사용자 결정 | 새 결정: ① `record_origin='pdm'` 추가 여부(**확정: 추가하지 않음**) ② 매칭 API 도입(계약 변경) ③ sync 보존 시험 추가 ④ PDM이 요청한 부품의 `doc_id` ↔ `part_no` 대응을 전달하는 방법(폴링 / 응답 필드 추가) |
| M7 | **8장** '확인하지 못한 것' | "`reconcile`이 PDM 라벨·관계를 어떻게 보는지 읽지 못했다", "`ontology sync`를 PDM 라벨이 있는 DB에서 실행하는 실험은 하지 않았다"를 추가 |

## 7. 승인 필요 항목 모음

| 항목 | 종류 |
|---|---|
| `record_origin` 어휘 `pdm` 추가 | **만들지 않는다(결정 3)**. 승인 항목에서 제외 |
| `POST /parts/match`·`match-batch`와 계약 모델, `CONTRACT_VERSION` 6 | 계약, 웹 API, settings |
| sync 보존 통합 시험(`PROFILE_OF` 포함, PDM이 쓰기 전에 필요) | tests |
| `merge-prep` 문서 수정 | 문서(사용자 승인 뒤) |

## 8. 확인하지 못한 것

- 개발 DB에서 `ontology sync`를 PDM 라벨이 있는 상태로 실행해 보는 실험, `reconcile`의 외부 라벨 처리.
- Onto_PDM 쪽 코드가 실제로 이 DB에 연결하는지(`.env.example`과 설계 문서만 읽었다. 라벨 0개가 근거).
- `match` API의 성능·권한(PDM이 호출하는 인증 방식은 PRD에 없다. 지금 API는 `127.0.0.1` 바인딩, 인증 없음).
