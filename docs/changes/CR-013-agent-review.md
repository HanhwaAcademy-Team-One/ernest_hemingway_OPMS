# CR-013 검토 에이전트: 정상 건을 '에이전트 승인'으로 표시한다

- 상태: **구현 완료(11/09)**. 0~5단계·8단계(8-1~8-5)·7단계(문서) 구현, 6단계는 제외(프론트엔드 이관). 결정은 DECISIONS D31(구 T3), PRD 맨 앞 'CR-013 변경'·#nodes·#routing
- 작성: 2026-11-09, 브랜치 `KAN-111-검토-에이전트-생성`
- 관련: DECISIONS T3(자동 승인 범위) → 구현이 끝나면 D31로 확정, PRD #contract·#web-api, CR-004(검토 대기 묶음), E24(저장 payload 불변)
- 범위: 판정 순수 함수 1개(새 파일), 응답 필드·검토 대기 묶음 값 추가(하위 호환, 계약 `contract_version` "5" 유지), API 응답, 웹 표시·필터, 문서.
  저장되는 `ReviewPayload`는 바꾸지 않는다(E24).
  State·이슈 코드·라우터·무효화 표·노드 동작·운영 DB 스키마·settings·온톨로지·의존성·프롬프트는 바꾸지 않는다

## 배경

지금은 모든 건을 담당자가 최종 검토해야 등록된다(T3 '전건 검토'). 정상 건과 문제 건이 같은 검토 대기 목록에 섞여 있어,
담당자가 실제로 봐야 할 건을 가려내기 어렵다.

처음 계획은 정상 건을 자동 등록하는 것이었다. 기준을 조사한 뒤(아래 '조사 요약') 다음으로 정했다(사용자 결정, 11/09).

- **에이전트는 자동 등록하지 않는다.** '에이전트 승인'은 판정을 표시만 하고, 사람이 최종 확인해야 등록된다
- 모든 판정에는 근거를 기록한다
- 범위는 한 문서에 제품 하나인 경우만이다. 한 문서에 여러 품목이 있는 경우와 협력사 관련 기능은 이번 범위에서 빼고 나중에 더한다

'에이전트'는 LLM을 부르지 않는 결정적 규칙 판정이다. 원칙 3(그래프 안의 LLM은 map_class·extract만)과 원칙 11(review의 판단은 순수 함수)을 그대로 지킨다.

## 판정 기준

### 에이전트 승인 조건(모두 만족)

1. 처음 검토하는 건이다. 되돌아온 건이 아니고, 사람이 수정한 값이 없다
2. 클래스가 정해졌고, 필수 속성이 모두 있으며 형식·범위·허용 값·개념 검사를 통과한다
3. 활성 이슈가 0건이다. 경고도 허용하지 않는다. 단, 아래 '연결'의 확정 중복 경고(`duplicate_confirmed`) 하나만 예외다
4. 중복은 아래 둘 중 하나다
   - **신규**: 중복 후보(확정·의심)가 0건이다
   - **연결**: 확정 중복(판정 `confirmed`)이 있다. 의심 후보가 함께 있어도, 확정 중복이 둘 이상이어도 된다.
     연결할 후보는 점수가 가장 높은 확정 중복이고, 아래를 모두 만족해야 한다
     - 점수가 같은 확정 중복이 없다
     - 속성 충돌이 없다
     - 핵심 속성(지금 온톨로지에서는 나사 규격·길이·재질·표면처리)을 모두 실제로 비교했다
     - 후보의 클래스가 문서의 클래스와 같다

"확정 중복"은 점수 100%가 아니라 시스템의 `confirmed` 판정이다(점수 `settings.dedupe.confirmed` 0.95 이상이고 상한이 걸리지 않음).
점수가 1.0이어도 의심 중복일 수 있다(예: 핵심 속성이 추정값이면 상한이 걸린다).

### 사람 검토로 넘기는 경우(위 조건을 하나라도 만족하지 못하면)

