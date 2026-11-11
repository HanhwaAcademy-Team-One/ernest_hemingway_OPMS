# KAN-130 S2 · 운영 DB 읽기 통로(작업 내역·문서 상태 집계)

챗봇 기능 개선(KAN-130)의 S2. KAN-110 결정 K15·K16 5번·K17의 "승인이 필요해 못 했다"를 사용자 승인 범위 안에서 푼다.
승인 범위: `OpsRepo`·`ChatReadSource` Protocol에 읽기 전용 함수 추가, `DocumentView` 선택 필드 추가, `chat_settings.yaml` 키.
운영 DB 스키마·Alembic 개정·Neo4j 그래프 모델·의존성·`settings.yaml`·`ontology/` 변경은 하지 않았다.

## 바뀐 점

### 1. 작업 내역(`review_activity`, K15·K16-5)
- `OpsRepo`에 읽기 함수 셋을 더했다(`SqlOpsRepo` 구현).
  - `list_review_actions_between(since, until, reviewers, actions, offset, limit)`: 검토 건 전체의 `review_action`을 기간·검토자·행동으로 최신순
    (`created_at`, `action_id` 내림차순)으로 읽는다. `review_task`(검토 번호·상태)와 다음 라운드 `review_payload`(결과 유도용 issues)를 LEFT JOIN으로 함께 읽는다. 쪽(OFFSET·LIMIT)과 전체 수를 돌려준다.
  - `review_action_tallies(...)`: 같은 조건의 (검토자, 행동)별 건수와 서로 다른 검토 건 수(한 읽기 트랜잭션).
  - `review_action_reviewers(actions, limit)`: 결정을 남긴 검토자 이름(중복 없이 이름순).
- `review_activity.activity_page`(새 모듈 `registry/review_activity.py`)가 조립한다. 결과(outcome)는 결정 이력(A-20)과 같은 함수(`review_history.history_entries`)로 유도한다
  (판단을 새로 만들지 않는다). 시험이 A-20과 같은 값을 단언한다.
- `ChatReadSource`에 `review_actions(since, until, reviewers, action, outcome, page, size, scan_limit)`와 `review_action_reviewers(limit)`를 더했다
  (`ApiChatReadSource` 구현, 반환 형식은 `chat/activity_types.py`의 dataclass. 계약 모델이 아니라 챗봇 내부 값).
- `review_activity` 스킬은 문서 목록 훑기·건별 이력 읽기를 버리고 `review_actions` 한 번(검토자 이름 조건이 있으면 이름 목록 읽기 한 번 더)으로 돈다.
  - 검토자 이름 해석: `review_action_reviewers`에서 정확 일치(대소문자 무시) 우선, 없으면 부분 일치. 맞는 이름이 없으면 결정 조회 없이 "일치하는 이름이 작업 내역에 없어요".
  - K15의 한계 (1) 오래전 업로드 문서의 최근 결정 누락, (2) `updated_at` 갱신 의존, (3) 건별 읽기 지연이 사라졌다. "앞쪽 N건 안에서만 찾았어요" 문구는
    **결과(outcome) 조건이 있을 때만** 남는다(아래 결정 D2).

### 2. 클래스별 문서 처리 상태(`work_summary`, K17)
- 조사 결과: **스키마 변경 없이 읽을 수 있다.** `review_task.class_code` 열이 이미 있고 검토 대기 목록의 클래스 필터가 쓰고 있다.
  이 열은 `stage_review`(검토 단계 진입)와 `service.result_fields`(실행 결과 기록)에서 기록된다.
  - 기록되는 건: 검토 대기·보류·등록 완료·반려, 그리고 검토 단계 뒤에 실패한 건(`_record_failed`가 `class_code`를 지우지 않는다).
  - **기록되지 않는 건**: 분류(map_class) 전·중의 업로드됨·처리 중, 분류 전에 실패한 건. 분류 결과가 체크포인터에만 있어 운영 DB에서는 클래스를 알 수 없다.
    체크포인터는 API 요청 스레드에서 읽을 수 없으므로(원칙) 읽지 않는다.
- `OpsRepo.document_status_counts(class_codes, unclassified)`와 `ChatReadSource.document_status_counts(class_code, unclassified)`를 더했다
  (상태 → 건수, 한 문장 GROUP BY). `class_code`는 하위 클래스까지 센다(`parts`와 같은 `descendants`).
- `work_summary`가 최상위 일치 클래스마다 읽어 더한다. 분류 전에 멈춘 문서는 **클래스 미정 문서**로 따로 알리고 클래스별 건수에 넣지 않는다
  (추측해 채우지 않는다, 원칙 4). 표에 "문서 처리 상태" 열, 사실에 "문서 처리 상태별 건수"·"클래스가 아직 정해지지 않은 문서의 상태별 건수"를 더했다.
  검토 대기 건수(서버 집계)와 `in_review` 문서 수는 같은 값이다.
- 한 문서에 후보가 여럿이면 검토 건(후보) 단위로 센다. 건수 단위는 "건"이다.

## 스스로 정한 구현 세부(결정)
- D1. 반환 형식은 계약(`contracts.py`)에 넣지 않았다. `contracts.py`는 손대지 않았다. `DocumentView`에 `class_code`를 더하는 승인도 **쓰지 않았다**:
  스킬이 문서 단위로 읽지 않고 집계 함수로 세므로 필요 없고, 생성물(`contracts/`, `contract.gen.ts`) 충돌만 늘기 때문이다. 문서 목록에 클래스 칸이 필요해지면 그때 더한다(`views.document_view`에 한 줄).
