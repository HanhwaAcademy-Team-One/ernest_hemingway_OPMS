# 인수인계: 그래프 챗봇 실험 (2026-11-09 기준)

다른 코딩 에이전트(Codex 등)가 이어서 작업할 때 **먼저 이 파일과 저장소 루트의 `CLAUDE.md`를 읽는다.**
CLAUDE.md의 원칙·금지 사항은 이 실험에도 그대로 적용된다(이 실험이 어기는 원칙 3·12는 아래 '규칙' 참고).
무엇을 만들었는지는 `OVERVIEW.md`(팀원용 요약), 기능별 세부와 시험 결과는 `README.md`에 있다.

## 지금 어디까지 했나

- 작업 폴더: `/Users/user/hanwha/opms-chatbot-prototype`(git worktree), 브랜치 `prototype/chatbot-langgraph-port-1109`.
  `prototype/chatbot-site-tools-1108`의 마지막 커밋(가격 비교)에서 출발했다.
  메인 작업 폴더 `/Users/user/hanwha/ernest_hemingway_OPMS`는 다른 브랜치(KAN-88)라 건드리지 않는다.
- origin에 push한 것: `prototype/chatbot-site-tools-1108`의 `그래프 챗봇에 가격 비교 실험을 추가한다`까지(11/08, PR 없음).
- `prototype/chatbot-langgraph-port-1109`: 11/09 사용자가 "추천대로" 해서 origin에 push했다(PR 없음, upstream 설정). 추가 push는 사용자에게 먼저 묻는다.
- Jira: KAN-110에 11/08 갱신 댓글을 달았다(OVERVIEW 링크). 11/09 포팅은 OVERVIEW에 적었고 Jira에는 아직 적지 않았다.

## 지금 하는 일 (단계를 시작할 때와 끝날 때마다 고친다)

> 마지막 갱신: 2026-11-09 12:14 KST, Codex. Claude(주간 사용량)도 Codex(5시간 할당량, 자주 고갈)도 언제 끊길지 모른다.
> 끊기면 남은 쪽이 이어받고, 할당량이 돌아오면 다시 넘어온다(Claude ↔ Codex 양방향). 이 칸을 고칠 때마다 이 줄의 시각과 에이전트 이름도 고친다.
> 이 칸에 적힌 것이 가장 최신이다. 아래 절들과 다르면 이 칸을 따른다.

- **사용자 결정(11/09): "그래 그럼 포팅 버전으로 하자."** 앞으로 이 브랜치(`prototype/chatbot-langgraph-port-1109`)로 이어 간다. 기존 브랜치는 그대로 둔다.
- **완료: 실험 보존 후 정식 통합 브랜치 준비(11/09, 사용자 "네가 추천하는대로 해").** 단일 plan 복귀 커밋을 이 실험 브랜치에 push했다.
  최신 `origin/main`(73db6df)에서 `KAN-110-chatbot-main-integration` 브랜치를 새로 만들고 원격에도 push했다(PR 없음).
  실험 파일은 가져오지 않았고, `docs/changes/KAN-110-chatbot-integration.md`에 정식 이관 범위·승인 항목·구현 단위·완료 기준을 기록했다(`bf74d74`).
- **완료: 단일 계획으로 복귀(11/09, 사용자 "네가 추천하는대로").** 두 단계 실험은 커밋·문서·LangSmith trace에 보존하고,
  실제 질문 그래프는 비용·지연 면에서 나았던 단일 `plan` 노드로 되돌린다. 복귀 뒤 단위·화면·실제 API·평가를 다시 확인하고 8001 서버도 새 코드로 재시작한다.
  - 코드·테스트를 분리 전과 같은 단일 `plan`으로 복원하고 README·OVERVIEW의 현재 구조를 고쳤다. 두 단계 비교 기록은 유지했다.
  - 최종 확인: 단위 테스트 **119개**, jsdom **6·6·9·6 + 가격 8개**, 실제 API **11/11**, 이어 묻기 **12/12**(안 넘김 1/6),
    사이트 **54/54**, 가격 **4/4** 통과. 실제 API 점검으로 일회용 DB의 rv-0005 검토 회차는 10이 됐다.
    8001도 단일 `plan` 코드로 재시작했다.
- **main 합류 사전 점검(11/09, 사용자 "main이 많이 변했다는 얘기가 있던데").** 최신 `origin/main`(73db6df)을 fetch했다.
  공통 조상(1b9eabd, 11/07) 뒤 main은 94커밋·190파일·약 1.66만 줄 추가, 이 브랜치는 61커밋이다. main의 큰 변화는 KAN-88 온톨로지 제안 자동화와
  CR-012 다중 후보·문서 자동 분할, head type, 제안 실패 이유다. 양쪽이 함께 고친 파일은 **0개**이고 `git merge-tree`도 충돌 없이 끝났다.
  임시 worktree에서 최신 main에 이 브랜치를 `--no-commit` 병합한 뒤 챗봇 단위 테스트 **119개 통과**했고 임시 worktree는 지웠다.
  다만 최신 main의 `/documents/{doc_id}/split` 조회·확인과 문서 `candidate`·`candidates`·`plan_state` 계약은 현재 챗봇 도구·안내에 없다.
  이 실험은 원칙 3·12를 일부러 어기고 61파일·약 7,407줄을 더하므로 그대로 main에 병합하지 않는다. **추천: 이 실험 브랜치는 증거로 보존하고,
  최신 main에서 정식 통합 브랜치를 새로 만들어 합의한 기능만 구조에 맞게 옮긴다.** 최신 main의 실제 8002와 합친 통합 시험은 아직 하지 않았다.