| 무리 | 사유 |
| --- | --- |
| 필수값·값 검사 | 필수값 누락, 범위 밖, 형식 오류, 허용 값 아님, 개념 미해소 |
| 분류·추출 | 분류 불확실, 근거 불일치, 값 모호, 추정값, 단위 변환 불가·가정 |
| 속성 규칙 | 모르는 속성, 클래스 불일치, 속성 간 규칙 위반(길이 300mm 초과, 피치 규격 불일치 등) |
| 중복 | 확정 중복 없이 의심 중복만 있음, 연결 조건 미충족(점수가 같은 확정 중복이 둘 이상, 충돌, 클래스 다름, 비교하지 않은 속성 있음) |
| 되돌림·변경 | 클래스 삭제됨, 규칙 버전 변경, 등록 단계에서 되돌아온 건 |

넘길 때는 해당 이슈 이름(예: 필수값 누락, 개념 미해소)을 사유로 붙인다. 에이전트 승인 건은 필터로 따로 볼 수 있게 한다.
확정 중복이 둘 이상인데 연결한 경우에는 승인 근거에 "확정 중복 N건 중 최고 점수 품번에 연결"이라고 기록한다.

### 알려진 한계(이번 범위에서는 사람의 최종 확인으로 대비한다)

- 협력사 관련 기능은 이번 범위에서 뺀다. 문서에서 읽은 협력사 품번은 기존 원칙(16)대로 사람 확인 없이 저장하지 않고,
  중복 연결의 근거로도 쓰지 않는다
- 강도 등급(`strengthGrade`)은 형식 규칙과 허용 값 목록이 없어 어떤 값이든 통과한다. 온톨로지 변경이 필요하므로 별도 승인으로 미룬다
- 피치는 지금 파이프라인(D28)이 원문에 없으면 관례로 채운다. 이 값도 에이전트 승인 대상이며, 승인 근거에 "관례로 채움"을 표시한다.
  null로 바꿀지는 별도로 논의한다
- 길이·피치의 단위가 없으면 mm로 읽고(`assume_unit`), 인치는 mm로 바꾼다. 이 값들도 에이전트 승인 대상이다
- 문서의 다른 칸 값을 가져왔지만 원문과 형식이 맞는 경우는 규칙으로 잡을 수 없다
- 한 문서에 여러 품목이 있는지는 판정하지 않는다. 같은 속성이 두 번 나오면 추출이 `ambiguous`를 남겨 일부만 사람 검토로 간다

## 조사 요약(2026-11-08~09, 읽기 전용)

운영 DB(PostgreSQL)의 검토 건 52건을 첫 라운드 payload 기준으로 위 조건에 대 봤다(읽기 전용 트랜잭션).

| 분류 | 건수 | 담당자가 실제로 한 일 |
| --- | --- | --- |
| 신규 조건 충족(이슈 0건, 후보 0건) | 13 | 결정한 11건 모두 수정 없이 승인 |
| 연결 조건 충족(확정 중복 1건뿐, 의심 후보 없음) | 4 | 결정 전 |
| 그 밖 | 35 | 오류가 있던 건만 수정·반려 |

- 이슈가 0건인데 담당자가 값을 고치거나 반려한 건은 없었다. 다만 표본이 작고 대부분 팀 테스트용 사양서를 다시 올린 것이라 안전의 근거로는 부족하다
- 확정 중복이 있던 15건 중 9건에 의심 후보(0.75, 대부분 길이가 다른 부품)가 함께 있었다. 이번 기준은 의심 후보가 함께 있어도 연결을 허용한다
- 다른 클래스 후보(육각볼트 문서에 육각플랜지볼트 품번)가 의심 후보로 7번 나왔다. 핵심 속성에 플랜지 지름이 없어 4개 값이 같으면
  다른 클래스여도 `confirmed`가 될 수 있으므로 '클래스 같음' 조건을 둔다
- 점수 1.0인 의심 중복(rv-0048, 나사 규격 추정값으로 상한)이 있어 '100%'가 아니라 판정 `confirmed`로 정의한다
- 협력사 품번으로 찾은 후보는 속성이 달라도 점수 1.0이고(`dedupe.by_supplier_part`), 찾으면 속성 기반 조회를 하지 않는다

## 설계

### 판정 함수: `src/registry/agent_review.py`(새 파일)