- D2. 결과(outcome)는 다음 라운드 payload에서 **유도**하는 값이라 SQL로 거를 수 없다. outcome 조건이 없으면 쪽(OFFSET·LIMIT)과 SQL 집계만 써서 상한이 없다.
  outcome 조건이 있으면 최신 결정부터 `skills.history_scan_reviews`건까지(200건씩 묶어) 따져 보고 넘으면 `complete=False`로 알린다(경고 TRUNCATED_RESULT, "N건 이상").
  이 설정 키는 이름을 그대로 두고 뜻을 "검토 건 수"에서 "결정 건수"로 바꿨으며 기본값을 200에서 1000으로 올렸다
  (`service.py`가 키 이름으로 `SkillContext`를 만들어서 이름을 바꾸면 금지 범위의 `service.py`를 건드려야 한다. 이름 변경은 통합 단계의 몫).
- D3. 시각 비교는 `created_at`(UTC ISO 초 단위 문자열)과 같은 형식의 경계 문자열을 쓴다(`review_activity.iso_bound`). PostgreSQL도 같은 형식이라 문자열 비교가 시간 순서와 같다.
- D4. 결정 행에 해당 검토 건이 없으면(review_task가 없는 행) 조회에서 빠진다(INNER JOIN). 계약 밖 행동(`class_assignment` 등)은 A-20처럼 뺀다.
- D5. 검토자 이름 목록은 `skills.filter_scan_rows`까지 읽는다(이름은 검토자 수만큼이라 작다).
- D6. 검토 대기 목록의 "클래스가 정해지지 않은 검토 대기 건수"(`_unclassified`)는 그대로 뒀다. 이제 `document_status_counts(unclassified=True)["in_review"]`로 한 번에 구할 수 있으니 다음 정리 때 합칠 수 있다.

## 시험
- 새 시험: `tests/unit/test_ops_activity.py`(SQLite, `tests/postgres/test_ops_contract_pg.py`의 MODULES에 넣어 PostgreSQL로도 돈다), `tests/unit/test_chat_source.py` 끝의 종단 시험.
- 기대값을 바꾼 시험과 이유:
  - `tests/unit/test_chat_skills_when.py`의 작업 내역 상한 시험 넷(`reads_history_only_for_reviews_updated_since…`, `history_cap…`, `document_scan_limit…`, `skips_missing_history…`·
    `delegates_to_review_history…`)은 훑기·건별 읽기 자체가 없어져 새 동작 시험으로 바꿨다. 이름 없는 검토자 문구는 "조회한 작업 내역에" → "작업 내역에".
  - `tests/unit/test_chat_skills_summary.py`: "문서 상태는 세지 않는다" 시험을 새 집계 시험으로 바꾸고 표 열·읽기 호출 집합에 `document_status_counts`를 넣었다.
  - `tests/unit/test_chat_source.py`: Protocol 메서드 수 17 → 20.
  - `tests/unit/test_chat_settings.py`·`tests/chat_fakes.py`: `history_scan_reviews` 기본값 200 → 1000.
- `tests/chat_fakes.py`의 `FakeChatReadSource`에 새 함수 셋의 메모리 구현을 더했다(`histories`의 항목을 결정 이력으로 보고 거른다).

## 남은 이슈
- PRD-chatbot(5·8절의 `history_scan_reviews` 설명과 `ChatReadSource` 목록)과 `KAN-110-chatbot-decisions.md`의 K15·K16-5·K17 "못 한다" 문장은 이 작업이 건드리지 못하는 문서라 고치지 않았다. 통합 단계에서 맞춘다.
- 계획 프롬프트(`chat_plan.md`, 금지 범위라 고치지 않았다) 규칙 17의 `work_summary` 설명(67행)이 "검토 대기 건수와 등록 부품 수"만 말한다. 이제 문서 처리 상태별 건수(처리 중·실패·등록 완료 등)도 정리하니
  "…와 문서 처리 상태별 건수"를 더하면 "볼트 처리 중·실패 몇 건" 질문이 이 스킬로 간다(프롬프트 본문을 바꾸면 `version`을 올려야 한다, versions.lock 시험). 규칙 16의 documents 설명("처리 상태")은 그대로 맞다.
- 분류 전에 멈춘 문서(업로드됨·처리 중·분류 전 실패)는 운영 DB에 클래스가 없어 클래스별로 못 센다. 클래스까지 세려면 선택지는 둘이다(승인 필요, 이 작업에서는 하지 않았다):
  1. `review_task`에 map_class 직후 `class_code`를 쓰는 갱신을 더한다: 스키마 변경은 없고(열은 있다) `map_class` 뒤에 쓰는 노드·서비스 변경이다. 분류는 처리 중 상태에서도 곧바로 보이지만
     노드 쓰기 키(`NODE_WRITES`·원칙 10)와 `interrupt()` 앞 부수 효과 규칙(원칙 8) 검토가 필요하다.
  2. 체크포인터를 읽어 계산: API 요청 스레드에서 체크포인터를 읽지 않는다는 원칙에 어긋나므로 권하지 않는다.
  분류 전에 멈춘 건은 대개 "처리 중"이나 "분류 전 실패"라 이 두 선택지가 필요한 정도는 사용자 판단이다.