- **상태: LangSmith 비용 비교 완료·단일 계획 복귀 결정 완료(11/09, 사용자 "네가 추천하는대로").** 비용 비교 기록까지 origin의 같은 브랜치에 push했다(PR 없음).
  `parts-registry-graph-chat`에서 정확히 같은 `eval_site.py 2` 54문항 구간을 비교했다(둘 다 54/54).

  | | 분리 전 단일 plan | 영역 → plan | 변화 |
  |---|---:|---:|---:|
  | LLM 호출 | 85 | 137 | +61.2% |
  | 총 토큰 | 448,080 | 151,610 | -66.2% |
  | 비캐시 입력 토큰 | 34,220 | 62,403 | +82.4% |
  | 실제 비용 | $0.101572 | $0.102513 | +0.9% |
  | 질문 평균 시간 | 3.81초 | 4.71초 | +23.6% |

  분리 전의 긴 plan 입력 412,331토큰 중 403,098토큰이 캐시 읽기였다. 새 area 호출은 입력 27,858토큰이 전부 비캐시라
  plan 토큰 절감을 상쇄했다. 정확도·비용 이득 없이 호출과 지연만 늘어 **단일 plan으로 돌아갔다.**
  두 단계 구현과 검증 결과는 커밋·문서·LangSmith trace에 남겼다.
- **이전 실험: 계획 두 단계 분리 완료 후 복귀(11/09, 사용자 "네 추천대로").** 질문마다 한꺼번에 전체 도구 설명을 보고 계획하던 흐름을
  `영역 선택 → 선택한 영역의 도구만 보고 세부 계획`으로 나눈다. 먼저 그래프 모양·프롬프트 단위 테스트를 붙이고,
  단위 테스트와 실제 API 점검·`eval_followup.py`·`eval_site.py 2`까지 확인한다.
  - 구현: `choose_area` 노드를 plan 앞에 두고 그래프 조회·사이트 안내·사이트 조회·사이트 실행·범위 밖의 다섯 영역으로 나눴다.
    영역 선택에는 상세 도구를 넣지 않고, plan 프롬프트와 구조화 출력 스키마에는 선택 영역의 도구와 입력칸만 넣는다.
    실행이 계획을 거절하면 영역은 다시 고르지 않고 같은 영역에서 plan만 한 번 고친다.
  - 확인: 단위 테스트 **134개 통과**, 실제 API 점검 **11/11 통과**. 사이트 안내·조회·실행을 각각 맞게 골랐고,
    확인 카드 실행으로 일회용 DB의 rv-0005 검토 회차가 7 → 8이 됐다.
  - 이어 묻기: `eval_followup.py` **넘김 12/12, 안 넘김 1/6**으로 기존과 같다. 넘김 12회의 응답 시간은 평균 약 **6.9초**로,
    이전 약 3.2초보다 늘었다. 영역 선택 LLM 호출이 한 번 추가된 영향으로 보인다.
  - 전체 사이트 첫 평가: `eval_site.py 2` **47/54**로 기존 54/54보다 나빠졌다. 상세 계획·실행이 아니라 영역 선택 오분류 7회다.
    속성 검색 2회·비슷한 부품 2회·클래스별 부품 수 1회를 site 대신 graph로, "중복 다시 확인할 수 있어?" 2회를 조회 대신 site_action으로 골랐다.
  - 수정: 영역 프롬프트에 사이트의 속성 검색·유사 검색·클래스별 수와 "할 수 있어?" 가능 여부 조회 경계를 명시했다.
    사이트 세부 계획에는 전체 그래프 설명 대신 검색에 필요한 클래스 code·속성 key만 준다(`threadSize`를 `thread_size`로 잘못 써
    첫 계획이 거절된 것이 확인돼 보충). 단위 테스트 **136개 통과**.
  - 표적 재확인: 위 네 질문을 2회씩 실행해 **8/8**. 각각 `part_search`·`similar_parts`·`classes`·`review_detail`을 골랐다.
  - 전체 사이트 두 번째 평가: **52/54**. 앞서 실패한 7회는 모두 고쳤고, "이 챗봇으로 뭘 할 수 있어?" 2회만 site_guide 대신 none으로 골랐다.
  - 마지막 경계 수정: 챗봇 자체 기능·범위 안내도 site_guide라고 명시했고 해당 질문 2/2(`guide_ids=[chatbot]`) 통과.
  - 최종 확인: `eval_site.py 2` **54/54**, 이어 묻기 **12/12**, 가격 질문 **4/4**, 실제 API **11/11**,
    단위 테스트 **136개**, jsdom **6·6·9·6 + 가격 8개** 통과. 마지막 API 점검으로 rv-0005 검토 회차는 8 → 9가 됐다.
  - 장단점: 정확도는 이전 기준과 같고 plan이 선택 영역의 도구·입력칸만 보게 됐다. 대신 LLM 호출이 질문마다 하나 늘어
    사이트 54회 평균 약 **4.5초**, 이어 묻기 12회 평균 약 **6.9초**였다(이전 약 3.2초). 호출 비용도 늘지만 이번 작업에서 총액은 따로 집계하지 않았다.
  - 커밋: 구현·경계 수정은 `89da62a`·`4f03336`·`96dfecd`, 중간 평가 기록은 별도 커밋. `5f461fd`까지 push했다.