- `assess(payload: Mapping[str, Any]) -> AgentAssessment`. **저장된 payload(ReviewPayload 모양의 dict)만 보는 순수 함수**다.
  `review_queue`의 함수들처럼 dict를 받아 옛 계약 버전의 저장 payload도 모델 검증 없이 판정한다. 규칙 버전은 `RULE_VERSION`("1")
  저장소·State·스냅샷을 읽지 않는다
  - 담당자가 본 화면과 판정 근거가 정확히 같다
  - CR-013 전에 저장된 payload도 같은 함수로 판정한다(소급 판정 구분이 없다)
- 판단 재료는 모두 payload에 있다. 이슈와 승인 차단 이슈(`lifecycle`이 계산한 값), `allowed_actions`, `review_round`,
  속성의 `presence`·`methods`·`raw_text`, 중복 후보의 `verdict`·`score`·`class_code`·`via`·`matched`·`conflicts`
- 클래스·속성·개념 이름으로 분기하지 않는다(원칙 1). 핵심 속성 수는 고정하지 않고 후보의 `matched` 키로 본다

| 기준 | 보는 값 |
| --- | --- |
| 처음 검토 | `review_round == 1`, feedback 이슈 없음, `methods`에 `human`이 있는 속성 없음 |
| 클래스 정해짐 | `allowed_actions`에 `approve` 있음 |
| 값 검사 통과·활성 이슈 0건 | `issues`가 비어 있음(연결이면 `duplicate_confirmed`만 허용), `approve_blockers`가 비어 있음 |
| 신규 | `duplicates`가 비어 있음 |
| 연결 대상 | `verdict == "confirmed"`인 후보 중 점수 최고 |
| 동점 없음 | 최고 점수와 같은 점수의 `confirmed` 후보가 더 없음 |
| 충돌 없음 | `conflicts`가 비어 있음 |
| 모두 비교 | `matched`에 None이 없음 |
| 클래스 같음 | 후보 `class_code == class.code` |
| 협력사 제외 | `via == "supplier_part_no"`인 후보는 연결 근거로 쓰지 않음(사유 '협력사 품번 근거') |

- **사유(reasons)**: 이슈가 있으면 이슈 등록부(`issues.py`)의 이름을 그대로 쓴다. 이슈가 아닌 탈락 사유는 `agent_review.py`의
  `AGENT_REASONS` 표에 둔다. **이슈 코드는 늘리지 않는다**(원칙 6의 이슈 등록부는 그대로)

| 사유 코드 | 이름 |
| --- | --- |
| `not_first_round` | 처음 검토가 아님 |
| `human_value` | 사람이 수정한 값 있음 |
| `class_pending` | 클래스 미정 |
| `suspected_only` | 확정 중복 없이 의심 중복만 있음 |
| `confirmed_tie` | 점수가 같은 확정 중복 |
| `candidate_conflicts` | 연결 후보와 속성 충돌 |
| `candidate_class_mismatch` | 연결 후보의 클래스가 다름 |
| `key_not_compared` | 비교하지 않은 핵심 속성 있음 |
| `via_supplier_part` | 협력사 품번 근거(이번 범위 밖) |

- **근거(basis)**: 사람이 읽을 문장 목록
  - 신규: "중복 후보 0건 → 신규 등록"
  - 연결(확정 중복 1건): "확정 중복 P에 연결(점수 s, 핵심 속성 n개 일치)"
  - 연결(확정 중복 2건 이상): "확정 중복 N건 중 최고 점수 품번 P에 연결(점수 s, 핵심 속성 n개 일치)"
  - 의심 후보가 함께 있으면: "의심 후보 M건 함께 있음"
  - 관례로 채운 값: "피치: 관례로 채움". 값이 있는데 `presence == "not_found"`이고 `raw_text`가 없으면 관례로 채운 값으로 본다
    (evidence.note 문장을 문자열로 비교하지 않는다). 속성 이름으로 분기하지 않고 속성 라벨을 쓴다

### 기록: 저장하지 않고 읽을 때 계산한다(E24)

