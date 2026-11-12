# parts-registry · 온톨로지 기반 부품 등록 자동화

## 무엇을 만드나
협력사·설계팀이 제각각 쓴 부품 사양서를 온톨로지 규칙으로 분류·추출·정규화·검증하고,
기존 품번과 중복을 찾은 뒤 담당자 검토를 거쳐 Neo4j 부품 마스터에 등록하는 LangGraph 파이프라인.
이름이 아니라 정규화된 핵심 속성으로 중복을 찾는다.

기준 문서는 docs/PRD.md다. 아래 원칙과 PRD가 충돌하면 구현을 멈추고 물어본다.
구조는 PRD의 앵커로 찾는다: #graph(그래프), #state(State), #issues(이슈·무효화 표), #nodes(노드),
#routing(분기), #contract(검토 계약), #web-api(웹 API), #storage·#neo4j·#ops-db(온톨로지·저장소),
#runtime(주입·오류·재실행), #gold(gold test), #done(완료 기준). 절 번호는 바뀔 수 있고 앵커는 바뀌지 않는다.

## 용어
- 클래스(class_code): 부품 종류. HexBolt. 품번과 혼동 금지
- 품번(part_no): 우리 회사 제품 하나의 키. B-10234(기존 품번은 원래 표기), P-00000000001(신규 품번은 P- + 11자리). 신규 품번 순번은 Neo4j(:Sequence)에 있다
- 협력사 품번: 협력사가 부르는 번호. :SupplierPart로 품번에 연결. 비교는 normalize_part_no 키로
- 검토 건(review_id): 등록 전 후보 1건. ULID이고 LangGraph thread_id와 같다. rv-0001은 표시 번호(review_no)일 뿐 키가 아니다
- 온톨로지: 규칙과 어휘. 원본은 ontology/ YAML·CSV, 실행은 버전별 스냅샷(CompiledOntology)
- 제품: 등록 품목(:Part와 그 연결)

## 반드시 지킬 원칙
1. 규칙은 데이터에서 읽는다. 클래스·속성·개념 이름으로 분기하는 코드(if class_code == "HexBolt")를 쓰지 않는다.
   온톨로지 규칙은 ontology/, 파이프라인 품질 이슈의 등급·임계값은 settings.yaml. 매직 넘버 금지.
2. 노드는 State에 고정된 ontology_version의 스냅샷만 본다. 노드는 YAML을 읽지 않는다.
   YAML·CSV는 compile/sync/검사 스크립트, 온톨로지 제안 적용 명령(`registry ontology proposal apply`), 테스트 픽스처만 읽는다.
   적용 명령만 YAML·CSV를 쓰며, LLM 출력을 그대로 쓰지 않고 검사를 통과한 제안을 결정적으로 옮긴다. Neo4j의 온톨로지를 직접 수정하지 않는다.
3. 파이프라인 그래프에서 LLM은 map_class와 extract에서만 부른다. 그래프 밖에서는 온톨로지 제안 서비스(CR-003)와 챗봇 서비스(KAN-110)만 부르고,
   온톨로지 제안 서비스의 출력은 온톨로지 관리자가 적용 명령으로 옮기기 전에는 어디에도 반영하지 않는 제안 데이터다(웹의 등록 판단은 제안 상태와 판단 기록만 바꾼다).
   챗봇에서 LLM은 질문 해석(어떤 스킬을 어떤 인자로 부를지)과 답 문장 작성에만 쓴다. 챗봇은 읽기 전용이며, LLM은 코드가 가져온 사실(facts)에
   없는 값을 쓸 수 없고 코드가 답 문장의 값을 사실과 대조한다. 승인 가능 여부·허용 조치·점수·판정은 LLM이 아니라 서버 값만 쓴다.
   출력은 Pydantic 스키마 + with_structured_output.
   변환·병합·점수·판정은 코드가 한다. LLM이 낸 confidence로 분기하지 않는다.
