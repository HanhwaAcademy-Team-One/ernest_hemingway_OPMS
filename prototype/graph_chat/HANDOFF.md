# 인수인계: 그래프 챗봇 실험 (2026-11-08 기준)

다른 코딩 에이전트(Codex 등)가 이어서 작업할 때 **먼저 이 파일과 저장소 루트의 `CLAUDE.md`를 읽는다.**
CLAUDE.md의 원칙·금지 사항은 이 실험에도 그대로 적용된다(이 실험이 어기는 원칙 3·12는 아래 '규칙' 참고).
무엇을 만들었는지는 `OVERVIEW.md`(팀원용 요약), 기능별 세부와 시험 결과는 `README.md`에 있다.

## 지금 어디까지 했나

- 작업 폴더: `/Users/user/hanwha/opms-chatbot-prototype`(git worktree), 브랜치 `prototype/chatbot-site-tools-1108`.
  메인 작업 폴더 `/Users/user/hanwha/ernest_hemingway_OPMS`는 다른 브랜치(KAN-88)라 건드리지 않는다.
- origin에 push한 것: `dc2cc91`까지(11/08, PR 없음). 그 뒤 로컬 커밋 3개(`19dfc30`·`2fad5d8`·`2bd83f7`)는 **아직 push 안 함**.
- 커밋 안 한 변경: 사이트 안내 문구 사용자 검토 반영 + 안내 도구 연결(`site_guide.py`, 계획 route `site_guide`, 시험·문서 갱신).
- Jira: KAN-110에 11/08 갱신 댓글을 달았다(OVERVIEW 링크).

## 진행 중인 일: 은행 사이트 챗봇처럼 '사이트 안내' 붙이기

사용자 요청(11/08): FAQ·도움말 답변, 사이트 기능 소개, 그 기능 화면으로 가는 링크.
1. **바로 가기 링크 — 끝남**(`site_links.py`, 커밋 19dfc30). 주소는 코드가 `web/src/App.tsx` 화면 주소 + 서버 값으로만 만든다. LLM은 주소를 쓰지 않는다.
   가상 부품(X-)은 웹 상세가 500으로 깨져 링크를 붙이지 않는다.
2. **안내 문서 — 사용자 검토 반영 완료**(`site_guide.yaml`). 웹 코드와 대조해 업로드 버튼, 실패 후 `다시 처리`, '조치 필요' 묶음,
   '새 문서 등록' 이동 화면을 확정했고 출처(source)를 적었다.
3. **안내 도구 — 연결 완료(커밋 전).** 계획 단계 LLM은 `site_guide.yaml`에서 만든 짧은 목록의 항목 id만 고르고,
   답 문장과 화면 링크는 코드가 만든다(`site_guide.py`). 현재 값·건수 조회는 기존 `site`, 실행 요청은 `site_action`으로 분리한다.
   검토되지 않은 `확인 필요` 문장이 생기면 계획 목록과 답에서 제외한다.
4. **다음:** 질문 표현을 더 늘려 안내 id 선택을 확인하거나, 계획 단계를 '영역 고르기 → 그 영역 도구 설명'으로 나누는 실험을 검토한다.

그 밖의 후보(우선순위 낮음): 계획 단계를 '영역 고르기 → 그 영역 도구 설명'으로 나누기, 질문을 늘린 모델 비교, 남은 사이트 기능(제안 요청·판단, 여러 건, 협력사 업로드, 원본 내려받기).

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
- 일회용 Neo4j 비밀번호는 Claude 세션 임시 폴더의 `neo4j.pw` 파일에 있다(`/private/tmp/claude-501/.../99839b9b-.../scratchpad/graph/neo4j.pw`).
  **값을 출력하거나 커밋하지 않는다.** 재부팅으로 사라졌으면 Neo4j를 README 순서로 새로 만들고 새 비밀번호를 쓴다.
- 챗봇 기본 모델은 Terra(`GRAPH_CHAT_DEFAULT_MODEL`). 사이트 파이프라인 모델(`.env`의 `LLM_MODEL`)은 팀 결정(KAN-100)대로 Luna이고 바꾸지 않는다.

## 확인 명령

```bash
# 단위 테스트(LLM·Neo4j 없이). 메인 폴더에서
cd /Users/user/hanwha/ernest_hemingway_OPMS
PYTHONPATH=../opms-chatbot-prototype/prototype/graph_chat .venv/bin/python -m pytest -q --noconftest ../opms-chatbot-prototype/prototype/graph_chat/
# 화면 확인(jsdom). check_links·check_model_pick·check_card_click·check_upload_click
cd /Users/user/hanwha/opms-chatbot-prototype
node prototype/graph_chat/check_links.cjs prototype/graph_chat/index.html /Users/user/hanwha/ernest_hemingway_OPMS/web/node_modules/jsdom
# 실제 질문 시험(8001·8002가 켜져 있어야 함, LLM 비용 발생). 모델은 CHAT_MODEL로 고른다
/Users/user/hanwha/ernest_hemingway_OPMS/.venv/bin/python prototype/graph_chat/eval_site.py 2     # 마지막: Terra 42/42, Luna 40/42
/Users/user/hanwha/ernest_hemingway_OPMS/.venv/bin/python prototype/graph_chat/eval_followup.py    # 마지막: 넘김 12/12
```
마지막 결과: 단위 테스트 72개 통과, jsdom 6·6·9·6가지 통과.
실제 질문: Terra 사이트 안내 12/12 + 기존 사이트 기능 42/42 = **54/54**. 앞 대화는 **12/12**
(첫 실행에서 Open-Meteo가 3회 실패했으나 연결 회복 뒤 날씨 사례 4/4 재확인).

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