- **이전 카드 확인(완료).** 아래 확인 1·3번을 끝냈다(11/09 10:40).
  - 1번 실제 Chrome 카드 클릭: 통과. "rv-0005 다시 검사해줘" → 버튼 → 실행(회차 3), 카드 '완료', 버튼 꺼짐. 스크립트 `check_browser_card.py`.
  - 3번 동시에 누르기: 통과. 같은 카드에 동시 2회·5회 → 실행 1회씩, 나머지 "이미 실행한 카드". 스크립트 `check_double_click.py`.
  - 부수 효과: 일회용 DB의 rv-0005 검토 회차가 오늘 확인들로 2 → 5가 됐다(중복 다시 확인만 함, 값은 그대로).
  - 2번(사용자 "다 해"): 통과. 새로 올린 문서로 업로드 2건(rv-0014·rv-0015), 클래스 지정(rv-0014), 수정(rv-0015), 승인(rv-0015 → P-00000000001 연결,
    처음엔 확정 중복이라 버튼 없이 이유만 보임), 반려(rv-0014, 같은 문서를 다시 올림)를 실제로 실행했다. 세부는 README '질문 흐름을 LangGraph로'.
  - **고친 기존 버그:** `/upload-card`가 11/08 사이트 안내 기능(d6c5b27) 뒤로 늘 500(응답의 필수 칸 `guide` 누락). 옛 코드도 같음. 기본값을 주고 API 테스트를 붙였다.
    이 수정 뒤 eval은 다시 돌리지 않았다(응답 칸 기본값만 바뀜). 단위 테스트 119개 통과.
  - 11/09 사용자 "다 해"로 이 브랜치를 push했다(PR 없음).
- **KAN-110 갱신 댓글 게시함(11/09, 댓글 id 10145).** 사용자 지시: "나쁜 소식 얘기는 빼고 일단 langgraph로도 포팅해봤다 라는 내용이 드러나게".
  그래서 제목을 "LangGraph로도 옮겨 봤습니다"로 하고, 시험 결과가 같다는 것·확인 카드 interrupt·LangSmith 단계별 기록·create_agent는 나중에 비교·
  앞으로 이 LangGraph판으로 이어 감(기존 브랜치는 그대로)·머지하지 않는 실험이라는 것만 적었다. 오류 2가지(사이트 상세 500, 업로드 실패)와 11/08 가격 기능은 댓글에 넣지 않았다.
  OVERVIEW 링크는 이 브랜치를 가리키고, OVERVIEW 요약에는 오류 2가지가 그대로 있다.
- **계획 단계 분리는 구현·검증·비용 비교 뒤 단일 plan으로 복귀했다.** 결과와 장단점은 이 절 맨 위에 있다.
- **API 점검 스크립트 `check_endpoints.py` 끝남(11/09 11:55, 사용자 "응").** 화면이 부르는 챗봇 API 7개 경로를 실제 서버에 불러 본다(11개 확인).
  이유: 오류 2가지가 오래 숨은 것은 화면 시험(jsdom)이 가짜 응답을 써서다. 비용: 한 번에 약 $0.005(서버 재시작 직후 약 $0.015), `--upload`면 +약 $0.001.
  결과: 최종 새 코드 11/11. 옛 코드(50382c3)를 8001에 잠깐 띄워 돌리면 `/upload-card`를 잡아 10/11(업로드 버그를 잡는 것 확인).
  지금 8001은 다시 단일 `plan` 코드다. **기능을 붙일 때마다 eval과 함께 이 점검을 돌린다.** 오늘 점검들로
  일회용 DB rv-0005 회차는 10이 됐다.
- **이전 대기 기록:** 11/09 12:00 점검 스크립트까지 원격에 push했으나, 그 뒤 인수인계·계획 분리 커밋은 로컬에만 있다(PR 없음).
- **마지막 질문(사용자): "기존 챗봇과 비교해서 어때? 정확히 작동해?"** 같은 데이터로 옛 코드(50382c3)와 새 코드(3a43a5c)를 나란히 돌린 결과:

  | | 옮기기 전 (50382c3) | LangGraph판 (3a43a5c) |
  |---|---|---|
  | `eval_site.py 2` (27개 × 2회) | 54/54 | 54/54 |
  | `eval_followup.py` 넘김 / 안 넘김 | 12/12 / 1/6 | 12/12 / 1/6 |
  | 질문당 평균 시간 | 3.45초(1회) | 3.21~3.28초(3회) |

  시간 차이는 LLM 응답 흔들림 범위라 "느려지지 않았다"로만 말했다. 옛 코드는 8001에 잠깐 띄워 돌렸고, 지금 8001은 새 코드다.
