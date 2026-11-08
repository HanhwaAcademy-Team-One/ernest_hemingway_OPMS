# 인수인계: 그래프 챗봇 실험 (2026-11-08 기준)

다른 코딩 에이전트(Codex 등)가 이어서 작업할 때 **먼저 이 파일과 저장소 루트의 `CLAUDE.md`를 읽는다.**
CLAUDE.md의 원칙·금지 사항은 이 실험에도 그대로 적용된다(이 실험이 어기는 원칙 3·12는 아래 '규칙' 참고).
무엇을 만들었는지는 `OVERVIEW.md`(팀원용 요약), 기능별 세부와 시험 결과는 `README.md`에 있다.

## 지금 어디까지 했나

- 작업 폴더: `/Users/user/hanwha/opms-chatbot-prototype`(git worktree), 브랜치 `prototype/chatbot-site-tools-1108`.
  메인 작업 폴더 `/Users/user/hanwha/ernest_hemingway_OPMS`는 다른 브랜치(KAN-88)라 건드리지 않는다.
- origin에 push한 것: 현재 로컬 HEAD `그래프 챗봇에 가격 비교 실험을 추가한다`까지(11/08, PR 없음).
- 로컬과 원격 브랜치는 동기화돼 있다.
- 커밋 안 한 변경은 이 인수인계 맥락 보완뿐이다.
- Jira: KAN-110에 11/08 갱신 댓글을 달았다(OVERVIEW 링크).

## 진행 중인 일: 가상 가격 이력·협력사 비교

### 압축된 대화에서 빠지기 쉬운 선행 맥락

- **Jira의 최근 멘토 조언을 찾고 현재 챗봇의 미반영 항목을 확인하는 작업은 이미 했다.** 다시 조사할 다음 할 일로 제안하지 않는다.
- 가상 가격 이력·협력사 비교는 그 분석 결과를 반영해 이어서 구현한 기능이다.
- 가격 기능은 구현·시험·스크린샷·문서·커밋·push까지 끝났다. KAN-110 댓글만 사용자가 나중에 하기로 했다.
- 다음 구현 과제는 아직 정하지 않았다. 후보는 챗봇 보안 최신 조사, 챗봇 A2A, 프로젝트 전체 MCP 제공이며 새 세션에서 사용자와 고른다.

사용자 요청(11/08): 실제 가격을 구하기 전 가상 가격으로 질문 흐름과 화면을 먼저 만든다.
1. **데이터·적재 — 끝남.** `demo_prices.yaml`에 품번 3개 × 협력사 3곳 × 월별 3건 = 27건. `load_demo_prices.py`는 팀 DB 주소를 거부하고 일회용 Neo4j에 멱등 적재한다.
2. **고정 도구 — 끝남.** `price_history`는 가격 이력, `purchase_compare`는 같은 품번의 최신 가격·직전 대비 변동률·납기·최소 주문량을 비교한다.
   모델은 route·품번·우선 기준만 고르고, 쿼리·계산·답 문장은 코드가 만든다. `PriceObservation`은 자유 Cypher에서 막는다.
3. **화면·경고 — 끝남.** 답 문장은 가상 여부를 말하지 않는다. 가상 표시 토글을 켜면 결과 전체에 배지·주황 점선 표와 “실제 견적이나 구매 판단에 사용할 수 없다”는 안내가 보인다.
4. **검증 — 코드 경로 끝남.** 단위 테스트 78개, 기존 jsdom + 가격 8가지, 실제 Terra 질문 4개(가격 추이·최저가·가격/납기·이어 묻기)가 통과했다.
5. **스크린샷 — 끝남.** 실제 브라우저에서 가상 데이터 표시를 켠 가격 비교 화면을 `screenshots/14-price-compare.png`로 남기고 `OVERVIEW.md`에 연결했다.

현재 기능 구현·화면 확인·커밋·push까지 끝났다. 사용자는 KAN-110 댓글은 나중에 하기로 했다.
남은 외부 작업은 KAN-110 댓글이며 실행 전에 다시 확인한다.

## Claude Code로 이어받기

새 Claude Code 세션을 `/Users/user/hanwha/opms-chatbot-prototype`에서 열고 아래 문장을 그대로 보낸다.

```text
/Users/user/hanwha/opms-chatbot-prototype에서 이어서 작업해.
먼저 Notion 「팀플 개인 메모 (OPMS)」의 「Codex 인수인계: 작업 방식과 진행 중인 일」,
저장소 루트 CLAUDE.md, prototype/graph_chat/HANDOFF.md를 순서대로 전부 읽어.
그다음 git status와 git diff를 확인하되 현재 미커밋 변경을 되돌리거나 덮어쓰지 마.

가상 가격 이력·협력사 비교 구현, 테스트, 실제 브라우저 확인, screenshots/14-price-compare.png와
OVERVIEW.md 반영, 커밋과 push까지 끝난 상태야. HANDOFF.md의 현재 상태와 검증 결과를 기준으로 이어가.
로컬과 원격은 동기화돼 있고 사용자는 Jira 댓글을 나중에 하기로 했어.
허락 없이 push·PR·Jira 댓글을 실행하지 마.
커밋 메시지와 트레일러에는 AI/LLM/에이전트 이름, 생성 도구, 모델·버전 정보를 기록하지 마.
```