- 저장되는 `ReviewPayload`는 바꾸지 않는다(E24: 새 정보는 `DraftView`·`DocumentView`와 새 응답에만 둔다. CR-003~CR-010과 같은 방식).
  `decision.build_payload`와 그래프·노드는 바뀌지 않는다
- 판정은 API가 읽을 때 저장된 payload로 계산해 `DraftView.agent_assessment`(검토 화면)와 `ReviewReasons.agent_assessment`(검토 대기 목록)에 싣는다
- 근거의 기록: 판정의 입력인 payload가 운영 DB `review_payload`에 라운드마다 남고, 판정은 그 payload와 `rule_version`(판정 규칙 버전)만으로
  다시 나온다. 규칙을 바꾸면 `agent_review.RULE_VERSION`을 올린다. 현재 라운드의 판정 결과는 검토 대기 묶음(`review_task.queue_group`)에도 남는다
- 판정 시점의 값을 따로 저장하지는 않는다. 그 기록이 필요해지면 E24 예외(저장 payload에 필드 추가) 또는 운영 DB 열 추가로 따로 결정한다

### 표시: 검토 대기 묶음

- 검토 건의 상태(`in_review`)는 그대로다. '에이전트 승인'은 검토 대기 묶음(`review_task.queue_group`)의 새 값 `agent_approved`다
- 묶음 순서(`review_queue.group_of`): 클래스 미정 → 승인 차단 → (수정 저장분) → **에이전트 승인** → 연결 필요 → 승인 가능
- 담당자가 수정을 저장하면 기존 규칙대로 '수정 저장분'(`pending_edits`)이 덮는다. `agent_approved`는 '승인 가능' 탭의 묶음이다
- `queue_group` 열(16자)에 들어가므로 운영 DB 스키마는 바뀌지 않는다. 대기 중인 건은 기존 명령 `registry migrate review-queue`로 다시 계산한다

### 화면

- 검토 대기 목록: '에이전트 승인' 필터와 건수, 행 배지, 사람 검토 사유
- 검토 화면: 판정 배지·근거·사유·규칙 버전(`AgentPanel`). 서버 값을 그리기만 한다(화면에서 판단하지 않는다)
- '에이전트 판단대로 승인' 단추: 서버가 준 `link_to`로 일반 승인(`approve`)을 보낸다. 승인자는 사람이고, 등록은 지금 경로
  (reserve → register, `:DedupeLock`과 등록 순간 재판정) 그대로다

### 바뀌지 않는 것

- `review_mode`(`interrupt`)와 평가용 `auto_decide`, 그래프·노드·라우터·무효화 표·`NODE_WRITES`
- State 필드, 이슈 코드, Protocol 시그니처, Neo4j 그래프 모델, 운영 DB 스키마, settings, 온톨로지, 의존성, 프롬프트

## 계약 변경(승인됨, 11/09)

- `AgentAssessment`(새 모델): `verdict`(`agent_approved`·`needs_human`), 제안 조치(`approve`, `link_to`), `basis`(문장 목록),
  `reasons`(코드·이름·종류 목록), `rule_version`. 제안 조치는 늘 승인이라 따로 두지 않고 `link_to`(연결 품번, 신규면 null)만 둔다
- `DraftView.agent_assessment`, `ReviewReasons.agent_assessment`(기본값 null. 값은 API 단계가 채운다). `ReviewPayload`는 그대로
- **`contract_version`은 "5"를 유지한다.** PRD 9.1절은 '올리지 않은 변경은 하위 호환'이고 지금까지 버전을 올린 경우(v2·v3)는 모두 비호환이었다.
  이번 변경은 기본값 있는 필드와 Literal 값만 더해 하위 호환이다(`scripts/check_contract_compat.py`: 이전 예시 64개 통과). 올리면 저장 payload가
  모두 옛 버전이 되어 A-04·A-05가 409 `PAYLOAD_OUTDATED`로 막히고 `migrate review-payloads`가 필요해진다
- `QueueGroup`에 `agent_approved`, `QUEUE_TAB_GROUPS["approvable"]`에 포함, `ReviewQueueCounts.agent_approved`
- 검토 대기 목록 항목에 판정 요약(판정·사유)
- 생성물: `contracts/`, `web/src/contract.gen.ts`, 계약 예시