- **일부러 달라진 것:** 사이트 오류 상태 코드(500 등)를 연결 실패와 다른 문장으로 답함, LangSmith 기록이 질문 단위로 묶임, 카드 보관 방식(화면·`/execute` 입출력은 그대로).
- **아직 확인하지 않은 것(사용자에게 제안했고 답을 기다림):**
  1. ~~실제 브라우저에서 카드 버튼 클릭~~ → 11/09 통과(위).
  2. ~~실제 사이트에서 승인·반려·수정·클래스 지정·업로드 카드 실행~~ → 11/09 통과(위). 원래 적었던 내용:(옮긴 뒤 실제로 실행한 것은 중복 다시 확인 하나, 나머지는 가짜 사이트 테스트). 업로드는 사이트 파이프라인이 LLM을 불러 비용이 들고, 일회용 DB 검토 건이 실제로 바뀐다.
  3. ~~버튼을 동시에 두 번 누르기~~ → 11/09 통과(위).
  사용자가 하라고 하면 일회용 DB(8002)에서만 한다. 하라는 말 없이 하지 않는다.
- **사용자 질문(11/09): "앞으로 계속 작업한다면 기존 버전과 langgraph 포팅 버전 중 무엇으로?"** 추천: **포팅 버전(이 브랜치)**. 사용자 답은 아직 없다.
  근거: 같은 데이터에서 정확도·속도 같음, 기존 버전 코드는 11/09에 옮긴 가상 가격 자리(`:DemoSupplierOffer`)를 몰라 지금 데이터에서 가격 질문이 깨짐,
  사이트 상세 오류·500 안내 수정과 테스트 118개가 이 브랜치에만 있음, 다음 후보(계획 두 단계 나누기, create_agent 비교)가 노드·그래프 추가로 쉬움.
  기존 버전의 장점: 11/08에 실제 브라우저 확인·스크린샷이 있고, KAN-110 댓글의 OVERVIEW 링크가 기존 브랜치를 가리킴.
  포팅 버전으로 가면 먼저 위 '아직 확인하지 않은 것' 1·3번(실제 브라우저 카드 클릭, 동시에 두 번 누르기)을 하자고 제안했다.
- **나중으로 미룬 것(사용자 결정):** "langchain.agents 사용하는건 나중에" — create_agent 비교 실험. KAN-110 댓글은 먼저 사용자에게 보여 준다.

## 최근 끝난 일: 질문 흐름과 확인 카드를 LangGraph로 옮김 (11/09)

사용자가 "langchain.agents나 langgraph로 포팅해 보면 어떨까"라고 물었고, 추천안(StateGraph로 그대로 옮기기 먼저)에 동의했다.
그 뒤 "langchain.agents는 나중에 하고 langgraph로 구현된 것부터 마무리"하기로 해, 확인 카드도 `interrupt()`로 옮겼다(아래 두 번째 항목).

- 무엇을 했나: `graph_chat_server.py`의 `ask()` 안 반복문(계획 → 실행 → 거절되면 다시 계획 → 답)을 `chat_graph.py`의 노드와 분기로 나눴다.
  `ask()`는 이름·인자를 그대로 두고 그래프를 부르기만 한다. 응답 모양(AskOut)과 화면, 동작은 그대로다. 구조 그림과 시험 결과는 README '질문 흐름을 LangGraph로'.
- `create_agent`(LLM이 도구를 골라 부르고 스스로 끝내는 루프)는 쓰지 않았다. 0행이면 LLM에 보여 주지 않기, 후보가 여럿이면 사람에게 묻기,
  보관 주의·가격·확인 카드 문장은 코드가 만들기 같은 약속이 LLM 판단으로 넘어가기 때문이다.
- 사용자 조건: **이 챗봇은 일단 한 번 만들어 본 실험이라 main의 구조를 최대한 해치지 않는다.** 이번 작업도 `prototype/graph_chat/` 안에서만 했고,
  main 파일은 고치지 않았다(`src/registry/graph/`, `langgraph.json`, `pyproject.toml` 그대로, 의존성 추가 없음). main에서는 `registry.config`·`registry.llm.client`·`registry.stores.seed`를 읽기만 한다.
- 확인 카드: 예전 `CardStore`(서버 메모리 보관함)를 `card_flow.py`로 바꿨다. 카드 하나가 그래프 실행 하나(thread_id = card_id)이고
  `confirm`에서 `interrupt()`로 멈췄다가 `/execute`가 이어 `run`에서 사이트 API를 부른다. `/execute` 입출력은 그대로라 화면은 바꾸지 않았다.
  한 번만 실행·15분 제한·멈춤 전 쓰기 없음·실패해도 재사용 금지는 예전과 같다. 체크포인터는 InMemorySaver(서버를 다시 켜면 카드가 사라짐, 예전과 같음).
  세부와 주의점(질문 그래프 노드 안에서 카드 그래프를 시작하지 않는 이유, 직렬화 허용 목록, 튜플이 리스트로 돌아오는 것)은 README '질문 흐름을 LangGraph로'.