4. 모든 값은 Evidence를 갖고 methods를 누적한다. 모르면 null, 모호하면 ambiguous 이슈. 추측으로 채우지 않는다.
   단, 표준 표기 관례로 생략된 값을 채우는 두 경우는 예외다: 값 표(lookup)가 있는 속성의 기본 열(피치 생략 = 보통 나사, DECISIONS D28)과
   온톨로지에 생략 관례값(omitted_default)을 둔 개념 속성(나사 방향 생략 = 오른나사, D38). 근거는 evidence.note에 남기고 이슈는 내지 않으며,
   사람이 비운 값·'해당 없음' 명시·null 표기는 채우지 않는다. 관례값은 코드가 아니라 ontology/ 데이터로만 정한다.
5. 사람 수정값은 overrides에만 둔다. LLM 노드는 overrides를 읽지도 쓰지도 않는다.
6. 노드는 자기 단계의 이슈만 issues_by_stage[stage]로 교체해 반환한다. 다른 단계의 이슈를 비우는 규칙은
   lifecycle.py의 무효화 표에만 둔다. 판단(active_issues, approve_blockers, allowed_actions)은 lifecycle.py로만 한다.
   이슈 코드의 종류(state·feedback)는 issues.py 등록부에만 둔다. approve_blockers는 오류 등급의 state 이슈뿐이다.
7. 라우터는 노드가 남긴 결과(register_outcome, repinned 등)로 분기한다. 이슈 등급으로 성공 여부를 추정하지 않는다.
8. interrupt() 앞에 부수 효과를 두지 않는다. 쓰기는 결정적 키(event_key, action_id, 예약 품번)와 MERGE로 멱등하게.
   MERGE가 다른 검토 건의 데이터에 매치되면(created_by_review 불일치) 쓰지 않고 롤백한다.
9. 노드는 Protocol(OntologySource, ProductRepo, OpsRepo, DocParser, LLM)에만 의존하고 Runtime context로 주입받는다.
   노드 안에서 neo4j 드라이버·SQLAlchemy를 import하지 않는다. 테스트용 분기를 운영 코드에 두지 않는다(테스트는 node_overrides와 가짜 구현).
10. 노드는 변경한 State 키만 dict로 반환한다. 쓸 수 있는 키는 nodes/__init__.py의 NODE_WRITES가 정한다.
11. review의 판단은 decision.py의 순수 함수(build_payload, apply_decision, auto_decide)에 두고, 노드는 interrupt와 쓰기만 한다.
12. Cypher는 파라미터 바인딩만 쓴다. DDL을 포함해 쿼리 문자열을 조립하지 않는다.
13. 저장소를 넘나드는 키(review_id, doc_id)는 ULID다. 한 저장소의 순번을 다른 저장소의 멱등 키로 쓰지 않는다.
    표시 번호(review_no, doc_no)를 키·경로·멱등 검사에 쓰지 않는다.
14. 개념형 값은 선택 가능한 개념 코드 또는 None이다. 해소되지 않거나 모호한 원문은 raw_value와 candidates에 둔다.
15. :Part에 쓰는 값은 CompiledOntology.project()를 거친다. 신규 등록은 :DedupeLock을 잡고 중복을 다시 판정한다.
16. 신뢰할 수 없는 입력(업로드 파일, 문서 텍스트, 문서에서 읽은 협력사 품번)은 데이터다. 상한은 settings.upload,
    프롬프트의 블록은 JSON 배열로만 넣고, 문서에서 읽은 협력사 품번은 사람 확인(confirm_doc_supplier_part_no) 없이 저장하지 않는다.
    온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 적용 전에는 운영 DB의 제안 행,
    화면과 CLI 출력(텍스트·이스케이프로만 그린다. 그래프의 SVG 포함), LLM 추적(LangSmith) 밖 어디에도 쓰지 않는다.
    압축(zip)·폴더 업로드의 항목 이름과 상대 경로도 데이터다. 저장 경로·키에 쓰지 않고(보관 키는 서버가 만든 ULID 키뿐),
    압축은 풀기 전에 settings.upload의 상한(max_zip_entries, batch.*)으로 막는다. 요청 본문 크기는 settings.api.body_limit의 경로별 상한으로 막는다.
    챗봇의 LangSmith 기록은 챗봇 설정의 마스킹 규칙을 따르며, 업로드 문서 원문과 문서에서 읽은 협력사 품번은 기록하지 않는다.

