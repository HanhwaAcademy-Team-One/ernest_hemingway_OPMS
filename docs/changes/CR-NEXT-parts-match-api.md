# CR-NEXT 부품 매칭 API(`POST /parts/match`)와 요청↔품번 전달 약속

- 상태: **보류(11/11 `main-07` 전달: PDM이 관리 기능(부품 관리·BOM 가져오기·MES 요청·OPMS 등록 요청·규칙 편집)을 삭제하고 조립 작업자용 조회 중심 화면으로 바뀌는 중. PDM이 삭제 영향을 정리할 때까지 이 문서의 `POST /parts/match`와 PDM의 신규 부품 요청 흐름(A-01~A-10 검토 경로 사용)은 보류. 삭제하지 않는다).** 설계 결정은 확정, 구현은 아직 시작하지 않았다(미구현). `ontology/`·`src/`·`tests/`·`contracts/`는 이 문서로 바꾸지 않았다. 구현은 6절의 승인 뒤에 한다.
- 작성: 2026-11-11, 브랜치 `PDM`. 관련: `CR-NEXT-onto-pdm-merge-prep-changes.md`(같은 DB·품번 확인), `CR-NEXT-part-relation-rule.md`(`fit_check`, 같은 계약 버전 5 → 6 승인 절차에 묶는다).
- 근거: `similarity.py`(`score_candidates`·`dedupe_scope`), `stores/product_repo.py`(`find_candidates`), `contracts.py`(`PartSearchIn`·`DocumentView`·`CandidateSummary`·`DupCandidate`), `nodes/normalize.py`(`normalize_value`), `settings.yaml`(`dedupe`).

## 0. 확정한 결정(11/11)

| # | 결정 | 상태 |
|---|---|---|
| 1 | PDM의 자체 품번 발급기는 실제 연동 모드에서 끄고 **단독 시연 모드에만** 남긴다 | 확정(PDM 쪽 변경, 미구현) |
| 2 | PDM이 아직 갖고 있지 않은 OPMS `:Part`를 가져오는 것은 **사람 확인 후**에 한다 | 확정(PDM 쪽 화면·규칙, 미구현) |
| 3 | 신규 품번은 `record_origin='pdm'` 입구를 **만들지 않고** 기존 검토 경로(A-01~A-10)로 받는다 | 확정. OPMS 코드 변경 없음 |
| 4 | OPMS에 `POST /parts/match`(+ batch) 매칭 API를 추가한다. `fit_check`와 같은 **계약 버전 5 → 6** 승인 절차에 묶는다 | 확정, **미구현, 보류**(PDM 방향 변경). 계약 5→6은 `fit_check`(우선 유지)만으로도 올라간다 |
| — | 온톨로지 관리자가 사용자 본인인지는 미답. **`main` 병합·PR은 계속 보류** | 열린 점 |

## 1. 목적과 원칙

- PDM이 CAD 부품(이름·치수·재질 등)을 OPMS 마스터의 기존 `:Part`와 **같음 / 후보 / 없음**으로 맞춘다. 결과는 PDM 화면이 **서버가 준 판정 그대로** 보인다(CLAUDE.md '화면에서 판단하지 않는다').
- 판정 규칙은 파이프라인 `dedupe` 노드와 **같은 순수 함수**를 쓴다(`similarity.score_candidates`). PDM이 같은 DB를 직접 조회해 점수를 다시 계산하지 않는다(규칙이 두 곳이 되지 않게).
- 읽기 전용이다. `:Part`를 만들거나 바꾸지 않는다. 라우트는 service를 부르고 계약 모델로 응답만 한다(CLAUDE.md '하지 말 것').
- `Protocol` 시그니처는 늘지 않는다(`ProductRepo.find_candidates`가 이미 있다. 구현 때 확인).

## 2. 계약 초안

`PartSearchIn`(A-22)의 모양과 상수 이름 규칙을 따른다. 숫자 상한은 계약 상수와 `settings.api`가 같아야 한다(`SPLIT_EXCLUDE_MAX`처럼 테스트가 비교).

### 2.1 요청

