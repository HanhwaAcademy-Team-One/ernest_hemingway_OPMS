# CR-005 부품 탐색: 속성값으로 비슷한 부품 찾기(#8), 분류 필터가 많아질 때의 표시(#14)

- 상태: **v2(교차 검토 반영, 슈퍼바이저 opms-56 결정)**. 검토문: `D:\opms_wt\reviews\CR-005-db.md`(이하 db), `D:\opms_wt\reviews\CR-005-25.md`(이하 25)
- 작성: 2026-11-01, 2차 묶음 설계 세션(슈퍼바이저 opms-56 지시, `D:\opms_wt\batch2-brief.md`). 사용자가 미결 결정을 슈퍼바이저에게 위임했고, 이 문서의 결정은 그 위임 아래 근거와 함께 정한 것이다
- 기준: test/temp `4418d2e`(CR-003 U7 머지 뒤), docs/PRD.md(앵커로 참조), docs/DECISIONS.md, CLAUDE.md 원칙 1~16, CR-002·CR-003 설계서 형식
- 결정 번호: 검색(#8)은 **PS**, 분류 필터(#14)는 **CF**. 함께 고치는 기존 결함은 **BUG-003**(10절)
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 슈퍼바이저가 위임 아래 확정한다):
  - 계약(contracts.py): 새 요청·응답 모델, Literal, 요청 스키마 경계 상수(4.1절). 2차 묶음 전체의 `CONTRACT_VERSION` "3" → "4"(C0 계약 단위)에 얹는다. **저장되는 `ReviewPayload`의 모양은 바꾸지 않는다**(`migrate review-payloads` 변환 규칙 불필요)
  - Protocol: `ProductRepo`에 읽기 전용 메서드 `search_candidates` 하나와 값 객체 `CandidateScope`를 더한다. 기존 메서드 시그니처는 바꾸지 않는다
  - settings.yaml 새 절 `part_search`(4.4절)
  - normalize 노드 동작: 정수부가 너무 큰 숫자를 숫자로 읽지 않는다(BUG-003. 새 이슈 코드 없음, 기존 `format`이 알린다)
- **바꾸지 않는 것**: State 필드, Issue 코드(issues.py 등록부), interrupt payload·resume 형식, Neo4j 그래프 모델(새 라벨·속성·인덱스 없음), 운영 DB 스키마, 의존성, `ontology/` 내용, gold 기대값, 기존 A-01~A-18의 동작

### v2 변경 요약

| 검토 | 반영 | 자리 |
|---|---|---|
| db D1·25 D1 블로킹 좁힘 결과 ≠ 전체 훑기 결과 | **블로킹 속성 조건은 '정규형 값 정확히 같음'**(blocking_key와 같은 규칙·같은 함수·같은 형)으로 고정, 조건 해석 `notes`에 적음. 동등성 불변식 테스트(`max_blocking_keys=0`으로 강제한 전체 훑기 = 좁힌 결과, Neo4j·메모리 둘 다) | PS20, PS6·PS9·PS10, 7.1·7.2 |
| db D2 큰 수 `InvalidOperation` | U1에서 함께 고침. 정수부 자릿수 상한(`sys.float_info.dig`)을 넘으면 노드는 숫자로 읽지 않아 기존 `format`(validate)이 알리고, 검색은 `not_a_number`. BUG-003으로 기록. gold 기대값이 바뀌면 멈추고 보고 | PS21, 10절, U1 |
| db D3 요청 본문 상한이 해석 단계에만 | 계약 스키마 경계 상수(criteria 64, 문자열 256, 쪽 크기 1000) + settings 값 ≤ 경계 검사. 본문 크기 미들웨어는 후속 | PS22, 4.1·4.4절, 9절 |
| db R1 범위 훑기가 `:Part` 레이블 스캔일 수 있음 | `:Class(code)`에서 출발하는 쿼리 + `USING INDEX pc:Class(code)`, PROFILE 테스트 | 4.3절, 7.2 |
| db R2 `created_at` 문자열 정렬 | `epochMillis` 수로 정렬, null은 맨 뒤 | PS12, 4.3절 |
| db R3 scope 사이 같은 품목 두 번 | Python에서 `part_no` 중복 제거(두 저장소 같게) | PS10, 4.3절 |
| 25 R1 '값 또는 범위'가 validator로만 | `kind` 판별 유니온 `EqualsCriterionIn \| RangeCriterionIn`(`Field(discriminator="kind")`), 응답 `kind`와 대칭 | PS23, 4.1절 |
| 25 R2 범위에 허용오차 미적용 | 범위는 허용오차를 적용하지 않음으로 확정, `notes`와 테스트 | PS5 |
| 25 R3 null 표기와 같은 개념 코드 | concept은 스냅샷 코드 정확 일치를 먼저 본다 | PS24 |
| 사소(25·db) | `value_too_long`을 정규화보다 먼저(순서 테스트), `normalizing.py`의 `registry.state`·`registry.issues` import 금지, `similar_min_score` 하한 > 0, 404 근거, 비핵심 조건은 순위만 바꾸는 예시, 쪽마다 재읽기 → 후속 | PS2·PS7·PS14·PS19, 4.4·4.7절, 9절 |

---

## 1. 배경과 현재 코드

### 1.1 원문 이슈

- **#8 비슷한 속성값을 가진 부품 검색**: 등록 부품 목록에서 속성값(예: M8, SUS304, 길이 25~35)을 주면 비슷한 부품을 찾는다
- **#14 분류 필터가 많아질 때의 표시**: 부품 목록의 분류 버튼이 한 줄 가로 스크롤이고, 분류 이름 칸이 줄바꿈 없이 늘어난다

### 1.2 현재 코드