- 하지 않기로 한 것: 체크포인터로 앞 대화 관리(지금 설계는 "화면이 최근 3턴을 보내고 서버는 저장하지 않는다", 바꾸면 화면·eval까지 손대야 함),
  Studio(langgraph dev)로 보기(CLAUDE.md "Studio는 .env.studio로만"인데 .env.studio는 평가용 Neo4j라 챗봇용 7689와 맞지 않음). 그림은 OVERVIEW의 mermaid로 대신했다.
- 순서: 흐름 테스트 `test_chat_flow.py` 13개를 **옮기기 전 `ask()`에서 먼저 통과시킨 뒤** 옮겼다. 분기·그래프 모양 테스트는 `test_chat_graph.py`.
- 커밋(11/09 push): `그래프 챗봇 실험: 인수인계 문서에 압축된 대화에서 빠지기 쉬운 선행 맥락을 적는다`,
  `그래프 챗봇 실험: 질문 흐름(계획 → 실행 → 답)을 LangGraph StateGraph로 옮긴다`, `그래프 챗봇 실험: 인수인계 문서를 LangGraph 포팅 기준으로 고친다`,
  `그래프 챗봇 실험: 확인 카드를 LangGraph interrupt로 옮긴다`, `그래프 챗봇 실험: 가상 가격을 챗봇 전용 라벨로 옮겨 사이트 부품 상세 오류를 고친다`.
- 결과(카드까지 옮긴 뒤): 단위 테스트 114개 통과(UserWarning을 오류로 다뤄도 통과), jsdom 6·6·9·6가지 + 가격 8가지 통과,
  `eval_followup.py` 넘김 12/12·안 넘김 1/6(11/08과 같음), `eval_site.py 2` 52/54(질문 흐름만 옮겼을 때와 같음) → 아래 500을 고친 뒤 **54/54**.
  실제 카드 흐름도 확인했다: "rv-0005 다시 검사해줘" → 버튼 1회 실행(일회용 DB의 rv-0005 회차 2가 됨), 2회째 "이미 실행한 카드", 없는 카드 거절.
  LangSmith `parts-registry-graph-chat`에서 `graph_chat`(질문, 노드별)·`graph_chat_card`(카드, 멈춤과 이어 실행 두 번) 기록을 확인했다.
- 틀린 2회(포팅과 무관, 11/09 사용자가 "추천대로" 해서 고침): 질문 "P-00000000001이랑 비슷한 부품을 볼트 전체에서 찾아줘"에서
  사이트 API가 `GET /api/v1/parts/P-00000000001`에 500을 낸다. 가격 실험(`load_demo_prices.py`)이 넣은 가상 협력사 품번의 `source`가
  `prototype_demo`인데 사이트 부품 상세(PartView)는 `input`·`document`·`seed`만 받는다(P-00000000005 상세는 200).
  옮기기 전 커밋으로 같은 질문을 돌려도 2/2 같은 답이었다. 11/08 기록 54/54보다 낮은 것은 가격 데이터를 넣은 뒤 생긴 이 문제로 보인다.
  챗봇이 이 500을 "사이트 API에 연결하지 못해"로 답하는 것(연결 실패와 서버 오류를 나누지 않음)도 예전 그대로다.
  **eval 질문은 바꾸지 않았다.** 고친 것: 가상 가격을 챗봇 전용 라벨 `:DemoSupplierOffer`로 옮기고(`load_demo_prices.py`가 옛 모양만 정리,
  시드 협력사 품번 6개·`REFERS_TO.source = seed`는 그대로 확인), 사이트 오류 상태 코드를 연결 실패와 다른 문장으로 답하게 했다.
  뒤에 사이트 54/54, 앞 대화 12/12, 가격 질문 4/4(11/08 기록의 네 종류를 다시 만든 질문), 단위 테스트 118개, 가격 jsdom 통과.
  일회용 Neo4j를 새로 만들면 README 순서대로 `load_demo_prices.py`를 돌리면 새 모양으로 들어간다.

### 다음 할 일(사용자와 고르기로 함)

- create_agent 비교 실험: 같은 도구를 create_agent에 넘기고 같은 eval로 지금 그래프와 견준다. 서버 시작 옵션으로 고르게 해 지금 방식은 그대로 둔다.
  사용자가 "langchain.agents 사용은 나중에" 하기로 했다.
- 11/08에 적어 둔 후보: 챗봇 보안 최신 조사, 챗봇 A2A, 프로젝트 전체 MCP 제공.

## 그 전에 끝난 일: 가상 가격 이력·협력사 비교 (11/08)

### 압축된 대화에서 빠지기 쉬운 선행 맥락