```python
MATCH_SCHEMA_MAX_VALUES = 30      # 항목 하나의 속성 값 수(핵심 속성 + 여유)
MATCH_SCHEMA_MAX_ITEMS = 50       # batch 한 번의 항목 수(settings split.max_candidates와 같은 값으로 시작)

class PartMatchValueIn(ContractModel):
    """CAD·사양에서 읽은 속성 값 하나. 원문 텍스트로 받고 서버가 정규형(개념 코드·기준 단위)으로 바꾼다."""
    prop_key: SearchText
    text: SearchText | None           # 예: "M4", "15 mm", "스텐304". null이면 '값 없음'(비교에서 빠지고 후보까지만)
    approximate: bool = False         # CAD 근사 치수 등. true면 확정하지 않는다(capped, 후보까지만)

class PartMatchIn(ContractModel):
    """A-44 요청 한 건."""
    class_code: SearchText            # 리프 분류. 상위 분류(예: Bolt)는 422 INVALID_REQUEST(어느 핵심 속성을 쓸지 정할 수 없다)
    values: list[PartMatchValueIn] = Field(min_length=1, max_length=MATCH_SCHEMA_MAX_VALUES)
    supplier: SearchText | SkipJsonSchema[None] = None            # 협력사 코드(있으면)
    supplier_part_no: SearchText | SkipJsonSchema[None] = None    # 있으면 협력사 품번으로 먼저 찾는다(via=supplier_part_no, 점수 1.0 confirmed)
    limit: Annotated[int, Field(ge=1, le=SEARCH_SCHEMA_MAX_PAGE_SIZE)] | SkipJsonSchema[None] = None  # 생략하면 settings.dedupe.top_k

class PartMatchBatchIn(ContractModel):
    """A-45 요청."""
    items: list[PartMatchItemIn] = Field(min_length=1, max_length=MATCH_SCHEMA_MAX_ITEMS)   # PartMatchItemIn = PartMatchIn + client_ref
```

- `client_ref`: PDM이 항목을 알아보는 문자열(`pdm_item_id` 등). 서버는 해석하지 않고 그대로 돌려준다(키·경로·멱등 검사에 쓰지 않는다, 원칙 13).
- `PartMatchValueIn.text`는 신뢰할 수 없는 입력이다. 길이는 `SearchText` 상한을 따르고, 응답에는 정규형 값과 서버가 만든 문구만 싣는다(원칙 16).

### 2.2 응답

```python
MatchVerdict = Literal["confirmed", "suspected", "none"]     # PDM 화면 표시: 같음 / 후보 / 없음

class PartMatchCandidate(ContractModel):
    part_no: str
    class_code: str
    verdict: Literal["confirmed", "suspected"]
    score: float                      # 0~1, settings.part_search.round_digits 자리
    capped: bool                      # 값이 비었거나 근사라 후보까지만
    class_capped: bool                # 같은 계열의 다른 분류라 후보까지만
    via: Literal["supplier_part_no", "key_props"]
    matched: list[PartMatchProp]      # 핵심 속성 순서(온톨로지 key_properties 순서)
    conflicts: list[PartMatchConflict]

class PartMatchProp(ContractModel):
    prop_key: str
    label: str
    hit: bool | None                  # None: 비교에서 뺐다(값이 없다)
    doc_display: str | None           # 요청 값의 정규형 표시
    part_display: str | None          # 부품 값 표시

class PartMatchView(ContractModel):
    verdict: MatchVerdict             # 후보 중 가장 높은 판정. 후보가 없으면 "none"
    candidates: list[PartMatchCandidate]
    class_code: str
    ontology_version: str             # 판정에 쓴 현재 스냅샷 버전
    warnings: list[str]               # 서버가 만든 문구(값을 해석 못 한 속성, 개념 미해소 등. 닫힌 코드 + 고정 문장)
    scope_total: int | None           # 비교한 후보 수(블로킹 키로 좁힌 뒤). 화면 안내용

class PartMatchBatchView(ContractModel):
    results: list[PartMatchResultItem]   # 요청 순서대로. PartMatchView + client_ref + error(항목별 실패)
```

### 2.3 정렬·상한