| 위치 | 지금 동작 | 이 CR과의 관계 |
|---|---|---|
| `src/registry/api/routes_parts.py:33-44` | A-08 `GET /parts?q=&class=&page=&size=`. `class`는 `snapshot.descendants()`로 펼치고(없는 코드면 빈 목록) `q`만 넘긴다 | 속성 조건이 없다. A-08은 그대로 두고 새 API를 더한다 |
| `src/registry/stores/product_queries.py:214-228` | `_PART_FILTER`: `q`를 품번과 **모든 속성값의 문자열**에 `CONTAINS`(소문자)로 비교. 인덱스 없이 범위 전체를 훑는다 | "M8"은 "M80"에도, "30"은 "130"에도 맞는다. 단위·개념·범위를 모른다(DECISIONS 10 '부품 조회', '부품 검색 범위') |
| `src/registry/stores/product_repo.py:80-81, 216-223` | `find_candidates(class_codes, blocking_key)`: 블로킹 키 하나 또는 클래스 전체. 상한이 없고 `created_at`을 돌려주지 않는다 | 검색 후보 조회는 같은 인덱스 힌트 방식의 새 메서드로 한다(PS10) |
| `src/registry/stores/product_queries.py:61-78` | `FIND_CANDIDATES_BLOCKED`(`USING INDEX p:Part(blocking_key)`), `FIND_CANDIDATES_FAMILY` | 인덱스 힌트 패턴을 재사용한다 |
| `src/registry/ontology/ddl.py:33-36` | 인덱스는 `Part.blocking_key`와 예약 `review_id`뿐. 고유 제약 `Part.part_no`, `Class.code` | 속성마다 인덱스를 만들려면 DDL을 온톨로지에서 조립해야 해 원칙 12에 어긋난다(PS11) |
| `src/registry/ontology/compiled.py:167-173` | `blocking_key`: `"<family_root>\|<prop>=<value>\|…"`, 값은 정규형 그대로의 문자열 결합(대소문자 구분, 허용오차 없음). 블로킹 속성은 string·concept만(PRD #storage 컴파일 검사) | 검색의 블로킹 일치 규칙을 이것과 같게 한다(PS20) |
| `src/registry/similarity.py:24-32` | `same_value`: 숫자는 차이를 `decimal_places`로 반올림한 뒤 허용오차 이하면 일치, 그 밖은 `==` | 비블로킹 decimal '같음' 비교에 그대로 쓴다(PS6) |
| `src/registry/similarity.py:69-88` | `score_candidates`: dedupe 판정. 비교 못 한 속성은 분모에서 빼고, `dedupe.suspected`(0.70) 미만은 버리고 `top_k`(5)개만, `capped`·verdict | 검색 순위에는 쓰지 않는다(PS7) |
| `src/registry/ontology/compiled.py:155-201, 226-258` | `descendants`, `key_properties`, `allowed`, `property_specs`, `convert_unit`, `resolve_term` | 검색 범위·가중치·입력 칸 정의·정규화·개념 펼침을 모두 여기서 읽는다 |
| `src/registry/nodes/normalize.py:27-103` | 값 정규화 순수 함수가 **노드 파일 안**에 있다. `round_value`(50-51)는 `Decimal.quantize`라 정수부가 크면 `InvalidOperation`(BUG-003) | 노드 밖 모듈로 옮기며 결함도 고친다(PS4·PS21, U1) |
| `src/registry/api/views.py:222-235` | `part_summary`, `_display` | 검색 결과 행·일치 표시에 재사용 |
| `web/src/pages/PartsPage.tsx:44-47, 75-86, 130, 88-93` | 필터 = '전체' + 모든 리프, `overflow-x-auto` 한 줄·`whitespace-nowrap` 버튼, 표 분류 칸 `whitespace-nowrap`, 검색어 칸 | #14와 속성 검색 화면 |
| `web/src/components/Layout.tsx:120` | 사이드바에도 모든 리프 나열 | CF5 |
| `src/registry/api/views.py:276-287`, A-15 | `/classes`는 이미 트리(상위 포함, 하위 합산 `part_count`) | 트리 패널은 새 API 없이 A-15로 |

---

## 2. 목표·비목표

**목표**
1. 분류(리프 또는 상위)를 고른 뒤 속성 조건(같음·범위)을 주면, **추출과 같은 규칙으로 정규화한 값**으로 비교해 등록 부품을 찾는다. 단위("2.5 cm" → 25 mm), 표기("스텐304" → SUS304, "m8" → M8), 상위 개념("스테인리스" → SUS304·SUS316)을 서버가 푼다
2. 두 방식: **모두 일치**(필터)와 **비슷한 부품**(일부 조건만 맞아도 점수순). 가중치·허용오차·블로킹은 온톨로지에서, 임계값·상한은 settings에서 읽는다
3. 입력 칸은 서버가 준 속성 정의로만 그린다. 화면에 속성 이름이 없다
4. 서버가 해석한 조건과 부품마다 조건별 일치 여부를 돌려줘 결과의 이유를 볼 수 있다
5. 분류가 수십 개여도 필터 막대가 한두 줄로 유지되고, 모든 분류(상위 포함)는 트리 패널에서 고른다. 긴 라벨은 잘리고 전체 이름은 `title`로 보인다
6. 같은 조건이면 후보를 블로킹 키로 좁혀 읽든 범위 전체를 읽든 **결과가 같다**(PS20 불변식)

**비목표**
- RAG·임베딩·전문 검색 색인, LLM 사용(원칙 3)
- 분류 없이 전 품목 속성 검색(루트 분류를 고르면 같다, PS2)
- `q`와 속성 조건의 동시 사용(PS17)
- 숫자 거리 기반 점수, '값 없음' 조건, 하위 → 상위 개념 확장
- 검색 조건 저장·공유, CSV 내보내기, CLI 검색 명령, 결과 캐시
- Neo4j 그래프 모델·인덱스 변경, JSON 본문 크기 미들웨어(9절 후속)

---

## 3. 결정 목록

v2에서 바뀐 행은 결정 칸 끝에 **(v2: 검토 번호)**를 적는다.

### 3.1 검색 의미(#8)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| PS1 | 새 API 두 개: **A-19 `POST /parts/search`**(검색), **A-20 `GET /classes/{class_code}/search-properties`**(검색 칸 정의). A-08은 바꾸지 않는다. 번호는 가번호이고 묶음 전체에서 슈퍼바이저가 다시 매긴다 | 조건은 판별 유니온의 목록이라 JSON 본문이 계약 모델(요청 validation 스키마, TS 타입)로 그대로 검증된다. 읽기 전용이고 부수 효과가 없다 | `GET /parts?f.threadSize=M8&…`(쿼리 문법을 따로 정의·파싱, 스키마로 검증 안 됨), A-08에 속성 파라미터 추가(응답·오류가 섞인다) |
| PS2 | **분류는 필수**(리프 또는 상위, 상위면 `descendants` 전체). 스냅샷에 없는 코드는 404 `CLASS_NOT_FOUND`. A-08은 지금처럼 없는 코드에 빈 목록이다(바꾸지 않는다) **(v2: db 사소, 근거 추가)** | A-08의 `class`는 거르기 조건이라 '맞는 것 없음'이 자연스럽지만, A-19·A-20은 그 분류의 스냅샷 정의로 칸·가중치·블로킹을 정해야 해서 분류가 없으면 요청 자체를 해석할 수 없다. 자원(분류 정의)이 없음이므로 A-09 `PART_NOT_FOUND`와 같은 404다. 루트 분류를 고르면 전체 검색과 같다 | 분류 선택 사항(순위 근거 없음), 없는 분류에 빈 결과(오타가 '결과 없음'으로 숨는다), A-08도 404로(기존 동작 변경) |
| PS3 | **검색 가능한 속성 = 범위 안 리프들의 유효 속성의 합집합.** 순서는 범위 클래스 자신의 `property_specs` 순서(핵심 속성 먼저), 이어서 하위 리프의 나머지 속성(코드순 리프, 그 안은 명세 순서). 일부 리프에만 있으면 `partial=true` | 상위 분류(Bolt)에서도 하위 전용 속성(HexFlangeBolt의 flangeDiameter)으로 찾을 수 있어야 한다. 그 속성이 없는 리프의 품목은 값이 없어 불일치로 센다(PS7) | 범위 클래스 자신의 속성만, 교집합 |
| PS4 | **입력값은 normalize 노드와 같은 순수 함수로 정규화한다.** 그 함수들을 `nodes/normalize.py`에서 새 모듈 `src/registry/normalizing.py`로 옮기고, 노드와 검색이 함께 import한다. 옮기면서 BUG-003만 고친다(PS21) | 저장된 값은 이 규칙으로 만든 정규형이므로 입력도 같은 규칙을 거쳐야 같은 값끼리 비교된다(원칙 14·15의 취지). API 층이 노드 모듈(langgraph 의존)을 import하지 않는다 | API에서 `registry.nodes.normalize` import, 검색용 정규화 새로 작성(규칙 두 벌) |
| PS5 | **조건의 종류**: decimal은 같음 또는 범위(`min`·`max`, 한쪽 이상, 경계 포함). string·concept는 같음만. 범위의 두 끝도 단위 표기를 받아 기준 단위로 바꾸고, 단위가 없으면 기준 단위로 **간주하고 메모만** 남긴다. **범위에는 허용오차를 적용하지 않는다**: `length = 30`은 허용오차 0.2 안의 30.2를 찾지만 `length 30~30`은 찾지 않는다. 범위 조건이 핵심 속성(허용오차 있음)이면 `notes`에 "범위는 허용오차를 적용하지 않습니다(경계 포함)"를 적는다 **(v2: 25 R2)** | 범위는 사람이 경계를 직접 정한 것이라 경계를 몰래 넓히면 '25~35'가 35.2를 내는 놀라운 결과가 된다. 허용오차는 '같은 값'의 정의이고 범위 비교에는 뜻이 없다 | 범위 경계를 허용오차만큼 확장(경계가 숨은 규칙으로 바뀐다), 같음만 |
| PS6 | **같음 비교 규칙**(블로킹 속성은 PS20이 우선): concept는 부품의 코드가 조건의 코드 집합에 있으면 일치(상위 개념·모호 표기는 `resolve_term` candidates로 아래로 펼친다). 비블로킹 string은 양쪽 `clean_text` 후 `casefold` 비교. 비블로킹 decimal은 `similarity.same_value`, 그 속성이 **부품 클래스의 핵심 속성이면 그 허용오차**, 아니면 0 **(v2: 블로킹 예외 명시)** | 개념형 값은 선택 가능한 코드뿐(원칙 14)이라 상위 개념 검색은 아래로 펼친다. 고정 스냅샷의 계층을 쓰고 현재 그래프의 `BROADER`를 따라가지 않는다(DECISIONS C7과 같은 이유). 허용오차는 온톨로지가 정한 '같은 값'의 범위다. pattern 없는 string의 대소문자 차이는 사람 입력의 잡음이다 | `==`만, `normalize_term`(구두점을 빼 "8.8"과 "88"이 같아진다), `HAS_VALUE`·`BROADER` 그래프 탐색 |
| PS7 | **점수** = Σ(가중치 × 일치) / Σ(가중치), 조건 전부에 대해. 가중치는 부품 클래스의 `key_properties.weight`, 핵심 속성이 아니면 `part_search.non_key_weight`. **부품에 값이 없으면 불일치로 센다.** `score_candidates`는 쓰지 않는다. **예시**: Bolt에서 `threadSize = M8`(핵심·블로킹, 가중치 1) + `strengthGrade = A2-70`(비핵심, 0.5)를 `similar`로 찾으면, M8 품목은 A2-70이면 1.0, 아니면 0.667(≥ 0.5)이라 모두 남고 비핵심 조건은 **순위만** 바꾼다. 의도한 동작이다 **(v2: db 사소, 예시 추가)** | dedupe는 '문서와 품번이 같은가'라 비교 못 한 속성을 빼지만, 검색은 '원한 값을 가졌는가'라 값이 없는 품목이 같은 점수를 받으면 안 된다. `score_candidates`는 `dedupe.suspected`·`top_k`로 잘라 쪽 넘김이 안 된다. 블로킹이 반드시 일치이므로 블로킹 + 비핵심 질의에서 비핵심은 '대체 후보의 순서'를 정하는 것이 맞다 | `score_candidates` 재사용, 값 없음을 분모에서 뺌, 비핵심 조건도 필터로 |
| PS8 | **두 방식** `mode`: `all`(기본) = 모든 조건 일치만, `similar` = 블로킹 조건이 모두 일치하고 점수 ≥ `part_search.similar_min_score`. 같은 일치 규칙이고 점수순으로 낸다 | 필터 동작이 기본이고, '비슷한 부품'은 명시적으로 고른다. 같은 규칙에서 임계값만 다르다 | 방식 하나, 숫자 거리 점수(후속) |
| PS9 | **블로킹 속성 조건은 `similar`에서도 반드시 일치한다**(부품 클래스 기준 `blocking=true`인 핵심 속성). 그 일치는 PS20의 정확 일치다. 응답의 조건 해석과 검색 칸 정의에 `blocking`을 싣는다 | 블로킹은 온톨로지가 정한 '이 값이 다르면 같은 부품 후보가 아니다'(dedupe와 같은 뜻)이고, 두 방식 모두 블로킹 키 인덱스로 좁힐 수 있게 한다(PS10) | 모든 조건을 부드럽게, 사람이 조건마다 필수 표시 |
| PS10 | **후보 조회 계획**(순수 함수 `fetch_plan`): 범위 클래스를 계열(family_root)로 묶고, 계열의 블로킹 속성 전부에 같음 조건이 있으면 값 조합마다 **`snapshot.blocking_key()`(등록과 같은 함수)에 정규형 값(등록 때와 같은 `str`)을 넣어** 키를 만들어 블로킹 키 인덱스로 읽는다. 조건이 모자란 계열, 계열이 없는 클래스, 키 수가 `part_search.max_blocking_keys`를 넘는 경우(0이면 항상)는 그 클래스들 전체를 읽는다. `search_candidates(scopes, limit)`가 한 읽기 트랜잭션에서 범위들을 읽고, **Python이 `part_no`로 중복을 지운다**(두 저장소 구현과 `part_search` 모두) **(v2: db D1·R3)** | 블로킹 키는 계열 뿌리를 머리에 가져 계열들의 키·클래스를 합쳐 읽어도 섞이지 않는다. read committed에서는 scope 사이에 클래스가 바뀐 품목이 두 번 읽힐 수 있다. 일치 판단은 Python 한 곳에서만 한다(`product_repo.py` 머리말 방침). 기존 `find_candidates`는 키 하나·상한 없음·`created_at` 없음이고, 바꾸면 dedupe·register에 영향이 간다 | Cypher에서 일치 판단(규칙 두 벌), `find_candidates`를 키마다 여러 번(상한 없음) |
| PS11 | **새 인덱스를 만들지 않는다.** 좁혀지지 않으면 범위 클래스의 품목을 `:Class(code)`에서 `INSTANCE_OF`를 거꾸로 따라 읽는다(4.3절, PROFILE 테스트). 그 수가 `part_search.max_scan`을 넘으면 **조용히 자르지 않고** 422 `SEARCH_TOO_BROAD`, `details.narrow_by`에 좁히는 데 쓸 블로킹 속성(라벨은 스냅샷) **(v2: db R1)** | 속성별 인덱스는 DDL 조립이라 원칙 12에 어긋난다. 이미 있는 고유 제약·인덱스로 충분하다(지금 규모 수십~수천). 일부만 읽고 점수를 매기면 틀린 결과가 정상처럼 보인다 | 온톨로지에서 인덱스 DDL 생성, `:PartValue` 노드 모델(후속), 앞 N개만 읽고 진행 |
| PS12 | **정렬** = 점수 내림차순 → `created_at` 내림차순(**`epochMillis` 수로**, 값이 없으면 맨 뒤) → 품번 오름차순. 저장소는 `created_ms`(정수 또는 None)를 함께 돌려준다. 쪽 넘김은 `page`·`size`(생략하면 `part_search.page_size`, 상한 `part_search.max_page_size`). 점수는 `part_search.round_digits` 자리로 반올림한 값으로 정렬·응답 **(v2: db R2)** | `toString(datetime)`은 소수 자릿수가 값마다 달라지고(메모리는 `+00:00`) 문자열 정렬이 시간순이 아니다. A-08의 '최근 등록부터'를 동점 안에서 유지한다 | 문자열 정렬, 품번순만 |
| PS13 | **검색은 현재 스냅샷**(A-08·A-15와 같다). 요청 하나에서 스냅샷을 한 번 읽어 해석·계획·점수에 같은 것을 쓴다 | sync가 값이 있는 속성의 기준 단위·개념 체계·블로킹 정의 변경을 막으므로(PRD #storage) 현재 규칙으로 비교해도 값의 뜻이 같다 | 부품마다 등록 버전의 스냅샷 |
| PS14 | **의미 오류는 모아서 한 번에** 422 `INVALID_CRITERIA`(`details.errors: CriterionError[]`). 모양 오류(판별 유니온 위반, 빈 조건 목록, 스키마 경계 초과, `page<1`)는 기존 422 `INVALID_REQUEST`. 쪽 크기가 settings 상한을 넘으면 `INVALID_REQUEST`(`details: {size, max_page_size}`). **조건 하나의 검사 순서**: ① 속성 정의(`unknown_property`) ② 중복(`duplicate_property`) ③ 종류(`range_not_allowed`) ④ **길이(`value_too_long`, 정규화보다 먼저)** ⑤ concept면 스냅샷 코드 정확 일치(PS24) ⑥ 빈 값·null 표기(`empty_value`) ⑦ 자료형별 정규화 ⑧ `min ≤ max` **(v2: 25 사소·R3)** | 화면이 칸마다 서버 문장을 붙인다. ④를 먼저 하는 이유: `normalize_decimal`은 `max_value_length`로 **잘라서** 읽으므로(`nodes/normalize.py:56`) 순서가 바뀌면 긴 값이 잘린 채 다른 값으로 검색된다 | 첫 오류에서 멈춤, 풀리지 않는 값은 조용히 빼고 진행(원칙 4 취지) |
| PS15 | **해석 메모**(`criteria[].notes`, 서버 문장): 단위 간주, value_patterns 추정 변환(`inferred=true`), 상위 개념·모호 표기 펼침, pattern에 맞지 않는 문자열(그대로 찾음), 핵심 속성 허용오차 적용, 범위의 허용오차 미적용(PS5), 블로킹 정확 일치(PS20) | 사람이 서버의 해석을 결과와 함께 본다. 검색은 기록을 남기지 않으므로 추정 변환을 막을 이유가 없고, 숨기지만 않으면 된다 | 추정 변환 거부, 메모 없이 조용히 |
| PS16 | 검색 로직은 새 모듈 `src/registry/part_search.py`(순수 함수 + `ProductRepo` Protocol을 받는 `search` 하나). 라우트는 그것과 `views.py`를 부르고 예외를 오류 본문으로 바꾸기만 한다. 표시 문구는 `views.py`가 스냅샷으로 만든다 | 라우트에 규칙을 두지 않는다(CLAUDE.md). 판단은 한 모듈, 표시는 views | 라우트 안 구현, service.py |
| PS17 | 화면: 속성 조건이 있으면 목록은 A-19, 없으면 A-08. 속성 검색 중에는 검색어(`q`) 칸을 끄고 이유를 보인다. 분류를 바꾸면 조건을 지운다 | A-19에 `q`를 더하면 `q` 규칙이 두 벌이 된다. 숨은 조건이 남지 않게 한다 | A-19에 `q`, 분류가 바뀌어도 조건 유지 |
| PS18 | 검색 칸 정의(A-20)는 서버가 준다: 라벨, 자료형, 기준 단위, `kinds`, 핵심·블로킹·일부 분류 여부, 개념 선택지(선택 가능한 개념 + 아래에 선택 가능한 개념이 있는 상위 개념 그룹, 각각 `expands_to`). 화면은 선택한 코드를 `value`로 보낸다 | 화면에 속성·개념 이름이 없다. 그룹의 뜻을 서버가 정한다. 코드는 PS24로 바로 풀린다 | A-15 `ClassNode`에 포함, 화면이 `allowed`만 |
| PS19 | **신뢰할 수 없는 입력 상한**(의미 단계): 조건 수 `part_search.max_criteria`(`too_many_criteria`, 다른 검사 전), 값 길이 `normalize.max_value_length`(자르지 않고 `value_too_long`), 같은 속성 두 번 `duplicate_property`. `prop_key`는 검색 칸 정의에 있는 것만, Cypher에는 속성 이름이 들어가지 않는다. 스키마 단계 경계는 PS22 **(v2: db D3)** | 원칙 12·16. 정규식은 길이 상한 뒤에만 돈다 | 값 자르기 |
| PS20 | **블로킹 속성 조건 = 정규형 값 정확히 같음**(모든 방식, 부품 클래스 기준). 조건 값은 `normalizing`으로 만든 정규형(`str`, 개념은 코드)이고 부품 값과 Python `==`로 비교한다(`casefold`·허용오차 없음). 이것은 `blocking_key()`가 키를 만드는 규칙(정규형 문자열 그대로 결합)과 같다. `notes`에 "블로킹 속성이라 정규형 값이 정확히 같은 품목만 찾습니다"를 적는다. **불변식**: 같은 요청을 `max_blocking_keys=0`(강제 전체 훑기)으로 돌린 결과와 좁힌 결과가 같다(items·순서·점수·total. `scanned`만 다르다). Neo4j·메모리 둘 다 테스트한다 **(v2: db D1·25 D1, 슈퍼바이저 결정)** | v1에서는 좁힌 경로가 키 문자열 정확 일치이고 전체 훑기는 `casefold`·허용오차라, 같은 요청이 계획에 따라 다른 결과를 냈다("abc"/"ABC"). 블로킹은 컴파일 검사로 string·concept만이라 허용오차가 끼지 않고, 남는 차이는 대소문자뿐이다. 블로킹 값은 등록에서도 정확 일치로 쓰이므로(dedupe 블로킹·`:DedupeLock` 키) 검색도 같은 뜻이 일관된다. 입력 쪽 표기 차이("m8")는 value_patterns가 이미 정규형으로 바꾼다 | 좁힌 경로에서도 `casefold`(키 인덱스로 찾을 수 없어 좁힘을 포기해야 한다), 좁힘 제거(대규모에서 늘 전체 훑기) |
| PS21 | **큰 수(BUG-003)**: 숫자로 읽은 값이나 단위를 바꾼 값의 정수부 자릿수가 `MAX_INTEGER_DIGITS = sys.float_info.dig`(15)를 넘으면 숫자로 읽지 않는다. 노드는 원문 그대로(`Result(text)`) 두고 메모 "정수부가 15자리를 넘어 숫자로 읽지 않았습니다"를 남겨, **기존 validate의 `format`**("숫자가 아닙니다")이 알린다. 검색은 `not_a_number`. 상수는 코드에 둔다(settings 아님) **(v2: db D2)** | 저장 형이 float(Neo4j float64)라 15자리를 넘는 정수부는 값 자체가 정확히 담기지 않아 부품 치수로 뜻이 없다. 상한은 플랫폼 상수에서 오므로 매직 넘버가 아니고 튜닝 대상이 아니다. issues.py 등록부에서 `format`은 validate 단계 state 이슈이고, 지금도 decimal이 숫자가 아니면 validate가 `format`을 낸다(`ontology/validation.py:61-62`). 그래서 새 이슈 코드도, normalize 단계에 `format`을 더하는 등록부 변경도 필요 없다. 15 + `decimal_places` ≤ 28(Decimal 기본 정밀도)은 config가 검사한다 | `Decimal` 정밀도 확장(float로 저장할 수 없는 값을 받아들인다), settings `normalize.max_integer_digits`(조정할 이유가 없는 값), normalize 단계 새 이슈 코드(금지) |
| PS22 | **요청 스키마 경계**(contracts.py 상수): 조건 목록 `max_length=64`, 문자열 필드(`class_code`·`prop_key`·`value`·`min`·`max`) `1~256`자, `size ≤ 1000`. settings의 `part_search.max_criteria ≤ 64`, `part_search.max_page_size ≤ 1000`, `normalize.max_value_length ≤ 256`을 config가 시작할 때 검사한다(어기면 설정 로드 실패) **(v2: db D3)** | 해석 단계 상한만으로는 64KB짜리 문자열·수만 개 조건이 먼저 파싱·검증된다. 스키마 경계는 TS 타입·ajv 예시 검사에도 드러난다. 경계는 '이보다 큰 settings는 뜻이 없다'는 바깥 울타리이고 운영 상한은 settings다. 본문 바이트 상한(미들웨어)은 모든 JSON API에 걸리는 일이라 후속 | 스키마 경계 없음, 경계 = settings 값(계약이 설정을 따라 바뀐다) |
| PS23 | **조건은 `kind` 판별 유니온**: `EqualsCriterionIn{kind:"equals", prop_key, value}` \| `RangeCriterionIn{kind:"range", prop_key, min?, max?}`, `Field(discriminator="kind")`. 범위의 '한쪽 이상'은 `minProperties: 3`(스키마)과 validator(서버) 둘로 막는다. 응답 `PartSearchCriterionView.kind`와 대칭 **(v2: 25 R1)** | v1의 `model_validator`만으로는 '값 또는 범위 한쪽만' 규칙이 JSON Schema·TS에 드러나지 않아, 화면이 잘못된 본문을 만들어도 타입 검사·ajv 예시가 잡지 못했다 | v1 모양(필드 셋 + validator) |
| PS24 | **concept 조건은 스냅샷 코드 정확 일치를 먼저 본다**: 값이 그 속성 체계의 개념 코드와 정확히 같으면(선택 가능 → `[code]`, 상위 → `resolve_term`으로 펼침) null 표기 검사와 표기 해석을 건너뛴다 **(v2: 25 R3)** | `settings.normalize.null_tokens`("na" 등)와 같은 코드의 개념이 생기면 null 표기 검사가 먼저 걸려 그 개념을 찾을 수 없다. 화면은 코드를 보내므로(PS18) 코드가 가장 확실한 입력이다 | null 표기 먼저(v1) |

### 3.2 분류 필터 표시(#14)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| CF1 | 필터 막대 = '전체' + **빠른 버튼 N개**(부품 수 내림차순 리프, 동점이면 라벨 `localeCompare('ko')`) + **'분류 더보기'**(트리 패널). 선택된 분류가 빠른 버튼에 없으면 **활성 칩**(× 로 '전체'). 가로 스크롤을 없애고 `flex-wrap` | 자주 쓰는 분류는 한 번에, 나머지는 트리에서. 활성 상태가 항상 보인다. 부품 수 순서는 표시 순서일 뿐(서버 값 `part_count`) | 전부 버튼(지금), select 하나, 가로 스크롤 유지 |
| CF2 | **N은 웹 상수** `QUICK_CLASS_COUNT = 6`(`web/src/components/ClassPicker.tsx`, 주석에 근거) | 화면 밀도 값이고 서버 규칙이 아니다. settings.yaml은 파이프라인 임계값·상한의 자리다(원칙 1). 6은 1280px 한 줄(라벨 10rem × 6 + 전체·더보기), 모바일 두세 줄 | settings `ui.quick_classes`(계약 변경), 폭 측정으로 동적 N |
| CF3 | **트리 패널**: 새 라이브러리 없이 React + tailwind 토큰. '분류 더보기' 버튼(`aria-expanded`·`aria-controls`) 아래 펼침 패널(`role="dialog"`, `aria-label="분류 선택"`), 거르기 입력과 중첩 목록(A-15 그대로, 상위도 선택 가능, 줄마다 부품 수, 하위가 있으면 펼침 단추). 처음 열 때 선택 경로를 펼침. Esc·바깥 클릭으로 닫고 포커스를 트리거로. 들여쓰기는 DESIGN.md의 점선 왼쪽 선 | A-08은 상위 분류를 받는다. ARIA tree 키보드 모델은 범위가 커서 disclosure 패턴. 거르기는 표시 목록만 줄인다 | `role="tree"`, 모달, 새 UI 라이브러리(금지) |
| CF4 | **라벨 잘림**: 빠른 버튼·활성 칩·트리 줄 `max-w-[10rem] truncate` + `title={label}`. 표 분류 칸(`PartsPage.tsx:130`)은 `inline-block max-w-[10rem] truncate align-bottom` + `title={path_labels.join(' › ')}` | 표 폭을 지키고 전체 이름·경로는 볼 수 있다 | 줄바꿈 허용, 툴팁 컴포넌트 |
| CF5 | **사이드바**(`Layout.tsx:120`)도 같은 빠른 목록(`topClasses`) + '모든 분류…' 줄 → `/parts`, router state `{ openClassPicker: true }` | 같은 문제를 같은 규칙으로. 주소에 화면 상태를 넣지 않는다 | 사이드바 그대로 |
| CF6 | 공용 함수(`topClasses`, `findPath`, `filterTree`)는 `ClassPicker.tsx`에, `leafClasses`는 지금 자리(`Layout.tsx`) | 다른 화면의 import를 바꾸지 않아 다른 CR과 겹치지 않는다 | `leafClasses` 이동 |

---

## 4. 계약·API·저장소 변경

### 4.1 계약 변경(C0 코드 조각, contracts.py)

C0 계약 단위가 아래를 그대로 넣는다. `Annotated`·`ConfigDict` import를 더한다(`from typing import Annotated`, `from pydantic import ConfigDict`).

```python
# ---------------------------------------------------------------- 부품 속성 검색(CR-005, A-19·A-20)
# 요청 스키마 경계(PS22). 운영 상한은 settings(part_search.max_criteria·max_page_size, normalize.max_value_length)이고
# config.py가 settings 값 ≤ 이 경계를 시작할 때 검사한다
SEARCH_SCHEMA_MAX_CRITERIA = 64
SEARCH_SCHEMA_MAX_TEXT = 256
SEARCH_SCHEMA_MAX_PAGE_SIZE = 1000

SearchText = Annotated[str, Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_TEXT)]
SearchMode = Literal["all", "similar"]
CriterionKind = Literal["equals", "range"]
# ↓ part_search.CRITERION_ERRORS와 같음을 get_args 비교 테스트로 고정한다(tests/unit/test_contracts.py)
CriterionErrorReason = Literal[
    "too_many_criteria",     # 조건 수가 part_search.max_criteria 초과(index=None, 다른 검사 전)
    "unknown_property",      # 그 분류 범위의 검색 칸 정의(A-20)에 없는 속성
    "duplicate_property",    # 같은 속성 조건이 두 번(두 번째 것에)
    "range_not_allowed",     # decimal이 아닌 속성에 kind=range
    "value_too_long",        # settings.normalize.max_value_length 초과(정규화보다 먼저, 자르지 않는다)
    "empty_value",           # 공백뿐이거나 null 표기(settings.normalize.null_tokens). concept 코드 정확 일치가 먼저다
    "not_a_number",          # decimal인데 숫자로 읽을 수 없음(정수부 자릿수 상한 초과 포함, BUG-003)
    "unit_unconvertible",    # units.csv로 기준 단위로 바꿀 수 없는 단위
    "unresolved_concept",    # 개념 코드·표기를 찾을 수 없음
    "min_greater_than_max",  # 정규화 뒤 min > max
]


class EqualsCriterionIn(ContractModel):
    """같음 조건. value는 원문 한 문자열(단위 포함 가능: "30 mm", 개념은 코드나 표기). 정규화는 서버가 추출과 같은 규칙으로."""

    kind: Literal["equals"]
    prop_key: SearchText
    value: SearchText


class RangeCriterionIn(ContractModel):
    """범위 조건(decimal만, 경계 포함, 허용오차 미적용). min·max 중 하나 이상. 각 끝은 원문(단위 포함 가능)."""

    model_config = ConfigDict(json_schema_extra={"minProperties": 3})  # kind·prop_key + min·max 중 하나 이상

    kind: Literal["range"]
    prop_key: SearchText
    min: SearchText | SkipJsonSchema[None] = None
    max: SearchText | SkipJsonSchema[None] = None

    @model_validator(mode="after")
    def _one_end(self) -> RangeCriterionIn:
        if self.min is None and self.max is None:
            raise ValueError("min·max 중 하나 이상을 준다")
        return self


PartSearchCriterionIn = Annotated[EqualsCriterionIn | RangeCriterionIn, Field(discriminator="kind")]


class PartSearchIn(ContractModel):
    """A-19 요청. class_code는 리프 또는 상위 클래스(하위 전부)."""

    class_code: SearchText
    criteria: list[PartSearchCriterionIn] = Field(min_length=1, max_length=SEARCH_SCHEMA_MAX_CRITERIA)
    mode: SearchMode = "all"
    page: int = Field(default=1, ge=1)
    # 생략하면 part_search.page_size. settings 상한(max_page_size) 초과는 422 INVALID_REQUEST
    size: int | SkipJsonSchema[None] = Field(default=None, ge=1, le=SEARCH_SCHEMA_MAX_PAGE_SIZE)


class SearchOption(ContractModel):
    code: str
    label: str  # 개념의 pref_label(현재 스냅샷)
    expands_to: list[str]  # 이 선택지로 찾는 선택 가능한 개념 코드. 선택 가능한 개념이면 [code], 상위 개념이면 그 아래 전부


class SearchPropertyView(ContractModel):
    """A-20 검색 칸 하나. 화면은 이 값으로만 칸을 그린다."""

    prop_key: str
    label: str
    datatype: Datatype
    canonical_unit: str | None
    kinds: list[CriterionKind]  # decimal은 ["equals", "range"], 그 외 ["equals"]
    key: bool  # 범위 안 어느 리프에서든 핵심 속성
    blocking: bool  # 범위 안 어느 리프에서든 블로킹 속성(그 리프의 품목은 정규형 정확 일치·similar에서도 반드시 일치)
    partial: bool  # 범위의 일부 리프에만 있는 속성
    options: list[SearchOption]  # concept만(상위 개념 그룹 먼저, 이어서 선택 가능한 개념, 각각 코드순). 그 외 []


class PartSearchCriterionView(ContractModel):
    """서버가 해석한 조건. 화면은 display·notes를 그대로 보인다."""

    prop_key: str
    label: str
    datatype: Datatype
    kind: CriterionKind
    values: list[Scalar]  # equals의 정규형 값(개념은 펼친 코드 전부, 코드순). range면 []
    min: float | None  # range의 기준 단위 경계(경계 포함). 없으면 열린 끝
    max: float | None
    unit: str | None  # decimal의 기준 단위
    display: str  # 예: "재질 = SUS304·SUS316", "길이 25~35 mm", "길이 ≥ 25 mm"
    notes: list[str]  # 해석 메모(PS15)
    inferred: bool  # value_patterns의 추정 변환을 거쳤다
    blocking: bool  # SearchPropertyView.blocking과 같다


class PartSearchMatchView(ContractModel):
    prop_key: str
    hit: bool | None  # None: 그 부품에 값이 없다(점수에서는 불일치로 센다)
    display: str | None  # 그 부품의 값 표시. 값이 없으면 None


class PartSearchHit(PartSummary):
    score: float  # 0~1, part_search.round_digits 자리. mode=all이면 1.0
    matched: list[PartSearchMatchView]  # criteria 순서


class PartSearchPage(Page[PartSearchHit]):
    class_code: str
    mode: SearchMode
    criteria: list[PartSearchCriterionView]  # 요청 순서
    scanned: int  # 중복을 지운 뒤 읽은 후보 품목 수(진단용. 블로킹 키로 좁혀지면 작다)


class CriterionError(ContractModel):
    """422 INVALID_CRITERIA의 details.errors 원소."""

    index: int | None  # criteria의 위치. 요청 전체 오류(too_many_criteria)면 None
    prop_key: str | None
    reason: CriterionErrorReason
    message: str  # 서버 고정 문장(사유 코드별 틀 + 라벨·원문). 화면은 텍스트 노드로만 그린다
```

- `REQUEST_MODELS`에 `PartSearchIn`을, `RESPONSE_MODELS`에 `SearchPropertyView`, `PartSearchPage`, `CriterionError`를 더한다. `CriterionError`는 `ErrorBody.details` 안에 오지만 TS 타입을 생성하려고 목록에 둔다
- 예시(`contract_examples.py`, U3): `PartSearchIn.bolt_m8_stainless`(equals threadSize=M8, equals material="Stainless", range length 25~35, all), `PartSearchIn.range_min_only`(range에 min만), `PartSearchPage.bolt_m8_stainless`, `PartSearchPage.similar`, `SearchPropertyView.bolt`, `ApiError.invalid_criteria`, `ApiError.search_too_broad`. 웹 테스트의 ajv 검사가 판별 유니온을 확인한다(`kind` 없는 본문·range에 min·max 둘 다 없는 본문이 스키마에서 걸림)
- 기존 모델은 바꾸지 않는다. 저장 payload 이전 규칙이 필요 없다

### 4.2 API

PRD #web-api 표에 더할 행:

| ID | 메서드 · 경로 | 하는 일 | 쓰는 것 | 응답 |
|---|---|---|---|---|
| A-19 | `POST /parts/search` (`PartSearchIn`) | 속성 조건으로 부품 검색. 현재 스냅샷으로 조건을 해석하고 블로킹 키 또는 분류 범위로 후보를 읽어 `part_search`가 일치·점수·정렬·쪽 넘김. 쓰기 없음 | 현재 스냅샷, `ProductRepo.search_candidates` | 200 `PartSearchPage`, 404 `CLASS_NOT_FOUND`(`details: {class_code}`), 422 `INVALID_REQUEST`(모양·스키마 경계, settings 쪽 크기 초과 `details: {size, max_page_size}`), 422 `INVALID_CRITERIA`(`details: {errors: CriterionError[]}`), 422 `SEARCH_TOO_BROAD`(`details: {class_code, limit, narrow_by: [{prop_key, label}]}`) |
| A-20 | `GET /classes/{class_code}/search-properties` | 그 분류 범위의 검색 칸 정의(PS3·PS18) | 현재 스냅샷 | 200 `list[SearchPropertyView]`, 404 `CLASS_NOT_FOUND` |

**A-19 처리 순서**(`part_search.search`, 라우트는 예외 변환만):
1. 현재 스냅샷 한 번 읽기 → 없는 분류면 `ClassNotFound` → 404
2. 쪽 크기(`size` 없으면 `page_size`, `max_page_size` 초과면 `PageTooLarge` → 422 `INVALID_REQUEST`)
3. `interpret`: 조건 수 상한 → 조건마다 PS14 순서. 오류를 모두 모아 `CriteriaInvalid` → 422 `INVALID_CRITERIA`
4. `fetch_plan` → `products.search_candidates(scopes, limit=max_scan + 1)` → `part_no` 중복 제거 → `max_scan` 초과면 `SearchTooBroad` → 422(`narrow_by`는 좁혀지지 않은 계열의 블로킹 속성. 없으면 빈 목록이고 문장은 '하위 분류를 고르세요')
5. 행마다 `match` → `keep`(`all`: 모두 참 / `similar`: 블로킹 조건 모두 참이고 점수 ≥ `similar_min_score`) → 정렬(PS12) → 쪽 자르기
6. `views.part_search_page(snapshot, result)`가 `PartSummary` 필드, 조건 문구, 값 표시를 붙인다

**오류 문장**(`part_search.CRITERION_MESSAGES`, 사유 코드별 고정 틀. 라벨은 스냅샷, 원문은 길이 검사를 지난 것만 넣는다. `value_too_long`에는 원문을 넣지 않는다):

| 사유 | 문장 틀 |
|---|---|
| `too_many_criteria` | 조건은 {max}개까지 넣을 수 있습니다 |
| `unknown_property` | 이 분류에서 찾을 수 없는 속성입니다({prop_key}) |
| `duplicate_property` | {label} 조건이 두 번 있습니다 |
| `range_not_allowed` | {label}은(는) 범위로 찾을 수 없습니다 |
| `value_too_long` | {label}의 값이 너무 깁니다({max}자까지) |
| `empty_value` | {label}의 값을 넣어 주세요 |
| `not_a_number` | {label} '{text}'을(를) 숫자로 읽을 수 없습니다(정수부 {digits}자리까지) |
| `unit_unconvertible` | {label}의 단위 '{unit}'을(를) {canonical_unit}로 바꿀 수 없습니다 |
| `unresolved_concept` | {label} '{text}'에 해당하는 값을 찾을 수 없습니다 |
| `min_greater_than_max` | {label}의 최소값이 최대값보다 큽니다 |

`unknown_property`의 `{prop_key}`는 스키마 경계(256자) 안의 원문이다. 화면은 텍스트 노드로만 그린다.

### 4.3 Protocol·Neo4j

```python
# src/registry/stores/product_repo.py
@dataclass(frozen=True)
class CandidateScope:
    """검색 후보 범위 하나(CR-005 PS10). blocking_keys가 None이면 그 클래스들의 품목 전부, 아니면 그 키 중 하나인 것."""

    class_codes: tuple[str, ...]
    blocking_keys: tuple[str, ...] | None


class ProductRepo(Protocol):
    ...
    def search_candidates(self, scopes: Sequence[CandidateScope], limit: int) -> list[dict[str, Any]]:
        """[{part_no, class_code, values, created_at, created_ms}](순서 없음, part_no 중복 없음).
        한 읽기 트랜잭션에서 scopes를 차례로 읽고, 중복을 지운 수가 limit개가 되면 더 읽지 않는다(호출하는 쪽이 limit = 상한 + 1로
        '넘침'을 안다). values는 _view와 같이 메타 필드를 뺀다. created_at은 표시 문자열, created_ms는 정렬용 epoch 밀리초(없으면 None).
        일치·점수 판단은 하지 않는다(part_search가 한다)."""
```

```python
# src/registry/stores/product_queries.py  (웹 조회 절 끝. 모두 읽기 전용. ORDER BY 없음: 정렬은 part_search가 하고
# LIMIT이 넓은 범위에서 일찍 멈추게 한다)

# 블로킹 키 인덱스에서 출발하고 고정 스냅샷의 클래스 목록으로 거른다(FIND_CANDIDATES_BLOCKED와 같은 이유로 힌트 고정)
SEARCH_CANDIDATES_BLOCKED = """
MATCH (p:Part)-[:INSTANCE_OF]->(pc:Class)
USING INDEX p:Part(blocking_key)
WHERE p.blocking_key IN $blocking_keys AND pc.code IN $class_codes
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values,
       toString(p.created_at) AS created_at, p.created_at.epochMillis AS created_ms
LIMIT $limit
"""

# 좁힐 수 없을 때: :Class(code) 고유 제약 인덱스에서 출발해 INSTANCE_OF를 거꾸로 따라간다(:Part 레이블 스캔을 막는다, db R1)
SEARCH_CANDIDATES_SCOPE = """
MATCH (pc:Class)
USING INDEX pc:Class(code)
WHERE pc.code IN $class_codes
MATCH (pc)<-[:INSTANCE_OF]-(p:Part)
RETURN p.part_no AS part_no, pc.code AS class_code, properties(p) AS values,
       toString(p.created_at) AS created_at, p.created_at.epochMillis AS created_ms
LIMIT $limit
"""
```

- `Neo4jProductRepo.search_candidates`: `client.read` 하나 안에서 scope마다 위 쿼리 하나를 `limit=남은 수`로 돌리고, `part_no`로 중복을 지우며 `_view` + `created_at`·`created_ms`로 모은다. 남은 수가 0이면 멈춘다. `properties(p)`의 `created_at`(datetime)은 `_view`가 예약 키로 뺀다
- `InMemoryProductRepo.search_candidates`: 같은 뜻(클래스 집합 ∩ 키 집합, 중복 제거, limit에서 멈춤). `created_ms`는 저장된 ISO 문자열을 `datetime.fromisoformat`으로 읽어 밀리초로
- `part_search.search`도 받은 행을 `part_no`로 한 번 더 중복 제거한다(저장소 구현이 늘어도 불변식을 한 곳에서 지킨다)
- **그래프 모델·DDL 변경 없음.** 쓰는 인덱스는 `part_blocking_key`와 `class_code` 고유 제약뿐이다
- 쿼리는 상수이고 파라미터는 `$class_codes`(스냅샷 코드), `$blocking_keys`(스냅샷의 `blocking_key()` 결과), `$limit`뿐이다(원칙 12)

### 4.4 settings.yaml·config.py

```yaml
part_search:              # 부품 속성 검색(CR-005). 처음 정한 값이고 운영하며 조정한다. 속성 이름은 두지 않는다
  max_criteria: 12        # 조건 수 상한(리프당 속성 6~7개의 약 2배. 같은 속성은 한 번뿐이라 실제로는 속성 수가 상한). 계약 경계 64 이하
  page_size: 20           # 기본 쪽 크기(A-08 라우트 기본값과 같다)
  max_page_size: 100      # 쪽 크기 상한. 계약 경계 1000 이하
  max_scan: 5000          # 한 검색이 읽는 후보 품목 상한. 넘으면 422 SEARCH_TOO_BROAD(조용히 자르지 않는다)
  max_blocking_keys: 50   # 블로킹 키로 좁힐 때 만드는 키 수 상한(개념 펼침 조합 × 계열). 넘으면 그 계열은 범위 전체. 0이면 항상 전체(불변식 테스트·비상 스위치)
  similar_min_score: 0.5  # similar에서 남기는 최소 점수(조건 절반 이상이 맞아야 '비슷함'). 0 초과 1 이하
  non_key_weight: 0.5     # 핵심 속성이 아닌 조건의 가중치. 핵심 속성은 온톨로지 weight(지금 모두 1)
  round_digits: 4         # 점수 반올림 자리(정렬·응답)
```

- 근거: `max_scan` 5000은 품목당 속성 10개 안팎이면 한 트랜잭션 전송 2 MB 이하, Python 일치·점수 수십 ms 이하다(지금 시드 3건, 운영 확인 기록 :Part 4건). `non_key_weight` 0.5는 핵심 속성(온톨로지가 정한 정체성)이 순위를 더 움직이게 한다(PS7 예시). `similar_min_score` 하한을 0 초과로 두는 이유: 0이면 모든 조건이 어긋난 품목까지 '비슷함'으로 나온다
- `config.py`: `class PartSearchSettings(_Section)`(위 8개 필드. `similar_min_score`·`non_key_weight`는 `float`, 나머지 `int`)와 `Settings.part_search`. `model_validator` 검사:
  - `PartSearchSettings`: `1 ≤ page_size ≤ max_page_size ≤ SEARCH_SCHEMA_MAX_PAGE_SIZE`, `1 ≤ max_criteria ≤ SEARCH_SCHEMA_MAX_CRITERIA`, `0 < similar_min_score ≤ 1`, `non_key_weight > 0`, `max_scan ≥ 1`, `max_blocking_keys ≥ 0`, `round_digits ≥ 0`
  - `Settings`(절을 넘는 검사): `normalize.max_value_length ≤ SEARCH_SCHEMA_MAX_TEXT`(U2), `normalizing.MAX_INTEGER_DIGITS + normalize.decimal_places ≤ decimal.getcontext().prec`(U1, BUG-003의 quantize가 정밀도 안에 들어감)
  - 경계 상수는 `registry.contracts`에서 import한다(contracts는 pydantic만 import하므로 순환이 없다)
- `Settings`는 `extra="forbid"`이므로 settings.yaml과 config.py를 같은 단위(U2)에서 바꾼다

### 4.5 운영 DB

변경 없음. A-19·A-20은 운영 DB·체크포인터를 읽지도 쓰지도 않는다.

### 4.6 `src/registry/part_search.py` 모양(U2)

```python
CRITERION_ERRORS: tuple[str, ...] = (...)  # contracts.CriterionErrorReason과 같은 값(테스트로 고정)

@dataclass(frozen=True)
class Criterion:                 # 해석된 조건
    prop_key: str
    label: str
    datatype: str
    kind: Literal["equals", "range"]
    values: tuple[Any, ...]      # equals: 정규형(개념은 펼친 코드들, 코드순)
    low: float | None
    high: float | None
    unit: str | None
    notes: tuple[str, ...]
    inferred: bool
    blocking_in: frozenset[str]  # 이 속성이 블로킹인 범위 안 클래스 코드(PS20의 정확 일치·PS9의 반드시 일치)

class ClassNotFound(Exception): ...
class PageTooLarge(Exception): ...
class CriteriaInvalid(Exception):   # errors: list[dict] (CriterionError 모양)
class SearchTooBroad(Exception):    # class_code, limit, narrow_by: list[dict]

def search_properties(snapshot, class_code) -> list[dict[str, Any]]                  # A-20, PS3·PS18
def interpret(snapshot, class_code, criteria, *, cfg, normalize) -> list[Criterion]  # PS4·PS5·PS14·PS15·PS19·PS24
def fetch_plan(snapshot, class_code, criteria, *, cfg) -> list[CandidateScope]       # PS10
def match(snapshot, part, criteria, *, decimal_places) -> list[bool | None]          # PS6·PS20
def score(snapshot, part_class, criteria, hits, *, cfg) -> float                     # PS7
def keep(mode, part_class, criteria, hits, value, *, cfg) -> bool                    # PS8·PS9
def search(snapshot, products: ProductRepo, request: PartSearchIn, settings) -> SearchResult  # 4.2절 1~5
```

- 일치 규칙 세부(`match`): 값 없음은 `None`. 부품 클래스가 `blocking_in`에 있으면 `value in criterion.values`(Python `==`, PS20). 아니면 PS6(concept 집합, string `casefold`, decimal `same_value`·허용오차는 부품 클래스의 `key_properties`, 없으면 `{"tolerance": None, "tolerance_type": None}`), 범위는 `round_value`로 맞춘 경계와 `Decimal` 비교(허용오차 없음, PS5). 숫자 판단은 `similarity._number`와 같다(`bool`은 숫자가 아님). 가중치 합이 0이면 모두 참일 때 1.0, 아니면 0.0
- `interpret`의 범위 끝 해석과 같음 값 해석은 같은 `normalizing.normalize_decimal`을 쓰고, `Result.issues`의 `unit_unconvertible`은 오류로, `unit_assumed`는 메모로, 숫자가 아닌 결과(BUG-003 상한 포함)는 `not_a_number`로 바꾼다
- `part_search.py`는 `registry.nodes`, `registry.state`, `registry.issues`, `langgraph`, `neo4j`, `sqlalchemy`, `registry.api`를 import하지 않는다(import 경계 테스트). `PartSearchIn`을 받는 것은 `search` 하나다

### 4.7 정규화 분리(U1)

- 새 `src/registry/normalizing.py`: `NUMBER_WITH_UNIT`, `Result`, `clean_text`, `is_null_token`, `round_value`, `normalize_decimal`, `normalize_concept`, `normalize_string`를 옮긴다. 바뀌는 것은 BUG-003 수정(10절)뿐이다. 머리말에 "추출(normalize 노드)과 검색(part_search)이 같은 규칙을 쓴다"
- `Result.issues`는 지금처럼 `(code, message, data)` 튜플이다. 이슈 객체로 바꾸는 `make_issue`는 노드에 남는다
- `nodes/normalize.py`는 위 이름을 `registry.normalizing`에서 import하고 `raw_of`·`normalize_value`·`to_prop`·노드 함수를 그대로 둔다
- `normalizing.py`는 `langgraph`, `registry.nodes`, `registry.context`, **`registry.state`, `registry.issues`**를 import하지 않는다(import 경계 테스트, 25 사소)

---

## 5. 화면 변경

### 5.1 분류 필터(#14, U4)

- **새 `web/src/components/ClassPicker.tsx`**
  - `ClassFilterBar({ tree, value, onChange, openInitially })`: '전체'(합계) + `topClasses(tree, QUICK_CLASS_COUNT)` 버튼 + (선택값이 빠른 목록에 없고 'ALL'이 아니면) 활성 칩 + '분류 더보기'. 컨테이너 `flex flex-wrap items-center gap-space-xs`
  - `ClassTreePanel`: 거르기 입력(`aria-label="분류 거르기"`), 중첩 `<ul>`, 줄마다 펼침 단추 + 선택 단추(라벨·코드·부품 수, 선택 줄 `aria-current="true"`·`bg-primary/10`). 하위 목록 `ml-space-md pl-space-sm border-l border-dotted border-slate-line`. 패널 `absolute z-20 mt-space-xs w-[min(28rem,calc(100vw-2rem))] max-h-80 overflow-y-auto bg-surface-container-lowest border border-slate-line rounded-lg shadow-sm p-space-sm`
  - 공용 순수 함수: `topClasses(tree, n)`, `findPath(tree, code)`, `filterTree(tree, text)`(라벨·코드 부분 일치, 대소문자 무시, 조상 유지), `QUICK_CLASS_COUNT = 6`
- **`PartsPage.tsx`**: 75-87행의 필터 블록을 `ClassFilterBar`로. `location.state?.openClassPicker`면 패널을 연 채로 시작하고 state를 지운다. 130행 분류 칸을 CF4대로
- **`Layout.tsx`**: 120행 `subtree`를 `topClasses`로 줄이고 '모든 분류…' 줄(CF5)

### 5.2 속성 검색(#8, U5)

- **배치**: 필터 막대 아래 접을 수 있는 '속성으로 찾기'(`web/src/pages/parts/SearchPanel.tsx`). 분류가 'ALL'이면 "분류를 고르면 그 분류의 속성으로 찾을 수 있습니다"
- **칸 그리기**(A-20 순서 그대로):
  - `kinds`에 `range`가 있으면 '같음 | 범위' 선택 + 입력(같음 한 칸 또는 최소·최대), 오른쪽에 `canonical_unit`(다른 단위를 쳐도 된다는 placeholder)
  - `options`가 있으면 `<select>`: 그룹은 `"{label} · 하위 {expands_to.length}종"`, 나머지는 `"{label} ({code})"`. 보내는 값은 `code`
  - 그 밖은 글 입력
  - 배지: `blocking` '반드시 일치(정확히 같은 값)', `key` '핵심', `partial` '일부 분류'
- **본문**: 같음은 `{kind: "equals", prop_key, value}`, 범위는 `{kind: "range", prop_key, min?, max?}`(빈 끝은 키를 넣지 않는다). 빈 칸은 조건에서 뺀다
- **방식**: '비슷한 부품도 보기(일부 조건만 맞아도)' → `mode=similar`
- **주소 상태**(`web/src/pages/parts/searchQuery.ts`, 순수 함수): `c.<prop_key>=값`(같음), `c.<prop_key>.min`·`c.<prop_key>.max`(범위), `mode=similar`, `page`. 키는 `/^c\.([A-Za-z0-9_]+)(?:\.(min|max))?$/`만 읽는다. '찾기'를 누르면 주소에 반영하고 그 주소로 A-19. 분류를 바꾸면 `c.*`·`mode`·`page`를 지운다
- **목록**: 조건이 있으면 A-19, 없으면 A-08. 결과 위에 `criteria[].display` 칩(블로킹이면 '반드시 일치', `notes`는 칩 아래). 표에 '일치' 칸: `mode=similar`면 `score` 백분율, 조건마다 `matched[]`를 `✓ / ✗ / – 값 없음`으로(라벨은 같은 `prop_key`의 `criteria` 라벨). 쪽 넘김 '이전·다음'(서버 `total`·`page`·`size`)
- **검색어 칸**: 조건이 있으면 `disabled`, 설명 "속성 조건을 지우면 품번·규격 검색을 쓸 수 있습니다"
- **오류**: 422 `INVALID_CRITERIA`는 `details.errors`를 `prop_key`로 칸에 붙인다(`aria-invalid`·`aria-describedby`, DESIGN.md 'Validation Failure' 스타일). 칸이 없는 오류·`SEARCH_TOO_BROAD`·`CLASS_NOT_FOUND`·`INVALID_REQUEST`는 `ErrorBanner`(서버 `message`)
- **`web/src/api/client.ts`**:
  ```ts
  // A-19
  export const searchParts = (body: PartSearchIn) => request<PartSearchPage>('POST', '/parts/search', body);
  // A-20
  export const listSearchProperties = (classCode: string) =>
    request<SearchPropertyView[]>('GET', `/classes/${seg(classCode)}/search-properties`);
  ```
- 화면은 일치·점수·조건 해석을 계산하지 않는다. 값·문장은 텍스트 노드로만 그린다

---

## 6. 오류·경합·멱등·보안 검토

| 항목 | 검토 |
|---|---|
| 멱등 | A-19·A-20은 읽기 전용. 같은 요청은 같은 데이터에 같은 결과(정렬이 전순서: 점수·`created_ms`·품번) |
| 계획 독립성 | 같은 요청은 좁힌 경로와 전체 훑기에서 결과가 같다(PS20 불변식, 7.1·7.2 테스트) |
| 경합 | 한 읽기 트랜잭션(read committed). scope 사이에 클래스가 바뀐 품목이 두 번 읽힐 수 있어 `part_no`로 지운다(PS10). 쪽 넘김 사이 등록으로 쪽 경계가 밀릴 수 있다(A-08과 같은 성질) |
| 스냅샷 경합 | 요청 하나는 스냅샷 하나만 쓴다(PS13). A-20과 A-19 사이 sync로 속성이 사라지면 `unknown_property` |
| 조용한 잘림 | 없음. 후보 초과는 422(PS11), 긴 값은 거절(PS19), 키가 많으면 좁히지 않을 뿐 결과는 같다(PS20) |
| 숫자 예외 | 큰 수는 숫자로 읽지 않아 `InvalidOperation`이 나지 않는다(BUG-003, PS21) |
| 정규식 | value_patterns는 길이 상한 뒤에만. 검색은 그 전에 길이를 거절한다(PS14 ④) |
| Cypher | 상수 쿼리, 파라미터 바인딩만(원칙 12). 속성 이름은 쿼리에 없다. 출처·소유 속성 비교가 없어 `test_query_null_safety` 규칙에 걸리지 않는다 |
| 신뢰할 수 없는 입력 | 스키마 경계(PS22)가 파싱 직후 막고, 의미 단계 상한(PS19)이 settings로 막는다. 속성 키는 서버 정의 목록만, 개념은 스냅샷 코드·표기로만 풀린다. 오류 문장의 원문은 상한 안이고 텍스트 노드로만 그린다. 본문 바이트 상한은 후속(9절) |
| 비용·DoS | 인증이 없는 뼈대라 누구나 검색할 수 있다(A-08과 같다). 한 요청 비용은 `max_scan`으로 묶인다. 요청 수 제한·결과 캐시는 범위 밖 |
| 원칙 | 1: 이름 분기 없음. 2: 노드 밖 기능, 스냅샷만. 3: LLM 없음. 4·14: 풀리지 않는 값은 거절, 개념은 선택 가능한 코드로만 비교. 9: Protocol로만. 12·16: 위 |
| 데모 백엔드 | `InMemoryProductRepo.search_candidates`로 같은 동작 |

---

## 7. 테스트 계획

### 7.1 단위(`-m "not neo4j"`)

- **`tests/unit/test_normalizing.py`(새, U1)**: 옮긴 함수의 대표 경우(단위 변환, 단위 없음, 바꿀 수 없는 단위, 숫자 아님, 개념 코드·표기·모호, value_patterns·추정). BUG-003: 정수부 15자리는 숫자, 16자리는 원문 그대로 + 메모, `"1" + "0"*26 + " mm"`에서 예외 없음, 변환으로 상한을 넘는 값(정수부 14자리 m → mm)은 원문 그대로. 기존 `test_normalize_validate.py`와 gold는 그대로 통과
- **`tests/unit/test_normalize_validate.py`(U1, 한 경우 추가)**: 정수부 16자리 decimal이 노드를 지나 validate `format`(기존 코드·기존 문장)이 되고, 노드는 예외를 내지 않는다
- **`tests/unit/test_part_search.py`(새, U2)**, 픽스처 온톨로지로:
  - `search_properties`: 리프 순서(핵심 먼저), 상위(Bolt) 합집합과 flangeDiameter `partial`, `kinds`, `key`·`blocking`, 개념 선택지(그룹 Stainless `expands_to`=[SUS304, SUS316]), 없는 분류 → `ClassNotFound`
  - `interpret` 분기마다: "m8"→M8, "8 mm"→M8 `inferred` + 메모, pattern 불일치 메모, "2.5 cm"→25, 단위 없음 메모, "3 kg"→`unit_unconvertible`, "abc"→`not_a_number`, 정수부 16자리→`not_a_number`, "스텐304"→SUS304, "스테인리스"→펼침 + 메모, "없는재질"→`unresolved_concept`, null 표기→`empty_value`, **null 표기와 같은 코드의 개념(테스트 스냅샷에 code "NA")→그 개념(PS24)**, 길이 초과→`value_too_long`, **길이를 넘는 decimal(앞부분만 보면 숫자)→`not_a_number`가 아니라 `value_too_long`(순서 고정)**, string에 range→`range_not_allowed`, min>max(단위 섞어)→`min_greater_than_max`, 범위 밖 속성→`unknown_property`, 같은 속성 두 번→`duplicate_property`(두 번째 index), 조건 수 초과→`too_many_criteria`(index None, 다른 검사 전), 오류 여럿이 한 번에, 블로킹 정확 일치·범위 허용오차 미적용 메모
  - `match`: 블로킹 string은 정확 일치("A"와 "a" 불일치, 비블로킹 string은 casefold 일치), 핵심 decimal 허용오차 경계(30 vs 30.2 일치, 30.21 불일치), **범위 30~30은 30.2를 찾지 않음(PS5)**, 비핵심 decimal 허용오차 0, relative 허용오차(테스트 스냅샷), 범위 경계 포함·열린 끝, 개념 집합, 값 없음 → None, 숫자 아닌 저장값 → False, bool 저장값
  - `score`·`keep`: 가중치, 값 없음은 분모에 남음, `all`, `similar` 임계값 경계(= 남음), 블로킹 불일치는 점수와 무관하게 빠짐, **PS7 예시(블로킹 + 비핵심 → 비핵심 불일치도 0.667로 남고 순위만 뒤)**, 가중치 합 0
  - 정렬: 점수 → `created_ms` 내림차순(None 맨 뒤) → 품번, 반올림 동점, 소수 자릿수가 다른 시각 문자열에서도 시간순
  - `fetch_plan`: 블로킹 조건 → 키 1개(`blocking_key()`와 같은 문자열), 개념 펼침 → 키 여러 개, `max_blocking_keys` 초과 → 범위 전체, `max_blocking_keys=0` → 항상 범위 전체, 블로킹 조건 없음 → 범위 전체, 계열 없는 클래스, 계열 둘(테스트 스냅샷) → 두 scope
  - **불변식(PS20)**: 메모리 저장소에 대소문자만 다른 블로킹 값, 허용오차 경계 값, 여러 계열, 값 없음 품목을 넣고, 요청 표(블로킹 있음·없음, all·similar, 개념 그룹, 상위 분류)마다 기본 settings와 `max_blocking_keys=0` settings의 `search` 결과가 같다(items·순서·점수·total)
  - `search`(가짜 저장소): limit+1 반환 → `SearchTooBroad`(narrow_by 라벨), 같은 `part_no` 두 번 반환 → 한 번만, 쪽 넘김·`size` 생략·`PageTooLarge`, `scanned`
- **`tests/unit/test_memory_product_repo.py`**: `search_candidates` 키·클래스 교집합, 여러 scope 합, 중복 제거, limit에서 멈춤, 메타 필드 제외, `created_at`·`created_ms`
- **`tests/unit/test_config.py`**: `part_search` 로드, 검사 실패마다(`page_size > max_page_size`, `max_page_size > 1000`, `max_criteria > 64`, `similar_min_score = 0`, `non_key_weight = 0`), `normalize.max_value_length > 256`, `decimal_places`가 정밀도를 넘는 경우
- **`tests/unit/test_import_boundaries.py`**: `normalizing.py`(langgraph·registry.nodes·registry.context·registry.state·registry.issues 금지), `part_search.py`(registry.nodes·registry.state·registry.issues·langgraph·neo4j·sqlalchemy·registry.api 금지)
- **`tests/unit/test_api.py`(U3)**: 경로 목록에 `("POST", "/api/v1/parts/search")`, `("GET", "/api/v1/classes/{class_code}/search-properties")`. A-19 시드: Bolt + M8 + "Stainless" + 25~35 → P-00000000001·P-00000000003(PS12 정렬. P-00000000002는 M10이라 빠짐), HexBolt만 → P-00000000001, similar(length 28~29) → 두 품목 점수 < 1, `criteria` 해석, 404 `CLASS_NOT_FOUND`, 422 `INVALID_REQUEST`(`kind` 없음, range에 min·max 없음, equals에 min, 빈 criteria, 65개 criteria, 257자 값, size 1001, settings 상한 초과 size), 422 `INVALID_CRITERIA`(details.errors가 `CriterionError`로 검증), 422 `SEARCH_TOO_BROAD`(작은 `max_scan` settings). A-20 200·404
- **`tests/unit/test_contracts.py`**: `CriterionErrorReason` == `part_search.CRITERION_ERRORS`, 경계 상수가 스키마에 드러남(`maxItems` 64, `maxLength` 256, 판별자 `kind`, `minProperties` 3), 예시 이름·`contracts/` 최신(기존 테스트)
- **`tests/unit/test_demo_backend.py`**: 데모 백엔드에서 A-19 한 번

### 7.2 Neo4j(`@pytest.mark.neo4j`)

- **`tests/integration/test_part_search_neo4j.py`(새, U2)**:
  - `PROFILE SEARCH_CANDIDATES_BLOCKED`에 `NodeIndexSeek … p:Part(blocking_key)`, `PROFILE SEARCH_CANDIDATES_SCOPE`에 `pc:Class(code)` 인덱스 탐색(`NodeUniqueIndexSeek`)이 있고, 둘 다 `NodeByLabelScan`·`AllNodesScan`이 없다(test_dedupe_neo4j.py:126-129와 같은 연산자 목록 방식)
  - **저장소 동등성**: 같은 scope·limit 표에서 `Neo4jProductRepo`와 `InMemoryProductRepo`의 결과가 같다(`test_product_web_neo4j.py`의 `repos` 픽스처 방식). `created_ms`는 같은 시각을 같은 밀리초로
  - **불변식(PS20)**: 7.1의 요청 표를 Neo4j 저장소로 돌려, 기본 settings와 `max_blocking_keys=0`의 `search` 결과가 같다
  - limit에서 멈춤, 중복 제거
- **`tests/integration/test_api_neo4j.py`(U3)**: A-19 한 경우를 실제 Neo4j로

### 7.3 웹(vitest, fetch 대역은 계약 스키마로 검사)

- **`web/src/test/classPicker.test.tsx`(새, U4)**: 리프 20개·긴 라벨 트리 → 빠른 버튼 6개(부품 수 순서), 패널 열기, 상위 분류 선택 → `?class=Bolt`, 활성 칩과 ×, `title`·`truncate`, Esc 닫힘과 포커스 복귀, 바깥 클릭, 거르기(조상 유지), 선택 경로 펼침, A-15 실패면 '전체'만, 순수 함수, 사이드바 '모든 분류…'
- **`web/src/test/searchQuery.test.ts`(새, U5)**: 주소 ↔ 조건 왕복(같음·범위 한쪽·양쪽), 모르는 키 무시, 빈 값 제외, 본문이 판별 유니온 모양
- **`web/src/test/partSearch.test.tsx`(새, U5)**: 'ALL'이면 안내만, A-20 칸이 서버 순서·서버 라벨로(대역 라벨을 바꿔 하드코딩 없음 확인), 개념 선택지, '찾기' → POST 본문이 `PartSearchIn` 스키마에 맞음, 결과 칩·일치 칸·similar 점수, `INVALID_CRITERIA` 칸 오류, `SEARCH_TOO_BROAD` 배너, 검색어 칸 비활성, 분류 바꾸면 조건 지움, 쪽 넘김
- 기존 `parts.test.tsx`는 그대로 통과('ALL'이 아닐 때만 A-20)

---

## 8. 구현 단위

```
U1 정규화 분리 + BUG-003 ─▶ U2 검색 코어 ─▶ (C0 계약, 슈퍼바이저) ─▶ U3 API ─▶ U5 웹 속성 검색 ─▶ U6 문서
U4 웹 분류 필터(#14) ───────────────────────────────────────────────────▶ U5(PartsPage.tsx를 U4 뒤에)
(U4는 U1~U3과 병렬)
```

| 단위 | 범위 | 소유 파일 | 선후·병렬 | 완료 기준 명령 |
|---|---|---|---|---|
| U1 정규화 분리 + BUG-003 | 4.7절, 10절. 이동 + 큰 수 수정, `Settings`의 정밀도 검사 | 새 `src/registry/normalizing.py`, `src/registry/nodes/normalize.py`, `src/registry/config.py`(정밀도 검사 한 줄), 새 `tests/unit/test_normalizing.py`, `tests/unit/test_normalize_validate.py`(한 경우), `tests/unit/test_config.py`, `tests/unit/test_import_boundaries.py`(normalizing 규칙) | 선행 없음. U4와 병렬 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`. **gold 기대값(`data/gold/`)을 고쳐야 하거나 gold test 결과가 바뀌면 멈추고 보고한다**(이 수정은 정수부 16자리 이상만 건드려 gold에는 영향이 없어야 한다) |
| U2 검색 코어 | 4.3·4.4·4.6절, PS3~PS15·PS19~PS21·PS24 | 새 `src/registry/part_search.py`, `src/registry/config.py`(`PartSearchSettings`, 경계 검사), `settings.yaml`, `src/registry/stores/product_repo.py`(`CandidateScope`, Protocol 선언, Neo4j 구현), `src/registry/stores/memory_product_repo.py`, `src/registry/stores/product_queries.py`, 새 `tests/unit/test_part_search.py`, `tests/unit/test_memory_product_repo.py`, `tests/unit/test_config.py`, `tests/unit/test_import_boundaries.py`(part_search 규칙), 새 `tests/integration/test_part_search_neo4j.py` | U1 뒤. 경계 상수(contracts)는 C0가 먼저 들어가면 import하고, U2가 먼저면 C0와 같은 이름·값으로 contracts.py에 상수만 먼저 둔다(슈퍼바이저가 순서 결정). `search()`의 `PartSearchIn` 연결은 C0 뒤 | `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/integration/test_part_search_neo4j.py`(Docker) |
| C0 계약(슈퍼바이저) | 4.1절 코드 조각, `CONTRACT_VERSION` "4" | `src/registry/contracts.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성) | 2차 묶음 공통 단위 | `uv run registry contracts export && pnpm --dir web gen:types`, `uv run pytest -q tests/unit/test_contracts.py` |
| U3 API | 4.2절, PS1·PS2·PS14·PS16 | `src/registry/api/routes_parts.py`, `src/registry/api/views.py`(`part_search_page`, `search_property_views`, `_display` 재사용), `src/registry/contract_examples.py`, `contracts/`(재생성), `web/src/contract.gen.ts`(재생성), `tests/unit/test_api.py`, `tests/unit/test_contracts.py`, `tests/unit/test_demo_backend.py`, `tests/integration/test_api_neo4j.py` | U2·C0 뒤 | `uv run registry contracts export && pnpm --dir web gen:types`, `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/integration/test_api_neo4j.py`(Docker), 데모 백엔드에서 `curl -X POST 127.0.0.1:8000/api/v1/parts/search -H "Content-Type: application/json" -d '{"class_code":"Bolt","criteria":[{"kind":"equals","prop_key":"threadSize","value":"M8"}]}'` |
| U4 웹 분류 필터 | 5.1절, CF1~CF6 | 새 `web/src/components/ClassPicker.tsx`, `web/src/pages/PartsPage.tsx`(필터 블록, 분류 칸, router state), `web/src/components/Layout.tsx`, 새 `web/src/test/classPicker.test.tsx` | 선행 없음(A-15만). U1~U3과 병렬 | `pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test && pnpm --dir web build` |
| U5 웹 속성 검색 | 5.2절 | 새 `web/src/pages/parts/SearchPanel.tsx`, 새 `web/src/pages/parts/searchQuery.ts`, `web/src/pages/PartsPage.tsx`, `web/src/api/client.ts`, 새 `web/src/test/partSearch.test.tsx`, 새 `web/src/test/searchQuery.test.ts` | U3·U4 뒤 | U4와 같은 pnpm 명령 + 데모 백엔드와 `pnpm --dir web dev`로 Bolt·M8·스테인리스·25~35 검색을 눈으로 확인 |
| U6 문서 | PRD #web-api(A-19·A-20 행, '부품 속성 검색' 항목), #nodes(normalize의 큰 수 처리 한 줄, BUG-003), #storage(settings `part_search`, `normalizing.py`), #neo4j(새 쿼리 둘·인덱스 변경 없음), #layout, DECISIONS(PS·CF 요약, BUG-003, '부품 검색 범위' 행 '끝', 9절 후속을 미결 표로) | `docs/PRD.md`, `docs/DECISIONS.md`, `README.md`(API 목록이 있으면 한 줄) | U5 뒤 | 문서 대조(PRD 경로·오류 코드 = `routes_parts.py`·`part_search.py`), `uv run pytest -q -m "not neo4j"` |

### 8.1 다른 CR과 겹칠 수 있는 파일

| 파일 | 이 CR이 하는 일 | 겹침 처리 |
|---|---|---|
| `src/registry/contracts.py` | 4.1절 모델·상수 추가(기존 모델 불변) | C0에서 슈퍼바이저가 합친다 |
| `contracts/`, `web/src/contract.gen.ts` | 생성물 | 머지 뒤 다시 생성한다(손으로 합치지 않는다) |
| `src/registry/contract_examples.py` | 예시 추가 | 사전 항목 충돌만. 둘 다 남긴다 |
| `src/registry/api/views.py`, `routes_parts.py` | 함수·라우트 추가 | 순서만 |
| `web/src/api/client.ts` | 함수 둘 | 줄 단위 충돌만 |
| `settings.yaml`, `src/registry/config.py` | 새 절 `part_search`, `Settings` 검사 두 줄(U1·U2) | 절 단위라 충돌이 작다 |
| `src/registry/stores/product_repo.py`, `memory_product_repo.py`, `product_queries.py` | 메서드·쿼리 추가 | Protocol을 고치는 다른 CR이 있으면 슈퍼바이저가 순서를 정한다 |
| `src/registry/nodes/normalize.py` | 순수 함수 이동 + BUG-003(U1) | **normalize 규칙을 바꾸는 다른 CR이 있으면 U1을 먼저 머지하고 그 CR이 `normalizing.py`를 고치게 한다** |
| `web/src/pages/PartsPage.tsx`, `web/src/components/Layout.tsx` | U4·U5 | 부품 화면·사이드바를 고치는 다른 CR과 순서를 정한다 |
| `tests/unit/test_api.py`, `test_contracts.py`, `test_import_boundaries.py`, `test_config.py`, `test_normalize_validate.py` | 항목 추가 | 줄 단위 충돌만 |
| `docs/PRD.md`, `docs/DECISIONS.md` | U6 | 묶음 끝에 한 번에 |

---

## 9. 남은 위험·후속

**위험**
- **규모**: 좁혀지지 않는 검색은 범위 품목을 다 읽는다. 한 분류의 품목이 `max_scan`을 넘으면 블로킹 값을 넣어야 검색된다(422 문장이 알린다)
- **쪽마다 다시 읽기**: 쪽을 넘길 때마다 후보를 최대 `max_scan`행 다시 읽고 다시 점수를 매긴다. 지금 규모에서는 문제가 없다. 결과 캐시·커서는 후속
- **쪽 경계 밀림**: 쪽 넘김 사이의 등록으로 경계가 밀린다(A-08과 같다)
- **불변식의 전제**: PS20 불변식은 `:Part.blocking_key`가 그 품목의 값에서 `blocking_key()`로 만든 값과 같다는 전제(`UPSERT_PART`가 매번 다시 쓴다) 위에 있다. 사람이 Neo4j를 직접 고쳐 어긋나면 좁힌 결과와 전체 훑기 결과가 달라질 수 있다. reconcile에 이 검사를 넣는 것은 후속
- **`non_key_weight`·`similar_min_score` 값**: 처음 정한 값이다. 사용 표본으로 다시 정한다
- **요청 수·본문 바이트 제한 없음**: 인증·속도 제한이 없는 뼈대의 공통 위험. 스키마 경계(PS22)는 파싱 뒤의 울타리라 아주 큰 본문의 파싱 비용은 막지 못한다
- **U1이 노드 파일을 건드린다**: gold·`test_normalize_validate.py`가 그대로 통과하는지로 확인하고, gold가 바뀌면 멈춘다(U1 완료 기준)

**후속(이 CR 범위 밖)**
- JSON 본문 크기 미들웨어(모든 JSON API 공통, 상한은 settings `api` 절)
- 대규모 검색: 값 노드(`:PartValue {prop, num, text}` + 고정 복합 인덱스) 모델(그래프 모델 변경, 고정 DDL이라 원칙 12와 맞는다), 또는 ERP 쪽 검색 색인
- 검색 결과 캐시(스냅샷 버전·조건·마스터 변경 시각을 키로), reconcile의 `blocking_key` 정합 검사
- 숫자 거리 점수, '값 없음' 조건, 하위 → 상위 개념 확장, `q`와 속성 조건 함께 쓰기
- 검토 화면의 '비슷한 기존 부품'을 A-19로, ERP·MES 대체품 찾기 API(A-19는 코드·정규형 값으로 동작하므로 그대로 쓸 수 있다)
- 검색 조건 저장·공유, CSV 내보내기, CLI `registry parts search`

**슈퍼바이저가 정할 것**
1. API 번호 A-19·A-20(가번호)의 묶음 전체 재번호
2. C0에 4.1절을 넣는 것과 `CONTRACT_VERSION` "4", U2가 C0보다 먼저 갈 때 경계 상수를 먼저 둘지
3. `ProductRepo.search_candidates` 추가와 settings `part_search` 값
4. U1(정규화 분리 + BUG-003)과 normalize를 고치는 다른 CR의 머지 순서
5. `PartsPage.tsx`·`Layout.tsx`를 고치는 다른 CR과 U4·U5의 순서

---

## 10. BUG-003 큰 숫자 정규화에서 `decimal.InvalidOperation`

- **증상**: decimal 속성 값의 정수부가 아주 크면(기본 `decimal_places=2`에서 정수부 27자리 이상, 예: `"1" + "0"*26 + " mm"`, 또는 단위 변환으로 그만큼 커진 값) normalize에서 처리되지 않은 `decimal.InvalidOperation`이 난다. 그래프 실행은 오류 처리(PRD #runtime)에 따라 그 검토 건을 실패로 끝내고, 다시 실행해도 같은 문서라 같은 곳에서 실패한다. CR-005의 검색 입력에서는 같은 함수로 500이 된다(db 검토에서 재현, 이 설계 세션에서도 `1e26` quantize가 `InvalidOperation`, `1e25`는 통과함을 확인)
- **원인**: `round_value`(`nodes/normalize.py:50-51`)가 `Decimal(str(value)).quantize(Decimal(1).scaleb(-places))`를 기본 문맥(정밀도 28자리)으로 한다. 결과 자릿수(정수부 + 소수 자리)가 28을 넘으면 `quantize`는 `InvalidOperation`을 낸다. 문서 값은 신뢰할 수 없는 입력이라 이 크기가 들어올 수 있고, `max_value_length`(64)는 이 길이를 막지 못한다
- **수정**(U1, PS21): `normalizing.py`에 `MAX_INTEGER_DIGITS = sys.float_info.dig`를 두고, `normalize_decimal`이 ① 읽은 숫자 ② 단위를 바꾼 값의 정수부 자릿수(`Decimal(str(v)).adjusted() + 1`, 1보다 작으면 1)가 상한을 넘으면 `Result(text)`(원문 그대로)와 메모를 돌려준다. 그러면 validate가 지금 규칙대로 `format`("숫자가 아닙니다", 등급은 온톨로지 `severity`)을 낸다. **새 이슈 코드·등록부 변경 없음**(issues.py `format`은 validate 단계 state 이슈). `round_value`에는 손대지 않고 상한 아래 값만 받게 한다. config는 `MAX_INTEGER_DIGITS + decimal_places ≤ decimal.getcontext().prec`를 검사한다
- **테스트**: `test_normalizing.py`(15자리 숫자, 16자리 원문, 27자리 예외 없음, 변환으로 넘침), `test_normalize_validate.py`(노드 → validate `format`, 예외 없음), `test_part_search.py`(검색은 `not_a_number`), `test_config.py`(정밀도 검사). gold는 그대로 통과해야 한다(U1 완료 기준)
- **영향**: 정수부 16자리 이상인 값만 바뀐다. 27자리 이상은 지금까지 늘 실패했고, 16~26자리는 지금까지 float로 읽혀(정밀도를 잃은 채) 통과했으나 이제 `format` 오류가 된다. 부품 치수로 이런 값은 없어야 하고 gold·시드에도 없다. 이미 등록된 품목은 다시 정규화하지 않으므로 바뀌지 않는다. 이전 작업 없음. U1에서 `data/seed/`·gold에 정수부 16자리 이상 값이 없음을 확인하고, 있으면 멈추고 보고한다

---

## 구현 중 달라진 점

U1~U6 구현에서 설계 본문과 달라진 것을 모았다. 본문(가번호 포함)은 그대로 두고 여기에만 적는다. 결정 요약은 `docs/DECISIONS.md`의 CR-005 절, 구현 기준 문안은 PRD #web-api('부품 속성 검색')·#nodes('정규화(04)의 값 규칙')·#neo4j('부품 속성 검색')·#storage(10.6절 `search_candidates`와 '부품 속성 검색의 정규화와 설정')다.

### API 번호: 가번호 → 확정 번호(슈퍼바이저, 9절 '정할 것' 1)

| 본문 가번호 | 확정 번호 | 경로 | 코드 |
|---|---|---|---|
| A-19 | A-22 | `POST /parts/search` (`PartSearchIn`) | `routes_parts.search_parts` |
| A-20 | A-23 | `GET /classes/{class_code}/search-properties` | `routes_parts.get_search_properties` |

코드·계약·웹·PRD·DECISIONS는 확정 번호만 쓴다(라우트 `summary`, `contracts.py` 주석·docstring, `web/src/api/client.ts`). 본문 3~8절의 A-19·A-20은 위 표로 읽는다. 묶음의 다른 번호는 CR-004 A-19~A-21, CR-006 A-24~A-28, CR-007 A-29~A-32다.

### 달라진 점

| 단위 | 자리 | 설계 | 구현 | 이유 |
|---|---|---|---|---|
| U1 | 큰 수 판정(PS21, 10절 '수정') | 정수부 자릿수 `Decimal(str(v)).adjusted() + 1`(1보다 작으면 1)이 상한을 넘으면 | `normalizing.is_too_large(value)`: 유한하지 않거나 `abs(value) >= 10**MAX_INTEGER_DIGITS`. 문자열이 아니라 수로 판정한다 | 자릿수 세기는 앞 0·지수 표기에 흔들린다. inf·nan도 같은 길(원문 그대로 → validate `format`)로 막는다 |
| U1 | 반올림 문맥(10절 '`round_value`에는 손대지 않고') | 기본 문맥(`decimal.getcontext()`, 정밀도 28) 그대로 | 모듈 문맥 `ROUND_CONTEXT = Context(prec=MAX_INTEGER_DIGITS + MAX_DECIMAL_PLACES + 1, rounding=ROUND_HALF_UP)`(정밀도 31)로 quantize한다. `MAX_DECIMAL_PLACES = sys.float_info.dig` | `getcontext()`는 스레드별이고 바뀔 수 있다(실행기 작업 스레드). 반올림 올림수(999…9.996 → 1000…0.00)로 정수부가 한 자리 늘 수 있어 한 자리를 더 둔다 |
| U1 | 정밀도 검사 자리(4.4절 `Settings`, 10절) | `Settings`에서 `MAX_INTEGER_DIGITS + decimal_places ≤ decimal.getcontext().prec` | `NormalizeSettings`가 `normalizing.fits_round_context(decimal_places)`로 검사한다(`15 + 1 + decimal_places ≤ 31`, 즉 `decimal_places ≤ 15`). `config.py`가 `normalizing`의 상수를 import하므로 `normalizing.py`는 설정·스냅샷을 타입 힌트로만 참조한다(순환 방지) | 한 절 안의 검사라 절을 넘는 `Settings` 검사가 필요 없고, 기준이 실행 시 문맥이 아니라 `ROUND_CONTEXT`다 |
| U1 | 테스트 경계(10절 '테스트') | 15자리 숫자, 16자리 원문, 27자리 예외 없음, 변환으로 넘침 | 같고, 앞 0·음수·inf/nan·변환 뒤 정확히 `10**15`(`"1000000000000 m"`)·스레드 문맥과 무관함을 더했다. 27자리(`"1" + "0"*26 + " mm"`)는 옛 `InvalidOperation` 경계(정수부 27 + 소수 2 > 28)의 회귀 표본이다 | 판정을 수로 바꾼 데 따른 경계를 고정한다 |
| U2 | 개념 펼침 | PS24 코드 정확 일치의 상위 개념은 `resolve_term`으로 펼침 | `CompiledOntology.selectable_under(code)`(읽기 API 한 줄, `compiled.py`)를 더해 검색 칸 `expands_to`와 조건 펼침이 같은 함수를 쓴다 | `resolve_term(code)`는 표기 표를 거쳐 같은 정규화 표기를 가진 다른 개념까지 합칠 수 있어 화면의 '하위 n종'과 실제 검색이 달라질 수 있다 |
| U2 | Neo4j 후보 읽기 | scope마다 `LIMIT 남은 수` | scope마다 `LIMIT limit`(= 남은 수 + 이미 읽은 수). 행이 LIMIT을 채웠는데 새 품목이 모자라면 LIMIT을 두 배로 다시 읽는다 | 앞 scope에서 읽은 품목이 다시 나오면 '남은 수'만 읽어서는 새 품목을 덜 읽어 `SEARCH_TOO_BROAD`를 놓친다(조용한 잘림) |
| U2 | `fetch_plan` scope 단위 | 계열마다 좁힘 판단 | 계열마다 scope 하나(계열 뿌리 코드순), 계열이 없는 클래스(계열 뿌리 위의 상위 분류 포함)는 맨 뒤 scope 하나. `max_blocking_keys`는 계열마다 적용하고, 키 수는 조합을 만들기 전에 곱으로 센다 | 계열 사이 키가 섞이지 않고, 개념 펼침 조합이 커도 키를 만들지 않는다 |
| U2 | 길이 검사(PS14 ④) | `max_value_length` 초과 | `clean_text`(NFKC·공백 정리)를 거친 길이로 본다 | `normalize_decimal`이 자르는 것은 정리된 문자열이다(NFKC는 길이를 늘릴 수 있다) |
| U2 | 코드 정확 일치(PS24) | 정확 일치 | 대소문자까지 같을 때만 코드다. "NA"는 개념, "na"는 null 표기(`empty_value`) | 화면은 코드를 보내고, 표기 해석은 그다음 단계(`resolve_term`)의 몫이다 |
| U2 | 메모리 `created_ms` | ISO를 밀리초로 | Neo4j `epochMillis`와 같이 밀리초 아래는 버리고, 시간대 없는 값은 UTC, 읽을 수 없거나 빈 값은 None(`created_at`도 None) | 두 저장소의 정렬이 같아야 한다(동등성 테스트) |
| U2 | 테스트 스냅샷 | 계열 둘·계열 없는 클래스·code "NA"·상대 허용오차 | `tests/part_search_util.py`가 픽스처를 복사해 Nut 계열(블로킹 threadSize·material, widthAcrossFlats 상대 0.05)과 개념 NA를 더한다. 계열 없는 클래스는 컴파일 검사(L1)가 막아 `model_copy`로 만든 스냅샷(메모리 단위 테스트만) | `ontology/`·`tests/fixtures/ontology`를 바꾸지 않는다 |
| U2 | 해석 메모 문장 | PS15 항목 | 문장은 `part_search.py` 상수·틀(BLOCKING_NOTE, RANGE_NO_TOLERANCE_NOTE 등). 허용오차가 분류마다 다르면 '분류마다 정한 허용오차' | 화면은 서버 문장을 그대로 보인다(U3·U5) |
| U3 | 계약 예시(4.1절) | 예시 일곱 | 같은 일곱을 시드 기준으로 만들고(`contract_examples.SEARCH_*`), 실제 라우트 응답과 같음을 테스트로 고정한다(`created_at`만 표시 시각 `SEARCH_CREATED_AT`로 맞춘다) | 예시가 실제 응답과 어긋나지 않게 한다 |
| U3 | 테스트 파일(7.1절, 8절 U3 소유 파일) | `tests/unit/test_api.py`에 경로·검색 경우 | 새 `tests/unit/test_part_search_api.py`(경로·성공·모양 오류·의미 오류·후보 초과·읽기 전용·A-23). `test_api.py`의 경로 목록(DECLARED)은 9.2절 원래 경로만 갖는다 | 공유 테스트 파일의 충돌을 줄인다 |
| U4 | 공용 트리 함수 자리(CF2·CF6) | `topClasses`·`findPath`·`filterTree`·`QUICK_CLASS_COUNT`는 `ClassPicker.tsx`, `leafClasses`는 `Layout.tsx` | 모두 새 `web/src/lib/classTree.ts`(`leafClasses` 포함). `Layout`·`ClassPicker`·`review/ClassPanel`·`classPicker.test`가 거기서 import한다 | 리프 순회를 한 벌만 두고 컴포넌트 파일 사이 import를 없앤다. 동작은 같다 |
| U5 | A-23을 부르는 때(5.2절, 7.3절 "'ALL'이 아닐 때만 A-20") | 분류가 'ALL'이 아니면 | 'ALL'이 아니고 '속성으로 찾기' 패널이 펼쳐졌을 때만(주소에 조건이 있으면 펼친 채 시작) | 패널을 열지 않는 목록 조회마다 칸 정의를 읽지 않는다 |
| U5 | 검색어(PS17) | 속성 검색 중 검색어(`q`) 칸을 끈다 | 끄는 데 더해 '찾기'가 주소의 `q`를 지운다(`searchQuery.writeSearch`) | 꺼진 칸에 남은 `q`가 숨은 조건이 되지 않게 한다(A-22는 `q`를 받지 않는다) |
| U5 | 실패한 검색 | (정하지 않음) | 검색이 실패하면 이전 결과를 지운다 | 오류와 옛 결과가 함께 보이지 않게 한다 |
| U6 | 본문 바이트 상한(PS22 '본문 바이트 상한은 후속', 9절 후속 첫 줄) | JSON 본문 크기 미들웨어는 후속 | CR-006 U1의 미들웨어(`api/body_limit.py`) 경로 표에 검색 행 `POST /api/v1/parts/search` 393,216바이트(settings `api.body_limit.routes`). 계산은 조건 64 × (문자열 3개 × 256자 × 6바이트 + 키·구두점 64) + 바깥 2048 = 301,056 → 384KiB(`settings.yaml` 주석). 테스트(`test_body_limit.py`): 배포 행 ≥ 경계를 채운 본문(유니코드 이스케이프·들여쓰기, 302,373바이트)이고 < 기본 상한, 그 본문은 라우트에 닿고(422), 넘는 본문은 Content-Length·청크 둘 다 413 `REQUEST_TOO_LARGE` | 문자당 6바이트(JSON 유니코드 이스케이프)면 기본 다국어 평면 문자는 어느 인코딩으로 보내도 들어간다. 이보다 큰 본문은 의미 상한(`max_criteria` 12, `max_value_length` 64)에서도 422라 정상 검색을 막지 않는다 |
| U6 | PRD #layout(8절 U6) | 디렉터리 트리에 새 파일 | 하지 않았다. 2차 묶음의 새 파일은 묶음 문서 마무리 단위가 한 번에 반영한다(슈퍼바이저 후속 결정) | CR별 문서 단위끼리 같은 트리를 고치는 충돌을 피한다 |
| U6 | README(8절 U6) | `README.md`에 API 목록이 있으면 한 줄 | 루트 `README.md`에는 API·화면 목록이 없어 `web/README.md` '화면' 표의 `/parts` 행에 A-22·A-23과 속성 검색·분류 필터를 적었다 | 화면 표가 있는 곳(CR-007 U4와 같다) |
| U6 | DECISIONS 결정 번호 | (정하지 않음) | CR-005 절은 새 번호 없이 이 설계서의 PS·CF·BUG-003을 그대로 쓴다 | 다른 CR이 같은 문서에 동시에 덧붙이므로 접두어 충돌을 피한다 |
| B2-FIX-B | A-22 상한·후보 읽기 | 게이트·시한 없음, `created_ms = p.created_at.epochMillis`, `page` 상한 없음 | 동시 검색 `ConcurrencyGate(part_search.max_concurrent=4)`, 자리가 없으면 429 `SEARCH_BUSY`(`Retry-After` = `query_timeout_seconds` 올림). 후보 읽기는 `Neo4jClient.read_timed`(`unit_of_work` 시한 `part_search.query_timeout_seconds=10`)이고 넘으면 `SearchTimedOut` → 503 `SEARCH_TIMEOUT`. `created_ms`는 `created_at IS :: ZONED DATETIME`일 때만(아니면 null, 맨 뒤). LIMIT 두 배 재읽기는 INFO 로그. `page`는 1~`PAGE_MAX` | FastAPI 스레드 풀에서 무거운 검색이 몰리면 다른 API까지 막힌다. 문자열 `created_at` 하나가 검색 전체를 실패시켰다. 큰 `page`의 422는 목록 API 공통 규칙이다 |

### 9절 '슈퍼바이저가 정할 것'의 결과

1. 재번호: 위 대응표(A-22·A-23)
2. C0가 4.1절을 그대로 넣었고 `CONTRACT_VERSION`은 "4"다. C0가 U2보다 먼저 머지돼 U2는 경계 상수를 `registry.contracts`에서 import했다(먼저 둘 필요가 없었다)
3. `ProductRepo.search_candidates`·`CandidateScope`와 settings `part_search` 값은 설계(4.3·4.4절) 그대로다
4. U1을 먼저 머지했고, 그 뒤 `nodes/normalize.py`·`normalizing.py`를 고친 다른 CR은 없다
5. `PartsPage.tsx`는 U4 → U5 순서로 고쳤다. `Layout.tsx`는 U4(사이드바 빠른 목록) 뒤에 CR-007 U3이 다른 구역('온톨로지')을 더했다
