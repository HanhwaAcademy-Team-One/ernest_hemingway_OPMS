# 그래프 챗봇 실험 (2026-11-07)

"머릿속으로만 상상하지 말고 돌아가는 걸 만들어 보고 고민하자"는 실험이다. **머지하지 않는다.**

질문 → Luna가 Cypher 작성 → 안전 검사 → READ 트랜잭션으로 Neo4j 조회 → 결과 행에 있는 값으로만 답변.
화면에는 답마다 실행한 Cypher와 결과 표를 함께 보여 준다.

## 규칙과의 관계
- CLAUDE.md 원칙 12(Cypher 문자열 금지)와 원칙 3(LLM 호출 위치)에 어긋난다. 그래서 `src/registry` 밖에 두었다.
- 정식 기능으로 가져갈 때는 쓸모가 확인된 질문만 파라미터 바인딩 고정 쿼리로 옮기고, 팀 합의와 문서 반영을 먼저 한다.

## 실행(저장소 루트, 팀 공용 Neo4j를 건드리지 않는 일회용 DB)
```bash
export PW=$(openssl rand -hex 16)
docker run -d --rm --name opms-chatbot-neo4j -p 127.0.0.1:7689:7687 \
  -e NEO4J_AUTH=neo4j/$PW -e NEO4J_PLUGINS='[]' neo4j:5.26.32-community
export NEO4J_URI=bolt://localhost:7689 NEO4J_PASSWORD=$PW DATABASE_URL=sqlite:////tmp/graph-chat-ops.sqlite LANGSMITH_TRACING=false

uv run registry ontology sync
uv run registry seed load
uv run registry seed load --seed-dir data/demo_seed   # data/demo_seed가 있을 때

uv run uvicorn graph_chat_server:app --app-dir prototype/graph_chat --host 127.0.0.1 --port 8001
```
브라우저: http://127.0.0.1:8001/ (`OPENAI_API_KEY`가 환경에 있어야 하고, 모델은 `.env`의 `LLM_MODEL`을 쓴다.)
끄기: 서버를 멈추고 `docker stop opms-chatbot-neo4j` (데이터는 함께 사라진다).

안전 검사 테스트: `PYTHONPATH=prototype/graph_chat uv run pytest -q --noconftest prototype/graph_chat/test_guard.py`

## 호환 관계 실험(가상 데이터)
`demo_relations.yaml`의 너트·와셔 클래스와 부품(`X-` 품번), 조합 규칙 `(:Class)-[:MATES_WITH {match_on, prefer_same, note}]->(:Class)`를
일회용 Neo4j에만 넣는다. 규칙은 클래스 사이에 하나씩 두고, 하위 클래스와 재질 상위 개념(BROADER)을 따라 부품 단위로 풀린다.
```bash
uv run python prototype/graph_chat/load_demo_relations.py   # 위의 NEO4J_URI·NEO4J_PASSWORD 그대로. 팀 개발·평가 주소면 멈춘다
```
서버는 시작할 때 어휘를 읽으므로 적재 뒤에 다시 띄운다.

11/07 확인(질문 9개, 정답은 YAML에서 직접 계산): 7개 맞음, 1개는 맞지만 중복 행, 1개 틀림.
틀린 것은 "X-NUT-003은 어떤 볼트랑 같이 쓸 수 있어?"로, 규칙을 하위 클래스(HexNut)에서 찾아 0행이 나왔다(정답 3건).

프롬프트에 방향 없는 패턴 예시를 넣자 그 질문은 맞았지만, 맞던 질문 둘(P-00000000007 너트, M6 와셔)과 X-WSH-004 질문이 0행이 됐다.
세 쿼리 모두 계층 함정이었다: 하위로 내려갈 곳을 위로 올라감, 하위 클래스(HexNut)를 빼고 'Nut'만 찾음,
한 MATCH에서 같은 SUBCLASS_OF 관계를 두 번 써 Cypher의 관계 중복 금지로 0행. 그래서 앞 프롬프트로 되돌렸다.
결론: 자주 묻는 조합 질문은 LLM이 Cypher를 쓰게 두지 말고, 고정 쿼리(파라미터: 품번·대상 클래스)로 만드는 편이 맞다.

## 고정 쿼리 도구(find_mates) 비교 (11/07)
맞는 부품 질문은 LLM이 Cypher를 쓰지 않고 고정 쿼리 `FIND_MATES`의 입력값(품번 또는 출발 클래스·조건, 찾을 클래스)만 고른다.
입력값은 실행 전에 그래프의 어휘·품번과 맞춰 보고, 틀리면 LLM에게 돌려보내 한 번 고치게 한다. 그 밖의 질문은 지금처럼 Cypher.
`GRAPH_CHAT_MODE=cypher`로 띄우면 모든 질문을 Cypher로 처리한다(비교용).