- **Jira의 최근 멘토 조언을 찾고 현재 챗봇의 미반영 항목을 확인하는 작업은 이미 했다.** 다시 조사할 다음 할 일로 제안하지 않는다.
- 가상 가격 이력·협력사 비교는 그 분석 결과를 반영해 이어서 구현한 기능이다.
- 가격 기능은 구현·시험·스크린샷·문서·커밋·push까지 끝났다. KAN-110 댓글만 사용자가 나중에 하기로 했다.

사용자 요청(11/08): 실제 가격을 구하기 전 가상 가격으로 질문 흐름과 화면을 먼저 만든다.
1. **데이터·적재 — 끝남.** `demo_prices.yaml`에 품번 3개 × 협력사 3곳 × 월별 3건 = 27건. `load_demo_prices.py`는 팀 DB 주소를 거부하고 일회용 Neo4j에 멱등 적재한다.
2. **고정 도구 — 끝남.** `price_history`는 가격 이력, `purchase_compare`는 같은 품번의 최신 가격·직전 대비 변동률·납기·최소 주문량을 비교한다.
   모델은 route·품번·우선 기준만 고르고, 쿼리·계산·답 문장은 코드가 만든다. `PriceObservation`은 자유 Cypher에서 막는다.
3. **화면·경고 — 끝남.** 답 문장은 가상 여부를 말하지 않는다. 가상 표시 토글을 켜면 결과 전체에 배지·주황 점선 표와 “실제 견적이나 구매 판단에 사용할 수 없다”는 안내가 보인다.
4. **검증 — 코드 경로 끝남.** 단위 테스트 78개, 기존 jsdom + 가격 8가지, 실제 Terra 질문 4개(가격 추이·최저가·가격/납기·이어 묻기)가 통과했다.
5. **스크린샷 — 끝남.** 실제 브라우저에서 가상 데이터 표시를 켠 가격 비교 화면을 `screenshots/14-price-compare.png`로 남기고 `OVERVIEW.md`에 연결했다.

현재 기능 구현·화면 확인·커밋·push까지 끝났다. 사용자는 KAN-110 댓글은 나중에 하기로 했다.
남은 외부 작업은 KAN-110 댓글이며 실행 전에 다시 확인한다.

## 다른 에이전트로 이어받기(Codex·새 Claude Code)

VS Code에서 `/Users/user/hanwha/opms-chatbot-prototype` 폴더를 열고 Codex(또는 새 Claude Code 세션)에 아래 문장을 그대로 보낸다.

```text
/Users/user/hanwha/opms-chatbot-prototype에서 이어서 작업해.
먼저 Notion 「팀플 개인 메모 (OPMS)」의 「Codex 인수인계: 작업 방식과 진행 중인 일」,
저장소 루트 CLAUDE.md, prototype/graph_chat/HANDOFF.md를 순서대로 전부 읽어.
그다음 git status와 git diff를 확인하되 현재 미커밋 변경을 되돌리거나 덮어쓰지 마.

질문 흐름(chat_graph.py)과 확인 카드(card_flow.py)를 LangGraph로 옮기는 작업까지 커밋된 상태야.
브랜치 prototype/chatbot-langgraph-port-1109는 origin에 push돼 있어(PR 없음). HANDOFF.md의 현재 상태와 검증 결과를 기준으로 이어가고,
맨 위 '지금 하는 일'이 가장 최신 상태야. 다음 할 일은 거기와 '다음 할 일'에서 나와 같이 골라. main 구조는 건드리지 말고 prototype/graph_chat/ 안에서만 작업해.
단계를 시작할 때와 끝날 때마다 HANDOFF.md '지금 하는 일'을 고치고 커밋해. 너도 언제 끊길지 몰라(Codex는 5시간 할당량이 자주 고갈돼).
긴 작업은 작은 단계로 나누고, 시험을 한 번 돌릴 때마다 결과를 먼저 적어.
허락 없이 push·PR·Jira 댓글을 실행하지 마.
커밋 메시지와 트레일러에는 AI/LLM/에이전트 이름, 생성 도구, 모델·버전 정보를 기록하지 마.
```

이어받은 세션이 반드시 확인할 현재 기준:

- 브랜치 `prototype/chatbot-langgraph-port-1109`(origin에 push됨). 작업 트리는 깨끗하다.
- 단위 테스트 119개, jsdom 전부, `eval_followup.py` 12/12, `eval_site.py 2` 54/54, 가격 질문 4/4.
- 8001 챗봇 서버는 11/09에 카드까지 옮긴 코드로 다시 띄웠다. 아래 '챗봇 서버 다시 띄우기'와 같은 설정(`LANGSMITH_TRACING=true`)이다.
  질문 흐름만 옮겼을 때의 첫 시험은 추적이 꺼진 채 돌아 LangSmith에 없고, 카드까지 옮긴 뒤의 확인과 시험은 남아 있다.
- KAN-110: 11/09 포팅 댓글(id 10145) 게시함. 11/08 가격 기능은 댓글로 따로 공유하지 않았다(필요하면 사용자에게 먼저 보여 준다).
- 11/08 가격 기능: 단위 테스트(당시 78개), 가격 jsdom 8가지, 실제 가격 질문 4/4 통과. 스크린샷 `screenshots/14-price-compare.png`는 `OVERVIEW.md`에 연결돼 있다.

