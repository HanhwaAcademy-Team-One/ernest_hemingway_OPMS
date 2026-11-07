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

## 안전장치
1. `check_cypher`: 쓰기·프로시저 키워드, 여러 문장, 내부 라벨(품번 예약·순번·잠금·온톨로지 스냅샷)을 막는다.
2. READ 트랜잭션: 검사를 지나도 쓰기는 Neo4j가 거부한다(`Neo.ClientError.Statement.AccessMode`).
3. 조회 시간 5초, 결과 50행 상한. 질문 300자 상한.
4. 결과가 0행이면 LLM을 부르지 않고 고정 문구로 답한다.

## 알려진 한계
- 틀린 쿼리는 그럴듯한 오답을 낼 수 있다. 화면의 쿼리와 결과 표로 확인해야 한다.
- 그래프에 없는 값은 엉뚱한 곳에서 찾기도 한다. "M99 볼트 있어?"는 나사 규격이 아니라 품번에서 찾았다(답은 "없음"으로 맞았다).
- 질문마다 독립이라 앞 대화를 기억하지 못한다. "그중 제일 긴 거는?"에 앞 결과가 아니라 전체에서 찾아 답하고, 답만 봐서는 알아채기 어렵다.
- 와셔·너트, 호환 관계, 가격은 그래프에 없어 답하지 못한다.
- 어휘를 통째로 프롬프트에 넣으므로 온톨로지가 커지면 다시 설계해야 한다.