이어받은 세션이 반드시 확인할 현재 기준:

- 브랜치 `prototype/chatbot-site-tools-1108`, 가격 비교 커밋까지 원격에 push돼 있다.
- 가격 기능 관련 변경은 HEAD에 커밋·push돼 있다. 작업 트리에는 이 선행 맥락을 보완한 `HANDOFF.md` 변경만 남아 있다.
- 단위 테스트 78개, 가격 jsdom 8가지, 실제 가격 질문 4/4 통과.
- 다음 외부 작업은 아직 하지 않았다: KAN-110 갱신 댓글.
- 스크린샷은 `prototype/graph_chat/screenshots/14-price-compare.png`이고 `OVERVIEW.md`에 연결돼 있다.
- 커밋에 포함된 변경 파일: `graph_chat_server.py`, `index.html`, `test_guard.py`, `README.md`, `OVERVIEW.md`, `HANDOFF.md`.
- 커밋에 포함된 새 파일: `demo_prices.yaml`, `load_demo_prices.py`, `test_price.py`, `check_price.cjs`, `screenshots/14-price-compare.png`.
- 커밋 전 최종 검토 완료: 위 11개 파일만 대상, `git diff --check` 통과, 실제 비밀번호·API 키와 임시 브라우저 파일 없음.

사용한 커밋 메시지:

```text
그래프 챗봇에 가격 비교 실험을 추가한다
```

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
# 화면 확인(jsdom). check_links·check_model_pick·check_card_click·check_upload_click·check_price
cd /Users/user/hanwha/opms-chatbot-prototype
node prototype/graph_chat/check_links.cjs prototype/graph_chat/index.html /Users/user/hanwha/ernest_hemingway_OPMS/web/node_modules/jsdom
node prototype/graph_chat/check_price.cjs prototype/graph_chat/index.html /Users/user/hanwha/ernest_hemingway_OPMS/web/node_modules/jsdom
# 실제 질문 시험(8001·8002가 켜져 있어야 함, LLM 비용 발생). 모델은 CHAT_MODEL로 고른다
/Users/user/hanwha/ernest_hemingway_OPMS/.venv/bin/python prototype/graph_chat/eval_site.py 2     # 마지막: Terra 42/42, Luna 40/42
/Users/user/hanwha/ernest_hemingway_OPMS/.venv/bin/python prototype/graph_chat/eval_followup.py    # 마지막: 넘김 12/12
```
마지막 결과: 단위 테스트 78개 통과, jsdom 기존 6·6·9·6가지 + 가격 8가지 통과.
실제 질문: Terra 사이트 안내 12/12 + 기존 사이트 기능 42/42 = **54/54**. 앞 대화는 **12/12**
(첫 실행에서 Open-Meteo가 3회 실패했으나 연결 회복 뒤 날씨 사례 4/4 재확인).
가상 가격은 실제 질문 4개(가격 추이·최저가·가격/납기 비교·이어 묻기) **4/4**.

## 이 실험의 규칙

- **머지하지 않는 실험이다.** CLAUDE.md 원칙 3(LLM 호출 위치)·12(Cypher 문자열 금지)에 어긋나 `prototype/graph_chat/` 밖(`src/registry`, `web/`, `ontology/`)은 바꾸지 않는다.
- push·PR·Jira 댓글 같은 바깥 행동은 사용자에게 먼저 묻고, 팀원에게 보이는 글은 사용자에게 먼저 보여 준다.
- 사이트 쓰기는 **일회용 DB(8002)에서만**, 챗봇은 확인 카드만 만들고 사람이 버튼을 눌러야 실행한다.
- 사이트 값에 새 이름을 짓지 말고 **웹 화면 문구**를 쓴다('바로 승인' 같은 말을 지어냈다가 틀린 적이 있다). 사이트 동작은 짐작하지 말고 실제 상태로 확인한다.
- 사용자의 작업 방식(커밋 메시지 형식, 설명 방식 등)은 사용자의 개인 메모에 있다. 위치는 사용자에게 묻는다.

## 연결된 도구에서 볼 것

- **Jira**(hanhwa-academy-team-one): KAN-110 「[P1·파싱/RAG/에이전트] 챗봇 제작」(이 실험, 11/07·11/08 댓글), KAN-108(멘토 피드백, 출발점),
  KAN-100 「모델 최종 결정」(파이프라인 Luna 확정의 근거와 원칙 "정확도 100%가 우선이고, 그것이 맞으면 최저가"),
  KAN-111(검토 에이전트 자동 승인, 이 실험과 겹칠 수 있음), KAN-107(유사 제품 검색), KAN-109(UI 개선안).
- **GitHub**: 브랜치 `prototype/chatbot-site-tools-1108`(PR 없음). 11/07판은 `prototype/chatbot-cypher-1107`.
- **LangSmith**: 챗봇 서버는 전용 프로젝트 `parts-registry-graph-chat`에 추적한다. 질문·답·도구 입력과 결과가 기록되므로
  샘플 데이터와 일회용 DB에서만 실행한다. 2026-11-08에 추적을 켰으며 그 전 호출은 기록되지 않았다.