KAN-110 댓글 초안(아직 게시하지 않음):

사용자 결정: 댓글 게시와 갱신은 나중에 한다. 커밋과 push는 완료했다.

```text
가상 가격 이력·협력사 비교 실험을 추가했습니다.

- 일회용 Neo4j에 품번 3개 × 협력사 3곳 × 월별 3건, 총 27건의 가상 가격 관측을 넣었습니다.
- 품번 하나의 가격 추이와 협력사별 최신 단가·직전 대비 변동률·납기·최소 주문량을 고정 쿼리와 코드로 비교합니다.
- 종합 추천 점수는 만들지 않고 가격·최근 하락·납기·최소 주문량 기준을 각각 보여 줍니다.
- 가상 데이터 표시를 켜면 배지, 주황 점선 표, 실제 구매 판단용이 아니라는 안내가 보입니다.
- 단위 테스트 78개, 가격 화면 8가지, 실제 질문 4/4를 통과했고 실제 화면 스크린샷도 OVERVIEW에 추가했습니다.

아직 실제 가격·재고 데이터는 연결하지 않았습니다. 정식 반영 전 가격 원천, 갱신 주기, 권한과 그래프 모델 합의가 필요합니다.

OVERVIEW: https://github.com/HanhwaAcademy-Team-One/ernest_hemingway_OPMS/blob/prototype/chatbot-site-tools-1108/prototype/graph_chat/OVERVIEW.md
```

그 밖의 후보(우선순위 낮음): 실제 가격 데이터의 원천·갱신 주기·권한 정하기, 계획 단계를 '영역 고르기 → 그 영역 도구 설명'으로 나누기,
질문을 늘린 모델 비교, 남은 사이트 기능(제안 요청·판단, 여러 건, 협력사 업로드, 원본 내려받기).

## 켜 두는 것(로컬)

| 무엇 | 주소 | 띄우는 법 |
|---|---|---|
| 일회용 Neo4j | bolt://localhost:7689 | `docker run ... opms-chatbot-neo4j`(README '실행'). 끄면 데이터가 사라져 README 순서로 다시 만든다 |
| 챗봇 서버 | http://127.0.0.1:8001 | 아래 |
| 사이트 API(이 폴더 `src/`, 일회용 운영 DB `data/ops.sqlite`) | http://127.0.0.1:8002 | README '사이트 기능 조회 > 실행' |
| 웹 화면(이 폴더 `web/`, 8002에 붙음) | http://127.0.0.1:5173 | README '웹 화면 바로 가기' |

챗봇 서버 다시 띄우기(코드를 고치면 필요, `--reload` 없음). 메인 작업 폴더의 `.venv`와 `.env`(OPENAI_API_KEY, LLM_MODEL)를 쓴다:
```bash
cd /Users/user/hanwha/ernest_hemingway_OPMS
pkill -f 'uvicorn graph_chat_server:app'
export NEO4J_URI=bolt://localhost:7689 LANGSMITH_TRACING=true LANGSMITH_PROJECT=parts-registry-graph-chat \
       GRAPH_CHAT_MODE=tools NEO4J_PASSWORD=<일회용 Neo4j 비밀번호>
nohup .venv/bin/python -m uvicorn graph_chat_server:app --app-dir ../opms-chatbot-prototype/prototype/graph_chat \
  --host 127.0.0.1 --port 8001 --log-level warning > /tmp/graph-chat-8001.log 2>&1 &
curl -s http://127.0.0.1:8001/status
```
- 일회용 Neo4j 비밀번호는 실행 중인 컨테이너에서 내부 변수로만 읽는다. 화면에 출력하거나 파일·커밋에 남기지 않는다.
  `chatbot_neo4j_password=$(docker inspect opms-chatbot-neo4j --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n 's/^NEO4J_AUTH=neo4j\///p' | head -1)`
  로 받은 뒤 해당 명령 안에서만 `NEO4J_PASSWORD="$chatbot_neo4j_password"`로 넘긴다. 컨테이너가 없으면 README 순서로 새로 만든다.
- 챗봇 기본 모델은 Terra(`GRAPH_CHAT_DEFAULT_MODEL`). 사이트 파이프라인 모델(`.env`의 `LLM_MODEL`)은 팀 결정(KAN-100)대로 Luna이고 바꾸지 않는다.

## 확인 명령