| 항목 | 정함 |
|---|---|
| 후보 정렬 | `(-score, part_no)`. `similarity.score_candidates`의 정렬과 같다 |
| 후보 수 | 요청 `limit` 또는 `settings.dedupe.top_k`(지금 5). 요청이 설정 상한(`part_search.max_page_size`)을 넘으면 422 `INVALID_REQUEST` |
| 판정 기준 | `settings.dedupe.confirmed` 0.95 이상·`capped`·`class_capped` 아님이면 `confirmed`, `suspected` 0.70 이상이면 `suspected`, 미만은 버린다. 값은 파이프라인과 같은 설정이다 |
| batch 항목 수 | `MATCH_SCHEMA_MAX_ITEMS`(50)·`settings.api`의 새 키. 넘으면 422 |
| 항목별 실패 | 한 항목의 오류(알 수 없는 분류, 상위 분류 등)가 다른 항목을 막지 않는다. `error` 코드로 그 항목에만 표시 |
| 후보 조회 시간 | 기존 `search_timeout_seconds`(`ProductRepo.search_candidates`와 같은 방식). 넘으면 `SearchTimedOut` → 504 |
| 본문 크기 | `settings.api.body_limit`의 경로별 표에 `/parts/match`·`/parts/match-batch` 행을 더한다 |

### 2.4 서버 동작 순서(service 한 함수)

1. 현재 스냅샷을 읽고 `class_code`가 리프인지 확인한다.
2. 값마다 `nodes/normalize.normalize_value`와 `snapshot.convert_unit`으로 정규형으로 바꾼다. 해석 못 한 속성은 값 없음으로 두고 `warnings`에 코드로 남긴다. `approximate=true`는 `inferred`로 취급해 `capped`가 되게 한다.
3. `supplier`·`supplier_part_no`가 있으면 `ProductRepo.find_by_supplier_part`로 먼저 찾는다(`via=supplier_part_no`, 점수 1.0 `confirmed`, 파이프라인과 같음).
4. `similarity.dedupe_scope`로 범위(`family_root`, 블로킹 키)를 정하고 `ProductRepo.find_candidates`로 후보를 읽는다.
5. `similarity.score_candidates`로 점수·판정을 만든다. 판정 이름만 `confirmed`/`suspected` 그대로 내고, **'같음'·'후보' 문구는 PDM 화면이 붙인다**(서버는 코드만).

## 3. 요청↔품번 전달 약속(`doc_id` ↔ `part_no`)

신규 품번은 `record_origin='pdm'` 없이 **기존 검토 경로(A-01~A-10)**로 받는다(결정 3). 새 필드 없이 지금 계약으로 이어진다.

| 단계 | PDM이 하는 일 | OPMS 응답(지금 있음) |
|---|---|---|
| 1 | CAD 부품 목록을 사양서(csv·xlsx)로 올린다: `POST /documents`(A-01, 선택 `supplier`·`supplier_part_no`) | `doc_id`, `doc_no`, `review_id` |
| 2 | **`doc_id`와 PDM 쪽 요청 키(`pdm_item_id` 또는 요청 묶음 id)를 PDM이 저장한다.** OPMS는 PDM 키를 모른다(키는 서버가 만든 ULID뿐, 원칙 13) | — |
| 3 | `POST /documents/{doc_id}/process`(A-02)로 시작 | 202 |
| 4 | `GET /documents/{doc_id}/status`(A-03)를 폴링한다. 한 문서에 부품이 여럿이면 `candidates[]`(후보마다 `review_id`·`candidate_no`·`label`·`status`·`class_code`·**`part_no`**) | `DocumentView.status`, `part_no`, `candidates` |
| 5 | 후보의 `status = registered`가 되면 그 `part_no`를 읽는다. `rejected`·`failed`·`needs_review`면 PDM은 품번을 만들지 않고 사람 확인으로 둔다 | `part_no`(registered일 때만 채워짐) |
| 6 | `GET /parts/{part_no}`(A-09)·`/export`(A-10)로 값·분류·출처를 읽고 `(:PdmItem)-[:OF_PART]->(:Part)`를 잇는다. **`part_no`를 복사하지 않고 `:Part`를 참조한다**(PDM 설계 결정) | `PartView`·`PartExport` |

- **후보와 라벨의 매핑**: 한 문서에서 여러 후보가 나오면 PDM이 올린 표의 행 순서와 `candidate_no`·`label`로 맞춘다. 가능하면 사양서의 한 열(`CAD 부품명`)이 `label`에 실리는지 구현 때 확인한다(**미확인**). 안 되면 PDM이 행 순서(`candidate_no`)로 맞춘다.
- **완료 통지**: 지금은 폴링뿐이다. 통지(웹훅)는 만들지 않는다(승인 항목 아님, 필요해지면 별도 CR).
- **연결(link)이면**: 검토에서 기존 품번에 연결하면 `part_no`는 그 기존 품번이다. 이것이 PDM이 보기에 "새 품번이 아니라 기존 품번"인 경우다.
- **PDM이 미보유 `:Part`를 가져오는 것**(결정 2): `GET /parts`·`/parts/{part_no}`로 읽은 뒤 PDM 화면에서 **사람이 확인한 다음** `:PdmItem`을 만든다. 자동으로 만들지 않는다.