## 1단계에서 바꾼 결정(11/09, 사용자 승인)

| # | 처음 설계 | 바꾼 것 | 근거 |
| --- | --- | --- | --- |
| 1 | `ReviewPayload.agent_assessment`, `contract_version` 5 → 6 | 저장 payload는 그대로, `DraftView`·`ReviewReasons`에 싣고 버전 "5" 유지 | 버전을 올릴 근거가 없었다(위 '계약 변경'). 저장 payload에 넣으면 E24와 그 테스트(`test_stored_payload_shape_is_unchanged`, `test_v4_copies_are_the_previous_examples_with_only_the_version_changed`)에 어긋난다 |
| 2 | `build_payload`가 판정을 붙인다(옛 3단계) | 하지 않는다. 옛 3단계를 빼고 단계 번호를 하나씩 당겼다 | 판정을 저장하지 않으므로 그래프 쪽 변경이 없다 |
| 3 | `retroactive`(소급 판정 표시) | 빼고 `rule_version` | 모든 판정이 읽을 때 계산이라 소급 구분이 없다. 같은 payload와 규칙 버전이면 같은 판정이다 |

**승인된 기대값 변경**(묶음이 다섯에서 여섯이 된 사양 변경. 테스트를 통과시키려는 수정이 아니다, D24·D27과 같은 방식). 기존 값은 그대로이고 새 항목만 더했다.

| 테스트 | 바뀐 기대값 |
| --- | --- |
| `tests/unit/test_review_queue.py::test_queue_groups_follow_contract_order` | '승인 가능' 탭 묶음에 `agent_approved` |
| `tests/unit/test_review_queue.py::test_effective_group` | 저장분이 있으면 `agent_approved`도 `pending_edits`가 덮는다 |
| `tests/unit/test_api_review_queue.py::test_default_is_all_tab_oldest_first_with_counts` | 건수에 `agent_approved: 0` |
| `tests/unit/test_ops_review_queue.py::test_review_queue_counts` | 건수에 `agent_approved: 0`(두 곳) |
| `tests/unit/test_contracts.py::test_draft_and_document_view_fields` | `DraftView`가 더하는 필드에 `agent_assessment` |
| `web/src/test/queue.test.tsx`(묶음 드롭다운) | 선택지에 '에이전트 승인 (0)' |

**3단계(검토 대기 묶음)의 승인된 기대값 변경**(11/09). 판정을 묶음에 연결하자 데모 파이프라인(gold 사양서 8개)에서 spec_01(이슈·후보 없음,
신규)과 spec_04(플랜지볼트, 0.98 inch → 24.89 mm, P-00000000003과 확정 중복 1.00·충돌 없음·핵심 속성 4개 비교·클래스 같음, 의심 후보
P-00000000001 0.75 동반)가 에이전트 승인이 됐다. 정한 기준과 알려진 한계(인치 변환·관례 피치 허용) 그대로다. 나머지 6개는 기존 묶음이다.
특정 사양서의 판정·근거 문장을 고정하는 새 테스트는 두지 않았다(사양서가 늘거나 바뀔 때마다 고쳐야 해서. 기준은 `test_agent_review.py`가 본다).

| 테스트 | 바뀐 기대값 |
| --- | --- |
| `tests/unit/test_api_review_queue.py`의 `GROUP_OF`(`test_default_is_all_tab_oldest_first_with_counts` 등이 쓴다) | spec_01 `approvable` → `agent_approved`, spec_04 `link_required` → `agent_approved`. 건수 approvable 3 → 2, link_required 2 → 1, agent_approved 0 → 2(합계 8·승인 가능 탭 5는 그대로) |
| `test_api_review_queue.py::test_tabs_and_groups_filter_rows_but_not_counts` | '승인 가능' 탭의 건에 `agent_approved` 묶음 포함 |
| `test_api_review_queue.py::test_unsummarized_rows_only_in_all_tab` | 묶음이 비어 있는 spec_01을 payload로 계산하면 `agent_approved`(묶음 필터에 나오지 않는 것도 그 묶음으로 확인) |
| `test_api_review_queue.py::test_review_reasons_same_on_a03_a11_a21` | spec_04 `("link_required", True)` → `("agent_approved", True)` |
| `tests/unit/test_review_queue.py::test_review_reasons_without_issues` | `ReviewReasons` 전체 비교에 새 필드 `agent_assessment`(같은 payload의 판정) |