같은 질문 8개 × 3회, 정답은 YAML에서 계산하고 고정 쿼리에 손으로 입력값을 넣어 확인(조회 결과 행으로 채점):

| 방식 | 맞음 | 평균 시간 |
|---|---|---|
| Cypher만 | 15/24 | 8.2초 |
| 고정 쿼리 + Cypher (1차) | 21/24 | 3.3초 |
| 고정 쿼리 + Cypher ("짝이 없는 부품은 cypher로" 한 줄 추가) | 24/24 | 3.7초 |

- 결과 열 이름을 한글로 바꾼 뒤 다시 채점(8개 × 2회): 15/16. 틀린 1회는 Cypher 경로의 "맞는 너트가 없는 볼트"(볼트 전부를 냄).
- Cypher만 방식은 "M6 육각볼트에 쓸 와셔"를 3번 모두 틀렸고, 앞서 '맞음'으로 센 답에도 육각플랜지볼트가 섞여 있었다.
- "맞는 너트가 없는 볼트"(Cypher 경로)는 같은 질문에 3건(정답)과 15건(전부)을 오갔다. 답변 단계에 조회 목적을 넘기자
  맞는 행은 제대로 설명하지만 틀린 행도 확신 있게 설명한다. 답 문장으로는 틀린 쿼리를 막을 수 없다.
  자주 묻는다면 이것도 고정 쿼리(짝 없는 부품 찾기)로 옮길 후보다.

## 근거 그래프 (11/07)
맞는 부품 찾기(고정 쿼리) 답에만 그 답이 나온 경로를 그린다. 고정 쿼리 `MATES_GRAPH`가 쌍마다 클래스 계층, 조합 규칙,
prefer_same 속성의 개념 계층을 읽고, `graph_layout.py`가 층(규칙 클래스 → 하위 클래스 → 부품 → 개념 → 상위 개념)과
층 안 순서(기준 쪽 왼쪽, 맞는 쪽 오른쪽, 이웃 평균 위치로 정렬)를 정한다. 화면은 그 값으로 SVG를 그리기만 한다(라이브러리 없음).
LLM이 쓴 Cypher 답에는 그리지 않는다. 경로가 맞는지 보장할 수 없어서다. 쌍이 12개를 넘으면 앞의 12개만 그린다.

배치 테스트: `PYTHONPATH=prototype/graph_chat uv run pytest -q --noconftest prototype/graph_chat/test_graph_layout.py`

## 가상 데이터 표시
화면 상단의 '가상 데이터 표시'(기본 꺼짐, 새로고침하면 다시 꺼짐)를 켜면 실험용 가상 데이터를 주황 점선으로 표시한다.
무엇이 가상인지는 서버가 그래프의 표시로 정한다: 부품 `record_origin = prototype_demo`, 클래스 `demo = true`, 조합 규칙 `demo = true`.
그래프의 노드·선, 결과 표의 칸, 답 문장 속 가상 품번·클래스 이름, 카드의 '가상 데이터 포함' 배지에 적용된다.
프로젝트 온톨로지(볼트 클래스·재질 개념)와 시드 부품(P-)은 가상으로 표시하지 않는다. 다만 시드 부품도 팀이 만든 샘플이다.

## 안전장치
1. `check_cypher`: 쓰기·프로시저 키워드, 여러 문장, 내부 라벨(품번 예약·순번·잠금·온톨로지 스냅샷)을 막는다.
2. READ 트랜잭션: 검사를 지나도 쓰기는 Neo4j가 거부한다(`Neo.ClientError.Statement.AccessMode`).
3. 조회 시간 5초, 결과 50행 상한. 질문 300자 상한.
4. 결과가 0행이면 LLM을 부르지 않고 고정 문구로 답한다. '없음'으로 단정하지 않고 쿼리를 확인하라고 한다(틀린 쿼리도 0행을 낸다).

## 알려진 한계
- 틀린 쿼리는 그럴듯한 오답을 낼 수 있다. 화면의 쿼리와 결과 표로 확인해야 한다.
- 그래프에 없는 값은 엉뚱한 곳에서 찾기도 한다. "M99 볼트 있어?"는 나사 규격이 아니라 품번에서 찾았다(답은 "없음"으로 맞았다).
- 질문마다 독립이라 앞 대화를 기억하지 못한다. "그중 제일 긴 거는?"에 앞 결과가 아니라 전체에서 찾아 답하고, 답만 봐서는 알아채기 어렵다.
- 와셔·너트, 호환 관계, 가격은 그래프에 없어 답하지 못한다.
- 어휘를 통째로 프롬프트에 넣으므로 온톨로지가 커지면 다시 설계해야 한다.
