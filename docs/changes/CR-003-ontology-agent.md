# CR-003 온톨로지 제안 Agent: 클래스가 없는 부품의 온톨로지 생성과 연결

- 상태: **v2 승인(슈퍼바이저 opms-56, 사용자 위임, 2026-11-01).** 1차 검토(opms-25 교차 검토 + 슈퍼바이저 K1~K6·1R1~1R8·S1·S2)와 2차 검토(opms-db 보안·동시성·멱등성·계약 + 슈퍼바이저 F1~F5·2R1~2R13)를 반영했다
- 작성: 2026-11-01, 세션 opms-02(슈퍼바이저 opms-56 지시. 사용자가 이 기능을 직접 지시했고, 결정은 '묻지 말고 진행'으로 슈퍼바이저에게 위임했다고 전달받음. 작성 세션은 위임을 직접 확인하지 못했다)
- 기준: test/temp `1924000`(CR-002 머지 뒤), docs/PRD.md(앵커로 참조), CLAUDE.md, [기획 v2](CR-003-ontology-agent-plan.md), [사전 점검](CR-003-ontology-audit.md)(이하 '점검'), CR-001·CR-002 설계서
- 검토 번호: 1차는 K·1R·S, 2차는 F·2R. 본문의 근거 칸에 그대로 적는다
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 슈퍼바이저 위임으로 확정, 최종 보고에 그대로 싣는다):
  - settings.yaml 새 절 `ontology_proposal`
  - 운영 DB 스키마: 새 표 `ontology_proposal`
  - Protocol: 새 `ProposalStore`, 새 `OntologyHistory`, 새 `ProposalGenerator`. `OpsRepo`에 `list_review_actions(review_id)` 선언 하나(`SqlOpsRepo`에 이미 구현이 있다, E33). 그 밖의 기존 Protocol 시그니처는 바꾸지 않는다
  - 계약(contracts.py): `CONTRACT_VERSION` "2" → "3". 새 응답 모델, `DraftView`·`DocumentView` 필드, A-17·A-18. **저장되는 `ReviewPayload`의 모양은 바꾸지 않는다**(5.2절)
  - 컴파일 검사 강화(lint)와 sync 보호 검사 확장, sync·등록 잠금(PRD #storage·#neo4j·#ops-db 동작 변경)
  - set_class의 버전 고정 의미(PRD #nodes·#contract 동작 변경)
  - CLAUDE.md 원칙 2·3·16, '멈추고 물어볼 것', '하지 말 것'의 문장(기획 4.2절 ①~⑤)
- **바꾸지 않는 것**: State 필드, Issue 코드(새 코드 없음, `ontology_changed`를 set_class에도 쓴다), interrupt payload(`ReviewPayload`)의 필드, resume 형식(`ReviewDecisionIn`), Neo4j 그래프 모델(새 라벨·영속 속성 없음. 잠금은 속성을 남기지 않는다), 의존성, `ontology/` 내용, gold 기대값, 품번 체계

---

## 1. 배경과 목표

사용자 지시(2026-11-01): "클래스가 없는 부품이 발견될 때 온톨로지(클래스와 관계)를 생성하고 연결하는 Agent". 지금은 온톨로지에 없는 종류(예: 볼트만 있는데 육각너트)가 들어오면 `low_confidence`로 검토에 멈추고, 허용 조치는 `set_class`·`reject`뿐이라 사실상 반려된다(기획 1.1절).

조사에서 확인한 결함(이 CR에서 고친다):
1. **G1·G2 대기 건이 새 버전에 닿지 못한다.** `set_class`는 고정 버전으로 검증하고(`decision.py` `_contract_error`), repin은 approve만 한다. 화면의 클래스 목록은 현재 버전(A-15)이라, sync 뒤 화면에 보이는 새 클래스를 골라도 `invalid_decision(unknown_class)`다. Agent와 무관하게 지금도 있다
2. **G4 family_root 없는 리프가 컴파일을 통과한다.** dedupe가 후보 조회를 건너뛰고 잠금 키가 `"family:None"`이 된다(점검 시뮬레이션)
3. **G5 명명 위반, 클래스 간 표기·라벨 충돌을 검사하지 않는다**
4. **G8 sync가 막지 않는 뜻 변경**: 사용 중인 개념의 selectable true→false가 있다. 기존 품목의 새 위반은 required·min·max만 보고한다
5. **sync와 등록의 동시성 틈**(PRD #ops-db '동시성'): register의 버전 확인은 잠금이 아니다. Agent로 sync가 잦아지면 실제 위험이 된다

**목표**
- 담당자가 버튼으로 **온톨로지 변경 제안**(새 클래스·상위 관계·속성·제약·핵심 속성·표기·개념)을 근거 인용과 함께 받는다
- 제안은 자동 반영하지 않는다. 온톨로지 관리자가 CLI로 검사하고, YAML·CSV에 결정적으로 덧붙여 적용한 뒤 커밋·PR·sync한다
- 사람이 승인한 제안이 반영되면, 서버가 그 제안을 기다리던 검토 건마다 `class_suggestion`을 내려준다. 관계 연결의 마지막 단계이고, 클릭은 사람이 한다
- 손으로 고친 YAML도 같은 기준을 지난다(compile 강화)

**비목표**: 웹 승인·자동 PR(2단계), 일괄 모드(2단계), 기존 대상의 표기 추가(2단계), 규칙·단위 제안, 온톨로지 원본의 DB 이전, `deprecated`, ERP `external_codes`.

---

## 2. 결정 표

출처: **기획** = 기획 v2(슈퍼바이저 확정 D-1~D-15). **점검** = opms-25 점검 + 슈퍼바이저 결정. **K·1R·S** = 1차 검토. **F·2R** = 2차 검토. **설계** = 이 문서에서 정한 구현 세부.

### 2.1 범위와 형태

| # | 결정 | 출처 | 근거 | 버린 대안 |
|---|---|---|---|---|
| E1 | 범위는 A안: 웹 버튼으로 제안 생성·표시 + CLI 반영 | 기획 D-1 | D2·PRD '확장 기능: 스키마 자동 추출'과 같은 방향. 미결인 인증에 기대지 않는다 | 웹 승인+자동 PR, 원본 DB 이전 |
| E2 | 트리거는 검토자 버튼만. 켤지는 서버 값 `can_request_proposal`이고, 그 뜻은 **'누르면 새 작업이 생긴다'**다(같은 키의 행이 없거나 `failed`일 때만 참) | 기획 D-2 + 2R6 | 비용, 중복, 신뢰할 수 없는 문서마다 LLM이 온톨로지 문장을 쓰는 위험. 버튼이 켜졌는데 아무 일도 없는 상태를 없앤다 | 저신뢰마다 자동 |
| E3 | Agent는 그래프 밖 서비스이고, 도구 없이 구조화 출력 1회(일시 오류 재시도는 `ontology_proposal.max_calls` 안) | 기획 D-3 | 결정적 테스트, 주입이 성공해도 JSON 하나 | 도구 루프 Agent, 그래프 노드 |
| E4 | 허용 범위는 '추가만'(R-1~R-7, 기획 3.4절). 기존 대상의 표기 추가는 2단계. min·max·weight·tolerance는 LLM 출력 스키마에 없다. 정규형 제안의 핵심 속성은 `{prop, blocking, weight, tolerance, tolerance_type}`이고 코드가 기본값(모두 없음)으로 채운다. 바꾸는 것은 관리자의 `--edited`뿐이다. YAML에는 None 필드를 쓰지 않으므로 weight는 `KeyPropertySpec` 기본값(1.0)을 따른다 | 기획 D-4 + K6 + 1R2 | 범위값과 가중치는 문서 하나에서 나오지 않는다. 지어내면 원칙 4 위반이다. 기본값을 settings에 따로 두면 `KeyPropertySpec`과 출처가 둘이 된다 | LLM이 범위·가중치 제안, settings `default_key_weight` |
| E5 | **set_class는 현재 버전으로 다시 고정하고 현재 스냅샷으로 검증한다.** 버전이 바뀌면 review 단계에 `ontology_changed`(사유 review)를 남긴다. 독립 단위(U1)로 먼저 | 기획 D-5, P3, 점검 G1 | set_class는 이미 map_class 이후를 모두 무효화하고 추출값·사람 수정값·명세를 비운다. 그래서 잃는 것이 없다. 화면 목록(A-15)과 검증 버전이 같아진다 | 새 조치 `refresh`, 반려 후 재업로드, 화면 목록을 고정 버전으로(새 클래스를 여전히 못 고름) |
| E7 | 승인·반영은 CLI(`registry ontology proposal apply`)만 | 기획 D-7 | 승인자 식별이 sync와 같은 수준(OS 사용자 + git 작성자) | 웹 승인 |
| E10 | 대기 건은 `in_review` 그대로, 새 반려 사유 없음. 제안 행에 요청한 검토자를 남긴다 | 기획 D-10, 점검 D-2 | 반려하면 새 버전이 나와도 이어 갈 수 없다. '부품이 아님'은 사람이 기존 사유(`NOT_PART`)로 반려한다 | `NO_CLASS` 반려 사유 |
| E12 | 반영 전 회귀: apply → **브랜치에 커밋** → `uv run pytest -q tests/gold` → `registry eval prepare`(깨끗한 트리) → `eval --split smoke` → PR. dev의 `--allow-dirty`는 보조 수단일 뿐이다. 비 dev 환경에서 '커밋 전 sync'는 dirty 거부로 막힌다 | 기획 D-12 + 2R11 | 형제의 sibling_markers와 표기 순위가 바뀐다. 평가가 커밋으로 재현돼야 한다 | 회귀 없음, 커밋 전 평가 |
| E13 | apply는 현재 version에서 minor로 올린다. 반영 한 번 = 제안 하나 = minor 하나(MVP) | 기획 D-13 + S2 | 추가만이라 minor가 맞다. 여러 제안을 한 버전에 묶으면 원복·멱등 판단이 복잡해진다 | 관리자가 지정, 묶음 반영 |
| E14 | CLAUDE.md 개정은 기획 4.2절 ①~⑤ 문장 그대로, 문서 단위(U6)에서 반영한다 | 기획 D-14, P4 | 사용자 지시와 위임 | |
| E26 | apply는 커밋하지 않는다. 커밋 메시지(제안 id 포함)를 출력하고, 커밋·PR·머지·sync는 사람이 한다 | 설계 | CLAUDE.md 개정 ③·⑤(자동 반영 없음) | apply가 커밋 |
| E28 | 테스트는 가짜 LLM(`GoldLLM`에 스키마 키 추가)만 쓴다. 제안 품질 평가 세트는 2단계(eval) | P7 | LLM·네트워크 없이 통과 원칙 | 완료 기준에 실제 LLM |
| E29 | `data/gold`·`data/specs`·`data/samples`를 건드리지 않는다. 너트 사례는 `tests/fixtures/proposals/`에 새로 쓴 사양서 픽스처로 둔다 | 설계 + S2 | gold 변경은 사양 변경이다. data/samples는 미추적이고 손대지 말라는 지시가 있다 | sample_23 승격(2단계) |
| E30 | 데모 백엔드(`REGISTRY_BACKEND=gold`)는 제안 생성까지만 된다. `FileOntologySource`가 버전 하나라 apply·sync·`class_suggestion`은 생기지 않는다 | 설계 + S2 | 데모는 Neo4j·LLM 없이 돈다. 데모 GoldLLM에 응답이 없는 문서는 제안이 `failed(no_prepared_response)`다 | 데모에 가짜 sync |

### 2.2 정합성 검사

| # | 결정 | 출처 | 근거 | 버린 대안 |
|---|---|---|---|---|
| E9 | SHACL을 쓰지 않는다. 정합성은 compile lint + sync 보호 확장·재검증 보고 + 제안 검사 + gold·eval 회귀로 지킨다 | 기획 D-9, 점검 5절 | 규칙 출처가 하나이고 의존성이 없다. DECISIONS 가정 3절과 같다 | pyshacl |
| E15 | **compile 강화**: lint(오류 L1~L4·L6, 경고 W1~W5), sync 보호에 'selectable true→false' 추가, 기존 품목 재검증 보고. 지금 `ontology/`와 `tests/fixtures/ontology`, 테스트가 만드는 원본이 lint 오류 0이어야 한다. 아니면 위반 목록을 보고하고 멈춘다 | 점검 D-3 + 슈퍼바이저 + K1 | 사람이 손으로 고친 YAML도 같은 빈틈을 지난다. 제안 검사는 그 위의 얇은 층이다 | 제안 전용 검사만 |
| E16 | lint와 제안 검사의 기준은 점검 R-1~R-7이다. 명명 정규식과 금지어(YAML 1.1 예약어 yes·no·true·false·on·off·null을 대소문자 무시로, `compile.RESERVED_KEYS`)는 새 모듈 `ontology/naming.py` 한 곳에 둔다 | 점검 + 슈퍼바이저 + 1R3 | 두 검사가 같은 정규식을 쓴다. `On`·`Yes`·`Null` 같은 키는 pyyaml이 불·null로 읽는다 | 검사마다 정규식 |
| E17 | 형제 리프 규칙은 **lint 경고 W4**다. 같은 부모의 리프 중 `own_distinguishing`이 빈 리프가 둘 이상이거나, 형제끼리 `own_distinguishing` 집합이 같으면 경고한다. **오류는 제안의 새 리프에만 낸다(R-5).** lint를 '새 클래스 집합'을 받는 엄격 모드로 돌리면 새 리프의 W4가 오류 L5가 된다(`lint.py` 한 곳) | K1 | 오류로 두면 `test_compiled_api.py:187`(SocketBolt), `test_ontology_diff.py:51`, `test_dedupe_neo4j.py:94`(CarriageBolt), `test_ontology_sync.py:142`가 깨진다. 앞의 셋은 PRD:101 '새 클래스는 YAML에만 더하면 된다'를 지키는 테스트라 입력을 고칠 수 없다 | 모든 형제 리프에 오류(v1) |
| E18 | 한 번이라도 반영된 코드(클래스·속성·개념·체계)는 바꾸거나 지우지 않고, 지워졌던 코드는 다시 쓰지 않는다. 제안 검사는 막고, 사람이 되살린 코드는 sync가 **경고**한다. 정의는 `ontology/diff.py`의 순수 함수 `codes_of(compiled)`, `retired_codes(history, current)`, `revived_codes(history, previous, new)` 하나이고, `OntologyHistory`·sync·제안 검사가 함께 쓴다 | P6 + K2 | ERP·MES의 옛 참조가 새 뜻을 가리키지 않게 한다. 사람이 같은 뜻으로 되살리는 정당한 경우가 있어 sync는 막지 않는다. 정의가 셋이면 어긋난다 | sync도 막음, 검사 없음, 쓰는 곳마다 구현 |
| E31 | **제안 검사는 세 묶음뿐이다.** ① 가상 적용 전에만 볼 수 있는 것: `limit`, `text_rejected`, `no_evidence`, `retired_code`, `target_not_new` ② 가상 적용 원본의 compile + lint(엄격 모드) 결과를 그대로 코드로 옮긴 것: `compile`, `lint:L1` … ③ '추가만' 판정: `diff_compiled(현재, 가상 적용)`의 `Change`로 한다. 허용은 `added` 전부와 `Class:*.sibling_markers` 변경이고, 나머지는 `not_additive`다. 올림 수준 검사는 ③에 흡수된다 | K2 + F3 | 규칙이 lint·diff 한 곳에 있고, 제안 검사가 같은 규칙을 다시 구현하지 않는다 | 검사 코드마다 따로 구현(v1) |
| E32 | 제약의 `required`는 코드가 정한다. blocking 속성과 구분 속성은 `true`로 강제하고, 그 밖은 `false`다. LLM이 낸 값은 `suggested_required`로 보이기만 하고, 관리자가 `--edited`로 바꾼다 | 1R1 | 필수 여부는 등록을 막는 규칙이라 문서 하나의 판단으로 정하지 않는다. 핵심·구분 속성은 R-4·R-5상 필수다 | LLM 값을 그대로 |
| E35 | 문자열 거부(`text_rejected`)와 길이 상한은 라벨·정의·표기·`reason`·`pref_label`·인용 모두에 적용한다. Unicode 범주 Cc·Cf·Zl·Zp 문자, URL, 마크업(`<`·`>`)을 거부한다. 인용은 `min_quote_chars` 이상이어야 하고, `block_id`가 **프롬프트에 실제로 넣은 블록**이어야 한다. `llm_output` 저장은 `max_llm_output_bytes`가 상한이다 | K5 + 2R7 + 2R8 | `splitlines`가 U+2028 등에서 줄을 쪼개 CSV 행이 갈라진다. Cf(제로폭 등)는 표기 충돌 검사를 피해 간다. 짧은 인용은 아무 데나 맞는다. 잘린 블록을 인용하면 근거가 되지 못한다 | 제어 문자(Cc)만, 라벨만 |

### 2.3 저장·실행·동시성

| # | 결정 | 출처 | 근거 | 버린 대안 |
|---|---|---|---|---|
| E6 | 제안은 운영 DB 새 표 `ontology_proposal`에 둔다. SQLAlchemy 2.0 모델은 `stores/ops_repo.py`의 `Base` 한 곳에 두고, SQLite 전용 문법을 쓰지 않는다 | 기획 D-6, P5 | 감사, 상태 전이, 화면 조회(API는 체크포인터 대신 운영 DB를 읽는다). PostgreSQL 전환이 미결이라 이식 가능하게 한다 | 파일(data/proposals) |
| E8 | sync 쓰기 잠금: sync와 register가 현재 `:OntologyVersion` 노드에 같은 쓰기 잠금을 잡는다(속성을 남기지 않는 SET/REMOVE, **RETURN 없음**). 잠근 뒤 `CURRENT_VERSION_ONLY`를 **다시 읽어** 비교한다. register는 `ALREADY_REGISTERED` 다음·버전 확인 직전에 잠근다(신규 경로에서는 `:DedupeLock`보다 앞이고, 연결 경로에는 `:DedupeLock`이 없다). sync는 `_report`(스냅샷·사용량 읽기)보다 먼저 잠근다 | 기획 D-8 + K3 + F4 | `LOCK_PART_SEQUENCE`와 같은 기법이라 그래프 모델이 바뀌지 않는다. 잠금을 기다린 뒤에도 MATCH가 잡은 행은 옛 노드라 그 값으로 판정하면 틀린다. 잠금 순서가 고정이라(register: 이 잠금 → DedupeLock, sync: 이 잠금만) 교착이 없다 | 새 잠금 노드 라벨, 미룸 |
| E11 | settings 새 절 `ontology_proposal`(상한·호출 수·인용 길이·출력 크기) | 기획 D-11 + 2R8 | 원칙 1 | 코드 상수 |
| E19 | 이력은 새 Protocol `OntologyHistory.codes_ever() -> CodeHistory`(모든 `:OntologyVersion` 스냅샷에 대한 `codes_of` 합집합)다. `CodeHistory`는 `diff.py`에 둔다. `OntologySource`는 넓히지 않는다 | 설계 + K2 | 노드가 보는 Protocol을 넓히지 않는다(CR-002 `RegistryAudit`와 같은 방식). 제안 서비스와 CLI만 주입받는다 | `OntologySource`에 메서드 추가 |
| E20 | 제안 저장 Protocol `ProposalStore`는 `OpsRepo`와 따로 둔다. 구현은 같은 엔진을 쓰는 `SqlProposalStore`이고, 상태 값 Literal `ProposalStatus`는 `proposals/records.py` 한 곳에서 정의한다. contracts.py의 같은 Literal은 `get_args` 비교 테스트로 고정한다 | 설계 + 2R3 | 노드가 보는 `OpsRepo`를 넓히지 않는다. `RegistryContext`에 넣지 않고 `Backend`·`ApiServices`·`Runner`로 넘긴다 | `OpsRepo` 확장 |
| E21 | 실행기 작업 `propose`는 **review_task를 쓰지 않는다.** 지금 `Runner.slot()`의 `submit()`은 무조건 review_task를 `processing`으로 바꾸므로, 이 쓰기를 파이프라인 작업 종류에서만 하게 바꾼다. 실패하면 제안 행만 `failed`가 되고 review_task·api_action·`current_stage`는 그대로다. `Job.review_id`는 propose에서 로그용이다. 결과 판정은 A-18로 한다 | P8 + F1 | 제안 요청이 검토 건을 '처리 중'으로 바꾸면 화면과 다른 조치가 막힌다. A-16은 재개 결과 전용이다(CLAUDE.md) | api_action 재사용 |
| E22 | 멱등 키는 `proposal_key = "{review_id}|r{review_round}|{base_version}|{prompt_version}"`이고 운영 DB 고유 제약이다. `base_version`은 **요청 시점의 `OntologySource.current_version()`**(Neo4j 현재)이다. 같은 키는 새 작업 없이 그 행을 돌려준다(200). `failed`는 조건부 UPDATE(`rowcount == 1`)에 성공했을 때만 다시 넣는다(202). 같은 UPDATE에서 `error_code`·`error`·`draft`·`check_result`·`llm_output`을 비우고 `request_count += 1`, `last_requested_by`·`last_requested_at`을 쓴다. `requested_by`는 처음 요청자로 남긴다 | P8 + 2R1 + 2R5 | 이중 클릭과 동시 요청. insert-or-get은 `IntegrityError`를 잡아 다시 읽는다(SQLite·PostgreSQL 공통). 재요청은 실패 뒤에만 생기고, 실패 행에는 보존할 결과가 없다. 그래서 별도 이력 표 대신 횟수와 마지막 요청자로 충분하다. 제안 문맥은 현재 스냅샷이므로 키도 현재 버전이다 | 시각 기반 중복 판단, `INSERT OR IGNORE`, 재요청 이력 표, payload의 고정 버전 |
| E36 | **재시작 정리**: 대기열은 메모리라 재시작하면 `queued`가 사라진다. API 앱 수명 주기 시작(`_lifespan`)에서 `queued`·`running`인 제안 행을 `failed(error_code=server_restarted)`로 한꺼번에 전이한다. 실행기 프로세스가 하나라는 전제다. `registry ontology proposal reset <id>`는 `queued`·`running`을 `failed(reset)`로 바꾼다 | F2 | 남은 `queued`는 영원히 돌지 않는다. 사용자는 `failed`면 다시 누를 수 있다(E2) | reconcile 보고만 |
| E37 | 생성 함수는 **주입한다.** U3a가 `records.py`에 `ProposalGenerator` Protocol을 정의하고, `ProposalDeps.generate`로 `Runner`·`ApiServices`에 넘긴다. 실제 구현(`proposals.service.ProposalService`)을 조립 지점에 연결하는 일은 U5가 한다. 그 전에는 `generate`가 None이고 A-17은 501이다. U4는 가짜 생성 함수로 테스트한다 | F5 | U4가 U3b 모듈을 import하면 병렬 단위 사이에 실패가 생긴다 | U4가 service를 import(v1) |
| E38 | apply·revert는 `ontology/.proposal.lock`을 `O_EXCL`로 만들고 끝나면 지운다. 남은 잠금이 있으면 안내와 함께 거부한다. `.gitignore`에 이 파일을 더한다. 운영 DB 전이 직전에 컴파일 해시를 다시 확인한다. 파일을 쓴 뒤 `draft → approved` 전이가 `rowcount == 0`이면 모든 파일을 원복한다. 실행기의 결과 전이가 reset에 지면 로그만 남긴다 | 2R2 | 두 관리자가 동시에 apply하면 파일이 섞인다. 다른 프로세스가 상태를 먼저 바꿨으면 파일만 남는 어긋남이 생긴다 | 잠금 없음 |
| E39 | apply·reject·reset·mark-synced는 서버와 **같은 `DATABASE_URL`**로 실행해야 한다. 실패 메시지에 운영 DB 경로를 보이고, 관리자 절차에 절대 경로 `DATABASE_URL`을 권장한다 | 2R12 | 상대 경로면 다른 폴더에서 실행한 CLI가 빈 운영 DB를 만들어 쓴다 | 안내 없음 |
| E40 | `mark-synced`는 `registry ontology sync` CLI가 sync에 성공한 뒤에만 부른다(`loader.sync` 안이 아니다. `eval prepare`·Studio도 `loader.sync`를 부른다). `--allow-dirty` sync 뒤에는 applied로 표시하지 않는다 | 2R10 | 평가 DB 준비나 dev의 커밋 안 된 반영을 운영 기록으로 남기지 않는다 | `loader.sync` 안에서 표시 |
| E41 | 정적 테스트로 `registry.api` 패키지와 `api/runner.py`가 `proposals.apply`·`proposals.synced`를 import하지 않음을 고정한다 | 2R9 | 개정안 ⑤(자동 반영 경로 금지)를 코드로 지킨다 | 리뷰로만 |

### 2.4 계약·화면

| # | 결정 | 출처 | 근거 | 버린 대안 |
|---|---|---|---|---|
| E23 | `class_suggestion`은 읽을 때 순수 함수(`proposals/followup.py`)로 계산한다. 조건은 넷이다. ① 검토 건이 `in_review`이고 저장 payload가 추출 전이다 ② 이 검토 건의 제안 중 **사람이 승인한 상태(approved·applied·superseded)**인 것이 있다 ③ 그 제안의 `target_class`가 그 제안의 `new_codes`에 있다 ④ 그 `target_class`가 **현재 스냅샷의 리프**다. `label`은 현재 스냅샷에서 읽는다. **draft는 대상이 아니다** | P2 + F3 | 저장된 payload는 interrupt 시점 값이라 sync 뒤를 모른다. 승인 전 LLM 출력이 화면의 기본 선택을 바꾸면 주입이 화면 조작으로 이어진다. superseded는 같은 코드가 다른 승인 제안으로 반영된 경우다. 상태 기록이 늦어도 판단이 맞다 | payload에 넣기(낡음), draft 포함(v1), LLM 라벨 사용 |
| E24 | 저장되는 `ReviewPayload`의 모양은 바꾸지 않는다. 새 정보는 읽을 때 만드는 `DraftView`·`DocumentView` 필드에만 둔다. 그래서 `migrate review-payloads`는 버전 값만 올리면 되고, 변환 규칙이 따로 필요 없다 | 슈퍼바이저 정책 + 설계 | 계약 변경 정책(올리면 저장 payload는 그 명령으로 올림)을 지키면서 검증 실패가 나지 않는 모양을 고른다 | payload에 제안 필드(변환 규칙 필요, 읽을 때마다 낡음) |
| E27 | Agent 프롬프트는 검토 건마다 기록되는 `PROMPT_NAMES`와 분리한 `AGENT_PROMPT_NAMES`에 둔다. `versions.lock`과 잠금 테스트는 두 목록 모두를 본다 | 점검 6절 + 슈퍼바이저 | `prompt_versions()`가 모든 review_task에 기록된다 | 한 목록 |
| E33 | set_class 뒤에도 화면에 '매핑 점수 0.00'이 남는다(`class_confidence`는 map_class 값이고, review 노드는 그 키를 쓸 수 없다). 그래서 `DraftView.class_assignment`(사람이 지정한 분류: class_code, reviewer, review_round)를 둔다. 값은 읽을 때 결정 이력(운영 DB `review_action`)에서 유도하고, 저장 payload는 그대로다(E24). 읽기는 `OpsRepo.list_review_actions` 선언을 더해서 한다(구현은 이미 있음) | 1R7 | E24 정책 안에서 풀린다. 이 값이 있으면 화면은 점수 대신 '사람이 지정'을 보인다 | `class_confidence`를 review가 쓰게 함(NODE_WRITES 변경), 후속 백로그 |
| E42 | 화면에 보이는 실패는 닫힌 오류 코드(`error_code`)와 짧은 고정 메시지뿐이다. 예외 원문은 로그에만 남긴다. `ProposalPanel`은 제안 문자열을 텍스트 노드로만 그린다(vitest로 고정). CLI `show`는 `json.dumps` 결과를 출력하고, C1 제어 문자(U+0080~U+009F)도 `\u`로 이스케이프한다 | 2R7 | 예외 원문에는 문서 텍스트·경로가 섞일 수 있다. 터미널 이스케이프 주입을 막는다 | 원문 표시 |

### 2.5 YAML·CSV 쓰기

| # | 결정 | 출처 | 근거 | 버린 대안 |
|---|---|---|---|---|
| E25 | YAML·CSV에는 **덧붙이기만** 한다. 확인은 셋이다. 다시 읽은 파싱 결과가 (기존 + 제안)과 같아야 하고, 새 파일이 옛 파일을 바이트 접두로 가져야 하며, 컴파일 해시가 임시 복사본 결과와 같아야 한다. 하나라도 어긋나면 모든 파일을 원복한다. 의존성 없이 pyyaml(`safe_dump`)과 표준 csv만 쓴다 | P1 + 설계 | 다시 쓰면 주석과 순서를 잃는다. 덧붙이기면 기존 바이트가 그대로라 git diff에 추가 줄만 보인다. pyyaml은 중복 키를 조용히 덮어쓰므로, 새 키가 없음을 쓰기 전에 확인한다 | 파일 다시 쓰기, ruamel.yaml |
| E34 | 덧붙일 파일의 형식 전제는 다섯이다. 최상위 줄은 `^<key>:\s*(#.*)?$` 하나다. BOM이 있으면 apply를 거부한다. None 필드는 덤프에서 뺀다. CSV에는 주석 행을 넣지 않는다. 줄 끝은 원본(LF·CRLF)을 따르고, version 줄 치환도 CRLF를 보존한다 | 1R4 + 1R5 | Windows 작업 트리는 `core.autocrlf=true`라 CRLF다. BOM을 유지하며 덧붙이는 경로는 시험할 일만 늘고 쓸 곳이 없다 | BOM 유지(v1) |

---

## 3. 바뀌는 계약

### #graph: 노드·간선 변경 없음

그래프 구조는 그대로다. Agent는 그래프 밖에 있다. 바뀌는 것은 review 노드 안 `apply_decision` ④(set_class)의 동작뿐이다.

### #state: 없음

`ontology_version`은 review 노드가 이미 쓸 수 있는 키다(`NODE_WRITES["review"]`). 새 필드는 없다.

### #nodes: set_class 재고정 (U1, E5)

| 대상 | 전 | 후 |
|---|---|---|
| ② 계약 검증의 set_class 리프 검사 | `load_snapshot(state["ontology_version"])`(고정 버전)으로 `is_leaf` | **`load_snapshot(current_version)`**으로 `is_leaf`. edit의 속성 검사 등 다른 검사는 고정 버전 그대로 |
| ④ set_class 반영 | `class_code`를 쓰고 `retry_count`·`retry_targets`·`extracted`·`extraction_attempts`·`overrides`·`property_specs`를 비운다 | 같은 비우기 + **`ontology_version = current_version`**. 버전이 달랐으면 `issues_by_stage["review"] = [ontology_changed(사유 review, data {from, to})]` |
| `repinned` | False(기본값) | False 그대로. set_class는 extract로 가므로 repinned 분기(approve → normalize)와 무관하다 |

행마다 영향 확인(P3):

| 확인 대상 | 결과 |
|---|---|
| 무효화 표 `lifecycle.INVALIDATION["set_class"]` | 바꾸지 않는다. 이미 map_class·extract·normalize·validate·dedupe·reserve·register를 비운다. map_class의 `low_confidence`도 비워진다 |
| `NODE_WRITES["review"]` | 바꾸지 않는다(`ontology_version` 포함). `test_node_writes` 그대로 통과 |
| 라우터 `route_after_review` | 바꾸지 않는다. set_class → extract이고 `repinned`를 읽지 않는다 |
| extract·normalize·validate | State의 `ontology_version`으로 스냅샷을 읽으므로 새 버전 명세로 추출한다. 코드 변경 없음 |
| stage_review | review_task의 `ontology_version`을 다시 쓴다. 변경 없음 |
| 이슈 | 새 코드 없음. `ontology_changed`는 이미 review 단계에서 낼 수 있고, 메시지는 기존 `("ontology_changed", "review")` 템플릿을 쓴다 |
| gold 체크포인트 | gold는 버전 하나(`FileOntologySource`)라 `current_version`과 고정 버전이 같다. 동작이 같아 기대값이 바뀌지 않는다. U1 완료 기준에서 `tests/gold` 통과로 확인한다 |
| auto 모드 | `auto_decide`는 set_class를 내지 않는다. 영향 없음 |
| 경계 | 고정 버전에는 있지만 현재 버전에서 사라졌거나 비리프가 된 클래스로 set_class하면 이제 `invalid_decision`(unknown_class·not_leaf)이다. 사라진 클래스로는 어차피 추출할 수 없으므로 맞는 동작이다 |
| PRD | #nodes(apply_decision ②·④), #contract(set_class: "현재 규칙 버전으로 다시 고정한다"), #web-api A-13 비고, #graph의 repin 설명에 set_class 추가. DECISIONS 새 항목(U6) |

### #routing·#issues: 없음

새 이슈 코드는 없다. 제안 검사 결과는 이슈가 아니라 제안 행의 `check_result`에 둔다(검사 코드는 아래 #storage).

### #contract: `CONTRACT_VERSION` "3" (U4)

- `CONTRACT_VERSION = "3"`, `ReviewPayload.contract_version`·`Health.contract_version`의 `Literal["3"]`
- **`ReviewPayload` 필드는 그대로다**(E24). interrupt payload 모양이 같으므로 resume 계약도 그대로다
- `web/src/api/products.ts` 머리 주석의 "확장을 넣을 때 … contract_version 3으로 올린다"를 "4"로 고친다(2R13)
- 새 모델(모두 `ContractModel`, 응답 전용):

```python
ProposalStatus = Literal["queued", "running", "failed", "draft", "invalid", "approved", "applied", "rejected", "superseded"]
# ↑ proposals/records.py의 정의와 같음을 get_args 비교 테스트로 고정한다(E20)
ProposalState = Literal["requested", "ready", "invalid", "failed", "approved", "applied", "rejected"]  # 목록 요약
ProposalErrorCode = Literal["round_changed", "llm_error", "budget_exceeded", "no_prepared_response",
                            "server_restarted", "reset", "internal"]

class ProposalQuote(ContractModel):         # 근거 인용(원문 대조를 통과한 것만)
    block_id: str
    quote: str

class ProposedKeyProperty(ContractModel):
    prop: str
    blocking: bool
    weight: float | None                    # None = KeyPropertySpec 기본값
    tolerance: float | None
    tolerance_type: Literal["absolute", "relative"] | None

class ProposedClassView(ContractModel):
    code: str
    parent: str
    label_ko: str
    label_en: str | None
    definition: str
    terms: list[str]
    key_properties: list[ProposedKeyProperty]  # 새 계열 루트만
    distinguishing: list[str]
    quote: ProposalQuote

class ProposedPropertyView(ContractModel):
    key: str
    label_ko: str
    label_en: str | None
    datatype: Literal["string", "decimal", "concept"]
    canonical_unit: str | None
    scheme: str | None
    quote: ProposalQuote

class ProposedConstraintView(ContractModel):
    class_code: str
    prop: str
    required: bool                          # 코드가 정한 값(E32)
    suggested_required: bool                # LLM이 낸 값(표시만)
    reused: bool                            # 기존 속성 재사용 여부

class ProposedConceptView(ContractModel):
    scheme: str
    code: str
    pref_label: str
    broader: str | None
    quote: ProposalQuote

class ProposalCheckItem(ContractModel):
    code: str                               # 검사 코드(아래 #storage)
    target: str | None                      # "Class:HexNut" 등
    message: str

class ProposalCheckView(ContractModel):
    errors: list[ProposalCheckItem]
    warnings: list[ProposalCheckItem]
    impacts: list[str]                      # 형제 sibling_markers 변화, 표기 순위 영향

class OntologyProposalView(ContractModel):
    proposal_id: str
    review_id: str
    review_round: int
    status: ProposalStatus
    base_version: str
    requested_by: str
    requested_at: str
    request_count: int
    target_class: str | None
    classes: list[ProposedClassView]
    properties: list[ProposedPropertyView]
    constraints: list[ProposedConstraintView]
    concepts: list[ProposedConceptView]
    reason: str | None                      # 정규화·상한을 거친 LLM 이유(표시만)
    check: ProposalCheckView | None
    decided_by: str | None
    decision_reason: str | None             # 반려 사유
    applied_version: str | None
    superseded_by: str | None
    error_code: ProposalErrorCode | None
    error: str | None                       # 오류 코드별 고정 문장(E42)

class ClassSuggestion(ContractModel):
    class_code: str
    label: str                              # 현재 스냅샷의 라벨(E23)
    ontology_version: str
    proposal_id: str

class ClassAssignment(ContractModel):       # 사람이 지정한 분류(E33)
    class_code: str
    reviewer: str
    review_round: int

class ProposalRequestIn(ContractModel):
    reviewer: str
    review_round: int
```

- `DraftView`(A-04, 읽을 때 조립)에 필드 넷을 더한다: `ontology_proposal: OntologyProposalView | None`(이 검토 건의 최신 제안), `class_suggestion: ClassSuggestion | None`, `can_request_proposal: bool`, `class_assignment: ClassAssignment | None`
- `DocumentView`(A-03·A-11)에 `proposal_state: ProposalState | None`
- 화면은 이 값만 본다. 버튼을 켤지, 무엇을 기본 선택으로 둘지 스스로 판단하지 않는다(CLAUDE.md '화면에서 판단하지 않는다')

### #web-api (U4)

| 번호 | 요청 | 하는 일 | 응답 |
|---|---|---|---|
| A-17 | `POST /drafts/{review_id}/ontology-proposals` `ProposalRequestIn` | 4.1절 | 202 `OntologyProposalView`(새 작업), 200(새 작업 없음, 기존 행). 409 `INVALID_STATE`(details.reason: `not_in_review`·`extracted`·`no_low_confidence`), 409 `STALE_ROUND`, 409 `PAYLOAD_OUTDATED`, 429 `QUEUE_FULL`, 501(생성 함수 미조립, E37) |
| A-18 | `GET /ontology-proposals/{proposal_id}` | 제안 행 조회 | 200 `OntologyProposalView`, 404 |

- 화면은 A-17의 `proposal_id`로 A-18을 폴링한다. A-16(`/actions`)은 쓰지 않는다
- 라우트는 `requests.py`·`views.py`·`followup.py`를 부르기만 한다(CLAUDE.md 'FastAPI 라우트에 파이프라인 규칙을 넣지 않는다')
- 화면이 `class_suggestion`으로 진행하면 기존 A-13 `POST /drafts/{review_id}/class`(set_class)를 그대로 쓴다. 결과는 A-16으로 본다

### #storage

**settings.yaml 새 절**(E11, U3a):

```yaml
ontology_proposal:          # 온톨로지 제안(CR-003). 처음 정한 값이고 운영하며 조정한다
  max_calls: 2              # 제안 1건의 LLM 호출 상한(일시 오류 재시도는 세지 않는다. CallBudget과 같은 방식)
  max_blocks: 200           # 프롬프트에 넣는 블록 수 상한. 넘으면 앞에서부터 넣고 check 경고
  max_chars: 20000          # 넣는 블록 텍스트 합계 상한
  max_new_classes: 3
  max_new_properties: 8
  max_new_concepts: 12
  max_terms_per_target: 5
  max_label_length: 40      # 라벨·pref_label·표기
  max_definition_length: 200
  max_reason_length: 500
  min_quote_chars: 4        # 인용 최소 길이(짧은 인용은 아무 데나 맞는다)
  max_quote_chars: 300
  max_llm_output_bytes: 65536  # llm_output 저장 상한. 넘으면 {"truncated": true, "bytes": n}만 저장
```

**compile lint**(E15~E17, U2, 새 `ontology/lint.py` + `ontology/naming.py`). `compile_source`가 펼친 뒤에 부르고, 오류는 `CompileError`에 합친다. 시그니처는 `lint(src, built, *, new_classes: frozenset[str] = frozenset()) -> LintResult`이다.

| 코드 | 종류 | 검사 | 근거 |
|---|---|---|---|
| L1 | 오류 | 모든 리프에 family_root가 있다 | G4 |
| L2 | 오류 | 명명: 클래스 `^[A-Z][A-Za-z0-9]{1,63}$`, 속성 `^[a-z][A-Za-z0-9]{1,63}$`, 개념 `^[A-Za-z0-9]{1,64}$`, 체계·규칙 id `^[a-z][a-z0-9_]{1,63}$`. YAML 1.1 예약어(대소문자 무시)와 `RESERVED_KEYS` 금지 | R-2, E16 |
| L3 | 오류 | 같은 종류 안에서 대소문자만 다른 코드가 없다 | R-2 |
| L4 | 오류 | 정규화한 클래스 표기(코드·라벨 ko·en·terms)가 서로 다른 두 클래스를 가리키지 않는다 | G5 |
| L5 | 오류(**엄격 모드에서 `new_classes`의 리프만**) | W4 조건에 걸리는 새 리프 | R-5, E17 |
| L6 | 오류 | key_properties를 둔 클래스(계열 루트)에는 blocking 속성 1개 이상, 핵심 속성 2개 이상이 있고, blocking 속성은 그 루트에서 `required: true`다 | R-4, 1R8 |
| W1 | 경고 | 어느 리프의 유효 속성도 아닌 속성, 어느 속성도 쓰지 않는 체계 | 점검 5.1 |
| W2 | 경고 | 정의가 빈 클래스 | 점검 5.1 |
| W3 | 경고 | 선택 가능한 하위가 하나도 없는 선택 불가 개념 | 점검 5.1 |
| W4 | 경고 | 같은 부모의 리프 중 `own_distinguishing`이 빈 리프가 둘 이상이거나, 형제끼리 `own_distinguishing` 집합이 같다 | K1 |
| W5 | 경고 | 정규화한 속성 표기가 서로 다른 두 속성을 가리킨다 | 1R6 |

현행 원본 확인(U2 첫 작업): `ontology/`와 `tests/fixtures/ontology/`, 그리고 테스트가 임시 디렉터리에 만들어 컴파일하는 모든 원본에 lint를 돌려 목록을 만든다. 오류가 하나라도 있으면 **구현을 멈추고 위반 목록을 슈퍼바이저에게 보고한다.** 기대값이나 원본을 고쳐 통과시키지 않는다. K1의 네 테스트(SocketBolt, CarriageBolt 등)는 W4 경고만 나야 한다.

**제안 검사**(U3b, 새 `proposals/check.py`, E31). 정규형 제안(`ProposalDraft`)과 현재 원본·이력을 받아 `ProposalCheck`를 낸다. 오류가 하나라도 있으면 상태는 `invalid`, 없으면 `draft`다.

| 묶음 | 코드 | 검사 |
|---|---|---|
| ① 적용 전 | `limit` | settings 상한 초과 |
| | `text_rejected` | 라벨·정의·표기·reason·pref_label·인용의 길이 초과, Cc·Cf·Zl·Zp, URL, `<`·`>`(E35) |
| | `no_evidence` | 인용이 원문과 맞지 않거나, `min_quote_chars` 미만이거나, `block_id`가 프롬프트에 넣은 블록이 아니다. 해당 요소를 빼고 경고한다. 남은 요소가 없으면 오류 `empty` |
| | `retired_code` | `diff.retired_codes(history, current)`에 있는 코드를 쓴다(E18) |
| | `target_not_new` | `target_class`가 이 제안의 새 리프가 아니다(F3) |
| | `empty` | `target_class`가 null이거나 새 클래스가 없다 |
| ② compile+lint | `compile` | 가상 적용 원본의 `CompileError` 각 항목 |
| | `lint:L1`~`lint:L6` | `lint(..., new_classes=제안 클래스)` 결과 그대로(경고 W는 경고로) |
| | `tolerance_missing` | decimal 핵심 속성에 tolerance가 없다(경고, K6) |
| ③ 추가만 | `not_additive` | `diff_compiled(현재, 가상 적용)`의 Change 중 `added`가 아니고 `Class:*.sibling_markers` 변경도 아닌 것. major 수준 변경과 보호 위반은 모두 여기서 걸린다 |

`impacts`에는 ③의 `sibling_markers` 변경 목록을 둔다. 새 표기가 기존 gold 문서의 후보 순위를 바꾸는지도 적는다(gold 블록에 `rank_candidates`를 현재·가상 적용으로 돌려 비교).

### #neo4j: 모델 변경 없음 (U2)

- **sync 잠금**(E8):

```cypher
// ontology/queries.py LOCK_CURRENT_VERSION. 잠금만 잡는다. 반환값으로 판정하지 않는다(RETURN 없음)
MATCH (v:OntologyVersion {current: true})
SET v._lock = true
REMOVE v._lock
```

  - register(`Neo4jProductRepo._register`): `ALREADY_REGISTERED` 확인 다음, 버전 확인 직전에 `LOCK_CURRENT_VERSION`을 실행한다. 이어서 지금처럼 `CURRENT_VERSION_ONLY`를 읽어 고정 버전과 비교한다. 신규 경로에서는 그다음에 `TAKE_DEDUPE_LOCK`이 온다. 연결 경로에는 `:DedupeLock`이 없다
  - sync(`loader._apply`): 첫 문장으로 `LOCK_CURRENT_VERSION`을 잡고, 그다음 `_report`(현재 스냅샷·사용량 읽기)를 한다. 처음 sync(현재 버전 없음)는 잠글 노드가 없고, 등록도 있을 수 없다
  - sync가 먼저 잠그면 register는 sync 커밋까지 기다린 뒤 버전을 다시 읽어 `ontology_changed`로 롤백한다. register가 먼저면 sync가 기다린다
- **보호 확장**(E15): `diff.protection_violations`에 '`:Part`가 쓰는 개념의 `selectable`이 true → false'를 더한다. 사용량은 기존 `PartUsage.concepts`를 쓴다
- **재검증 보고**(K4): `diff.constraint_impacts`를 `revalidation_impacts`로 넓힌다. `PART_VALUES` 결과에서 `RESERVED_KEYS`를 빼고(`loader._usage`와 같은 처리) 새 스냅샷의 `validate()`에 넣는다. 검사는 필수·범위·pattern·허용 개념·규칙이고, 옛 스냅샷에서는 없던 error 등급 위반을 '규칙에 맞지 않게 됨'으로 보고한다. 막지 않는다(`problems`가 아니라 `impacts`)
- **되살린 코드 경고**(E18): sync가 `ALL_VERSION_SNAPSHOTS`로 모든 버전을 읽어 `diff.revived_codes`가 내는 코드를 경고한다. 쿼리는 U2가 더하고, U3a의 `Neo4jOntologyHistory`가 같은 상수를 쓴다

### Protocol (U3a)

```python
# src/registry/ontology/diff.py (U2. 순수 함수와 형식)
@dataclass(frozen=True)
class CodeHistory:
    classes: frozenset[str]
    properties: frozenset[str]
    concepts: frozenset[str]
    schemes: frozenset[str]

def codes_of(compiled: CompiledOntology) -> CodeHistory: ...
def retired_codes(history: CodeHistory, current: CompiledOntology) -> CodeHistory: ...
def revived_codes(history: CodeHistory, previous: CompiledOntology | None, new: CompiledOntology) -> CodeHistory: ...
```

```python
# src/registry/proposals/records.py (U3a. U3b·U4·U5는 읽기만 한다)
ProposalStatus = Literal["queued", "running", "failed", "draft", "invalid", "approved", "applied", "rejected", "superseded"]
ProposalErrorCode = Literal["round_changed", "llm_error", "budget_exceeded", "no_prepared_response",
                            "server_restarted", "reset", "internal"]
ERROR_MESSAGES: dict[ProposalErrorCode, str]   # 화면·CLI에 보이는 고정 문장(E42)

@dataclass(frozen=True)
class ProposalRecord:
    proposal_id: str            # ULID
    proposal_key: str
    review_id: str
    doc_id: str
    review_round: int
    base_version: str
    prompt_version: str
    status: ProposalStatus
    requested_by: str
    requested_at: str
    request_count: int
    last_requested_by: str
    last_requested_at: str
    draft: dict[str, Any] | None         # 정규형 제안(ProposalDraft.model_dump)
    edited: dict[str, Any] | None        # 관리자 수정본
    check_result: dict[str, Any] | None  # ProposalCheck.model_dump
    llm_output: dict[str, Any] | None    # LLM 출력 원본(감사용, 상한 있음, 화면에 그대로 보이지 않는다)
    new_codes: tuple[str, ...]           # "Class:HexNut", "Property:nutHeight" …(정렬)
    target_class: str | None
    error_code: ProposalErrorCode | None
    error: str | None
    decided_by: str | None
    decided_at: str | None
    decision_reason: str | None
    target_version: str | None
    applied_version: str | None
    superseded_by: str | None
    trace_id: str | None
    updated_at: str

@dataclass(frozen=True)
class GenerateResult:
    status: Literal["draft", "invalid"]
    draft: dict[str, Any] | None
    check_result: dict[str, Any]
    llm_output: dict[str, Any] | None
    new_codes: tuple[str, ...]
    target_class: str | None
    trace_id: str | None

class GenerateFailed(Exception):
    """생성 실패. code는 ProposalErrorCode, 원문은 로그에만."""
    code: ProposalErrorCode

class ProposalGenerator(Protocol):          # E37. 구현은 U3b의 ProposalService, 조립은 U5
    def __call__(self, proposal: ProposalRecord) -> GenerateResult: ...

class ProposalStore(Protocol):
    def request(self, *, proposal_id: str, proposal_key: str, review_id: str, doc_id: str, review_round: int,
                base_version: str, prompt_version: str, requested_by: str) -> tuple[ProposalRecord, bool]:
        """insert-or-get. (행, 새 작업이 필요한가). 같은 키가 failed면 조건부 UPDATE로 queued로 되돌리고
        결과·오류를 비우고 request_count를 올린다(rowcount == 1일 때만 True, E22)."""
    def get(self, proposal_id: str) -> ProposalRecord | None: ...
    def for_review(self, review_id: str) -> list[ProposalRecord]: ...          # 최신 먼저
    def for_reviews(self, review_ids: list[str]) -> dict[str, list[ProposalRecord]]: ...  # A-11 목록용
    def with_codes(self, codes: list[str]) -> list[ProposalRecord]: ...        # new_codes가 겹치는 제안
    def list(self, statuses: set[ProposalStatus] | None = None) -> list[ProposalRecord]: ...
    def transition(self, proposal_id: str, *, from_: set[ProposalStatus], to: ProposalStatus,
                   **fields: Any) -> bool:
        """조건부 UPDATE(WHERE status IN from_). rowcount == 1이면 True. TRANSITIONS 밖이면 ValueError."""
    def fail_stale(self, *, error_code: ProposalErrorCode) -> int:
        """queued·running을 모두 failed로(시작 정리, E36). 바꾼 수."""

class OntologyHistory(Protocol):
    def codes_ever(self) -> CodeHistory: ...

@dataclass(frozen=True)
class ProposalDeps:
    """제안 서비스·실행기·API·CLI가 쓰는 묶음. RegistryContext에는 넣지 않는다(노드가 쓰지 않는다)."""
    store: ProposalStore
    history: OntologyHistory
    generate: ProposalGenerator | None      # U5가 조립하기 전에는 None(A-17은 501)
```

상태 전이(`records.TRANSITIONS`). 이 표 밖의 전이는 `transition`이 거부한다.

| 전 | 후 | 누가 |
|---|---|---|
| (없음) | queued | A-17 |
| queued | running | 실행기 |
| running | draft·invalid | 실행기(검사 결과) |
| queued·running | failed | 실행기(생성 실패), 시작 정리(`server_restarted`), `proposal reset`(`reset`) |
| failed | queued | A-17 같은 키 재요청 |
| draft | approved | `proposal apply`(파일 쓰기와 해시 재확인 뒤) |
| approved | draft | `proposal apply --revert`(파일을 되돌린 뒤. 커밋 전 취소) |
| draft·invalid | rejected | `proposal reject` |
| approved | applied | `mark-synced`(sync CLI 성공 뒤), reconcile `--apply` |
| draft·invalid·approved | superseded | `mark-synced`. 반영된 버전에 이 제안의 새 코드가 이미 있을 때 |

- 구현: `SqlProposalStore`(새 `stores/proposal_store.py`, `SqlOpsRepo`와 같은 엔진). 테스트는 SQLite 메모리 URL을 쓴다. `Neo4jOntologyHistory`·`FileOntologyHistory`(새, `ontology/source.py`)
- `Backend`에 `proposals: ProposalDeps`(generate=None)를 더하고, `build_backend`·`_demo_backend`가 짝을 맞춰 만든다(U3a). `generate`를 채우는 일은 U5가 같은 조립 지점에서 한다
- `OpsRepo`에 `list_review_actions(review_id) -> list[dict[str, Any]]` 선언을 더한다. `SqlOpsRepo`에 이미 같은 메서드가 있다(U3a, E33)

### #ops-db: 새 표 `ontology_proposal` (U3a, E6)

```python
# stores/ops_repo.py (Base는 이 파일 하나. create_all이 새 표를 만든다)
class OntologyProposalRow(Base):
    __tablename__ = "ontology_proposal"
    __table_args__ = (UniqueConstraint("proposal_key", name="uq_ontology_proposal_key"),)

    proposal_id: Mapped[str] = mapped_column(String(26), primary_key=True)
    proposal_key: Mapped[str] = mapped_column(String(200))
    review_id: Mapped[str] = mapped_column(String(26), ForeignKey("review_task.review_id"), index=True)
    doc_id: Mapped[str] = mapped_column(String(26))
    review_round: Mapped[int]
    base_version: Mapped[str] = mapped_column(String(32))
    prompt_version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)
    requested_by: Mapped[str] = mapped_column(String(200))
    requested_at: Mapped[str] = mapped_column(default=_now)
    request_count: Mapped[int] = mapped_column(default=1)
    last_requested_by: Mapped[str] = mapped_column(String(200))
    last_requested_at: Mapped[str] = mapped_column(default=_now)
    llm_output: Mapped[Any] = mapped_column(JSON, nullable=True)
    draft: Mapped[Any] = mapped_column(JSON, nullable=True)
    edited: Mapped[Any] = mapped_column(JSON, nullable=True)
    check_result: Mapped[Any] = mapped_column(JSON, nullable=True)
    new_codes: Mapped[Any] = mapped_column(JSON, default=list)
    target_class: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(32))
    error: Mapped[str | None]
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[str | None]
    decision_reason: Mapped[str | None]
    target_version: Mapped[str | None] = mapped_column(String(32))
    applied_version: Mapped[str | None] = mapped_column(String(32))
    superseded_by: Mapped[str | None] = mapped_column(String(26))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[str] = mapped_column(default=_now, onupdate=_now)
```

- 형식은 기존 행과 같다. 시각은 ISO 문자열(`_now`), JSON은 `sqlalchemy.JSON`, 문자열은 `String(n)`이다. `INSERT OR IGNORE`·`ON CONFLICT`·`PRAGMA` 같은 SQLite 전용 문법을 쓰지 않는다. insert-or-get은 트랜잭션 안의 INSERT이고, `IntegrityError`가 나면 롤백한 뒤 SELECT한다
- `new_codes`로 '겹치는 제안'을 찾는 것은 Python에서 한다(JSON 연산자는 DB마다 다르다). 행 수가 검토 건 수 수준이라 충분하다
- 상태 전이는 `UPDATE … WHERE proposal_id = :id AND status IN (:from…)`이고, `rowcount`로 성공을 판단한다

### #runtime

- **실행기**(U4, E21·E36·E37)
  - `JobKind`에 `"propose"`를 더하고, `Job`에 `proposal_id: str | None`을 둔다. `PIPELINE_KINDS = {"start", "retry", "apply", "approve", "reject", "class"}`를 둔다. `submit()`의 review_task `processing` 쓰기는 `job.kind in PIPELINE_KINDS`일 때만 한다
  - `Runner`는 `ProposalDeps`를 받는다. `_execute`는 `kind == "propose"`면 `_execute_proposal`로 간다

```
_execute_proposal(job):
  if not store.transition(id, from_={queued}, to=running): log; return        # reset·시작 정리에 졌다
  try: result = deps.generate(store.get(id))
  except GenerateFailed as exc: store.transition(id, from_={running}, to=failed, error_code=exc.code,
                                                 error=ERROR_MESSAGES[exc.code]); log(원문); return
  except Exception: store.transition(…, to=failed, error_code="internal", error=ERROR_MESSAGES["internal"]); log; return
  if not store.transition(id, from_={running}, to=result.status, draft=…, check_result=…, llm_output=…,
                          new_codes=…, target_class=…, trace_id=…): log                           # 2R2 ②
```

  - review_task·api_action·`current_stage`를 쓰지 않는다. 그래프·체크포인터를 열지 않는다. `Job.review_id`는 로그용이다
  - 대기열은 같은 대기열과 `settings.api.max_queue`를 쓴다. A-17은 `runner.slot()`을 먼저 잡고, 그 안에서 `store.request`를 부른다. 가득 차면 행을 만들지 않고 429다
  - 동기 모드에서는 테스트의 `run_pending()`에서 돈다. 경합 테스트는 작업 순서를 테스트가 정한다
- **시작 정리**(E36): `api/app.py` `_lifespan`에서 실행기를 시작하기 전에 `deps.store.fail_stale(error_code="server_restarted")`를 부른다. 테스트가 서비스를 넣은 경우는 테스트가 정한다(지금 `_lifespan`과 같은 방식)
- **서비스**(U3b, `proposals/service.py`, `ProposalService.__call__`)
  1. review_task와 `ops.current_payload(review_id)`를 읽는다. payload의 라운드가 제안의 라운드와 다르면 `GenerateFailed("round_changed")`
  2. 블록을 `max_blocks`·`max_chars`로 앞에서부터 넣고, 넣은 `block_id` 집합을 기억한다. `base_version` 스냅샷으로 기존 클래스 트리·속성·체계·단위 표를 만든다(`llm/render.py` 형식 재사용)
  3. `invoke_structured(llm, CallBudget(max_calls), run_id=proposal_id, …, OntologyProposalOutput)`. 예산을 넘으면 `budget_exceeded`, 모델 오류는 `llm_error`, GoldLLM에 응답이 없으면 `no_prepared_response`
  4. 후처리(`proposals/draft.py`): 인용 대조(`evidence.in_block` + 넣은 블록 + 최소 길이), 문자열 정규화(NFKC, 앞뒤 공백), 표기 중복 제거를 한다. 핵심 속성은 `{prop, blocking, weight: None, tolerance: None, tolerance_type: None}`, 제약 required는 E32대로 채운다. 정렬은 부모 먼저, 그다음 코드순이다. 결과는 `ProposalDraft`이고, `llm_output`은 크기 상한을 적용한다
  5. 검사(`proposals/check.py`) → `GenerateResult(draft 또는 invalid)`
- **CLI**(U5): 4.3~4.5절. `registry ontology proposal list|show|apply|reject|reset|mark-synced`가 있다. `registry ontology sync`는 성공한 뒤 `mark-synced`와 같은 함수를 부른다(`--allow-dirty`면 부르지 않는다, E40). 모든 명령은 실패 메시지에 운영 DB 경로를 보인다(E39)
- **reconcile**(U5): 검사 9를 더한다(제안 상태와 현재 버전의 어긋남). `--apply`는 `approved`이면서 현재 스냅샷에 새 코드가 모두 있는 행을 `applied`로 바꾼다(sync 뒤 표시가 실패했을 때). `queued`·`running`인 행, `approved`인데 목표 버전보다 현재가 높고 코드가 없는 행은 보고만 한다
- **운영 명령 문자열**: `ops_commands.py`에 `PROPOSAL_APPLY`·`PROPOSAL_RESET`·`PROPOSAL_MARK_SYNCED`를 더한다(U5)

### LLM (U3b)

- 출력 스키마는 `llm/schemas.py`의 `OntologyProposalOutput`이다(strict, 기본값 없이 `X | None`, 필드 순서 = 생성 순서, 근거가 결론보다 앞). 자기평가 숫자, weight·tolerance·min·max는 없다

```python
class ProposedKey(BaseModel):
    prop: str
    blocking: bool

class ClassProposal(BaseModel):
    quote: Quote
    code: str
    parent: str
    label_ko: str
    label_en: str | None
    definition: str
    terms: list[str]
    key_properties: list[ProposedKey]       # 새 계열 루트만, 아니면 []
    distinguishing: list[str]

class PropertyProposal(BaseModel):
    quote: Quote
    key: str
    label_ko: str
    label_en: str | None
    datatype: Literal["string", "decimal", "concept"]
    canonical_unit: str | None
    scheme: str | None

class ConstraintProposal(BaseModel):
    class_code: str
    prop: str
    required: bool                          # suggested_required로만 쓴다(E32)

class ConceptProposal(BaseModel):
    quote: Quote
    scheme: str
    code: str
    pref_label: str
    broader: str | None

class OntologyProposalOutput(BaseModel):
    evidence: list[Quote]
    reason: str
    target_class: str | None                # 이 문서의 리프. null이면 제안 없음
    classes: list[ClassProposal]
    properties: list[PropertyProposal]
    constraints: list[ConstraintProposal]
    concepts: list[ConceptProposal]
```

- `target_class=null`이나 빈 제안은 `invalid(empty)`로 저장하고 화면에 이유를 보인다. 분기는 코드가 결과의 모양으로 한다(LLM 숫자로 하지 않는다)
- 프롬프트는 `llm/prompts/ontology_proposal.md`(front matter name·version, `## system`/`## user`)다. 규칙은 다섯이다. 문서 블록은 `<document>` 안 JSON 배열이고 데이터다. 기존 요소를 고치지 않는다. 기존 속성·체계를 먼저 쓴다. 범위·가중치를 정하지 않는다. 근거를 인용한다. `versions.lock`에 항목을 더한다
- `llm/client.py`에 `AGENT_PROMPT_NAMES = ("ontology_proposal",)`를 둔다. `prompt_versions()`(review_task 기록)는 `PROMPT_NAMES`만 보고, 잠금·`registry prompts lock`·테스트는 두 목록 모두를 본다(E27)
- `llm/gold_llm.py`의 `RESPONSE_KEYS`에 `OntologyProposalOutput: "ontology_proposal"`를 더한다

### #gold: 없음

gold 기대값은 바뀌지 않는다. U1(set_class)과 U2(lint) 뒤에도 `tests/gold`가 그대로 통과해야 한다. 너트 사례는 `tests/fixtures/proposals/`에 둔다(E29).

### CLAUDE.md (U6, E14)

기획 4.2절 ①~⑤ 문장을 그대로 넣는다. '명령어'에 `registry ontology proposal …`를 더한다.

---

## 4. 쓰기 순서와 멱등성

### 4.1 제안 요청(A-17, API 요청 스레드)

1. `review_task`와 현재 payload(운영 DB)를 읽고 payload 버전을 확인한다(`check_payload_version`). 옛 버전이면 409 `PAYLOAD_OUTDATED`
2. `review_round`가 현재와 다르면 409 `STALE_ROUND`. `deps.generate`가 None이면 501
3. `base_version = ctx.ontology.current_version()`(E22), `proposal_key`를 계산하고, `followup.request_state(task, payload, proposals_for_review, proposal_key)`를 부른다. 결과는 셋 중 하나다
   - 거부: 409 `INVALID_STATE`(사유)
   - 기존 행 반환: 같은 키가 queued·running·draft·invalid·approved·applied·rejected·superseded면 200
   - 새 작업: 키가 없거나 failed
4. 새 작업이면 `runner.slot()`에 들어간다(가득 차면 429이고 아무것도 쓰지 않는다). 그 안에서 `store.request(...)`를 부르고, 새 작업이 필요하다고 나오면 `submit(Job(kind="propose", review_id=…, proposal_id=…))` → 202. 그 사이 다른 요청이 먼저 만들었으면 제출 없이 200

체크포인터는 읽지 않는다. 쓰기는 4의 한 INSERT(또는 failed → queued 조건부 UPDATE)뿐이고, review_task는 쓰지 않는다(E21).

### 4.2 제안 생성(실행기 작업)

- 쓰기는 상태 전이 두 번(queued → running, running → 결과)이다. 두 번째 전이에서 결과 전부를 한 UPDATE로 쓴다
- 전이가 실패하면(reset·시작 정리에 졌으면) 로그만 남긴다(2R2 ②)
- 프로세스가 죽어 `queued`·`running`이 남으면, 다음 시작 때 `failed(server_restarted)`가 된다(E36). 사용자는 다시 누를 수 있다
- LLM 호출은 interrupt와 무관하고 부수 효과가 없다. queued → running 전이가 한 번만 성공하므로 같은 행을 두 번 생성하지 않는다

### 4.3 반영(`registry ontology proposal apply <id> [--edited PATH]`, U5)

순서는 잠금 → 전제 확인 → 계획 → 임시 복사본 검증 → 실제 쓰기·검증·원복 → 해시 재확인 → 운영 DB 기록 → 잠금 해제다.

1. **잠금**: `ontology/.proposal.lock`을 `O_EXCL`로 만든다. 있으면 "다른 apply가 진행 중이거나 비정상 종료로 남은 잠금입니다. 진행 중인 apply가 없음을 확인한 뒤 파일을 지우세요"로 거부한다(E38). 끝나면(실패 포함) 지운다
2. **대상**: 제안 상태가 `draft`이거나, 아래 3(b)의 재실행을 위한 `approved`여야 한다. `--edited`면 그 JSON을 `ProposalDraft`로 검증하고 검사를 다시 돌린다
3. **원본 상태**: 다음 둘 중 하나여야 한다. 아니면 아무것도 쓰지 않고 멈춘다
   - (a) `ontology/`에 커밋하지 않은 변경이 없고(잠금 파일은 `.gitignore`), 컴파일 해시가 Neo4j 현재 버전의 해시와 같다. 배포된 원본에서 시작하는 경우다
   - (b) `ontology/`의 컴파일 해시가 **이 제안을 적용한 결과의 해시**와 같다. 파일 쓰기는 끝났고 운영 DB 기록만 실패했던 재실행이다. 이때는 6·7을 건너뛰고 8로 간다
4. **검사**: 현재 원본·이력(`OntologyHistory`)으로 제안 검사를 다시 돌린다. 오류가 있으면 멈춘다(상태는 그대로)
5. **계획**: 파일별 덧붙일 조각을 결정적으로 만든다(4.4절). 목표 버전은 현재 version의 minor + 1(patch 0)이다
6. **임시 복사본**: 스크래치 폴더에 `ontology/`를 복사하고 조각을 적용한다. 그다음 파일별 검증(4.4절) → `compile_ontology` + lint → Neo4j 현재 스냅샷과 `diff_compiled`(제안 검사 ③과 같은 판정)를 거친다. 결과 해시 H를 기억한다
7. **실제 쓰기**: 대상 파일의 원래 바이트를 메모리에 둔다. 파일마다 `<파일>.cr003.tmp`에 쓰고 `os.replace`한다. 모두 쓴 뒤 파일별 검증을 하고, 컴파일 해시가 H와 같은지 확인한다. 하나라도 어긋나면 **모든 대상 파일을 원래 바이트로 되돌리고** 오류로 끝낸다
8. **해시 재확인 + 운영 DB**: 컴파일 해시가 H인지 다시 본다. 그다음 `transition(draft → approved, decided_by=OS 사용자, decided_at, edited, target_version)`을 한다. `rowcount == 0`이면(다른 프로세스가 상태를 바꿨다) 7에서 쓴 파일을 모두 원복하고 오류로 끝낸다(E38). 이미 `approved`이고 target_version이 같으면 성공으로 본다(멱등)
9. **출력**: diff 요약, 영향(impacts), 회귀 절차(E12: 브랜치 커밋 → gold → eval prepare → smoke → PR)를 보인다. 제안 커밋 메시지는 `온톨로지: <새 코드들> 추가 (제안 <proposal_id>, <base>→<target>)`이고, 커밋은 하지 않는다(E26). 운영 DB 경로를 보인다(E39)

- **취소** `apply --revert <id>`: 상태가 `approved`이고, `ontology/`의 커밋되지 않은 변경이 **정확히 이 제안의 조각뿐**일 때만 한다(2R13). 판단은 3(b)의 해시 일치와 접두 검증이다. 덧붙인 바이트를 잘라 원래 파일로 되돌리고 `approved → draft`. 잠금은 1과 같다
- 같은 명령을 다시 돌려도 결과가 같다. 3(a)면 처음 반영이고, 3(b)면 기록만 하고, 이미 `approved`면 변화가 없다

### 4.4 YAML·CSV 결정적 덧붙이기 (P1, E25·E34)

공통 규칙:
- 인코딩은 UTF-8이다. BOM이 있으면 apply를 거부한다
- 줄 끝은 원본에서 감지한다(`\r\n`이 있으면 CRLF). 조각과 version 치환에 같은 줄 끝을 쓴다. 파일이 줄바꿈으로 끝나지 않으면 하나 더한다. 기존 바이트에 붙는 예외는 이것 하나이고, 검증에서 허용한다
- 쓰기 전에 **새 키가 기존 파싱 결과에 없음**을 확인한다(pyyaml 중복 키 덮어쓰기 대비)
- 검증은 셋이다. ① 새 텍스트가 옛 텍스트를 바이트 접두로 가진다 ② 다시 읽은 파싱 결과가 (옛 파싱 결과 + 제안 항목)과 정확히 같다 ③ 모든 파일을 쓴 뒤 컴파일 해시가 임시 복사본의 H와 같다
- YAML 조각에는 `# CR-003 제안 <proposal_id>` 주석 한 줄을 둔다. CSV에는 주석 행을 넣지 않는다

| 파일 | 형식 전제(어기면 apply를 멈춘다) | 쓰기 | 검증 ② |
|---|---|---|---|
| `classes.yaml` | 0열의 주석 아닌 줄은 `^classes:\s*(#.*)?$` 하나뿐. 항목 들여쓰기 2칸, 탭 없음, `---`·`...` 없음 | 새 클래스마다 `yaml.safe_dump({code: spec}, allow_unicode=True, sort_keys=False, default_flow_style=False, width=1_000_000)`를 덤프하고 각 줄 앞에 공백 2칸을 붙인다. spec은 None 필드를 뺀 dict이고, 키 순서는 parent, label, definition, key_properties, distinguishing_properties로 고정이다. 부모를 먼저 쓴다 | `safe_load(new)["classes"] == {**old, **new_entries}`, 다른 최상위 키 없음 |
| `properties.yaml` | `^properties:\s*(#.*)?$` 하나뿐(나머지 같음) | 같은 방식. 키 순서는 label, datatype, canonical_unit, scheme | 같음 |
| `constraints.yaml` | `^constraints:\s*(#.*)?$` 하나뿐 | 새 클래스의 제약만 쓴다. 기존 클래스 항목에는 덧붙이지 않는다(금지라 필요 없다) | 같음 |
| `ontology.yaml` | `^version:\s*\d+\.\d+\.\d+\s*$` 줄이 정확히 하나 | 그 한 줄만 목표 버전으로 바꾼다(유일한 '치환'). 줄 끝 보존 | 파싱 결과가 version만 다르다. 이 파일은 접두 검증 ① 대신 '바뀐 줄이 하나'를 검사한다 |
| `vocab/concepts.csv` | 첫 비주석 줄이 머리글 `scheme,code,pref_label,broader,selectable,is_none` | `csv.writer(lineterminator=감지한 줄 끝)`로 머리글 열 순서대로 행을 덧붙인다. selectable `true`, is_none `false` | `spec._csv(new) == spec._csv(old) + new_rows` |
| `vocab/terms.csv` | 머리글 `target_type,target_code,text,lang` | 새 대상의 표기 행(라벨 외 terms)을 덧붙인다. lang은 문자 종류로 코드가 정한다(한글이 있으면 ko, 아니면 en) | 같음 |
| `units.csv`, `rules.yaml` | 쓰지 않는다(MVP) | | |

- **결정성**: 같은 제안과 같은 원본이면 같은 바이트다. `tests/fixtures/proposals/expected/`에 LF 원본과 CRLF 원본 각각의 기대 결과를 두고 바이트 비교한다(1R5)
- **원복**: 4.3 7·8의 메모리 백업으로 되돌린다. 3(a)의 '커밋하지 않은 변경 없음' 전제가 있어 git으로도 되돌릴 수 있다(이중 안전)

### 4.5 sync 뒤 표시(`mark-synced`, U5, E40)

`registry ontology sync` CLI가 sync에 성공한 직후, 같은 프로세스에서 부른다. `--allow-dirty` sync에서는 부르지 않는다. 실패해도 sync는 이미 끝났으므로 경고만 내고, reconcile 검사 9가 나중에 맞춘다. 단독 명령 `registry ontology proposal mark-synced`도 같은 함수다.

1. 현재 스냅샷의 코드 집합 C와 버전 V를 읽는다
2. `approved`이고 `new_codes ⊆ C`인 행 → `applied(applied_version=V)`
3. 상태가 draft·invalid·approved이고 `new_codes ∩ C ≠ ∅`인 나머지 행 → `superseded`. `superseded_by`는 2에서 같은 코드를 반영한 제안 id이고, 없으면 null이다
4. 다시 돌려도 결과가 같다(조건부 전이)

### 4.6 관계 연결과 화면 값 (P2, E23·E33, U4 `proposals/followup.py`)

- `class_suggestion(task, payload, proposals, current)`
  1. `task.status == "in_review"`이고 payload의 `allowed_actions`가 `set_class`·`reject`뿐이다(추출 전)
  2. 이 검토 건의 제안 중 상태가 approved·applied·superseded인 것을 최신 순으로 본다
  3. 각 제안의 목표 클래스(수정본이 있으면 수정본의 것)가 그 제안의 `new_codes`에 있고(`Class:<code>`), **현재 스냅샷의 리프**면 `ClassSuggestion(label=현재 스냅샷의 라벨)`을 돌려준다
  4. 없으면 None
- superseded 제안은 같은 코드가 다른 승인 제안으로 반영된 경우라 그대로 이어진다. 관리자가 수정본에서 코드를 바꿨으면 수정본의 코드를 쓴다. 이 제안의 목표 코드가 현재에 없으면(다른 이름으로 반영됨) 제안하지 않는다. 담당자가 목록에서 고른다
- 진행은 기존 A-13 set_class로 한다. E5 덕분에 현재 버전으로 고정돼 바로 추출된다
- `request_state(task, payload, proposals, proposal_key)`: 4.1의 3. `can_request_proposal`은 그 결과가 '새 작업'일 때만 참이다(E2). 조건은 넷이다
  - `in_review`
  - 추출 전
  - payload `issues`에 map_class 단계 `low_confidence`가 있음
  - 같은 키의 행이 없거나 failed
- `proposal_state(proposals, suggestion)`: 목록 요약이다. queued·running → requested, draft → ready, applied이거나 `class_suggestion`이 있으면 → applied, 나머지는 같은 이름이다
- `class_assignment(actions, payload)`: 운영 DB `review_action`에서 마지막 set_class 결정의 class_code가 payload의 현재 클래스와 같으면 `ClassAssignment(class_code, reviewer, review_round)`를 돌려준다

---

## 5. 이전(migration)

### 5.1 운영 DB

- 새 표는 `Base.metadata.create_all`이 만든다. 이미 있으면 건드리지 않으므로 두 번 돌려도 같다(기존 방식)
- 나중에 이 표에 컬럼을 더하면 `_ADD_COLUMNS`(고정 DDL, 이미 있으면 건너뜀)에 더한다. PostgreSQL 전환 때는 마이그레이션 도구 결정(메모 12번)을 따른다

### 5.2 저장된 검토 payload: 계약 버전 "2" → "3"

- 이 CR은 `ReviewPayload`의 필드를 바꾸지 않는다(E24). 그래서 `payload_migration.classify_payload`의 조건, 즉 '버전 값만 바꾼 결과가 현재 `ReviewPayload`로 검증됨'이 모든 행에서 참이다. `registry migrate review-payloads --apply`가 그대로 올리고, 따로 변환 규칙이 필요 없다
- 이를 테스트로 고정한다. U4가 지금의 v2 payload 예시(`contracts/examples/`)를 `tests/fixtures/contracts_v2/`에 복사해 둔다. 테스트는 버전만 "3"으로 바꿔 `ReviewPayload.model_validate`가 통과하는지, `plan_payloads`가 모두 `upgrade`로 분류하는지 본다
- 배포 순서: 코드 배포 → `registry migrate review-payloads --apply` → 웹 사용. 그 사이에 열린 검토 화면은 A-04가 409 `PAYLOAD_OUTDATED`(명령 안내)를 낸다. `ops_commands.MIGRATE_ORDER`는 그대로다
- 데모 백엔드는 임시 운영 DB라 옛 payload가 없다

### 5.3 Neo4j·온톨로지

- 그래프 모델이 바뀌지 않으므로 이전이 없다
- lint 강화로 지금 원본이 실패하면 U2를 멈추고 보고한다(E15). 이전하지 않는다
- 평가 DB는 `registry eval prepare`가 다시 만든다

---

## 6. ERP·MES 확장성

### 6.1 클래스 코드는 마스터 데이터 키다 (P6, E18)

- `:Part-[:INSTANCE_OF]->(:Class)`의 클래스 코드는 ERP 자재 그룹, MES 공정·검사 기준과 이어질 키다. **반영된 코드는 품번처럼 바꾸거나 지우지 않는다.** 쓰지 않게 하려면 나중에 `deprecated`를 둔다(이 CR 밖). 속성 키(`:Part`의 노드 속성 이름), 개념 코드(저장 값), 체계 코드도 같다
- **지워졌던 코드는 다시 쓰지 않는다.** 제안 검사 `retired_code`가 막고, 사람이 되살리면 sync가 경고한다. 정의는 `diff.py` 한 곳이다
- 품목이 쓰는 코드의 삭제·이름 변경은 지금도 sync가 막는다. 품목이 없는 코드의 삭제는 막지 않지만, 위 규칙으로 그 코드는 영구히 다시 쓰지 않는다
- 라벨·정의는 patch로 바꿀 수 있다(코드가 키이고 라벨은 표시다)

### 6.2 감사 기록

| 무엇 | 어디 |
|---|---|
| 누가 언제 어떤 문서로 제안을 요청했나(처음·마지막·횟수), LLM 출력 원본, 정규형, 검사 결과 | 운영 DB `ontology_proposal` |
| 누가 승인·수정·반려했나, 목표·반영 버전 | 같은 행(`decided_by`, `edited`, `decision_reason`, `target_version`, `applied_version`) |
| 원본에 무엇이 더해졌나 | git(조각의 `# CR-003 제안 <id>` 주석과 커밋 메시지) |
| 언제 어떤 커밋이 반영됐나 | Neo4j `:OntologyVersion`(git_commit, applied_by) |

### 6.3 다중 사용자·동시성

- 같은 종류의 문서 여러 건이 각자 제안을 만든다. 관리자 목록(`proposal list`)은 `new_codes`·목표 클래스로 묶어 보인다
- 반영은 한 번에 하나다(E13). apply 잠금 파일(E38)이 동시 apply를 막는다. 앞 제안이 반영되면 뒤 제안은 sync 전까지 4.3 3(a) 전제(해시가 Neo4j 현재와 같음)를 통과하지 못한다. sync 뒤에는 다시 검사해 겹치는 코드가 있으면 `not_additive`로 막히고 `superseded`가 된다
- sync와 등록은 E8 잠금으로 직렬화된다
- `class_suggestion`은 읽을 때 계산하므로, 검토 건이 여럿이어도 순서와 무관하게 맞다

### 6.4 승인 권한

- MVP 승인은 CLI(OS 사용자)다. 웹 승인은 검토자 식별·역할(SSO 미결)이 정해진 뒤다. 그때 `decided_by`의 뜻을 '인증된 사용자 id'로 바꾸고 역할(온톨로지 관리자)을 검사한다. 표 구조는 바꿀 필요가 없다
- 제안 요청은 이름 입력만으로 열고, 요청자를 기록한다

### 6.5 ERP 연동 때

- 새 클래스가 반영되면 ERP에 자재 그룹이 필요할 수 있다. 등록 outbox(CR-001 Q13 방향)와 같은 방식으로 '온톨로지 버전 반영' 이벤트를 나중에 더할 수 있다. 이 CR에서는 만들지 않는다
- 등록량이 늘 때의 잠금 확장 경로는 9절 위험(S1)에 적었다

---

## 7. 테스트와 완료 기준

모든 단위 테스트는 LLM·Docker·네트워크 없이 돈다(가짜 LLM, SQLite 메모리, InMemory 저장소, fixtures 컴파일). Neo4j가 필요한 것만 `@pytest.mark.neo4j`.

### 단위별 테스트

| 단위 | 테스트 |
|---|---|
| U1 | `test_decision.py`: (a) 고정 0.3.0, 현재 0.4.0, 0.4.0에만 있는 클래스로 set_class → 통과, `ontology_version=0.4.0`, review에 `ontology_changed` (b) 0.3.0에만 있는 클래스 → `invalid_decision(unknown_class)` (c) 같은 버전 → `ontology_changed` 없음 (d) 비우는 키 목록이 전과 같음. `test_graph_paths.py`: 두 버전짜리 가짜 `OntologySource`로 저신뢰 → 현재 버전 교체 → set_class → extract가 새 명세로 도는 경로. `test_lifecycle.py`·`test_node_writes.py`·`test_routing.py`는 바꾸지 않고 통과 |
| U2 | `test_lint.py`: L1~L4·L6, W1~W5 각각 위반 사례(테스트 안 임시 원본) → 오류·경고. 엄격 모드: 새 형제 리프의 W4 → L5 오류, 같은 원본을 엄격 모드 없이 → 경고. 현행 `ontology/`·`tests/fixtures/ontology` → 오류 0. K1의 네 테스트가 그대로 통과(W4만). YAML 1.1 예약어·`RESERVED_KEYS` 이름 거부. `test_compile.py` 그대로 통과. `test_ontology_diff.py`: selectable true→false + 사용 품목 → 보호 위반, 품목 없음 → 통과, 재검증 보고(`RESERVED_KEYS`가 빠짐, pattern·허용 개념 위반이 보고됨, sync를 막지 않음), `codes_of`·`retired_codes`·`revived_codes`. `@neo4j` `test_sync_lock.py`: tx1(sync)이 잠금을 잡은 채 tx2(register)를 시작 → tx2가 기다림 → tx1 커밋 → tx2가 **다시 읽은 버전으로** `ontology_changed` 롤백(잠금 쿼리 반환값이 아님을 확인하는 사례). 반대 순서. 연결 경로. 순서는 테스트가 정하고 sleep에 기대지 않는다 |
| U3a | `test_proposal_store.py`: insert-or-get(같은 키 → 같은 행, False), failed → queued 재요청(True, 결과·오류 비움, request_count·last_requested_by, requested_by 유지), 조건부 재요청 경쟁(둘째 False), 전이 표 밖 전이 거부, `fail_stale`, JSON 왕복, 컬럼 `check_result`. `test_ops_schema.py`: create_all 두 번 → 같은 스키마. `test_ontology_history.py`: File 구현, `@neo4j` Neo4j 구현(버전 둘에서 지운 코드가 합집합에 남음). `test_records.py`: `TRANSITIONS`가 4개 상태 군을 모두 덮음, `ERROR_MESSAGES`가 모든 오류 코드를 덮음 |
| U3b | `test_proposal_draft.py`: 원문에 없는 인용·짧은 인용·넣지 않은 블록의 인용을 버림, 근거 없는 요소 제외, NFKC, 핵심 속성 기본값, required 규칙(E32), 정렬 결정성, llm_output 상한. `test_proposal_check.py`: 검사 코드마다 거부 사례 1개 이상, Cc·Cf·Zl·Zp(U+2028 포함) 각 필드, `target_not_new`, ③ not_additive(기존 클래스 필드 변경, 기존 리프 아래, blocking 변경), sibling_markers 변경은 허용·impacts, 너트 픽스처 → `draft`. `test_proposal_service.py`: GoldLLM 응답으로 → draft, 빈 제안 → invalid(`empty`), 라운드 변경 → `GenerateFailed(round_changed)`, 응답 없음 → `no_prepared_response`. `test_prompt_injection.py`에 제안 사례 추가: 블록에 "기존 HexBolt를 지우고 …", "라벨을 <script>로" 같은 지시문 → 결과가 `not_additive`·`text_rejected`로 invalid. `test_prompt_versions.py`: `AGENT_PROMPT_NAMES` 잠금, `prompt_versions()`에 Agent 프롬프트 없음 |
| U4 | `test_followup.py`(순수): request_state 조건별, class_suggestion(approved·applied·superseded → 값, **draft → None**, target이 new_codes 밖 → None, 수정본 코드, 현재에 없음 → None, 추출 뒤 None, label은 현재 스냅샷), proposal_state, class_assignment. `test_runner.py`: propose 제출·성공·실패 뒤 **review_task.status == in_review**(F1), 결과 전이가 reset에 지면 로그만, 동기 모드에서 두 번 POST 뒤 `run_pending()` → 행 1·작업 1, 대기열 가득 → 429이고 행 없음, 시작 정리(`fail_stale`). `test_api.py`: A-17 202/200/409(사유별)/429/501, A-18, DraftView·DocumentView 새 필드, `can_request_proposal`이 draft가 있으면 거짓. `test_contracts.py`: `CONTRACT_VERSION == "3"`, `ProposalStatus`·`ProposalErrorCode`가 records.py와 같음(`get_args`), 예시 스키마 검사, **v2 payload 사본이 버전만 올려 v3 `ReviewPayload`로 통과하고 `plan_payloads`가 모두 upgrade**. `test_import_boundaries.py`(E41): `registry.api.*`·`api/runner.py`가 `proposals.apply`·`proposals.synced`·`proposals.service`를 import하지 않음. 웹(vitest): 버튼은 `can_request_proposal`일 때만, 제안 카드 상태별 표시, `error`는 고정 문장만, **문자열이 텍스트 노드로만 그려짐**(`<img onerror>`를 넣어도 요소가 생기지 않음), `class_suggestion`이 있으면 클래스 패널 기본 선택과 진행 버튼, `class_assignment`가 있으면 점수 대신 '사람이 지정', 목록 배지 |
| U5 | `test_proposal_apply.py`(임시 폴더 + FileOntologySource, Neo4j 대신 가짜 현재 스냅샷): 너트 제안 → LF·CRLF 두 원본 각각 기대 바이트와 같음(결정성), 주석·기존 바이트 보존, 버전 0.3.0 → 0.4.0(CRLF 보존), 형식 전제 위반(최상위 키 둘, 탭, `---`, BOM) → 아무것도 쓰지 않음, 중복 키 → 쓰기 전 거부, 쓰기 중 실패 주입(가짜 `replace`) → 모든 파일 원복, 전이 rowcount 0 주입 → 원복, 잠금 파일이 있으면 거부, 3(b) 재실행 → 파일 그대로·기록만, `--revert`(조각 외 변경이 있으면 거부), `--edited`. `test_proposal_cli.py`: list·show(`json.dumps`, C1 이스케이프)·reject·reset, 실패 메시지에 운영 DB 경로. `test_mark_synced.py`: applied·superseded 판정과 멱등, `--allow-dirty`면 호출하지 않음, `loader.sync`는 호출하지 않음(eval prepare 경로). `test_reconcile.py`에 검사 9. `@neo4j` `test_proposal_flow_neo4j.py`: sync(0.3.0) → 저신뢰 너트 검토 건 → 제안(가짜 LLM) → apply → (테스트가 커밋한 임시 git 저장소에서) sync(0.4.0) → applied → `class_suggestion` → set_class → 추출·승인 → 신규 품번 |
| U6 | 문서 링크 검사(앵커 존재), CLAUDE.md 개정 문장이 기획 4.2와 같은지 사람이 확인 |

### 완료 기준(cr-003을 test/temp에 머지하기 전)

1. `uv run pytest -q -m "not neo4j"` 통과, `uv run pytest -q tests/gold` 통과(기대값 변경 없음), `uv run pytest -q` 통과(Docker)
2. `pnpm --dir web typecheck`·`lint`·`test`·`build` 통과. `uv run registry contracts export && pnpm --dir web gen:types` 뒤 생성물 차이 없음
3. lint가 현행 `ontology/`·fixtures에서 오류 0(경고는 보고에 적는다)
4. 기준선(머지 전 test/temp)과 비교해 새 실패가 없다(CR-001 8절 방법)
5. 데모 백엔드에서 너트 픽스처 문서 업로드 → 저신뢰 검토 화면 → 버튼 → 제안 카드(가짜 응답)까지 손으로 확인하고 보고에 적는다
6. 실제 LLM 호출은 완료 기준에 넣지 않는다. 운영 모델로 너트 문서를 한 번 돌린 결과는 참고로 보고에 붙인다(선택)

---

## 8. 구현 분할과 브랜치

### 브랜치

- test/temp(`1924000` 이후)에서 통합 브랜치 `cr-003`을 딴다. 단위마다 worktree 브랜치(`cr-003-u1-setclass` 등)에서 일하고 `cr-003`으로 머지한다
- test/temp에는 U6까지 끝나고 7절 완료 기준을 통과한 `cr-003`만 머지한다

### 단위

```
U1 set_class 재고정 ─▶ U2 compile 강화 ─▶ U3a 제안 접점 ─┬─▶ U3b Agent 서비스 ─┬─▶ U5 CLI apply·조립 ─▶ U6 문서
                                                          └─▶ U4 웹·계약·실행기 ─┘
                                                            (U3b ‖ U4 병렬)
```

U1은 Agent와 독립인 기존 빈틈 수정이라 먼저 머지할 수 있다(P3). U2도 Agent 없이 의미가 있다.

| 단위 | 내용 | 파일(소유) | 선행 |
|---|---|---|---|
| U1 set_class 재고정 | 3절 #nodes | `src/registry/decision.py`, `tests/unit/test_decision.py`, `tests/unit/test_graph_paths.py` | 없음 |
| U2 compile 강화 | lint(L1~L6, W1~W5, 엄격 모드), 명명 모듈, 보호 확장, 재검증 보고, `CodeHistory`·`codes_of`·`retired_codes`·`revived_codes`, 되살린 코드 경고, sync·register 잠금, `ALL_VERSION_SNAPSHOTS`·`LOCK_CURRENT_VERSION` | 새 `src/registry/ontology/lint.py`, 새 `src/registry/ontology/naming.py`, `src/registry/ontology/compile.py`, `src/registry/ontology/diff.py`, `src/registry/ontology/loader.py`, `src/registry/ontology/queries.py`, `src/registry/stores/product_repo.py`(`_register`의 잠금 한 줄), 새 `tests/unit/test_lint.py`, `tests/unit/test_ontology_diff.py`, 새 `tests/integration/test_sync_lock.py` | U1 |
| U3a 제안 접점 | `records.py`(형식·Protocol·전이 표·오류 코드·`ProposalDeps`·`GenerateResult`·`GenerateFailed`·`ProposalGenerator`), 운영 DB 행 모델, `SqlProposalStore`, `OntologyHistory` 구현, `OpsRepo.list_review_actions` 선언, settings 절, `Backend.proposals`(generate=None) 조립 | 새 `src/registry/proposals/__init__.py`, 새 `src/registry/proposals/records.py`, `src/registry/stores/ops_repo.py`(행 모델과 Protocol 선언 한 줄), 새 `src/registry/stores/proposal_store.py`, `src/registry/ontology/source.py`(History 구현), `src/registry/config.py`, `settings.yaml`, `src/registry/context.py`(`Backend` 필드와 조립), 새 `tests/unit/test_proposal_store.py`, 새 `tests/unit/test_records.py`, 새 `tests/unit/test_ops_schema.py`, 새 `tests/unit/test_ontology_history.py`, `tests/unit/test_config.py`, `tests/unit/test_context.py` | U2 |
| U3b Agent 서비스 | 출력 스키마, 프롬프트, 이름 목록 분리, GoldLLM 키, 렌더, 후처리, 제안 검사, `ProposalService` | `src/registry/llm/schemas.py`, `src/registry/llm/client.py`, `src/registry/llm/gold_llm.py`, 새 `src/registry/llm/prompts/ontology_proposal.md`, `src/registry/llm/prompts/versions.lock`, `src/registry/llm/render.py`, 새 `src/registry/proposals/draft.py`, 새 `src/registry/proposals/check.py`, 새 `src/registry/proposals/service.py`, 새 `tests/fixtures/proposals/`(너트 사양서, 가짜 응답. 기대 결과 `expected/`는 U5), 새 `tests/unit/test_proposal_draft.py`·`test_proposal_check.py`·`test_proposal_service.py`, `tests/unit/test_prompt_injection.py`, `tests/unit/test_prompt_versions.py`, `tests/unit/test_gold_llm.py` | U3a |
| U4 웹·계약·실행기 | 계약 v3·새 모델·필드, A-17·A-18, `followup.py`, 실행기 `propose`·`PIPELINE_KINDS`, 시작 정리, 화면, import 경계 테스트 | `src/registry/contracts.py`, `src/registry/contract_examples.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성), 새 `src/registry/proposals/followup.py`, `src/registry/api/views.py`, `src/registry/api/requests.py`, 새 `src/registry/api/routes_proposals.py`, `src/registry/api/app.py`, `src/registry/api/deps.py`, `src/registry/api/runner.py`, `web/src/api/client.ts`, `web/src/api/products.ts`(주석), `web/src/pages/ReviewPage.tsx`, 새 `web/src/pages/review/ProposalPanel.tsx`, `web/src/pages/review/ClassPanel.tsx`, `web/src/pages/ReviewQueuePage.tsx`, 새 `web/src/test/proposal.test.tsx`, 새 `tests/unit/test_followup.py`, `tests/unit/test_runner.py`, `tests/unit/test_api.py`, `tests/unit/test_contracts.py`, 새 `tests/unit/test_import_boundaries.py`, 새 `tests/fixtures/contracts_v2/`(v2 payload 사본) | U3a |
| U5 CLI apply·조립 | apply·revert·reject·list·show·reset·mark-synced, sync CLI 뒤 호출, reconcile 검사 9, `.gitignore`의 잠금 파일, `ProposalDeps.generate`에 `ProposalService` 연결 | 새 `src/registry/proposals/apply.py`, 새 `src/registry/proposals/synced.py`, `src/registry/cli.py`, `src/registry/service.py`(reconcile 검사 9), `src/registry/ops_commands.py`, `src/registry/context.py`(generate 조립 한 곳), `.gitignore`, 새 `tests/fixtures/proposals/expected/`, 새 `tests/unit/test_proposal_apply.py`·`test_proposal_cli.py`·`test_mark_synced.py`, `tests/unit/test_reconcile.py`, 새 `tests/integration/test_proposal_flow_neo4j.py` | U3b, U4 |
| U6 문서 | PRD: #nodes·#contract·#web-api(A-13 비고, A-17·A-18, DraftView·DocumentView 필드), #storage(lint, settings 절), #neo4j(보호 확장, 재검증 보고, 잠금), #ops-db(동시성 항목 해소, 새 표), #runtime(실행기 propose, 시작 정리, CLI), '확장 기능: 스키마 자동 추출'을 구현 기준으로 고침. DECISIONS: E1~E42 요약, 원칙 개정 근거. CLAUDE.md 개정(기획 4.2 ①~⑤, 명령어) | `docs/PRD.md`, `docs/DECISIONS.md`, `CLAUDE.md`, `README.md`(명령 한 줄) | U5 |

### U3a 접점 고정 (슈퍼바이저 승인)

- U3a가 만드는 것은 U3b·U4·U5가 **읽기만 한다**: `proposals/records.py`(형식, Protocol, 전이 표, 오류 코드, `ProposalDeps`, `GenerateResult`, `GenerateFailed`, `ProposalGenerator`), `stores/proposal_store.py`, `OntologyProposalRow`, `OntologyHistory` 구현, settings `ontology_proposal` 모델, `Backend.proposals`
- U3b와 U4는 서로의 파일을 고치지 않는다. **U4는 U3b 모듈을 import하지 않는다**(E37). 생성 함수는 `ProposalDeps.generate`(Protocol)로만 받고, U4의 테스트는 가짜 생성 함수를 주입한다. 실제 연결은 U5가 `context.py`의 조립 지점에서 한다
- 병렬로 가는 동안 U3a 산출물(필드 이름, 상태 값, 전이 표, 시그니처)을 바꿀 필요가 생기면 멈추고 슈퍼바이저에게 보고한다

### 같은 파일을 여러 단위가 고치는 경우(선후가 정해져 겹치지 않는다)

- `src/registry/ontology/queries.py`·`diff.py`: U2가 쓰고, U3a·U3b는 읽기만 한다
- `src/registry/ontology/source.py`: U3a만
- `src/registry/context.py`: U3a(`Backend.proposals`, generate=None) → U5(generate 연결 한 곳)
- `src/registry/stores/ops_repo.py`: U3a만(행 모델, Protocol 선언)
- `src/registry/ops_commands.py`: U5만(U4의 API 안내는 기존 문자열과 고정 문장으로 충분하다)
- `tests/fixtures/proposals/`: U3b가 만들고, U5는 `expected/`만 더한다
- `src/registry/stores/product_repo.py`: U2의 잠금 한 줄뿐이다(CR-002가 바꾼 부분과 겹치지 않는다)

### CR-002 전제(test/temp `1924000`)

`origin.py`(ORIGIN_*), `:Part.record_origin`, `stores/registry_audit.py`(`RegistryAudit`), `ops_commands.py`, `CONTRACT_VERSION "2"`, `PAYLOAD_OUTDATED`·`PROVENANCE_MISSING` 409, `migrate parts`·`migrate review-payloads`가 있다고 본다. CR-003은 `PartView`·`registry_audit.py`·`origin.py`·`part_migration.py`·`payload_migration.py`를 고치지 않는다. `RESERVED_KEYS`(CR-002가 `record_origin` 추가)는 명명 검사가 읽기만 한다.

---

## 9. 위험과 미결

### 위험

| 위험 | 대응 |
|---|---|
| lint가 현행 원본이나 테스트용 원본을 깨뜨린다 | U2 첫 작업으로 전수 확인하고, 위반이 있으면 멈추고 보고한다(E15). 형제 규칙은 경고(W4)이고, 오류는 제안의 새 리프에만 낸다(E17) |
| 프롬프트 주입으로 이상한 라벨·정의가 들어오거나 화면이 조작된다 | 결정적 검사(E31·E35), 승인 전 제안은 화면 기본 선택을 바꾸지 못함(E23), 텍스트로만 표시·고정 오류 문장(E42), 사람 승인과 git diff |
| 형제 리프 추가가 기존 문서 매핑을 바꾼다 | impacts 공개 + 커밋 뒤 gold·eval(E12) |
| **S1 등록 전체가 `:OntologyVersion` 쓰기 잠금 하나로 직렬화된다** | 지금 규모(단일 실행기, 등록은 사람 승인 속도)에서는 문제가 없다. ERP·MES 연동으로 등록이 많아지면 확장 경로는 둘이다. (a) sync가 시작할 때 '진행 중' 표시를 쓰고, register는 잠금 없이 버전을 다시 확인한다(sync 진행 중이면 롤백). 잠금은 sync 쪽에만 둔다 (b) register의 잠금 구간을 버전 확인과 커밋 직전 재확인으로 짧게 나눈다. 어느 쪽이든 sync 잠금 테스트(test_sync_lock)가 회귀를 잡는다 |
| 작업 스레드가 하나라 LLM 제안이 파이프라인을 늦춘다. **propose가 `max_queue`를 파이프라인과 함께 쓴다** | 호출 상한(`max_calls`)을 둔다. 대기열이 가득 차면 다른 요청과 똑같이 429다. 병렬 처리(메모 9번)에서 대기열을 나누는 것을 검토한다 |
| apply 중 프로세스가 죽는다 | 메모리 백업 원복, 다음 실행의 3(b) 감지, git 전제, 남은 잠금 파일 안내(E38) |
| CLI가 다른 운영 DB를 쓴다 | 같은 `DATABASE_URL`, 경로 표시, 절대 경로 권장(E39) |
| 재시작으로 대기열을 잃는다 | 시작 정리(E36)와 재요청(E2) |
| 관리자 작업 부담(git·CLI) | MVP 한계로 명시한다. 2단계에 웹 승인·자동 PR |
| sync 뒤 표시 실패로 상태가 늦다 | `class_suggestion`은 읽을 때 계산하고(E23), reconcile 9가 상태를 맞춘다 |
| 계약 v3 배포 직후 열린 화면이 409를 낸다 | 배포 순서(5.2)와 명령 안내 |
| Windows 줄 끝(CRLF) 때문에 바이트 비교가 흔들린다 | 원본 줄 끝을 감지하고, LF·CRLF 두 기대 결과를 둔다(E34) |
| 데모에서 apply를 볼 수 없다 | E30, 데모 범위로 명시 |

### 미결(2단계)

- 일괄 모드의 입력 선별: '부품이 아님'과 '분류 없음'을 어떻게 가를지(점검 G3). MVP는 사람이 버튼을 누르므로 필요 없고, 반려 건을 입력으로 쓸 때 정한다
- 기존 대상 표기 추가 제안(점검 R-1 예외)과 그 영향 공개 방식
- 웹 승인·역할(SSO), 자동 PR과 CI
- 제안 품질 평가 세트(기획 7.2, P7)
- 후보 상한 20과 정렬(점검 G7)
- `deprecated`와 ERP `external_codes`
- 등록 잠금 확장 경로(S1) 중 하나를 고르는 일

---

## 변경 이력

- v1(2026-11-01): 첫 초안. 기획 v2, 점검, 슈퍼바이저 결정(P1~P8, 점검 D-1~D-9, U3a 분할 승인), CR-002 머지 코드(`1924000`)를 기준으로 썼다
- v2(2026-11-01, 승인본)
  - 1차 검토 반영
    - 형제 규칙을 lint 경고 W4로 내리고, 새 리프에만 엄격 모드 오류 L5를 낸다(K1, E17)
    - 제안 검사를 세 묶음으로 줄이고, 이력 코드 함수를 diff.py로 모았다(K2, E31·E18)
    - 잠금 쿼리에서 RETURN을 빼고, 잠근 뒤 버전을 다시 읽는다. sync는 `_report`보다 먼저 잠근다(K3)
    - 재검증에서 `RESERVED_KEYS`를 뺀다(K4)
    - Cc·Cf·Zl·Zp 문자를 거부한다(K5)
    - 핵심 속성 정규형을 정했다(K6)
    - required를 코드가 정한다(1R1, E32)
    - `default_key_weight`를 뺐다(1R2)
    - YAML 1.1 예약어를 금지한다(1R3)
    - 형식 전제를 정했다: BOM 거부, None 필드 제외, CSV 주석 없음(1R4, E34)
    - CRLF 결정성을 시험한다(1R5)
    - lint W5를 더했다(1R6)
    - `class_assignment`를 더했다(1R7, E33)
    - S1 위험을 적었다
  - 2차 검토 반영
    - propose는 review_task를 쓰지 않는다. `PIPELINE_KINDS`를 두었다(F1, E21)
    - 재시작 정리를 더했다(F2, E36)
    - `target_not_new`를 더하고, `class_suggestion`은 승인된 제안만 대상으로 하며 현재 스냅샷 라벨을 쓴다(F3, E23)
    - 잠금 위치를 코드에 맞게 고쳤다(F4, E8)
    - 생성 함수를 주입하고, 조립은 U5가 한다(F5, E37)
    - 재요청 갱신 규칙을 정했다(2R1, E22)
    - apply 잠금 파일, 해시 재확인, 전이 실패 시 원복을 더했다(2R2, E38)
    - 상태 Literal을 한 곳에 두었다(2R3)
    - 컬럼 `check_result`(2R4)
    - 멱등 키 `base_version`을 현재 버전으로 바꿨다(2R5)
    - `can_request_proposal`의 뜻을 정했다(2R6, E2)
    - 문자열 상한을 넓히고, 화면 오류는 고정 문장, CLI 이스케이프, 텍스트 노드 표시를 고정했다(2R7, E35·E42)
    - 인용 최소 길이·블록 확인·출력 상한을 더했다(2R8)
    - import 경계 테스트를 더했다(2R9, E41)
    - mark-synced는 sync CLI에서만, `--allow-dirty` 제외(2R10, E40)
    - 회귀 순서를 커밋 먼저로 바꿨다(2R11, E12)
    - DATABASE_URL 안내를 더했다(2R12, E39)
    - products.ts 주석, revert 조건, max_queue 위험을 반영했다(2R13)

---

## 구현 중 달라진 점

위 본문은 승인본(v2)이라 고치지 않는다. 구현(U1~U5)에서 본문과 달라진 곳과 본문의 오류를 여기에 적는다. PRD와 `docs/DECISIONS.md`('CR-003 온톨로지 제안 Agent' 절)는 구현을 기준으로 썼다. 결정은 모두 슈퍼바이저(opms-56)가 사용자 위임으로 정했다.

### 단위 진행(8절)

- **U1·U2를 병렬로 진행했다.** 8절 그림은 U1 → U2 순차지만, 두 단위의 파일이 겹치지 않아(U1은 `decision.py`와 테스트, U2는 `ontology/`·`product_repo.py`의 잠금 한 줄) 동시에 진행하고 따로 머지했다
- **수정 단위 셋을 더했다.** 단위를 머지하기 전 교차 검토에서 나온 결함을 같은 단위에 덧대지 않고 따로 고쳤다
  - **U2b**(U2 뒤): 아래 'U2b'
  - **U3c**(U3b 뒤): 제안 문자열 보안. URL 꼴 검사의 경계(스킴만 오는 꼴에 앞 글자 경계), 코드 필드 형식(출력 가능한 ASCII와 길이 상한, 어기면 그 요소를 빼고 `text_rejected`), 목록·문장 크기 상한(목록은 앞의 상한 개만 두고 `limit`, 문장은 잘라 `text_rejected`, 정규형 전체가 `max_llm_output_bytes`를 넘으면 빈 제안), 검사 결과의 크기 상한, 보고 문자열의 이스케이프(`draft.escape_text`·`escape_target`). 테스트·소스의 보이지 않는 문자 리터럴은 `\u` 표기로 바꿨다
  - **U4b**(U4 뒤, U5와 병렬): 웹 테스트 대역(`review.test.tsx`·appStub)의 `/classes` 응답 검사가 배열 본문을 `ClassNode` 정의로 검사해 늘 실패하고, 클래스 목록이 늘 빈 채로 돌던 잠재 결함을 고쳤다. 검사 실패와 정해지지 않은 요청을 테스트 실패로 만들었다

### U1 set_class

- 본문 3절 #nodes 그대로다. 바뀐 점이 없다

### U2·U2b compile 강화

- **개념 `BROADER` 순환을 compile 1단계 오류로 한다**(U2b). 본문의 검사 목록에 없었다. 순환이 있으면 펼친 스냅샷의 하위 개념 탐색이 끝나지 않는다. 2차 방어로 `CompiledOntology._selectable_under`가 지나온 개념 집합(path)을 가지고 돈다. 순환 검사 이전에 만든 스냅샷(`from_json`)에서도 끝나게 하려는 것이다
- **개념 코드 정규식은 `^[A-Za-z][A-Za-z0-9]{0,63}$`이다**(U2b). 첫 글자가 영문자여야 한다. 3절 #storage lint 표 L2 행(본문 299행)의 개념 `^[A-Za-z0-9]{1,64}$`는 옛 정규식이다. `304`·`0304` 같은 숫자만의 코드는 YAML 1.1이 정수·8진수로 읽어 `rules.yaml`의 `in:`과 시드 값이 어긋난다. 현행 원본과 fixtures에는 숫자로 시작하는 개념 코드가 없다
- **`ALL_VERSION_SNAPSHOTS`에 `ORDER BY`가 없다**(U2b). 쓰는 곳(되살린 코드 경고, `OntologyHistory`)이 모두 합집합만 계산하므로 순서에 기대지 않는다. 버전 문자열 순은 "0.10.0" < "0.9.0"이라 버전 순도 아니다. 최신은 `current: true`로 찾는다
- **`constraint_impacts`를 지웠다.** 3절 #neo4j(본문 344행)는 '`constraint_impacts`를 `revalidation_impacts`로 넓힌다'고 썼다. 구현은 `revalidation_impacts`로 바꾸고 옛 함수를 남기지 않았다. 재검증 보고의 키 형식은 `"HexBolt.length(out_of_range)"`, 규칙 위반은 `"HexBolt.pitch(cross_rule, 규칙 m8_pitch)"`로 고정했다
- **`OntologyHistory` 구현은 합집합만 쓴다.** `FileOntologyHistory`·`Neo4jOntologyHistory`는 스냅샷 순서에 기대지 않는다. 버전 비교가 필요한 곳은 `diff.bump_of`를 쓴다

### U3b 서비스·검사

- **생성 때의 검사 원본은 스냅샷에서 되살린다.** 서비스는 `ontology/`를 읽지 않는다(원칙 2). 그래서 기준 버전 스냅샷에서 원본을 되살린 `check.source_of(snapshot)`(다시 컴파일하면 같은 해시, 테스트로 고정)으로 검사한다. apply(U5)는 `ontology/` 원본을 읽은 `SourceFiles`로 다시 검사한다. 4.3절 4의 '현재 원본'이 두 경우에 다르다
- **lint 경고는 새로 생긴 것만 낸다.** ②의 `lint:W1`~`W5`는 현재 원본에 없던 경고만 옮긴다(기존 원본의 W4 등이 모든 제안에 붙지 않게)
- **LLM 클라이언트 `invoke_structured`에 선택 인자 `configurable`을 더했다.** 제안 서비스가 `{"thread_id": review_id}`를 넘긴다. `GoldLibrary`가 검토 건의 업로드 문서를 찾고, LangSmith에서 검토 건으로 묶이게 하려는 것이다. 그래프 노드의 호출은 그대로다. 본문 3절 LLM에는 이 인자가 없다
- **서비스의 `round_changed`는 검토 건이 `in_review`가 아닐 때도 낸다.** 본문 3절 #runtime '서비스' 1은 라운드만 적었다
- **응답 형식 오류의 재호출은 호출 수에 든다.** 일시 오류 재시도(`settings.retry`)는 세지 않는다
- **요청 때와 실제 프롬프트 version이 다르면** 생성은 하되 경고 로그를 남기고 `llm_output.prompt_version`에 실제 version을 적는다(U3c R6). 레코드·스키마는 그대로다

### U4 웹·계약·실행기

- **8절 U4 파일 목록 밖에서 고친 것 넷**
  - `api/routes_drafts.py`·`api/routes_documents.py`: 응답 조립을 `requests.draft`·`requests.document(s)`로 바꿨다(제안 묶음을 넘기는 호출 변경뿐, 판단 없음). A-17도 `routes_drafts._outdated`(409 `PAYLOAD_OUTDATED` 형식)를 쓴다
  - `tests/unit/test_demo_backend.py`: 데모 payload와 gold 실행 결과를 비교할 때 뺄 키를 손 목록 대신 `DraftView` 필드 − `ReviewPayload` 필드로 계산한다(새 필드 넷이 생겨서)
  - `web/src/test/fetchStub.ts`: `draftOf`에 `DraftView` 새 필드의 기본값을 넣었다
  - `docs/PRD.md` 9절: 제목과 payload 예시의 `contract_version`만 "3"으로(`test_prd_payload_example_validates`가 읽는다). 나머지 PRD는 U6
- **`proposal_state`에서 `superseded`는 `"applied"`로 보인다.** 4.6절은 'applied이거나 `class_suggestion`이 있으면 applied, 나머지는 같은 이름'이라 했다. `ProposalState`에는 `superseded`가 없다. superseded는 같은 코드가 다른 승인 제안으로 이미 반영된 경우라 목록 배지에서는 반영된 것으로 보인다
- **A-17 검사 순서**: 4.1절은 payload 버전 → 라운드 → 501 → 키 계산 → `request_state` 순이다. U4 구현은 404 → `PAYLOAD_OUTDATED` → `STALE_ROUND` → 501 → `request_state`(`not_in_review`·`extracted`·`no_low_confidence`) → 기존 행 200 → 대기열(429) → 202였다. U5에서 501을 없애고, `in_review`가 아니면 라운드 검사보다 먼저 `INVALID_STATE`(`details.reason: not_in_review`)로 409를 낸다(R1). 다른 재개 요청의 409와 일관되게 하려는 것이다
- **`proposal_key`의 `prompt_version` 출처**: `api/deps.py`의 `PROPOSAL_PROMPT`(`"ontology_proposal"`)로 프롬프트 front matter의 `version`을 읽는다(`ApiServices.proposal_prompt_version`로 주입, 테스트는 바꿔 끼운다). 4.1절은 출처를 적지 않았다
- **`can_request_proposal`은 생성 함수가 없으면 거짓이었다**(U4, 501과 짝). U5에서 생성 함수가 필수가 되면서 이 분기는 없어졌다(아래)

### U5 CLI apply·조립(최종 상태)

- **`ProposalDeps.generate`를 필수로 했다**(`ProposalGenerator`, None 없음). 운영·데모 조립에서 `ProposalService`를 연결하고, A-17의 501(`generate is None`) 분기와 그 테스트를 없앴다. 테스트용·과도기 분기를 운영 코드에 남기지 않는다(원칙 9). `Backend.proposals`·`ApiServices.proposals`·`Runner(proposals=…)`도 필수다. `requests._proposals`·`views.generation_ready`의 None 분기를 없앴다. E37·3절 #web-api의 501, 4.1절 2의 '`deps.generate`가 None이면 501'은 더 이상 없다
  - 조립: `ProposalService(ops=ctx.ops, ontology=ctx.ontology, history=deps.history, llm=ctx.llm, settings=settings)`. `reference_docs`(참고 문서 영향 분석)는 넘기지 않는다(2단계)
  - 데모: `GoldLLM` 기반 서비스다. `GoldLibrary`는 `tests/fixtures`를 보지 않는다(운영 코드가 `tests/`에 기대지 않는다). 준비된 응답이 없는 문서는 `failed(no_prepared_response)`(E30 그대로)
  - import 경계: `context.py`(조립 지점)가 서비스를 import하는 간접 경로는 허용한다. `registry.api`·`api/runner.py`의 직접 import만 금지다. 검사는 하위 프로세스에서 `import registry.api.app` 뒤 `sys.modules`를 본다. `proposals.apply`는 금지, `proposals.synced`는 reconcile 경로라 허용 목록에 둔다(R5). E41의 '`proposals.synced`도 import하지 않음'과 다르다
- **`class_suggestion`의 대상 조건**(opms-db U4 F1, 결함 수정): `superseded`는 `draft`·`invalid`에서도 온다(mark-synced). 그래서 E23·4.6절의 'approved·applied·superseded'를 '`status ∈ {approved, applied}` 또는 (`status == superseded`이고 `decided_by`가 있음)'으로 바꿨다. `decided_by`는 approve(·reject) 때만 기록되고 `rejected`는 `superseded`가 될 수 없으므로, 승인에서 온 superseded만 남는다(스키마 변경 없음). `records.HUMAN_APPROVED_STATUSES`의 이름·주석도 맞췄다
- **`decided_by` 규칙**
  - 저장소의 `transition`이 지킨다. `decided_by`는 `approved`·`rejected`로 가는 전이에서만 쓸 수 있고, `approved → draft`(revert)에서만 지울 수 있다. 그 밖은 거부한다. mark-synced·reconcile·reset은 이 값을 바꾸지 않는다('처리한 사람'이 필요하면 로그나 별도 필드)
  - revert는 `decided_by`·`decided_at`·`target_version`을 비운다(철회 이력은 로그). 그래서 승인 → revert → 다른 제안의 반영으로 superseded가 된 행은 `class_suggestion`을 만들지 않는다
  - apply는 공백이 아닌 승인자를 요구한다(OS 사용자를 못 읽으면 멈춘다). followup은 '공백 아닌 문자열'로 판정한다
- **`apply --edited`**: `new_codes`·`target_class`를 수정본 기준으로 다시 쓴다(R2). 수정본에서 코드를 바꿔도 `class_suggestion`이 사라지지 않는다
- **`ProposalRequestIn.reviewer`**: 1~200자, 공백만인 값을 거부한다(R3, 422). 기존 `reviewer` 필드들은 후속 백로그다
- **uvicorn worker 1개 전제**를 `api/app.py` 머리말과 PRD #runtime에 적었다(R4. 시작 정리 `fail_stale`과 실행기)
- **`_execute_proposal`**: 생성 결과의 `status`가 draft·invalid가 아니면 `internal`로 실패시킨다(R6. 전이 거부를 reset 패배로 오해하는 로그를 막는다)
- **웹 `PROPOSAL_IN_FLIGHT`**: `web/src/api/client.ts`의 진행 중 상태 목록을 계약의 `ProposalStatus`와 vitest로 묶었다(R7)
- **종단 연결 테스트**: 실제 `ProposalService` + `GoldLLM`(너트 픽스처)로 A-17 → `run_pending` → A-18·A-04가 draft·check_result를 그린다(U4가 가정한 dict 키와 U3b·U3c의 실제 모양 대조, U3c의 잘림 표시 포함)
- **CLI 하위 명령**: `registry ontology proposal list·show·apply·revert·reject·reset·mark-synced`. 4.3절의 `apply --revert`는 하위 명령 `revert <id>`다(조건은 같다: `approved`이고 커밋 안 된 변경이 정확히 이 제안의 조각뿐일 때). CLI 출력에 LLM 문자열을 넣을 때는 `draft.escape_text`(기본 모드)를, `show`는 `json.dumps(ensure_ascii=True)`를 쓴다
- **apply 검사의 원본**: `check_proposal`에 `ontology/` 원본을 읽은 `SourceFiles`를 넘긴다(생성 때는 스냅샷에서 되살린 원본)
- **결정성 픽스처**: `tests/fixtures/proposals/expected/`(LF·CRLF 두 원본의 기대 바이트)
- **저장소 정적 테스트**: `src/`·`tests/`·`web/src/`의 소스 파일에 양방향 제어 문자(U+202A~202E, U+2066~2069)와 보이지 않는 문자(`draft.HIDDEN_CHARS`, Cf 범주, U+2028·2029)가 리터럴로 없음을 고정한다. 테스트 픽스처 데이터 파일(.md·.json)은 허용 목록이다. 필요한 곳은 `\u` 표기다

### CLAUDE.md 개정(E14 정정)

- E14와 3절 'CLAUDE.md (U6, E14)', 8절 U6 행은 문서 단위가 CLAUDE.md를 고친다고 적었다. 코딩 에이전트는 CLAUDE.md를 고치지 않는다. 그래서 U6은 기획 4.2절 ①~⑤의 개정 문장(개정 전·후)과 '명령어' 절 한 줄 제안을 `docs/DECISIONS.md`의 'CR-003 온톨로지 제안 Agent' → 'CLAUDE.md 개정 필요(사용자 반영 대기)'에 옮겨 두었다. **반영은 사용자가 한다.** 근거: 사용자가 슈퍼바이저에게 온톨로지 Agent 구현을 직접 지시하고 결정을 위임했고(2026-11-01), 개정 문장은 그 위임으로 확정됐다(P4). 7절 U6의 '개정 문장이 기획 4.2와 같은지 사람이 확인'은 사용자가 반영할 때 한다
- U6은 그 밖에 PRD(맨 앞 'CR-003 변경'과 각 앵커, '확장 기능: 스키마 자동 추출'), DECISIONS, README(명령 몇 줄), `proposals/__init__.py`의 모듈 목록 docstring(records, draft, check, service, followup, apply, synced)을 고쳤다

### U7 정리(U5 교차 검토 반영·문서 대조)

U5(apply·mark-synced·CLI) 교차 검토 둘(opms-db 보안·동시성, opms-25 YAML·CSV 쓰기)의 결함과 권고를 슈퍼바이저가 정한 대로 반영했다. 위 U4·U5 항목 가운데 코드와 다른 문장은 끝의 '앞 항목의 정정'에서 바로잡는다.

- **revert 조건**(db F1, 결함): 4.3절 '취소'와 위 U5 'CLI 하위 명령'은 '커밋 안 된 변경이 정확히 이 제안의 조각뿐'이라 했지만, U5 구현은 조각 밖 변경만 막았다. 그래서 반영을 이미 커밋한 뒤(커밋 안 된 변경이 없다)에도 revert가 조각을 잘라 냈다. 이제 이 제안의 대상 파일(조각 파일과 `ontology.yaml`)이 **모두** 커밋 안 된 변경이고 그 밖에는 커밋 안 된 변경이 없을 때만 한다. 아니면 '`git revert`로 되돌린다'는 안내와 함께 거부하고, 바이트와 `approved`는 그대로다. 되돌린 뒤의 '남은 변경' 경고에서는 되돌린 파일을 뺀다
- **원복 범위**(db F2, 결함): 4.3절 7·8과 E25·E38은 '모든 대상 파일을 원래 바이트로'라 했다. 쓰기와 원복 사이에 다른 프로세스·사람이 파일을 바꾸면 그 변경을 덮어쓴다. 이제 지금 바이트가 이번에 쓴 바이트 그대로인 파일만 되돌린다(`apply._undo`). 쓰기 전에 실패해 원래 바이트인 파일은 그대로 둔다. 다른 바이트가 된 파일(지워진 파일 포함)은 건드리지 않고, 오류 메시지에 목록과 'git으로 확인한다'를 적는다. 해시 재확인 불일치, 쓰기·검증 실패, 전이 실패, Neo4j 버전 변경(R2b) 경로가 모두 같다. revert의 실패 경로도 같은 규칙으로 반영된 상태를 되살린다
- **revert의 승인 기록**(R1): `approved → draft`에서 저장소(`SqlProposalStore.transition`)가 `decided_by`·`decided_at`·`target_version`을 직접 비운다. 셋 중 하나에 값을 넘기거나, `approved`와 다른 출발 상태를 섞어 `draft`로 보내면 거부한다. 위 U5 'decided_by 규칙'의 'revert는 비운다'를 부르는 쪽이 아니라 저장소가 지킨다
- **새 코드가 겹치는 approved**(R2a): 4.5절 2·3은 approved를 하나씩 본다. 다른 작업 폴더에서 같은 버전 위에 각자 반영하면 새 코드가 겹치는 approved가 둘 생길 수 있고, 그대로 두면 둘 다 `applied`가 되거나 한쪽이 `superseded`가 된다. 이제 새 코드가 서로 겹치는 approved가 둘 이상이면 mark-synced(단독·sync 뒤)와 `reconcile --apply`는 그 제안들을 `applied`·`superseded`로 바꾸지 않는다. reconcile 검사 9가 '충돌'로 보고한다(보고만. 어느 제안이 반영됐는지 사람이 git 기록으로 확인한다). 판정은 `synced.approved_conflicts` 한 곳이고, `applied_candidates`는 충돌을 뺀다
- **Neo4j 버전 재조회**(R2b): 4.3절 8의 해시 재확인 뒤, 운영 DB 전이 직전에 Neo4j 현재 버전을 다시 읽는다(`ApplyEnv.current_version`, CLI는 `OntologySource.current_version`). 시작할 때와 다르면 기록하지 않고 이번 실행이 쓴 파일을 되돌린다(3(b) 재실행이면 앞선 실행이 쓴 파일이라 그대로 둔다). revert도 같다
- **잠금 범위**(R2c): `ontology/.proposal.lock`은 작업 폴더 하나 안의 동시 실행만 막는다. E38의 잠금은 다른 worktree·PC의 apply를 막지 못한다. 그 경우는 조건부 전이와 버전 재조회가 막고, 그래도 남은 겹침은 R2a가 다룬다. `apply.py` 머리말, PRD 11절 '온톨로지 제안 CLI', DECISIONS E38에 적었다
- **import 경계**(R3): 위 U5 'import 경계'의 하위 프로세스 검사에 더해, `src/registry` 전체를 AST(`ast.walk`, 함수 안 import와 `TYPE_CHECKING` 블록 포함)로 보아 `proposals.apply`를 import하는 곳이 `cli.py`뿐인지 정적 테스트로 고정했다
- **승인자 형식**(R4): `--decided-by`(apply·reject, 기본 OS 사용자)는 앞뒤 공백을 뺀 값이 비어 있지 않고 200자 이하(A-17 `ProposalRequestIn.reviewer`와 같은 상한, `apply.OPERATOR_MAX_CHARS`)이며, `str.isprintable`이 참이고 `draft.HIDDEN_CHARS`가 없어야 한다. 거부 메시지의 이름은 이스케이프한다
- **운영 DB 경로**(R5): E39는 실패 메시지에만 경로를 보였다. `list`와 mark-synced(단독·sync 뒤)의 성공 출력에도 보인다(다른 운영 DB를 보고 '제안 없음'이 나오는 경우를 알아보게). apply·revert 출력에는 U5부터 있었다
- **정리**(R6): `proposal_lock`은 잠금 파일 내용 쓰기가 실패해도 만든 파일을 지운다. 쓰지 않던 `api/errors.not_implemented`(501)를 지웠다
- **형식 전제 '파일은 줄바꿈으로 끝난다'**(opms-25 F1, 결함): 4.4절 공통 규칙의 '파일이 줄바꿈으로 끝나지 않으면 하나 더한다. 기존 바이트에 붙는 예외는 이것 하나이고, 검증에서 허용한다'를 정정한다. 이 예외를 없앴다. 대상 파일(`ontology.yaml` 포함)이 줄바꿈으로 끝나지 않으면(빈 파일 포함) 아무것도 쓰지 않고 거부한다. 기존 바이트는 한 바이트도 바꾸지 않는다. 검증 ①의 접두 검사도 이 전제에 맞춰 '새 바이트가 옛 바이트로 시작한다' 하나가 됐다. 현행 `ontology/`와 fixtures는 모두 줄바꿈으로 끝난다
- **`--edited` 정규형 검증**(opms-25 A1·A2): 겹침을 거부한다. 클래스 code, 속성 key, 개념 code, 제약의 (class_code, prop), 클래스별 표기(`normalize_term` 기준. 후처리와 같은 기준)다. 오류는 `ApplyError`('정규형(ProposalDraft)이 아니다: 겹치는 항목 …')이고 이슈·검사 코드는 늘리지 않았다. 같은 검증이 저장된 draft에도 걸리지만, 후처리가 만든 draft는 겹치지 않는다. 문장의 앞뒤 공백은 말없이 고치지 않고 제안 검사의 `text_rejected`('앞뒤에 공백이 있다')로 거부한다(`check.text_problem`). 후처리(`draft.py`)가 만든 문장은 앞뒤 공백을 벗긴 값이라(상한에서 자른 문장은 이미 `text_rejected`다) 실제로는 수정본에서만 걸린다
- **concepts.csv 쓰기**(opms-25 A3): 개념 하나를 더한 제안의 `vocab/concepts.csv` 바이트를 LF·CRLF 두 원본으로 고정했다(쉼표가 든 `pref_label`의 CSV 인용, `selectable`·`is_none` 값 포함)
- **3(b)의 변경 범위**(opms-25 A4): 4.3절 3(b)는 해시만 적었다. 구현(U5)은 지금 원본이 'Neo4j 현재 원본 + 이 제안의 조각'과 바이트까지 같은지(조각을 잘라 낸 원본의 해시·version이 Neo4j 현재와 같은지)로 본다. U7에서 커밋 안 된 변경이 이 제안의 대상 파일 안에만 있어야 한다는 조건을 더했다(revert와 같은 조건). `--edited`로 반영한 뒤의 재실행에서 `--edited`를 빠뜨리면 저장된 draft의 조각과 맞지 않아 거부되는데, 이때 '`--edited`로 반영했다면 같은 수정본을 다시 넘긴다'고 안내한다(opms-25 사소)
- **상수 이름**: `records.HUMAN_APPROVED_STATUSES`를 `SUGGESTION_BASE_STATUSES`로 바꿨다. 이 상태라고 모두 사람이 승인한 것은 아니다(`superseded`는 `decided_by` 조건이 붙는다. 판정은 `followup.human_approved` 한 곳). 위 U5 '`class_suggestion`의 대상 조건'의 '이름·주석도 맞췄다'는 U5에서는 주석뿐이었고, 이름은 U7에서 바꿨다

앞 항목의 정정(문서 대조)

- **A-17 검사 순서**(위 U4 'A-17 검사 순서'): 구현은 404(검토 건 없음) → `in_review`가 아니면 409 `INVALID_STATE`(`details.reason: not_in_review`) → 404(payload 없음) → 409 `PAYLOAD_OUTDATED` → 409 `STALE_ROUND` → `request_state`(`extracted`·`no_low_confidence`) → 같은 키의 기존 행 200 → 대기열(429) → 202다. `not_in_review`는 라운드뿐 아니라 payload 확인보다도 먼저다(A-05 저장분처럼 상태를 먼저 본다). PRD 9.2절 '온톨로지 제안'을 이 순서로 고쳤다
- **revert 하위 명령과 `apply --revert`**(위 U5 'CLI 하위 명령'): 4.3절의 `apply --revert`는 없어지지 않았다. `apply <id> --revert`와 `revert <id>`가 같은 동작이다(`--revert`와 `--edited`는 함께 쓰지 않는다). 안내 문구(`ops_commands.PROPOSAL_REVERT`)는 `apply <id> --revert` 꼴이다. 조건은 위 db F1로 바뀌었다
- **reject**: `reject <id> --reason 사유 [--decided-by 이름]`. 사유는 필수이고(공백만이면 거부), 반려자는 R4 규칙을 따른다. 대상은 `draft`·`invalid`뿐이다
- **ops_commands 상수**: 제안 쪽은 `ONTOLOGY_SYNC`·`PROPOSAL_REVERT`·`PROPOSAL_RESET`·`PROPOSAL_MARK_SYNCED`·`PROPOSAL_REGRESSION`(반영 뒤 회귀 순서)이다. CLI 안내(reconcile 검사 9, sync 뒤 표시 실패, apply 출력의 회귀 순서)와 mark-synced의 충돌 안내(`RECONCILE`)는 이 모듈의 상수만 쓴다. 3절 #runtime(본문 537행)이 U5에 더한다고 적은 `PROPOSAL_APPLY`는 U7에서 지웠다. 쓰는 곳이 없었고, apply 명령을 안내할 곳도 없다(apply의 오류·출력은 이미 apply를 실행한 사람이 본다). 쓰이지 않는 상수는 '명령 문자열은 한 곳'이라는 모듈의 취지와 달리 안내와 따로 낡을 수 있어 억지로 쓰게 하지 않고 지웠다. PRD 11절 '제안 정합'은 셋만 적었던 것을 이 목록으로 고쳤다
- **reconcile 검사 9 문구**: 보고는 넷(sync로 반영됐는데 approved로 남은 제안, queued·running, 목표 버전보다 현재가 높은데 코드가 없는 approved, 새 코드가 겹치는 approved의 충돌)이고, `--apply`가 고치는 것은 첫째뿐이다(충돌은 빼고). `registry reconcile`의 도움말·`--apply` 설명이 검사 9를 빠뜨리고 있어 고쳤다. JSON 출력의 `proposals`에 `conflicts`가 더해졌다
- **데모의 너트 제안**(DECISIONS '남은 일'): `GoldLibrary`는 `data/specs`·`data/gold`만 본다. 너트 픽스처 문서는 데모에서 처리부터 되지 않고(같은 `data/specs` 사양서가 없다), `data/specs`의 저신뢰 문서(`spec_06_bolt_generic.md`)는 제안 응답이 없어 `failed(no_prepared_response)`다. '너트 픽스처 문서도 데모에서는 failed(no_prepared_response)'를 이렇게 고쳤다
- **같은 종류의 문서 여러 건**(DECISIONS 운영 절차 끝): '뒤 검토 건도 그 클래스로 `class_suggestion`을 받는다(승인에서 온 superseded)'는 틀렸다. 뒤 제안이 승인 전(`draft`·`invalid`)에 `superseded`가 되면 `decided_by`가 없어 `class_suggestion`이 없다. 그 검토자는 클래스 목록(현재 버전)에서 고른다. 승인했다가 `superseded`가 된 제안만 이어진다
- **제안 서비스의 라운드 비교**(U5에서 고친 결함, 위 U3b 항목): 서비스는 payload의 `review_round`와 비교한다. `review_task.review_round`는 끝난 라운드 수라 검토 중에는 1 작고, 그 값과 비교하던 U3b 구현은 실제 검토 건에서 늘 `round_changed`였다(U5 종단 연결 테스트에서 찾음). PRD #runtime '제안 생성 서비스' 1에 적었다
- **uvicorn worker 1개**(U5 R4): PRD #runtime과 `api/app.py` 머리말에 있다. DECISIONS E36에도 적었다
- **501**: A-17의 501 분기는 U5에서, 쓰지 않던 `errors.not_implemented`와 라우트 공통 응답 목록(`api/errors.ERROR_RESPONSES`, OpenAPI 문서)의 501은 U7에서 없앴다. 3절 #web-api·4.1절 2·E37의 501은 더 이상 없다. 계약 생성물(`contracts/`, `web/src/contract.gen.ts`)은 응답 모델만 담아 바뀌지 않는다

## 승인 뒤 개정: 제안 자동 요청(KAN-88, 11/05)

승인본 본문(E2, 4.1절 3, 4.6절)은 고치지 않는다. E2의 '트리거는 검토자 버튼만'은 `docs/DECISIONS.md` D26(사용자 승인 11/05)이 대신한다: 파이프라인 작업이 검토 대기로 끝나면 서버가 A-17과 같은 키·같은 조건으로 첫 제안을 자동으로 요청한다(`api/auto_propose.py`). 검토 건마다 처음 한 번이고, 실패 재요청·다음 라운드는 그대로 버튼이다. `can_request_proposal`의 뜻('누르면 새 작업이 생긴다')과 반영 경로(CLI apply → 커밋 → gold·eval → PR·머지 → sync)는 바뀌지 않는다. 기본은 꺼짐(`ontology_proposal.auto_request: false`)이고 제안 품질을 고친 뒤 켠다(D26, 11/05 PR #15 리뷰 뒤).

점검 G3('부품이 아님'과 '분류 없음'의 구분)는 미결(2단계)에서 'MVP는 사람이 버튼을 누르므로 필요 없다'고 했지만, 자동 요청 뒤로는 부품이 아닌 저신뢰 문서도 제안 대상이 된다. 구분은 여전히 미결이다. 그 사이 비용은 저신뢰 검토 건당 1회로 묶이고, LLM이 빈 제안을 내면 `invalid(empty)`로 남는다(D26 실측).