이 뒤로 이슈 규칙·등급·온톨로지를 바꾸는 변경은 정상 건이 `agent_approved`로 옮겨 갈 수 있다. `GROUP_OF`를 함께 확인하고,
배포 때 `registry migrate review-queue --apply`가 필요하다.

## 구현 순서

한 단계씩 진행하고, 단계마다 확인 명령을 돌려 보고한 뒤 멈춘다.

| 단계 | 내용 | 파일 | 확인 |
| --- | --- | --- | --- |
| 0 | 설계서 | `docs/changes/CR-013-agent-review.md`(새) | 없음 |
| 1 | 계약(승인됨) | `contracts.py`, 생성물 | `registry contracts export`, `pnpm --dir web gen:types`, `test_contracts.py` |
| 2 | 판정 함수 | `agent_review.py`(새), `tests/unit/test_agent_review.py`(새) | 그 테스트 |
| 3 | 검토 대기 묶음 | `review_queue.py`, `stores/ops_repo.py`(건수), 관련 테스트 | 단위 테스트, PostgreSQL 통합 테스트 |
| 4 | API | `api/views.py`(필요하면 `api/requests.py`), `test_api_review_queue.py`, `test_demo_backend.py` | 단위 테스트, 데모 백엔드 응답 |
| 5 | 웹: 검토 대기 목록 | `ReviewQueuePage.tsx`, `queue/QueueFilters.tsx`·`QueueRow.tsx`·`query.ts`, `queue.test.tsx` | typecheck·lint·test |
| 6 | ~~웹: 검토 화면~~ **제외**(11/09) | 자동 등록으로 '에이전트 판단대로 승인' 단추가 필요 없어졌다. 근거 패널은 프론트엔드 담당자에게 넘긴다('남은 일') | - |
| 8 | 자동 등록(신규, 11/09에 기존 품번 연결까지 넓힘) | 아래 '8단계 설계' | 단위 테스트, 그래프 경로 테스트, 실제 API로 샘플 확인 |
| 7 | 문서(11/09 완료) | PRD 맨 앞 'CR-013 변경'·#nodes(stage_review)·#routing(review_mode `agent`, 예약·등록 뒤 분기), DECISIONS D31(구 T3), `.env.example`(REVIEW_MODE 설명). 기존 대기 건 묶음 재계산은 배포 절차로 남김(`registry migrate review-queue --apply`). git 출력 인코딩 결함은 별건으로 남김 | - |

## 8단계 설계: 자동 등록 — 승인됨(11/09), 구현

사용자 결정(11/09): 최종 목표는 자동화다. 처음에는 **신규 등록만**으로 시작했고(8-1~8-3), 같은 날 **'에이전트 승인' 전부(신규 + 기존 품번 연결)**로
넓혔다(8-4, 사용자 결정 "에이전트 승인은 이미 승인해도 되는 걸 에이전트가 확인한 것이니 자동화한다"). 연결 판정은 운영 DB에서 담당자 결정과
견준 사례가 아직 없다(일치율 보고의 연결 판정 23건은 모두 결정 전). 연결은 새 품번을 만들지 않고, reserve가 품번·핵심 속성 충돌·협력사 품번
점유를 다시 검사해 어긋나면 라운드 2로 사람에게 간다. **이미 '에이전트 승인' 묶음에서 기다리는 건의 일괄 승인은 보류**(이 설정은 새로 처리되는
건에만 적용된다. 일괄 처리하려면 별도 명령이 필요하다).
앞의 원칙 '에이전트는 자동 등록하지 않는다'를 이 설정이 켜졌을 때에 한해 바꾼다.

### 동작

