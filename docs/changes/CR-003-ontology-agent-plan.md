# CR-003 기획: 클래스가 없는 부품을 위한 온톨로지 제안 Agent

- 상태: **기획 v2(2026-11-01).** 슈퍼바이저 opms-56이 v1 방향을 승인했고(A안, 버튼 트리거, 도구 없는 구조화 출력 1회, 추가만 허용, SHACL 대신 compile 확장, 자동 반영 없음), P1~P8과 점검 결정을 반영했다. 설계서는 [CR-003-ontology-agent.md](CR-003-ontology-agent.md)
- 작성: 2026-11-01, 세션 opms-02(슈퍼바이저 지시). 2절은 세션 opms-25의 [CR-003-ontology-audit.md](CR-003-ontology-audit.md)(이하 '점검') 요약
- 기준: CLAUDE.md, docs/PRD.md(#graph #nodes #storage #neo4j #runtime), docs/DECISIONS.md(D2, 가정 3절 '온톨로지·규칙')
- 구현 시점: CR-002(:Part 출처 정리)가 test/temp에 머지된 뒤. 이 기획은 코드·ontology/·다른 문서를 바꾸지 않는다

---

## 1. 문제와 목표

### 1.1 지금 클래스가 없는 부품이 들어오면 (코드 확인)

예: 온톨로지에 볼트(HexBolt, HexFlangeBolt)만 있는데 육각너트 사양서(`data/samples/sample_23_hex_nut.md`)가 들어온 경우.

| 단계 | 동작 | 근거 |
|---|---|---|
| map_class 후보 | 리프 클래스 전부를 후보로 둔다(상한 `mapping.max_candidates` 20). 표기가 원문에 있는 것만 앞으로 올린다. 너트 문서에는 맞는 표기가 없다 | `nodes/map_class.py` `rank_candidates` |
| LLM 선택 | 후보 밖 코드는 null로 바뀐다. 결과는 ① `class_code=null`, 점수 0 ② 가장 가까운 볼트 클래스(0.4 + 구분 속성 없음 통과 0.2 = 0.6) 중 하나다. 둘 다 기준 0.70보다 낮다 | `postprocess`, `score()`, `settings.yaml` mapping |
| 이슈 | `low_confidence`(warning, state) 하나. "온톨로지에 없음"을 뜻하는 코드는 없다 | `issues.py` |
| 분기 | extract를 건너뛰고 `stage_review`로 간다 | `routing.route_after_mapping` |
| 검토 화면 | 허용 조치는 `set_class`·`reject`뿐. 클래스 패널은 A-15(`/classes`, **현재 버전**)의 리프를 보인다 | `lifecycle.allowed_actions`, `ClassPanel.tsx:20` |
| 반려 사유 | `KEY_PROPERTY_GAP`, `LOW_QUALITY`, `NOT_PART`, `DUPLICATE_DOC`, `OTHER`. '맞는 분류 없음'은 없다 | `contracts.py:28` |
| 결과 | 너트를 등록할 방법이 없어 사실상 반려만 남는다(사용자 메모 "무조건 반려") | |

### 1.2 지금 사람이 온톨로지를 고치는 경로

1. `ontology/`의 YAML·CSV를 손으로 고치고 `ontology.yaml`의 version을 올린다(추가는 minor)
2. `registry ontology diff`: 컴파일 검사 → 현재 Neo4j 버전과 비교 → 필요한 올림 수준, 제품 보호 위반, 기존 품목 영향
3. git 커밋. 작업 트리가 더러우면 sync가 거부한다
4. `registry ontology sync`: 새 `(:OntologyVersion {current: true, snapshot, git_commit, applied_by})`
5. 대기 중인 검토 건은 고정한 `ontology_version`을 계속 쓰고, **승인할 때만** 다시 고정(repin)한다

### 1.3 막힘: 새 클래스를 sync해도 대기 중인 그 검토 건은 쓸 수 없다 (점검 G1·G2)

- `set_class`는 검토 건에 고정된 버전의 스냅샷으로 검증한다(`decision._contract_error`). 화면의 목록은 현재 버전이라, sync 뒤 화면에 보이는 새 클래스를 골라도 `invalid_decision(unknown_class)`가 된다
- repin은 approve에서만 일어나는데, 추출 전 검토 건은 approve를 할 수 없다. 반려하고 다시 올리는 것만 가능하다
- Agent와 상관없이 **지금도 있는 빈틈**이다. 슈퍼바이저 결정(P3)에 따라 **독립 단위로 먼저** 고친다(8절 D-5)

### 1.4 목표

- 클래스가 없는 부품이 들어오면 담당자가 그 자리에서 **온톨로지 변경 제안**(클래스·상위 관계·속성·제약·핵심 속성·표기)을 근거 인용과 함께 받는다
- 제안은 자동으로 반영하지 않는다. 온톨로지 관리자가 검토·수정·승인한 뒤에만 지금의 경로(YAML·CSV → compile → diff → 커밋 → sync)로 새 버전이 된다
- **관계 연결까지 끝낸다(P2)**: 새 버전이 나오면 서버가 그 제안을 기다리던 검토 건마다 '반영된 제안의 클래스로 진행(set_class)'을 기본값으로 내려준다. 클릭은 사람이 하고, 화면은 판단하지 않는다
- 사람이 손으로 고친 YAML도 같은 기준을 통과해야 한다(compile 강화). 문서 텍스트로 온톨로지를 오염시킬 수 없다(원칙 16)

**비목표**: 온톨로지 원본을 DB로 옮기기, 웹 규칙 편집기, 기존 클래스·속성의 수정·삭제·마이그레이션, 속성 간 규칙과 단위의 자동 제안, 등록된 품목의 재분류, 웹 승인(2단계).

---

## 2. 현행 아키텍처·클래스 점검 (요약)

전문은 [CR-003-ontology-audit.md](CR-003-ontology-audit.md)에 있다(opms-25, 근거는 `파일:줄`, 일부는 `ontology/` 복사본 시뮬레이션). 이 기획이 기대는 결론만 옮긴다.

### 2.1 구조

- 원본 8개 파일(`ontology.yaml`, `classes.yaml`, `properties.yaml`, `constraints.yaml`, `rules.yaml`, `units.csv`, `vocab/concepts.csv`, `vocab/terms.csv`). 원본을 읽는 곳은 `ontology/spec.py` 하나다. `ontology/`와 `tests/fixtures/ontology/`는 지금 내용이 같다
- 클래스: MechanicalPart → Fastener → Bolt(family_root, key: threadSize*·length·material·surfaceTreatment) → {HexBolt, HexFlangeBolt(구분 flangeDiameter)}. 속성 8, 개념 7(체계 2), 표기 22, 규칙 1(`m8_pitch`). version 0.3.0. 두 리프는 시드 품목이 있어 제품 보호 대상이다
- 명명은 지금 위반이 없다(클래스 PascalCase, 속성 camelCase, 개념 영숫자, 체계·규칙 id는 snake_case)

### 2.2 compile·sync가 잡는 것과 못 잡는 것

| 잡는다 | 못 잡는다(점검 G4·G5·G8) |
|---|---|
| 참조 무결성, 순환, 예약 키, 자료형과 제약·tolerance·blocking의 정합, 정규식, is_none 중복, 개념 표기 충돌(경고), 핵심·구분 속성의 제약 누락 | **family_root 없는 리프**(dedupe가 꺼지고 잠금 키가 `"family:None"`), **명명 위반**, **클래스 간 표기·라벨 충돌**, 형제 리프의 구분 속성 누락, 빈 정의, 미사용 속성·체계 |
| 올림 수준, 제품 보호(삭제·비리프화·family_root·blocking·자료형·단위·체계) | 사용 중인 개념의 **selectable true→false**, 기존 클래스의 **새 필수 제약**·pattern·허용 개념·규칙 위반(영향 보고는 required·min·max만 센다) |

### 2.3 Agent에게 안전한 변경 (점검 2.5절)

허용: 새 비리프 아래 새 계열·리프(계열 루트에 key_properties 필수), 기존 비리프 아래 형제 리프(구분 속성 필수, 형제의 sibling_markers가 바뀜을 공개), 새 속성·개념·체계, 새 대상의 표기. 금지: 기존 대상의 모든 필드 변경(제약·가중치·selectable 포함), 품목이 있는 리프 아래 하위 클래스, blocking·family_root 변경, 삭제·이름 변경.

### 2.4 그 밖의 사실

- G3: "부품이 아님"(spec_07)과 "온톨로지에 없는 부품"(sample_23)이 State에서 구별되지 않는다. 둘 다 `class_code=null`, 점수 0, `low_confidence`다
- G7: 리프가 20개를 넘으면 직접 표기가 없는 정답 클래스가 알파벳 순서로 후보에서 빠질 수 있다(이 CR 범위 밖, 기록만)
- LLM 장치(front matter, `versions.lock`, `json_schema` strict, `blocks_json`, `in_block`, `GoldLLM`, `CallBudget`)는 재사용할 수 있다. 단 `PROMPT_NAMES`는 모든 review_task에 기록되므로 Agent 프롬프트는 **다른 목록**에 둔다
- SHACL: 규칙이 두 곳이 되고, 올림 수준·제품 보호·필드 단위 상속을 표현하기 어려우며, 의존성이 는다. 쓰지 않는다

### 2.5 슈퍼바이저 결정(점검 7절 → 이 CR)

| 점검 | 결정 |
|---|---|
| D-1 set_class repin | 채택. **독립 단위로 먼저**(P3) |
| D-2 반려 사유 `NO_CLASS` | **더하지 않는다**(D-10 유지). '부품이 아님'은 사람이 기존 사유로 반려한다. 제안 기록에 요청한 검토자를 남기고, 2단계 일괄 모드에서 반려 건을 입력으로 쓸 때 이 구분이 필요하다는 점을 미결로 둔다 |
| D-3 compile lint + 기존 품목 재검증 | **CR-003에 'compile 강화' 단위로 넣는다.** 지금 `ontology/`와 fixtures가 그대로 통과해야 한다(아니면 위반 목록을 보고하고 멈춤). sync 보호 확장(selectable 변경)과 새 필수 제약은 기존 품목 재검증 보고와 함께 둔다. 제안 검사는 lint 위에 '추가만'을 더하는 얇은 층이다 |
| R-1~R-7 | 제안 검사와 compile lint의 기준으로 채택 |
| D-4 CLAUDE.md | 개정을 슈퍼바이저 결정으로 문서 단위에서 반영한다(P4). 최종 보고에 문장을 그대로 싣는다 |
| D-5 실행 형태 | 이 기획의 A안(웹 버튼으로 제안 생성 + CLI 반영)으로 정한다. Neo4j 온톨로지에는 쓰지 않는다 |
| D-6 settings | 새 절 `ontology_proposal` |
| D-7 후보 상한 | 범위 밖, 기록만 |
| D-8 sample_23 gold 승격 | MVP는 `data/gold`를 건드리지 않고 테스트 픽스처로 쓴다. 승격은 2단계 |
| D-9 도메인 공백(strengthGrade 등) | CR-003과 분리 |

---

## 3. 사용자 흐름

### 3.1 역할

| 역할 | 하는 일 | 식별 |
|---|---|---|
| 검토 담당자 | 검토 화면에서 제안을 요청하고 결과를 보고, 반영되면 그 클래스로 진행한다 | 이름 입력(요청자로 기록) |
| 온톨로지 관리자 | 제안을 검토·수정·승인·반려하고 반영(커밋·sync)한다 | MVP는 CLI. OS 사용자와 git 커밋 작성자(sync의 `applied_by`와 같은 수준) |

### 3.2 흐름 (MVP)

```
[검토 화면: 추출 전, low_confidence, in_review]
  서버 값 can_request_proposal=true 일 때만 버튼이 켜진다
  담당자 "새 분류 제안 받기" ─▶ A-17 POST /drafts/{review_id}/ontology-proposals (202, proposal_id)
                                  └─ 실행기 작업 propose (그래프 밖, 체크포인터 안 읽음)
  ◀── A-04 DraftView.ontology_proposal: 상태, 상위 클래스, 새 클래스·속성·제약·핵심 속성, 근거 인용, 검사 결과·영향
  검토 건은 in_review 그대로. 목록에는 '제안 대기' 표시(서버 값)

[온톨로지 관리자, CLI]
  registry ontology proposal list | show <id>
  registry ontology proposal apply <id> [--edited file.json]  ← YAML·CSV를 결정적으로 덧붙이고 minor 올림, 검증 실패 시 원복
  registry ontology diff → uv run pytest -q tests/gold → eval smoke → git commit / PR / 머지(사람)
  registry ontology sync  → 새 OntologyVersion. 반영된 제안 applied, 같은 코드의 다른 제안 superseded
  또는 registry ontology proposal reject <id> --reason ...

[검토 화면, 반영 뒤]
  서버 값 DraftView.class_suggestion = {class_code: HexNut, ontology_version: 0.4.0, proposal_id}
  화면은 클래스 패널의 기본 선택을 이 값으로 두고 "제안 반영됨: 육각너트(0.4.0)로 진행"을 보인다
  담당자 클릭 ─▶ 기존 A-13 set_class ─▶ 현재 버전으로 다시 고정(D-5) ─▶ extract → … → 승인 → 신규 품번
  같은 클래스 코드를 제안했던 다른 대기 건(superseded 포함)에도 같은 class_suggestion이 내려간다
  class_suggestion은 사람이 승인한 제안(approved·applied·superseded)에서만 나온다. 승인 전 draft는 화면의 기본 선택을 바꾸지 못한다(설계서 E23)
```

### 3.3 실행기와 멱등 (P8)

- **작업 종류**: 실행기(`api/runner.py`)에 `propose`를 더한다. 지금 `_execute`는 실패하면 review_task를 `failed`로 바꾸고 노드 단계(`current_stage`)를 기록한다. 제안 작업은 파이프라인이 아니므로 **별도 처리 경로**를 쓴다. 실패하면 제안 행만 `failed`(+ 오류)가 되고, review_task와 api_action은 건드리지 않는다. 결과 판정은 제안 행으로 한다(A-18 GET). 재개 결과 판정(A-16 `/actions`)과 섞지 않는다
- **대기열**: 같은 대기열과 상한(`settings.api.max_queue`)을 쓴다. 가득 차면 다른 요청처럼 429 `QUEUE_FULL`이고, 제안 행을 만들지 않는다(슬롯을 먼저 잡고 행을 만든다)
- **작업 스레드**: 하나뿐이라 제안의 LLM 호출 동안 뒤의 파이프라인 작업이 기다린다. 파이프라인 작업도 LLM을 부르므로 같은 성격이다. 병렬 처리(메모 9번)에서 함께 푼다
- **입력**: 블록은 운영 DB `review_payload`(현재 라운드)에서 읽는다. 그래프·체크포인터를 열지 않는다
- **멱등 키**: `proposal_key = review_id | review_round | 요청 시점의 현재 ontology_version | 프롬프트 version`. 운영 DB 고유 제약이다(설계서 E22)
  - 같은 키로 다시 누르면: 행이 `queued`·`running`·`draft`·`invalid`면 새 작업 없이 그 행을 돌려준다(200). `failed`면 `queued`로 되돌려 다시 넣는다
  - 동기 모드 테스트: `run_pending()` 전에 두 번 POST → 행 1개, 작업 1개
  - 라운드나 기준 버전이 바뀌면 새 키라 새 제안을 만들 수 있다. 같은 검토 건의 앞 제안은 이력으로 남는다
- **버튼 조건(서버 값 `can_request_proposal`)**: 검토 건이 `in_review`, 현재 payload가 추출 전(허용 조치가 `set_class`·`reject`), map_class 단계에 `low_confidence`가 있음, 같은 키의 행이 없거나 `failed`임. 즉 '누르면 새 작업이 생긴다'일 때만 참이다(설계서 E2). 판단은 순수 함수 한 곳(`proposals/followup.py`)이 한다
- **요청은 review_task를 바꾸지 않는다**: 실행기 `submit()`의 `processing` 쓰기는 파이프라인 작업에만 한다. 재시작하면 남은 `queued`·`running`은 `failed(server_restarted)`가 된다(설계서 E21·E36)

### 3.4 제안에 담을 수 있는 것 / 없는 것 (R-1~R-7)

| 담을 수 있음(추가만, minor) | 담을 수 없음 |
|---|---|
| 새 클래스(들). 상위는 **기존 비리프** 또는 같은 제안의 새 클래스(R-3) | 기존 클래스의 수정·삭제·부모 변경, **기존 리프 아래 하위 클래스** |
| 새 클래스의 라벨(ko 필수, en 선택), 정의, 표기 | 기존 대상(클래스·속성·개념)의 표기·라벨 추가·변경(MVP. 점검 R-1은 표기 추가를 허용하지만, 다른 검토 건의 매핑·개념 해소가 바뀌므로 2단계로 미룬다) |
| 새 계열 루트의 핵심 속성: blocking(string·concept) 1개 이상, 핵심 2개 이상, blocking은 루트에서 required(R-4) | 기존 계열의 family_root·blocking·weight·tolerance 변경 |
| 기존 속성 재사용(새 클래스의 constraints), 새 속성(string·decimal·concept). decimal은 `units.csv`의 기준 단위만(R-6) | 기존 속성의 자료형·단위·체계·패턴 변경, 새 단위·`units.csv` 변경(MVP) |
| 새 클래스의 제약(required, min·max) | 기존 클래스의 제약 추가·변경 |
| 형제가 있는 새 리프의 구분 속성 1개 이상 + required(R-5) | |
| 기존 체계에 새 개념, 새 체계와 그 개념 | 기존 개념의 체계·selectable·broader·is_none 변경 |
| | `rules.yaml`, `severity_defaults`, settings.yaml |
| 이름: 클래스 `^[A-Z][A-Za-z0-9]{1,63}$`, 속성 `^[a-z][A-Za-z0-9]{1,63}$`, 개념 `^[A-Za-z0-9]{1,64}$`, 체계 `^[a-z][a-z0-9_]{1,63}$`. 예약 키 금지, 대소문자만 다른 이름 금지, **한 번이라도 반영됐던 코드의 재사용 금지**(R-2, P6) | |

모든 새 요소는 근거 인용(block_id + quote)이 있어야 하고, 코드가 `in_block`으로 대조한다(R-7). 근거가 없는 요소는 제안에서 뺀다.

### 3.5 수정·반려·중복 제안

- 수정: 관리자가 `proposal show --json`으로 받은 정규형 제안을 고쳐 `apply --edited`에 넘긴다. 같은 검사를 다시 거친다. 원본과 수정본을 둘 다 저장한다. 최종 검토 대상은 git diff다
- 반려: 사유를 남긴다. 검토 화면 카드가 '반려됨(사유)'로 바뀌고 `class_suggestion`은 없다. 담당자는 기존 클래스로 `set_class`하거나 반려한다
- 같은 코드를 제안한 다른 제안: 하나가 반영되면 sync 뒤 나머지는 `superseded(by)`가 되고, 그 검토 건들에도 `class_suggestion`이 간다

---

## 4. CLAUDE.md 원칙과의 충돌과 해법

### 4.1 원칙별 해법

| 원칙 | 충돌 | 해법 |
|---|---|---|
| 2. 노드는 스냅샷만, YAML은 compile·sync·검사만, Neo4j 온톨로지 직접 수정 금지 | Agent가 온톨로지를 읽고 바꿔야 한다 | Agent는 그래프 노드가 아니다. 문맥은 현재 버전 `CompiledOntology` 요약이다. YAML·CSV를 쓰는 것은 LLM이 아니라 결정적 명령 `proposal apply`이고, 반영은 커밋 → sync뿐이다 |
| 3. LLM은 map_class·extract에서만, Pydantic + with_structured_output, confidence로 분기 금지 | 세 번째 호출처 | 그래프 밖 1회 호출, 도구 없음, `json_schema` strict. 판정은 코드. **문장 개정**(4.2 ①) |
| 1. 이름 분기·매직 넘버 금지 | 상한·명명 규칙 | 상한은 settings `ontology_proposal`. 명명 정규식은 `ontology/naming.py` 한 곳에 두고 compile lint와 제안 검사가 같이 쓴다 |
| 멈추고 물어볼 것: ontology/ 변경 | 실행 중인 시스템이 변경을 만든다 | 런타임 Agent는 제안만 저장한다. ontology/를 고치는 것은 관리자가 실행하는 `apply`이고, 승인은 관리자의 실행과 PR 머지다. **문장 보완**(4.2 ③) |
| 16. 문서는 데이터 | 프롬프트 주입으로 온톨로지 오염 | 4.3절 |
| 4. Evidence, 모르면 null | 제안 근거 | 요소마다 인용 필수, `in_block` 대조, 없으면 뺀다 |
| 9. Protocol 주입 | Agent 서비스 의존 | `OntologySource`, 새 `OntologyHistory`, 새 `ProposalStore`, `OpsRepo`(payload 읽기), LLM. neo4j·SQLAlchemy를 import하지 않는다 |
| API 스레드에서 체크포인터 금지 | 블록은 State에 있다 | 실행기 작업이 운영 DB `review_payload`에서 읽는다 |
| 프롬프트 version | 새 프롬프트 | `ontology_proposal.md` + `versions.lock`. 검토 건 기록용 `PROMPT_NAMES`와 분리한 목록 |

### 4.2 CLAUDE.md 개정 문장 (슈퍼바이저 결정 P4, 문서 단위에서 반영)

① 원칙 3. 현행 "LLM은 map_class와 extract에서만 부른다." → **"파이프라인 그래프에서 LLM은 map_class와 extract에서만 부른다. 그래프 밖에서는 온톨로지 제안 서비스(CR-003)만 부르고, 그 출력은 사람이 승인하기 전에는 어디에도 반영하지 않는 제안 데이터다."**

② 원칙 2. 현행 "YAML·CSV는 compile/sync/검사 스크립트와 테스트 픽스처만 읽는다." → **"YAML·CSV는 compile/sync/검사 스크립트, 온톨로지 제안 적용 명령(`registry ontology proposal apply`), 테스트 픽스처만 읽는다. 적용 명령만 YAML·CSV를 쓰며, LLM 출력을 그대로 쓰지 않고 검사를 통과한 제안을 결정적으로 옮긴다."**

③ '멈추고 물어볼 것'에 보완: **"온톨로지 제안 기능으로 만든 변경도 코딩 에이전트가 대신 적용·커밋하지 않는다. 적용과 머지는 온톨로지 관리자가 한다."**

④ 원칙 16에 추가: **"온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 사람 승인 전에는 온톨로지·프롬프트·화면 외 어디에도 쓰지 않는다."**

⑤ '하지 말 것'에 추가: **"온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다."**

PRD는 개정이 아니라 보완이다. 개발 순서 끝 '확장 기능: 스키마 자동 추출'과 DECISIONS D2의 방향(초안은 YAML 변경으로만, 사람이 검수)을 그대로 따른다.

### 4.3 프롬프트 주입·오염 방지

1. 입력: 블록은 `blocks_json` JSON 배열로만, 시스템 지시와 섞지 않는다. 상한(블록 수·문자 수)은 settings
2. 출력 구조: 스키마에 기존 요소를 고치거나 지우는 필드가 없다
3. 결정적 검사: lint + 추가만 + 명명 + 이력 코드 + 상한 + 근거. 통과하지 못하면 `invalid`로 저장하고 apply를 막는다
4. 자유 문장(라벨·정의): 길이 상한, 제어 문자 제거, URL·마크업 거부. 화면은 텍스트로만 그린다
5. 자동 반영 없음: 승인 → 결정적 apply → git diff 검토 → PR 머지 → sync. LLM이 쓰는 단계가 없다
6. 영향 공개: 형제의 `sibling_markers` 변화, 새 표기가 기존 문서 후보 순위를 바꾸는지
7. 도구 없음: 주입이 성공해도 할 수 있는 일은 이상한 JSON 하나를 내는 것뿐이고, 3에서 걸린다

---

## 5. 정합성 검사

SHACL은 쓰지 않는다(D-9 확정, 2.4절). 네 겹으로 막는다. 모두 기존 코드와 같은 출처다.

1. **compile lint(새, CR-003 'compile 강화')**: 사람이 고친 YAML에도 적용한다. 오류 = family_root 없는 리프, 명명 위반, 대소문자만 다른 코드, 클래스↔클래스 표기·라벨 충돌, 형제 리프 중 구분 속성 없는 리프가 둘 이상, 새 계열 루트의 핵심 속성 최소 요건(R-4). 경고 = 미사용 속성·체계, 빈 정의, 고를 수 있는 하위가 없는 비선택 개념. 지금 `ontology/`와 fixtures가 오류 0이어야 한다
2. **sync 보호 확장 + 기존 품목 재검증 보고**: 사용 중인 개념의 selectable true→false는 막는다. 기존 품목 값을 새 스냅샷의 `validate()`에 통째로 돌려(필수·범위·pattern·허용 개념·규칙) 새로 생기는 위반을 diff·sync에 보고한다(막지는 않는다)
3. **제안 검사(얇은 층)**: lint 위에 '추가만'(3.4절), 이력 코드 재사용 금지, 상한, 근거를 더한다. 제안을 현재 원본에 가상으로 적용한 SourceFiles를 `compile_source()`에 넣고, `diff_compiled`가 minor 이하이며 보호 위반이 없어야 한다
4. **회귀**: 반영 전 `tests/gold`와 `eval --split smoke`

---

## 6. ERP·MES 확장성

### 6.1 클래스 코드의 영속성 (P6)

- **한 번 sync로 반영된 클래스 코드는 품번처럼 바꾸거나 지우지 않는다.** 이름 변경은 삭제 + 추가다. 쓰지 않게 하려면 나중에 `deprecated` 표시를 둔다(이 CR 범위 밖). 속성 키·개념 코드·체계 코드도 같다(속성 키는 `:Part`의 노드 속성 이름이고, 개념 코드는 저장된 값이다)
- **한 번이라도 반영됐다가 지워진 코드는 다시 쓰지 않는다.** 같은 코드가 다른 뜻으로 돌아오면 ERP·MES가 가진 옛 참조가 새 뜻을 가리킨다. 제안 검사는 모든 `:OntologyVersion` 스냅샷의 코드 합집합(새 Protocol `OntologyHistory`)과 대조해 막는다. 사람이 손으로 되살리는 경우는 sync가 경고한다
- 라벨·정의는 patch로 바꿀 수 있다. ERP 코드 대응(`external_codes`)은 나중이고, Agent는 이를 제안하지 않는다

### 6.2 감사 기록

| 기록 | 위치 | 내용 |
|---|---|---|
| 제안 | 운영 DB 새 표 `ontology_proposal` | proposal_id(ULID), proposal_key, 출발 review_id·doc_id·review_round, 기준 버전, 상태, 요청 검토자, LLM 출력 원본, 정규형 제안, 검사 결과·영향, 수정본, 결정자, 사유, 목표·반영 버전, 프롬프트 version, trace id, 시각 |
| 반영 | Neo4j `:OntologyVersion`(기존) | git_commit, applied_by, compiler_version. 제안과는 운영 DB의 `applied_version`으로 잇는다 |
| 원본 변경 | git | apply가 출력한 커밋 메시지(제안 id 포함)를 관리자가 쓴다 |

### 6.3 다중 사용자·동시 제안

- 제안은 검토 건마다 따로 만들고, 관리자 목록은 제안 코드·상위 클래스로 묶어 보인다
- apply는 반영 시점의 현재 원본으로 다시 검사한다. 두 제안이 같은 코드를 만들면 뒤의 것은 거부되고, sync 뒤 `superseded`가 된다
- 버전은 apply가 그 시점의 version에서 minor로 올리므로, 순서대로 반영하면 겹치지 않는다. 동시에 반영하면 git 충돌과 sync의 버전 검사가 막는다
- sync 쓰기 잠금(PRD #ops-db '동시성'의 미룬 항목): sync가 잦아지므로 MVP에 넣는다(D-8)

### 6.4 승인 권한

- 검토자 식별은 아직 이름 입력이다(SSO 미결). 그래서 MVP의 승인·반영은 CLI(OS 사용자 + git 작성자)만 한다. 웹 승인은 인증·역할(검토자 / 온톨로지 관리자)이 정해진 뒤 2단계다
- "제안 받기" 버튼은 이름 입력만으로 연다. 제안은 반영되지 않는 데이터라 위험이 작고, 요청자를 기록한다

---

## 7. 범위

### 7.1 대안 (D-1 = A 확정)

| 안 | 내용 | 결론 |
|---|---|---|
| **A. 제안 + CLI 반영** | 웹 버튼으로 제안 생성·표시, 관리자가 CLI로 검사·적용·커밋·sync, set_class 재고정, compile 강화 | **채택** |
| B. 웹 승인 + 자동 PR | A + 웹 승인, 서버가 브랜치·PR, CI가 gold·eval, 머지 후 sync | 2단계(인증·자격 증명·CI 필요) |
| C. 온톨로지 원본을 DB로 | YAML·git을 버리고 웹 편집기 | 비채택(D2·원칙 2·재현성) |

### 7.2 단계

**1차(MVP)**: 구현 단위와 순서는 설계서 8절.
1. set_class 재고정(독립, 먼저)
2. compile 강화(lint, sync 보호 확장, 기존 품목 재검증 보고)
3. Agent 서비스·저장(제안 생성, 정규화, 제안 검사, 운영 DB 표, 이력 Protocol) ‖ 웹·계약(A-17·A-18, DraftView·DocumentView 필드, 실행기 `propose`, 화면)
4. CLI apply(결정적 쓰기·원복, reject, list·show, sync 뒤 applied·superseded, reconcile 검사)
5. 문서(PRD·DECISIONS·CLAUDE.md 개정)

완료 기준에는 실제 LLM 호출을 넣지 않는다(LLM·Docker·네트워크 없이 단위·gold 통과 원칙). 가짜 LLM 픽스처로 결정적으로 시험한다.

**2단계**
- 웹 승인·수정 화면과 자동 PR(안 B)
- 일괄 모드(반려·저신뢰 건을 모아 제안). '부품이 아님'과 '분류 없음'의 구분 방식은 여기서 정한다(미결, 2.5절 D-2)
- 기존 대상에 표기 추가 제안
- sample_23을 `data/specs`·`data/gold`로 승격
- **제안 품질 평가 세트(P7)**: 기존 클래스를 하나 지운 온톨로지 복사본(예: HexFlangeBolt 제거)에 그 클래스 문서(spec_04 등)를 넣고, 나온 제안을 지운 클래스와 비교한다. 지표는 상위 클래스 일치, 핵심 속성 재사용률, 속성 대응 재현율, 명명 통과율, 제안 검사 통과율이다. sample_23(너트)은 사람이 정성 평가한다. 실제 LLM을 쓰므로 eval 쪽(`eval/`)에 두고 단위 테스트에는 넣지 않는다

**3단계**: 규칙·단위 제안, 기존 클래스 보강, RDF 내보내기 + SHACL(외부 교환 시), ERP `external_codes`, `deprecated`.

---

## 8. 결정 (슈퍼바이저 확정, 2026-11-01)

★ = CLAUDE.md '멈추고 물어볼 것' 해당. 사용자가 '묻지 말고 진행'을 슈퍼바이저에게 위임했다고 전달받았다.

| # | 결정 | 확정 내용 | 조건 |
|---|---|---|---|
| D-1 | 범위 | A안 | |
| D-2 | 트리거 | 검토자 버튼만. 켤지는 서버 값 | |
| D-3 | Agent 형태 | 도구 없는 구조화 출력 1회 | |
| D-4 | 허용 범위 | 3.4절 표(R-1~R-7) | 기존 대상 표기 추가는 2단계 |
| D-5 ★ | 대기 건이 새 버전에 닿는 방식 | `set_class`가 현재 버전으로 다시 고정하고 현재 스냅샷으로 검증 | P3: 무효화 표·NODE_WRITES·라우터 repinned·gold·PRD 의미를 설계서에서 행마다 확인하고, 독립 단위로 먼저 |
| D-6 ★ | 제안 저장 | 운영 DB 새 표 | P5: SQLAlchemy 2.0 모델 한 곳, SQLite 전용 문법 없음, 기존 방식의 멱등 스키마 추가 |
| D-7 | 승인·반영 채널 | CLI | |
| D-8 | sync 쓰기 잠금 | MVP에 포함 | |
| D-9 | 정합성 | compile 강화(5절), SHACL 없음 | |
| D-10 | 대기 건 표시 | in_review 유지 + 서버 값 표시, 새 반려 사유 없음 | 요청 검토자 기록, 2단계 미결 |
| D-11 ★ | settings | 새 절 `ontology_proposal` | |
| D-12 | 반영 전 회귀 | gold + eval smoke | |
| D-13 | 버전 올림 | apply가 minor 자동 | |
| D-14 ★ | CLAUDE.md | 4.2절 ①~⑤를 문서 단위에서 반영 | P4 |
| D-15 | 새 클래스의 품번 | 기존 단일 순번 | |

### 설계서로 넘긴 확인 사항 (모두 설계서에서 다룸)

- **P1 YAML·CSV 결정적 쓰기**: 의존성 추가 없이(ruamel.yaml 금지) 주석·순서를 지키는 방식. 파일별로 정한다. YAML은 '최상위 키 하나 아래 끝에 블록 덧붙이기', CSV는 행 덧붙이기, version은 한 줄 치환이다. 쓴 뒤 다시 읽어 파싱 결과가 (기존 + 제안)과 정확히 같은지 확인하고, 아니면 모든 파일을 원복한다. pyyaml이 중복 키를 조용히 덮어쓰므로 새 키가 기존에 없는지 먼저 확인한다(설계서 4절)
- **P2 관계 연결**: `class_suggestion`의 계산 규칙과 같은 코드를 기다리던 건(superseded 포함)(설계서 3절 #web-api, 4절)
- **P3 set_class 재고정의 영향표**(설계서 3절 #graph·#nodes·#routing·#issues·#gold)
- **P5 운영 DB 표 정의와 마이그레이션**(설계서 3절 #ops-db, 5절)
- **P6 이력 코드 재사용 금지**와 `OntologyHistory`(설계서 3절 Protocol)
- **P8 실행기 `propose`**(설계서 3절 #runtime, 4절)
- Protocol·계약 변경 목록, CR-002와 겹치는 파일, 비용(제안 1건의 호출 상한)

---

## 변경 이력

- v1(2026-11-01): 첫 초안. 2절은 점검 문서를 받기 전 임시 요약
- v2(2026-11-01): 슈퍼바이저 검토(P1~P8)와 점검 결정을 반영했다
  - 2절을 점검 요약으로 바꿨다
  - 관계 연결(`class_suggestion`, P2)을 더했다
  - 실행기·멱등(3.3절, P8)과 코드 영속성(6.1절, P6)을 더했다
  - 평가 세트를 2단계에 넣었다(P7)
  - compile 강화 단위를 더했다(점검 D-3)
  - 대기 건 표시는 반려 사유 없이 유지한다(D-10)
  - Agent 프롬프트를 `PROMPT_NAMES`에서 분리했다
  - 기존 대상 표기 추가는 2단계로 미뤘다
  - 결정 표를 '슈퍼바이저 확정'으로 바꿨다
- v2.1(2026-11-01): 설계서 v2(승인본)의 결정에 맞춰 3.2·3.3절 몇 줄을 고쳤다. 고친 것은 셋이다
  - 멱등 키의 버전을 요청 시점의 현재 버전으로 바꿨다
  - `can_request_proposal`의 뜻을 정하고, review_task를 바꾸지 않는 점과 재시작 정리를 적었다
  - `class_suggestion`은 승인된 제안에서만 나온다
  - 이 문서와 설계서가 다르면 설계서를 따른다