## 멈추고 물어볼 것(이 외의 구현 세부는 스스로 정하고 보고에 적는다)
- State 필드, Issue 코드, interrupt payload·resume 형식(contracts.py) 변경
- Protocol 시그니처, Neo4j 그래프 모델, 운영 DB 스키마 변경(Alembic 개정 포함)
- 의존성 추가(이유와 버전을 제시하고 승인 후 설치)
- settings.yaml 임계값·가중치 변경, ontology/ 내용 변경
- 온톨로지 제안 기능으로 만든 변경도 코딩 에이전트가 대신 적용·커밋하지 않는다. 적용과 머지는 온톨로지 관리자가 한다.

## 하지 말 것
- data/gold/, ontology/, 테스트의 기대값을 바꿔서 테스트를 통과시키지 않는다. 기대값이 틀렸다고 판단되면 근거와 함께 보고한다.
- 실패한 테스트를 지우거나 skip하지 않는다. gold의 xfail은 그 체크포인트를 맡은 Step에서 GOLD_STAGES에 추가하는 방식으로만 푼다.
- 프롬프트 본문을 바꾸고 version을 그대로 두지 않는다(versions.lock 테스트가 잡는다).
- 테스트 컨테이너 밖에서 파괴 명령을 실행하지 않는다: docker compose down -v, docker volume rm(registry-postgres·registry-postgres-eval), MATCH (n) DETACH DELETE n,
  사람·에이전트가 psql·스크립트로 운영 PostgreSQL에 직접 실행하는 DROP·TRUNCATE·DELETE 문, data/ 삭제. 평가 DB(Neo4j·PostgreSQL) 초기화는 registry eval prepare로만 한다.
  Studio(langgraph dev)는 .env.studio로만 돌린다.
- API 요청 스레드에서 체크포인터를 읽지 않는다. 검토 화면 데이터는 운영 DB review_payload에서 읽는다.
- .env와 비밀 값을 커밋하거나 출력하지 않는다.
- 뼈대 단계에서 Docling을 추가하지 않는다. 인증은 KAN-124(팀장 승인 11/10)의 범위(계정 파일 + 메모리 세션 + /api/v1 전체 로그인,
  docs/changes/KAN-124-auth.md)로만 둔다: 계정·세션을 운영 DB에 두지 않고, 회원가입·SSO·JWT를 더하지 않는다. 본문에 reviewer를 받는
  새 경로는 auth_guard.bind_reviewer를 거친다(test_auth_api가 라우트 목록으로 확인한다). PostgreSQL은 CR-009(사용자 승인 11/02)의 범위(운영 DB·체크포인터·작업 큐)로만 도입하고,
  Neo4j는 부품·온톨로지의 정본으로 남는다. 운영 DB 코드에서 방언(sqlite·postgresql)으로 분기하는 곳은 dburl.py·SqlOpsRepo의 엔진 생성·
  context.py 조립·schema.py뿐이다. 새 표·열·인덱스는 모델·Alembic 개정·(기존 SQLite 파일용) 고정 DDL 표를 함께 바꾼다.
  web/에 새 UI 라이브러리를 추가하지 않는다(디자인은 web/docs/DESIGN.md와 tailwind 토큰만).
- 온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다. 웹의 제안 판단(A-35)은
  제안 상태(accepted·declined)와 판단 기록만 쓴다. 웹·API·실행기에서 apply·sync를 부르지 않는다.
- 화면에서 판단하지 않는다. 승인 가능 여부·허용 조치·이슈 등급은 서버 값(allowed_actions, approve_blockers, pending_edits, issues, 제안 판단의 allowed·blockers, 적합성 판정 fit 응답(참고용, PDM 같은 외부 화면도 서버 판정만 표시))만 본다.
  제안 그래프의 노드·간선·상태도 서버 값을 그리기만 한다. 노드 좌표만 화면이 대시보드와 같은 힘 기반 배치(d3-force)로 계산하고,
  배치 칸(layer·slot·order)은 키보드 이동 순서에만 쓴다.
  재개 결과는 GET /actions/{action_id}로만 판정한다. 가짜 API(mockServer)는 Step 10에서 지웠다. 웹 개발은 데모 백엔드로 한다.