| 항목 | 설계 |
| --- | --- |
| 켜는 곳 | `.env`의 `REVIEW_MODE`에 새 값 `agent`(기본은 지금처럼 `interrupt`). 평가용 `auto`는 그대로. 환경마다(운영·개발·Studio) 따로 켠다 |
| 판단 | `decision.agent_decide(payload)`(순수 함수): `agent_review.assess`가 에이전트 승인이면 `{action: approve, link_to: 판정의 link_to(신규면 null), reviewer: "agent", comment: 근거}`, 아니면 None. 원칙 11(판단은 decision.py 순수 함수) |
| review 노드 | `review_mode == "agent"`이고 결정이 있으면 interrupt하지 않고 그 결정을 `apply_decision`에 넣는다. 없으면 지금처럼 interrupt(사람 검토) |
| 등록 | 그 뒤는 지금 경로 그대로: reserve(예약) → register(`:DedupeLock`, 등록 순간 중복 재판정). 라우터·무효화 표·State 그대로 |
| 실패 | 등록 순간 문제(rolled_back·stale)나 예약 실패면 review로 돌아와 라운드 2가 되고, '처음 검토가 아님'이라 사람에게 간다. 자동으로 다시 시도하지 않는다 |
| 감사 기록 | 노드가 ① `review_action`(reviewer `agent`, 결정)을 쓰고 ② 그 라운드 payload를 `review_payload`에 쓴다. 담당자가 본 것과 같은 화면이 남고 A-04로 열어 볼 수 있다 |
| 쓰기 순서 | ①을 ②보다 먼저 쓴다. 웹 재개(CR-008)는 '최신 payload 라운드에 결정이 없을 때'(`service.paused_round`)만 진입하므로, 결정이 먼저 있으면 자동 처리 중인 건에 사람이 끼어들 틈이 없다. 둘 다 결정적 키(action_id, review_id+라운드)라 다시 실행돼도 같다(원칙 8) |

**자동 승인 건은 검토 대기를 거치지 않는다(8-5, 11/09 사용자 결정 'B안')**: 처음 구현(8-2)에서는 stage_review가 늘 상태를 검토 대기(in_review)로
쓰고 바로 뒤 review가 자동 승인했다. 그래서 처리 현황 화면(처리 중·업로드됨일 때만 2초마다 다시 읽는다)이 잠깐 '검토 대기'를 보고 갱신을 멈춰,
새로 고침해야 '등록됨'이 보였다. 이제는
- `stage_review`가 `review_mode="agent"`이면 같은 판단(`agent_decide`, 같은 State)을 먼저 해 보고, 자동 승인할 건이면 상태를 바꾸지 않는다
  (처리 중 그대로. 클래스·버전·근거 기록은 지금처럼 쓴다). 사람 검토 건은 지금처럼 검토 대기
- 자동 승인 뒤 예약 실패(part_no 없음)·등록 순간 되돌림(rolled_back)이면 라우터(`routing.back_to_human`)가 승인자가 `agent`인 건만
  stage_review로 보내 검토 대기로 바꾼 뒤 멈춘다(라운드 2라 자동 승인하지 않는다). 사람이 승인한 건의 분기는 그대로라 gold 경로는 바뀌지 않는다.
  stale은 원래 dedupe → stage_review
- 지켜지는 전제: 그래프가 review interrupt에서 멈출 때 상태는 늘 in_review다(`service.settle_paused`). 웹 재개는 in_review에서만 들어오므로
  자동 승인 건에는 끼어들 수 없다(CR-008)
- 테스트: 운영 DB에 쓰인 상태 순서(자동 승인 `[registered]`, 사람 검토 `[in_review]`, 자동 승인 뒤 되돌림 `[in_review]`), 라우터 분기, 그래프 경로

**PRD와 다른 점(승인됨, 11/09)**: PRD #nodes는 'payload는 노드가 아니라 그래프를 돌린 쪽이 interrupt를 받은 뒤 남긴다'이다. 자동 등록은
interrupt가 없어 그래프를 돌린 쪽이 payload를 받지 못하므로, 이 경로에서만 노드가 결정 뒤에 남긴다(interrupt 앞 부수 효과가 아니다).

### 시험 운영과 일치율 보고