```bash
# 단위 테스트(LLM·Neo4j 없이). 메인 폴더에서
cd /Users/user/hanwha/ernest_hemingway_OPMS
PYTHONPATH=../opms-chatbot-prototype/prototype/graph_chat .venv/bin/python -m pytest -q --noconftest ../opms-chatbot-prototype/prototype/graph_chat/
# 실제 서버 API 점검(8001·8002 켜짐, 약 $0.005, 일회용 DB 회차 +1)
/Users/user/hanwha/ernest_hemingway_OPMS/.venv/bin/python prototype/graph_chat/check_endpoints.py
# 화면 확인(jsdom). check_links·check_model_pick·check_card_click·check_upload_click·check_price
cd /Users/user/hanwha/opms-chatbot-prototype
node prototype/graph_chat/check_links.cjs prototype/graph_chat/index.html /Users/user/hanwha/ernest_hemingway_OPMS/web/node_modules/jsdom
node prototype/graph_chat/check_price.cjs prototype/graph_chat/index.html /Users/user/hanwha/ernest_hemingway_OPMS/web/node_modules/jsdom
# 실제 질문 시험(8001·8002가 켜져 있어야 함, LLM 비용 발생). 모델은 CHAT_MODEL로 고른다
/Users/user/hanwha/ernest_hemingway_OPMS/.venv/bin/python prototype/graph_chat/eval_site.py 2     # 마지막: Terra 54/54(11/09, 질문 27개)
/Users/user/hanwha/ernest_hemingway_OPMS/.venv/bin/python prototype/graph_chat/eval_followup.py    # 마지막: 넘김 12/12
```
마지막 결과(11/09, LangGraph로 옮기고 가상 가격 자리·업로드 카드를 고친 뒤): 단위 테스트 119개 통과, 카드 7종 실제 실행 통과, jsdom 6·6·9·6가지 + 가격 8가지 통과. 실제 질문(Terra): 사이트 **54/54**, 가격 **4/4**,
앞 대화 **12/12**.
11/08 결과: jsdom 기존 6·6·9·6가지 + 가격 8가지 통과. 사이트 안내 12/12 + 기존 사이트 기능 42/42 = 54/54.
가상 가격 실제 질문 4개(가격 추이·최저가·가격/납기 비교·이어 묻기) 4/4.

## 이 실험의 규칙

- **인수인계를 자주 한다(사용자 요청 11/09).** Claude도 Codex도 할당량이 언제 끊길지 모르고, 끊기면 다른 쪽이 이어받는다(양방향).
  - 단계를 **시작하기 전에** '지금 하는 일'에 무엇을 하려는지, 끊기면 어디서부터 이어 가는지를 적고 커밋한다.
  - 단계가 **끝나면** 결과·확인 안 된 것·다음 할 일로 고치고 커밋한다. 시험(eval·점검)을 돌리면 결과를 바로 적는다.
  - 긴 작업은 커밋 단위로 쪼갠다. 커밋은 로컬로 충분하다(같은 컴퓨터). push는 사용자에게 묻는다.
  - 세션 임시 폴더에만 있는 스크립트·로그에 기대지 않는다. 다시 돌릴 명령과 스크립트는 이 폴더에 두고 이 문서에 적는다. 비밀 값은 적지 않는다.
  - 사용자가 내린 결정은 말 그대로 옮겨 적는다(예: "langchain.agents 사용하는건 나중에").
- **머지하지 않는 실험이다.** CLAUDE.md 원칙 3(LLM 호출 위치)·12(Cypher 문자열 금지)에 어긋나 `prototype/graph_chat/` 밖(`src/registry`, `web/`, `ontology/`)은 바꾸지 않는다.
- push·PR·Jira 댓글 같은 바깥 행동은 사용자에게 먼저 묻고, 팀원에게 보이는 글은 사용자에게 먼저 보여 준다.
- 사이트 쓰기는 **일회용 DB(8002)에서만**, 챗봇은 확인 카드만 만들고 사람이 버튼을 눌러야 실행한다.
- 사이트 값에 새 이름을 짓지 말고 **웹 화면 문구**를 쓴다('바로 승인' 같은 말을 지어냈다가 틀린 적이 있다). 사이트 동작은 짐작하지 말고 실제 상태로 확인한다.
- 사용자의 작업 방식(커밋 메시지 형식, 설명 방식 등)은 사용자의 개인 메모에 있다. 위치는 사용자에게 묻는다.

## 연결된 도구에서 볼 것

- **Jira**(hanhwa-academy-team-one): KAN-110 「[P1·파싱/RAG/에이전트] 챗봇 제작」(이 실험, 11/07·11/08 댓글), KAN-108(멘토 피드백, 출발점),
  KAN-100 「모델 최종 결정」(파이프라인 Luna 확정의 근거와 원칙 "정확도 100%가 우선이고, 그것이 맞으면 최저가"),
  KAN-111(검토 에이전트 자동 승인, 이 실험과 겹칠 수 있음), KAN-107(유사 제품 검색), KAN-109(UI 개선안).
- **GitHub**: 브랜치 `prototype/chatbot-site-tools-1108`(PR 없음, 11/08까지). 11/09 포팅 브랜치 `prototype/chatbot-langgraph-port-1109`(PR 없음). 11/07판은 `prototype/chatbot-cypher-1107`.
- **LangSmith**: 챗봇 서버는 전용 프로젝트 `parts-registry-graph-chat`에 추적한다. 질문·답·도구 입력과 결과가 기록되므로
  샘플 데이터와 일회용 DB에서만 실행한다. 2026-11-08에 추적을 켰으며 그 전 호출은 기록되지 않았다.