- FastAPI 라우트에 파이프라인 규칙을 넣지 않는다. 라우트는 service.py와 실행기를 부르고 계약 모델로 응답만 한다.
- contracts/와 web/src/contract.gen.ts는 생성물이다. 직접 고치지 말고 contracts.py를 고친 뒤 다시 생성한다.
- 프론트엔드 패키지는 pnpm으로만 설치한다(npm·yarn 금지, pnpm-lock.yaml 커밋).
- uv run·uv sync가 .venv를 다시 만들려 하면(인터프리터 불일치, 잠긴 파일) 멈추고 묻는다.
  실행 전에 .venv/pyvenv.cfg의 version이 .python-version과 같은지 본다.
- 실패가 이번 변경과 무관하다고 보고하려면, 변경 전 커밋(git worktree)에서 같은 명령을 돌린 결과를 함께 적는다.

## 기술 스택
- 백엔드: Python 3.12+(requires-python >=3.12, .python-version 3.12), uv, langgraph, langchain-core,
  langchain(init_chat_model), langchain-openai, langsmith, langgraph-checkpoint-sqlite, langgraph-checkpoint-postgres,
  neo4j(공식 드라이버), sqlalchemy 2.0, alembic, psycopg[binary] 3, psycopg-pool, pydantic v2,
  fastapi, uvicorn[standard], python-multipart, httpx(테스트), openpyxl, defusedxml(openpyxl이 자동 사용), python-ulid,
  pandas, pyyaml, typer, pytest, testcontainers[neo4j,postgres]
- 프론트엔드: 팀 목업에서 전환. Node.js LTS(.nvmrc), pnpm(packageManager로 고정), Vite 5 + React 18 + TypeScript(strict),
  react-router-dom 6, Tailwind 3(K-PLM 토큰), json-schema-to-typescript(타입 생성), vitest + @testing-library/react, ajv(계약 예시 스키마 검사)
- PostgreSQL(Docker Compose postgres·postgres-eval, 이미지 태그 고정, 127.0.0.1에만 연다)이 운영 DB·체크포인터·작업 큐를 맡는다(CR-009).
  드라이버는 postgresql+psycopg뿐이다. 단위·gold 테스트, 데모 백엔드, 평가 target 기본, Studio는 SQLite로 돈다.
  운영 DB 스키마는 PostgreSQL에서 Alembic(src/registry/migrations)만으로 바꾼다.
- Neo4j Community(이미지 태그 고정, 플러그인 없음, 고유 제약만. neosemantics는 11/02 검토 결과 도입하지 않는다). LLM 모델은 .env의 LLM_MODEL로만 주입(기본 openai:gpt-6.1-terra, 비교 기준선 openai:gpt-6.1-sol. CR-011).
  챗봇은 별도 환경변수 CHAT_LLM_MODEL(기본 openai:gpt-6-luna)로 주입하며 파이프라인 모델과 따로 바꾼다(KAN-110).
  API 키는 ChatGPT Pro의 API 크레딧이 연결된 OpenAI API 조직의 키(OPENAI_API_KEY)를 쓴다(PRD '가정' 2절 D3·D4).
  추론 강도는 settings의 low·medium·high·xhigh만 쓴다(Sol은 none·minimal을 받지 않는다). 구조화 출력은 method="json_schema"를 명시한다.
  코딩 에이전트(Claude Code)는 각자의 Claude Pro 구독으로 쓴다. 둘은 별개다.