## 4. 재사용하는 것과 새로 만드는 것

| 재사용(코드 있음) | 새로 만든다(미구현) |
|---|---|
| `similarity.score_candidates`·`dedupe_scope`·`capped`·`class_capped` | service 함수 `match_part` |
| `ProductRepo.find_candidates`·`find_by_supplier_part` | 계약 모델 `PartMatch*`, `contracts/`·`web/src/contract.gen.ts` 재생성 |
| `normalize_value`·`convert_unit` | 라우트 A-44·A-45(`api/routes_parts.py` 쪽) |
| `settings.dedupe`(0.95·0.70·top_k) | `settings.api`의 batch 상한 키, `body_limit` 행 |
| `data/samples/robot/R04_expected_matching.csv`(응답 예시) | 시험(계약 예시·service·API) |

## 5. 같은 DB를 PDM이 쓰기 전에 필요한 것(문서에 남김)

- **`PROFILE_OF` 관계 보존 통합 시험**: PDM이 `(:MaterialProfile)-[:PROFILE_OF]->(:Concept)`로 OPMS 개념을 가리키는데, `ontology sync`의 `DELETE_STALE_CONCEPTS`(`DETACH DELETE`)는 YAML에서 빠진 `Concept`에 걸린 관계를 함께 지운다. **PDM이 이 DB에 실제로 쓰기 전에** (a) sync 전후로 `PdmItem`·`OF_PART`·`PROFILE_OF`가 보존되는지(개념이 남아 있는 경우)와 (b) 개념이 삭제되는 경우의 동작(관계는 사라지고 PDM 노드는 남는다)을 확인하는 Neo4j 통합 시험을 추가한다. **`tests/` 변경이라 승인이 필요하다.**
- 개발 DB `ontology sync` 자체는 **지금 보류할 이유가 없다**(PDM 라벨 0개, 삭제문이 라벨·키로 한정).

## 6. 승인 필요 항목

| 항목 | 종류 | 상태 |
|---|---|---|
| `POST /parts/match`·`/parts/match-batch`, 계약 모델 `PartMatch*`, `CONTRACT_VERSION` 5 → 6, `contracts/`·웹 타입 재생성 | 계약·웹 API(CLAUDE.md '멈추고 물어볼 것') | 방향 승인(결정 4), **구현 승인 대기** |
| `settings.api`에 batch 상한 키, `body_limit` 행 | settings | 대기 |
| 새 시험(계약 예시, service, API, `PROFILE_OF` 보존 통합 시험) | tests | 대기 |
| PRD 9.2절 A-44·A-45 행, 9절 계약 버전, DECISIONS 새 결정 | 문서(기준 문서) | 대기(`CR-NEXT-part-relation-rule-doc-changes.md`와 한 번에) |
| `record_origin='pdm'` | — | **만들지 않는다**(결정 3) |
| Protocol 시그니처 | — | 변경 없음(구현 때 확인) |
| 온톨로지 `ontology/` | — | 이 API는 변경 없음 |

## 7. 확인하지 못한 것

- 구현·실행 전부. 이 문서의 계약은 초안이며 이름·상수는 구현 때 `contracts.py` 규칙에 맞춘다.
- `CandidateSummary.label`에 사양서의 CAD 부품명이 실리는지(3절), `Protocol` 시그니처 증가 여부, 응답 크기·성능, PDM이 호출할 때의 인증(지금 API는 `127.0.0.1` 바인딩, 인증 없음. PRD에 없다).

## 8. PDM 쪽 질문에 대한 답과 계약 초안 보강(11/11, 읽기로 확인, 미구현)

### 8.1 `class_code`는 필수인가(2.1절 보강)

지금 초안은 **리프 필수**다. 분류를 모르는 CAD 부품(예: `Bolt_1`)을 위한 선택지:

