# KAN-110 챗봇 C0 계약·데이터 출처·보안 설계안

- 상태: **사용자 승인 전 설계 초안. 운영 코드 미구현**
- 기준 main: `73db6df`(계약 버전 5, CR-012 자동 분할 반영)
- 관련 문서:
  - [현재 챗봇 구현 설명](KAN-110-chatbot-current-implementation.md)
  - [정식 통합 계획](KAN-110-chatbot-integration.md)
  - [Jira KAN-110](https://hanhwa-academy-team-one.atlassian.net/browse/KAN-110)

## 1. 제안 결론

1차 정식 통합은 **사이트 안내와 읽기 조회만** 제공한다.

- 포함: 사이트 안내, 검토 대기·검토 건, 문서·분할 상태·다중 후보, 부품·속성 검색, 온톨로지 버전·제안 조회
- 제외: 승인·반려·수정·클래스 지정·재확인·업로드·분할 확인 같은 쓰기
- 제외: 자유 Cypher, 가상 날씨·보관 규칙, 가상 가격·협력사 비교
- 제외: 화면에서 모델 선택, 서버 대화 저장, 스트리밍 응답

응답은 답 문장만 돌려주지 않는다. 모든 사실·표에는 코드가 만든 `source_id`를 붙이고, 응답 최상단에 데이터 환경·상태·검증 수준을 구조화한다.
LLM은 데이터 출처를 만들거나 바꿀 수 없다.

현재 main API는 인증이 없고 127.0.0.1 로컬 실행을 전제로 Host·Origin을 검사한다. 따라서 1차 챗봇도 **기본 비활성·로컬 전용**으로 두고,
실제 사용자를 받는 배포는 인증·권한 설계가 들어오기 전에는 허용하지 않는다.

## 2. 승인이 필요한 결정

아래는 CLAUDE.md의 ‘멈추고 물어볼 것’에 해당한다. 이 문서 승인 뒤에만 구현한다.

| # | 결정 | 추천안 | 바뀌는 기준 |
|---|---|---|---|
| D1 | 챗봇 LLM 호출 | 전용 챗봇 service에서 `plan`과 근거 기반 `answer` 두 호출만 원칙 3의 예외로 허용 | CLAUDE.md, PRD, DECISIONS |
| D2 | API 계약 | `POST /api/v1/chat/ask`, 아래 `ChatAskIn`·`ChatAskOut` 추가 | `contracts.py`, 계약 버전 5 → 6 |
| D3 | 데이터 출처 계약 | `ChatSource`와 값별 `source_ids`를 필수로 두고, 합성 데이터 포함 여부와 출처 상세 표시를 분리한다 | 계약·웹 표시 |
| D4 | 의존성 경계 | 읽기 전용 `ChatReadSource`와 LLM 경계를 주입한다. 라우트에는 규칙을 두지 않는다 | 새 Protocol·ApiServices 조립 |
| D5 | 설정 | `chat.enabled=false`, `chat.data_environment=development`, 질문·대화·결과 상한을 설정에 둔다 | `settings.yaml`, `config.py` |
| D6 | 추적 | 실제 데이터 챗봇 LLM 호출은 기본적으로 LangSmith payload 추적을 끈다. 합성 평가만 전용 프로젝트에서 켠다 | 추적 정책·테스트 |
| D7 | 운영 노출 | 인증 도입 전에는 로컬 Host 이외 배포를 금지하고 쓰기 route를 만들지 않는다 | 배포 전제·위협 모델 |

## 3. 신뢰 경계

```mermaid
flowchart LR
    browser["브라우저<br/>신뢰하지 않는 질문·최근 대화"] --> guard["Host·Origin·Content-Type<br/>본문 크기 상한"]
    guard --> route[POST /api/v1/chat/ask]
    route --> service[chat service]

    service --> planner["계획 LLM<br/>구조화 출력"]
    service --> read["ChatReadSource<br/>읽기 전용"]
    read --> existing["기존 service·repo의<br/>서버 계산값"]
    service --> answer["답변 LLM<br/>facts와 표만"]

    existing --> provenance[코드가 출처 부착]
    planner --> service
    answer --> service
    provenance --> service
    service --> contract["ChatAskOut<br/>답·사실·표·출처·링크"]
    contract --> browser

    trace[LangSmith] -. 합성 평가에서만 payload 추적 .-> planner
    trace -. 합성 평가에서만 payload 추적 .-> answer
```

신뢰하지 않는 데이터는 다음과 같다.

- 현재 질문과 브라우저가 다시 보낸 최근 대화
- 문서 제목·파일 이름·원문에서 온 문자열
- 협력사 품번과 사용자가 수정한 속성 값
- LLM이 만든 route·입력값·답 문장
- 외부 API 응답

서버가 신뢰하는 것은 “문자열 내용”이 아니라 다음 경계다.

- Pydantic 계약과 길이·개수 상한을 통과한 요청
- 허용 목록에 있는 route·도구·입력 키
- 기존 service가 계산한 `allowed_actions`, `approve_blockers`, 상태·건수
- 코드가 만든 출처와 화면 링크

## 4. 1차 조회 범위

### 지원 route

```text
guide
review_queue
review_detail
review_history
documents
document_status
document_split
parts
part_detail
part_search
similar_parts
classes
ontology_versions
ontology_proposals
none
```

`document_split`은 CR-012의 다음 값을 읽어 설명한다.

- `plan_state`: 분할안 제안 또는 확정
- `candidate`: 현재 후보 정보
- `candidates`: 같은 문서의 후보 목록
- 분할안의 추천·대안·이유·허용 동작

허용 동작은 “현재 서버가 무엇을 허용하는지” 설명하는 읽기 데이터일 뿐이다. 챗봇이 분할 확인이나 다른 쓰기를 실행하지 않는다.

### 명시적으로 제외할 데이터

- 문서 원문 전체와 `/documents/{doc_id}/source/text`
- 원본 파일 바이트
- 자유 Cypher 결과
- 가상 가격·날씨·호환 관계
- 내부 체크포인트와 운영 DB 원시 행
- API 키·DB 주소·스택 트레이스

문서 상태와 검토 화면에 이미 필요한 짧은 파일 이름·속성 값·차단 사유는 조회할 수 있지만, 답에 필요한 필드만 투영한다.
기존 API의 전체 JSON을 `raw`로 챗봇 응답에 싣지 않는다.

## 5. 데이터 출처 계약

아래는 `contracts.py`에 넣을 제안 모양이다. 이름과 필드는 승인 전이며 아직 코드가 아니다.

```python
ChatDataKind = Literal[
    "registry_state",     # 검토·문서·작업 상태
    "part_master",       # 등록 부품·클래스·온톨로지
    "human_guide",       # 사람이 검토한 안내 문장
    "system_policy",     # 지원 범위·거절·오류처럼 코드가 정한 정책 문장
    "external_service",  # 1차에서는 사용하지 않음
]

ChatEnvironment = Literal["development", "evaluation", "production"]
ChatDataStatus = Literal[
    "operational",       # 현재 환경에서 service가 계산한 상태
    "seed",              # seed로 적재한 기준 데이터
    "imported",          # 외부에서 들여온 데이터
    "sample",            # 시험·데모 샘플
    "synthetic",         # 사람이 만든 가상 관측·규칙
    "human_reviewed",    # 사람이 검토한 정적 안내
    "external_live",     # 외부 서비스의 현재 응답
]

ChatVerification = Literal[
    "server_authoritative",  # 기존 서버가 계산한 값
    "human_reviewed",        # 사람이 검토한 안내
    "external_unverified",   # 외부 서비스 응답
    "synthetic",             # 의도적으로 만든 가상 값
]

class ChatSource(ContractModel):
    source_id: str
    kind: ChatDataKind
    environment: ChatEnvironment
    status: ChatDataStatus
    verification: ChatVerification
    label: str
    virtual: bool
    warning: str | None
    observed_at: str | None  # 조회 시각. 정적 안내·정책이면 null
    reference: str | None    # API 종류, 안내 기준 커밋 등 서버가 만든 식별자
```

규칙은 다음과 같다.

- `source_id`는 서버 코드가 고정 목록과 조회 경로로 만든다. LLM 문자열을 사용하지 않는다.
- `status == "synthetic"`이면 `virtual`은 반드시 `true`다.
- `environment != "production"`이면 응답 최상단에 운영 판단용이 아니라는 경고를 붙인다.
- `seed`는 무조건 가상이라고 단정하지 않는다. 환경과 함께 표시한다.
- `human_reviewed`는 현재값을 자동 보장하지 않는다. 안내의 기준 커밋 또는 검토일을 함께 관리한다.
- 범위 밖·모호함·오류처럼 데이터 조회 없이 코드가 만든 답은 `system_policy` 출처를 사용한다.
- 출처가 하나도 없는 사실·표 셀은 계약 검증에서 거절한다.

### 값과 출처 연결

```python
ChatScalar = str | float | bool | None

class ChatCell(ContractModel):
    value: ChatScalar
    source_ids: list[str] = Field(min_length=1)

class ChatFact(ContractModel):
    label: str
    value: ChatCell

class ChatTable(ContractModel):
    title: str
    columns: list[str]
    rows: list[dict[str, ChatCell]]
    truncated: bool
```

답 문장 전체에도 `answer_source_ids`를 둔다. UI는 답·사실·표에 같은 출처 배지를 표시할 수 있다.
표 셀 단위 출처가 같으면 서버가 응답 직렬화 전에 같은 `source_ids`를 반복해서 채운다. 전송량보다 출처 누락 방지가 우선이다.
validator는 `columns`와 각 행의 키가 같은지, 모든 `source_ids`가 응답의 `sources`에 실제로 존재하는지 검사한다.

## 6. 요청 계약

```python
ChatRoute = Literal[
    "guide", "review_queue", "review_detail", "review_history",
    "documents", "document_status", "document_split",
    "parts", "part_detail", "part_search", "similar_parts", "classes",
    "ontology_versions", "ontology_proposals", "none",
]

ChatReferenceKind = Literal["part", "review", "document", "proposal", "ontology_version"]

class ChatReference(ContractModel):
    kind: ChatReferenceKind
    value: str

class ChatTurnIn(ContractModel):
    question: str = Field(min_length=1, max_length=300)
    route: ChatRoute
    references: list[ChatReference] = Field(max_length=50)

class ChatAskIn(ContractModel):
    question: str = Field(min_length=1, max_length=300)
    history: list[ChatTurnIn] = Field(default_factory=list, max_length=3)
    include_synthetic: bool = False
```

현재 프로토타입과 달라지는 점:

- 브라우저가 모델 이름을 고르지 않는다. 서버 설정만 사용한다.
- 앞 답 문장, `reason`, 임의 `params`, Cypher, 원시 결과 행을 다시 받지 않는다.
- 최근 대화에는 질문·route·서버가 발행한 참조값만 받는다.
- 참조값은 사용할 때 현재 저장소에서 다시 조회·검사한다.
- 질문과 최근 질문은 프롬프트에서 JSON 데이터로 넣고 지시로 해석하지 않게 한다.
- `include_synthetic=false`가 기본이다. 개발·평가·발표 환경에서만 서버 설정이 허용한 합성 데이터 원천을 조회 범위에 넣을 수 있다.
- 운영 환경은 요청값만 믿지 않는다. 합성 데이터 원천이 비활성이라면 `include_synthetic=true`여도 사용하지 않고 명시적인 경고 또는 오류로 답한다.

요청 본문 상한은 `POST /api/v1/chat/ask`에 **32 KiB**를 제안한다. 의미 상한을 먼저 계산한 뒤 여유를 둔 값이며,
`settings.yaml api.body_limit.routes`에 명시한다.

## 7. 응답 계약

```python
class ChatLink(ContractModel):
    label: str
    href: str

class ChatWarning(ContractModel):
    code: Literal[
        "NON_PRODUCTION_DATA",
        "SYNTHETIC_DATA",
        "STALE_GUIDE",
        "TRUNCATED_RESULT",
    ]
    message: str

class ChatAskOut(ContractModel):
    answer: str
    answer_source_ids: list[str] = Field(min_length=1)
    route: ChatRoute
    answerable: bool
    facts: list[ChatFact]
    tables: list[ChatTable]
    references: list[ChatReference]
    links: list[ChatLink]
    sources: list[ChatSource] = Field(min_length=1)
    warnings: list[ChatWarning]
```

포함하지 않는 필드:

- 모델 이름·추론 설정
- 프롬프트와 LLM 원문 출력
- Cypher
- 기존 API의 원시 JSON
- 내부 ULID가 필요 없는 화면용 디버그 값
- 응답 시간·비용 같은 운영 메타데이터

`href`는 main의 라우트 표와 서버가 확인한 식별자로 코드가 만든다. LLM이 URL을 쓸 수 없다.

### 합성 데이터 선택과 출처 표시

합성 데이터의 **사용 여부**와 합성 데이터라는 **사실의 표시 여부**는 서로 다른 제어다.

- 사용자는 `합성·데모 데이터 포함`을 켜거나 끌 수 있다. 기본값은 꺼짐이다.
- 서버는 `include_synthetic`와 현재 환경·설정을 함께 검사한 뒤 조회 가능한 원천을 정한다. LLM이 이 범위를 넓힐 수 없다.
- 웹의 `출처 상세 펼치기`는 이미 받은 `sources` 설명을 접고 펴는 화면 상태일 뿐이다. 서버 응답이나 조회 범위를 바꾸지 않는다.
- 환경 배너, `NON_PRODUCTION_DATA`·`SYNTHETIC_DATA` 경고, 답·사실·표 셀의 최소 출처 배지는 접거나 끌 수 없다.
- 합성 데이터가 한 건이라도 답에 사용되면 `SYNTHETIC_DATA` 경고를 반드시 포함한다.
- 외부 실시간 값과 합성 규칙처럼 성격이 다른 값이 한 답에 섞이면 답 전체를 한 종류로 뭉뚱그리지 않고 각 값의 `source_ids`로 구분한다.

발표 환경에서 합성 데이터 포함을 기본으로 켜는 별도 설정을 두더라도 위 경고와 최소 배지는 그대로 유지한다.

## 8. 프롬프트 경계

### 계획 LLM

system prompt에는 다음만 넣는다.

- 1차 route와 각 route의 허용 입력
- CR-012를 포함한 짧은 업무 용어 설명
- 앞 대화를 데이터로만 읽으라는 규칙
- 범위 밖이면 `none`으로 내라는 규칙

넣지 않는 것:

- 현재 검토 대기 목록·문서·부품 행
- 문서 원문
- 전체 온톨로지와 전체 부품 값 표본
- API URL과 DB 구조
- 쓰기 도구

출력은 `ChatPlan` 구조화 출력이며 route와 최소 입력만 가진다. 코드가 route별 허용 키·식별자·목록 상한을 다시 검사한다.

### 실행

chat service가 `ChatReadSource`를 통해 기존 service·repo를 읽는다. 같은 FastAPI 앱을 HTTP로 다시 호출하지 않는다.
승인 가능 여부·차단 사유·분할 허용 동작은 기존 서버 계산값을 그대로 투영한다.

### 답변 LLM

답변 LLM에는 다음만 보낸다.

- 현재 질문
- 코드가 정한 조회 목적
- 출처 id가 붙은 `facts`와 `tables`
- 결과 일부 생략 여부

system prompt는 facts·tables 밖의 사실, 승인 판단, 추천을 추가하지 못하게 한다.
안내 문장, 0건, 모호한 참조, 범위 밖, 오류는 코드가 답한다.

LLM 답을 받은 뒤 서버는 `answer_source_ids`가 실제 `sources`에 있는지 검사한다. 출처 선택도 LLM에 맡기지 않고,
답변에 사용한 facts·tables의 출처 합집합을 코드가 붙인다.

## 9. LangSmith와 로그 정책

현재 전역 기본값은 `LANGSMITH_TRACING=false`지만 개발 `.env.example`은 true를 안내한다. 챗봇은 실제 질문과 조회 행을 LLM에 보내므로
전역 추적 설정을 그대로 따르는 것만으로는 부족하다.

추천 정책:

- 운영·개발 실제 데이터 챗봇 호출: LLM prompt·response payload 추적 비활성
- 합성 평가: 전용 프로젝트에서만 payload 추적 활성
- 운영 메타데이터: route, 성공·실패, 행 수, 지연, 모델 설정 버전만 기록
- 기록 금지: 질문 원문, 최근 대화, 파일 이름, 품번·검토 번호·문서 번호, facts·tables, LLM 답 원문
- 예외 로그: 오류 종류와 고정 오류 코드만 기록하고 요청·결과 본문을 넣지 않음

구현 완료 기준에는 “추적이 꺼진 호출이 실제로 LangSmith에 payload를 남기지 않는다”는 통합 확인을 포함한다.

## 10. 현재 인증 부재와 운영 제한

현재 main API는 인증·사용자별 권한이 없다. `RequestGuardMiddleware`는 다음만 막는다.

- 허용하지 않은 Host
- 허용하지 않은 브라우저 Origin의 쓰기 요청
- 틀린 Content-Type

이는 DNS rebinding·교차 사이트 쓰기 방어이지 사용자 인증이 아니다. Origin이 없는 curl·CLI 요청은 통과하며,
읽기 요청은 사용자별 데이터 범위를 나누지 않는다.

따라서 1차 챗봇의 안전 조건은 다음과 같다.

- `chat.enabled=false`가 기본값
- 로컬 개발 환경에서만 명시적으로 활성화
- 읽기 전용 route만 제공
- 문서 원문·파일 바이트 제외
- 외부 주소로 바인딩하거나 실제 사용자를 받기 전에 인증·권한 CR을 별도로 승인

인증이 들어오면 `ChatReadSource`는 현재 사용자의 권한 범위를 필수 입력으로 받아야 한다. 그 전에는 권한이 있는 것처럼 답하지 않는다.

## 11. 오류 계약

기존 `ApiError` 모양을 유지한다.

| HTTP | 코드 | 의미 |
|---:|---|---|
| 400 | `CHAT_DISABLED` | 설정에서 챗봇이 꺼져 있음 |
| 404 | `CHAT_REFERENCE_NOT_FOUND` | 앞 대화가 가리킨 대상이 현재 없음 |
| 409 | `CHAT_REFERENCE_AMBIGUOUS` | 파일 이름 등으로 여러 대상이 걸림 |
| 422 | `INVALID_REQUEST` | 질문·대화·route 입력이 계약과 다름 |
| 429 | `CHAT_BUSY` | 챗봇 동시 실행 상한 초과 |
| 502 | `CHAT_MODEL_ERROR` | 구조화 계획·답변 호출 실패 |
| 503 | `CHAT_SOURCE_UNAVAILABLE` | 읽기 저장소·외부 의존성 사용 불가 |

없는 데이터를 비슷한 값으로 바꿔 답하지 않는다. 0건은 “정말 없음”과 “질문 조건이 잘못됨”을 구분할 근거가 없으면 단정하지 않는다.

## 12. 위협과 시험

| 위험 | 방어 | 필수 시험 |
|---|---|---|
| 질문·최근 대화의 프롬프트 주입 | JSON 데이터 블록, 최소 history 계약, route 허용 목록 | 이전 질문에 system 지시를 넣어도 도구 범위가 바뀌지 않음 |
| LLM이 출처를 꾸밈 | 출처는 코드가 부착, 모든 셀에 source id 필수 | 없는 source id·출처 없는 셀 직렬화 거절 |
| 샘플을 운영 데이터로 오해 | environment·status·warning 필수 | development 응답에 경고가 항상 존재 |
| 문서 원문 유출 | 1차 route에서 원문 API 제외 | 원문 질문이 `none` 또는 안전한 화면 링크만 반환 |
| 다른 사이트의 호출 | 기존 Host·Origin·Content-Type 검사 | 허용하지 않은 Origin의 POST 403 |
| 인증 없는 외부 노출 | 기본 비활성·로컬 한정 | 기본 설정에서 `CHAT_DISABLED` |
| 과도한 질문·대화 | Pydantic 상한·32 KiB 본문 상한·동시 실행 게이트 | 문자·턴·참조·본문 상한 경계 시험 |
| LLM 환각 | facts·tables만 전달, 0건·오류 코드 답 | 행에 없는 품번·승인 가능 여부를 답하지 않음 |
| 악성 링크 | 서버 라우트 표로만 생성 | `javascript:`·외부 URL 생성 불가 |
| trace·로그 유출 | 실제 payload 추적 중지, 본문 로그 금지 | 가짜 민감 문자열이 trace·로그에 없음 |

## 13. 구현 순서

### C0a. 결정 반영

- 이 문서 D1~D7 승인
- CLAUDE.md 원칙 3의 좁은 예외 기록
- PRD·DECISIONS에 범위·추적·운영 제한 기록

### C0b. 계약

- `contracts.py`에 위 모델 추가
- 계약 버전 6으로 올림
- 계약 예시 추가 후 JSON Schema와 TypeScript 재생성
- 출처 참조 무결성·환경 경고 validator 시험

### U1. 출처와 읽기 service

- `ChatReadSource`와 가짜 구현
- 기존 service 결과를 chat facts·tables로 투영
- CR-012 다중 후보·분할 상태 포함
- 원시 API 응답·문서 원문 제외 시험

### U2. 계획·답변 service

- 구조화 `ChatPlan`
- prompt version과 본문 잠금
- route별 입력 검사와 한 번의 제한된 재시도
- 실제 데이터 호출의 tracing 비활성 확인

### U3. API

- `POST /api/v1/chat/ask`
- 32 KiB 본문 상한과 동시 실행 게이트
- 오류 계약·request guard 통합 시험

### U4. React 화면

- 기존 React 안에 답·사실·표·링크 표시
- `합성·데모 데이터 포함` 토글과 `출처 상세 펼치기`를 별도 제어로 제공
- 환경 배너, `warnings`, 답·사실·표 셀의 최소 출처 배지는 항상 표시
- 상세 출처 설명은 접을 수 있지만 합성·비운영 데이터라는 사실은 숨길 수 없음
- 화면은 서버가 준 출처·권한·경고만 그림

### U5. 평가

- 기존 사이트 질문 54개와 이어 묻기 12개를 1차 범위에 맞게 정리
- 최신 main의 문서 분할·다중 후보 질문 추가
- 합성 데이터 기본 제외·명시적 포함과 개발·운영 환경 제한 시험
- 상세 출처를 접어도 환경 경고·최소 출처 배지가 남는 React 회귀 시험
- 실제 업무 데이터 없이 합성 평가로 LangSmith 품질·비용 비교

## 14. 승인 체크리스트

구현을 시작하려면 다음을 명시적으로 확인한다.

- [ ] D1: 챗봇 service의 계획·답변 LLM 호출을 원칙 3의 예외로 허용
- [ ] D2: `POST /api/v1/chat/ask`와 계약 버전 6 변경 승인
- [ ] D3: 셀 단위 출처, 합성 데이터 선택, 숨길 수 없는 환경 경고·최소 배지 계약 승인
- [ ] D4: 새 읽기 Protocol과 ApiServices 조립 변경 승인
- [ ] D5: `settings.yaml`의 `chat` 설정과 32 KiB 본문 상한 승인
- [ ] D6: 실제 데이터 챗봇 payload 추적 기본 비활성 승인
- [ ] D7: 인증 전 로컬·읽기 전용·기본 비활성 제한 승인

승인 전에는 문서와 시험 계획만 유지하고 `src/`, `contracts.py`, `settings.yaml`, 웹 코드를 바꾸지 않는다.