## 명령어
- 설치: uv sync
- Neo4j·PostgreSQL: docker compose up -d neo4j postgres (Browser http://localhost:7474) / 평가용: docker compose up -d neo4j-eval postgres-eval
  (.env에 NEO4J_PASSWORD·NEO4J_EVAL_PASSWORD·POSTGRES_PASSWORD·POSTGRES_EVAL_PASSWORD가 모두 있어야 한다)
- 운영 DB·체크포인터 스키마 반영(서버·CLI를 끄고, --apply 없이 먼저 확인): uv run registry migrate schema / uv run registry migrate schema --apply
- 규칙 반영: uv run registry ontology diff / uv run registry ontology sync
- 시드 적재: uv run registry seed load
- 단위 테스트: uv run pytest -q -m "not neo4j" (LLM·Docker·네트워크 없이 통과해야 함)
- gold test: uv run pytest -q tests/gold (LLM·Docker·네트워크 없이)
- 부하 확인(실행기 작업 스레드 2·4, 데모 백엔드, LLM·Docker 없이. 기본 실행에서 빠진다): uv run pytest -q -m load tests/load
- 전체 테스트: uv run pytest -q (testcontainers, Docker 필요)
- PostgreSQL 통합 테스트(Docker 필요, 기본 실행에서 빠진다): uv run pytest -q -m postgres tests/postgres
- 단건 실행: uv run registry run data/specs/<file> [--supplier X --supplier-part-no Y] (X는 data/seed/suppliers.yaml의 코드.
  원본은 보관소(SOURCE_STORE_DIR)에 복사한 뒤 처리하고, 웹 업로드와 같은 상한(settings.upload의 max_bytes·max_name_chars, 확장자 md·txt·xlsx·csv,
  csv는 레코드 수도 max_rows_per_sheet로 막는다)을 적용한다. 한 문서에 부품이 여럿일 수 있으면(CR-012) 분할안 표와 다음 명령을 출력하고 종료 코드 0으로 끝난다.
  사람이 분할안을 확인하기 전에는 아무 검토 건도 처리하지 않는다)
- 분할안 확인(CR-012): uv run registry split show <doc_id|doc_no> / uv run registry split confirm <doc_id|doc_no> --reviewer 이름
  [--no-split] [--use alternative] [--exclude 3,5] [--run] (기본은 이대로 나누기, --exclude는 분할안의 후보 번호. --run이면 확정한 뒤
  같은 문서의 uploaded 검토 건을 후보 번호 순으로 이 명령이 처리하고, 없으면 서버 자동 시작이 이어 간다)
- 재개: uv run registry resume <review_id|review_no> --action approve|edit|set_class|reject [--edits '{...}'] [--link-to P]
  [--accept-conflicts] [--confirm-doc-supplier-part-no] [--class-code C]
- 실패 이어 실행: uv run registry retry <review_id|review_no> [--from-processing] (--from-processing은 processing으로 남은 건을
  서버·CLI가 돌리지 않음을 확인한 뒤에만 쓴다)
- 저장소 정합 확인: uv run registry reconcile [--apply] [--verify-sources] (--verify-sources는 보관 원본 전체의 SHA-256을 다시 계산한다)
- 원본 보관 이전(기존 문서에 보관 키 채우기): uv run registry migrate sources / uv run registry migrate sources --apply
- 검토 대기 묶음 이전: uv run registry migrate review-queue [--apply]
- 데이터 이전 순서(서버·CLI를 끄고 백업한 뒤, 각 명령을 --apply 없이 먼저 확인): migrate schema → migrate reservations → migrate parts →
  migrate review-payloads → migrate review-queue → migrate sources → reconcile
- 클래스 고정 값 채우기(기존 :Part에 constraints의 fixed 값을 채운다. 위 순서 밖의 선택 단계이고 온톨로지 0.20.0 sync 뒤 reconcile 앞에, 서버·CLI를 끄고 한다):
  uv run registry migrate fixed-values [--apply] [--batch-size 500]
- SQLite 운영 DB를 PostgreSQL로 한 번 옮기기(DATABASE_URL이 PostgreSQL이고 비어 있을 때, 서버·CLI를 끄고. 서버는 아래 셋을 마친 뒤 켠다):
  uv run registry migrate ops-db --from sqlite:///data/ops.sqlite [--apply] → uv run registry migrate checkpoints --from data/checkpoints.sqlite [--apply]
  → uv run registry reconcile
- 온톨로지 제안(관리자, 서버와 같은 DATABASE_URL로): uv run registry ontology proposal list [--status accepted(웹 등록 승인 = 반영 대기)] | show <id> | apply <id> [--edited PATH] |
  revert <id> | reject <id> | reset <id> | mark-synced (apply는 커밋하지 않는다. 커밋 → gold·eval → PR·머지 → ontology sync)
- 그래프 확인(.env.studio: 별도 운영 DB·별도 원본 보관 폴더(data/studio/uploads, Studio 그래프 실행에서는 쓰이지 않고
  .env.studio 값으로 CLI run을 돌릴 때만 쓰인다), 평가용 Neo4j, dry_run. 가상 환경도 .venv-studio로 따로 둬 .venv를 잠그지 않는다):
  bash `UV_PROJECT_ENVIRONMENT=.venv-studio PYTHONUTF8=1 uv run langgraph dev` /
  PowerShell `$env:UV_PROJECT_ENVIRONMENT = ".venv-studio"; $env:PYTHONUTF8 = "1"; uv run langgraph dev`
- 평가: uv run registry eval prepare && uv run python eval/run_eval.py --split smoke
- 계약 생성: uv run registry contracts export && pnpm --dir web gen:types
- API: uv run uvicorn registry.api.app:app --host 127.0.0.1 --reload (http://127.0.0.1:8000/api/health)
- 로그인 계정(KAN-124, 화면을 쓰려면 먼저 하나 만든다): uv run registry auth add-user 이름 [--role admin] / passwd 이름 / disable 이름 /
  enable 이름 / list. 공개 배포는 deploy/README.md(HTTPS 권장, HTTP도 로그인된다, PUBLIC_HOST, --proxy-headers)
  개발 PC에서 로그인 없이 띄우기(--reload로 다시 뜰 때마다 로그인하지 않게): .env에 AUTH_DISABLED=1(또는 명령 앞에). 이 PC에서 온 요청이 local-dev(admin)이고
  (다른 주소에서 온 요청은 로그인을 요구한다), PUBLIC_HOST와 함께면 서버가 시작하지 않는다(배포 서버에서 쓰지 않는다)
- 데모 백엔드(Step 10부터, Neo4j·LLM 없이): REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1
- 웹: pnpm --dir web install / pnpm --dir web dev(/api를 127.0.0.1:8000의 데모 백엔드·실제 API로 넘김, 다른 포트면 REGISTRY_API_URL) /
  pnpm --dir web typecheck / pnpm --dir web lint / pnpm --dir web test / pnpm --dir web build

## 코드 규칙
- 타입 힌트 필수, 함수는 짧게, 노드 파일 하나에 노드 하나, 라우터는 State만 읽는 순수 함수
- 로그는 logging, print 금지(CLI 출력 제외)
- 새 기능에는 테스트를 함께. 라우터는 분기마다, 무효화 표는 행마다 테스트
- 경합 테스트는 실행기 동기 모드로 작업 순서를 테스트가 정한다. 스레드 타이밍(sleep)에 기대지 않는다.
  실제 스레드 경합(부하 확인)은 tests/load에 두고 순서와 무관한 결과만 단언한다
- 규칙이 필요한 단위 테스트는 tests/fixtures/ontology를 compile_ontology()로 컴파일해 쓴다. Neo4j가 필요한 테스트만 @pytest.mark.neo4j
- 주석·docstring·커밋 메시지는 한국어, 식별자는 영어
- 이름 규칙: 클래스 PascalCase(HexBolt), 속성 camelCase(threadSize), 개념 영숫자(SUS304), 품번은 원래 표기

## 일하는 방식
- 한 번에 한 Step만 구현한다. 끝나면 완료 기준을 실제로 실행하고 바뀐 파일 / 실행한 명령과 결과 /
  스스로 정한 구현 세부 / 남은 이슈를 보고한 뒤 멈춘다.
- git
  - 브랜치는 사람이 지정하면 그 브랜치를 쓰고, 그 안에서 여러 Step을 진행할 수 있다(이때 Step마다 커밋을 나눈다).
    지정이 없으면 Step마다 최신 main에서 KAN-<번호>-step<N>-<요약> 브랜치를 만든다.
  - push·PR 작업 전에 git fetch와 gh pr view로 PR이 열려 있는지 확인한다. 머지됐거나 닫혔으면 push하지 말고 묻는다
  - 에이전트는 push와 PR 생성까지만 한다. 머지는 사람이 한다
  - 같은 폴더에서 다른 에이전트 세션이 작업 중이면 git worktree로 폴더를 나눈다