| 선택지 | 동작 | 코드 확인 |
|---|---|---|
| A. 리프 필수(현재 초안) | 분류를 모르면 요청을 만들 수 없다 | — |
| **B. 상위 분류 허용(추천)** | `class_code`가 `Bolt`처럼 상위여도 계열 루트의 핵심 속성으로 비교한다. 후보 분류가 요청 분류와 다르면 **`class_capped`로 최대 '후보'** 가 된다(같음은 안 나온다) | `similarity.score_candidates`가 `class_capped = part.class_code != class_code`로 이미 처리하고 `Bolt`는 `key_properties`를 가진다. 구현 추가 없음 |
| **C. 분류 없이 이름만(추천, B와 함께)** | `class_code` 없이 `name_text`를 주면 **LLM 없이** 용어 표기 순위(`nodes/map_class.rank_candidates`, 결정적)로 `class_candidates`만 돌려주고 부품 매칭은 하지 않는다. PDM이 분류를 고른 뒤 다시 부른다 | 원칙 3: LLM은 파이프라인·제안·챗봇에서만. 용어에 없는 이름이면 후보가 0개일 수 있다(그때는 사람이 분류를 고른다) |

### 8.2 PDM이 A-01로 올리는 파일(확인한 값)

- 형식: **md·txt·xlsx·csv·pdf**(`uploads/policy.py ALLOWED_EXTENSIONS`, xlsx·pdf는 매직 바이트 검사). zip은 단건 불가, 묶음 업로드(A-26).
- 상한: **파일 5,000,000바이트**(`upload.max_bytes`, 요청 본문은 6,000,000). 1 MiB(1,048,576)는 JSON 요청의 기본 상한(`body_limit.default_bytes`)이지 업로드 상한이 아니다. 그 밖에 xlsx 시트 5, 시트당 행 500, 문서당 후보(부품) 50(`split.max_candidates`), 이름 255자. PDM이 CAD 부품 목록은 **csv 한 문서(표 행 = 후보 하나)** 로 올리는 것이 가장 단순하다.

### 8.3 서버 대 서버 호출(Host·Origin)

- `api/guards.py`(BUG-006): Host 머리의 호스트(포트 제외)가 `settings.api.request_guard.allowed_hosts`(지금 `127.0.0.1`·`localhost`)에 있어야 한다(아니면 400 `INVALID_HOST`). 쓰기 요청에 **Origin 머리가 있으면** Host와 같은 출처이거나 `allowed_origins`에 있어야 하고(아니면 403 `FORBIDDEN_ORIGIN`), **Origin이 없으면(서버 대 서버, curl) 통과**한다.
- 인증은 없고 `127.0.0.1` 바인딩 전제다. 같은 PC에서 `http://127.0.0.1:8000`을 Origin 없이 부르면 통과한다. 다른 호스트 이름·주소로 부르려면 `allowed_hosts` 변경(settings, 승인 필요)과 별도 인증 결정이 필요하다(PRD 범위 밖).

### 8.4 계약 버전과 품번 안정성

- 외부 노출: `GET /api/health`의 `contract_version`(지금 `"5"`, `Health` 모델), FastAPI `info.version`(`/openapi.json`, `/docs`)이 같은 값이다. 5 → 6으로 올리면 `Health`의 `Literal`과 `contracts/`·웹 타입이 함께 바뀐다(`check_contract_compat.py`로 호환 확인).
- `part_no`: 등록 후 **바뀌지 않는다**(`:Part`의 고유 키. 속성 변경 확장도 "클래스·품번은 바꾸지 않는다"이고 클래스가 틀리면 새 품번 등록 + 기존 폐기, PRD '등록 후 속성 변경'). **별도의 안정 ID는 없다**: `part_no`가 곧 키이고 `review_no`·`doc_no`는 표시 번호일 뿐 키가 아니다(원칙 13).

### 8.5 작업자용 쉬운 이유 문장

- **가능하다.** 선례: 온톨로지 제안 뷰의 닫힌 오류 코드(`error_code`)와 코드별 고정 문장(`error`, PRD 9.2 A-18). 이유 코드(`value_missing`·`approximate_value`·`other_class`·`length_differs` 등 닫힌 집합)에 한국어 문장을 매핑하는 표를 코드에 두고, **모든 코드에 문장이 있는지 시험으로 고정**한다.
- **추천: 선택 필드가 아니라 기본 포함.** `PartMatchCandidate.reasons: list[{code, text}]`와 `warnings: list[{code, text}]`. 문장은 서버가 코드와 온톨로지 한글 라벨로 만든다(예: "재질 값이 비어 있어 '같음'으로 확정하지 못했어요"). PDM이 문장을 만들지 않으므로 '화면에서 판단하지 않는다'와도 맞는다. 언어는 한국어 고정으로 시작한다.
