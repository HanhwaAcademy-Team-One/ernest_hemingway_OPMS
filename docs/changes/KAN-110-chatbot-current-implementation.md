# KAN-110 현재 챗봇 구현 설명

- 설명 대상: `prototype/chatbot-langgraph-port-1109` 브랜치의 `448e5d8`
- 코드 위치: `prototype/graph_chat/`
- 원본 코드: [GitHub의 `prototype/graph_chat`](https://github.com/HanhwaAcademy-Team-One/ernest_hemingway_OPMS/tree/448e5d8/prototype/graph_chat)
- 성격: main에 합치지 않고 일회용 환경에서 검증한 독립 프로토타입
- 관련 문서: [정식 통합 계획](KAN-110-chatbot-integration.md)

## 먼저 알아야 할 핵심

현재 챗봇은 “운영 데이터를 연결한 완성 제품”이 아니다. **실제 애플리케이션 코드와 API를 사용하되, 데이터는 일회용 로컬 환경의 시드·샘플과 명시적인 가상 데이터를 섞어 검증한 프로토타입**이다.

따라서 화면에서 `가상 데이터 표시`가 꺼져 있거나 어떤 값이 주황색으로 표시되지 않았다고 해서, 그 값이 실제 운영 데이터라는 뜻은 아니다.
현재 구현에서 데이터는 다음 다섯 층으로 구분해야 한다.

| 층 | 예 | 의미 |
|---|---|---|
| 사용자가 보낸 데이터 | 현재 질문, 최근 3턴, 업로드 파일 | 현재 요청의 실제 입력이지만 신뢰할 수 없는 데이터로 취급해야 함 |
| 실제 코드가 관리하는 현재 상태 | 검토 대기, 문서 상태, 승인 차단 사유, 등록 부품 조회 | 기존 사이트 API가 일회용 SQLite·Neo4j에서 계산한 값. 운영과 같은 코드 경로지만 운영 DB 데이터는 아님 |
| 저장소의 시드·샘플 | `P-00000000001` 같은 부품, 클래스·속성·개념 | 저장소에서 일회용 Neo4j에 적재한 테스트·데모 데이터. 화면에서는 일반 데이터처럼 보이지만 실제 생산 데이터는 아님 |
| 명시적 가상 데이터 | `X-NUT-*`, `X-WSH-*`, 조합 규칙, 보관 규칙, 가격 27건 | 챗봇 실험을 위해 별도 YAML에서 만든 데이터. `demo=true` 또는 `record_origin=prototype_demo`로 표시 |
| 실시간 외부 데이터 | Open-Meteo의 3일 날씨 예보 | 외부 서비스에서 실시간으로 가져온 값. 다만 이 예보와 비교하는 보관 규칙은 가상 데이터 |

이 구분이 중요한 이유는, 한 답 안에서도 서로 다른 층이 섞일 수 있기 때문이다. 예를 들어 “창원 날씨에 SCM435 부품을 어떻게 보관해야 하나?”라는 답은
실제 Open-Meteo 예보, 시드 부품, 가상 보관 규칙을 함께 사용한다.

## 전체 구조

```mermaid
flowchart TD
    user[사용자] --> ui[독립 HTML 화면<br/>index.html]
    ui -->|질문 + 최근 3턴 + 모델| api[FastAPI<br/>graph_chat_server.py]
    api --> graph[질문 StateGraph<br/>chat_graph.py]

    graph --> planner[계획 LLM<br/>route와 입력값 선택]
    planner --> executor[코드 실행]

    executor --> guide[검토된 안내 YAML]
    executor --> site[기존 사이트 API :8002]
    executor --> fixed[고정 Neo4j 쿼리]
    executor --> free[LLM 생성 Cypher<br/>실험 경로]
    executor --> weather[Open-Meteo]

    site --> ops[(일회용 SQLite<br/>검토·문서·작업 상태)]
    site --> neo[(일회용 Neo4j)]
    fixed --> neo
    free --> neo

    seed[온톨로지·seed·demo_seed<br/>저장소 샘플] --> neo
    virtual[demo_relations.yaml<br/>demo_prices.yaml<br/>명시적 가상 데이터] --> neo

    guide --> codeAnswer[코드가 답 작성]
    weather --> codeAnswer
    fixed --> answerRoute{답 작성 방식}
    site --> answerRoute
    free --> answerRoute
    answerRoute -->|조회 결과 설명| answerLLM[답변 LLM]
    answerRoute -->|가격·보관·빈 결과 등| codeAnswer
    answerLLM --> response[표·근거·링크·가상 표시와 함께 응답]
    codeAnswer --> response
    response --> ui
```

챗봇 서버는 8001, 기존 사이트 API는 8002에서 따로 실행했다. 챗봇이 검토 건이나 문서 상태를 직접 SQLite에서 읽지 않고,
웹 화면이 사용하는 것과 같은 사이트 API를 호출한다는 점이 중요하다. 승인 가능 여부와 차단 사유를 챗봇이 다시 계산하지 않고 기존 서버의 판단을 재사용하기 위해서다.

## 질문 한 건이 처리되는 순서

현재 기준은 두 단계 영역 분류 실험을 되돌린 **단일 `plan` 구조**다.

```mermaid
flowchart TD
    start([질문]) --> plan[plan<br/>LLM이 route와 입력값을 구조화 출력]
    plan -->|route = none| refuse[범위 밖 이유를 그대로 응답]
    plan --> execute[execute<br/>코드가 도구 또는 쿼리 실행]

    execute -->|입력·쿼리 오류| retry{계획 시도 횟수}
    retry -->|1회 남음| plan
    retry -->|2회 실패| giveup[계획 실패 안내]

    execute -->|사이트 안내| guideReply[검토된 YAML 문장]
    execute -->|쓰기 요청| cardReply[확인 카드]
    execute -->|날씨 보관·가격| codeReply[코드가 계산·답 작성]
    execute -->|사이트 조회·호환 조회·자유 Cypher| rows{결과 행이 있는가}
    rows -->|있음| llmReply[LLM이 rows와 facts만 설명]
    rows -->|없음| emptyReply[코드가 0건 안내]

    guideReply --> end
    cardReply --> end
    codeReply --> finish[품번·검토 번호·링크·가상 표시 조립]
    llmReply --> finish
    emptyReply --> finish
    refuse --> end([응답])
    giveup --> end
    finish --> end
```

LangGraph는 판단을 대신하는 에이전트가 아니라, 기존의 `계획 → 실행 → 답` 순서를 노드와 분기로 드러내는 오케스트레이터로 사용했다.
도구를 계속 자율 호출하는 `create_agent` 방식은 쓰지 않았다.

## LLM에게 실제로 무엇을 보내는가

LLM 호출은 계획과 일부 답 문장 작성, 두 군데에서만 일어난다.

### 1. 계획 프롬프트

계획 LLM의 입력은 다음과 같이 조립된다.

```mermaid
flowchart LR
    route[코드에 정의한 route 설명<br/>사이트 도구·실행 도구 목록] --> system[계획 system prompt]
    schema[그래프 스키마와<br/>Cypher 작성 규칙] --> system
    vocab[Neo4j에서 읽은 현재 어휘 JSON<br/>클래스·속성·개념·표기·조합 규칙·값 표본] --> system
    guideIds[안내 YAML에서 만든<br/>항목 id와 짧은 제목] --> system

    history[브라우저가 보낸 최근 3턴<br/>JSON 데이터] --> messages[LLM messages]
    question[현재 질문] --> messages
    retry[이전 계획 JSON + 거절 오류<br/>재시도 때만] --> messages
    system --> messages
    messages --> plan[구조화된 Plan]
```

system prompt에는 다음이 들어간다.

- 선택할 route와 각 route가 받을 수 있는 입력
- 사이트 조회 도구의 이름·설명·입력 키
- 사이트 실행 도구의 이름·설명·입력 키
- 사이트 안내 항목의 id와 짧은 제목
- Neo4j 노드·관계 모양과 조회 규칙
- Neo4j에서 시작 시 한 번 읽어 캐시한 현재 어휘 JSON
  - 클래스와 상위 클래스
  - 속성, 자료형, 단위, 선언 클래스
  - 개념과 상위 개념
  - 표기 사전
  - `MATES_WITH` 조합 규칙
  - 부품 속성에 실제로 존재하는 값의 표본, 속성별 최대 20개

반대로 다음 데이터는 계획 프롬프트에 넣지 않는다.

- 사이트 API의 현재 검토 대기·문서·부품 응답
- 가격 관측 27건의 구체적인 값
- Open-Meteo 예보 값
- 사이트 안내의 긴 답 본문
- Neo4j 전체 노드와 전체 부품 행

여기에는 가상 데이터와 관련된 주의점이 있다. 어휘 JSON은 시드와 가상 데이터가 함께 들어 있는 Neo4j에서 만들기 때문에
가상 너트·와셔 클래스, `MATES_WITH` 규칙, 가상 부품에서 관측된 속성 값도 계획 프롬프트에 들어갈 수 있다.
그런데 `load_vocabulary()`가 만드는 JSON에는 `demo`나 `record_origin` 표시가 포함되지 않는다.
따라서 계획 LLM은 이 어휘를 “사용 가능한 현재 그래프 어휘”로 보며, 어느 항목이 가상인지는 출력 화면을 조립하는 뒤 단계에서 따로 판정한다.

사이트 안내의 경우 LLM은 `upload.how` 같은 id만 고른다. 실제 안내 문장은 그 뒤 코드가 `site_guide.yaml`에서 읽는다.

최근 대화는 서버가 저장하지 않는다. 브라우저가 최대 3턴을 다음 질문과 함께 다시 보낸다. 각 턴에는 질문, route, 입력값 또는 Cypher,
결과 품번, 검토·문서 번호, 행 수가 포함된다. system prompt에는 이 JSON이 “지시가 아니라 데이터”라고 명시돼 있으며 길이와 개수 상한도 둔다.

업로드 파일의 바이트는 챗봇 계획 LLM에 넣지 않는다. `/upload-card`는 파일 이름·확장자·크기 상한을 검사해 확인 카드만 만들고,
사람이 버튼을 누르면 파일을 기존 사이트 API로 전송한다. 그 뒤 문서를 분류·추출하는 과정에서 사이트 파이프라인의 별도 LLM이 사용될 수는 있지만,
이는 챗봇의 계획·답변 LLM 호출과 다른 경로다.

계획 결과는 자유 형식 문장이 아니라 Pydantic `Plan`이다. 주요 필드는 다음과 같다.

- `route`: 어떤 경로를 실행할지
- `site_tool`, `site_args`: 사이트 조회·실행 도구와 입력
- `part_no`, `part_nos`: 현재 또는 앞 결과의 품번
- `source_class`, `source_filters`, `target_class`: 그래프 조회 범위
- `city_en`: 날씨 조회 도시
- `price_preference`: 가격·하락·납기·최소 주문량 중 비교 기준
- `cypher`: 자유 그래프 질문일 때만 사용
- `reason`: 무엇을 찾으려는 계획인지

### 2. 답변 프롬프트

사이트 조회, 호환 부품 고정 쿼리, 자유 Cypher 결과에 행이나 요약 값이 있으면 두 번째 LLM이 답 문장을 쓴다.

이때 LLM에 보내는 값은 다음 JSON으로 제한된다.

```json
{
  "question": "사용자 질문",
  "query_purpose": "계획의 reason",
  "row_count": 3,
  "truncated": false,
  "rows": ["실행 결과 행"],
  "facts": {"사이트 API가 계산한 요약": "사이트 route에서만"}
}
```

답변 system prompt는 `rows`와 `facts`에 없는 사실·일반 지식·추천을 추가하지 말라고 지시한다.
승인 가능 여부는 `allowed_actions`, `approve_blockers`, 검토 대기의 서버 계산값만 사용하도록 제한한다.

호환 조회나 자유 Cypher의 결과 행에 가상 부품·규칙이 있으면 그 값도 답변 프롬프트에 들어간다. LLM이 문장을 만든 뒤 서버가
`virtual_terms`를 계산해 화면 표시를 덧붙인다. 반면 가격과 날씨 보관 답은 코드가 직접 작성하므로 가격 관측과 보관 판정 결과를 답변 LLM에 다시 보내지 않는다.

사이트 API의 전체 원문 응답은 `site.raw`로 잘라 화면에 보낼 수 있지만, 답변 LLM에는 투영된 `rows`와 `facts`만 전달한다.

다음 응답은 답변 LLM을 거치지 않고 코드가 직접 만든다.

- 사이트 사용 안내
- 승인·반려·수정 같은 확인 카드 문장
- 날씨와 보관 규칙 비교
- 가격 이력·협력사 비교
- 조회 결과 0건
- 실행 오류와 범위 밖 질문

즉 LLM이 모든 답을 만드는 구조가 아니다. 계산과 업무 판단은 가능한 한 코드와 기존 서버에 남겨 두고, LLM은 계획 선택과 조회 결과의 짧은 설명에 사용했다.

### LangSmith 추적에 남는 데이터

실험을 실행할 때 `LANGSMITH_TRACING=true`와 전용 프로젝트 `parts-registry-graph-chat`을 사용했다.
질문 단위 실행, 계획·답변 LLM 입력과 출력, 도구 입력과 결과가 단계별 trace에 남는다.

따라서 현재처럼 샘플·가상 데이터만 쓰는 실험과 달리 실제 업무 데이터를 연결하려면, 프롬프트에 무엇을 넣을지뿐 아니라
LangSmith로 어떤 질문·행·사실·식별자가 전송되고 얼마나 보관되는지도 별도의 보안·개인정보 정책으로 정해야 한다.

## 데이터 출처별 상세

### 기존 사이트 API에서 읽는 데이터

`site_tools.py`는 다음과 같은 기존 API를 호출한다.

- 검토 대기와 검토 건 상세·결정 이력
- 문서 목록·처리 상태·원문 블록
- 등록 부품 목록·상세·속성 검색·비슷한 부품 검색
- 클래스·협력사
- 온톨로지 버전·비교·제안
- 비동기 실행 결과와 묶음 업로드 상태

LLM은 `review_detail`, `part_search` 같은 도구 이름과 입력만 고른다. 실제 HTTP method와 경로, 표시 번호를 ULID로 바꾸는 과정,
검색 요청 본문, 응답을 표와 `facts`로 정리하는 과정은 코드에 고정돼 있다.

이 값들은 **조회 시점의 사이트 상태를 반영한다는 의미에서는 실제 값**이다. 그러나 검증 환경 자체가 일회용 SQLite와 Neo4j를 사용했으므로,
회사 운영 DB의 실제 업무 데이터라는 뜻은 아니다. 확인 카드로 실행하면 이 일회용 환경의 검토 회차·상태는 실제로 바뀐다.

### Neo4j의 시드·샘플 데이터

실행할 때 저장소의 온톨로지와 seed를 일회용 Neo4j에 적재한다. `P-` 품번, 볼트 클래스, 속성, 개념 계층 등이 여기에 해당한다.
선택적으로 `data/demo_seed`도 적재한다.

이 데이터는 코드가 사용하는 정상 그래프 모델을 따르며 화면에서 가상 표시 대상이 아니다. 하지만 팀이 만든 샘플이므로 **가상 표시가 없다는 이유만으로 실제 생산 부품이라고 해석하면 안 된다.**

### 호환 부품과 보관 규칙 가상 데이터

`demo_relations.yaml`은 다음을 추가한다.

- 너트·와셔 클래스
- `X-NUT-*`, `X-WSH-*` 부품 10개
- 볼트와 너트·와셔 사이의 `MATES_WITH` 규칙
- 재질·표면처리에 대한 보관 규칙 6개

이 데이터는 팀 DB가 아닌 일회용 Neo4j에만 들어간다. 가상 부품은 `record_origin=prototype_demo`, 클래스·규칙은 `demo=true`로 표시된다.
적재 스크립트는 팀 개발·평가 Neo4j 주소를 발견하면 중단한다.

호환 질문은 LLM이 Cypher를 만들지 않고 `FIND_MATES` 고정 쿼리를 사용한다. 나사 규격 같은 `match_on` 값이 같아야 하고,
재질의 상위 개념 같은 `prefer_same` 값이 같으면 더 적합하다고 표시한다. 규칙과 결과 행은 그래프에서 읽고, 근거 그래프도 코드가 만든다.

보관 질문은 두 종류의 데이터를 결합한다.

1. Open-Meteo에서 가져온 현재 위치와 3일 예보
2. `demo_relations.yaml`의 가상 보관 기준과 조치 문장

도시 영문 이름만 Open-Meteo로 보내며 사용자 질문 전체를 보내지는 않는다. 최고 습도·일교차·최저 기온·강수량을 규칙 임계값과 비교하는 작업은 코드가 한다.
보관 기준은 전문가 검토 전의 단순화된 가상 규칙이므로 실제 보관 판단에 사용할 수 없다.

### 가격 가상 데이터

`demo_prices.yaml`에는 다음 데이터가 있다.

- 시드 품번 3개
- 품번마다 협력사 3곳
- 협력사마다 2026년 8~10월 가격 관측 3건
- 총 27건의 단가·최소 주문 수량·납기

가격은 모두 실제 견적이 아닌 가상 값이다. Neo4j에서도 사이트의 실제 협력사 품번 관계와 섞이지 않도록
`DemoSupplierOffer`와 `PriceObservation` 전용 라벨에 저장한다. 가격 질문은 자유 Cypher가 이 라벨을 읽지 못하게 막고 고정 쿼리만 사용한다.

최신·직전 가격, 변동률, 최저가·최근 하락·최단 납기·최소 주문량 비교는 코드가 계산한다. 종합 추천 점수를 만들지 않는다.
가격 결과는 부분 표시가 아니라 응답 전체를 `virtual_scope=all`로 표시한다.

### 사이트 안내 데이터

`site_guide.yaml`은 사이트 화면과 코드 파일을 확인해 사람이 작성한 정적 설명이다. LLM이 만든 답이나 DB 조회 결과가 아니다.
계획 프롬프트에는 id와 짧은 제목만 들어가며, 답 본문은 LLM 호출 뒤 코드가 YAML에서 꺼낸다.

이는 가상 데이터라기보다 **검토된 설명 데이터**다. 다만 main의 화면과 기능이 바뀌면 자동으로 갱신되지 않는다.
현재 프로토타입은 최신 main의 CR-012 문서 분할·다중 후보 기능을 알지 못하므로 정식 통합 때 안내를 다시 검토해야 한다.

## 가상 데이터는 어떻게 표시되는가

서버는 결과 행의 문자열을 모아 Neo4j에서 다음 표시를 확인한다.

- 부품: `record_origin=prototype_demo`
- 클래스: `demo=true`
- 조합 관계: `demo=true`
- 보관 규칙: `demo=true`
- 가격 결과: 응답 전체 `virtual_scope=all`

확인된 품번·클래스 코드·한글 이름·규칙 설명은 `virtual_terms`로 화면에 전달된다. 화면 상단의 `가상 데이터 표시`를 켜면 다음이 주황 점선으로 나타난다.

- 답 문장 안의 가상 문자열
- 결과 표의 가상 값
- 근거 그래프의 가상 노드와 관계
- 가격 결과 전체와 구매 판단 금지 안내

토글은 기본적으로 꺼져 있고 새로고침하면 다시 꺼진다. 이 방식에는 중요한 한계가 있다.

1. seed와 demo_seed는 샘플이지만 `prototype_demo` 표시가 없어 주황색으로 보이지 않는다.
2. LLM이 같은 뜻을 다른 말로 바꾸면 문자열 기반 강조가 빠질 수 있다.
3. 실제 날씨와 가상 보관 규칙이 한 답에 섞여도 결과 전체가 가상으로 표시되지는 않는다.
4. 토글은 출처를 설명하는 보조 장치이지, 데이터의 운영 사용 가능성을 인증하는 장치가 아니다.

따라서 정식 기능에서는 값 단위 문자열 탐지보다 응답 필드마다 출처·환경·검증 상태를 구조화해 전달하는 편이 안전하다.

## 쓰기 요청과 확인 카드

승인·반려·수정·클래스 지정·중복 다시 확인·파일 업로드 요청은 질문만으로 실행되지 않는다.

```mermaid
sequenceDiagram
    participant U as 사용자
    participant Q as 질문 그래프
    participant C as 카드 그래프
    participant S as 사이트 API

    U->>Q: rv-0005 다시 검사해줘
    Q->>S: 현재 검토 건과 허용 동작 조회
    S-->>Q: 현재 회차·허용 동작·차단 사유
    Q->>C: 서버가 만든 카드 저장
    C-->>U: 확인 카드 표시 후 interrupt
    Note over C,S: 아직 쓰기 없음
    U->>C: 실행 버튼 + 검토자/사유
    C->>S: 실제 조치 요청
    S-->>C: 작업 결과
    C-->>U: 완료 또는 실패
```

카드 하나가 LangGraph thread 하나이며 `thread_id`는 카드 번호다. 체크포인터는 프로세스 메모리의 `InMemorySaver`다.
15분 안에 한 번만 실행할 수 있고, 잠금 안에서 대기 카드를 제거해 동시에 여러 번 눌러도 한 번만 사이트 API를 호출한다.

다만 서버를 재시작하면 카드가 사라지고 여러 프로세스 사이에서 공유되지 않는다. 운영용 저장 구조가 아니라 프로토타입의 동작 검증용이다.

## 자유 Cypher 경로

사이트 API나 고정 도구로 답하지 못하는 그래프 질문에는 LLM이 Cypher를 작성하는 실험 경로가 남아 있다.

실행 전에는 다음을 검사한다.

- 읽기 키워드로 시작하는 한 문장인지
- 쓰기·관리 키워드, 프로시저 호출이 없는지
- 운영 내부 라벨과 가격 전용 라벨을 읽지 않는지
- `LIMIT`이 있는지
- 앞 결과 품번을 모두 조건에 사용했는지

검사를 통과해도 Neo4j READ 트랜잭션으로 실행해 쓰기를 한 번 더 막는다. 하지만 LLM이 쿼리 문자열을 만들고 값도 문자열 안에 넣는 구조 자체가 프로젝트 원칙에 맞지 않는다.
정식 통합 계획에서 자유 Cypher를 제외한 이유다.

## 주요 파일의 역할

| 파일 | 역할 |
|---|---|
| `graph_chat_server.py` | FastAPI, 프롬프트, Pydantic 계약, 고정 쿼리, 데이터 조립 |
| `chat_graph.py` | 질문 한 건의 계획·실행·재시도·답 분기 |
| `site_tools.py` | 기존 사이트 조회 API 목록, 입력 검사, 응답 투영 |
| `site_actions.py` | 쓰기 요청의 사전 조회, 확인 카드 내용, 실제 API 호출 |
| `card_flow.py` | 확인 카드 interrupt와 1회 실행 |
| `site_guide.py`, `site_guide.yaml` | 검토된 사이트 안내 항목과 답 문장 |
| `site_links.py` | 답 아래 웹 화면 링크를 서버 값으로 생성 |
| `weather_api.py` | Open-Meteo 조회와 날씨 값 정규화 |
| `load_demo_relations.py`, `demo_relations.yaml` | 가상 호환 부품·조합·보관 규칙 적재 |
| `load_demo_prices.py`, `demo_prices.yaml` | 가상 가격 이력 적재 |
| `graph_layout.py` | 호환 결과의 근거 그래프 구성 |
| `index.html` | 독립 챗봇 화면, 최근 대화 보관, 가상 표시, 카드 실행 |

## 현재 구현을 읽을 때의 결론

이 프로토타입이 검증한 것은 “LLM이 모든 것을 판단할 수 있다”가 아니다. 다음 경계를 두면 자연어 인터페이스가 기존 시스템을 안전하게 이용할 수 있는지를 확인했다.

- LLM은 route와 제한된 입력값을 구조화해서 고른다.
- 현재 업무 상태와 승인 가능 여부는 기존 사이트 서버가 계산한다.
- 중요한 계산은 고정 쿼리와 코드가 한다.
- 쓰기는 사람이 확인해야 실행한다.
- 답에 쓰는 데이터는 조회 결과로 제한한다.
- 가상 데이터는 별도 표식을 붙이지만, 샘플과 운영 데이터의 구분까지 완전히 해결한 것은 아니다.

정식 통합에서 가장 먼저 보완해야 하는 부분은 프롬프트 자체보다 **데이터 출처를 응답 계약에 구조화하는 것**, 최신 main의 다중 후보·분할 상태를 이해하는 것,
그리고 권한·감사·다중 프로세스에서도 안전한 확인 카드 저장 방식을 정하는 것이다.