- 판정은 저장된 payload와 `RULE_VERSION`으로 언제든 다시 나오므로, 별도 shadow 모드 없이 **비교 보고 명령**(`registry agent report`, 운영 DB 읽기만)을 둔다
- 대상: 첫 라운드 판정이 '에이전트 승인'인 건(신규·연결 따로 센다). 담당자 결정과 비교한다

| 담당자 결정 | 분류 |
| --- | --- |
| 수정 없이 신규 승인, 등록 성공 | 일치 |
| 값 수정 뒤 승인 / 기존 품번 연결 / 클래스 지정 / 반려 | 심각한 불일치 |
| 등록 단계에서 되돌아옴 | 참고 |

- 반대 방향(판정은 사람 검토인데 수정 없이 승인)은 '놓친 후보'로 따로 센다
- 중복 다시 확인(recheck)은 결정이 아니다. 그 뒤 라운드의 결정은 새 후보가 보인 다른 화면을 보고 한 것이라 '참고'로만 센다.
  자동 등록이었다면 첫 라운드에 등록했고, 그 사이 같은 부품이 생기면 등록 순간 재판정이 잡는다(구현 중 정함, 11/09: 운영 DB의
  rv-0019가 첫 라운드엔 후보가 없었고 다시 확인 뒤 새로 등록된 P-00000000009에 연결된 경우)
- 구현: 비교는 `agent_report.py`(순수 함수), 읽기는 `stores/agent_report_rows.py`(`SqlOpsRepo.read_session`, OpsRepo Protocol 밖.
  job_store·proposal_store와 같은 방식이라 Protocol 시그니처는 그대로), 명령은 `registry agent report [--all]`. 파일 이름은 `escape_text`로만 보인다
- 운영 DB 첫 실행(11/09, 77건): 신규 판정 14건 중 일치 5·참고 6·결정 전 3, 심각한 불일치 0. 연결 판정 23건은 모두 결정 전.
  놓친 후보 1건(rv-0013 sample_12, 문서 출처 협력사 품번이라 이번 범위 밖)
- 켜는 기준은 팀이 정해 DECISIONS에 적는다(정하기 전 예시: 비교 대상 50건 이상이고 심각한 불일치 0건). 코드가 스스로 켜지 않는다

### 위험

- 잘못 자동 등록된 품번을 되돌리는 기능이 없다(D6 확장 기능)
- 규칙으로 못 잡는 오류(다른 칸 값, 강도 등급 자유 문자열)는 그대로 등록된다
- 그래서 일치율 보고로 확인한 뒤 운영 환경에서 켠다

## 테스트

- `assess`: 조건·사유마다 통과·탈락. 동점 확정 중복, 충돌, 클래스 다름, 비교하지 않은 속성, 협력사 근거, 라운드 2, 사람 값,
  의심 후보 동반 연결, 확정 중복 2건 이상의 근거 문구, 관례로 채운 값의 근거, 이슈가 있으면 이슈 이름이 사유로
- 묶음: `agent_approved` 순서, 수정 저장분이 덮음, CR-013 전 payload도 같은 판정
- 웹: 필터·배지, 단추가 서버의 `link_to`를 그대로 보냄
- gold: `data/gold`에 묶음 값이 없어 기대값은 바뀌지 않을 것으로 본다. payload 전체를 비교하는 곳이 있으면 3단계에서 보고한다

## 남은 일(이번 범위 밖)

- 협력사 기능, 한 문서 여러 품목
- 강도 등급 형식·허용 값(온톨로지 변경)
- 관례 피치를 null로 둘지(D28 재논의)
- 이미 '에이전트 승인' 묶음에서 기다리는 건의 일괄 승인 명령(보류, 11/09)
- 연결 자동 등록의 일치율 근거: 일치율 보고의 연결 판정이 쌓이면 다시 본다
- 웹 검토 화면의 근거·사유 패널(옛 6단계): 프론트엔드 담당자에게 넘긴다. A-04 `agent_assessment`(판정·`link_to`·근거·사유·규칙 버전)를
  그리기만 하면 된다. 모양은 `contracts/examples/DraftView.*.json`. '에이전트 판단대로 승인' 단추는 자동 등록으로 대신해 만들지 않는다
- 처리 현황에서 자동 등록 건을 따로 보는 필터(승인자 `agent`)
