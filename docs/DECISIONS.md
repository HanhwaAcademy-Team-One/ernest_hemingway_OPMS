# 결정 기록 · 부품 등록 자동화 뼈대

`docs/PRD.md`(v0.3.8)의 가정과 부록 B~G, 그리고 변경 요청(CR)의 결정 요약. 절 번호·앵커는 PRD를 가리킨다. CR의 상세 설계는 `docs/changes/`에 있다.

## 가정과 팀 확인 필요 사항

발표 자료와 기획서에 답이 없어 이 문서가 정한 것이다. 1은 팀이 답해야 하는 것, 2는 팀이 답해 확정된 것(10/29~10/30, 구현 중 결정 포함), 3은 이 문서가 정한 가정이다. 1은 '답이 필요한 시점'까지 답이 없으면 '현재 결정'대로 진행한다. 3은 바뀌면 '바뀌면 영향' 열의 섹션만 고친다.

### 1. 팀 확인 필요 (답이 필요한 시점 순)

| # | 질문 | 현재 결정(답이 없을 때의 기본값) | 답이 필요한 시점 | 바뀌면 영향 |
| --- | --- | --- | --- | --- |
| T2 | 사람이 고친 값을 LLM 값으로 되돌리는 조치를 뼈대에 넣을까 | 넣지 않는다. 같은 값을 edit로 다시 넣는다 | Step 0w(계약) | 넣으면 계약에 `clear_overrides: [prop_key]`, `apply_decision` ③에 한 줄 |
| T4 | "8mm"처럼 나사 규격을 지름으로 쓴 표기를 M8로 추정할까 | `value_patterns`로 변환하고 `inferred` 경고 + 중복 판정 상한(suspected) | Step 2a(원본), Step 3(gold) | 변환하지 않으면 properties.yaml에서 패턴 제거, spec_02 gold를 format 오류·후보 없음으로 |
| T6 | 협력사 품번을 문서에서도 읽을까, 입력으로만 받을까 | 공급사는 입력으로 받고, 협력사 품번은 입력이 없으면 문서에서 읽는다 | Step 3(gold), Step 5(추출) | 입력 전용이면 extract의 `supplier_part_no` 제거, spec_05 gold inputs 수정 |
| T7 | 유사 판정 UI 권한(발표 '오늘 결정' 항목) | 뼈대는 로그인 없는 단일 화면. 권한 구분 없음 | 뼈대 이후(웹 연결) | 검토 목록·인증 설계, 계약 변경 없음 |
| T8 | 데모 클래스 4종(볼트·모터·케이블·베어링)(발표 '오늘 결정' 항목) | 뼈대는 육각볼트·육각플랜지볼트 2개, 4종은 뼈대 이후 | 뼈대 완료 전(일정) | 뼈대에 넣으면 Step 2a·3 분량 증가, 모터·케이블은 아래 '이 문서가 정한 가정'의 자료형 확장 선행 필요 |
| T9 | 실제 협력사 사양서로 시연할까. 하면 문서 원문이 OpenAI API와 LangSmith(외부 서비스)로 나간다 | 가상 사양서만 쓴다. 실제 문서는 반출 허락을 받은 것만 | Step 0(설정), 발표 준비 전 | 실제 문서를 쓰면 LangSmith 입력·출력 숨김을 켜고(추적은 남고 본문은 빠진다) DECISIONS에 반출 범위를 적는다 |

### 2. 확정된 결정(팀 답변)

| # | 질문 | 결정 | 영향 |
| --- | --- | --- | --- |
| D1 | 입력 데이터를 제공하나(기획서 질문 1번) | 제공 없음. 가상 사양서를 직접 만든다 | Step 3. 규칙을 쓴 사람이 사양서도 쓰면 gold가 규칙에 맞춰지기 쉽다. 사양서는 온톨로지를 만들지 않은 팀원이 실제 협력사 카탈로그·BOM 양식을 참고해 쓰고, 30~50건 확장 때도 같은 원칙을 지킨다 |
| D2 | Agent의 스키마 자동 추출(기획서 질문 2번) | 확장 기능. 뼈대는 사전 정의 온톨로지 기준 | 2절 범위 표, 개발 순서 끝의 '확장 기능: 스키마 자동 추출'. 초안은 YAML PR로만 나오고 사람이 검수한다 |
| D3 | 사용할 LLM | OpenAI GPT-6.1 Terra(`LLM_MODEL=openai:gpt-6.1-terra`, 11/02 Sol에서 바꿈, D23). 기준선은 GPT-6.1 Sol(`openai:gpt-6.1-sol`, 10/29~11/01 기본값), 더 싼 후보는 GPT-6 Luna(`gpt-6-luna`)를 같은 데이터셋으로 돌린다. 'GPT-6.1 Luna'는 없다(11/02 확인) | Step 0 `.env.example`, Step 5, Step 9, 부록 A(strict 스키마). 아래 비용·인증 참고 |
| D4 | API 비용을 어느 계정에서 낼까 | 팀의 ChatGPT Pro 구독에 딸린 월 API 크레딧을 쓴다(아래). Claude Pro는 월 API 크레딧 대상이 아니어서 LLM을 GPT로 바꿨다 | Step 0(.env의 `OPENAI_API_KEY`) |
| D5 | confirmed 중복을 신규 품번으로 등록해도 되나(구 T1) | 금지. confirmed면 그 품번에 `link_to`하거나 reject만 가능하다. 웹 검토 화면의 선택지는 '기존 품번에 연결 / 신규 등록 / 반려'이고 confirmed면 '신규 등록'이 비활성이다. 핵심 속성이 같은데 다른 부품이면 reject 후 구분 속성을 `key_properties`에 추가하는 규칙 변경으로 해결한다 | 계약에 `register_as_new` 없음, 7절 reserve 2, 9절, Step 0w 화면, Step 1 테스트 l, Step 8 spec_05 테스트 |
| D6 | 등록된 품번의 속성값을 바꾸고 이력을 남길 수 있나 | 확장 기능으로 넣는다. 수정도 검토를 거치고, 바뀔 때마다 `:PartRevision`으로 이전 값을 남긴다. 뼈대에는 계약·운영 DB의 `review_kind` 자리만 둔다 | 2절 범위 표, 9절 `review_kind`, 10.7절 `review_task.kind`, 개발 순서 끝 '확장 기능: 등록 후 속성 변경과 이력' |
| D7 | 이미 만든 프론트엔드 목업을 어떻게 합칠까(10/30) | 목업(K-PLM 디자인, 화면 S-01~S-04)을 웹의 기준으로 삼는다. 경로와 화면 흐름은 목업의 API 초안, 응답 본문은 PRD 계약. FastAPI는 그래프와 화면 사이의 얇은 층 | 9.2절, Step 0w, Step 10 |
| D8 | 제품(펌프·밸브, BOM)과 부품(볼트) 중 무엇을 기준으로 할까(10/30) | 둘 다. 뼈대의 중심은 볼트 부품 등록이고, 제품과 BOM은 부품 마스터 위의 확장 기능으로 설계한다. 목업의 제품·BOM 화면은 기능 플래그로 숨겨 둔다 | 2절 범위 표, 개발 순서 끝 '확장 기능: 제품과 BOM' |
| D9 | 검토 화면에서 고친 값을 언제 서버에 반영할까(10/30) | 화면에서 고침 → '저장'(서버 보관, 라운드 없음) → '서버에 반영'(저장분 전체가 edit 하나, 라운드 1개). 저장분이 있으면 승인할 수 없다. 목업의 0.5초 자동 저장은 없앤다 | 9.2절 A-05·A-12, 10.7절 `draft_edit`, Step 0w·10 |
| D10 | 프론트엔드 스택(10/30) | 목업을 TypeScript(strict) + pnpm으로 전환하고 타입은 계약 JSON Schema에서 생성한다. 의존성 버전은 목업 것을 유지 | Step 0w, CLAUDE.md 기술 스택 |
| D11 | 어떤 오류가 승인을 막나(10/30, Step 1 중) | 이슈를 `state`(지금 값·상태의 문제)와 `feedback`(직전 요청이 안 된 이유)으로 나누고, 오류 등급의 `state`만 승인을 막는다. 되돌아온 이유와 `invalid_decision`은 화면에 이유로만 보인다 | 6절 표·`approve_blockers`, 9절, CLAUDE.md 원칙 6, Step 1 |
| D12 | 검토 화면의 기존 품번 값은 어디서 오나(10/30, Step 1 중) | dedupe가 조회 때 읽은 값을 `DupCandidate.part_values`로 남기고 `build_payload`가 계산한다. review는 저장소를 다시 조회하지 않는다(점수와 화면 값의 일치, 순수 함수 유지, 재개 시 같은 화면) | 5절, 7절 dedupe 8·review, 9절, Step 1·7 |
| D13 | 표면처리 어휘(구 T5)(10/30, Step 5 중) | "Zn" = 아연도금, "ZnCr" = 아연도금+크로메이트(별도 개념)로 확정. LLM이 "Zn"을 모호하다고 답해도 어휘표로 하나로 풀리면 모호로 보지 않는다(부록 A.4에 규칙 추가) | terms.csv·concepts.csv 그대로, 부록 A.4, Step 5 extract |
| D14 | 클래스가 null일 때 매핑 신호(10/30, Step 3 중) | `class_signals = {direct_term: false, distinguishing_ok: false, competing: LLM 답을 후보 목록으로 거른 것, sibling_evidence: []}`, `class_confidence = 0` | 7절 매핑 점수, spec_07 gold, Step 5 map_class |
| D15 | gold 체크포인트를 어느 묶음에 두나(10/30, Step 5 중) | 결과를 실제로 만드는 Step의 묶음에 둔다. 재추출 루프는 normalize(Step 6), 저신뢰 경로(spec_06·07)는 normalize·dedupe 묶음이 없고 path·allowed_actions·최종 정답을 llm 묶음에서 본다. 테스트는 정답지에 있는 (사양서, 묶음)만 돌고 예외 목록은 두지 않는다 | 13.1절(문구 수정 필요), data/gold, tests/gold. 커밋 59a3981 |
| D16 | spec_06 '생지'의 presence(10/30, Step 5 중) | stated_none. 근거는 부록 A 규칙 5('무처리'가 예)이고 '생지'는 is_none 개념 Plain의 표기다. gold 수정은 이번에 한해 승인 | spec_06.llm.json 한 줄. 커밋 eda76d5 |
| D17 | 일시 오류 재시도를 실행당 LLM 호출 상한에 셀까(구 T10)(10/30, Step 9 전) | 세지 않는다. 상한(`llm.max_calls_per_invocation`, 3)은 응답을 받은 호출만 센다. 재시도 정책(11절)의 일시 오류(타임아웃·연결·429·5xx)로 실패한 시도는 세지 않고, 그 횟수는 재시도 정책(`settings.retry.max_attempts`, 노드당 3회)이 묶는다. 스키마 불일치·400류 요청 오류·거부 응답은 모델이 답한 호출이라 세고 재시도하지 않는다. 근거: 상한 3은 논리 예산(매핑 1 + 추출 2)과 같아 여유가 0이다. 재시도를 세면 재추출 사양서(spec_01)가 네트워크 상태에 따라 failed가 되어 3회 반복 평가가 흔들리고, 11절 재시도 정책이 무의미해진다. 상한의 목적(반복 처리 요청의 크레딧 소모 차단)은 재시도 정책의 노드당 최대 3회로 이미 묶인다. SDK 내부 재시도는 끄고(`get_chat_model`의 `max_retries=0`) 노드 재시도 정책 하나로만 묶는다. openai SDK는 기본 2회를 재시도해(408·409·429·5xx·연결·타임아웃) 노드 재시도와 겹치면 호출 하나가 최대 9번 나가고, SDK 안의 재시도는 상한·LangSmith 기록 밖이다 | `llm/client.py`(`CallBudget.check`·`charge`, `invoke_structured`), `tests/unit/test_llm_retry_budget.py`. PRD 11절 '호출 상한' 문장은 다음 개정(v0.3.8)에서 "응답을 받은 호출만 세며, 재시도 정책의 일시 오류 재시도는 세지 않는다"로 고친다 |
| D18 | LLM 요청 타임아웃(10/30, Step 9 전, Step 10 전 갱신) | `settings.llm.request_timeout: 60`(초, 양수만). `get_chat_model`이 `timeout`으로 넘긴다. 처음에는 임시값 120이었고, Step 9 실험 지연(성공 84건, 전체 p99 5.07초·최댓값 5.07초)을 본 뒤 60으로 정했다(10/30 승인). 재추출(`retry_count=1`)·실제 문서 지연 표본이 생기면 다시 정한다. 최악 대기는 노드 재시도 3회 × 60초 = 3분(이전 120초일 때 6분). 근거: 기본값으로는 langchain-openai가 `timeout=None`을 넘겨 SDK가 무제한으로 기다리고, 타임아웃 오류가 나지 않아 노드 재시도(D17)도 돌지 않는다. 참고(10/30 조회): LangSmith `parts-registry-dev`의 LLM 실행 131건 (10/30 06:25~08:59 UTC), 성공 121건 중앙값 3.71초·최댓값 6.73초, 실패 10건은 모두 temperature 400 | `settings.yaml`, `config.py`(`LlmSettings.request_timeout`), `llm/client.py`. PRD 11절에 타임아웃 문장을 더한다(v0.3.8) |
| D19 | temperature를 보낼까(10/30, Step 9 전) | 보내지 않는다. `settings.llm.temperature: null`이면 `get_chat_model` params에서 뺀다. 다른 모델로 비교 실험할 때만 값을 넣는다. `SettingsChatModel`의 거부 설정 빼기는 다른 모델용 안전장치로 남긴다. 근거: GPT-6.1 Sol은 추론 모델이라 temperature를 받지 않는다. 지금까지는 프로세스마다 첫 호출이 400(`Unsupported value: 'temperature'`)으로 거부된 뒤 빼고 다시 불렀다. LangSmith `parts-registry-dev` 조회(10/30): 거부 10건이 모두 서로 다른 trace의 첫 LLM 실행이었고, 같은 trace에서 약 0.01초 뒤 성공 호출이 이어졌다(프로세스 식별은 LangSmith에 없어 '프로세스마다 첫 호출'은 거부 기억이 프로세스 단위라는 구현에서 나온 추정). Step 9 평가 주의: 반복 실행 간 차이는 temperature 0으로 막을 수 없다(추론 모델은 받지 않는다). 반복 간 차이는 `num_repetitions`로 측정하고, 판정은 Step 5의 '반복 통과' 기준(class_code·presence·ambiguous·인용 원문)처럼 흔들려도 되는 값과 안 되는 값을 나눠 한다 | `settings.yaml`, `config.py`(`LlmSettings.temperature: float | None`), `llm/client.py`. PRD 부록 A 머리말·Step 0 settings의 'temperature 0'을 v0.3.8에서 고친다 |
| D20 | `:PartReservation` 그래프 모델(10/30, Step 8 수정) | B안: 번호마다 노드 하나 `(:PartReservation {part_no, review_id, status: 'active'|'void', created_at, voided_at, void_reason})`. review_id마다 active는 최대 하나, 폐기 번호는 재사용하지 않는다(순번이 되돌려져도 이미 예약된 번호는 건너뛴다). 고유 제약은 `PartReservation.review_id` 대신 `PartReservation.part_no`(`part_reservation_part_no`) + `review_id` 일반 인덱스(`part_reservation_review_id`). `void_reservation(review_id, part_no, reason)`의 reason은 issues.py에 등록된 이슈 코드(register는 `part_no_collision`). 잠금 순서: 한 쓰기 트랜잭션에서 ① `:Sequence`에 쓰기 잠금 ② 이 review_id의 active 조회 ③ 있으면 그 번호 ④ 없으면 순번부터 후보 `RESERVE_SCAN_WINDOW`(1000)개를 쿼리 하나(`FIRST_FREE_PART_NO`)로 살펴 예약되지 않은(active·void 없는) 첫 번호로 active 노드를 만들고 순번을 그 다음으로 맞춘다. 창 안이 모두 예약돼 있으면 `ReservationWindowFull`로 예약 없이 멈춘다(10/30 추가, 아래 'PRD와 다르게 한 것'). 잠금을 확인보다 먼저 잡아 같은 review_id의 동시 예약이 둘 다 'active 없음'을 보지 않게 한다. 이전: `registry migrate reservations`(기본 dry run, `--apply`면 `ddl.ALL`로 예전 제약을 지우고 새 제약·인덱스를 만든 뒤 voided의 번호마다 void 노드(`void_reason=null`, `migrated_at`)를 만들고 voided를 지운다. 다시 돌리면 변화 0). 운영 Neo4j(10/30 dry run): 바뀔 노드 0개. 이유: 폐기 시각·이유 보존, 메모리 저장소와 같은 모델, PRD 10.3절 status 설계와 일치 | `ontology/ddl.py`, `stores/product_queries.py`·`product_repo.py`·`memory_product_repo.py`·`reservation_migration.py`, `nodes/register.py`, `cli.py`. PRD 10.3·10.6절, Step 2a·Step 8 문구(v0.3.8). CR-001(10/31)이 `origin`·`used`·`used_at`을 더하고, 폐기 사유를 이슈 코드와 분리한 목록(`rejected`·`linked`·`part_no_collision`)으로 바꾸고, `void_reservation`을 `void_active_reservation(review_id, reason)`으로 바꿨다(아래 'CR-001 품번 체계') |
| D21 | spec_06 클래스 null을 허용 답으로 둘까(10/30, Step 10 전) | 두지 않는다(보류). 원문에 머리 형상이 없는 사양서(spec_06)에서 모델이 클래스를 null로 답하는 것을 허용 답으로 만들지 않는다. 사람이 set_class로 확인하는 흐름이 맞고, class_match 감점(Step 9 기준 0.875)은 알려진 결과로 둔다. 점수를 올리려고 프롬프트를 추측하는 방향으로 고치지 않는다(원칙 4). 코드·gold·평가자는 바꾸지 않았다 | 기록만(`README.md` 평가 절에 실험 비교 때 주의 한 줄) |
| D22 | 업로드한 협력사 품번을 운영 DB 어디에 둘까(10/31, Step 10 사후 승인) | `source_doc.supplier_part_no` 컬럼(nullable)을 더한다. `OpsRepo.add_source_doc(..., supplier_part_no=None)`로 쓰고 처리 시작(A-02) 때 그래프 입력으로 넘긴다. 이미 있는 SQLite 파일에는 `SqlOpsRepo`가 엔진을 처음 만들 때(프로세스마다 첫 사용 때 한 번) `create_all` 뒤 `_add_missing_columns`가 컬럼 목록을 읽어 없을 때만 고정 DDL(`ALTER TABLE source_doc ADD COLUMN supplier_part_no VARCHAR`)을 실행한다. 있으면 건너뛰고, 기존 행의 값은 null이다. 근거: 화면과 계약(`DocumentView.supplier_part_no`)이 업로드 때 협력사 품번을 보내는데, 업로드(A-01)와 처리 시작 사이에 둘 곳이 PRD 10.7절 표에 없다. 이 값은 사람이 업로드 폼에 넣은 입력값이라 원칙 16(문서에서 읽은 협력사 품번은 사람 확인 없이 저장하지 않는다)과 무관하다 | 운영 DB `source_doc`, `stores/ops_repo.py`(`_ADD_COLUMNS`), `test_add_missing_columns_is_idempotent`(새 파일·이전 파일, 두 번 열기). 10/31 `data/ops.sqlite`에 더해졌다. PRD 10.7절은 v0.3.9 |
| D23 | 기본 LLM을 낮출까(11/02, CR-011, 사용자 요청 "6.1 terra나 luna로") | GPT-6.1 Terra(`openai:gpt-6.1-terra`)로 바꾼다. `reasoning_effort: low`, `temperature: null`은 그대로. 근거: 단가가 Sol의 정확히 1/2(입력 $1·캐시 $0.05·출력 $5), 같은 6.1 세대(컨텍스트·최대 출력·엔드포인트 같음), low·json_schema 구조화 출력을 받고, langchain-openai 1.7.3·openai 3.41.0에서 Sol과 같은 Chat Completions 경로(오프라인 payload 비교). 'GPT-6.1 Luna'는 공식 가격표·모델 페이지·변경 기록에 없다(모델 페이지 404). GPT-6 Luna(`gpt-6-luna`)는 1/20 단가지만 한 세대 앞 소형 모델이라 평가 후보로만 두고, smoke 3회가 기준선을 모두 맞춘 뒤에도 full 분할에서 다시 본 다음 정한다. **확정 조건**: smoke 3회 평가가 Sol 기준선(10/30, Step 9)과 같을 것(오류 0, class_match ≥ 0.875이고 어긋남은 spec_06만, prop_accuracy·issue_f1·duplicate_verdict_accuracy 1.000, no_fabrication 0.000, 3회 사이 class_code·presence·ambiguous·인용 원문이 흔들리지 않음, 매핑 경로 0.70 기준이 바뀐 사양서 없음, p99 지연이 60초보다 한참 아래). 평가는 키가 있어야 해 사용자가 돌리고 결과를 이 행과 아래 '실측(11/xx, Terra)'에 채운다. 못 맞추면 `.env`에 `LLM_MODEL=openai:gpt-6.1-sol`로 되돌리고 (기본값 되돌림은 config·.env.example·test_config 한 줄씩) 원인 사양서·필드를 여기에 남긴다. **승인된 사양 변경**: 기본값이 바뀌어 `tests/unit/test_config.py`의 기대값을 `openai:gpt-6.1-terra`로 바꿨다(테스트를 통과시키려는 수정이 아니다, CR-002와 같은 방식). 프롬프트 본문·versions.lock·gold는 그대로 | `config.py`(`LLM_MODEL` 기본값·`LlmSettings` 주석), `.env.example`, `tests/unit/test_config.py`, `settings.yaml`·`llm/client.py` 주석, CLAUDE.md 기술 스택(슈퍼바이저 반영), PRD 머리말 상자와 7곳, 설계 `docs/changes/CR-011-llm-model.md` |
| D24 | 검토 화면에서 비운 칸(null)의 의미(11/03) | 근거 부족으로 값을 두지 않음(presence=not_found). '해당 없음'은 사람이 is_none 개념을 직접 고른다. 원문의 '해당 없음' 추출(stated_none → is_none 개념)은 그대로. **승인된 사양 변경**: 사람 null의 presence가 바뀌어 `tests/unit/test_decision.py`(`test_edits_merge_by_key_over_two_rounds`)의 기대값을 `stated_none`에서 `not_found`로 바꿨다(테스트를 통과시키려는 수정이 아니다, D23과 같은 방식). 화면이 빈 칸을 `null`로 보내는지는 `web/src/test/review.test.tsx`의 새 테스트 5개가 본다. 프롬프트·versions.lock·gold는 그대로. 비운 칸은 원문 인용(raw_text)을 남기지 않고 위치(block_id)만 남기며 evidence.note에 '검토자가 비움'을 적는다. 비운 이유(근거 부족·나중에 확인)는 서버가 구분하지 않고 승인·반려 메모로 남긴다. 화면은 사람 값을 원문 여부 대신 '검토자 입력'으로, 사람 값이면서 not_found인 칸을 '검토자가 비움'으로 보인다. | PRD 9절(#contract), decision.py _human_value, contracts.py DraftEditsIn, ReviewPage.tsx save(), tests/unit/test_decision.py, web/src/test/review.test.tsx, PropertyTable.tsx, tests/unit/test_normalize_validate.py |
| D25 | 시작 대기 문서를 누가 시작하나(11/04, KAN-96) | 서버가 자동으로 시작한다(`api/auto_start.py`). 대기열은 나누지 않고, 기다리는 작업이 `api.auto_start.max_waiting`(2)보다 적을 때만 넣어 사람 작업 앞의 자동 시작 작업을 그 수로 묶는다. 깨우기는 작업 끝·업로드·서버 시작이고, 오류로 끝난 회차만 `retry_seconds`(30) 뒤에 다시 본다(할 일이 없으면 운영 DB를 읽지 않는다). `failed`는 다시 넣지 않는다. 화면 자동 시작(문서 현황이 A-02를 주기적으로 부름)은 화면이 열려 있을 때만 진행되고 끄기가 브라우저마다 따로라 택하지 않았다. 업로드 화면은 A-02를 부르지 않는다(업로드가 자동 시작을 깨워 화면의 A-02가 409에 진다). CLI `run`은 기록 직후 `claim_review`로 진입한다(자동 시작과 같은 thread를 함께 돌리지 않게). **승인된 사양 변경**: CR-006 H32·H34의 '처리 시작은 자동으로 하지 않는다'를 대신한다. 업로드 화면이 A-02를 부른다는 전제의 `web/src/test/upload.test.tsx` 기대값을 바꾸고, A-02 429·QUEUE_FULL 안내 테스트 2건을 지웠다(테스트를 통과시키려는 수정이 아니다, D24와 같은 방식). 계약·State·스키마는 그대로. 새 것은 settings `api.auto_start`, `OpsRepo.oldest_uploaded`, `Runner.subscribe`·`notify`, `requests.submit_start` | PRD #web-api(A-02·A-26), 9.2절 '실행기'·'자동 시작', CR-006 '처리 시작', settings.yaml, config.py, api/auto_start.py, api/runner.py, api/requests.py, api/batches.py, api/app.py, cli.py, stores/ops_repo.py, StatusPage.tsx, UploadPage.tsx, tests/unit/test_auto_start.py, test_cli_run.py, test_config.py, web/src/test/upload.test.tsx, status.test.tsx |
| D26 | 온톨로지 제안을 누가 요청하나(11/05, KAN-88, 데모 리뷰 O2) | **기본은 꺼짐**(settings `ontology_proposal.auto_request: false`, 11/05 PR #15 리뷰 뒤): 실측에서 기본 모델(Terra) 제안 6회 중 1회가 검사 탈락(`invalid`)했고, 켜 두면 검토자가 요청하지 않은 '제안 검사 실패'와 부품이 아닌 문서의 빈 제안이 화면에 보인다. 제안 품질(코드 칸 깨짐)을 고친 뒤 켠다. 켜면 생성까지만 자동이다. 파이프라인 작업이 검토 대기로 끝나면 서버가 A-17과 같은 키·같은 조건(검토 대기·추출 전·map_class 저신뢰)으로 제안을 요청한다(`api/auto_propose.py`, `Runner.subscribe_review`, 판단은 `followup.auto_request_allowed`). 검토 건마다 처음 한 번이다: 이 검토 건의 제안이 하나라도 있으면(실패·다른 라운드 포함) 자동으로 하지 않고, 실패 재요청·다음 라운드는 검토자가 버튼으로 한다(LLM 비용 상한을 '저신뢰 검토 건 수'로 묶는다). 요청자 `requested_by`는 "자동"이다. 대기열이 가득 찼으면 쓰지 않고 넘긴다(버튼은 켜진 채). 반영(apply·sync)은 그대로 관리자 CLI이고, 실행기·API는 apply·sync를 부르지 않는다(E41 정적 테스트 그대로). 수명 주기는 실행기를 시작하기 전에 건다(시작 직후 회수된 작업의 알림을 놓치지 않게, PR #15 리뷰 1). 알림은 프로세스 메모리 안에서만 일어나 작업 행 done 뒤 알림 전에 죽으면 그 건은 버튼만 남는다(의도한 설계). 켜면 zip·폴더 일괄 업로드는 저신뢰 문서마다 제안 호출(`max_calls` 이하)이 나가 `settings.upload.batch` 상한이 사실상 비용 상한이다. **승인된 사양 변경**: CR-003 E2('트리거는 검토자 버튼만', 대안 '저신뢰마다 자동'은 비용·문서 주입 위험으로 기각)를 대신한다. 요청 근거: [KAN-88](https://hanhwa-academy-team-one.atlassian.net/browse/KAN-88)(팀장 작성 11/02, 출처 2026-11-02 데모 리뷰 회의록 O2, 결과 '조건에 맞는 건에서 제안을 자동 생성'). 세부(검토 건당 처음 1회, 요청자 "자동", 기본 꺼짐)는 담당자가 정하고 PR #15 리뷰에서 확인한다. 문서 주입 위험은 그대로 막힌다: 제안은 도구 없는 구조화 출력 1회이고 블록은 JSON 배열로만 넣으며, 제안 문장은 반영 전에는 운영 DB 제안 행·화면·LangSmith 밖에 쓰이지 않는다. 켜면 데모 백엔드에서는 준비된 제안 응답이 없는 저신뢰 문서 두 개(`spec_06_bolt_generic.md`, `spec_07_not_a_part.txt`)가 처리 직후 `failed(no_prepared_response)`로 보인다(전에는 버튼을 눌러야 보였다). 부품이 아닌 문서도 저신뢰로 멈추면 자동 요청 대상이다: 조건이 '부품이 아님'과 '맞는 클래스 없음'을 가르지 않는다(CR-003 점검 G3, 미결 그대로). 이때 LLM이 '제안할 근거 없음'으로 빈 제안을 내면 `invalid(empty)`로 남고, `invalid`는 재요청 대상이 아니므로 그 라운드의 버튼도 꺼진다. 실측(11/05, 추론 low, `REGISTER_MODE=dry_run`, 승인하지 않음, 육각너트 사양서 `data/demo/proposals/nut_spec.md`): 기본 모델 `openai:gpt-6.1-terra`(D23) 6회 중 5회 `draft`(경고만)·1회 `invalid`, 평가 후보 `openai:gpt-6-luna` 6회 중 4회 `draft`·2회 `invalid`. `invalid` 3회는 모두 첫 제약의 속성 이름이 `threadSize` 뒤에 글자가 붙은 채 나와(`threadSize「},{`, `threadSize agnostic?`, `threadSize MISTAKEPLACEHOLDER.`) 검사가 거부했다. 구조화 출력(strict)은 형식만 지키고 `prop` 같은 자유 문자열의 내용은 지키지 않는다. 납기·견적 메일(`spec_07_not_a_part.txt`, Luna) 1회는 `invalid(empty)`. 제안 1건의 LLM 비용은 Terra 약 $0.003~0.007, Luna 약 $0.0003~0.0008이다(LangSmith). 계약·State·운영 DB 스키마·프롬프트는 그대로. 새 것은 settings `ontology_proposal.auto_request`, `Runner.subscribe_review`, `followup.auto_request_allowed`·`AUTO_REQUESTER`, `api/auto_propose.py` | PRD 맨 앞 'CR-003 변경' 4, #graph, 9.2절 '실행기'·'제안 자동 요청'·'온톨로지 제안', 10.2절 settings `ontology_proposal`, '확장 기능: 스키마 자동 추출', CR-003 설계서 끝, settings.yaml, config.py, api/auto_propose.py, api/runner.py, api/app.py, proposals/followup.py, tests/unit/test_auto_propose.py, test_followup.py, test_runner_durable.py(회수된 start의 settled도 알림), test_config.py |
| D27 | 길이 300 mm를 넘는 볼트를 등록할 수 있게 할까(11/05, KAN-102, 팀 웹 테스트에서 300 mm 초과가 흔하다고 확인) | 등록할 수 있게 하되 확인을 요청한다. 3 mm 미만은 그대로 오류(승인 불가), 300 mm 초과는 길이와 관계없이 경고(승인 가능). 위 한도는 두지 않는다(1000 mm 절대 한도를 검토했으나 팀이 필요 없다고 판단). `constraints.yaml`의 Bolt.length에서 `max`(300)를 지우고, 300 mm 기준은 새 규칙 `length_over_300`(새 규칙 유형 `max_warn`, 이슈 코드는 기존 `cross_rule` 재사용, 문구 '길이 300mm 초과: 특수 규격인지 확인하세요')으로 둔다. 제약의 등급 덮어쓰기(`severity: {out_of_range: warning}`)는 아래 한도(3 mm 미만)까지 경고가 되어 택하지 않았다. 온톨로지 0.4.0 → 0.6.0(minor. 1000 mm 한도를 둔 0.5.0을 개발 Neo4j에서 시험했으므로 같은 번호를 다시 쓰지 않는다). **승인된 기대값 변경**: spec_08(400 mm)의 길이 이슈가 `out_of_range:length`(error) → `cross_rule:length`(warning)가 되어 gold·검토 대기 묶음(blocked → approvable)을 바꿨고, 400 mm를 '범위 밖' 예로 쓰던 단위 테스트는 같은 의도를 지키도록 아래 한도 밖인 2 mm로 바꿨다(테스트를 통과시키려는 수정이 아니다, D24와 같은 방식). 계약·State·스키마는 그대로 | ontology/constraints.yaml, rules.yaml, ontology.yaml, src/registry/ontology/rules/max_warn.py, tests/unit/test_rule_max_warn.py, tests/fixtures/ontology, tests/fixtures/proposals/expected, data/gold/spec_08_rule_violations.json, PRD 부록·Step 3 gold 설명, data/samples/README.md |
| D28 | 사양서에 피치가 없으면 어떻게 할까(11/05, KAN-104, 볼트·너트 짝 찾기를 위해 피치가 필요한데 gold 8개 중 7개·시드 4개 모두 피치가 없음) | ISO 미터 나사 표기 관례(피치 생략 = 보통 나사)를 온톨로지의 **값 표**(`properties.yaml` pitch의 `lookup`)로 둔다. 원문에 피치가 없으면 그 규격의 보통 나사 피치를 **관례로 채운다**. 이것은 원칙 4('추측으로 채우지 않는다')의 **의도된 예외**이고 **`lookup`이 있는 속성만** 해당한다. 단위 생략을 기준 단위로 읽는 `assume_unit`과 같은 성격이라 이슈 없이 근거만 `evidence.note`에 남긴다(`presence`는 `not_found`, `raw_text`는 null 그대로). '세목'처럼 열 이름만 오면 그 열에서 고르고(하나면 `inferred`, 여럿이면 값을 비우고 `ambiguous`), 숫자 피치가 표에 없으면 `cross_rule` 경고. 사람이 비운 값·`stated_none`·null 표기는 채우지 않는다(원칙 5). 표는 ISO 261의 M3~M24 보통·가는 나사 피치 전부(조합은 ISO 724 표와 같다, 리뷰에서 가는 나사 누락을 짚어 보강). `m8_pitch` 규칙은 표로 옮겨 지웠고, 피치 검사 등급은 이제 `constraints.yaml`의 `severity.cross_rule`로 올린다. 버린 대안: 피치를 바로 필수로(테스트 1,048개 실패), 채운 값마다 `inferred` 경고(정상 문서마다 경고가 붙음). 남은 일: 관례로 채운 값을 서버가 구분해 주는 표시(`filled_by` 등, 계약 변경이라 Front와 합의), 피치 필수화. 온톨로지 0.6.0 → 0.7.0. State·계약·이슈 코드·Neo4j 그래프 모델은 그대로. 0.6.0 이하 스냅샷은 `lookup`이 없으면 해시에서 빼서 그대로 읽는다. **승인된 기대값 변경**: gold spec_01~05의 피치(M10 1.5, M8 1.25) | ontology/properties.yaml·rules.yaml·vocab/concepts.csv·terms.csv·ontology.yaml, src/registry/ontology/spec.py·compile.py·compiled.py·validation.py·lint.py, src/registry/normalizing.py, nodes/normalize.py, proposals/check.py, tests/unit/test_pitch_lookup.py, tests/fixtures/ontology, tests/fixtures/proposals/expected, data/gold/spec_01~05, PRD 10.1절·부록·10.2절 예시·6절 cross_rule·Step 6 |
| D29 | 너트를 어떻게 더할까(11/09, KAN-112, 볼트·너트 짝 찾기의 앞 단계) | **육각너트·육각플랜지너트 두 리프만** 더한다(볼트 두 리프와 짝이 맞는 종류. 풀림방지너트·캡너트 등은 새 개념·속성이 필요해 뒤로). Fastener 아래 계열 뿌리 `Nut`, 중복 기준은 threadSize(블로킹)·pitch·material·surfaceTreatment, 필수는 threadSize·material·surfaceTreatment·strengthGrade, HexFlangeNut은 HexFlangeBolt처럼 flangeDiameter로 구분한다. 새 속성은 `nutHeight` 하나이고 나머지는 볼트와 같은 속성을 함께 써서 값이 같은 형식으로 저장된다(짝 찾기 전제). 피치 표(D28)는 pitch 속성에 붙어 있어 너트에도 그대로 적용된다. **볼트 중복 기준에도 pitch를 넣는다**(너트와 기준을 맞춤): 피치만 다른 볼트는 확정(confirmed) 대신 의심(suspected)이고, 문서의 피치가 비면 확정하지 않는다(capped). 기존 품번에 피치가 없으면 비교에서 빠져 기존 판정은 그대로다. pitch는 여전히 필수가 아니다. 온톨로지 0.7.0 → 0.8.0(minor). **온톨로지 제안(CR-003) 시험**: 너트가 실제로 생겨 '없는 HexNut을 제안하는 흐름'을 실제 원본으로 시험할 수 없으므로 제안 테스트의 기준을 너트 추가 전 사본(`tests/fixtures/proposals/base_ontology`)으로 고정하고, 데모 예시는 너트 계열 아래 새 종류를 제안하는 **풀림방지너트**(Nut 아래 LockNut, 구분 속성 insertMaterial)로 바꾼다. 풀림방지너트는 예시 문서일 뿐 온톨로지에 더하지 않는다. 버린 대안: 제안 예시를 다른 종류로 전부 다시 만들기(기대 파일·응답·사양서 전체 재작성). **승인된 기대값 변경**: 너트를 '없는 클래스' 예로 쓰던 테스트는 Rivet·BlindRivet·Standoff로, 목록·개수(클래스·후보·검색 범위·Neo4j 클래스 수), 분할 테스트의 시험 표 셋째 행(육각너트 → 리벳, 기존 기대값 유지)과 너트 행 새 테스트. 작업 중 찾은 것: 컴파일러가 펼친 등급표를 원본 파일 순서로 둬 source_of로 되살린 원본과 not_additive 문구 순서가 달랐다(해시는 같음). 코드순으로 고쳤다. State·계약·이슈 코드·Neo4j 그래프 모델은 그대로 | ontology/classes.yaml·constraints.yaml·properties.yaml·vocab/terms.csv·ontology.yaml, src/registry/ontology/compile.py, tests/fixtures/ontology, tests/fixtures/proposals(base_ontology·lock_nut_spec), data/demo, tests/proposal_util.py·api_util.py·part_search_util.py, 테스트 다수(KAN-112 커밋들), PRD 범위 표·부록·데모 설명, data/samples/README.md |
| D30 | 피치를 필수로 할까, 피치 없는 기존 품번과의 중복 판정은(11/09, KAN-112, 팀장 검토) | **Bolt·Nut의 pitch를 필수**(`constraints.yaml` required: true)로 바꾸고 0.9.0으로 올린다(0.8.0은 머지 전 로컬 sync에 썼다). 관례 채우기(D28)는 그대로 둔다: 원문에 피치가 없으면 표가 먼저 채우고 validate가 필수를 보므로, 표로도 못 채운 경우(표에 없는 규격, 사람이 비운 값)만 missing_required다. 시드 3건에 보통 나사 피치(M8 1.25, M10 1.5)를 넣는다(없으면 시드 적재가 거부된다). **중복 판정 빈틈**: 기존 품번 쪽 핵심 속성 값이 없으면 그 속성이 비교에서 빠져 나머지만 같아도 1.0 confirmed였다(문서 쪽만 capped를 봤다). 기존 품번 쪽 값이 하나라도 없으면 그 후보도 capped(최대 suspected)로 한다(`similarity.part_incomplete`). 필수는 새 등록에만 걸리므로 이 보완이 있어야 옛 품번과의 오판이 막힌다. 기대값 변경: gold spec_02·03·04의 두 번째 후보 점수 0.75 → 0.8(시드 피치가 비교에 들어가 3/4 → 4/5, 판정 그대로). 피치 없는 기존 품번은 sync의 재검사 보고에 나온다(sync를 막지 않음) | 필수만(옛 품번 오판이 남는다), 관례 채우기 없애기(피치 생략 사양서 대부분이 승인 불가, 값은 같다), 관례값을 inferred로(D28 원칙 변경) |
| D31 | 자동 승인 범위(구 T3, 발표 '오늘 결정' 항목)(11/09, KAN-111·CR-013) | **검토 에이전트**: LLM을 부르지 않는 결정적 규칙 판정(`agent_review.assess`, 저장된 검토 payload만 본다)이 '에이전트 승인'이면 사람 없이 승인·등록한다(`.env`의 `REVIEW_MODE=agent`일 때만, 기본은 `interrupt`로 전건 검토). 에이전트 승인 기준: 처음 검토(라운드 1)·사람 수정값 없음·클래스 정해짐, 활성 이슈 0건(경고 포함, 확정 중복 경고만 예외), 중복은 후보 없음(신규) 또는 최고 점수 확정 중복 1건에 연결(동점 없음·속성 충돌 없음·핵심 속성 모두 비교·클래스 같음·협력사 품번 근거 아님). 처음에는 신규만 자동으로 했다가 같은 날 연결까지 넓혔다(사용자 결정). 판정은 저장하지 않고 읽을 때 계산한다(E24, 계약 `contract_version` "5" 유지, 하위 호환). 자동 승인 건은 검토 대기를 거치지 않고(stage_review가 상태를 바꾸지 않음) 등록 단계에서 되돌아오면 stage_review를 거쳐 검토 대기로 간다(멈춘 건은 늘 in_review). 감사 기록: 결정(`review_action`, 승인자 `agent`, 근거는 메모)을 먼저, 그 라운드 payload를 뒤에 남긴다(웹 재개가 끼어들지 않게). 일치율은 `registry agent report`(담당자 첫 결정과 비교, 중복 다시 확인 뒤 결정은 참고). 운영에서 켜는 기준은 팀이 정한다(정하기 전 예시: 비교 대상 50건 이상·심각한 불일치 0). 범위 밖: 한 문서 여러 품목, 협력사 기능, 검토 화면 근거 패널(프론트엔드), 이미 대기 중인 건 일괄 승인. 알려진 한계: 규칙으로 못 잡는 추출 오류는 그대로 등록되고 잘못 등록된 품번을 되돌리는 기능이 아직 없다. **승인된 기대값 변경**: 검토 대기 묶음 5 → 6(새 항목만 더함), 데모 파이프라인의 spec_01·spec_04 묶음이 `agent_approved`(`test_api_review_queue.py`), 목록은 설계서 '승인된 기대값 변경' | `src/registry/agent_review.py`·`agent_report.py`·`stores/agent_report_rows.py`(새), `contracts.py`(`AgentAssessment`·`agent_approved`), `decision.agent_decide`, `nodes/review.py`·`stage_review.py`, `routing.back_to_human`, `config.ReviewMode`, `review_queue.py`, `api/views.py`, `cli.py`(`agent report`), 웹 `QueueRow.tsx`·`query.ts`, `.env.example`, PRD 맨 앞 'CR-013 변경'·#nodes·#routing, 설계 `docs/changes/CR-013-agent-review.md`. 배포 뒤 `registry migrate review-queue --apply` |
| D32 | 와셔를 어떻게 더할까(11/09, KAN-115) | **평와셔·스프링와셔 두 리프**를 Fastener 아래 계열 뿌리 `Washer`로 더한다. 호칭은 `threadSize` 재사용(M8용 = M8, 볼트·너트와 같은 값이라 뒤에 짝 맞추기를 같은 속성으로 한다. 화면 라벨 '나사 규격'은 그대로). 중복 기준은 threadSize(블로킹)·innerDiameter·outerDiameter·thickness·material·surfaceTreatment, 필수는 threadSize·material·surfaceTreatment·innerDiameter·outerDiameter·thickness. 내경·외경·두께는 중복 기준이라 필수로 두어 와셔 품번마다 치수가 있게 한다. 내경이 중복 기준에 있어야 나머지가 같고 구멍만 다른 비표준 와셔(M8에 9.0)가 표준 와셔(8.4)에 확정 연결되지 않는다(PR 리뷰 반영)(치수 없는 견적서 행은 승인 전에 담당자가 표준표를 보고 채운다. 표준품 내경은 호칭으로 정해진다, M8 → 8.4). 자유 높이는 선택(mm)이고 중복 기준에 넣지 않는다: 선택 속성이 중복 기준에 있으면 그 값이 없는 문서(대부분)가 늘 capped라 스프링와셔가 확정 중복이 되지 않고, 같은 호칭·두께의 표준 스프링와셔는 자유 높이도 표준으로 정해진다. 치수 4개는 `assume_unit`을 두지 않는다(너트 치수 이면폭·플랜지 지름·너트 높이와 같다). 단위 없는 숫자는 unit_assumed 경고를 내고, 에이전트 모드(D31)는 경고를 사유로 보므로 단위 없는 와셔 사양서는 자동 승인되지 않는다(의도. 치수 속성의 단위 관례는 따로 정한다). 가상 데이터라 와셔 사양서에는 내경·외경·두께를 적는다. 스프링와셔는 `LockWasher`(풀림방지와셔) 아래에 둔다: 평와셔와 형제 리프면 W4 때문에 구분 속성이 필요한데, 자유 높이를 구분 속성으로 두면 그 값이 없는 사양서(대부분)가 분류 신뢰도 0.6(distinguishing_missing_cap)으로 저신뢰에 빠진다. threadSize 표기 'M12용' → M12(추정 아님). **중복 판정**: 후보 클래스가 문서 클래스와 다르면(같은 계열의 형제) 최대 suspected(capped는 아님). 이 규칙은 계열 공통이라 볼트·너트 판정도 바뀐다(육각볼트 문서와 값이 같은 육각플랜지볼트 품번: confirmed → suspected). 이때 후보에 `class_capped`(State `DupCandidate`·계약 `DuplicateView`, 기본값 false라 하위 호환, contract_version 5 그대로)를 참으로 두고, 검토 화면은 '다른 종류(클래스)라 의심까지만'을 보인다(전에는 사유 문구가 capped일 때만 나와 '100% 의심'의 이유가 보이지 않았다. PR 리뷰 반영). 협력사 품번으로 찾은 후보는 그대로 confirmed이고 class_capped는 거짓이다. gold spec_09 후보 5(스프링와셔)를 저신뢰에서 SpringWasher 분류·추출로 바꾼다(승인). 이 행은 치수가 없어 내경·외경·두께 missing_required로 승인 전 확인이 필요하다. 이 변경으로 gold에서 '온톨로지에 없는 부품 → 저신뢰 → 제안' 시나리오가 빠진다. 대신 단일 형식 gold `spec_11_spring_pin`(스프링핀 견적서, 클래스 null·저신뢰, 승인)을 더한다. 온톨로지 제안 계약 예시의 대상도 평와셔에서 스프링핀으로 바꾼다(D29의 HexNut 예시와 같은 이유). 테스트에서 '스프링와셔'·'Washer'를 온톨로지에 없는 예시로 쓰던 곳은 스프링핀·평행핀·Spacer로 바꾼다. 같은 PR에 KAN-112 후속으로 data/demo_seed 볼트 12개에 보통 나사 피치를 넣는다(피치 필수 뒤 시연 시드 적재가 거부됐다. 와셔와 무관). 0.10.0 | 시리즈(소형·보통·대형) 개념을 중복 기준으로(사양서에 시리즈 말이 없으면 늘 비어 확정이 나오지 않는다. 치수 표와 함께 다음 단계), 자유 높이를 구분 속성으로(저신뢰)·중복 기준으로(늘 capped), nominalSize 신규 속성(짝 맞추기에 속성 대응 규칙 필요), 형제 클래스를 후보에서 제외(분류 오류를 잡는 7절 설계와 충돌) |
| D33 | 챗봇 정식 통합 범위(11/10, KAN-110·KAN-118) | **읽기 전용 보조 챗봇**을 실제 투입한다(데모 아님). 사이트 안내, DB·온톨로지·진행 현황 조회, 검토 대기 정리, 화면 이동 안내만 하고 DB에 쓰지 않는다(승인 등은 사람이 화면에서). LLM은 질문 해석과 답 문장 작성에만 쓰고 코드가 답의 값을 사실과 대조한다(CLAUDE.md 원칙 3 수정, 사용자 승인 11/10). 조회는 스킬 등록부의 고정 읽기 스킬로만 하고 한 질문에 최대 5개를 부른다(한 번 계획 → 실행 → 답). 있음·0건·미지원·모호·실패를 코드가 구분한다. 이동은 버튼이 기본이고 "열어줘" 같은 명시 요청이면 바로 이동한다(화면 종류+ID만 서버가 준다). 우측 하단 런처+채팅 창, 대화는 sessionStorage에만 둔다(제안 문장 제외). 같은 프로세스의 챗봇 전용 스레드 풀과 전용 설정 파일, 모델은 `CHAT_LLM_MODEL=openai:gpt-6-luna`(투입 전 54+12문항 평가, 미달이면 Terra로 설정 전환). LangSmith 기록은 켜되 문서 원문·협력사 품번은 제외한다. 날씨·가짜 데이터는 쓰지 않고 협력사 가격은 온톨로지 구현 뒤 스킬로 추가한다. **챗봇은 기본 켜짐**이고(`enabled`는 끄는 스위치), 권한은 마지막 단계(U7)에서 정한다. 프로토타입은 삭제하고(원격 `prototype/chatbot-langgraph-port-1109`에 증거로 보존) PR #31은 닫았다. 계약·Protocol·설정 파일·웹 변경은 각 단계에서 따로 승인받는다 | CLAUDE.md 원칙 3·16·기술 스택, PRD 원칙 4(문구), 설계 `docs/changes/KAN-110-chatbot-decisions.md`(개정 결정)와 C0 설계안 |
| D34 | 나비볼트·나비너트·톱니와셔를 어떻게 더할까, 탄소강 견적서의 '철'은(11/10, KAN-121, 온톨로지 관리자 결정) | **리프 셋**을 더한다. 나비 부품은 `LockWasher`처럼 **묶음 아래**에 둔다: `Bolt → HandTightBolt(손조임볼트) → WingBolt`, `Nut → HandTightNut(손조임너트) → WingNut`. 육각볼트·육각너트와 형제 리프가 아니라 구분 속성 없이 품명으로 가르고(lint W4·L5 없음), 계열·중복 기준은 볼트·너트 그대로다. 강도 등급은 나비 부품만 필수가 아니다(보통 표기하지 않는다). **날개 폭**(`wingSpan`, mm)은 선택 속성이다: 규격표(KS 나비볼트 표의 D)에는 있지만 주문서·견적서에는 거의 없고, 같은 호칭에도 한 단계 큰 날개를 쓸 수 있어(KS 비고 4) 표준값으로 채우면 추측이다(원칙 4). 처음에는 날개 폭을 구분 속성으로 두었으나 구분 근거가 없는 문서는 map_class 신뢰도가 `distinguishing_missing_cap`(0.6)으로 깎여 나비 견적서마다 저신뢰 분류가 되어 묶음 방식으로 바꿨다. **톱니와셔**는 `LockWasher` 아래이고 톱니 종류(`toothType`: 외치 External·내치 Internal, 필수)를 구분 속성이자 **핵심 속성으로 갖는 자기 계열**이다(와셔 핵심 속성 6개 + toothType). 와셔 계열 기준만으로는 치수가 같은 외치·내치가 1.0 확정 중복이었다(리뷰가 찾음, 회귀 테스트로 고정). 자기 계열이라 평와셔·스프링와셔 품번과는 비교하지 않는다(클래스가 달라 원래 확정되지 않는다). 이면폭은 `Nut`에서 육각너트·육각플랜지너트로 내린다(나비너트에는 없다). **재질**: 탄소강(`CarbonSteel`, 선택 불가 상위) 아래 SS400·SWCH10A를 더하고 '탄소강'·'Carbon steel'·'SS41'만 표기로 둔다. 견적서의 '철'·'철강'·'Steel'은 주철·합금강(SCM435)·스테인리스일 수도 있어 탄소강 후보로 좁히지 않고 미해소(unresolved_concept)로 남겨 담당자가 전체 재질에서 고른다. 표기 '황색아연도금'·'황색크로메이트'는 `ZincChromate`, '내치와샤'·'외치와샤'(현장 표기)는 톱니와셔다. 버린 대안: 나일론 인서트 너트(온톨로지 제안 시연 예시 `LockNut`과 겹침), 톱니와셔 외치·내치 리프 둘(형제 리프가 모두 구분 속성 없음 → W4), toothType을 와셔 계열 핵심 속성으로(평와셔·스프링와셔가 늘 capped), 날개 폭 필수·값 표로 채우기(위 이유), 인치 나사(3/8 등) 지원(나사 규격 체계 전체 변경, 별도 작업). 온톨로지 0.10.0 → 0.11.0(minor). State·계약 모델·이슈 코드·Neo4j 그래프 모델은 그대로. **승인된 기대값 변경**: 클래스 목록·분류 후보·검색 범위와 계열·재질 선택지·형제 표지·버전·Neo4j 클래스 수(12→17)·챗봇 평가 근거(선택 가능 재질), 계약 예시 `SearchPropertyView.bolt` 재생성 | ontology/classes.yaml·constraints.yaml·properties.yaml·vocab/concepts.csv·terms.csv·ontology.yaml, tests/fixtures/ontology, src/registry/contract_examples.py, contracts/examples/SearchPropertyView.bolt.json, data/chat/eval/site.yaml, 테스트 다수(test_dedupe의 외치·내치 회귀 포함), PRD 범위 표·부록 |
| D35 | 사양서가 아닌 문서는 어떻게 처리할까(11/10, KAN-119) | **실패(`failed`)로 끝낸다. 반려(`rejected`)가 아니다.** 반려는 사람이 '이 건은 등록하지 않는다'고 정하는 일이고, 실패는 시스템이 처리하지 못한 일(파싱 실패·내용 없음·사양서가 아님)이다. 판정은 **map_class의 같은 LLM 호출**에서 받고(`ClassMappingOutput`에 `value_evidence`·`states_part_values` 추가, 별도 호출 없음) 코드가 검증한다. 코드는 ① 스위치(`mapping.fail_non_spec`, 기본 켬) ② 클래스 없음 ③ LLM이 값 없음 ④ 원문에서 확인된 값 인용 없음, 이 넷을 **모두** 만족할 때만 재시도하지 않는 `MappingFailed`를 올린다(service가 `failed`와 이유 `MappingFailed: 사양서가 아닙니다 …`를 기록). 값이 있거나 애매한 문서(클래스 없는 스프링핀 포함)는 지금처럼 검토 대기로 가 사람이 본다. 검토 대기에 닿지 않으므로 온톨로지 제안 자동 요청도 나가지 않는다. 실패 이력은 새 열·표 없이 `failed_reason`(LLM 판단 문장, `non_spec_reason_max_chars`로 자름)과 `review_task`의 `model`·`prompt_versions`·`ontology_version`, 보관 원본으로 남긴다. 버린 대안: 자동 반려(사람의 결정을 시스템이 대신함, 검토자 이름·review 자동 결정·State 키 필요), 속성 표기 개수로 거르는 코드 사전 검사(README 9개 > 정상 사양서 3개, BOM 한 줄 0개라 가를 수 없음), 파일 이름·폴더로 거르기(이름은 데이터), 별도 판정 LLM·Decisions API(원칙 3, 확신도 임계값 분기). **실제 모델 측정**(`scripts/measure_non_spec.py`, gpt-6.1-terra, 45건×2회): 비사양서 4건 모두 실패, 사양서 41건 중 실패 0건(오판 0/82, 누락 0/8). State·라우터·계약·검토자 이름·Neo4j·운영 DB 스키마는 그대로. **승인된 기대값 변경**: `spec_07` gold(검토 대기 → map_class 실패, failure 체크포인트, `expected_issue_codes` 비움), gold 응답 14개와 제안 시험·시연 응답 3개에 새 필드, 프롬프트 `class_mapping` 0.3.0 → 0.4.0, 데모 상태(검토 대기 12 → 11, 실패 문서 1건 doc-0007)와 챗봇 평가 사례 7건·그 근거 테스트, 검토 대기 큐 시험의 클래스 없음 대표 spec_07 → spec_11 | src/registry/nodes/map_class.py(`MappingFailed`·`non_spec_reason`), llm/schemas.py, llm/prompts/class_mapping.md·versions.lock, config.py·settings.yaml, eval/target.py, scripts/check_gold.py·try_llm.py·measure_non_spec.py, data/gold, tests 다수, data/chat/eval, docs/changes/CR-NEXT-non-spec-auto-reject.md |
| D36 | 볼트·너트·와셔가 '맞물리는 짝'인지를 온톨로지에 어떻게 둘까(11/11, 사용자 요청) | 속성 간 규칙의 **새 유형 `mates_with`**(플러그인 `rules/mates_with.py`)로 `rules.yaml`에 둔다. `applies_to`와 `with`가 짝을 이루는 두 분류(하위 분류 포함), `blocking`(값이 같아야 후보: threadSize), `match`(후보 중 값까지 같아야 맞음: pitch). 와셔는 호칭만 본다(D32: 와셔의 호칭 = 맞는 나사의 규격). 너트 구멍은 호칭이 정하므로 볼트·너트 규칙에 내경 속성은 쓰지 않는다. 품목 하나를 검증하는 규칙이 아니라 `evaluate`는 이슈를 내지 않고 컴파일러가 클래스의 `rules`에 넣지 않는다(`DECLARATIVE`). 판정은 맞음·어긋남(다른 속성 목록)·알 수 없음(값 없는 속성 목록)·무관 넷이다(`judge`). 블로킹 속성이 다르면 어긋남이 아니라 무관이다(M3 볼트와 M8 너트). 한쪽이 값을 모르면 맞는다고 하지 않는다. Neo4j는 기존 `(:Rule)-[:APPLIES_TO]->(:Class)`에 `(:Rule)-[:WITH_CLASS]->(:Class)`를 더한다(그래프 모델 변경). 온톨로지 0.11.0 → 0.12.0(minor, 규칙 추가). 계약·웹·`CompiledOntology` 필드는 바꾸지 않았다(규칙 유형은 문자열이고 변경 이력은 기존 `rule` 구간이라 옛 스냅샷의 해시가 그대로다). **하지 않은 것**: 짝 찾기 API·화면(저장소 Protocol과 계약 변경이 필요하다. A-22 속성 검색으로 `partners`가 알려 준 분류와 속성 조건을 그대로 실행할 수 있다), 대체는 D37, 챗봇 관계 추출기(`KAN-110-chatbot-ontology-relations.md` 3절) | 버린 대안: 별도 `relations.yaml`과 `DiffSection` 추가(계약 열거형 `OntologyDiffSection`·생성 타입 변경이 따라온다), 클래스 사이 `MATES_WITH` 직접 간선(규칙 노드 하나로 충분하고 근거가 두 곳이 된다), 규칙 유형 없이 클래스 `key_properties`에 짝 정보를 섞기(계열 판정·중복 기준과 뜻이 다르다) |
| D37 | 대체 가능 여부와 분류의 기능·특성을 온톨로지에 어떻게 둘까(11/11, 사용자 요청: 플랜지볼트는 볼트와 와셔를 대신하지만 특수 와셔는 못 대신한다, 나비볼트는 공구가 필요 없다) | 규칙 유형 둘을 더한다. **`class_trait`**: 분류 전체의 사실을 개념 체계로 선언한다(`function` 하중 분산·풀림 방지, `tool_requirement` 공구 필요·불필요). 하위 분류가 물려받고 가장 가까운 선언이 이긴다. 개념은 `concepts.csv`에 체계 2개·개념 4개를 더했다. **`substitutes`**: `applies_to`가 `replaces`를 대신한다(방향 있음). `same`(달라서는 안 됨: 호칭·피치·길이)이 다르면 불가, `confirm`(재질·표면처리·강도 등급)이 다르거나 대신하는 쪽에 값이 없으면 조건부, 두 분류의 특성이 다르면 조건부, 몰라서 못 견주면 알 수 없음. `absorbs`는 함께 없앨 수 있는 부품이고 **흡수하려면 그 부품의 `function`을 대신하는 쪽도 가져야 한다**: 컴파일러(`check_snapshot`)가 확인하므로 풀림방지·톱니·특수 와셔를 흡수하는 선언은 컴파일 오류다(그 기능이 선언돼 있지 않은 분류도 오류). `cover`는 크기를 덮는지 본다(`flangeDiameter` ≥ 와셔 `outerDiameter`). 처음 규칙 6개: 플랜지볼트·플랜지너트가 육각볼트·너트+평와셔를 대신, 나비↔육각 볼트·너트 양방향(조건부). 온톨로지 0.12.0 → 0.13.0(minor). 규칙 유형 확장에 필요해 `rules/base.py`를 일반화했다(분류별 필요 속성 `class_props`, 펼친 뒤 검사 `check_snapshot`, `DECLARATIVE`). lint W1은 규칙이 쓰는 체계를 '쓰는 체계'로 센다. 계약·웹·`CompiledOntology` 필드는 바꾸지 않았다. **하지 않은 것**: 판정을 부르는 API·화면, 강도 등급의 순서 비교(순서가 정의돼 있지 않아 `confirm`으로 '다르면 확인'만 한다), 협력사 단위 대체. **도메인 확인이 필요한 값**: 플랜지가 평와셔 외경 이상이면 덮는다는 기준, 풀림방지와셔의 기능을 풀림 방지 하나로 본 것(하중 분산은 선언하지 않았다), 나비↔육각 대체를 조건부로 둔 것 | 버린 대안: 흡수 가능 분류를 규칙에 목록으로만 적기(왜 되는지가 데이터에 없고 새 분류를 놓친다), 분류에 `tool_required` 같은 불린 속성(속성은 품목마다 값을 가진다), 특수 와셔를 '불가 목록'으로 적기(기능을 선언하면 목록 없이 도출된다), 강도 등급에 임의 순서(체계가 다른 등급은 비교할 수 없다) |
| D38 | 부품 사이의 관계(볼트↔너트 체결 짝)를 온톨로지에 어떻게 둘까(11/10, KAN-126, 온톨로지 관리자 결정, 팀장 승인) | 지금까지 온톨로지는 분류 계층(is-a)과 속성뿐이었다. 새 원본 `ontology/relations.yaml`에 클래스 수준 관계를 둔다. 첫 관계는 **체결 짝 `matesWith`**(대칭): `Bolt ↔ Nut`은 나사 지름·피치(`threadSize`·`pitch`), `Bolt ↔ Washer`는 나사 지름만(와셔에는 피치가 없다)이 같으면 성립하고, 재질·표면처리는 **권장 조건**(성립 여부에 쓰지 않고 안내만)이다. 하위 클래스는 상위 규칙을 물려받는다(손조임·나비·톱니와셔 계열 포함). **계산형**이다: 부품 사이에 `MATES_WITH` 같은 선을 저장하지 않고 조회할 때 `CompiledOntology.relation_match`로 판정한다. 저장하면 규칙을 바꿀 때 옛 선이 틀린 정보로 남고(sync는 `:Part`를 건드리지 않는다) 등록마다 선을 갱신해야 하며 버전 기준상 major가 된다(`blocking_key`와 같은 처지). 그래서 Neo4j 그래프 모델은 그대로이고 관계는 스냅샷(`OntologyVersion.snapshot`)에만 있다. **판정**: 성립 조건은 정규형 값 정확 일치(`blocking_key`와 같은 `==`, 숫자는 1과 1.0이 같다), 권장 조건의 개념은 같은 최상위 개념이면 일치(SUS304·SUS316 → Stainless). 한쪽 값이 없거나 자료형이 달라(숫자 1.25와 문자열 "1.25") 비교할 수 없으면 **알 수 없음**이다(원칙 4. 짝이라고도, 아니라고도 하지 않는다). 확실히 다른 성립 조건이 하나라도 있으면 안 맞음. **컴파일 검사**: 관계 이름 camelCase, 없는 클래스·속성, match·prefer 중복, 양쪽 모든 리프에 조건 속성이 있는가, 한 클래스 쌍에 맞는 규칙이 둘 이상(겹침, 대칭이면 뒤집은 방향 포함)이면 오류. 관계가 없으면 `content()`·JSON에서 필드를 빼서 옛 스냅샷의 해시·저장 형식이 그대로다(KAN-104 `lookup`과 같은 방식이라 `COMPILER_VERSION`은 1 그대로). 온톨로지 제안의 `source_of`가 관계를 되살린다(다시 컴파일하면 같은 해시). **범위 밖**: 짝이 여럿일 때의 정렬 기준(조회·챗봇 쪽에서 정한다), 이종 금속 경고(근거 자료가 없어 권장 불일치 안내까지만. 근거가 생기면 주의 재질 조합을 데이터로 더한다), LLM 온톨로지 제안으로 관계 추가(직접 편집만. O3의 상위 개념처럼 영향이 커서 사람이 diff를 본다), `ontology diff`의 관계 변경 표시와 챗봇·API 노출(`contracts.py`의 `OntologyDiffSection`·`OntologySchemaView` 변경이라 별도 승인). 그동안 관계만 바꾸면 diff가 '필요한 올림 none'으로 보이므로 버전은 직접 minor로 올린다. 버린 대안: 저장형 `MATES_WITH`(위 이유), 관계를 속성 자료형으로(속성은 값 하나라 상대 클래스·조건을 담지 못한다), 성립 조건의 개념도 상위 개념으로 넓히기(맞물림은 정확해야 한다). **데모 시드**: 짝 시연용 너트·와셔 6개(P-00000000016~21)를 더하고, 샘플 사양서의 너트·와셔와 나사 지름을 달리해 샘플 의도를 지킨다. **나사 방향**(같은 티켓): 볼트·너트에 `threadDirection`(개념, 체계 `thread_direction`: `RightHand` 오른나사·`LeftHand` 왼나사, **필수**. 피치처럼 필수 + 관례값이라 새 문서는 늘 값이 있고 검토자가 일부러 비우면 missing_required로 막힌다)을 두고 체결 짝 `Bolt ↔ Nut`의 성립 조건에 넣는다(왼나사 볼트와 오른나사 너트는 맞물리지 않는다. 와셔 짝은 방향을 보지 않는다). KS·ISO 표기 관례상 방향을 적지 않으면 오른나사이고 왼나사만 LH·좌나사·왼나사·역나사로 표시하므로, 개념형 속성의 **생략 관례값** `omitted_default`(새 필드)로 `RightHand`를 데이터에 두고 normalize가 원문 값이 없을 때만 채운다(evidence.note '(관례)', 이슈 없음. 사람이 비운 값·'해당 없음' 명시·null 표기는 채우지 않는다. 피치 값 표 D28과 같은 규칙). 원칙 4의 예외가 값 표 속성(D28)뿐이어서 **CLAUDE.md 원칙 4를 넓힌다(팀장 승인 필요)**. 관례로 채우지 않으면 거의 모든 부품의 방향이 비어 짝 판정이 대부분 '알 수 없음'이 된다. 실제 LLM(`openai:gpt-6.1-terra`) 시험 6건(표기 없음, '나사방향' 칸의 왼나사, 'M12-LH × 50' 붙여 쓰기, 품명의 '역나사', 영문 'Left hand', 'M8 (RH)')이 분류·지름·피치·방향 모두 맞았다(dry_run·메모리 저장소, 11/11). **중복 기준에는 아직 넣지 않는다**: 기존 `:Part`와 정식 시드(`data/seed`)에는 방향 값이 없어 핵심 속성에 넣으면 옛 부품과의 점수가 떨어져 중복을 놓친다. 중복 기준 추가와 기존 부품 이전(오른나사 채우기)은 후속 티켓에서 함께 한다. 그때까지 방향을 모르는 옛 부품과 너트의 짝은 '알 수 없음'이고, 필수라서 `ontology diff`·`sync`의 재검증 보고에 옛 볼트·너트가 'threadDirection(missing_required)'로 나온다(보고만 하고 sync를 막지 않으며, 연결·중복 판정·검색은 validate를 거치지 않아 영향이 없다). 정식 시드·데모 시드의 볼트·너트에는 오른나사를 적는다(시드는 validate를 통과해야 적재된다). 버린 대안: 관례 없이 적힌 것만 저장(짝 판정이 쓸모없어짐), 방향을 값 표로(값 표는 decimal 전용), 왼나사 여부 불리언(개념 체계와 표기 해소를 못 씀). 온톨로지 0.11.0 → 0.12.0(minor, 병합 뒤 D36·D37과 합쳐 0.14.0). State·계약 모델·이슈 코드·Neo4j 그래프 모델은 그대로. **승인된 기대값 변경**: 실제 원본 버전(0.12.0), gold 기대값(볼트·너트 사양서 10개의 정규화 값·속성 목록에 관례 `RightHand` 추가, 녹화 LLM 응답 11개의 첫 추출에 `threadDirection` not_found 추가. 다른 값은 그대로), `test_codes_of`(속성 16개, 개념 `RightHand`·`LeftHand`, 체계 `thread_direction`), 챗봇 온톨로지 테스트(main 병합 뒤: Bolt↔Nut 최단 경로 5 → 6, 육각볼트 필수 속성 6 → 7개와 상한 표시 '외 5개', 챗봇 평가 문항 `onto-rules-bolt-required`의 Bolt 필수 속성 5 → 6개), 필수 속성 목록(`test_compile`·`test_compiled_api`·`test_chat_eval_cases`), 정식 시드 값을 고정한 테스트 4개(`test_memory_product_repo` 2개, Neo4j `test_register_neo4j`·`test_seed_load`에 오른나사). 검사 테스트가 손으로 만든 볼트 샘플(`test_compiled_api`·`test_pitch_lookup`·`test_rule_max_warn`·`test_normalize_validate`)에는 기대값을 바꾸지 않고 오른나사를 넣어 원래 의도를 지킨다(실제 흐름에서는 정규화가 늘 채운다). **후속**: 강도 등급을 볼트·너트 핵심 속성에 넣으면 8.8·10.9를 구분하지만 강도 등급이 선택인 나비볼트·나비너트가 확정 중복이 될 수 없어(핵심 값이 없으면 capped) 나비 계열 처리와 함께 정한다 | CLAUDE.md 원칙 4, ontology/relations.yaml(새)·ontology.yaml·properties.yaml·constraints.yaml·vocab/concepts.csv·terms.csv, src/registry/normalizing.py·nodes/normalize.py, data/gold, tests/unit/test_thread_direction.py(새)·test_ontology_diff.py, tests/fixtures/ontology/relations.yaml, src/registry/ontology/spec.py·compile.py·compiled.py, src/registry/proposals/check.py, tests/unit/test_relations.py(새)·test_compile.py·test_demo_seed.py, data/demo_seed/parts.yaml, data/samples/README.md, PRD #storage·10.2·10.5 |
| D39 | 의심 후보만 있을 때 에이전트가 신규로 승인할 수 있나(11/11, KAN-111 후속·CR-013-2) | **모든 의심 후보가 다른 부품이라는 증거가 있으면 신규로 승인한다.** 증거: 상한 없음(`capped` false), 협력사 품번 근거 아님, 핵심 속성 충돌(`conflicts`) 1개 이상. 형제 클래스 후보(`class_capped`)도 충돌이 있으면 다른 부품으로 본다(충돌은 문서 클래스의 핵심 속성으로 비교한 값이라 분류가 틀렸어도 같은 부품이 아니다). 충돌 없는 형제 클래스 후보는 분류 오류로 같은 부품을 놓쳤을 수 있어 사람 검토. 하나라도 어긋나는 후보가 있으면 지금처럼 `suspected_only`로 사람 검토. 점수 임계값(예: 99%)으로 나누지 않는다(0.95 이상 무상한은 이미 확정 중복이라 신규 불가이고, 상한이 걸린 후보는 점수가 높아도 '같은지 모름'이라서). 나머지 D31 조건(처음 검토·사람 수정값 없음·클래스 정해짐·활성 이슈 0건(경고 포함)·연결 조건)은 그대로. `RULE_VERSION` "2", 계약(`contract_version` "5")·settings·온톨로지·운영 DB 스키마 변경 없음. 근거: 운영 DB 조사(11/11, 읽기 전용)에서 첫 라운드 36건 중 판정이 바뀌는 건은 2건(rv-0018·rv-0025, 후보는 형제 클래스 육각플랜지볼트)이고 해당 후보는 모두 길이만 달랐다. 사람 결정과의 대조는 결정된 건이 없어 못 했고 `registry agent report`로 이어서 본다. 알려진 한계: 핵심 속성을 잘못 읽어 생긴 충돌은 같은 부품을 신규로 등록할 수 있다(후보 0건 신규와 같은 종류의 위험) | `src/registry/agent_review.py`, 테스트(`test_agent_review.py`·`test_decision.py`·`test_review_queue.py`), 계약 예시(`rule_version`만), 설계 `docs/changes/CR-013-2-suspected-different-new.md`, PRD 'CR-013 변경'. 배포 뒤 `registry migrate review-queue --apply` |
| D40 | 부품 사이의 결합 적합성(볼트 길이 ≥ 홈 깊이 + 여유 등)을 어떻게 판정하고 PDM이 쓰게 할까(11/11, 사용자 승인. 설계 `docs/changes/CR-NEXT-part-relation-rule.md`, 문서 변경안 `CR-NEXT-part-relation-rule-doc-changes.md`) | 새 규칙 유형 **`fit_check`**(선언형, `rules/fit_check.py`)를 `rules.yaml`에 둔다. 왼쪽 분류의 decimal 속성이 오른쪽(다른 분류의 속성 또는 **호출 때 받는 문맥값**)에 고정 mm 여유 `margin.add`를 더한 값과 연산자(`ge`·`gt`·`le`·`lt`·`eq`)로 맞는지 판정하고, 결과는 통과 `ok`·조건부 `conditional`(`warn_within` 이하)·실패 `no`·알 수 없음 `unknown`이다. **오른쪽은 문맥값으로 시작**한다(홈 깊이는 분류 속성이 아니라 PDM이 호출 때 주는 값이고 어떤 분류에도 붙이지 않는다. 그래서 추출·중복 판정이 바뀌지 않는다). **여유값은 고정 mm**로 시작하고 굵기에 비례하는 방식(`factor_of`)은 뒤로 미룬다. **CAD 근사 치수는 알 수 없음 또는 조건부**로 내린다(`inferred` 입력은 통과·실패로 단정하지 않는다. 원칙 4). **같은 종류 볼트의 길이만 다른 대체**는 `substitutes`를 늘리지 않고 별도 적합성 판정으로 한다(`keeps_fit` 제안 철회). 판정은 **참고용**이다: 승인 가능 여부·`allowed_actions`·`approve_blockers`·이슈에 쓰지 않는다(PRD 6절). 이유는 코드가 만드는 **쉬운 한국어 문장을 기본으로 포함**한다(LLM 아님, 원칙 3). 읽기 전용 API 둘을 더한다: **A-42 `POST /fit/judge`**, **A-43 `POST /fit/judge-batch`**(상한은 `settings.api`). API는 `fit_check`만 낸다(`mates_with`·`substitutes` 판정은 같은 API로 내지 않는다). 계약 `contract_version` **5 → 6**(`FitJudgementView` 등 읽기 전용 모델 추가. `CONTRACT_VERSION`·`contracts/`·`web/src/contract.gen.ts`는 구현에서 올린다). 분류 이름은 **`JointModule`**이고 조달 방식은 부품 값 `sourcing`이다. **기준 숫자(나사 끝 여유·체결 깊이 등)의 출처·담당자는 '담당자 미지정'**이라 사용자가 따로 지정하기 전에는 문서·시연의 숫자를 모두 시연용 가정으로 표시하고 기준값으로 쓰지 않는다. PRD는 2절(범위), 6절(판정은 참고용), 9절·9.1절(계약 6), 9.2절(A-42·A-43), 10.1절·10.3절·10.5절(규칙 유형)에 반영했다. **하지 않은 것**: 분류 기반 오른쪽(홈을 가진 구조 분류가 `holeDepth`를 갖는 2단계. 단품층 분류 보류가 풀려야 한다), 여유의 비례 방식, `mates_with`·`substitutes` 판정 API(D36·D37의 '하지 않은 것' 중 `fit_check`만 이어 받았다) | 버린 대안: 오른쪽을 처음부터 분류 속성으로 두기(구조 분류가 보류라 막히고 추출 속성이 늘어 품목관리에 영향), 여유를 처음부터 굵기 비례식으로(고정 mm로 시작하고 뒤로 미룬다), `substitutes`에 연산자·여유 추가(대체와 적합성은 질문이 다르다), 근사 치수를 그대로 통과·실패로 판정(곡면 부품은 bbox가 작게 나온다), 판정을 등록 승인 차단에 연결(PDM 판정이 등록 흐름을 막으면 품목관리에 영향이 간다). 구현은 병렬 진행이라 세부(모델 이름·오류 코드)는 구현 결과가 기준이다. 승인 필요 항목(`ontology/`·계약·웹 API·settings.api·시험 기대값)은 단계별로 받고, 적용·머지는 온톨로지 관리자가 한다 |
| D41 | 로봇 부품·장비의 구조·제조 지식을 온톨로지가 어디까지 가질까(11/11, 사용자 승인. 설계 `CR-NEXT-robot-parts-ontology.md`·`CR-NEXT-robot-structure-ontology.md`) | **PRD 범위를 PDM 연결 목적으로 넓힌다**(2절 범위표와 끝 문단): 온톨로지는 분류 수준의 제조·결합 지식(제작 단위 층위·구매/제작·제조 단계·포함 관계·적합성 규칙)을 **읽기 전용**으로 가진다. 단 **OPMS 품목관리(등록·중복 판정·품번)에 영향이 없어야 한다**(기존 규칙·분류·속성은 바꾸지 않고 추가만, 새 규칙 유형은 선언형이라 `evaluate`가 이슈를 내지 않고 클래스 `rules`에 들어가지 않는다). **공정 라우팅 실행·작업 지시·조립 절차·토크·공구 안내는 범위 밖이며 PDM이 맡는다. OPMS에는 `process_condition`·`process_method`를 만들지 않는다**(PDM `Operation`·`AssemblyRule`과 겹친다). 용접은 이 로봇 자료에 없어 범위 밖이다. 데이터: 로봇 부품급(핀·커버·케이블·커넥터. 단위 `kg`·`Nm`을 `units.csv`에 더한다)과 장비급(로봇 암·컨트롤러·펜던트·조립품 모듈) 분류를 온톨로지 0.16.0·0.17.0으로 더한다. 제작 단위 `assembly_level`·조달 방식 `sourcing`·제조 단계 `process_stage`는 분류 전체의 사실이라 기존 `class_trait`로 선언한다(코드 변경 없음). 새 규칙 유형 둘은 선언형이다: **`composed_of`**(분류가 어떤 분류를 몇 개 필요로 하는지. 수량 범위와 합산 균형 `balance`. 컴파일 검사는 순환 없음·`min ≤ max` 등)와 **`process_flow`**(단계 순서와 구조-단계 일관성. 부모의 단계가 자식보다 앞서면 컴파일 오류). 제작 순서·'소비 → 생산'은 저장하지 않고 포함 관계와 단계 특성에서 계산한다. 개체 수준(특정 제품 한 대의 구성)은 제품·BOM 확장의 `:BomLine`이고 온톨로지 틀은 그 BOM을 검사할 기준이다. 근거 없는 구매/제작·단계 선언은 하지 않는다(문서에 없다. 원칙 4). PRD 10.1절·10.3절·10.5절에는 **명세 요약**으로 반영했다(세 구현이 병렬이라 필드 이름은 구현 결과가 기준이다) | 바뀌지 않는 것: State·이슈 코드·interrupt 형식·Protocol·Neo4j 그래프 모델·운영 DB·settings(선언형 규칙은 `schema_view().rules[].spec_json`으로 이미 나간다). 버린 대안: OPMS에 공정 조건 표·공정 방법 체계(PDM과 두 곳이 된다. 값의 출처 담당도 없다), 제작 순서를 데이터로 따로 저장(포함 관계와 어긋난다), 층위를 부품 속성으로(분류 전체의 사실이다). 단품층 분류(하우징·커버·암 링크 등)는 같은 부모 리프의 구분 속성이 없어 보류다(설계서 D6) |
| D42 | PDM 연동의 부품 매칭 API와 PDM 출처 입구를 만들까(11/11, 사용자 확정. 설계 `CR-NEXT-parts-match-api.md`·`CR-NEXT-onto-pdm-merge-prep.md`) | **부품 매칭 API(`POST /parts/match`와 배치)와 PDM의 신규 부품 요청 흐름은 보류한다**(삭제하지 않는다). PDM이 조립 작업자용 조회 중심 화면으로 바뀌는 중이라 PDM이 정리할 때까지 기다린다. **`record_origin='pdm'` 입구는 만들지 않는다**: PDM이 신규 품번을 요청하면 기존 검토 경로(A-01~A-10)로 받고 출처 목록(`origin.py`의 `ORIGINS`)은 그대로다. PDM의 자체 품번 발급기는 실제 연동에서 끄고 단독 시연에만 남기며, OPMS `:Part`를 PDM이 가져오는 것은 사람 확인 뒤에 한다(둘 다 PDM 쪽 일). **계약 5 → 6은 `fit_check`(D40)만으로 올라가고** 매칭 API 모델은 이번 6에 넣지 않는다. 규칙의 정본은 OPMS `ontology/`이고 PDM은 판정 API를 호출해 표시만 한다(규칙을 두 곳에 구현하지 않는다). 온톨로지 관리자가 사용자 본인인지는 답이 없어 `main` 병합·PR은 계속 보류한다 | 영향: PRD에는 매칭 API 행을 넣지 않았고 2절 '인터페이스'에 적합성 판정 호출만 있다. 매칭 API를 다시 열 때는 판정에 파이프라인 `dedupe`와 같은 순수 함수(`similarity.score_candidates`)를 쓴다는 설계서 원칙을 따르고, 계약 변경이라 별도 승인을 받는다 |
| D43 | 머리 모양이 다른 볼트를 어떻게 구분하고 PDM이 CAD 형상으로 볼트 종류를 판단하게 할까(11/12, 사용자 승인 "바로 해주세요. 병렬로", 9절 Q1~Q12 기본값 채택. 설계 `docs/changes/CR-NEXT-head-type-ontology.md`, PDM 요청서 `opms-request-bolt-shape.md`) | **머리 모양을 개념 속성 `headType`(체계 `head_type`)으로 두고, 클래스가 그 값을 `fixed`로 고정해 형제를 구분한다.** `constraints.yaml` 항목의 선택 필드 `fixed`(개념형 속성만, 선택 가능한 개념 코드, 조상이 고정한 값을 후손이 바꿀 수 없다)를 더하고, lint는 '구분 속성이 같아도 고정 값이 다르면 구분됨'(쌍 단위)으로 본다. **dedupe 후보는 '고정 값이 같은 클래스'로 좁힌다**(`headType`을 핵심 속성·점수·임계값에 넣지 않는다. 머리가 다르면 다른 부품이고, 대체 가능 여부는 기존 `substitutes` 규칙이 말한다). 고정 값은 normalize가 코드로 채우고(extract는 묻지 않는다, methods `code`), 위반은 기존 `not_in_allowed`다(새 Issue 코드·State 필드·Protocol 변경 없음). 제안(CR-003)은 새 클래스 + `headType` 고정 제약 하나로 표현한다. 온톨로지는 **0.19.0 → 0.20.0**(minor): `headType`, `head_type` 개념 10개(`Hex`·`HexFlange`·`Socket`·`Button`·`Countersunk`·`Carriage`·`Eye`·`U`·`Anchor`·`Wing`), 새 리프 `ButtonHeadBolt`·`CountersunkHeadBolt`, 기존 `HexBolt`·`HexFlangeBolt`·`SocketHeadBolt`(이미 0.15.0에 있다. 설계서 초안의 `HexSocketBolt` 이름은 쓰지 않는다)·`WingBolt`의 고정 값. 계약은 읽기 전용 응답 셋에 `fixed`를 더하며 **6 → 7(예정, U7이 구현 뒤 확정)**이다(6은 `fit_check`(D40)가 이미 올렸다). **진행 순서와 현황(11/12)**: U1~U6·U8은 구현·병합을 마쳤고(단위 브랜치 `PDM-u<N>`을 `PDM`에 병합), U7(계약 7·웹 표시)은 진행 중, U9(온톨로지 0.20.0 내용·gold 기대값)는 U7 뒤 대기, U10(문서)은 이 항목과 PRD·설계서 반영이다. **U9는 사용자가 직접 승인했으므로 코딩 에이전트가 `PDM` 브랜치에 적용하고, 병합·`ontology sync`·백필은 사람·관리자가 한다**(CLAUDE.md '온톨로지 변경은 관리자가 한다'는 일반 원칙이며 고치지 않는다). PRD 본문은 U1~U6·U8의 결과만 U10에서 고쳤고(맨 위 CR-NEXT 변경 상자, 7절·10절·11절·부록 A.1), 계약 7과 U9 결과는 U7·U9가 끝난 뒤 고친다(설계서 10절 체크리스트의 남은 항목). **범위 밖**: 구동부 `driveType`(별도 CR 후보, 값 초안만 설계서 4.10절), 형상 판정 비율표·`headDiameter`·`headHeight`(OPMS에 두지 않는다. PDM 분류기 설정이다), PDM이 OPMS 클래스·`fixed` 값을 읽는 길(설계서 Q13, 기본값 API로 읽기)과 CAD 근거를 등록 요청 evidence로 받는 일(Q14, 후속) | 버린 대안: `headType`을 핵심 속성에(불일치도 suspected로 뜨거나 임계값에 묶이고 옛 품번이 오탐으로 샌다), `classes.yaml`의 `fixed_values` 필드(상속 병합을 새로 짜야 한다), 새 Issue 코드 `class_inconsistent`(승인이 막히지 않는다), 별도 형상 개념 그래프(새 라벨·관계), 형상 비율표를 OPMS 규칙으로(기하 규칙 유형이 없다). 영향: 머리가 다른 클래스(예: `HexBolt`·`SocketHeadBolt`·`WingBolt`)는 서로 중복 후보가 아니고 '고정 없음' 클래스는 같은 집합끼리만 후보다(오분류하면 미탐이라 map_class '고정 값' 열·낮은 신뢰 경고·`set_class`가 막는다). **구현으로 확정한 것과 설계서(11/12 개정)의 사실 정정**: ① 설계서 1·4.4절은 '다른 클래스여도 점수 1.0 confirmed라 신규 등록이 막힌다'고 적었지만 현재 코드는 다르다. `similarity.score_candidates`의 `class_capped`(KAN-115)가 다른 클래스 후보를 점수와 관계없이 suspected까지만 보낸다. 그래서 H8(후보 범위 분할)의 실제 효과는 '확정 중복 오탐을 없앰'이 아니라 '같은 규격·다른 머리 후보가 검토 화면에 suspected로 뜨던 노이즈를 점수 계산 전에 없앰'이다(시험 `tests/unit/test_dedupe_head_scope.py`가 이전 범위와 나란히 비교한다). 결정(분할)은 바뀌지 않는다. ② `class_mapping` 판은 설계서의 '0.3.0 → 0.4.0'이 아니라 **0.4.0 → 0.5.0**이고(고정 값 열은 항상 있어 현행 `ontology/`에서도 프롬프트 텍스트가 바뀐다. 후보·점수·gold는 그대로) `ontology_proposal`은 1.1.0 → **1.2.0**이다. ③ lint 시험 문장(설계서 6.2절)은 4.3절 스니펫에 맞춰 '짝이 있는 리프를 모두 지목'이 맞다. ④ 스스로 정한 세부(설계서 '구현 중 달라진 점' 표): diff 행 `fixed_change`, `dedupe_class_codes`의 순서(자신 먼저·나머지 코드순), 채움 `note`('클래스 {라벨}의 고정 값')와 `confidence` 1.0·`raw_text` None, 후보 표 고정 값 형식 `속성키(라벨)=개념코드(개념 라벨)`, `migrate fixed-values`가 블로킹 키 속성을 대상에서 빼는 것·`MIGRATE_ORDER` 밖 선택 단계. **알려진 한계**: 운영 DB의 재확인 힌트(`ops_repo._recheck_condition`·`review_queue.matches`)는 `family_root`·블로킹 키만 보고 `class_codes`는 보지 않아, 머리가 다른 클래스의 새 품번 등록에도 대기 건에 '재확인' 표시가 뜰 수 있다(표시 노이즈, 등록 정합은 register 재확인이 보장). 고치려면 범위 기록·`new_part_event`·`review_queue.matches`를 바꾸는 운영 DB 변경이라 이 CR 범위 밖이고 별도 승인이 필요하다(설계서 8절·9절 Q16). **미결·불확실**: `FLAT HEAD CAP SCREW`는 보통 접시머리(Countersunk)를 뜻해 소켓의 근거로 든 `socket-head-bolt-class.md`와 어긋날 수 있고 로컬 로봇 STEP에는 그 문자열이 없다(PDM 확인 11/12). 실제 CAD 형상으로 확인하기 전에는 `CountersunkHeadBolt`의 표기로 걸지 않는다. `WingBolt` 고정(`Wing`)은 설계서 Q15이고 기본값은 '고정한다'이다. 승인 필요 항목(계약·YAML 스키마·lint·diff·Neo4j 관계 속성·프롬프트·gold 기대값·마이그레이션 명령)은 설계서 '승인이 필요한 변경' 표대로 단계별로 확인한다 |
| D44 | 온톨로지 속성값(정의·범위·형식)과 관계를 어디까지 채울까(11/12, 사용자 요청 "온톨로지 현재 기준 속성값들 잘 정의하고 저장해줘"·"추가로 필요한 정의가 있는지 검토") | **0.21.0**: ① 속성에 선택 필드 `definition`(한 문장)을 더하고 전 속성에 채운다(`PropertySpec`·`CompiledProperty`, 비어 있으면 해시·JSON에서 뺀다 → 0.19.0 고정 사본의 바이트 그대로. Neo4j `:Property.definition`. 계약·화면에는 아직 싣지 않는다). ② `strengthGrade`에 형식(`8.8`·`10`·`A2-70`)과 표기 정리(`Class 8.8`·`A2/70`), 치수·개수 속성에 물리적 하한(양수·0 이상)만 둔다. 위 한도는 출처 기준이 없어 두지 않는다(D40의 수량 상한과 같은 이유). ③ 개념 값을 보강한다(재질 SUS304L·SUS410·SCM440·S45C·AL6061·C3604, 표면처리 니켈·흑색산화·다크로·아노다이징·패시베이션). gold가 쓰는 표기(SUS420J 등)는 건드리지 않는다. ④ 관계 `matesWith`에 너트–와셔를 더해 `rules.yaml`의 `nut_washer`와 맞춘다. ⑤ 시험용 가상 사양서 생성기 `scripts/gen_ontology_samples.py`(성공 95%·실패 5%, 실패 14종을 돌려 가며)와 확인기 `scripts/check_generated_samples.py` | 이름이 아니라 규칙으로 읽는 구조에서 정의 없는 속성은 챗봇·제안·사람 모두 뜻을 추측해야 한다. 범위는 규칙이 아니라 기대값이므로 근거가 있는 하한만 둔다 |
| D45 | 온톨로지가 0.21.0으로 올랐으니 부품 사이의 관계 정의(`relations.yaml`)를 어떻게 다시 할까(D44 ④의 후속, 11/12, 사용자 선택 "Cable↔Connector 짝 추가·관계 문서 갱신·접시머리볼트와 와셔 제외 규칙 설계". 설계 `docs/changes/CR-NEXT-relation-exclusions.md`) | **`matesWith`에 케이블↔커넥터 쌍(`match: [pinCount]`)을 더하고 온톨로지를 0.22.0으로 올린다.** 새 볼트 머리 3종(소켓·버튼·접시)은 상위 `Bolt` 쌍을 상속해 다시 정의할 것이 없다(0.21.0을 계산해 확인). `rules.yaml`의 `mates_with`에는 더하지 않는다: 필수 일치(`blocking`)가 문자열·개념형만 받아 숫자형 `pinCount`를 쓸 수 없다. **챗봇은 `relations.yaml`을 읽지 않는다**(짝 부품은 `mates_with` 규칙을 읽고, 계약의 스키마 뷰에 관계 필드가 없고, 관계 그래프 9종에 `matesWith`가 없다). 그래서 이 쌍은 챗봇 답에 나오지 않는다. 접시머리볼트와 와셔의 제외는 구현하지 않고 설계만 둔다(Q1 도메인 확인 뒤 B안 권장, 구조 확장 A안은 별도 CR). `SocketHeadBolt`에 자기 `key_properties`를 두는 안은 검토 결과 권하지 않는다(`family_root`가 바뀌어 major 변경·`1.0.0` 올림이 필요하고 중복 판정 후보 범위는 그대로다) | 버린 대안: 포함·적합성을 관계로 옮기기(`CR-NEXT-robot-structure-ontology.md`가 규칙 유형으로 정했다), `Cover`·`LocatingPin`에 관계 쌍(짝이 될 클래스와 공유하는 속성이 없어 `match`를 쓸 수 없다), 쌍에 제외 필드를 지금 구현(컴파일러·Neo4j·계약·웹이 함께 바뀌어 예외 1건에는 과하다), `Cable`·`Connector`를 `mates_with` 규칙으로(`blocking` 제약), 쌍을 `matesWith`가 아닌 새 관계 이름으로(정의 문장만 넓혀 관계 이름은 늘리지 않았다) |
| D46 | 강도 등급이 다른 볼트·너트를 중복으로 볼까(11/11, KAN-131, 온톨로지 관리자 결정) | **강도 등급(`strengthGrade`)을 Bolt·Nut의 핵심 속성(weight 1)에 더한다.** 전에는 핵심 속성이 같고 강도 등급만 다른 부품(8.8과 10.9, A2-70과 A4-80)이 1.0 확정 중복이었다. 강도 등급이 다르면 강도·용도가 다른 부품이므로 연결되면 안 된다(PRD 'KEY_PROPERTY_GAP'에 적은 처리 그대로). 바뀐 판정: 육각볼트 등급만 다름 1.0 확정 → 5/6 의심, 육각너트 등급만 다름 1.0 확정 → 0.8 의심, 등급 같음 1.0 확정 그대로. lint L6(계열 뿌리에 핵심 속성 제약)을 맞추려고 Bolt에 `strengthGrade: {required: false}`를 둔다. 필수 여부는 그대로다(육각·플랜지·소켓·버튼·접시 머리는 필수, 나비는 선택). **나비볼트·나비너트**는 볼트·너트 계열 그대로 둔다(손조임 계열을 나누지 않음): 나비 부품은 보통 등급을 적지 않아 등급이 빈 경우 같은 부품이어도 최대 의심(capped)이고, 담당자가 연결을 판단한다(등록은 막지 않는다). 부품 제목(`part_label`) 끝에 강도 등급이 붙는다("육각볼트 M8 30mm SUS304 아연도금 1.25mm A2-70"). 온톨로지 0.22.0 → 0.23.0(minor, 운영 :Part가 있어도 sync가 막히지 않는다). 기존 품번 중 등급이 없는 볼트·너트는 그 후보가 capped가 된다(KAN-112의 `part_incomplete`). State·계약 모델·이슈 코드·Neo4j 그래프 모델은 그대로. **승인된 기대값 변경**: gold spec_02·04의 두 번째 후보 점수 0.8 → 5/6(핵심 속성이 6개가 되어 길이만 다른 후보), 핵심 속성 목록·부품 제목·버전, 중복 판정 시험의 시드 값에 등급, 부품 검색 시험의 '비핵심 조건' 예시를 강도 등급에서 이면폭·플랜지 지름으로(PS7 예시 의도 유지), 챗봇 시험(볼트 핵심 속성 간선·볼트↔너트 최단 경로 6 → 7·HexBolt 필수 속성 표의 '핵심' 표시), 챗봇 평가 `onto-rules-bolt-required`(강도 등급은 볼트의 선택·핵심 속성으로 답에 나오므로 '없어야 함' 대신 필수 속성 값 전체 일치로 검사), 계약 예시 `PartSearchPage.*` 제목 재생성, 시연 대량 사양서 재생성(B02 '재질만 다름' 1행은 등급도 달라 의심 → 신규, B04 나비너트 중복 1행은 확정 → 의심이고 신규 너트 후보가 늘어 B04 후보 44 → 46·합계 466 → 468·등록 통과 354 → 357. 생성 스크립트에 '핵심 값이 비면 확정하지 않는다' 규칙을 더해 파이프라인과 맞춤) | 손조임 계열을 따로 나누기(나비 부품은 확정 유지. 그러나 계열 변경이 major라 1.0.0이 되고 챗봇의 '볼트' 검색이 두 계열로 나뉜다), 나비 부품도 강도 등급 필수(보통 적지 않아 승인이 막힌다), 강도 등급을 블로킹으로(등급이 없는 문서는 블로킹 키가 없어 계열 전체를 읽는다), 나비 부품의 보증 토크를 대신 핵심 속성으로(문서에 거의 없고 호칭이 정하는 값이라 구분력이 없다. 속성 추가는 별도 작업) |

**비용·인증(D3·D4).** ChatGPT 구독과 OpenAI API는 원래 따로 과금되지만, 2026-10-28부터 ChatGPT Pro와 Business 구독자는 매달 API 크레딧을 받는다. Pro는 등급별로 월 $100·$200·$500, Business는 Standard 좌석당 $20·Premium 좌석당 $100(워크스페이스 합산 $500 상한)이다([OpenAI Developers 공지](https://x.com/OpenAIDevs/status/2115583721994944972), [도움말](https://help.openai.com/en/articles/20001626-api-credits-benefit-for-eligible-chatgpt-subscriptions)).

- **v0.3.4 검토 메모(10/30)**: 위 금액은 이 문서 밖에서 다시 확인하지 못했다. 9/29 보도는 Pro 플랜의 크레딧이 달러당 절반으로 줄었다고 전하지만 금액은 밝히지 않았다([AI Weekly](https://aiweekly.co/alerts/openai-reopens-200-chatgpt-pro-to-new-users-halves-api-credits-and-kills-5-hour)). 팀 계정의 결제 화면에서 실제 금액을 확인해 이 칸을 고친다. 아래 어림(뼈대 $5, 평가 1회 $5)대로라면 크레딧이 없거나 줄어도 선불 $20이면 충분하므로 일정에는 영향이 없다.
- **모델 사양 확인(10/30)**: GPT-6.1 Sol은 2026-09-29 출시, 모델명 `gpt-6.1-sol`, 100만 토큰당 입력 $2·캐시 입력 $0.10·출력 $10이다. 추론 강도는 low·medium(기본)·high·xhigh만 받는다(none·minimal·max는 10/30 실제 호출에서 400으로 거부. 위 출처의 'max'와 다르다). 도구 호출은 Responses API에서만 되지만 이 PRD는 도구 호출 없이 json_schema 구조화 출력만 쓴다([SmartScope](https://smartscope.blog/blog/changed-gpt-6-1-sol-1-point-behind-2026/)). settings의 `reasoning_effort: low`가 빠지면 기본값 medium으로 비용·지연이 늘어나므로 Step 0·5에서 전달을 확인한다.
- **모델 사양 확인(11/02, CR-011)**: GPT-6.1 Terra는 2026-10-26 출시, 모델명 `gpt-6.1-terra`, 100만 토큰당 입력 $1·캐시 입력 $0.05·출력 $5, 컨텍스트 1,050,000·최대 출력 128,000(Sol과 같음), 지식 기준일 2026-06-01, 추론 강도 none·low·medium(기본)·high·xhigh·max([모델 페이지](https://developers.openai.com/api/docs/models/gpt-6.1-terra), 11/02 조회). temperature 0은 10/30 실호출에서 400(구현 기록 '정한 세부' Step 5 행).
- **모델 사양 확인(11/02, CR-011)**: GPT-6 Luna는 2026-09-22 출시, 모델명 `gpt-6-luna`, 100만 토큰당 입력 $0.10·캐시 입력 $0.01·출력 $0.50, 추론 강도 none·low·medium(기본)·high·xhigh·max, Chat Completions의 함수 호출은 `reasoning_effort: none`일 때만(우리는 함수 호출이 아니라 `response_format`을 쓴다. 실호출 확인 전)([모델 페이지](https://developers.openai.com/api/docs/models/gpt-6-luna), 11/02 조회). `models/gpt-6.1-luna`는 404이고 [변경 기록](https://developers.openai.com/api/docs/changelog)에도 없다.
- **확인할 것**: 팀 계정이 ChatGPT **Pro**인지 **Plus**인지. 발표된 대상은 Pro와 Business이고 Plus는 언급이 없다. Plus라면 크레딧이 없으므로 OpenAI API 플랫폼에서 선불 크레딧을 따로 산다(비용은 아래 어림과 같다).
- **준비**: ChatGPT 결제 설정에서 크레딧을 받고, 크레딧이 연결된 API 조직에서 API 키를 만든다. 크레딧은 구독 하나당 API 조직 하나에 묶이므로, 팀원은 그 조직에 초대받아 각자 키를 쓴다. 크레딧 만료·이월 규칙과 대상 모델은 도움말 문서에서 확인하고 이 칸을 고친다.
- **역할 분리**: 코딩 에이전트(Claude Code)는 각자의 Claude Pro 구독으로 쓰고, 파이프라인·평가는 OpenAI API 키로 쓴다.
- **단가**(100만 토큰당 Standard, 11/02 가격표): GPT-6.1 Sol 입력 $2·캐시 $0.10·출력 $10, GPT-6.1 Terra 입력 $1·캐시 $0.05·출력 $5, GPT-6 Luna 입력 $0.10·캐시 $0.01·출력 $0.50([가격표](https://developers.openai.com/api/docs/pricing)).
- **예상 비용(가정한 토큰 수 기준 어림)**: 사양서 1건 실행은 매핑 1회(입력 약 2천·출력 약 3백 토큰)와 추출 1~2회(입력 약 3천·출력 약 8백 토큰)로, 입력 약 7천·출력 약 1.5천 토큰이다. GPT-6.1 Sol로 건당 약 $0.03이다(추론 토큰이 출력으로 과금되면 더 늘 수 있어 추론 강도를 low로 둔다). 뼈대 전체는 $5 안팎, 30~50건 × 3회 평가 실험 한 번은 $5 안팎으로, 월 크레딧 $100 안에 충분히 들어간다.
- **실측(10/30, Step 5, Sol, LangSmith)**: 8건 × 3회(사양서 실행 24번, 호출 46회)에 토큰 69,187개, $0.1659. 사양서 1건 실행은 약 $0.007로 어림보다 적다. 호출당 평균은 매핑 약 1.1천 토큰(입력 약 0.96천·출력 약 0.15천, 3.3초), 추출 약 2.0천 토큰(입력 약 1.67천·출력 약 0.36천, 4.0초). Sol은 temperature 0을 받지 않아(기본값 1만) 프로세스마다 첫 호출 1회가 거부된다
- **Terra 환산(11/02, CR-011, 실측 아님)**: 같은 토큰 수라면 단가가 1/2이라 사양서 1건 실행 약 $0.0035(Sol 실측 $0.0069 기준), smoke 평가 1회(8건 × 3회) 약 $0.08(재추출이 늘면 최대 약 $0.21). 모델마다 low 강도의 추론 토큰 수가 달라 실제 값은 smoke 평가의 LangSmith 토큰으로 다시 잰다. Luna는 약 $0.0004/실행
- **실측(11/xx, Terra)**: smoke 3회 평가 뒤 채운다(D23)
- **절약**: gold test와 단위 테스트는 LLM을 부르지 않는다. 반복 평가는 `num_repetitions`를 개발 중에는 1로 줄이고 발표용 수치에만 3을 쓴다.

### 3. 이 문서가 정한 가정

**온톨로지·규칙**

| 항목 | 결정 | 바뀌면 영향 |
| --- | --- | --- |
| 온톨로지 표현 | LPG(Neo4j). OWL 추론·SHACL 대신 컴파일러의 상속 평탄화와 Python 규칙 플러그인 | 외부와 RDF로 주고받아야 하면 내보내기 추가 |
| 검증 위치 | 실행은 버전별 스냅샷(`CompiledOntology`)으로 Python 검증. Cypher는 제품 조회·등록·영향 분석 | Cypher 검증으로 되돌리면 10.5절을 쿼리로, 단위 테스트에 Neo4j 필요 |
| 규칙 원본 | YAML·CSV를 Git으로 관리, Neo4j는 한 방향 동기화 결과 | 3절 원칙 2, 10.4절 |
| 속성 간 규칙 | 뼈대는 `conditional_in` 한 유형. 유형마다 플러그인 파일 하나 | `rules/`에 파일 추가 |
| 미해소 개념 | 등록 불가(`unresolved_concept` error) | 경고로 낮추려면 개념 외 값 저장 방식 추가 |
| 유사도 계열 | 핵심 속성을 정의한 조상(family_root) 아래 전체, 형제 클래스 포함 | 형제 후보가 suspected로 자주 뜨면 suspected 임계값 상향 검토 |
| 블로킹 저장 | `:Part.blocking_key` 파생 속성 하나 + 인덱스 하나 | 블로킹 정의를 바꾸려면 재계산 마이그레이션 필요(뼈대 이후) |
| 속성 삭제·변경 | 제품이 쓰는 속성의 삭제·이름·자료형·기준 단위·개념 체계 변경, 블로킹 정의 변경은 sync가 막는다. 마이그레이션 도구는 뼈대 이후 | 10.4절 3번 |
| 전산볼트·반나사볼트 | '나사부 길이'는 선택 속성, 클래스는 나누지 않는다 | properties·constraints만 수정 |
| 자료형 확장 | 뼈대는 string·decimal·concept을 노드에 직접 구현. 단위 변환표는 v0.3.4부터 `ontology/units.csv`(데이터). 모터·케이블(다중값·범위·복합 표기) 전에 `ontology/datatypes/` 플러그인으로 옮긴다 | 4종 클래스 추가 일정(T8) |
| 개념값 표현 | 개념형 값은 선택 가능한 개념 코드 또는 None, 모호하면 `candidates`(5절 불변식). 선택 불가 개념(`Stainless`)도 등록 불가(`not_in_allowed` error) | '강종 미상' 같은 값을 받아야 하면 그 개념을 선택 가능으로 바꾸는 규칙 변경으로 |
| 단위 생략 | `assume_unit: true`인 속성(길이·피치)만 조용히 기준 단위로 간주, 그 외는 `unit_assumed` 경고 | properties.yaml만 수정 |

**파이프라인 판단**

| 항목 | 결정 | 바뀌면 영향 |
| --- | --- | --- |
| 매핑 점수 | LLM 자기평가 대신 코드 공식(직접 표기·구분 근거·경쟁 후보), 계수는 settings | 데이터셋 30건 이후 로지스틱 보정 |
| 매핑 구분 근거 게이트 | 구분 속성이 있는 클래스는 근거가 없으면 0.6 상한 → 검토로. 반대로 형제 클래스의 구분 속성이 원문에 보이면 같은 상한(형제 근거 게이트) | settings `mapping.score.distinguishing_missing_cap` |
| 재추출 범위 | format, evidence_mismatch, 원문에 흔적이 있는 missing_required만. 사람이 값을 준 뒤(overrides 있음)에는 없음, set_class 직후 첫 추출은 허용 | settings `extract.retryable_codes`, 7절 재추출 대상 |
| 임계값 | 매핑 0.70, 유사 확정 0.95·의심 0.70, 재추출 1회. 길이 허용오차 0.2mm는 온톨로지 값(발표의 설명용 값) | settings 또는 classes.yaml만 수정, 데이터셋으로 재조정 |
| 문서당 후보 수 | 뼈대는 문서 1개 = 후보 1개. 이후 문서 단계·후보 단계를 나누고 후보마다 별도 thread | State·CLI에 문서 단위 추가 |
| 품번 형식·순번 | CR-001(10/31)로 바꿨다. 신규·시드 모두 `P-` + 0으로 채운 11자리(`settings.part_no`, `P-00000000001`)이고 의미 없는 단일 순번이다. 순번과 예약은 Neo4j(`:Sequence`, `:PartReservation`), review_id에 묶어 승인 뒤 예약. 쓰이지 않은 예약은 폐기하고 어떤 번호도 재사용하지 않는다. 처음에는 `P-000001`(6자리)과 발표 예시 시드(`B-10234` 등)였다 | 아래 'CR-001 품번 체계', PRD 10.3절 |
| 식별자 | `review_id`·`doc_id`는 ULID(저장소를 넘나드는 키). `rv-0001`·`doc-0001`은 표시 번호 | 3절 원칙 11, 5절, 10.7절 |
| 중복 판정 시점 | 검토 전 dedupe + 신규 등록 순간 재확인(`:DedupeLock`, stale). 검토 대기 건끼리의 사전 비교는 하지 않는다. CR-004(11/01)로 '대기 건 ↔ 새로 등록된 품번'만 더했다: 대기 건의 마지막 dedupe 뒤 같은 조회 범위로 신규 등록된 품번을 '재확인 필요'로 보이고, 담당자가 recheck로 dedupe만 다시 돌린다(운영 DB `new_part_event` + `review_task`의 범위·워터마크, 읽을 때 계산) | 7절, 10.7절('검토 대기 묶음과 재확인'), 11절('재확인 기록'), 아래 'CR-004 검토 흐름'. 대기 건끼리 미리 경고하는 확장은 여전히 하지 않는다 |
| 협력사 | 코드 목록(`suppliers.yaml`)에 있는 것만. 협력사 품번은 비교 키로 찾고 원래 표기로 보인다. 문서에서 읽은 협력사 품번은 사람 확인 후에만 저장 | 10.1절, 10.3절, 7절 reserve 3 |

**저장소·평가**

| 항목 | 결정 | 바뀌면 영향 |
| --- | --- | --- |
| Neo4j 에디션 | Community(DB 1개, 고유 제약만). 평가는 별도 컨테이너 | Enterprise면 DB 분리로 격리 단순화 |
| 운영 DB | 검토 건·근거·이력은 RDB(SQLite, 단일 프로세스) | 처음부터 Postgres면 Step 0 Compose에 추가 |
| 정답 관리 | `data/gold/`의 기대 결과·고정 LLM 출력과 실행 가능한 gold test(8건). 손계산 문서는 두지 않는다. 같은 gold가 LangSmith 데이터셋의 정답 | 13.1절, Step 3·9 |
| 검토 화면 보관 | 라운드마다 payload를 운영 DB `review_payload`에 남기고, API는 체크포인터 대신 이것을 읽는다 | 9.2절, 10.7절 |
| 스냅샷 재현 | Neo4j `OntologyVersion.snapshot` + git 커밋·컴파일러 버전. 더러운 트리의 sync는 dev에서만 | 10.4절 |
| Studio 격리 | `langgraph dev`는 `.env.studio`(별도 운영 DB 파일, 평가용 Neo4j, dry_run) | 8절, 13절 |

**스택·범위**

| 항목 | 결정 | 바뀌면 영향 |
| --- | --- | --- |
| Python | 3.12+ (`requires-python >=3.12`, `.python-version` 3.12) | `pyproject.toml`, `.python-version`, CLAUDE.md 기술 스택 |
| 프론트엔드 | 팀 목업에서 전환한 pnpm + Vite 5 + React 18 + TypeScript(strict) + Tailwind 3 + react-router 6, Node.js LTS(D10). 로그인 없는 단일 페이지 앱이라 Next.js는 쓰지 않는다 | SSR이 필요하면 Next.js로 바꾸고 Step 0w의 4번만 수정 |
| API·웹 시점 | 목업 옮기기·계약 맞추기는 Step 0w(Step 1과 병렬), 실제 그래프 연결은 Step 10(Step 8 이후, Step 9와 병렬) | 9.2절, Step 0w·10 |
| 웹 개발용 백엔드 | Step 9까지는 브라우저 안 가짜 API(개발 빌드 전용), Step 10부터 데모 백엔드(`REGISTRY_BACKEND=gold`)로 바꾸고 가짜 API를 지운다 | 9.2절, Step 10 |
| 웹 재개 | 비동기 작업(`api_action`), 멱등 키는 `action_id`, 결과는 `GET /actions/{action_id}` | 9.2절 |
| 에이전트 도구 | Claude Code 기준(`CLAUDE.md`), 다른 도구는 파일명만 변경 | 없음 |

### 4. 일정

기간은 10/29~11/11, 14일이다. 파이프라인 11단계(Step 0~9, 2a/2b)가 사실상 직렬이고, 웹은 Step 0w(목업 옮기기, Step 1과 병렬)와 Step 10(실제 연결, Step 9와 병렬)으로 나뉜다. 목업이 이미 있어 웹 데모 준비 시간이 v0.3.2보다 2~3일 줄었다. v0.3.4의 수정은 대부분 PRD 문장과 테스트 추가이고, 코드량이 늘어나는 곳은 Step 8(Neo4j 예약·잠금)과 Step 10(작업 멱등성)이다. 아래 관문을 넘지 못하면 그 줄의 축소안을 쓴다.

1. 10/31: 이 v0.3.4 확정, Step 0 완료, 0w 착수
2. 11/3: Step 1·2a·2b 완료. 미달이면 `ontology diff`의 영향 분석 출력을 뺀다
3. 11/6: Step 3~6 완료, gold의 parse·llm·normalize 묶음 통과. 미달이면 추가 gold는 spec_06·08 두 건만
4. 11/8: Step 7·8 완료, 되돌아온 건·재실행·등록 순간 중복·운영 DB 초기화 테스트 통과. 이 관문은 줄이지 않는다
5. 11/10: Step 9(smoke, 반복 1회)와 Step 10 완료. 미달이면 평가는 발표 수치만 3회 반복, 웹은 spec_03 한 흐름만 실제 API로
6. 11/11: 발표

- 줄일 수 있는 것: `ontology diff`의 영향 분석 출력, xlsx 병합 셀 처리, 평가 full split, 웹의 `build:preview`. TS 전환이 밀리면 화면 단위로 나눠(api·검토 화면 먼저, 부품 목록 나중) 진행한다. 더 줄여야 하면 `extraction_attempts` 이력(재추출 전 LLM 값)과 `registry reconcile`의 `--apply`를 뼈대 이후로 미룬다.
- 줄이면 안 되는 것: 8절 분기 테스트, Step 8의 재실행·되돌아온 건 회복 테스트, 등록 순간 중복(stale)·운영 DB 초기화·품번 충돌 회귀 테스트, Step 10의 이중 클릭·STALE_ROUND 테스트, gold test. 데모 중 "등록이 두 번 됐다", "고친 값이 바뀌었다", "고쳐도 승인이 안 된다", "승인했는데 화면이 안 넘어간다"는 가장 치명적인 장면이다.
- v0.3.2·v0.3.4의 수정은 Step 수를 늘리지 않는다. `lifecycle`·`decision`은 Step 1의 테스트를 그래프 통합 테스트에서 순수 함수 테스트로 옮기고, gold test는 Step 3의 손계산 문서를 대신한다.

### 5. v0.3.4 검토에서 뼈대 이후로 미룬 것

| 항목 | 내용 | 미룬 동안의 대응 |
| --- | --- | --- |
| 검토 중 협력사 수정 | 검토 화면에서 `supplier`·협력사 품번을 고치는 조치(계약 `supplier_edits`) | `supplier_part_mismatch`·`supplier_unknown` 메시지에 '반려 후 다시 업로드'를 적는다 |
| 사람 값의 근거 분리 | 사람 수정값의 `raw_text`·`block_id`를 비우고 이전 근거를 `replaced_evidence`로 남기기 | 지금은 기존 추출값의 근거를 유지하고 `methods=["human"]`으로 구분한다. 화면은 methods로 '담당자 입력'을 표시한다 |
| 테스트 온톨로지 관리 | `tests/fixtures/ontology/` 복사본 대신 실행 시 `ontology/`를 복사하고 변형만 패치 | 복사본을 고칠 때 `ontology/`와 같은 커밋에서 고친다 |
| PRD 파일 분할 | `docs/prd/` 주제별 파일로 나누기 | 앵커(`{#graph}` 등)로 참조한다 |
| 결정 모델 단일화 | `ReviewDecision` TypedDict를 Pydantic 모델 하나(내부용 `auto_hold` 서브클래스)로 | 9.1절 동기화 테스트 |
| 속성 기반 테스트 | hypothesis로 `normalize_term` 멱등성, 단위 변환 왕복, `blocking_key` 순서 무관 | 매개변수 표 테스트(`parametrize`)로 대신한다 |

## 부록 B · v0.2 검토 항목 반영 위치

v0.3 당시 기록이다. 표의 `ground_truth`·`ground_truth_walkthrough.md`는 v0.3.2에서 `data/gold/`와 gold test(13.1절)로 바뀌었다.

| 검토 항목 | 문제 | v0.3 반영 |
| --- | --- | --- |
| C1 | auto 모드 무한 루프 | 8절 `auto_hold` → END(needs_review), Step 1 테스트 h |
| C2 | 사람 수정값을 재추출이 덮어씀 | 5절 `overrides`, 3절 원칙 6, 7절 재추출 대상(decision 있으면 없음), 부록 A.4 5·6, Step 6 테스트 |
| C3 | 이슈 생명주기 없음 | 5절 `issues_by_stage` 리듀서, 6절 이슈 모델·`active_issues`, set_class 초기화, Step 1 test_issues |
| C4 | 품번 재발급, 유령 품번 | 7절 `reserve_part_no` 노드, 10.7절 예약·등록 순서, `link_to`는 MATCH, `link_conflict`, Step 8 재실행 테스트 |
| C5 | ground_truth 달성 불가(8mm, Zn, 문서 속 협력사 품번, 가중치) | 10.1절 `value_patterns`·terms(Zn), extract의 `supplier_part_no`, 가중치를 KEY_PROPERTY로, Step 3 ground_truth·`ground_truth_walkthrough.md` |
| C6 | 미해소 개념 등록, "None" 동의어 | 6절 `unresolved_concept`(error), `null_tokens`, `is_none` 개념과 `presence=stated_none` |
| C7 | 평가가 오염된 마스터를 읽음 | 12절 평가 격리(`neo4j-eval`, `eval prepare`, 시드 해시 확인) |
| D1 | settings에 속성 이름 | KEY_PROPERTY의 weight·tolerance, settings는 전역 값만 |
| D2 | 코드 상수 등급 | 6절 등급 출처 열, settings `issue_levels` |
| D3 | 제약 덮어쓰기 모호 | 10.1절 필드 단위 상속, 10.2절 컴파일 시 펼치기 |
| D4 | 계열에 형제 누락 | 7절 family_root, 10.6절 FIND_CANDIDATES |
| D5 | 개념형 블로킹 키, 인덱스 없음 | 컴파일 검사(리터럴 블로킹 키), 개념 코드도 노드 속성, `ddl.py` 인덱스 |
| D6 | 속성 삭제·변경 시 고아 값 | 10.4절 3번 제품 보호 확장 |
| D7 | 판단 버전 기록 부정확, 실행 중 버전 혼재 | 3절 원칙 3, 스냅샷 고정, 승인 시 재고정, register 트랜잭션 내 버전 확인, git_commit·정규 해시 |
| D8 | trace가 문서당 하나가 아님 | 12절 metadata `thread_id`, `langsmith_thread` |
| D9 | 타입·문서 구성 모순 | 5절 타입 수정(raw_text optional, raw_value, presence, note), block_id 규칙, docs/PRD.md에 부록 A 포함, rv-0001 발급 규칙, `property_specs`로 이름 통일 |
| P1 | 매핑 프롬프트 | 부록 A.1(도메인 예시 제거, 근거 우선 필드 순서, 범주 신호, 문서 지시 무시), 7절 코드 점수, 후보 필터 → 정렬 |
| P2 | 추출 프롬프트 | 부록 A.2(presence, 복합 표기 일반화, 형식 변환 금지, 허용값은 힌트, 표기 예 열의 출처 = property 표기) |
| P3 | 재추출 프롬프트 | 부록 A.3(대상 속성만, not_found가 올바른 답), 재추출 범위 제한, 평가자 `no_fabrication` |
| P4 | CLAUDE.md | PRD 참조 위주로 축소, 멈출 범위 열거, ground_truth·ontology·파괴 명령·비밀 금지 |
| P5 | 개발 순서 | Step 2a/2b 분할, 스텁 분기 제거(node_overrides), 누락 테스트 추가, 실제 LLM 기준 3회 반복, version 올리기 명시 |
| A1 | 그래프 구조 | `stage_review`, `reserve_part_no`, needs_review 종료 |
| A2 | 스냅샷 | 10.2·10.5절, `OntologySource` |
| A3 | 규칙 유형 확장 | `ontology/rules/` 플러그인 |
| A4 | 의존성 주입 | 11절 Runtime context, `resolve_context` |
| A5 | 오류 처리 | 11절 재시도 정책, `failed`, `registry retry` |
| A6 | 이력 덮어쓰기 | 10.7절 `evidence_event`(추가만) |
| A7 | 계약·확장 | 9절 `contract_version`, 문서 단계·후보 단계 분리 방침 |
| A8 | 평가 설계 | 12절 평가자 5종, `num_repetitions=3` |

## 부록 C · v0.3.1 검토 항목 반영 위치

| 검토 항목 | 문제 | v0.3.2 반영 |
| --- | --- | --- |
| C1 | reserve·register 단계 오류가 지워지지 않아 승인이 영구히 막힘 | 6절 무효화 표(`resume` → reserve·register), `lifecycle.invalidate`, 9절 되돌아온 건 설명, Step 1 테스트 i, Step 8 회복 테스트 |
| C2 | register의 `ontology_changed`가 warning이라 등록 없이 END | 5절 `register_outcome`, 3절 원칙 8, 8절 `route_after_register`, 10.7절 등록 순서, Step 1·8 테스트 |
| C3 | `repinned`를 되돌리는 규칙이 없어 승인 루프 | 5절 주석, 7절 `apply_decision` ⑤⑥(매 재개마다 재계산), 8절 표, Step 1 테스트 j |
| C4 | 저신뢰 매핑 경로에서 추출 없이 approve 가능 | 6절 `allowed_actions`, 9절 계약 설명·예시, Step 0w 목업, Step 1 테스트 b |
| C5 | confirmed 중복을 신규로 승인, 협력사 품번이 품번 둘을 가리킴 | confirmed 신규 등록 금지(가정 D5), 6절 `duplicate_confirmed`·`duplicate_unresolved`·`supplier_part_taken`, 7절 reserve 1~4, 10.7절 4, Step 8 spec_05 테스트 |
| C6 | 신규 등록의 MERGE가 기존 품목을 덮어씀 | 3절 원칙 9, 6절 `part_no_collision`, 10.7절 3, Step 8 순번 초기화 테스트 |
| C7 | dedupe가 현재 그래프의 계층을 탐색 | 7절 유사도 2, 10.5절 `descendants`, 10.6절 쿼리, Step 7 고정 버전 재현 테스트 |
| H1 | 사람 값에서 나온 normalize 오류가 가려짐 | 6절 `active_issues`(extract 단계만 제외), Step 1·6 테스트 |
| H2 | 기준 단위·체계 변경 무방비 | 10.4절 3번 확장, Step 2a 테스트 |
| H3 | 블로킹 인덱스 미사용 | 10.3절 `blocking_key`, 10.6절 쿼리, ddl.py 예외 제거, CLAUDE.md 원칙 12, Step 7 EXPLAIN 테스트 |
| H4 | 재고정 후 property_specs가 옛 버전 | 7절 `apply_decision` ⑤, 6절 `class_removed`, Step 1 test_decision |
| H5 | 구분 근거 없이 하위 클래스 통과, 부동소수 경계 | 7절 구분 근거 게이트·반올림, settings `distinguishing_missing_cap`·`round_digits`, Step 5 테스트 |
| H6 | 재추출 전 LLM 값이 이력에 없음 | 5절 `extraction_attempts`, 부록 A.4 6, 7절 stage_review, Step 8 spec_01 테스트 |
| M-1 | set_class 뒤 재추출 조건 모순 | 7절 재추출 대상(`overrides` 기준), 3절 원칙 6, Step 1 테스트 e, Step 6 테스트 |
| M-2 | 규칙의 null 처리 | 10.5절 규칙 플러그인 설명, Step 2b 테스트 |
| M-3 | null 표기와 stated_none 순서 | Step 6 normalize 공통 ①② |
| M-4 | overrides 병합·되돌리기 | 5절 설명(키 단위 병합), 가정 T2(되돌리기는 범위 밖) |
| M-5 | dedupe 이슈 코드 미정의 | 6절 `duplicate_confirmed`·`supplier_*` |
| M-6 | supplier 없음·불일치 | 6절 `supplier_unknown`·`supplier_part_mismatch`, 7절 유사도 1, 10.7절 4 |
| M-7 | 저장소 간 정합 | 11절 `registry reconcile`, Step 8 |
| M-8 | 평가 동시 실행과 첫 검토 시점 | 12절 실험 실행, Step 9 target·격리 테스트 |
| M-9 | `auto_hold`가 계약으로 샘, class_inconsistent 중복 보고 | 9.1절, Step 0w, 6절 표 |
| 유지보수 M1 | 수명 규칙 분산 | `lifecycle.py`, 3절 원칙 7, CLAUDE.md 원칙 6 |
| 유지보수 M2 | review 노드 과밀 | `decision.py`, 7절 review, CLAUDE.md 원칙 11 |
| 유지보수 M4 | 손계산 문서 드리프트 | gold test(13.1절), Step 3, 단계적 활성화 |
| 유지보수 M5 | 계약 표현 중복 | 9.1절 선택·null 구분 규칙과 동기화 테스트(TypedDict 제거는 보류) |
| 유지보수 M6 | State 접근 규율 | 5절 `NODE_WRITES`, Step 1 test_node_writes |
| 유지보수 M7 | 버전 올림 누락 | 10.2절 올림 기준, `ontology diff` 제안, `versions.lock` 테스트 |
| 유지보수 M3·M8 | 자료형 플러그인, 문서 앵커 | 뼈대 이후(가정의 '자료형 확장'). 문서 앵커는 PRD를 docs/에 옮길 때 적용 |

## 부록 D · v0.3.3 프론트엔드 목업 병합 반영 위치

| 목업에서 온 것 | 다르던 점 | v0.3.3 반영 |
| --- | --- | --- |
| 화면 S-01~S-04, K-PLM 디자인(DESIGN.md, tailwind 토큰, 셸) | PRD는 검토 화면 하나만 새로 만들 계획이었다 | 2절 범위, 13절 web/ 구조, Step 0w 4번(동작 바꾸지 않고 옮김) |
| API 초안 A-01~A-11(documents·drafts·products) | PRD는 `/api/reviews` 목업 두 개뿐이었다 | 9.2절(경로는 목업, 본문은 계약, A-12~A-15 추가), Step 10 |
| 펌프·밸브 제품, 모델번호·제조사, BOM | PRD는 볼트 부품, 품번·협력사 품번, BOM 범위 밖 | D8, 확장 '제품과 BOM', `VITE_FEATURE_PRODUCTS`, `part_label` |
| 단계 upload·parse·extract·map·validate, 상태 review | 분류가 추출보다 먼저이고 정규화·중복 단계가 있다 | 9.2절 단계·상태, 10.7절 `current_stage`·uploaded |
| 0.5초 자동 저장(PATCH) | 수정 한 번이 검토 라운드 하나 | D9, 9.2절 A-05·A-12, 10.7절 `draft_edit` |
| '다른 제품(신규) / 같은 제품(반려)' | 같은 부품이면 연결, confirmed면 신규 금지 | D5, 9.2절 중복 선택, Step 0w 5번 |
| `can_approve`를 서버가 계산 | 같음. 이름이 다르다 | `allowed_actions`·`approve_blockers`·`pending_edits` 세 값, CLAUDE.md '화면에서 판단하지 않는다' |
| 반려 사유 DUPLICATE·LOW_QUALITY·NOT_PRODUCT·OTHER | D5의 '핵심 속성은 같지만 다른 부품'이 없다 | 9절 `reject_reason` 다섯 코드 |
| 원문 줄(lines), 줄 강조 | PRD payload에 원문이 없었다 | 9절 `blocks`, `properties[].block_id` |
| JavaScript + npm | PRD는 TypeScript + pnpm + 생성 타입 | D10, Step 0w 4번, ajv 스키마 검사 테스트 |
| 허용 형식 pdf·xlsx·xls·csv | 뼈대 파서는 md·txt·xlsx | 9.2절 A-01, 뼈대 이후 pdf |

## 부록 E · v0.3.3 검토 반영 위치

v0.3.3 검토(치명 5건, 높음 11건, 중간·낮음 40여 건)와 그 재검토의 권고를 반영했다. 재검토에서 '대안 채택'으로 정한 항목은 원래 제안 대신 대안을 넣었다. 뼈대 이후로 미룬 항목은 가정 5절에 있다.

| 검토 항목 | 문제 | 반영(권고) | 위치 |
| --- | --- | --- | --- |
| C1 | 운영 DB 초기화 후 재발급된 `rv-0001`·`doc-0001`이 thread·`created_by_review`·`:SourceDoc` 멱등 검사에 매치돼 남의 품목을 내 등록으로 오인하거나 덮어씀 | 대안 채택: 내부 키를 ULID로, 표시 번호 분리, 시작 가드 | 3절 원칙 11, 5절, 9절, 10.3절, 10.7절, Step 1 테스트 n·test_ids, Step 8 C1 회귀 |
| C2 | 품번 충돌 후 같은 예약 번호로 영구 교착 | 대안 채택: 순번·예약을 Neo4j로, 충돌 시 예약 폐기 후 새 번호 | 6절, 7절 reserve 4, 10.3절, 10.6절, 10.7절 3-3, Step 8 C2 회귀 |
| C3 | 중복 판정이 낡아 confirmed 중복이 신규 등록됨 | 원안 보완: 등록 트랜잭션에서 `:DedupeLock` 잠금 + 재판정, `stale`이면 dedupe로 | 4절, 5절, 6절 `duplicate_appeared`, 7절 유사도 7, 8절, 10.7절 3-1·3-2, Step 1 테스트 m, Step 8 |
| C4 | 비동기 재개의 상태 구분 불가와 이중 제출 | 원안 보완: `action_id` 멱등 키, `review_round`, `GET /actions/{action_id}`, 대기열 진입 시 processing, 저장분을 한 트랜잭션에서 작업으로 이동 | 9절, 9.2절 A-12·A-16, 10.7절 `api_action`, Step 0w, Step 10 |
| C5 | 선택 불가 개념이 경고만으로 등록됨 | 원안 보완(구조 우선): 개념값 불변식(`value`는 코드 또는 None, `candidates`), `not_in_allowed` error | 5절, 6절, 10.1절, 10.5절, Step 2b·6 |
| A-1 | Studio가 운영 마스터에 등록 | 원안 보완: `.env.studio`(별도 운영 DB, 평가용 Neo4j, dry_run) | 8절, 11절, 13절, Step 0·1 |
| A-2 | 재고정으로 빠진 속성이 `:Part`에 쓰임 | 원안 보완: `CompiledOntology.project()`를 쓰기 경계에, `unknown_property` 경고 | 6절, 10.5절, 10.7절, Step 2b·8 |
| A-3 | API 스레드의 SQLite 체크포인터 접근 | 대안 채택: 실행기가 payload를 `review_payload`에 기록, API는 운영 DB만 읽음 | 7절 review, 9.2절 A-04, 10.7절, Step 1·10 |
| A-4 | 구분 속성 없는 형제로의 확정 매핑, 단어 경계 없는 표기 일치 | 형제 근거 게이트(`sibling_markers`), `term_in_text` | 7절, 10.2절, 10.5절, Step 2a·5 |
| A-5 | 스냅샷이 Neo4j에만 | 대안 채택: git 커밋 + `compiler_version`, 더러운 트리 sync 금지(dev 예외) | 10.3절, 10.4절, Step 2a |
| A-6 | 재개 후 쓰기 중 실패의 재실행 동작 | 11절 명시, Step 1 테스트 n, Step 8 테스트 | 11절, Step 1·8 |
| A-7 | 평가 thread 겹침 | C1의 ULID로 해소 | 12절 |
| A-8 | 첫 검토 State를 updates로 잡음 | `stream_mode=["updates", "values"]` | 12절, Step 9 |
| A-9 | trace id와 run id 혼동 | `run_tree.trace_id` 명시 | 12절 |
| S-1 | 업로드 검증이 확장자뿐 | 크기·시트·행·블록 상한, 매직 바이트, 서버가 정한 파일 이름, defusedxml | 2절, 9.2절 A-01, Step 0·4·10 |
| S-2 | 문서에서 읽은 협력사 품번이 그대로 마스터에 저장 | 원안 보완: 매칭엔 쓰되 저장은 `confirm_doc_supplier_part_no`, auto 모드는 자동 연결 안 함 | 3절 원칙 12, 5절, 7절, 8절, 9절, 10.7절 4, Step 0w·8 |
| S-3 | `</document>`로 프롬프트 구획 탈출 | 대안 채택: 블록을 JSON 배열로 직렬화(프롬프트 0.3.0) | 부록 A, Step 5 |
| S-4 | 원문이 외부 서비스로 반출 | 팀 확인 T9 | 가정 1절 |
| S-5 | 인증 없음, reviewer 자기 신고 | `127.0.0.1` 바인딩 | 2절, CLAUDE.md, Step 0w·10 |
| S-6 | 운영 빌드에 가짜 API | 개발 빌드 전용 + 동적 import, Step 10에서 삭제 | 9.2절, Step 0w·10 |
| S-7 | Neo4j 포트 전체 공개 | `127.0.0.1` 바인딩, 빈·기본 비밀번호 거부 | Step 0 |
| S-8 | value_patterns 정규식 역추적 | `normalize.max_value_length`로 자른 뒤 적용 | Step 0·2b |
| S-9 | 반복 처리로 크레딧 소모 | `llm.max_calls_per_invocation`, `api.max_queue` | 11절, Step 0·5·10 |
| F-1 | 클래스 없음 payload 미정의 | `ClassInfo.code` nullable, 예시 추가 | 9절, Step 0w |
| F-2 | spec_03 기대값 모순(`:SupplierPart`) | 원안 유지: `:SourceDoc` 연결만 | 14절, Step 8 |
| F-3 | 협력사 기준 데이터 없음, 협력사 품번 표기 차이 | `suppliers.yaml`, `normalize_part_no` 비교 키 | 10.1절, 10.3절, 10.6절, Step 2a·2b·10 |
| F-4 | `PropertyView`에 자료형·선택지 없음 | `datatype`, `canonical_unit`, `allowed`, `candidates` | 9절, Step 0w |
| F-5 | 단위 없는 값을 조용히 간주 | 대안 채택: 속성 데이터 `assume_unit`, 그 외 `unit_assumed` 경고 | 6절, 10.1절, Step 6 |
| F-6 | 클래스 지정 시 저장분 남음 | 원안 유지: 버리고 `review_action.payload`에 기록 | 9.2절 A-13 |
| F-9 | 예약 키 누락 | 원안 유지: 메타 필드 전부 예약 | 10.2절 |
| F-10 | 사내 문서에 협력사 필수 | 협력사 선택 | 5절, 9.2절 A-01 |
| F-11 | decimal 블로킹 키 형식 | 블로킹 속성은 string·concept만 | 10.2절 |
| F-12 | 검토·등록 단계 표시 없음 | 단계 8개 | 9.2절 |
| F-13 | 같은 파일 재업로드 감지 없음 | SHA-256, `duplicate_of` | 9.2절 A-01, 10.7절 |
| F-14 | `final_value` 정의 없음 | 마스터에 남은 값, `differs` | 10.7절 |
| M-1 | 가짜 API가 서버 규칙을 다시 구현 | 대안 채택: Step 10부터 데모 백엔드, 가짜 API 삭제 | 9.2절, Step 3·10 |
| M-3 | 단위표가 코드에 | 원안 유지: `ontology/units.csv` | 10.1절, Step 6 |
| M-4 | 절 번호 참조 | 원안 보완: 앵커만 지금, 분할은 뼈대 이후 | 이 문서의 쓰임, CLAUDE.md |
| M-5 | 본문 제목 버전 | 수정 | 개발 PRD 제목 |
| M-6 | 등급 출처 겹침 | 겹침 검사 | 6절, 10.2절, Step 2a |
| M-8 | 프롬프트 버전 기록 위치 | `review_task.model`·`prompt_versions` | 7절 stage_review, 10.7절 |
| T-1 | gold가 모두 정상 경로 | gold 8건(저신뢰, 비부품, 규칙 위반) | 13.1절, Step 3 |
| T-2 | 경합 테스트 없음 | 원안 보완: 실행기 동기 모드로 순서를 테스트가 정함 | Step 8·10, CLAUDE.md 코드 규칙 |
| T-3·T-4 | 치명 결함 회귀, Studio·명세 투영 | 회귀 테스트 | Step 1·2b·6·8 |
| T-5 | `link_conflict`·`class_inconsistent` 미검증 | link_conflict 테스트. class_inconsistent는 변형 온톨로지 테스트를 Step 6에 둔다 | Step 6·8 |
| T-6 | 허용오차 부동소수 경계 | 비교 전 반올림 | 7절 유사도 3, Step 7 |
| T-7·T-8 | 업로드 보안, 프롬프트 인젝션 | 상한·형식 테스트, 인젝션 말뭉치 | Step 4·5·10 |
| T-9 | 재개 후 실패 | Step 1 n, Step 8 | Step 1·8 |
| T-10 | Neo4j 테스트 격리 | `clean_neo4j` 픽스처 | Step 0 |
| T-12 | 계약 하위 호환 | CI 검사 | 9.1절, Step 0w |
| T-13 | 3회 반복 판정 기준 | 판정 기준 명시 | Step 5 |

## 부록 F · v0.3.5 반영 위치 (Step 1 구현 중 질문)

Step 1까지 구현한 상태에서 나온 질문 두 건이다. 이미 만든 코드는 'Step 1 보완' 커밋 하나로 고치고, 계약과 웹 화면은 바꾸지 않는다.

| 질문 | 문제 | 결정 | 위치 |
| --- | --- | --- | --- |
| `approve_blockers`의 범위 | 오류 이슈를 모두 승인 차단으로 보면, reserve·register에서 되돌아온 이유(예: `duplicate_unresolved`)와 거부된 재개 값(`invalid_decision`)이 승인 버튼을 잠근다. 서버는 재개 때 이슈를 지우지만 화면은 버튼을 비활성으로 그려 다시 승인할 길이 없다 | 이슈 종류(`state`·`feedback`)를 두고 오류 등급의 `state`만 막는다(D11). `resume`이 비우는 단계의 코드는 모두 `feedback`이어야 한다는 일관성 테스트 | 6절 표·`approve_blockers`·종류 설명, 9절, CLAUDE.md 원칙 6, Step 1 테스트 |
| 중복 후보의 기존 품번 값 | `DupCandidate`에 기존 품번 값이 없어 payload의 `label`·`key_values`를 State만으로 채울 수 없다. review가 다시 조회하면 점수와 화면 값이 어긋나고, `build_payload`가 순수 함수가 아니게 되며, 재개 때 같은 화면이 보장되지 않는다 | dedupe가 읽은 값을 `DupCandidate.part_values`로 남기고 `build_payload`가 계산한다(D12). 계약에 `part_values` 자리가 있으면 채운다(계약 변경 없음) | 5절, 7절 dedupe 8·review, 9절, Step 1·7 |

## 부록 G · v0.3.6~v0.3.7 반영 위치 (Step 3~5 구현 중 결정)

| 질문 | 결정 | 위치 |
| --- | --- | --- |
| 채점 묶음을 켤 수 없음(spec_01의 재추출 기대가 Step 5 묶음에 있음, spec_06·07의 정규화·중복 묶음이 처음부터 맞음) | 체크포인트는 기대값이 처음 참이 되는 Step의 묶음에 둔다. 해당 없는 묶음은 두지 않는다. 기대값은 바꾸지 않고 옮기기만 했다(310개 중 변경 0) | 13.1절, D15 |
| spec_02의 F-2001 후보 | 7절 공식대로 0.75 suspected. 13.1절 예시를 고쳤다 | 13.1절 예시 |
| 클래스가 null일 때 `distinguishing_ok` | 모두 거짓·빈 값, 점수 0 | 7절, D14 |
| spec_06 '생지'의 presence | 추출 규칙 5에 따라 stated_none(근거는 모델 답이 아니라 규칙) | 13.1절 '기대값 수정의 근거', D16 |
| 'Zn'을 LLM이 모호하다고 답함 | 어휘표로 하나로 풀리면 코드가 모호 표시를 지운다. 'Zn' = 아연도금 확정. 허용값 힌트에 개념별 표기 | 부록 A.2·A.4, Step 5, D13 |
| `registry ping`이 LLM을 부름 | 기본은 부르지 않고 `--llm`일 때만 | Step 0 |
| 추출 프롬프트 버전 | 0.3.1(허용값 힌트 렌더링 변경). 프롬프트 원본은 레포의 `src/registry/llm/prompts/*.md`이고, 부록 A는 그 사본이다. 레포에서 version을 올리면 다음 PRD 개정 때 부록 A를 맞춘다 | 부록 A |

**v0.3.7: v0.3.6과 레포가 다르던 곳**

| 다른 곳 | 맞춘 쪽 | 결과 |
| --- | --- | --- |
| gold normalize 묶음에 map_class·extract·dedupe 단계 이슈가 섞임 | gold를 고친다(승인) | `issues_by_stage`를 이슈를 만드는 단계의 묶음으로 나눈다. 값 변경 없음. Step 6에서 normalize를 켤 때 스텁 dedupe 때문에 실패하지 않는다 |
| 재추출 없는 사양서의 호출 수·retry_count 위치(레포 llm, PRD normalize) | PRD를 레포에 맞춘다 | '기대값이 처음 참이 되는 Step' 기준으로 llm 묶음이 맞다. 한 번 켠 묶음은 계속 검사되므로 Step 6 회귀도 잡힌다 |
| 추출 프롬프트 머리글(레포 '허용값(힌트)') | PRD를 레포에 맞춘다 | 0.3.2로 올리지 않는다. 렌더링 형식은 부록 A.2 아래에 설명으로 둔다 |
| 블록 JSON 이스케이프(레포는 `<`·`>`·`&`도) | PRD를 레포에 맞춘다 | 글자 그대로의 `</document>`는 JSON 인코딩만으로 막지 못하므로 레포가 맞다 |
| 결정 번호(PRD와 DECISIONS.md가 다름) | PRD를 DECISIONS.md에 맞춘다 | D13 Zn, D14 클래스 null, D15 채점 묶음, D16 '생지' |
| 부록 G 누락 | PRD를 고친다 | v0.3.6 작성 때 부록 추가 명령이 실행되지 않은 실수였다. 이 부록이다 |
| A.4 note 덧붙임 | PRD를 레포에 맞춘다 | LLM이 준 note는 "(LLM: 원래 note)"로 뒤에 붙인다 |

## CR-001 품번 체계 (10/31)

상세 설계와 근거는 [`docs/changes/CR-001-part-no-scheme.md`](changes/CR-001-part-no-scheme.md)(v3 승인)다. 이 절은 결정 요약과 운영 절차만 둔다. 구현은 통합 브랜치 `cr-001`에서 단위 U1~U6으로 나눠 했다(설계서 8절). PRD에는 맨 앞 'CR-001 변경'과 각 앵커(#neo4j, #storage, #ops-db, #issues, #nodes, #runtime, #gold, #done)에 반영했다.

### 결정 요약

출처: **직접** = 사용자가 품번 체계 grill 세션에서 답함. **위임** = 세션 opms-02가 사용자 위임으로 답하고 슈퍼바이저 opms-56이 확정(사용자 직접 확인은 대기, 설계서 9절). **설계** = 설계서가 정한 구현 세부. **검토** = 슈퍼바이저 opms-56의 아키텍처 검토 의견(R·V 번호). **슈퍼바이저** = 사용자 위임으로 opms-56이 미결을 정함.

| # | 결정 | 출처 |
| --- | --- | --- |
| Q1 | 품번에 의미를 담지 않는 단일 순번(분류 접두어 없음) | 직접 |
| Q5 | `P-` + 숫자 11자리, 0으로 채운 고정 폭(`P-00000000001`, 13자). 고정 폭이라 문자열 정렬이 번호 순서와 같다 | 직접 |
| Q2·Q8 | 시드 품번(`B-`, `F-`)도 새 형식으로 바꾸고 gold·예시도 함께 바꾼다(사양 변경) | 직접 |
| Q3 | 예약은 승인 뒤에(현행 유지) | 직접 |
| Q4·Q7 | 쓰이지 않은 예약은 폐기하고, 어떤 번호도 재사용하지 않는다 | 직접 |
| Q6 | 품번의 원장은 이 시스템(Neo4j `:Sequence`). ERP는 등록이 끝난 뒤 받아 간다 | 위임 |
| Q9 | 예약 상태 `active → used \| void`. `used`는 신규 등록 커밋과 같은 트랜잭션. 폐기 사유는 이슈 코드와 분리한 닫힌 목록 `rejected`·`linked`·`part_no_collision`. 방치된 `active`는 자동 만료하지 않고 reconcile이 보고만 | 위임 |
| Q10 | `linked` 폐기는 연결 커밋 트랜잭션 안. `rejected` 폐기는 review 노드가 재개 뒤 `record_resume`보다 먼저(R3). 폐기 메서드는 `void_active_reservation(review_id, reason) -> str \| None` 하나 | 위임 + 검토 + 설계 |
| Q11 | 형식은 `settings.yaml` `part_no: {prefix, digits}` 한 곳. `:Sequence`에 기록해 고정하고 다르면 거부. 상한(`10**digits - 1`) 초과는 전용 예외 | 위임 |
| Q12·Q13 | 품번은 삭제하지 않는다(나중에 obsolete). ERP 연동은 지금 만들지 않고 outbox 방향만 기록 | 위임 |
| Q14 | `link_to` 입력은 공백 제거·NFKC·대문자 → 정확 일치 → 없을 때만 형식으로 메시지를 나눈다. 0 자동 채움 없음 | 위임 |
| Q15·R6 | 순서는 결정적인 테스트 둘(잠금 확인, 실행기 동기 모드)이 증명하고, 스레드 동시 예약은 보조 스트레스 테스트 | 위임 + 검토 |
| Q16·Q17 | `migrate reservations`를 넓혀 `used` 전환·`origin` 채우기를 맡긴다. 형식 이전 명령은 만들지 않는다(기록 없음 + 발급 이력 있음이면 초기화 안내 오류) | 위임 |
| Q18·Q19·Q20 | 운영 DB `reserved_part_no`는 '마지막으로 예약한 번호(이력)'이고 스키마는 그대로. `used`·`linked` 전환은 dry_run 롤백 지점 앞. review 노드는 이미 주입받는 `ctx.products`로 폐기(의존에 `ProductRepo`) | 위임 |
| D-a·R1 | `:PartReservation.origin ∈ {review, seed, import}`. 시드는 `origin=seed`, `review_id=null`인 `used` 예약. `import`는 값 자리만 | 설계 + 검토 |
| D-a2·V1 | 현재 접두어로 시작하지 않는 시드는 예약 없이 적재, 접두어는 같은데 형식이 틀리면 seed load 실패 | 설계 + 검토 |
| R2 | 빈 번호 찾기는 예약 노드뿐 아니라 같은 번호의 `:Part`도 건너뛴다 | 검토 |
| D-b | 등록 때 예약이 `active`가 아니면 롤백(`part_no_collision`, `data.reason="reservation_not_active"`) | 설계 |
| D-c | 예약할 때 그 검토 건에 `used` 예약이 있으면 그 번호를 돌려준다(등록 커밋 뒤 재실행) | 설계 |
| D-d | 체크 디짓은 넣지 않는다. `PartNoFormat`에 `check` 필드도 두지 않는다 | 슈퍼바이저 |
| D-e | 리비전은 품번 형식에 넣지 않는다. 나중에 `(part_no, rev)` 키의 별도 노드 | 검토(R5) |
| D-f | 구조를 먼저 바꾸고(U1~U4는 `digits: 6`) 형식 값과 시드 변환은 U5에서 함께 | 설계(R4) |
| D-g | 개발 DB는 사용자가 직접 초기화한다. 에이전트는 실행하지 않는다(아래 절차) | 슈퍼바이저 |
| D-h | `data/demo_seed/`·`data/samples/`(미추적)는 범위 밖(아래 안내) | 슈퍼바이저 |
| D-i | `settings.reconcile.stale_reservation_days: 30`(보고 전용) | 슈퍼바이저 |

### 승인된 사양 변경: gold·테스트 기대값

형식(Q5)과 시드 번호(Q2·Q8)를 사용자가 직접 정했으므로, 그에 따라 기대값이 바뀌는 것은 테스트를 통과시키려는 수정이 아니라 승인된 사양 변경이다(CLAUDE.md '하지 말 것'의 예외 근거). 매핑은 파일 순서대로 `B-10234 → P-00000000001`, `B-10235 → P-00000000002`, `F-2001 → P-00000000003`이고, 신규 품번은 `P-00000000004`부터다(seed load가 `:Sequence.next`를 시드 최대 순번 다음으로 올린다). 바뀐 파일은 `settings.yaml`(`digits: 11`), `data/seed/parts.yaml`, `data/gold/spec_02~05`, 계약 예시(`contract_examples.py` → `contracts/examples/`), 테스트·웹의 품번 리터럴이다(목록은 설계서 7절 '기대값 변경 목록'). 경로(path)·판정(verdict)·묶음(GOLD_STAGES)은 바뀌지 않는다. 협력사 품번(`HB-0830`)과 제품 목업 id(`P-0006` 등)는 치환 대상이 아니다.

### 운영 순서: migrate → reconcile

이전 데이터(CR-001 전의 예약)가 있는 DB는 다음 순서로 맞춘다. 앞의 두 명령은 기본 dry run이다.
1. `uv run registry migrate reservations`(바뀔 것 확인)
2. `uv run registry migrate reservations --apply`: 옛 모양 → 번호마다 노드 하나(D20), `origin` 채우기(T10), 등록이 끝난 `active` → `used`(T9). 형식은 기록하지 않는다
3. `uv run registry reconcile`(보고)
4. `uv run registry reconcile --apply`: 등록 기록 누락을 다시 기록하고, 운영 DB에서 종료된 검토 건(반려·연결)의 `active` 예약을 폐기한다(T8). 검사 2~5(오래된 `active`, used 예약 없는 품목, 운영 DB 사본 불일치, 반려 기록 누락)는 보고만 하고, 5는 `registry retry`로 이어 간다

형식 기록이 없는 DB(CR-001 전에 만든 DB)에 발급 이력이 있으면 예약이 `PartNoFormatUnrecorded`로 멈춘다. migrate는 이것을 풀지 않는다(Q17). 평가 DB는 `uv run registry eval prepare`로, 개발 DB는 아래 절차로 초기화한다.

### 개발 DB 초기화 절차(D-g)

**사용자가 직접 실행한다. 에이전트는 이 명령들을 실행하지 않는다**(CLAUDE.md '하지 말 것': 테스트 컨테이너 밖의 파괴 명령 금지. 초기화 명령은 평가 DB용 `eval prepare`뿐이다).
1. Neo4j 개발 컨테이너를 멈춘다(`docker compose stop neo4j`)
2. `data/neo4j`, `data/ops.sqlite`, `data/checkpoints.sqlite`를 다른 곳으로 옮겨 백업한다(지우지 않고 옮긴다)
3. `docker compose up -d neo4j`
4. `uv run registry ontology sync`
5. `uv run registry seed load`(새 형식이 `:Sequence`에 기록되고 시드 예약 3건이 생긴다)
6. `uv run registry reconcile`로 '어긋난 건 없음'(0건)을 확인한다

평가 DB는 `docker compose up -d neo4j-eval` → `uv run registry eval prepare` → reconcile 0건 확인이다. Studio 운영 DB(`data/ops.studio.sqlite`)는 Studio를 다시 띄울 때 새로 만든다.

### 미추적 시드 데이터(D-h)

`data/demo_seed/`·`data/samples/`(git 미추적, `B-10236`~`B-10243`, `F-2002`~`F-2005`와 그것을 가리키는 샘플 설명)는 CR-001 범위 밖이라 바꾸지 않았다. 주인이 그대로 커밋하면 접두어가 `P-`가 아니라서 seed load가 예약 없이 '옛 체계 품번'으로 적재한다(D-a2). 새 형식으로 바꾸려면 커밋된 시드 다음 번호(`P-00000000004`~)부터 파일 순서대로 매기고, 샘플 설명의 품번도 같은 매핑으로 바꾼다. `P-`로 시작하는데 자릿수가 틀린 번호는 seed load가 거부한다(V1).

### ERP·MES 방향(지금은 만들지 않음, 설계서 6절)

- **outbox**: 등록과 같은 Neo4j 트랜잭션에서 `(:OutboxEvent)`를 MERGE한다(원장이 Neo4j라 `:Part`와 함께 커밋·롤백). 키는 둘이다. `event_key = "{type}:{part_no}:{review_id}"`는 Neo4j 안의 중복 방지용(고유 제약), `event_id`는 `ON CREATE`로 한 번만 만드는 ULID이고 ERP에 넘기는 멱등 키다(원칙 13). dry_run은 함께 롤백된다. 과거분은 운영 DB `review_task`·`evidence_event(register)`로 채운다. 시드는 `origin=seed`라 쉽게 뺀다
- **리비전**: 품번 형식에 넣지 않는다(`-A`, `-01` 같은 접미어 없음). 나중에 `(part_no, rev)`를 키로 하는 `:PartRevision` 같은 별도 노드로 둔다. 예약은 번호 단위라 리비전과 무관하다
- **obsolete**: 품번은 지우지 않고 `:Part.status`(`active|obsolete`)와 대체 관계로 둔다. 예약 상태 `used`는 '번호의 운명'이라 부품이 obsolete가 돼도 그대로다. 그때 `find_candidates`·`link_to` 검사·목록 필터를 함께 고친다
- **기존 품번 들여오기**: `origin=import` 자리만 있다. 들여오는 규칙(예약을 만들지, 접두어가 겹칠 때)은 들여오기를 설계할 때 정한다
- **체크 디짓**: 넣지 않는다(D-d). 이 시스템에서 사람이 품번을 입력하는 곳은 `link_to`뿐이고 존재 확인·핵심 속성 비교가 틀린 번호를 잡는다. 넣으려면 13자 → 14자로 형식이 바뀌므로 **첫 운영 발급 전에만** 바꿀 수 있다

### 설계서와 달라진 점

설계서 본문은 승인본이라 고치지 않고, 끝의 '구현 중 달라진 점'에 같은 내용을 적었다.
- **반려 폐기의 회복 경로(R3)**: 설계서 3절 #runtime과 7절은 'review 노드의 Neo4j 일시 오류는 노드 재시도 정책이 다시 돌린다'고 썼다. 구현에서 review 노드는 interrupt를 품고 있어 재시도 정책 대상(`RETRY_NODES`)이 아니다. 재개 뒤 노드 안에서 재시도하면 재개 값을 잃고 다시 interrupt하기 때문이다. 실제 회복 경로는 '폐기 실패 → 검토 건 `failed`, 운영 DB에는 아무것도 쓰이지 않고 예약은 `active` → `registry retry`가 저장된 재개 값으로 review를 다시 돌려 폐기 → 기록'이다. 쓰기 순서(폐기 → `record_resume`)와 그 이유는 그대로다. PRD 11절 '반려의 쓰기 순서와 회복'
- **정리(U4b)**: reconcile의 예약 읽기는 운영 도구 전용 읽기 Protocol `ReservationAudit`(`stores/reservation_audit.py`)로 하고, 저장소를 조립하는 곳에서 제품 저장소와 짝이 맞는 구현을 함께 만들어 주입한다(`ProductRepo` Protocol은 그대로). 예약 종료 사유·출처의 값 이름은 `part_no.py` 한 곳에 모았다. 저장소 생성자의 형식 인자는 필수다(기본값으로 설정 파일을 읽지 않는다). CR-002에서 읽기 객체 이름을 `RegistryAudit`(`stores/registry_audit.py`)로 넓히고, 출처 값 이름을 `origin.py`로 옮겼다(아래 'CR-002 출처 기록')
- **모두 0인 번호**: 설계서의 `matches`(`^P-\d{11}$`)는 `P-00000000000`도 받지만, 구현은 형식에 맞지 않는 것으로 본다(`format`이 낼 수 없는 번호. 순번은 1부터). 숫자 칸은 ASCII 숫자만 받는다

`CLAUDE.md` 용어 절의 예시(`B-10234`, `P-000001`)는 사용자 영역이라 이 CR에서 고치지 않았다(남은 일).

## CR-002 출처 기록 (11/01)

상세 설계와 근거는 [`docs/changes/CR-002-provenance-origin.md`](changes/CR-002-provenance-origin.md)(v2 승인)다. 이 절은 결정 요약과 운영 절차만 둔다. 구현은 통합 브랜치 `cr-002`에서 단위 U1~U6으로 나눠 했다(설계서 8절. 구조 먼저, 값 나중). 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'에 적었다. PRD에는 맨 앞 'CR-002 변경'과 각 앵커(#issues, #contract의 9.1절, #web-api, #storage, #neo4j, #ops-db, #runtime, #layout)에 반영했다.

목표는 하나다. `review_id`·`created_by_review`는 ULID인 저장소 간 키(원칙 13)인데, 시드에 `'seed'` 표지값을 넣어 두어 이 값을 읽는 모든 곳이 예외를 알아야 했다. 이것을 없애고 `:Part`의 출처를 `:PartReservation`과 같은 목록으로 명시한다.

### 결정 요약

출처: **지시** = 슈퍼바이저 opms-56이 전한 범위와 필수 질문(사용자 지시). **설계** = 설계서가 정한 구현 세부. **검토** = opms-56의 설계 검토(설계서 9절, 사용자 위임). **조사** = opms-db 독립 조사(`docs/changes/CR-002-independent-inventory.md`). **슈퍼바이저** = 구현 중 opms-56이 정함(사용자 위임).

| # | 결정 | 출처 |
| --- | --- | --- |
| D1 | `:Part`에 출처 속성 `record_origin`(`review`·`seed`·`import`). 밑줄 있는 snake_case라 camelCase 온톨로지 속성과 겹치지 않는다. null 여부로 출처를 추론하지 않는다 | 지시 + 설계 |
| D2 | 출처 목록은 하나. `ORIGIN_*`·`ORIGINS`·`check_origin`을 `part_no.py`에서 `origin.py`로 옮기고 다시 내보내지 않는다. 예약 `origin`과 `:Part.record_origin`이 같은 목록을 쓴다. `REFERS_TO.source` 어휘(`seed.SEED_SOURCE`)는 따로 둔다 | 지시 + 설계 |
| D3 | `seed`·`import` 품목에는 `created_by_review`가 없다. `review`면 ULID다. 검토 건 품목의 `created_by_review`는 그대로 둔다(소유 확인과 migrate T9의 근거) | 지시 |
| D4 | null 안전 규칙: 출처·소유 속성은 Cypher에서 `<>`·부정으로 비교하지 않는다. 소유 확인은 Python `!=`. 정적 검사 테스트로 고정 | 지시 + 설계 |
| D5 | 등록의 소유 확인은 지금처럼 Python 비교. 시드(null)는 다른 검토 건의 품목으로 판정돼 `part_no_collision`으로 롤백. 롤백 `data`에 `record_origin`(진단용, 이슈 코드는 그대로) | 지시 + 설계 |
| D6 | reconcile의 '검토 건이 만든 품목'은 `record_origin = review`로 고른다. 출처가 없는 품목은 추정해 채우지 않는다(검사 6) | 설계 |
| D7 | seed load는 이미 있는 `:Part`의 출처가 `seed`가 아니면 `SeedError`(덮어쓰지 않음). 출처가 없으면 `registry migrate parts --apply`를 안내 | 설계 + 검토 |
| D8 | `REFERS_TO`에는 `origin`을 두지 않고 `source`가 출처를 함께 정한다(`input`·`document` → 검토 건, `seed` → 시드). 계약 `SupplierPartSource`와 화면 문구는 그대로 | 지시 + 설계 |
| D9 | `REFERS_TO`의 `source`·`review_id`는 처음 연결할 때만 쓴다(`ON CREATE`). 나중 확인은 운영 DB `review_action`과 `:SourceDoc`이 기록한다. Neo4j가 덮어쓰던 기존 결함을 고쳐 InMemory와 의미가 같아졌다 | 지시 + 설계 + 검토 |
| D10 | `PartView.origin`(non-null)과 `created_by_review: str \| None`. 출처 기록이 없는 품목은 저장소가 None을 그대로 주고 A-09가 409 `PROVENANCE_MISSING`. A-08·A-10·A-15는 이전 전에도 200 | 지시 + 검토 |
| D11 | 새 하위 명령 `registry migrate parts`(dry run 기본, `--apply`면 한 트랜잭션, 멱등, 일반 DB용). 옛 표지값은 이 이전 모듈에만 남긴다 | 지시 + 설계 + 조사 |
| D12 | 운영 DB·체크포인트·evidence 이벤트는 바꾸지 않는다('seed'가 없다) | 설계 |
| D13 | 구조 먼저(U1~U4), 값 나중(U5). 단위 사이에 실패 목록이 늘지 않게 | 지시 + 설계 |
| D14 | ERP 기존 품번 들여오기(`import`)는 만들지 않고 방향만(설계서 6절) | 지시 |
| D15 | reconcile 출처 검사 6(출처 없음)·7a(`review`인데 `created_by_review` 없음)·7b(`seed`·`import`인데 있음)·8(현재 형식 `:Part`와 `used` 예약의 출처 불일치, P5). 모두 보고만. `ReservationAudit` → `RegistryAudit`(주입 지점은 하나 그대로) | 설계 + 검토 |
| D16 | 컴파일 예약 키에 `record_origin`(응답·목록 검색·평가 DB 지문에서 메타 필드로 빠진다) | 설계 |
| I1 | 계약 버전을 1 → 2로 올린다(아래 '계약 버전 1 → 2') | 슈퍼바이저 |
| I2 | 옛 계약 버전으로 저장된 검토 payload는 A-04·A-05가 409 `PAYLOAD_OUTDATED`. 읽을 때 몰래 변환하지 않는다. 재개 요청은 저장 payload를 검증하지 않는다(아래 '저장된 검토 payload의 버전') | 슈퍼바이저 |
| I3 | 새 CLI `registry migrate review-payloads`(dry run 기본, `--apply`, 멱등). 버전 값만 바꾼 결과가 현재 계약 모델로 검증되는 행만 올리고 나머지는 보고만 | 슈퍼바이저 |
| I4 | 운영 순서는 `registry migrate reservations --apply` → `registry migrate parts --apply` → `registry migrate review-payloads --apply` → `registry reconcile --apply` 하나. 운영 명령 문자열(이 순서, API 오류의 `details.command`)은 API와 CLI가 한 모듈을 함께 쓰고 형식은 `registry …` | 슈퍼바이저 |
| I5 | `migrate parts`는 `:Part`에 `migrated_at`을 쓰지 않는다(예약 키가 아니라 속성값처럼 새어 나간다. 승인된 `:Part` 모양에도 없다) | 설계(U4) + 슈퍼바이저 |
| I6 | `migrate parts`는 구현 중간 단계(U2~U4) 코드로 seed load한 DB의 옛 값도 정리한다: `record_origin=seed`인데 `created_by_review='seed'`인 `:Part`의 `created_by_review`, `source=seed`인 `REFERS_TO`의 `review_id='seed'` | 슈퍼바이저 |

### 승인된 사양 변경: 테스트 기대값·계약 예시

D3·D9·D10은 지시 범위의 결정이고 설계서 v2가 승인됐으므로, 그에 따라 기대값이 바뀌는 것은 테스트를 통과시키려는 수정이 아니라 승인된 사양 변경이다(CLAUDE.md '하지 말 것'의 예외 근거, 설계서 7절 '기대값·준비 코드 변경 목록').
- 기대값(D3): seed load 결과에서 시드의 `created_by_review`가 없다(`test_seed_load.py`), `record_origin='seed'` 단언을 더했다
- 단언 쿼리(D4): `test_register_neo4j.py`의 `WHERE p.created_by_review <> 'seed'` 다섯 곳을 리터럴 없는 전체 수 비교와 `record_origin = 'review' AND created_by_review = $review_id`로 바꾸고, P2 위반 0건을 함께 단언한다(`<>`는 null 소유자 버그를 숨긴다)
- 단언 추가(D9): `test_spec05_document_supplier_part`에 `HB-0830`의 `REFERS_TO` 출처 단언을 더했다(기존 단언은 그대로)
- 계약 예시(D10): `PartView` 예시에 `"origin": "seed"`, `"created_by_review": null`(`contract_examples.py` → `contracts/examples/`)
- 계약 버전(I1): `contracts/examples/`의 `contract_version`과 PRD 9절 payload 예시(`test_prd_payload_example_validates`가 읽는다)가 `"2"`
- 준비 코드: 손으로 만드는 `:Part`와 `_Part(...)`에 `record_origin`, `UPSERT_PART` 직접 호출에 출처. 출처 검사를 `test_part_no.py`에서 `test_origin.py`로 옮겼다(내용 같음)
- 바뀌지 않음: gold 전부, `REFERS_TO.source`의 `"seed"` 기대값, 예약의 `origin: 'seed'`

### 계약 버전 1 → 2

`PartView`에 필수 필드 `origin`을 더하고 `created_by_review`를 `str | None`으로 바꾼 것은 하위 호환이 아니다. 이전 예시(`origin` 없음)가 새 스키마를 통과하지 못하므로 PRD 9.1절('올리지 않은 변경은 하위 호환')과 `scripts/check_contract_compat.py`(버전이 같으면 기준 커밋의 예시가 현재 모델을 통과해야 한다)를 지키려면 버전을 올려야 한다. 설계서는 `origin`을 non-null로 정하면서(9-2) 버전을 말하지 않았고, U3에서 슈퍼바이저가 올리기로 정했다. 함께 바뀐 것은 `ReviewPayload`·`DraftView`·`Health`의 `contract_version` 값뿐이다. 다음 비호환 변경은 3이다(확장 '등록 후 속성 변경'·'제품과 BOM'도 그때 3).

### 저장된 검토 payload의 버전

- 운영 DB `review_payload`의 payload는 만들 때의 `contract_version`을 그대로 갖는다. 계약 버전을 올리면 그 전에 저장된 payload는 옛 버전이다
- A-04(조회)·A-05(저장)는 저장된 버전이 현재와 다르면 409 `PAYLOAD_OUTDATED`(`details.command`에 풀 명령)로 알린다. 읽을 때 몰래 변환하지 않는다: 변환 규칙이 API 읽기 경로에 숨으면 버전마다 늘어나고, 변환이 맞는지 아무도 확인하지 않는다
- 계약 버전을 올리면 운영자가 `registry migrate review-payloads --apply`로 저장된 payload를 올린다. 버전 값만 바꾼 결과가 현재 계약 모델로 검증될 때만 올리고, 검증에 실패하는 행(필드 모양이 실제로 바뀐 경우)은 바꾸지 않고 보고한다. 그런 변경을 하는 CR은 그 행의 처리를 따로 정한다
- 재개 요청(A-06·A-07·A-12·A-13)은 저장 payload를 계약 모델로 검증하지 않고(현재 라운드만 읽는다) 체크포인트로 재개하므로, 옛 버전이어도 동작한다. 의도한 동작이다. 재개 뒤 다시 멈추면 새 라운드의 payload는 현재 버전으로 저장된다

### 운영 순서: migrate → reconcile

이전 데이터(CR-001 전의 예약, CR-002 전의 `:Part`·`REFERS_TO`, 옛 계약 버전의 검토 payload)가 있는 DB는 다음 순서로 맞춘다. 각 명령은 `--apply` 없이 먼저 돌려 바뀔 것을 확인한다(기본이 dry run).
1. `uv run registry migrate reservations` → `--apply`: CR-001 예약 이전(번호마다 노드 하나, `origin` 채우기, `used` 전환)
2. `uv run registry migrate parts` → `--apply`: `:Part.record_origin` 채우기(`'seed'` → seed, ULID → review, 그 밖은 보고만), 시드의 옛 `created_by_review`·`REFERS_TO.review_id` 지우기. `source`가 seed가 아닌데 `review_id='seed'`인 관계는 보고만
3. `uv run registry migrate review-payloads` → `--apply`: 저장된 검토 payload의 `contract_version` 올리기
4. `uv run registry reconcile` → `--apply`: 검사 1~8. `--apply`는 등록 기록 누락과 검사 1(T8)만 고치고 출처 검사 6·7·8은 보고만 한다. 검사 6이 이전 뒤에도 남으면 `created_by_review`를 분류하지 못한 품목(`rv-0001` 같은 아주 옛 값 등)이라 사람이 판단한다(그런 DB는 초기화가 맞다)

CLI 도움말과 API 오류 안내는 같은 순서를 `registry …` 형식(앞의 `uv run` 없이)으로 보인다.

### 개발 DB: 이전 또는 초기화(사용자가 고른다)

개발용 Neo4j(`data/neo4j`)는 독립 조사의 읽기 전용 실측(설계서 5절)으로 `:Part.created_by_review`가 `'seed'` 15건, ULID 1건, null 0건이고, `REFERS_TO (source, review_id)`는 `('seed','seed')` 6건이며, CR-001 이전 모양 예약이 1건 있다. **사용자가 둘 중 하나를 직접 실행한다. 에이전트는 개발 DB에 쓰지 않는다**(CR-001 D-g와 같은 원칙).
- ① 이전: 위 '운영 순서' 1~4
- ② 초기화: 'CR-001 품번 체계'의 '개발 DB 초기화 절차(D-g)' 그대로. 정확한 상태가 필요하면 이쪽을 권한다(아래 '되살릴 수 없는 것')

평가 DB는 `docker compose up -d neo4j-eval` → `uv run registry eval prepare`(비우고 sync + seed load라 항상 새 모양) → `uv run registry reconcile`(검사 1~8 보고 0건)이다.

### 되살릴 수 없는 것

CR-002 전에는 `REFERS_TO`를 다시 연결하면 `source`·`review_id`를 덮어썼다(시드 협력사 품번을 문서 출처로 확인하면 `seed` → `document`). 이미 덮어쓴 `source`는 그래프에 이전 값이 남지 않으므로 `migrate parts`가 되살리지 않는다. 시드 파일과 대조해 되살리는 기능도 만들지 않았다(스냅샷이 필요하고 개발 DB에만 있는 일이다). 개발 DB 실측에는 덮어쓴 관계가 없었다. 개발 DB에서 spec_05류를 연결한 뒤라면 초기화(②)가 맞다.

### 미추적 시드 묶음(`data/demo_seed/`)

- **이전 전 DB에 적재하면 `SeedError`**: 출처 기록이 없는 `:Part`가 같은 번호로 있으면 seed load가 덮어쓰지 않고 실패한다(D7). 먼저 `registry migrate parts --apply`를 한다
- **다른 시드 묶음끼리 같은 번호면 서로 덮어쓴다**: `data/seed/`와 `data/demo_seed/`를 같은 DB에 적재했을 때 같은 품번이 있으면 둘 다 출처가 `seed`라 D7이 막지 않고, 나중에 적재한 값이 앞의 값을 덮어쓴다. 시드 묶음을 가르는 기록은 이 CR 범위 밖이다. 지금 두 묶음은 번호가 겹치지 않는다(`demo_seed`는 옛 체계 `B-`·`F-`. CR-001 D-h). 새 형식으로 바꿀 때는 'CR-001 품번 체계'의 '미추적 시드 데이터' 규칙대로 커밋된 시드 다음 번호부터 매겨 겹치지 않게 한다

### ERP·MES 방향(지금은 만들지 않음, 설계서 6절)

- **들여오기**: `record_origin=import`, `created_by_review` 없음, 들여오기 한 번을 가리키는 ULID `import_batch_id`(`ON CREATE`). 협력사 품번은 `REFERS_TO {source: 'import', import_batch_id}`이고 그때 `SupplierPartSource`에 `import`를 더한다. 등록의 소유 확인(D5), seed load의 출처 확인(D7), 검사 7, 처음 출처 보존(D9)이 이미 `import`를 막거나 안다
- **outbox**: 등록 이벤트 대상은 `record_origin=review`인 신규 등록과 연결이다. 시드·들여온 품목은 `record_origin`으로 바로 뺀다
- **리비전**: 시드·들여온 품목의 rev 1 요청자는 없음(null)이고 출처는 `record_origin`으로 가린다(PRD 확장 '등록 후 속성 변경과 이력')

## CR-003 온톨로지 제안 Agent (11/01)

상세 설계와 근거는 [`docs/changes/CR-003-ontology-agent.md`](changes/CR-003-ontology-agent.md)(v2 승인)다. 기획은 [`CR-003-ontology-agent-plan.md`](changes/CR-003-ontology-agent-plan.md)(v2.1), 사전 점검은 [`CR-003-ontology-audit.md`](changes/CR-003-ontology-audit.md)다. 이 절은 결정 요약과 운영 절차만 둔다.

구현은 통합 브랜치 `cr-003`에서 단위로 나눠 했다. 설계서 8절의 단위는 U1(set_class 재고정) → U2(compile 강화) → U3a(제안 접점) → U3b(Agent 서비스) ‖ U4(웹·계약·실행기) → U5(CLI apply·조립) → U6(문서)이다. 교차 검토의 수정 단위 U2b·U3c·U4b가 더해졌다. 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'에 적었다. PRD에는 맨 앞 'CR-003 변경'과 각 앵커(#graph, #nodes, #contract, #web-api, #storage, #neo4j, #ops-db, #runtime, #layout)에 반영했고, 개발 순서 끝 '확장 기능: 스키마 자동 추출'을 구현 기준으로 고쳤다.

사용자 지시(2026-11-01)는 "클래스가 없는 부품이 발견될 때 온톨로지(클래스와 관계)를 생성하고 연결하는 Agent"다. 사용자는 이 구현을 슈퍼바이저(opms-56)에게 직접 지시했고, 결정은 '묻지 말고 진행'으로 위임했다. 아래 '위임'은 그 위임으로 슈퍼바이저가 정한 것이다.

### 결정 요약

출처: **기획** = 기획 v2(슈퍼바이저 확정 D-1~D-15). **점검** = opms-25 사전 점검 + 슈퍼바이저 결정. **K·1R·S** = 1차 검토(opms-25 교차 검토 + 슈퍼바이저). **F·2R** = 2차 검토(opms-db 보안·동시성·멱등성·계약 + 슈퍼바이저). **P** = 슈퍼바이저 결정 P1~P8. **설계** = 설계서가 정한 구현 세부. **구현** = 구현 중 슈퍼바이저가 바꾼 것(사용자 위임, 설계서 '구현 중 달라진 점').

| # | 결정 | 출처 |
| --- | --- | --- |
| E1 | 범위는 A안: 웹 버튼으로 제안 생성·표시 + CLI 반영. 웹 승인·자동 PR·원본 DB 이전은 하지 않는다 | 기획 D-1 |
| E2 | 트리거는 검토자 버튼만. 켤지는 서버 값 `can_request_proposal`('누르면 새 작업이 생긴다': 같은 키의 행이 없거나 `failed`일 때만 참). **개정(KAN-88, D26)**: 같은 조건의 검토 건에서 서버가 처음 한 번 자동으로 요청한다. 버튼은 실패 재요청·다음 라운드용으로 남는다 | 기획 D-2 + 2R6 → D26 |
| E3 | Agent는 그래프 밖 서비스이고, 도구 없이 구조화 출력 1회(재시도는 `ontology_proposal.max_calls` 안) | 기획 D-3 |
| E4 | 허용 범위는 '추가만'(R-1~R-7). 범위값·가중치·허용오차는 출력 스키마에 없고 핵심 속성은 기본값(None)으로 채운다. 바꾸는 것은 관리자의 `--edited`뿐 | 기획 D-4 + K6 + 1R2 |
| E5 | set_class는 현재 버전으로 다시 고정하고 현재 스냅샷으로 검증한다. 버전이 바뀌면 review 단계 `ontology_changed`. 독립 단위(U1)로 먼저 | 기획 D-5, P3 |
| E6 | 제안은 운영 DB 새 표 `ontology_proposal`. 모델은 `ops_repo.py`의 `Base` 한 곳, SQLite 전용 문법 없음 | 기획 D-6, P5 |
| E7 | 승인·반영은 CLI(`registry ontology proposal apply`)만. **보완(CR-010 J1·J5)**: 웹 등록 판단(`accepted`·`declined`, A-35)이 생겼지만 제안 상태와 판단 기록만 바꾸고 반영 조건이 아니다. 승인·반영 주체는 그대로 CLI(OS 사용자 + git 작성자)다 | 기획 D-7 → CR-010 |
| E8 | sync와 register가 현재 `:OntologyVersion`에 같은 쓰기 잠금(속성을 남기지 않는 SET/REMOVE, RETURN 없음)을 잡고, 잠근 뒤 버전을 다시 읽는다. register는 `ALREADY_REGISTERED` 다음·버전 확인 직전, sync는 현재 스냅샷·사용량을 읽기 전 | 기획 D-8 + K3 + F4 |
| E9 | SHACL을 쓰지 않는다. 정합성은 compile lint + sync 보호 확장·재검증 보고 + 제안 검사 + gold·eval 회귀 | 기획 D-9 |
| E10 | 대기 건은 `in_review` 그대로, 새 반려 사유 없음. 제안 행에 요청한 검토자를 남긴다 | 기획 D-10 |
| E11 | settings 새 절 `ontology_proposal`(상한·호출 수·인용 길이·출력 크기) | 기획 D-11 + 2R8 |
| E12 | 반영 전 회귀: apply → 브랜치에 커밋 → gold → `eval prepare`(깨끗한 트리) → `eval --split smoke` → PR. `--allow-dirty`는 dev 보조 수단 | 기획 D-12 + 2R11 |
| E13 | apply는 현재 version의 minor를 올린다. 반영 한 번 = 제안 하나 = minor 하나 | 기획 D-13 + S2 |
| E14 | CLAUDE.md 개정은 기획 4.2절 ①~⑤ 문장 그대로. **정정(구현)**: 문서 단위(U6)는 CLAUDE.md를 고치지 않고 개정 문장을 이 문서에 옮겨 둔다. 반영은 사용자가 한다(아래 'CLAUDE.md 개정 필요') | 기획 D-14, P4 → 구현 |
| E15 | compile 강화: lint(오류 L1~L4·L6, 엄격 모드 L5, 경고 W1~W5), sync 보호에 selectable true→false, 기존 품목 재검증 보고. 현행 `ontology/`·fixtures는 lint 오류 0 | 점검 D-3 + K1 |
| E16 | lint와 제안 검사의 기준은 점검 R-1~R-7. 명명 정규식과 금지어(YAML 1.1 예약어, `RESERVED_KEYS`)는 `ontology/naming.py` 한 곳 | 점검 + 1R3 |
| E17 | 형제 리프 규칙은 lint 경고 W4. 오류(L5)는 제안의 새 리프에만(엄격 모드) | K1 |
| E18 | 한 번이라도 반영된 코드는 바꾸거나 지우지 않고, 지워졌던 코드는 다시 쓰지 않는다. 제안 검사는 막고 sync는 경고한다. 정의는 `diff.py`의 `codes_of`·`retired_codes`·`revived_codes` 하나 | P6 + K2 |
| E19 | 이력은 새 Protocol `OntologyHistory.codes_ever() -> CodeHistory`. `OntologySource`는 넓히지 않는다 | 설계 + K2 |
| E20 | 제안 저장 Protocol `ProposalStore`는 `OpsRepo`와 따로. 상태 Literal은 `proposals/records.py` 한 곳, contracts.py의 같은 Literal은 `get_args` 비교 테스트로 고정 | 설계 + 2R3 |
| E21 | 실행기 작업 `propose`는 review_task를 쓰지 않는다(`PIPELINE_KINDS`). 실패하면 제안 행만 `failed`. 결과 판정은 A-18 | P8 + F1 |
| E22 | 멱등 키 `proposal_key = "{review_id}\|r{review_round}\|{base_version}\|{prompt_version}"`(고유 제약). `base_version`은 요청 시점의 현재 버전. `failed`만 조건부 UPDATE로 다시 넣는다(`request_count`·`last_requested_*`, `requested_by`는 처음 요청자) | P8 + 2R1 + 2R5 |
| E23 | `class_suggestion`은 읽을 때 순수 함수(`proposals/followup.py`)로 계산한다. 조건은 넷(추출 전 `in_review`, 사람이 승인한 제안, 목표 클래스가 그 제안의 `new_codes`에 있음, 현재 스냅샷의 리프). 라벨은 현재 스냅샷. draft는 대상이 아니다. **구현**: '사람이 승인한 제안'은 `approved`·`applied`, 또는 `superseded`이면서 `decided_by`가 있는 것 | P2 + F3 → 구현 |
| E24 | 저장되는 `ReviewPayload`의 모양은 바꾸지 않는다. 새 정보는 읽을 때 만드는 `DraftView`·`DocumentView` 필드에만 | 슈퍼바이저 정책 + 설계 |
| E25 | YAML·CSV에는 덧붙이기만 한다. 확인은 셋(파싱 결과, 바이트 접두, 컴파일 해시). 어긋나면 원복. 의존성 없이 pyyaml `safe_dump`와 표준 csv. **구현(U7)**: 원복은 지금 바이트가 이번에 쓴 바이트 그대로인 파일만 원래 바이트로 되돌리고, 그사이 다른 바이트가 된 파일은 두고 오류에 목록을 적는다(남의 변경을 덮어쓰지 않는다) | P1 + 설계 → 구현 |
| E26 | apply는 커밋하지 않는다. 커밋 메시지(제안 id 포함)를 출력하고, 커밋·PR·머지·sync는 사람이 한다 | 설계 |
| E27 | Agent 프롬프트는 검토 건마다 기록되는 `PROMPT_NAMES`와 분리한 `AGENT_PROMPT_NAMES`에 둔다. `versions.lock`과 잠금 테스트는 두 목록을 모두 본다 | 점검 6절 |
| E28 | 테스트는 가짜 LLM(`GoldLLM`에 스키마 키 추가)만. 제안 품질 평가 세트는 2단계 | P7 |
| E29 | `data/gold`·`data/specs`·`data/samples`를 건드리지 않는다. 너트 사례는 `tests/fixtures/proposals/` | 설계 + S2 |
| E30 | 데모 백엔드는 제안 생성까지만(버전이 하나라 apply·sync·`class_suggestion` 없음). 데모 GoldLLM에 응답이 없는 문서는 `failed(no_prepared_response)` | 설계 + S2 |
| E31 | 제안 검사는 세 묶음뿐: ① 적용 전(`limit`·`text_rejected`·`no_evidence`·`retired_code`·`target_not_new`·`empty`) ② 가상 적용 원본의 compile + lint 결과 그대로 ③ '추가만'(`diff_compiled`의 추가와 `sibling_markers` 변경만 허용, 나머지 `not_additive`) | K2 + F3 |
| E32 | 제약의 `required`는 코드가 정한다(blocking·구분 속성은 true, 그 밖은 false). LLM 값은 `suggested_required`로 표시만 | 1R1 |
| E33 | `DraftView.class_assignment`(사람이 지정한 분류)를 운영 DB `review_action`에서 유도한다. `OpsRepo.list_review_actions` 선언 추가(구현은 이미 있음) | 1R7 |
| E34 | 덧붙일 파일의 형식 전제: 최상위 키 줄 하나, BOM이면 거부, None 필드 제외, CSV 주석 없음, 줄 끝은 원본(LF·CRLF)을 따른다. **구현(U7)**: 파일은 줄바꿈으로 끝나야 한다(어기면 거부. 설계서 4.4절의 '줄바꿈을 하나 더한다' 예외는 없앴다. 기존 바이트를 바꾸지 않는다) | 1R4 + 1R5 → 구현 |
| E35 | 문자열 거부(`text_rejected`)와 길이 상한은 모든 제안 문자열에. Unicode Cc·Cf·Zl·Zp, URL, `<`·`>` 거부. 인용은 `min_quote_chars` 이상이고 프롬프트에 넣은 블록이어야 한다. `llm_output` 저장은 `max_llm_output_bytes`가 상한 | K5 + 2R7 + 2R8 |
| E36 | 재시작 정리: API 앱 시작에서 `queued`·`running` 제안을 `failed(server_restarted)`로. `proposal reset`은 `failed(reset)`. 실행기 프로세스가 하나라는 전제(uvicorn worker 1개. `api/app.py` 머리말과 PRD #runtime) | F2 |
| E37 | 생성 함수는 주입한다(`ProposalGenerator` Protocol, `ProposalDeps.generate`). U5가 조립 지점에서 `ProposalService`를 연결한다. **구현**: U5에서 `generate`를 필수로 바꾸고, 그 전까지 있던 A-17의 501 분기를 없앴다 | F5 → 구현 |
| E38 | apply·revert는 `ontology/.proposal.lock`을 `O_EXCL`로 잡는다. 운영 DB 전이 직전에 해시를 다시 확인하고, 전이가 `rowcount == 0`이면 원복한다. 실행기의 결과 전이가 reset에 지면 로그만. **구현(U7)**: 전이 직전에 Neo4j 현재 버전도 다시 읽어 시작할 때와 다르면 기록하지 않는다. 잠금은 작업 폴더 하나 안의 동시 실행만 막는다(다른 worktree·PC는 조건부 전이와 버전 재조회가 막고, 그래도 겹친 approved는 mark-synced가 충돌로 둔다). 원복은 E25 규칙 | 2R2 → 구현 |
| E39 | apply·revert·reject·reset·mark-synced는 서버와 같은 `DATABASE_URL`로 실행한다. 실패 메시지에 운영 DB 경로, 절대 경로 권장 | 2R12 |
| E40 | `mark-synced`는 `registry ontology sync` CLI가 성공한 뒤에만 부른다(`loader.sync` 안이 아니다). `--allow-dirty` sync 뒤에는 부르지 않는다 | 2R10 |
| E41 | import 경계 테스트: `registry.api`와 `api/runner.py`는 `proposals.apply`·`proposals.synced`를 import하지 않는다(서비스도 직접 import하지 않고 주입받는다). **구현**: 하위 프로세스에서 `import registry.api.app` 뒤 `sys.modules`로 `proposals.apply`가 없음을 검사한다. `proposals.synced`는 reconcile 경로라 허용 목록에 두고, 조립 지점(`context.py`)을 거친 `proposals.service`는 간접 경로로 허용한다. U7에서 정적 검사를 더했다: `src/registry` 전체를 AST(`ast.walk`, 함수 안 import 포함)로 보아 `proposals.apply`를 import하는 곳이 `cli.py`뿐이다 | 2R9 → 구현 |
| E42 | 화면에 보이는 실패는 닫힌 오류 코드와 고정 문장뿐(원문은 로그). 제안 문자열은 텍스트 노드로만 그린다. CLI `show`는 `json.dumps` 출력(C1 문자도 `\u` 이스케이프) | 2R7 |

### 교차 검토 반영

- **1차(설계 v1 → v2)**: opms-25 교차 검토와 슈퍼바이저 K1~K6·1R1~1R8·S1·S2. 형제 규칙을 경고(W4)로 내리고 새 리프에만 오류(L5)를 낸다(K1). 제안 검사를 세 묶음으로 줄이고 이력 함수를 `diff.py`로 모았다(K2). 잠금 쿼리에서 RETURN을 빼고 다시 읽는다(K3). 그 밖에 재검증에서 예약 키 제외(K4), Cc·Cf·Zl·Zp 거부(K5), 핵심 속성 정규형(K6), required는 코드가(1R1), YAML 1.1 예약어 금지(1R3), 형식 전제·CRLF 결정성(1R4·1R5), W5(1R6), `class_assignment`(1R7), 등록 직렬화 위험(S1)을 반영했다
- **2차(v2 승인 전)**: opms-db와 슈퍼바이저 F1~F5·2R1~2R13. propose는 review_task를 쓰지 않고(F1), 시작 정리를 두고(F2), `target_not_new`와 '승인된 제안만'(F3), 잠금 위치(F4), 생성 함수 주입(F5)을 반영했다. 재요청 갱신(2R1), apply 잠금·해시 재확인·원복(2R2), 상태 Literal 한 곳(2R3), 멱등 키의 현재 버전(2R5), 버튼의 뜻(2R6), 고정 오류 문장·텍스트 표시·CLI 이스케이프(2R7), 인용·출력 상한(2R8), import 경계(2R9), mark-synced 위치(2R10), 커밋 먼저 회귀(2R11), `DATABASE_URL` 안내(2R12)도 반영했다
- **구현 중**: 단위 머지 전 교차 검토에서 나온 결함은 수정 단위로 고쳤다. U2b는 개념 `BROADER` 순환을 컴파일 오류로 하고, 개념 코드 첫 글자를 영문자로, 스냅샷 정렬을 없앴다. U3c는 제안 문자열 보안(URL 경계, 코드 필드 형식, 크기 상한, 이스케이프)을, U4b는 웹 테스트 대역의 배열 스키마 검사 결함을 고쳤다. U5에는 opms-db의 U4 검토(F1 `class_suggestion` 대상 조건, `decided_by` 규칙)와 R1~R7을 넣었다. 정리 단위 U7은 U5 교차 검토 둘(opms-db 보안·동시성, opms-25 YAML·CSV 쓰기)을 반영했다. revert는 대상 파일이 모두 커밋 전일 때만, 원복은 이번에 쓴 바이트 그대로인 파일만, 저장소가 revert의 승인 기록을 직접 비움, 코드가 겹치는 approved는 자동 표시하지 않고 검사 9의 충돌로, 기록 직전 Neo4j 버전 재조회, 승인자 형식, 형식 전제 '파일은 줄바꿈으로 끝난다', `--edited` 겹침·앞뒤 공백 거부, 3(b)의 변경 범위 조건이다(설계서 '구현 중 달라진 점'의 U7)

### 계약 버전 2 → 3과 저장 payload

- 새 응답 모델(`OntologyProposalView`와 하위 모델, `ClassSuggestion`, `ClassAssignment`, `ProposalRequestIn`, `ProposalStatus`·`ProposalState`·`ProposalErrorCode`)과 `DraftView`의 필수 필드 넷(`ontology_proposal`·`class_suggestion`·`can_request_proposal`·`class_assignment`), `DocumentView.proposal_state`를 더했다. 이전 예시가 새 스키마를 통과하지 못하므로 `CONTRACT_VERSION`을 "3"으로 올렸다(PRD 9.1절). 같이 바뀐 것은 `ReviewPayload`·`DraftView`·`Health`의 `contract_version` 값과 PRD 9절 payload 예시의 버전 값이다. 다음 비호환 변경은 "4"다(`web/src/api/products.ts` 머리 주석도 4)
- **저장 payload 정책**(E24): 저장되는 `ReviewPayload`의 필드는 바꾸지 않았다. 그래서 v2로 저장된 payload는 '버전 값만 바꾼 결과가 현재 모델로 검증됨' 조건을 모두 만족하고, `registry migrate review-payloads --apply`가 변환 규칙 없이 올린다. `tests/fixtures/contracts_v2/`의 v2 사본으로 '버전만 3으로 바꿔 검증 통과, `plan_payloads`가 모두 upgrade'를 테스트한다. 새 정보는 읽을 때 계산하므로 sync 뒤에도 낡지 않는다
- **배포 순서**: 코드 배포 → `registry migrate review-payloads --apply` → 웹 사용. 그 사이에 열린 검토 화면은 A-04가 409 `PAYLOAD_OUTDATED`(명령 안내)를 낸다. `ops_commands.MIGRATE_ORDER`는 그대로다. 데모 백엔드는 임시 운영 DB라 옛 payload가 없다

### 운영 절차: 제안 → 반영 → 연결

관리자 CLI는 모두 서버와 **같은 `DATABASE_URL`**(절대 경로 권장)로 실행한다. 상대 경로면 다른 폴더에서 실행한 CLI가 빈 운영 DB를 새로 만들어 쓴다(E39). 명령은 실패 메시지에 쓰고 있는 운영 DB 경로를 보인다.
1. **요청(검토자, 웹)**: 저신뢰 매핑으로 멈춘 검토 화면에서 버튼을 누른다(A-17). 실행기가 제안을 만들고 화면은 A-18로 제안 카드(새 클래스·속성·제약·개념, 근거 인용, 검사 결과)를 본다. 실패(`failed`)면 다시 누를 수 있다
2. **확인(관리자)**: `uv run registry ontology proposal list` → `show <id>`. `invalid`나 쓸 수 없는 제안은 `reject <id>`(사유를 남긴다). 진행 중으로 멈춘 행은 `reset <id>`
3. **반영**: `uv run registry ontology proposal apply <id> [--edited PATH] [--decided-by 이름]`. 작업 트리의 `ontology/`가 커밋된 상태이고 Neo4j 현재 버전과 같아야 한다. 덧붙이기만 하고 minor 버전을 올리며 커밋하지 않는다. 출력된 커밋 메시지를 쓴다. 커밋 전에 취소하려면 `revert <id>`(= `apply <id> --revert`). 이 제안의 대상 파일이 모두 커밋 전이고 그 밖에 커밋하지 않은 변경이 없을 때만 된다. 이미 커밋했으면 `git revert`로 되돌린다. 반영은 작업 폴더 하나에서 한다(잠금 파일은 그 폴더 안의 동시 실행만 막는다)
4. **회귀(브랜치에 커밋한 뒤)**: `uv run pytest -q tests/gold` → `uv run registry eval prepare`(깨끗한 트리) → `uv run python eval/run_eval.py --split smoke`. 형제의 `sibling_markers`와 표기 순위가 바뀔 수 있으므로 커밋으로 재현되는 평가를 본다(E12)
5. **PR·머지**: 사람이 검수하고 머지한다(코딩 에이전트는 대신 적용·커밋하지 않는다)
6. **sync**: 머지된 트리에서 `uv run registry ontology sync`. 성공하면 같은 프로세스에서 mark-synced가 돌아 `approved` 제안이 `applied`, 같은 코드가 겹친 다른 제안이 `superseded`가 된다. `--allow-dirty`(dev)로 sync했으면 표시하지 않는다. 새 코드가 서로 겹치는 `approved`가 둘 이상이면(다른 작업 폴더에서 같은 버전 위에 각자 반영한 경우) 그 제안들은 표시하지 않고 `uv run registry reconcile`의 검사 9가 충돌로 보고한다. 어느 제안이 반영됐는지 git 기록으로 확인한다. 표시가 실패했으면 `uv run registry ontology proposal mark-synced` 또는 `uv run registry reconcile --apply`(검사 9)로 맞춘다
7. **연결(검토자, 웹)**: 그 검토 건의 화면에 `class_suggestion`이 보인다. '제안된 클래스로 진행'(A-13 set_class)을 누르면 현재 버전으로 다시 고정돼 추출이 이어진다

같은 종류의 문서 여러 건이 각자 제안을 만들 수 있다. 반영은 한 번에 하나이고(잠금 파일), 앞 제안이 반영되면 뒤 제안은 sync 전까지 apply 전제(해시가 Neo4j 현재와 같음)를 통과하지 못한다. sync 뒤에는 겹치는 코드가 `not_additive`로 막히고 mark-synced가 `superseded`로 닫는다. 뒤 제안이 승인 전(`draft`·`invalid`)이었으면 `decided_by`가 없어 `class_suggestion`을 만들지 않는다. 그 검토자는 클래스 목록(현재 버전)에서 새 클래스를 골라 A-13으로 진행한다. 승인했다가 `superseded`가 된 제안(승인에서 온 `superseded`)이면 `class_suggestion`이 이어진다.

### CLAUDE.md 개정 필요(사용자 반영 대기)

CR-003 승인본(E14)은 CLAUDE.md 개정을 문서 단위(U6)가 반영한다고 적었다. 코딩 에이전트는 CLAUDE.md를 고치지 않으므로, 개정 문장을 여기에 옮겨 두고 **사용자가 직접 반영한다**(E14 정정). 근거는 다음과 같다. 사용자가 슈퍼바이저에게 온톨로지 Agent 구현을 직접 지시하고 결정을 위임했다(2026-11-01). 슈퍼바이저가 기획 4.2절의 개정 문장을 결정 P4로 확정했다(설계서 v2 승인). 아래 ①~⑤는 기획 4.2절 문장 그대로다.

| # | 위치 | 개정 전(현행 CLAUDE.md) | 개정 후 |
| --- | --- | --- | --- |
| ① | '반드시 지킬 원칙' 3 | "LLM은 map_class와 extract에서만 부른다." | "파이프라인 그래프에서 LLM은 map_class와 extract에서만 부른다. 그래프 밖에서는 온톨로지 제안 서비스(CR-003)만 부르고, 그 출력은 사람이 승인하기 전에는 어디에도 반영하지 않는 제안 데이터다." |
| ② | '반드시 지킬 원칙' 2 | "YAML·CSV는 compile/sync/검사 스크립트와 테스트 픽스처만 읽는다." | "YAML·CSV는 compile/sync/검사 스크립트, 온톨로지 제안 적용 명령(`registry ontology proposal apply`), 테스트 픽스처만 읽는다. 적용 명령만 YAML·CSV를 쓰며, LLM 출력을 그대로 쓰지 않고 검사를 통과한 제안을 결정적으로 옮긴다." |
| ③ | '멈추고 물어볼 것'(보완. 현행 항목 "settings.yaml 임계값·가중치 변경, ontology/ 내용 변경" 다음) | (없음) | "온톨로지 제안 기능으로 만든 변경도 코딩 에이전트가 대신 적용·커밋하지 않는다. 적용과 머지는 온톨로지 관리자가 한다." |
| ④ | '반드시 지킬 원칙' 16(추가. 현행 끝 문장 "…문서에서 읽은 협력사 품번은 사람 확인(confirm_doc_supplier_part_no) 없이 저장하지 않는다." 다음) | (없음) | "온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 사람 승인 전에는 온톨로지·프롬프트·화면 외 어디에도 쓰지 않는다." |
| ⑤ | '하지 말 것'(추가) | (없음) | "온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다." |

- **제안: '명령어' 절에 한 줄 추가**(설계서 3절 'CLAUDE.md'의 '명령어에 `registry ontology proposal …`를 더한다'). 문장은 사용자가 정한다. 예: "- 온톨로지 제안(관리자, 서버와 같은 DATABASE_URL로): uv run registry ontology proposal list | show <id> | apply <id> [--edited PATH] | revert <id> | reject <id> | reset <id> | mark-synced (apply는 커밋하지 않는다. 커밋 → gold·eval → PR·머지 → ontology sync)"
- PRD는 개정이 아니라 보완이다. 개발 순서 끝 '확장 기능: 스키마 자동 추출'과 D2의 방향(초안은 YAML 변경으로만, 사람이 검수)을 그대로 따른다

## CR-004 검토 흐름: 재확인·결정 이력·검토 사유·대기 목록 (11/01)

상세 설계와 근거는 [`docs/changes/CR-004-review-workflow.md`](changes/CR-004-review-workflow.md)(v2 승인, 결정 D1~D25)다. 원문 이슈는 사용자 이슈 목록 #3(신규 등록 뒤 같은 부품의 검토 대기 건 재확인)·#4(승인·반려 메모를 다시 볼 수 없다)·#5(대기 목록의 검토 사유)·#6(대기 목록을 한눈에)이다. 이 절은 결정 요약만 둔다.

구현은 2차 묶음 통합 브랜치 `batch2`에서 단위로 나눠 했다: C0(계약, 묶음 공통 `contract_version` "4") → U1(기록 쪽) ‖ U2(recheck 재개) ‖ U4(이력) ‖ W1(대기 화면) ‖ W2(검토 화면) → U3(읽기 쪽, U1 뒤) → U5(문서). 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'에 적었다. PRD에는 맨 앞 'CR-004 변경'과 #graph(간선·문단), #issues(`resume_actions` 함수, 코드표 '이름' 열), #routing(recheck 행), #contract(recheck 재개 예시, `allowed_actions`·`resume_actions` 두 문장, 계약 버전 "4" 기록), #web-api(A-19~A-21 행, '검토 흐름' 문단), #ops-db(새 표·열, '검토 대기 묶음과 재확인'), #runtime(운영 순서, '재확인 기록'과 전제 (a)~(d)), Step 7 4번 보충에 반영했다. 사용자는 미결 결정을 슈퍼바이저(opms-56)에게 위임했다. API 번호 A-19~A-21은 설계서 가번호가 그대로 확정 번호다(묶음의 다른 번호: CR-005 A-22·A-23, CR-006 A-24~A-28, CR-007 A-29~A-32).

**승인된 변경**(CLAUDE.md '멈추고 물어볼 것', v2에서 슈퍼바이저가 승인): State `ReviewDecision.action` Literal에 `recheck`(필드 목록은 그대로), resume 형식 `ReviewDecisionIn.action: ResumeAction`, 계약 새 모델·필드·입력 상한, `OpsRepo` 메서드 여섯(`new_part_watermark`·`recheck_hints`·`draft_edit_counts`·`list_review_queue`·`review_queue_counts`·`list_review_payload_issues`)과 기존 메서드 인자 둘(`record_payload`의 `queue_group`·`dedupe`, `record_registration`의 `new_part`)·`list_review_actions` 반환 키 `created_at`, 운영 DB 새 표 `new_part_event`와 `review_task` 열 넷, settings 새 절 `review_queue`(키 하나), `IssueCode.label`, 그래프 간선 `review → dedupe`. 이슈 코드·`ReviewPayload` 필드·`allowed_actions` 값·Neo4j 그래프 모델·`ProductRepo`·의존성·`ontology/`·gold 기대값·`NODE_WRITES`는 그대로다.

### 결정 요약

번호는 설계서 3절의 결정 번호다. 출처: **설계** = 설계서 v2. **구현** = 구현 중 슈퍼바이저가 정하거나 단위가 바꾼 것(사용자 위임, 설계서 '구현 중 달라진 점').

| # | 결정 | 출처 |
| --- | --- | --- |
| D1 | '재확인 필요'는 저장된 표지가 아니라 읽을 때 계산한다. 재료는 운영 DB `new_part_event`(신규 품번 등록 사건, id는 이 DB 안의 단조 증가 순번)와 `review_task`의 `dedupe_family`·`dedupe_blocking_key`·`dedupe_watermark`. 지울 표지가 없어 경합에서 어긋나지 않는다 | 설계 |
| D2 | 범위가 맞다 = 같은 `family_root`이고 (B의 블로킹 키가 null이거나 사건의 키와 같다). dedupe의 조회 규칙(`find_candidates`)을 그대로 옮겼다 | 설계 |
| D3 | 워터마크는 B의 dedupe 노드가 시작되는 순간 `service._drive`가 읽고(`max(id)`, 없으면 0), interrupt에서 멈추면 payload와 한 트랜잭션에서 쓴다. 범위는 payload를 기록할 때마다 지금 State로 다시 계산하고, 워터마크는 dedupe가 돈 실행에서만 올린다(retry 미탐 방지). **구현**: 추출 전(dedupe가 돌지 않는 상태)이면 범위를 null로 써 옛 범위를 지운다 | 설계 → 구현 |
| D4 | 사건은 신규 등록이 커밋됐을 때만 등록 순서 7과 한 트랜잭션에서 쓴다. 멱등 키는 `review_id` 고유 제약. reconcile `--apply`도 같은 함수. **구현**: 설계의 `INSERT … ON CONFLICT DO NOTHING` 대신 CR-008 규칙 4의 저장점 + `IntegrityError`(`insert_or_ignore`)로 쓴다(방언별 구문 없음. 결과는 같다: 이미 있으면 사건만 건너뛰고 등록 기록은 커밋) | 설계 → 구현 |
| D5 | 재확인은 사람이 누르는 재개 조치 `recheck`다. 시스템이 B를 스스로 재개하지 않는다 | 설계 |
| D6 | `recheck`는 dedupe → stage_review → review만 다시 돈다. `apply_decision`은 모든 재개에 공통인 ①만(다른 State 그대로, `repinned=False`), 라우터는 invalid_decision 검사 다음에 `recheck → dedupe`. 무효화 표에 새 사건 없음. auto 모드는 recheck를 내지 않는다 | 설계 |
| D7 | `allowed_actions`(payload)에는 `recheck`를 넣지 않는다. 재개 값 검증 기준은 `lifecycle.resume_actions_for(allowed)` = `allowed` + (추출 뒤면 `recheck`), 화면은 `DraftView.resume_actions`만 본다. `allowed_actions` = 승인 흐름의 주 조치(payload에 저장, gold가 고정), `resume_actions` = 재개로 받는 전체 조치(서버가 계산, 저장 안 함) | 설계 |
| D8 | A-19는 다른 재개와 같은 멱등·검사 규칙에 둘을 더한다: 추출 전이면 409 `INVALID_STATE`(`reason: not_extracted`, 화면과 같은 함수), 저장분이 있으면 409 `PENDING_EDITS`(재확인 문장). 저장분을 버리지 않는다. **구현**: `details`에 `status`도 싣는다(다른 `INVALID_STATE`와 같은 꼴) | 설계 → 구현 |
| D9 | 보일 새 품번은 사건 순으로 앞의 `review_queue.recheck_part_nos_max`(5)개와 `total`. 품번만(라벨 없음, Neo4j를 읽지 않는다) | 설계 |
| D10 | 검토 사유(`DocumentView.review_reasons`)는 읽을 때 payload에서 순수 함수로 계산한다. 저장분 수는 쪽 단위로 한 번에 센다. `in_review`가 아니거나 payload가 없으면 null | 설계 |
| D11 | 묶음 다섯은 서버가 정한 순서(class_pending → blocked → pending_edits → link_required → approvable), `approvable`(bool)은 뒤의 둘 | 설계 |
| D12 | 탭·묶음 필터와 개수는 서버 SQL로 한다. 묶음 ①②④⑤를 payload와 같은 트랜잭션에서 `review_task.queue_group`에 저장하고 ③은 읽을 때 `EXISTS draft_edit`로 덮는다. 기존 건은 `registry migrate review-queue --apply`. **`group_of`나 그것이 읽는 규칙(issues.py의 종류, lifecycle의 차단 판단)을 바꾸는 변경은 배포 때 `migrate review-queue --apply`가 필수다.** **구현**: `--apply`는 건마다 쓰기 트랜잭션 하나(조건부 쓰기, 결과는 같다. API의 busy_timeout을 막지 않게, 슈퍼바이저 후속) | 설계 → 구현 |
| D13 | 새 경로 A-21 `GET /review-queue`(쿼리 모델 `ReviewQueueQuery`, 모르는 매개변수 422, 기본 `oldest`·size 50·상한 200). A-11은 그대로 | 설계 |
| D14 | 대표 이슈는 payload `issues`를 코드별로 묶은 것(코드·등록부 이름·등급·종류·개수), 순서는 승인 차단 → feedback → 그 밖의 error → warning. 이름은 등록부 `IssueCode.label`(27개). 등록부에 없는 옛 코드는 이름 = 코드, 종류 = state. **구현**: `label`은 `IssueCode`의 세 번째 필드(기본값 `""`, 모든 코드가 비지 않은 값을 갖는다는 테스트) | 설계 → 구현 |
| D15 | 1순위 후보 미리보기는 payload `duplicates[0]`(Neo4j를 읽지 않는다) | 설계 |
| D16 | 결정 이력 A-20 `GET /reviews/{review_id}/history`. 상태와 무관, 원천은 `review_action`과 `review_payload`뿐 | 설계 |
| D17 | 결과는 기록에서 유도한다: 다음 payload(r+1)에 review 단계 `invalid_decision` → `not_applied`, reserve·register 단계 이슈 → `returned`, 그 밖 `applied`. 다음 payload가 없으면 registered·rejected·needs_review → `applied`, failed → `failed`, 그 밖 `pending`. `returned_issues`는 다음 payload의 feedback | 설계 |
| D18 | 이력 항목은 저장된 결정을 계약 타입으로 걸러 만든다. 계약 밖 `action`은 빼고 `omitted`로 센다. 메모는 `COMMENT_MAX_LEN`자로 자르고 `comment_truncated`. **구현**: 항목을 만들 수 없는 행(라운드가 정수가 아니어 검증이 실패하는 등)도 빼고 `omitted`로 센다(응답이 500이 되지 않게). 정렬은 (라운드, `created_at`) | 설계 → 구현 |
| D19 | 입력 상한은 웹 요청 모델에(`Reviewer` 1~200자·공백만 금지, `Comment` 0~1000자). 금지 문자는 CR-003 `escape_text(keep_printable=True)`의 '안전' 정의와 같고(`str.isprintable()` 거짓 + `HIDDEN_CHARS`), 정의는 새 모듈 `registry/text_safety.py`에 하나로 둔다. 정본은 Python 검증기, JSON Schema `pattern`은 부분집합. `ReviewDecisionIn`(그래프 계약)에는 두지 않는다. CLI `resume`도 같은 타입. **구현**(슈퍼바이저 후속, 25 v2 사소): `Comment`는 탭·줄바꿈에 더해 U+3000(전각 공백)·U+00A0도 허용한다(한국어 IME·붙여넣기). `Reviewer`는 그대로 엄격하다. Python 3.12 문자표에 없는 새 이모지(Cn)를 거부하는 것은 의도다. 금지 정의 둘의 차이: 제안 검사의 `proposals/check.rejected_char`(Cc·Cf·Zl·Zp + `HIDDEN_CHARS`)와 이 입력 검사의 `text_safety.unsafe_chars`(`isprintable` 기준이라 공백 밖 Zs·Cn·Co·Cs도 금지)는 다르고, 제안 검사의 동작을 바꾸지 않으려고 통합하지 않는다 | 설계 → 구현 |
| D20 | 상한 값 `REVIEWER_MAX_LEN = 200`·`COMMENT_MAX_LEN = 1000`은 contracts.py의 이름 있는 상수(settings가 아님, 계약 스키마가 환경마다 달라지지 않게) | 설계 |
| D21 | 화면은 사람·LLM 문자열을 텍스트 노드로만, 메모·이름은 `<bdi>`로. 로그·LangSmith 메타데이터에 메모를 새로 넣지 않는다 | 설계 |
| D22 | 범위 계산은 `similarity.dedupe_scope` 하나(dedupe 노드·`service._drive`·`register.new_part_scope`) | 설계 |
| D23 | 화면의 새 API 함수 셋과 타입, `fetchStub.draftOf`의 `resume_actions` 기본값은 C0가 더한다 | 설계 |
| D24 | 새 응답 필드에는 기본값을 준다(C0만 머지돼도 기존 뷰가 돈다) | 설계 |
| D25 | A-05 저장분의 문자열 값이 `normalize.max_value_length`(64)를 넘으면 422 `INVALID_REQUEST`(`details: {prop_keys, max_length}`, 값 원문 없음). 검사는 `requests.save_edits`, 계약에는 두지 않는다 | 설계 |

### 미탐 없음 논증의 전제(설계서 6.2절)

워터마크 이하 사건은 B의 dedupe 조회가 반드시 보고, 워터마크 뒤 사건은 봤어도 표시한다(오탐만, 미탐 없음). 이 논증은 넷을 전제로 한다(PRD 11절 '재확인 기록').
- (a) LangGraph `stream_mode="tasks"`의 시작 이벤트가 노드 함수보다 먼저 나온다. **LangGraph를 올릴 때 `tests/unit/test_recheck_watermark.py`의 ⑥(`test_6_event_added_inside_the_dedupe_node_is_shown`)·⑩(`test_10_watermark_and_on_node_come_before_the_dedupe_body`)이 회귀 항목이다**(아래 '남은 일'의 행). 두 테스트는 빼거나 skip하지 않는다
- (b) `new_part_event.id`는 줄지 않고 다시 쓰이지 않는다(SQLite `sqlite_autoincrement=True`, 추가만 하는 표)
- (c) PostgreSQL로 옮기면 id 시퀀스는 CACHE 1이다(CR-008의 PostgreSQL 계획에 넣는다)
- (d) A의 등록 순서 7이 실패하면 reconcile `--apply` 전까지 사건이 없어 그동안 표시되지 않는다(reconcile이 이미 보고한다). 안전망(등록 순간 stale 재판정)은 그대로다

### 남은 위험·후속(설계서 9절)

- 오탐: 블로킹 값이 없는 대기 건은 그 계열의 모든 신규 등록에 표시된다. 잦으면 블로킹 값을 채우는 것이 근본 해결이다
- **배포 직후(R4)**: 이미 대기 중인 건은 범위·워터마크가 없어 다음 재판정(dedupe가 도는 재개) 전까지 재확인 표시가 없다(이 CR 전과 같다). `migrate review-queue`는 묶음만 채운다
- 시드·들여오기로 생긴 품번(F1)과 협력사 품번 연결(F2)은 사건을 남기지 않아 표시되지 않는다
- 이력 비용(R5): 결정이 있는 라운드 + 1의 payload를 읽는다. 라운드가 아주 많아지면 issues만 따로 두는 열을 검토한다(F4)
- 사이드바 메뉴의 검토 대기 건수가 아직 A-11(`size=200`, 받은 쪽에서 `in_review`를 셈)이다. A-21 `counts.total`로 바꿀지는 후속이다(화면 일관성. 200건을 넘으면 메뉴 수가 작게 보인다)
- 그 밖의 후속: `review_task(status, queue_group)` 인덱스와 A-21 `recheck=true` 필터(F3), 목록의 행마다 payload 읽기 제거(F4), 검토자 인증 뒤 `reviewer`를 로그인 사용자로(F5), `registry review history` CLI(F6)

## CR-005 부품 탐색: 속성 검색·분류 필터 (11/01)

상세 설계와 근거는 [`docs/changes/CR-005-part-search.md`](changes/CR-005-part-search.md)(v2 승인, 결정 PS1~PS24·CF1~CF6, BUG-003)다. 원문 이슈는 #8 "비슷한 속성값을 가진 부품 검색"과 #14 "분류 필터가 많아질 때의 표시"다. '이름이 아니라 정규화된 속성으로 찾는다'를 검색에도 적용해, 추출과 같은 정규화 함수로 입력을 정규형으로 바꿔 비교하는 읽기 전용 API 둘과 화면을 더했고, 부품 목록의 분류 필터를 빠른 버튼과 트리 패널로 바꿨다.

구현은 2차 묶음 통합 브랜치 `batch2`에서 단위로 나눠 했다: U1(정규화 분리 + BUG-003)·C0(계약, 묶음 공통 `contract_version` "4") → U2(검색 코어) → U3(웹 API) → U5(웹 속성 검색), U4(웹 분류 필터)는 병렬 → U6(문서, 검색 본문 상한 행). 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'에 모았다. PRD에는 맨 앞 'CR-005 변경'과 #web-api(A-22·A-23 행, '부품 속성 검색' 문단), #nodes('정규화(04)의 값 규칙'), #neo4j('부품 속성 검색'), #storage(10.6절 `search_candidates`와 '부품 속성 검색의 정규화와 설정')를 반영했다. State 필드, 이슈 코드, interrupt payload·resume 형식, Neo4j 그래프 모델·인덱스, 운영 DB 스키마, 의존성, `ontology/`, gold 기대값, A-08은 바꾸지 않았다.

**API 번호 대응**(설계서 본문은 가번호 그대로 둔다. 묶음 전체 번호는 슈퍼바이저가 확정했다)

| 설계서 가번호 | 확정 번호 | 경로 |
| --- | --- | --- |
| A-19 | A-22 | `POST /parts/search` |
| A-20 | A-23 | `GET /classes/{class_code}/search-properties` |

### 결정 요약

번호는 설계서 3절의 결정 번호다. 출처: **설계** = 설계서 v2. **구현** = 구현 중 바꾼 것(설계서 '구현 중 달라진 점').

| # | 결정 | 출처 |
| --- | --- | --- |
| PS1·PS16 | 새 읽기 전용 API 둘: A-22 검색(JSON 본문 `PartSearchIn`), A-23 검색 칸 정의. A-08은 바꾸지 않는다. 판단은 `part_search.py`, 표시는 `views.py`, 라우트는 예외를 오류 본문으로 바꾸기만 한다. 운영 DB·체크포인터·실행기를 쓰지 않는다 | 설계 |
| PS2 | 분류는 필수(리프 또는 상위, 상위면 하위 전부). 스냅샷에 없으면 404 `CLASS_NOT_FOUND`(A-08은 지금처럼 빈 목록) | 설계 |
| PS3·PS18 | 검색 칸 = 범위 안 리프들의 유효 속성 합집합(일부 리프에만 있으면 `partial`). 라벨·자료형·기준 단위·`kinds`·핵심·블로킹·개념 선택지는 서버가 준다. **구현**: 선택지의 `expands_to`와 조건의 개념 펼침이 `CompiledOntology.selectable_under` 하나를 쓴다 | 설계 → 구현 |
| PS4 | 입력값은 추출과 같은 순수 함수로 정규화한다. 함수를 `nodes/normalize.py`에서 `normalizing.py`로 옮겨 노드와 검색이 함께 import한다 | 설계 |
| PS5 | decimal은 같음·범위(경계 포함, 허용오차 미적용, 단위가 없으면 기준 단위로 간주하고 메모), string·concept는 같음만 | 설계 |
| PS6·PS20 | 블로킹 속성 조건은 정규형 값 정확 일치(`blocking_key()`와 같은 규칙). 그 밖은 concept 코드 집합, string `casefold`, decimal `same_value`(부품 클래스 핵심 속성의 허용오차). 좁힌 결과 = 강제 전체 훑기 결과(메모리·Neo4j 불변식 테스트) | 설계 |
| PS7·PS8·PS9 | 점수 = Σ(가중치 × 일치) / Σ(가중치), 값 없음은 불일치. `all`(모두 일치)과 `similar`(블로킹 반드시 일치, 점수 ≥ `similar_min_score`). `score_candidates`(dedupe)는 쓰지 않는다 | 설계 |
| PS10·PS11 | 후보는 계열의 블로킹 속성 전부에 같음 조건이 있으면 블로킹 키로 좁히고, 아니면 `:Class(code)`에서 범위 전체를 읽는다. 새 인덱스는 없다. `max_scan`을 넘으면 조용히 자르지 않고 422 `SEARCH_TOO_BROAD`(`narrow_by`). **구현**: 계열마다 scope 하나, 키 수는 조합 전 곱으로 센다. Neo4j는 LIMIT을 채웠는데 새 품목이 모자라면 LIMIT을 두 배로 다시 읽는다 | 설계 → 구현 |
| PS12·PS13 | 정렬은 점수 → 등록 시각(`epochMillis`, 없으면 맨 뒤) → 품번. 현재 스냅샷 하나로 해석·계획·점수 | 설계 |
| PS14·PS19·PS24 | 의미 오류는 모아서 한 번에 422 `INVALID_CRITERIA`(조건 하나의 검사 순서 ①~⑧, 길이는 정규화 전·자르지 않음), concept는 스냅샷 코드 정확 일치를 먼저 본다. **구현**: 길이는 `clean_text` 뒤로 세고, 코드는 대소문자까지 같을 때만 코드다 | 설계 → 구현 |
| PS15 | 해석 메모는 서버 문장(`criteria[].notes`, `part_search.py` 상수·틀) | 설계 |
| PS17 | 화면: 속성 조건이 있으면 A-22, 없으면 A-08. 속성 검색 중 검색어 칸을 끄고, 분류를 바꾸면 조건을 지운다. **구현**: '찾기'가 주소의 `q`도 지우고, '속성으로 찾기' 패널을 펼쳤을 때만 A-23을 부른다 | 설계 → 구현 |
| PS21 | 큰 수(BUG-003, 아래). **구현**: 수로 판정(`is_too_large`), 모듈 반올림 문맥 `ROUND_CONTEXT`, 정밀도 검사는 `NormalizeSettings`(`fits_round_context`) | 설계 → 구현 |
| PS22 | 요청 스키마 경계(조건 64, 문자열 1~256자, `size` ≤ 1000)와 settings 값 ≤ 경계 검사. **구현(U6)**: 본문 바이트 상한은 CR-006 미들웨어 경로 표의 검색 행 393,216바이트(경계를 채운 본문을 문자당 6바이트로 센 301,056 + 여유) | 설계 → 구현 |
| PS23 | 조건은 `kind` 판별 유니온(`EqualsCriterionIn \| RangeCriterionIn`), 범위 한쪽 이상은 스키마 `minProperties`와 validator | 설계 |
| CF1~CF4 | 분류 필터 = '전체' + 부품 수 순 리프 6개(`QUICK_CLASS_COUNT`, 화면 밀도 값이라 웹 상수) + 활성 칩 + '분류 더보기' 트리 패널(disclosure, 상위 분류 선택, 거르기, 새 라이브러리 없음). 긴 라벨은 `truncate` + `title` | 설계 |
| CF5·CF6 | 사이드바도 같은 빠른 목록과 '모든 분류…'(부품 화면의 트리 패널을 연다). **구현**: 트리 함수·`leafClasses`·`QUICK_CLASS_COUNT`를 `web/src/lib/classTree.ts` 한 곳에 모았다 | 설계 → 구현 |

### BUG-003 큰 숫자 정규화의 `decimal.InvalidOperation`

- **증상**: decimal 값의 정수부가 아주 크면(기본 `decimal_places=2`에서 27자리 이상, 단위 변환으로 커진 값 포함) normalize의 `round_value`에서 `decimal.InvalidOperation`이 나 검토 건이 실패했고, 다시 실행해도 같은 곳에서 실패했다. 검색 입력에서는 같은 함수로 500이 될 뻔했다(설계 검토에서 재현)
- **원인**: 기본 문맥(정밀도 28)의 `quantize`는 결과 자릿수가 정밀도를 넘으면 실패한다. 문서 값은 신뢰할 수 없는 입력이고 `max_value_length`(64)는 이 길이를 막지 못한다
- **수정**(CR-005 U1): 읽은 숫자나 단위를 바꾼 값의 정수부가 `sys.float_info.dig`(15)자리를 넘거나 유한하지 않으면 숫자로 읽지 않고 원문 그대로 둔다. validate가 기존 `format`("숫자가 아닙니다")으로 알린다. 새 이슈 코드·등록부 변경 없음. 반올림은 모듈 문맥 `ROUND_CONTEXT`(정밀도 31)로 하고 config가 `decimal_places`를 검사한다. 검색에서는 `not_a_number`다
- **영향**: 정수부 16자리 이상인 값만 바뀐다(16~26자리는 지금까지 정밀도를 잃은 float로 통과했고 이제 `format` 오류). 부품 치수로 이런 값은 없고 `data/seed`·`data/gold`에도 없다. gold는 그대로 통과한다. 이미 등록된 품목은 다시 정규화하지 않으므로 바뀌지 않는다

### 남은 위험·후속(설계서 9절)

| 항목 | 내용 | 언제 |
| --- | --- | --- |
| 대규모 검색 | 좁혀지지 않는 검색은 범위 품목을 다 읽고, 한 분류의 품목이 `max_scan`을 넘으면 블로킹 값을 넣어야 검색된다(422 문장이 알린다). 값 노드(`:PartValue {prop, num, text}` + 고정 복합 인덱스, 그래프 모델 변경) 또는 ERP 쪽 검색 색인 | 규모가 커질 때 |
| 쪽마다 다시 읽기 | 쪽을 넘길 때마다 후보를 최대 `max_scan`행 다시 읽고 점수를 다시 매긴다. 결과 캐시(스냅샷 버전·조건·마스터 변경 시각을 키로)·커서 | 후속 |
| 쪽 경계 밀림 | 쪽 넘김 사이의 등록으로 경계가 밀린다(A-08과 같다) | 그대로 둔다 |
| `blocking_key` 정합 | 좁힌 결과 = 전체 훑기 결과는 `:Part.blocking_key`가 값에서 만든 키와 같다는 전제 위에 있다. 사람이 Neo4j를 직접 고치면 어긋날 수 있다. reconcile 검사 추가 | 후속 |
| 가중치·임계값 | `part_search.non_key_weight`·`similar_min_score`는 처음 정한 값이다 | 사용 표본 뒤 |
| 요청 수 제한 | 인증·속도 제한이 없는 뼈대의 공통 위험. 본문 바이트는 CR-006 미들웨어와 검색 행(U6)으로 막았다 | 인증·SSO 뒤 |
| 검색 의미 확장 | 숫자 거리 점수, '값 없음' 조건, 하위 → 상위 개념 확장, `q`와 속성 조건 함께 쓰기 | 후속 |
| 다른 곳에서 쓰기 | 검토 화면의 '비슷한 기존 부품'을 A-22로, ERP·MES 대체품 찾기 API(A-22는 코드·정규형 값으로 동작하므로 그대로 쓸 수 있다) | 후속 |
| 조건 저장·내보내기 | 검색 조건 저장·공유, CSV 내보내기, CLI `registry parts search` | 후속 |

설계서 9절 후속의 첫 줄 'JSON 본문 크기 미들웨어'는 끝났다(CR-006 U1의 `api/body_limit.py`, 검색 행은 CR-005 U6).

## CR-006 업로드 원본 보관·근거 원본 열람·압축·폴더 업로드 (11/01)

상세 설계와 근거는 [`docs/changes/CR-006-source-storage.md`](changes/CR-006-source-storage.md)(v2 승인, 결정 H1~H51)다. 원문 이슈는 #10 "업로드 원본 보관·근거 원본 열람"과 #11 "압축(zip)·폴더 업로드"다. 업로드 원본을 보관소 Protocol(`SourceFileStore`, 지금은 로컬 볼륨 구현 하나) 뒤에 기한 없이 두고, 원본 내려받기·텍스트 원문 줄 보기·묶음 업로드와 입구 보호(본문 크기 미들웨어, EOCD 선검사)를 더했다. 파이프라인(parse 이후)과 텍스트 파서, 저장되는 `ReviewPayload`는 바꾸지 않았다. 이 절은 결정 요약만 둔다.

구현은 2차 묶음 통합 브랜치 `batch2`에서 단위로 나눠 했다: C0(계약, 묶음 공통 `contract_version` "4") → U1(보관소·업로드 기반·입구 보호) → U2(열람·정합·이전, U1 diff 검토 반영) ‖ U3(묶음 업로드) ‖ U4(웹) → U5(문서). 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'에 모았다. PRD에는 맨 앞 'CR-006 변경'과 #web-api(A-01 행, A-24~A-28 행, `DocumentView` 필드, '원본 보관·근거 원본 열람·묶음 업로드' 문단과 본문 상한 경로 표), #ops-db(표 `source_doc`·`upload_batch`, CLI `run` 문장, '원본 보관'과 settings), #runtime('원본 보관소 주입', '원본 보관 정합'(검사 10), '원본 보관 이전', '운영 순서'), 개발 순서 끝 '확장 기능: 원본 보관소 S3·MinIO'에 반영했다. 사용자는 미결 결정을 슈퍼바이저(opms-56)에게 위임했다.

**번호 대응**(설계서 본문은 가번호 그대로 둔다. 묶음 전체 번호는 슈퍼바이저가 확정했다)

| 설계서 가번호 | 확정 번호 | 경로 |
| --- | --- | --- |
| A-23 | A-24 | `GET /documents/{doc_id}/source`(원본 내려받기) |
| A-24 | A-25 | `GET /documents/{doc_id}/source/text`(텍스트 원문과 블록 줄 범위) |
| A-25 | A-26 | `POST /upload-batches`(묶음 업로드) |
| A-26 | A-27 | `GET /upload-batches/{batch_id}`(묶음 조회) |
| A-27 | A-28 | `GET /upload-batches/{batch_id}/source`(압축 원본 내려받기) |
| reconcile 검사 10 | 검사 10(그대로) | 원본 보관(CR-008 표시 번호 중복은 11) |

### 결정 요약

번호는 설계서 3절의 결정 번호다. 출처: **설계** = 설계서 v2. **구현** = 구현 중 바꾼 것(설계서 '구현 중 달라진 점'). **감독** = 슈퍼바이저 결정(설계 확정 9.1절과 구현 중 후속 결정).

| # | 결정 | 출처 |
| --- | --- | --- |
| H1 | Protocol `SourceFileStore`: `put(key, data)`·`open(key)`(스트림)·`stat(key)`·`local_path(key)`·`keys()`. **delete 없음**. 로컬 `keys()`는 루트와 `archives/` 한 단계만(재귀 없음). **구현**: 남은 임시 파일 목록 `leftovers()`는 로컬 구현만의 선택 기능(`LeftoverListing`)이라 Protocol은 그대로다 | 설계 → 구현 |
| H2 | 키는 서버가 만든 상대 키뿐(`{doc_id}.{md\|txt\|xlsx}`, `archives/{batch_id}.zip`, `KEY_PATTERN`). 사용자 입력은 키에 들어가지 않고, 로컬 구현이 루트 아래인지 한 번 더 본다 | 설계 |
| H3 | 보관 위치는 환경 필드 `SOURCE_STORE_DIR`(기본 `data/uploads`). `resolve()` 뒤 프로젝트 루트·그 상위·`ontology/`·운영 DB 폴더·체크포인트 폴더와 같거나 포함하면 시작 거부. **감독**: 검증은 API·CLI 시작 지점(`build_backend`, `build_context(check_sources=True)`, `migrate sources`)에서만 한다. Studio 기본 context(노드 경로)는 보관소를 쓰지 않으므로 검증 실패로 노드가 죽지 않게 했다(함수 이름 `check_source_store_dir`) | 설계 → 감독 |
| H4 | 주입은 `RegistryContext.sources`. 노드는 읽지 않는다(`nodes/**` AST 정적 테스트) | 설계(감독 확정) |
| H5 | 생성자는 파일 시스템을 건드리지 않고 첫 `put`에서 폴더를 만든다 | 설계 |
| H6 | 원자적이고 덮어쓰지 않는 쓰기: 임시 파일 → fsync → `os.link(임시, 최종)` → 임시 삭제. `FileExistsError`면 해시 비교(같으면 멱등, 다르면 `SourceKeyConflict`). **감독(대체 경로 규칙)**: 하드 링크 미지원 오류(Windows winerror 1·50, POSIX `EPERM`·`ENOTSUP`·`EOPNOTSUPP`·`EXDEV`)에서만 최종 키를 `O_CREAT\|O_EXCL`로 직접 만들고, 쓰기에 실패하면 그 파일을 지운다. `PermissionError`(백신)·`ENOSPC`는 그대로 실패(반쪽 파일이 키 이름으로 남지 않게). 지원 여부는 보관소마다 한 번 확인해 기억하고 시작은 거부하지 않는다. **구현(U1 검토 R1)**: 임시 파일 삭제 실패(WinError 32)는 put을 실패시키지 않고 로그만, 남은 임시 파일은 reconcile 10c가 따로 보고한다 | 설계 → 감독·구현 |
| H6' | **Windows `\\?\` 결함**: `Path.resolve()`(비엄격)가 확인 중 다른 스레드가 폴더를 만들면 확장 경로 접두어를 떼지 못해 동시 첫 업로드가 500(`InvalidSourceKey`)이었다. **CR-008 U5**가 부하 확인에서 찾아 `put`이 키 폴더를 먼저 만든 뒤 경로를 확인하게 고쳤고(`test_source_store_race.py`), CR-006 U2가 키 경로 비교를 접두어·대소문자에 강하게 해 보관 폴더가 없을 때 읽기가 첫 쓰기와 겹쳐도 '없음'이 되게 했다 | 구현(CR-008 U5·CR-006 U2) |
| H7 | 해시는 `put`이 받은 바이트로 계산해 그대로 기록. 내려받기는 스트리밍으로 다시 계산해 다르면 409 `SOURCE_MISMATCH` | 설계 |
| H8 | **보존: 기한 없이 보관**. 반려·실패 문서도 지우지 않는다. 디스크 감시·백업은 운영자 몫이고 운영 DB와 보관 폴더를 함께 백업한다 | 설계 |
| H9 | 모든 업로드 경로(A-01, A-26, CLI `run`)가 보관한다. CLI `run`은 업로드 정책을 거쳐 `register_upload(status=uploaded)` → `start_document`. `start_run`은 gold·평가·테스트 전용(보관하지 않음) | 설계(감독 승인) |
| H10 | 업로드 검사를 `uploads/policy.py`로 옮겨 API·CLI·묶음이 같은 함수를 쓴다. **구현**: 확장자·이름 길이를 내용을 읽기 전에 보는 `check_name`을 따로 두고, 표시 이름은 범주 C 문자(Cf 포함)를 지운다(U1 검토 사소) | 설계 → 구현 |
| H11 | 파일 이름 상한 `upload.max_name_chars`(255): A-01·CLI는 거부(422 `FILENAME_TOO_LONG`), 묶음 항목은 `name_too_long`. 이전의 긴 이름은 내려받을 때 자른다. **구현**: 묶음의 압축 파일 이름도 같은 422로 막는다 | 설계(감독 승인) → 구현 |
| H12 | `source_doc.path`는 대체값, 보관 원본은 `storage_key`. `start_document`는 키가 있으면 `local_path(key)`를 그래프 입력으로 쓴다. 시작한 건의 retry는 체크포인트의 `source_path` | 설계 |
| H13 | 데모 백엔드는 임시 폴더의 `LocalSourceStore`(닫으면 지움, 검증 대상 아님) | 설계 |
| H14·H15·H16 | 내려받기(A-24)는 항상 attachment, Content-Type은 키 확장자의 허용 목록(charset 없음), nosniff·CSP sandbox·no-store·ETag·Content-Length. Content-Disposition은 직접 만든다(NFC, 범주 C 제거, 구분자 `_`, 자르기, ASCII 대체 + RFC 5987 `filename*`) | 설계 |
| H17·H18·H19 | 텍스트 원문(A-25)은 md·txt만, 파서와 같은 디코딩. 줄 범위는 읽을 때 계산하고 **파서는 바꾸지 않는다**: 별도 함수 `split_spans`의 투영이 `split_blocks`와 같고 payload 블록의 kind·text가 같을 때만 준다. payload 버전은 보지 않는다. **구현**: 줄 목록 함수 `normalized_lines`를 더했고, 상한(`max_bytes`)을 넘으면 415 `reason: "too_large"`(기록 크기가 상한 안인데 파일이 크면 409) | 설계 → 구현 |
| H20 | 원본 종류는 서버 값 `source_kind`(text·spreadsheet·null), 운영 DB 키만 보고 정한다(파일 시스템을 보지 않는다) | 설계 |
| H21·H22·H23 | 묶음 업로드는 새 경로 하나(A-26, `archive` 또는 `files`+`paths`). 묶음 키 `batch_id`(ULID, 표시 번호 없음). 협력사는 묶음에 하나, 협력사 품번 입력 없음(원칙 16 그대로) | 설계 |
| H24 | 2단계: 검사·읽기는 메모리에서 끝내고 문제가 없을 때만 보관·기록. 1단계 실패는 아무것도 쓰지 않는다 | 설계 |
| H25 | 상한: 압축 20MB, ZIP 항목 500(묶음·xlsx 공통), 등록 50, 해제 합 50MB, 경로 1024자, 동시 묶음 2. 항목마다 `min(max_bytes, 남은 합계) + 1`바이트까지만 읽는다 | 설계 |
| H26 | **압축률 상한은 두지 않는다**(절대 상한이 자원을 묶고, 반복 많은 md 표는 100배 넘게 압축된다) | 감독 |
| H27 | 압축 안의 압축은 풀지 않는다(`nested_archive`). xlsx는 압축이 아니라 문서(묶음 모듈은 열지 않는다) | 설계 |
| H28·H29·H30·H31 | 경로 정규화(역슬래시, 위험 문자·비슷한 구분자, 절대·UNC·`:`·`..` 거부, NFC, 길이), 이름 인코딩(0x800 → UTF-8, 아니면 cp437로 되살려 UTF-8 → cp949), 건너뜀 이유 열둘(심볼릭 링크는 `create_system == 3`일 때만), 중복 경로는 모두 건너뜀. **구현**: 위험 문자에 Cs·Zl·Zp와 보이지 않는 문자(`text_safety.HIDDEN_CHARS`)를 더했다 | 설계 → 구현 |
| H32·H33·H34 | 실패 정책(요청·목록·읽기 단계는 묶음 전체 4xx, 2단계 도중 오류는 등록분이 남고 묶음은 `registering`), 경로 순 등록과 묶음 이름, 처리 시작은 자동으로 하지 않는다(화면이 A-02, 문서 현황에 '처리 시작') | 설계 |
| H35·H36·H37 | 폴더는 `paths[i]` 마지막 조각 = 표시 이름(422), 동시 묶음 게이트(429 `UPLOAD_BUSY`), 압축 원본도 `archives/`에 보관 | 설계 |
| H38 | reconcile 검사 10(10a·10b·10b'·10c·10d·10e) 모두 보고만, `--apply`도 고치지 않는다. **감독**: 10d(보관하지 않은 문서)도 어긋남 수에 넣는다. **구현**: 10c에 남은 임시 파일 보고를 더했고 그것도 어긋남 수에 든다 | 설계 → 감독·구현 |
| H39 | `registry migrate sources [--apply]`(기본 dry run, 멱등, `path`는 그대로). **구현**: 보관소의 그 키를 먼저 보고(있으면 해시가 같을 때 키만), 없으면 `path`를 찾는다. `--apply`는 행마다 커밋(CR-008 규칙), 다른 실행이 먼저 채운 행은 `skipped`. 시작할 때 보관 위치를 검증한다 | 설계 → 구현 |
| H40 | 운영 순서에 `migrate sources --apply`를 `review-queue` 다음, `reconcile` 앞에 넣는다(`ops_commands.MIGRATE_ORDER`) | 설계 |
| H41·H49 | 운영 DB: 새 표 `upload_batch`, `source_doc` 열 셋, 인덱스(`uq_source_doc_storage_key` 고유, `ix_source_doc_batch_id`, `uq_upload_batch_storage_key` 고유). 기존 파일은 `_ADD_COLUMNS`와 `_ADD_INDEXES`(IF NOT EXISTS). 외래 키 없음. **감독(CR-008 규칙)**: 쓰기는 `write_session`, 조회는 `read_session` | 설계 → 감독 |
| H42 | #13(CR-007)과의 연결: 키 체계를 접두사로 넓힐 자리만 적고 이번에는 넓히지 않는다 | 설계 |
| H43 | 번호: 가번호 A-23~A-27·검사 10 → **확정 A-24~A-28·검사 10**(위 대응표) | 감독 |
| H44 | 본문 크기 미들웨어(표준 라이브러리 ASGI, 경로별 표 `api.body_limit`). **감독(구현 규칙)**: FastAPI 폼 파싱이 `receive` 예외를 400으로 바꾸므로 '넘침' 표지 + `send`를 감싸 응답 시작을 413으로 바꿔치고 나머지를 버린다. 테스트는 실제 A-01·A-26 라우트로 한다. **구현**: `Content-Length`는 ASCII 숫자만 인정, 413은 CORS보다 바깥이라 CORS 헤더가 없다(기록만, 지금은 같은 출처라 문제 없음) | 설계 → 감독·구현 |
| H45 | 내려받기는 스트리밍 해시·전송과 동시 게이트(429 `DOWNLOAD_BUSY`). **감독**: 생성기 시작 전 연결이 끊기면 생성기 finally가 돌지 않으므로 응답 객체의 `__call__`을 try/finally로 감싸 놓고, 409 등 앞쪽 종료 경로에서도 놓는다. **구현(U2)**: A-24와 A-28의 게이트·해시·전송을 공용 함수 `stream_stored` 하나로 모았다 | 설계 → 감독·구현 |
| H46 | EOCD 선검사(`parsing/zipdir.py`, 묶음과 xlsx 공통). **감독(EOCD 규칙)**: zipfile은 EOCD 항목 수가 아니라 `cd_size` 바이트만큼 돌므로 `cd_size`에 바이트 상한(항목 수 상한 × (46 + 경로 최대 바이트 + 여유))을 두고 연 뒤 `len(infolist())`를 다시 본다. EOCD 위치는 zipfile과 같은 규칙(끝 22바이트 → `rfind` 마지막 서명, zip64 위치 표시는 EOCD−20, 중앙 디렉터리 시작 = EOCD 위치 − `cd_size`). **구현(U1 검토 R2)**: 연 뒤 `ZipFile.start_dir`이 선검사 위치와 다르면 거부하고, 픽스처마다 `zipfile._EndRecData`와 같은지 동등성 테스트를 둔다 | 설계 → 감독·구현 |
| H47 | `zipfile` 예외는 `ARCHIVE_ERRORS`로 넓게 잡고(`except Exception` 없음) 시드 고정 퍼징 200회. **구현(U1 검토 R3)**: xlsx의 `ZipFile` 열기 예외도 `ParseError`(NOT_ZIP)로 바꾼다 | 설계 → 구현 |
| H48 | Studio 분리: 커밋되는 `.env.studio`에 `SOURCE_STORE_DIR=data/studio/uploads`. **감독(문안)**: Studio 그래프 실행에서는 쓰이지 않고 `.env.studio` 값을 환경에 올려 CLI `run`을 돌릴 때만 의미가 있다고 정확히 적는다(README, 설계서 10절 4) | 설계 → 감독 |
| H50 | CLAUDE.md는 고치지 않는다. 개정 문안은 설계서 10절(아래) | 설계 |
| H51 | 본문 상한 경로 표는 공용 설정이다. CR-005가 검색 행(`POST /api/v1/parts/search` 393,216바이트)을 더했다. 표의 모양을 바꾸려면 슈퍼바이저와 정한다 | 설계 |

### 운영 순서와 이전

`registry migrate reservations --apply` → `registry migrate parts --apply` → `registry migrate review-payloads --apply` → `registry migrate review-queue --apply` → **`registry migrate sources --apply`** → `registry reconcile --apply`. 각 명령은 `--apply` 없이 먼저 돌려 본다. 기존 `data/uploads`의 업로드 파일은 이미 `{doc_id}.{확장자}` 꼴이라 옮기지 않고 키만 채운다. 남는 10d는 원본 파일을 잃은 CLI 문서뿐이고 목록으로 보고한다. 보관 위치를 옮기는 절차와 백업은 PRD 10.7절 '원본 보관'.

### CLAUDE.md 개정 필요(사용자 반영 대기)

에이전트는 CLAUDE.md를 고치지 않는다(H50). 문안은 설계서 10절에 있다: ① '명령어'에 `migrate sources` 줄과 `reconcile [--apply] [--verify-sources]` ② '단건 실행' 줄 설명(보관소 복사, 웹 업로드와 같은 상한) ③ 원칙 16 보충(압축·폴더 항목 이름과 경로는 데이터, 풀기 전 상한, 본문 크기 상한) ④ '그래프 확인' 줄의 Studio 보관 폴더(CLI `run`에만 쓰인다는 뜻으로).

### 남은 위험·후속(설계서 9절)

| 항목 | 내용 | 언제 |
| --- | --- | --- |
| S3·MinIO | `S3SourceStore`(의존성 승인 필요), 같은 키, `local_path` 캐시, 조건부 쓰기. 조립은 `context.py` 한 곳(PRD '확장 기능: 원본 보관소 S3·MinIO') | 규모·운영 환경이 정해질 때 |
| 보존·삭제 | 보존 기한·법적 보존·`delete`·reconcile 연동 | 법무·품질 요구가 정해질 때(별도 CR) |
| 내려받기 권한 | 인증이 없어 누구나 내려받는다(A-04 블록 노출과 같은 범위). A-24·A-25·A-27·A-28을 함께 묶는다 | 인증·SSO 뒤 |
| 줄 범위 어긋남 | `split_spans`와 `split_blocks`가 어긋나면 A-25 줄 범위가 비지만 파이프라인·gold에는 영향이 없다. 고칠 것은 `split_spans` | 투영 비교 테스트가 잡는다 |
| 큰 xlsx | 항목 500개를 넘는 정상 엑셀(이미지·차트가 아주 많은 파일)은 failed(ParseError)가 된다. 나오면 `max_zip_entries` 조정 | 사례가 나올 때 |
| 묶음 직후 처리 | 묶음 50건 뒤 A-02 연속 호출은 대기열 20에서 429. 의도한 동작이고 '처리 시작'으로 잇는다 | 그대로 둔다 |
| 체크포인트의 옛 경로 | 보관 위치를 옮기면 시작한 건의 체크포인트가 옛 절대 경로를 든다(PRD 절차) | 절차로 운영 |
| 그 밖 | Info-ZIP 유니코드 경로 확장 필드(0x7075), 폴더 끌어다 놓기, 업로드 멱등 키(클라이언트 ULID), 바이러스 검사 훅, 리버스 프록시 본문 상한(미들웨어와 같은 값), #13 스냅샷 내보내기 키, ERP 첨부·MES 2차 문서, `PartExport`의 연결 문서(계약 변경) | 후속 |

## CR-007 온톨로지 스키마 버전 열람 (11/01)

상세 설계와 근거는 [`docs/changes/CR-007-ontology-versions.md`](changes/CR-007-ontology-versions.md)(v2 승인, 결정 V1~V27)다. 원문 이슈는 #13 "전체 스키마를 버전별로 보관하고 비교·열람할 수 있어야 한다"이다. 보관은 sync가 이미 하고 있었고(`:OntologyVersion.snapshot`), 이 CR은 웹에서 **열람·비교**하는 읽기 전용 길을 더했다. 이 절은 결정 요약만 둔다.

구현은 2차 묶음 통합 브랜치 `batch2`에서 단위로 나눠 했다: U1(도메인·저장소) ‖ C0(계약, 묶음 공통 `contract_version` "4") → U2(웹 API·조립) ‖ U3(웹 화면) → U4(문서). 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'에 적었다. PRD에는 맨 앞 'CR-007 변경'과 #web-api(A-29~A-32 행, '온톨로지 버전 열람' 문단), #neo4j('버전 열람'), #storage(10.5절 `OntologyCatalog`와 settings `ontology_versions`)에 반영했다. 사용자는 미결 결정을 슈퍼바이저(opms-56)에게 위임했다.

**API 번호 대응**(설계서 본문은 가번호 그대로 둔다. 묶음 전체 번호는 슈퍼바이저가 확정했다)

| 설계서 가번호 | 확정 번호 | 경로 |
| --- | --- | --- |
| A-19 | A-29 | `GET /ontology/versions` |
| A-20 | A-30 | `GET /ontology/versions/{version}` |
| A-21 | A-31 | `GET /ontology/versions/{version}/schema` |
| A-22 | A-32 | `GET /ontology/versions/{base}/diff/{target}` |

### 결정 요약

번호는 설계서 3절의 결정 번호다. 출처: **설계** = 설계서 v2. **구현** = 구현 중 슈퍼바이저가 바꾼 것(사용자 위임, 설계서 '구현 중 달라진 점').

| # | 결정 | 출처 |
| --- | --- | --- |
| V1 | 스냅샷의 원본 저장소는 Neo4j `:OntologyVersion.snapshot` 그대로다. 외부 저장·내보내기는 후속(CR-006 파일 저장 위에 `registry ontology export`) | 설계 |
| V2 | 새 읽기 전용 Protocol `OntologyCatalog`(`page`·`get`·`snapshot`)와 비교 서비스 `VersionComparer`를 묶은 `OntologyVersionDeps`. 웹 API만 주입받는다. `OntologySource`·`RegistryContext`·기존 Protocol 시그니처는 그대로 | 설계 |
| V3·V4 | 목록·메타데이터는 `snapshot`을 참조하지 않는 고정 쿼리이고, 목록은 한 문장(정렬 → `collect` → `size(rows)`, 조각)이라 개수와 행이 같은 시점이다. semver 내림차순, 동률은 버전 문자열 | 설계 |
| V5 | `previous_version`은 서버가 준다(semver로 바로 아래 버전) | 설계 |
| V6·V25 | 스냅샷은 `(version, hash)` 키별 적재: 상한 있는 LRU, 진행 중 `Future` 공유, 실패 음성 캐시(TTL), 대기 시한이면 503 `ONTOLOGY_BUSY`. 맵 잠금만 짧게 잡는다. 파이프라인 캐시는 빌려 쓰지 않는다 | 설계 |
| V7 | 적재 때 무결성 확인(버전·해시 일치, `content_hash(content())`). 실패는 몰래 고치지 않고 A-30은 200 + `snapshot_problem`, A-31·A-32는 409 `SNAPSHOT_UNREADABLE` | 설계 |
| V8·V9 | 비교는 `diff_compiled`를 그대로 쓰고(sync·제안 검사 판정 불변) `Change`에 구조 필드(`section`·`code`·`field`·present 플래그)를 더한다. `Diff.add`의 세 값은 기본값 없는 키워드 인자. 중첩 dict는 `expand_nested`로 잎 경로까지 펼친다(표시 변환) | 설계 |
| V10·V11 | 값은 정규 JSON 문자열(없음 None과 JSON null `"null"` 구분), 응답 상한 `max_diff_changes`와 `truncated`, 절별 개수는 상한 전 엔티티 단위 | 설계 |
| V12 | 판정은 서버가: `required_bump`(sync 기준), `actual_bump`, `content_equal`, `bump_sufficient`(sync `Report.problems`와 모든 조합에서 같다) | 설계 |
| V13 | 제안 연결: `applied` 제안 한 번 읽고 코드 집합으로 `introduced`를 판정한다. 늦게 표시된 제안도 실제 도입 버전에 붙는다. 비semver 기록은 건너뛰고 경고. `review_no`는 일괄 조회. **구현**: `new_codes`가 비면 `introduced`는 거짓(모든 버전에 붙지 않게) | 설계 → 구현 |
| V14 | 스키마 열람(A-31)은 구조화한 한 응답(유효 제약·핵심 속성·표기·등급 기본값 포함), 페이지 없음 | 설계 |
| V15 | 데모 백엔드는 `MemoryOntologyCatalog`(한 버전) | 설계 |
| V16 | 사이드바 새 구역 '온톨로지'의 '스키마 버전', 배지 없음 | 설계 |
| V17 | 경로 버전은 ASCII 정규식으로 검사하고 오프셋을 경계값으로 잘라 큰 `page`도 빈 페이지. **구현**: 정규식을 `^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}$`로 넓혀 앞자리 0 버전도 연다(원본 SEMVER와 같은 꼴, 부분 9자리 이하라 int64 안). 부분 10자리 이상 버전은 열 수 없다(목록에는 나온다). 경계 `SLICE_BOUND`는 2**62가 아니라 2**31−1(Cypher 목록 조각 인덱스가 32비트, 테스트 컨테이너에서 확인) | 설계 → 구현 |
| V18 | 새 오류 코드 셋: `ONTOLOGY_VERSION_NOT_FOUND`(404), `SNAPSHOT_UNREADABLE`(409), `ONTOLOGY_BUSY`(503 + `Retry-After`). **구현**: `ApiException`이 응답 머리(`headers`)를 받는다 | 설계 → 구현 |
| V19·V21 | 쓰기 없음(`Neo4jClient.read`만, 쓰기 키워드 없는 쿼리, 웹 API가 `ontology.loader`를 import하지 않음 — 셋 다 정적 테스트), 체크포인터·실행기 미사용 | 설계 |
| V20·V22 | 새 파일로 나눈다(`api/ontology_views.py`·`api/routes_ontology.py`·`ontology/catalog.py`·`ontology/compare.py`). `views.py`·`routes_parts.py`는 그대로. CLI는 바꾸지 않는다 | 설계 |
| V23 | 표기(`terms`) 절은 비교 서비스에서만 만들고(patch) `required_bump`에 넣지 않는다 | 설계 |
| V24 | 비교 결과 LRU와 동시 비교 세마포어(대기 시한이면 503) | 설계 |
| V26 | `applied_at`은 Python에서 UTC 초 단위 ISO로(운영 DB 시각과 같은 꼴) | 설계 |
| V27 | 상한은 settings 새 절 `ontology_versions`(키 아홉, 처음 정한 값). 기본 스냅샷 캐시 4는 상세(그 버전 + 이전 버전)·비교(둘)를 담는 값 | 설계 |

### 남은 위험(설계서 9절)

- 컴파일러 형식(`COMPILER_VERSION`)이 바뀌면 옛 스냅샷을 읽지 못할 수 있다. 이 CR은 몰래 읽지 않는 것까지만 보장하고, 형식을 올리는 CR이 변환기를 함께 설계한다
- A-31에 페이지가 없다. 스냅샷이 수 MB 규모가 되면 절별 페이지·검색을 더한다(메모리 추정은 설계서 9절)
- `introduced`는 코드 집합만 본다. 지웠다 되살린 코드는 다시 생긴 버전을 '도입'으로 본다(기록값과 함께 보여 사람이 판단한다)
- 원본 SEMVER가 자릿수를 제한하지 않아 부분 10자리 이상 버전은 웹에서 열 수 없다. 좁히는 것은 컴파일 규칙 변경이라 후속

## CR-008 여러 문서 병렬 처리와 PostgreSQL 도입 범위 (11/01)

상세 설계와 근거는 [`docs/changes/CR-008-parallel-postgres.md`](changes/CR-008-parallel-postgres.md)(v2 승인, 결정 P1~P23)다. 원문 이슈는 #9 "여러 문서를 올리면 한 건씩 차례로 처리된다"와 #12 "PostgreSQL 도입 범위"다. 시간의 97% 이상이 LLM 응답 대기라(10/31 측정, 8건 63.2초) 한 프로세스 안에서 문서를 동시에 처리하고, 그 전제가 되는 결함(D1~D5, D7~D10)을 고쳤다. PostgreSQL은 넣지 않고 이전 계획(M0~M5)만 정했다. 이 절은 결정 요약만 둔다.

구현은 2차 묶음 통합 브랜치 `batch2`에서 단위로 나눠 했다: U1(운영 DB 동시성·BUG-004, 묶음 맨 앞) → U1b(교차 검토 반영) → U2(실행기 N·`JobQueue`) → U3('처리 중' 진입) ‖ U4(화면) → U5(부하 확인·Neo4j 잠금 테스트·문서·기본값). 계약은 바뀌지 않았다. 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'(U1·U1b·U2·U3·U5)에 적었다. PRD에는 1절 범위 표(파이프라인 행), #web-api(A-02 행, '실행기', ''처리 중' 진입'), #ops-db('동시성 규칙'), #runtime('검토 payload 이전'·'운영 순서'·'동시성'·'표시 번호 정합'·'작업 없는 processing'·'시작 정리'), 마지막 절(PostgreSQL 순서)에 반영했고, 맨 앞 'CR-008 변경'과 #layout 디렉터리 트리는 묶음 문서 마무리에서 더했다. 사용자는 미결 결정을 슈퍼바이저(opms-56)에게 위임했다.

**번호 대응**(설계서 본문은 가번호 그대로 둔다. 묶음 전체 번호는 슈퍼바이저가 확정했다): reconcile 검사 가번호 10(표시 번호 중복) → **검사 11**(CR-006 원본 보관이 10). B2-FIX-A의 작업 없는 processing은 **검사 12**(아래). 새 API는 없다.

### 결정 요약

출처: **설계** = 설계서 v2. **구현** = 구현 중 바꾼 것(설계서 '구현 중 달라진 점').

| # | 결정 | 출처 |
| --- | --- | --- |
| P1 | 병렬의 단위는 문서(검토 건)이고 한 프로세스 안의 작업 스레드 N개다. 노드 병렬·asyncio·다중 프로세스는 버렸다 | 설계 |
| P2·P23 | `api.runner_workers`(스키마 경계 1~4, `MAX_RUNNER_WORKERS`). U2에서 1로 넣고, U5 부하 확인을 통과해 **기본값 2**로 올렸다. 4는 실제 모델 측정(공급자 rate limit, F6) 뒤 | 설계 → 구현(U5) |
| P3 | 검토 건별 직렬: 같은 review_id의 작업은 종류와 상관없이 동시에 돌지 않고, 꺼낼 때는 돌고 있지 않은 검토 건의 가장 먼저 넣은 작업 | 설계 |
| P4 | 대기열 Protocol `JobQueue`와 `MemoryJobQueue`(`api/job_queue.py`). 실행기의 운영 DB 쓰기는 `Runner`에 남긴다. 영속 큐(M3) 때 Protocol을 고친다 | 설계 |
| P5 | 그래프·체크포인터(`SqliteSaver` 연결 하나 + 저장기 잠금)는 `start()`에서 한 번 열어 모든 작업 스레드가 같이 쓴다. 정확성은 잠금이 지키고 직렬화 비용은 받아들인다(아래 '업그레이드 확인') | 설계 |
| P6·P7 | SQLite 파일은 WAL, 암묵 BEGIN 끔, 쓰기 `BEGIN IMMEDIATE`·읽기 `BEGIN`. 세션은 `write_session()`·`read_session()`뿐이고 읽고 쓰는 메서드는 부모 행을 `with_for_update`로 읽는다(PostgreSQL 대비). **구현**: 읽기 세션은 `add`·`delete`·`merge`·DML 문장도 막는다(읽기 엔진의 실행 옵션 + `before_cursor_execute`, U1·U1b). 멱등 INSERT는 저장점 도우미 `insert_or_ignore`가 표준(8.4절 규칙 2) | 설계 → 구현 |
| P8 | `SqlOpsRepo.engine`은 잠금으로 한 번만 만든다 | 설계 |
| P9 | 작업 스레드 2 이상 + 메모리 SQLite면 `build_backend`가 시작을 거부한다 | 설계 |
| P10 | A-02는 조건부 전이로 한 번만. **구현**: 직접 전이 대신 `service.claim_review(from_={읽은 상태})`(U3) | 설계 → 구현 |
| P11 | 화면 업로드는 차례대로, 실패는 파일별. 문서 현황의 `uploaded`에 '처리 시작' | 설계 |
| P12 | 작업마다 시작·끝 로그(종류, review_id, 스레드, 대기·실행 시간, 결과). 문서 내용은 남기지 않는다 | 설계 |
| P13 | 데모 체크포인터를 임시 폴더의 `SqliteSaver`로, 체크포인터를 여는 곳은 `context.open_graph_at` 하나. **구현**: CLI `_pipeline`의 전환은 U3가 했다(파일 소유) | 설계 → 구현 |
| P14 | SQLite에서 다중 프로세스는 지원하지 않는다(uvicorn worker 1개, `fail_stale` 전제 그대로) | 설계 |
| P15·P16 | PostgreSQL은 이번 묶음에 넣지 않는다. 순서는 M1 운영 DB → M2 체크포인터 → M3 영속 작업 큐 → M4 다중 프로세스 → M5 ERP·MES outbox. Neo4j는 부품·온톨로지 정본으로 남는다. 스키마 이전은 Alembic 권고 | 설계(**승인 필요(의존성)**) |
| P17 | 계약 변경 없음 | 설계 |
| P18 | '처리 중' 진입은 모두 조건부 전이다. CLI `resume`은 in_review, `retry`는 failed일 때만, `retry --from-processing`은 processing도. **구현**: 웹 재개는 `claim_review`를 부르지 않고 전이와 작업 행(`create_action`·`take_draft_edits_into_action`의 키워드 인자 `claim`, 슈퍼바이저 승인)을 한 트랜잭션에서 한다(작업 없는 processing·되돌리기 경로가 없다). 진 쪽이 같은 라운드의 다른 종류를 만난 경우는 409 `ACTION_EXISTS`. `ReviewBusy`는 `stores/ops_repo.py`에 있고 service가 다시 내보낸다. CLI `resume`은 재개 값 검사를 진입 전에 한다(U3) | 설계 → 구현 |
| P19 | 실행기는 자기가 쥔 상태만 실패로 바꾼다. **구현**: `service._drive`도 같은 규칙이다. 그래프 안의 노드가 상태를 쓰므로 `_OwnStatuses`가 이 실행이 마지막으로 쓴 상태를 기억해 `from_={processing 또는 그 상태}`로 실패·결과를 쓰고, 지면 경고만 남긴다(U2·U3). 실행 준비부터 결과 기록까지 `BaseException`도 잡는다 | 설계 → 구현 |
| P20 | 고유 인덱스 `uq_review_task_review_no`·`uq_source_doc_doc_no`는 중복이 없을 때만 만들고, 있으면 경고 + reconcile **검사 11** 보고. **구현**: 인덱스마다 트랜잭션 하나, 만들기 실패도 경고만(U1b). 출력 줄은 `cli.py`(`display_numbers`) | 설계 → 구현 |
| P21 | `migrate review-payloads --apply`는 행마다 커밋. 오래 걸릴 수 있는 쓰기 명령(이전, reconcile `--apply`, `proposal apply`)은 서버를 끄고 실행 | 설계 |
| P22 | 부하 확인은 `tests/load/`·마커 `load`. `testpaths`를 `tests/unit`·`tests/gold`·`tests/integration`으로 좁혀 기본 실행(`-m "not neo4j"` 포함)에서 뺀다. skip을 쓰지 않는다 | 설계 |

### BUG-004 표시 번호 중복(U1에서 고침)

- **증상**: 업로드가 겹치면 서로 다른 문서·검토 건이 같은 `doc-NNNN`·`rv-NNNN`을 받았다. 고유 제약이 없어 오류 없이 저장됐고 `registry resume rv-NNNN`이 다른 건을 고를 수 있었다. 키(ULID)는 영향이 없다
- **원인**: `next_display_no`의 `with_for_update`를 SQLite가 내지 않고, pysqlite 레거시 트랜잭션이 BEGIN을 UPDATE 직전에야 내서 두 연결이 같은 값을 읽었다(scratch 재현: 스레드 8 × 60 = 480회에 고유 77~85개)
- **수정**: 쓰기 트랜잭션 `BEGIN IMMEDIATE`(480회 모두 고유), 첫 행 `IntegrityError` 한 번 재시도, 고유 인덱스 둘(P20). 이미 생긴 중복은 검사 11이 보고하고 사람이 정리한다

### 검사 12 작업 없는 processing(B2-FIX-A)

- 서버 시작 때 processing을 일괄 failed로 정리하지 않는다(슈퍼바이저 결정). CLI가 쥔 processing과 구별할 수 없고, 소유자 열은 스키마 변경이라 M3 임대로 미룬다
- 대신 reconcile **검사 12**(`service.audit_processing`, JSON `idle_processing`)가 processing인데 진행 중인 웹 재개 작업(`api_action` queued·running)이 없는 검토 건을 표시 번호·현재 단계·마지막 갱신 시각과 함께 보고만 한다. 어긋남 수에 든다. 대기열이 서버 메모리라 지금 도는 처리 시작·다시 처리도 나온다
- 복구는 사람이 서버·CLI가 그 건을 돌리지 않음을 확인한 뒤 `registry retry <review_id> --from-processing`(P18). CLI가 진입을 이긴 뒤 `_drive`의 try 밖에서 예외가 나 processing이 남은 경우도 같다

### 부하 확인 결과와 기본값(U5, P23)

- `uv run pytest -q -m load tests/load`: 데모 백엔드(GoldLibrary, `InMemoryProductRepo`, 임시 SQLite 파일 운영 DB·`SqliteSaver`), 실제 스레드 실행기, 작업 스레드 2와 4. 사양서 8건 × 사본 3 = 24건을 요청 스레드 N개로 A-01·A-02 동시 → `close()` → 승인할 수 있는 12건을 새 실행기로 동시 승인 → `close()`. 순서와 무관한 결과만 본다: failed 0, 첫 검토 payload가 gold 실행과 같다, 표시 번호 고유, 검토 건마다 체크포인트, 사양서별 결과 묶음이 같은 흐름을 동기 실행기로 차례로 돌린 것과 같다, 신규 품번이 서로 다르다, 연결은 모두 확정 중복 품번
- **결과**: 처음 3회는 모두 실패했다. 원인은 실행기가 아니라 동시 A-01의 원본 보관(CR-006 `LocalSourceStore`)이었다. Windows의 `Path.resolve()`(비엄격)는 확인하는 사이 다른 스레드가 보관 폴더를 만들면 `\\?\` 접두어를 떼지 못한 값을 돌려줘, 첫 업로드끼리 겹치면 500(`InvalidSourceKey`)이었다(scratch 재현 30회 중 13~22회). `put`이 키 형식 확인 뒤 키의 폴더를 먼저 만들고 경로를 확인하도록 고쳤고(결정적 테스트 `test_source_store_race.py`), 그 뒤 연속 17회 모두 통과했다. 그래서 `api.runner_workers`를 **2**로 올렸다
- **측정**(12회 평균, 가짜 LLM이라 LLM 대기가 없다): 첫 검토까지 24건 동기 3.67초 / 작업 스레드 2 3.68초 / 4 3.61초, 승인 12건 약 1초. CPU만 쓰는 처리라 GIL 아래에서 빨라지지 않는 것이 예상대로다. 실제 이득(LLM I/O 대기의 겹침, 추정 8건 63초 → 2스레드 약 37초)은 실제 모델 측정(F6)으로 확인한다
- **설계와 다른 점**: 설계 7절은 '신규 등록 사양서는 사본 셋 중 정확히 하나만 registered'라고 했지만 spec_02(속성이 덜 채워진 변형)는 사본끼리 suspected라 셋 모두 새 품번으로 등록된다(차례로 돌려도, 승인 순서를 뒤집어도 같다). 그래서 기대값을 사양서 이름으로 적지 않고 동기 실행기의 기준 결과와 비교하고, stale이 나온 사양서에만 '신규 정확히 하나'를 단언한다

### 업그레이드 확인

라이브러리 내부 동작에 기대는 판단이다. 올릴 때 아래 테스트가 깨지면 그 결정을 다시 판단한다.

| 라이브러리 | 기대는 것 | 테스트 | 결정 |
| --- | --- | --- | --- |
| langgraph-checkpoint-sqlite(3.1.2) | `SqliteSaver`의 모든 접근(`get_tuple`·`put`·`put_writes`)이 `cursor()`의 `self.lock` 안에서 돈다. `lock`은 재진입하지 않고 `list()`는 잠금을 쥔 채 yield한다 | `tests/unit/test_runner.py::test_sqlite_saver_cursor_runs_under_its_lock` | P5(체크포인터 공유) |
| langgraph(1.2.18) | `stream_mode="tasks"`의 시작 이벤트가 노드 본문보다 먼저 온다(`on_node`가 노드 실행 전에 불린다). 실행기의 `current_stage`와, review 노드 시작에서 실행 스레드를 붙잡는 Event 테스트가 이것에 기댄다 | `tests/unit/test_claim_review.py::test_result_does_not_overwrite_a_claim_won_after_stage_review`, `tests/unit/test_runner.py`의 단계 기록 테스트 | P19, 구현 기록 'PRD와 다르게 한 것' 10행(tasks 스트림) |

### 남은 위험(설계서 9.1절)

- 작업 스레드 2 이상에서 LLM 공급자 429(R1). 노드 재시도는 1초·2초로 3회라 몰리면 실패할 수 있다(실패는 A-02로 다시 처리). `Retry-After` 존중은 F3
- 재시작 때 대기열 유실(D6, R5). processing으로 남은 건은 `registry retry --from-processing`(사람이 서버가 그 건을 돌리지 않음을 확인)
- WAL은 네트워크 공유 폴더에서 안전하지 않다(R3). 운영 DB 파일은 로컬 디스크
- 등록은 `:OntologyVersion` 잠금 하나로 직렬(R6, CR-003 S1)
- 원본 보관소의 읽기(`open`·`local_path`)는 보관 폴더가 아직 없을 때 다른 스레드가 첫 쓰기로 폴더를 만드는 순간과 겹치면 '없음' 대신 `InvalidSourceKey`가 날 수 있다(U5는 쓰기만 고쳤다. 첫 업로드 전의 읽기라 영향이 작다)

### PostgreSQL 이전 계획 — 승인 필요(의존성)

설계서 9.2절이 정본이다. 이번 묶음에서 구현하지 않는다. 의존성 승인(M0)은 **사용자 몫**이다(S4). **갱신(11/02)**: 사용자가 M0을 승인했고 M1~M3은 CR-009로 구현했다(아래 'CR-009' 절). M4·M5는 남았다.

| 단계 | 내용 | 승인할 것 |
| --- | --- | --- |
| M0 | 의존성 승인: `psycopg[binary]`(3.x), `langgraph-checkpoint-postgres`(설치된 `langgraph-checkpoint`과 맞는 판, `uv add --dry-run` 결과 제시), `alembic`(권고, 대안은 버전 표 + 고정 DDL), Compose `postgres` 서비스(태그 고정), `testcontainers[postgres]` | **승인 필요(의존성)** |
| M1 | 운영 DB를 PostgreSQL로(프로세스 하나 유지). 표 1:1, JSON은 JSONB 변형, 이전 도구 `registry migrate ops-db --to <URL>`(dry run, 표마다 행 수·해시 비교) | **승인 필요(의존성)** |
| M2 | 체크포인터를 `PostgresSaver` + 연결 풀로. 비우고 옮기기 또는 `registry migrate checkpoints` | **승인 필요(의존성)** |
| M3 | 영속 작업 큐 `job` 표(`FOR UPDATE SKIP LOCKED`, 부분 고유 인덱스로 검토 건별 직렬, 임대·하트비트 펜싱, 재시작 회복 = D6 해결). `JobQueue`를 `registry/jobs.py`로 옮기고 넣기를 운영 DB 쓰기와 한 트랜잭션으로 | **승인 필요(의존성)** |
| M4 | 다중 프로세스(API 프로세스 여럿 + 작업 프로세스 `registry worker`), `fail_stale`을 임대로 대체 | **승인 필요(의존성)** |
| M5 | ERP·MES outbox `integration_event`(멱등 키 `(review_id, type)`, 등록 순서 7과 같은 트랜잭션) | **승인 필요(의존성)** |

## 2차 묶음 요약(11/01)

사용자 이슈 목록(#1~#14)에서 나온 변경 요청과 결함을 2차 묶음 통합 브랜치 `batch2`에서 구현했다. 사용자는 미결 결정을 슈퍼바이저(opms-56)에게 위임했고, 슈퍼바이저가 설계서(v2)를 승인한 뒤 단위 구현 → 교차 검토 → 마무리 정리(B2-FIX-A·B2-FIX-B)를 거쳤다. 각 CR의 결정은 위의 CR 절, 본문과 달라진 점은 각 설계서 끝 '구현 중 달라진 점'이다. 계약은 묶음 전체가 `contract_version` "4" 하나로 올라갔다(PRD 9.1절 '계약 버전 기록'). 이 절은 묶음 전체를 한눈에 보는 목록이고, 사용자가 직접 할 일을 한곳에 모은다.

### CR·BUG와 이슈 번호

| 이슈 | 변경 | 내용 | 기록 |
| --- | --- | --- | --- |
| #1 | BUG-001 | 업로드 화면 '파일 선택'으로 고른 파일이 목록에 추가되지 않음 | `docs/changes/BUG-001-upload-file-input.md`, 10/31 머지(1차) |
| #2 | CR-001 | 품번 체계(`P-` + 11자리, 예약 상태 기계) | 'CR-001 품번 체계'(1차) |
| #3·#4·#5·#6 | CR-004 | 재확인(신규 등록 뒤 같은 부품의 대기 건), 결정 이력, 검토 사유, 대기 목록 | 'CR-004 검토 흐름' |
| #7 | CR-003 | 온톨로지 제안 Agent(클래스 없는 부품) | 'CR-003 온톨로지 제안 Agent'(1차) |
| #8·#14 | CR-005 | 부품 속성 검색, 분류 필터 표시 | 'CR-005 부품 탐색'. BUG-003(큰 숫자 정규화)을 함께 고침 |
| #9·#12 | CR-008 | 여러 문서 병렬 처리, PostgreSQL 도입 범위(계획만) | 'CR-008 여러 문서 병렬 처리'. BUG-004(표시 번호 중복)를 함께 고침 |
| #10·#11 | CR-006 | 업로드 원본 보관·근거 원본 열람, 압축·폴더 업로드 | 'CR-006 업로드 원본 보관' |
| #13 | CR-007 | 온톨로지 스키마 버전 열람·비교 | 'CR-007 온톨로지 스키마 버전 열람' |
| — | CR-002 | 출처 기록(`record_origin`, 'seed' 표지값 제거). 이슈 번호 없이 사용자 지시 | 'CR-002 출처 기록'(1차) |
| — | BUG-002 | CR-003 제안 실행기 후속(결과 기록 실패의 running 고착, 화면 대기 취소·재확인, sync 뒤 apply 안내, 죽은 상수). 11/01 test/temp 머지, 묶음에서 대기 시간 초과 테스트를 가짜 시계로 결정적으로 고침 | `docs/changes/BUG-002-proposal-runner-followups.md` |
| — | B2-FIX-A | 마무리 교차 검토 반영: CLI resume은 그래프가 멈춘 뒤에만, 실행기 넣기의 무조건 processing 쓰기 제거, 승인·재확인 저장분 확인을 작업 행 트랜잭션 안에, `RESUME_FROM` 한 곳, 이력 한 읽기 트랜잭션, reconcile 검사 12 | CR-008 설계서 '구현 중 달라진 점(B2-FIX-A)' |
| — | B2-FIX-B | 마무리 교차 검토 반영: 목록 `page` 상한 `PAGE_MAX`, A-22 동시 실행 게이트·시한, 목록 묶음 읽기, 카드 묶음 저장값, 온톨로지 API의 Neo4j 장애 503 | CR-004·CR-005·CR-007 설계서 '구현 중 달라진 점'의 B2-FIX-B 행, PRD #web-api '목록 상한' |

### 가번호 → 확정 번호

설계서 본문은 승인본이라 가번호를 그대로 둔다. 코드·계약·PRD·화면·README는 확정 번호만 쓴다.

| CR | 설계서 가번호 | 확정 번호 | 경로·내용 |
| --- | --- | --- | --- |
| CR-004 | A-19 | A-19 | `POST /drafts/{review_id}/recheck`(중복 다시 확인) |
| CR-004 | A-20 | A-20 | `GET /reviews/{review_id}/history`(결정 이력) |
| CR-004 | A-21 | A-21 | `GET /review-queue`(검토 대기 목록) |
| CR-005 | A-19 | A-22 | `POST /parts/search`(부품 속성 검색) |
| CR-005 | A-20 | A-23 | `GET /classes/{class_code}/search-properties`(검색 칸 정의) |
| CR-006 | A-23 | A-24 | `GET /documents/{doc_id}/source`(원본 내려받기) |
| CR-006 | A-24 | A-25 | `GET /documents/{doc_id}/source/text`(텍스트 원문) |
| CR-006 | A-25 | A-26 | `POST /upload-batches`(묶음 업로드) |
| CR-006 | A-26 | A-27 | `GET /upload-batches/{batch_id}`(묶음 조회) |
| CR-006 | A-27 | A-28 | `GET /upload-batches/{batch_id}/source`(압축 원본 내려받기) |
| CR-007 | A-19 | A-29 | `GET /ontology/versions` |
| CR-007 | A-20 | A-30 | `GET /ontology/versions/{version}` |
| CR-007 | A-21 | A-31 | `GET /ontology/versions/{version}/schema` |
| CR-007 | A-22 | A-32 | `GET /ontology/versions/{base}/diff/{target}` |
| CR-006 | reconcile 검사 10 | 검사 10 | 원본 보관(10a·10b·10b'·10c·10d·10e) |
| CR-008 | reconcile 검사 10 | 검사 11 | 표시 번호 중복(BUG-004) |
| B2-FIX-A | (설계서 없음) | 검사 12 | processing인데 진행 중인 웹 재개 작업이 없는 검토 건 |

reconcile 검사 번호 전체: 1~5 예약(CR-001), 6·7a·7b·8 출처(CR-002), 9 온톨로지 제안(CR-003), 10 원본 보관(CR-006), 11 표시 번호 중복(CR-008), 12 작업 없는 processing(B2-FIX-A). 10·11·12는 모두 보고만 하고 `--apply`로도 고치지 않는다.

### 사용자 반영 대기

코딩 에이전트는 아래를 하지 않는다. 사용자가 확인하고 직접 반영·승인·실행한다.

> **11/02 처리 현황('3차 묶음 요약')**: (a) CLAUDE.md는 B안으로 모두 반영(735874e, 문안 없던 셋 포함). (b) PostgreSQL 의존성은 승인돼 CR-009로 들어갔다. (c) 브라우저 확인은 아직 사람 몫(3차 항목과 함께 '3차 묶음 요약 → 사용자 반영 대기 (b)'). (d) 개발 DB는 이전 대신 초기화했다. (e) 후속은 각 CR 절에 남는다.

#### (a) CLAUDE.md 개정 문안(원문 그대로 모음)

**CR-003**('CR-003 온톨로지 제안 Agent'의 'CLAUDE.md 개정 필요', 기획 4.2절 문장 그대로):

| # | 위치 | 개정 전(현행 CLAUDE.md) | 개정 후 |
| --- | --- | --- | --- |
| ① | '반드시 지킬 원칙' 3 | "LLM은 map_class와 extract에서만 부른다." | "파이프라인 그래프에서 LLM은 map_class와 extract에서만 부른다. 그래프 밖에서는 온톨로지 제안 서비스(CR-003)만 부르고, 그 출력은 사람이 승인하기 전에는 어디에도 반영하지 않는 제안 데이터다." |
| ② | '반드시 지킬 원칙' 2 | "YAML·CSV는 compile/sync/검사 스크립트와 테스트 픽스처만 읽는다." | "YAML·CSV는 compile/sync/검사 스크립트, 온톨로지 제안 적용 명령(`registry ontology proposal apply`), 테스트 픽스처만 읽는다. 적용 명령만 YAML·CSV를 쓰며, LLM 출력을 그대로 쓰지 않고 검사를 통과한 제안을 결정적으로 옮긴다." |
| ③ | '멈추고 물어볼 것'(보완. 현행 항목 "settings.yaml 임계값·가중치 변경, ontology/ 내용 변경" 다음) | (없음) | "온톨로지 제안 기능으로 만든 변경도 코딩 에이전트가 대신 적용·커밋하지 않는다. 적용과 머지는 온톨로지 관리자가 한다." |
| ④ | '반드시 지킬 원칙' 16(추가. 현행 끝 문장 "…문서에서 읽은 협력사 품번은 사람 확인(confirm_doc_supplier_part_no) 없이 저장하지 않는다." 다음) | (없음) | "온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 사람 승인 전에는 온톨로지·프롬프트·화면 외 어디에도 쓰지 않는다." |
| ⑤ | '하지 말 것'(추가) | (없음) | "온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다." |

- '명령어' 절에 한 줄(제안, 문장은 사용자가 정한다): "- 온톨로지 제안(관리자, 서버와 같은 DATABASE_URL로): uv run registry ontology proposal list | show <id> | apply <id> [--edited PATH] | revert <id> | reject <id> | reset <id> | mark-synced (apply는 커밋하지 않는다. 커밋 → gold·eval → PR·머지 → ontology sync)"

**CR-006**(설계서 10절 그대로):

1. **'명령어' 절에 더할 줄**
   - `- 원본 보관 이전(기존 문서에 보관 키 채우기): uv run registry migrate sources / uv run registry migrate sources --apply`
   - `- 저장소 정합 확인` 줄을 `uv run registry reconcile [--apply] [--verify-sources]`로 바꾼다(`--verify-sources`는 보관 원본 전체의 SHA-256을 다시 계산한다)
2. **'단건 실행' 줄 설명**: `- 단건 실행: uv run registry run data/specs/<file> [--supplier X --supplier-part-no Y] (X는 data/seed/suppliers.yaml의 코드. 원본은 보관소(SOURCE_STORE_DIR)에 복사한 뒤 처리하고, 웹 업로드와 같은 상한(settings.upload의 max_bytes·max_name_chars, 확장자 md·txt·xlsx)을 적용한다)`
3. **원칙 16 보충**(문장 끝에 더한다): `압축(zip)·폴더 업로드의 항목 이름과 상대 경로도 데이터다. 저장 경로·키에 쓰지 않고(보관 키는 서버가 만든 ULID 키뿐), 압축은 풀기 전에 settings.upload의 상한(max_zip_entries, batch.*)으로 막는다. 요청 본문 크기는 settings.api.body_limit의 경로별 상한으로 막는다.`
4. **'그래프 확인(.env.studio …)' 줄 괄호 안**: `별도 운영 DB` 뒤에 `·별도 원본 보관 폴더(data/studio/uploads, Studio 그래프 실행에서는 쓰이지 않고 .env.studio 값으로 CLI run을 돌릴 때만 쓰인다)`를 더한다(U5에서 문안을 고쳤다. 아래 '구현 중 달라진 점' H48)

(4의 '아래'는 CR-006 설계서 안의 위치다.)

**CR-008**(설계서 '사용자 반영 대기(CLAUDE.md, F7)' 그대로): '명령어' 절의 'gold test' 줄 아래에 한 줄을 더한다:

```
- 부하 확인(실행기 작업 스레드 2·4, 데모 백엔드, LLM·Docker 없이. 기본 실행에서 빠진다): uv run pytest -q -m load tests/load
```

함께 볼 문장(선택): '코드 규칙'의 "경합 테스트는 실행기 동기 모드로 작업 순서를 테스트가 정한다. 스레드 타이밍(sleep)에 기대지 않는다" 뒤에 "실제 스레드 경합(부하 확인)은 tests/load에 두고 순서와 무관한 결과만 단언한다".

**문안이 없는 것**(이번 정리에서 찾았다. 문장은 사용자가 정한다):
- CR-004의 `registry migrate review-queue [--apply]`와 B2-FIX-A의 `registry retry <review_id|review_no> --from-processing`이 CLAUDE.md '명령어'에 없다. 예: "- 검토 대기 묶음 이전: uv run registry migrate review-queue [--apply]", '실패 이어 실행' 줄 끝에 "(processing으로 남은 건은 서버·CLI가 그 건을 돌리지 않음을 확인한 뒤 --from-processing)"
- 이전 명령 전체 순서(`ops_commands.MIGRATE_ORDER`, 아래 (d))가 CLAUDE.md에 없다
- CR-001 이후 남은 것: '용어' 절의 품번 예시(`B-10234`, `P-000001`)가 옛 형식이다(새 형식 `P-00000000001`, '남은 일'의 'CLAUDE.md 용어 예시')

#### (b) 의존성 승인(PostgreSQL M0, CR-008 설계서 9.2절)

이번 묶음은 의존성을 더하지 않았다. PostgreSQL로 가려면 먼저 아래를 승인한다(설치 판은 승인 요청 때 `uv add --dry-run` 결과로 제시한다). **갱신(11/02)**: 사용자가 승인했고 CR-009 C9-U0이 설치했다(판은 CR-009 G4).

| 의존성 | 용도 | 단계 |
| --- | --- | --- |
| `psycopg[binary]`(3.x) | 운영 DB PostgreSQL 드라이버(SQLAlchemy) | M1 |
| `alembic`(권고. 대안은 버전 표 + 고정 DDL) | 운영 DB 스키마 이전 | M1 |
| `langgraph-checkpoint-postgres`(설치된 `langgraph-checkpoint`과 맞는 판) | 체크포인터 `PostgresSaver` | M2 |
| Compose `postgres` 서비스(이미지 태그 고정), `testcontainers[postgres]` | 로컬 실행·통합 테스트 | M1 |

지금 승인할 것은 아니지만 의존성이 필요한 후속: S3·MinIO 원본 보관소(CR-006), Docling PDF 파서(개발 순서 끝).

#### (c) 브라우저 확인(사람이 눈으로)

단위·웹 테스트(vitest)는 통과했지만 실제 브라우저로 끝까지 눌러 본 기록이 없는 것이다. 데모 백엔드(`REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1`) + `pnpm --dir web dev`로 본다.

- BUG-001: 업로드 화면 '파일 선택' 버튼으로 고른 파일이 목록에 추가된다(재현 절차는 `BUG-001-upload-file-input.md`)
- CR-004: 검토 대기(탭·묶음 소제목·클래스·협력사 필터·정렬·쪽 이동, 사유·재확인 배지), 검토 화면의 재확인 띠와 '중복 다시 확인', 결정 이력 패널(등록·반려 뒤에도), 메모 상한 안내
- CR-005: 부품 목록의 분류 빠른 버튼·'분류 더보기' 트리 패널, 사이드바 '모든 분류…', '속성으로 찾기' 패널(같음·범위, 오류 칸 연결, 쪽 넘김)
- CR-006: `.DS_Store`·`__MACOSX/`를 넣은 zip과 폴더 업로드 → 묶음 창(문서·건너뜀·압축 원본 내려받기) → 문서 현황 '처리 시작', 검토 화면 '원문' 탭 줄 강조, 원본 내려받기(한글 이름)(설계서 7.4절 수동 확인)
- CR-007: 사이드바 '온톨로지 → 스키마 버전', 목록·상세·스키마 열람·두 버전 비교
- CR-008: 여러 파일 동시 업로드의 파일별 실패 안내, 업로드 중 입력 막기, 문서 현황 `uploaded`의 '처리 시작'
- BUG-002: 제안 대기 중 화면 이탈·검토 건 변경 때 대기가 끊기고, 시간 초과 뒤 '다시 확인'으로 다시 기다린다

#### (d) 개발 DB 이전 순서(사람이 실행)

1. 서버(uvicorn)와 CLI를 모두 끈다. 이전·reconcile `--apply`처럼 오래 걸리는 쓰기 명령은 서버를 끄고 돌린다(CR-008 P21)
2. 운영 DB(`data/ops.sqlite`, 이미 WAL이면 `ops.sqlite-wal`·`ops.sqlite-shm` 포함), 체크포인트(`data/checkpoints.sqlite`), 보관 폴더(`data/uploads`)를 함께 백업한다
3. 각 명령을 `--apply` 없이 먼저 돌려 바뀔 것을 보고, 같은 순서로 `--apply`한다(`ops_commands.MIGRATE_ORDER`): `registry migrate reservations --apply` → `registry migrate parts --apply` → `registry migrate review-payloads --apply`(계약 "4". 저장된 v3 payload는 이전 전까지 A-04·A-05가 409 `PAYLOAD_OUTDATED`) → **`registry migrate review-queue --apply`**(CR-004, 대기 중인 건의 `queue_group`) → **`registry migrate sources --apply`**(CR-006, 기존 문서의 보관 키) → `registry reconcile --apply`
4. `registry reconcile`을 다시 돌려 검사 10(남는 10d는 원본을 잃은 CLI 문서뿐), 11(표시 번호 중복이 있으면 사람이 정리하고, 정리한 뒤 다음 시작에서 고유 인덱스가 생긴다), 12(남은 processing은 확인 뒤 `registry retry <review_id> --from-processing`)를 본다

- **WAL**: CR-008 뒤 서버·CLI가 운영 DB 파일을 처음 열 때 WAL로 바뀐다(파일 헤더에 영구 기록, 데이터는 그대로). `-wal`·`-shm` 파일이 생기고 `.gitignore`의 `data/*.sqlite*`가 덮는다. 운영 DB 파일은 로컬 디스크에만 둔다(네트워크 공유 폴더 불가). 되돌리려면 서버·CLI를 모두 끈 뒤 `PRAGMA journal_mode=DELETE`(사람이 실행)
- 개발 DB를 이전하지 않고 초기화하는 길은 CR-001 D-g 절차다(사용자가 고른다). 파괴 명령(`docker compose down -v`, 데이터 삭제)은 에이전트가 실행하지 않는다

#### (e) 남은 후속(모든 CR)

| 출처 | 항목 | 언제 |
| --- | --- | --- |
| CR-004 | 사이드바 메뉴의 검토 대기 건수가 아직 A-11(`size=200`, 받은 쪽에서 `in_review`를 셈)이다. A-21 `counts.total`로 바꿀지 정한다(200건을 넘으면 작게 보인다) | 후속(웹) |
| CR-004 | `review_task(status, queue_group)` 인덱스와 A-21 `recheck=true` 필터(F3), 이력 비용(F4), 검토자 인증 뒤 `reviewer`(F5), `registry review history` CLI(F6), 시드·들여오기 품번은 재확인 사건을 남기지 않음 | 후속 |
| CR-004 | LangGraph를 올릴 때 `test_recheck_watermark.py`의 ⑥·⑩이 회귀 항목(전제 (a)) | LangGraph를 올릴 때 |
| CR-005 | `blocking_key` 정합 reconcile 검사, 쪽마다 다시 읽기(결과 캐시·커서), 가중치·임계값(`non_key_weight`·`similar_min_score`) 조정, 검색 의미 확장 | 후속·사용 표본 뒤 |
| CR-006 | S3·MinIO 보관소(의존성 승인), 보존·삭제 정책, 내려받기 권한(인증 뒤 A-24·A-25·A-27·A-28을 함께), 413 응답에 CORS 헤더 없음(같은 출처라 지금은 문제 없음) | 운영 환경·법무·SSO가 정해질 때 |
| CR-007 | 컴파일러 형식(`COMPILER_VERSION`)을 올릴 때 변환기, A-31 페이지, 부분 10자리 이상 버전은 웹에서 열 수 없음 | 후속 |
| CR-008 F1 | 재시작 회복(시작 때 processing → `failed(server_restarted)`, 작업 → failed, 실패한 재개 작업 다시 넣기). 그때까지 검사 12 + `retry --from-processing` | 별도 BUG·CR |
| CR-008 F2 | PostgreSQL M1~M5. **M1~M3 완료(CR-009, 11/02)**, M4·M5는 남음(CR-009 F12) | M4·M5는 이음매로 |
| CR-008 F3 | LLM 429 `Retry-After` 존중 | 작업 스레드 2를 켠 지금부터 |
| CR-008 F4·F5 | 대기 중 단계 표시, 체크포인터 `list()` 사용 금지 정적 테스트 | 화면 개선·다음 실행기 변경 때 |
| CR-008 F6 | 실제 모델로 작업 스레드 2·4 측정(공급자 429, 호출 지연. 8건 63초 → 2스레드 추정 약 37초를 확인). 통과하면 `runner_workers` 4 검토 | 비용·비밀 값을 정한 뒤 |
| CR-008 | 보관소 읽기가 보관 폴더의 첫 쓰기와 겹칠 때 '없음' 대신 `InvalidSourceKey`(첫 업로드 전 읽기만) | 후속 |
| B2-FIX-A | CLI resume 진입 되돌리기와 다른 실행의 결과 쓰기가 겹치는 경합의 경합(결과 값이 빠진 in_review가 남을 수 있음, 보고만) | M3 임대 때 |
| B2-FIX(db) | `review_task.status` 인덱스, A-20 404 코드(`DRAFT_NOT_FOUND`)가 맞는지 | PostgreSQL 이전 때·후속 |
| CR-003 | 일괄 제안 모드, 제안 품질 eval, 웹 승인(SSO 뒤), 충돌한 approved 정리 CLI | 2단계 |

'구현 기록'의 '남은 일' 표에도 같은 항목이 행으로 있다(사이드바 검토 대기 건수, 재시작 회복 F1 ~ CLAUDE.md 개정 F7 등).

## 유지보수 1차 요약(11/02)

사용자 지시("pstack으로 현재 브랜치 검토하고 유지보수 한 사이클")로 opms-16이 3차 묶음 뒤의 test/temp를 검토하고 고쳤다. 기준은 test/temp `e15733a`(중간에 b3-fd `46d7360`을 합침), 작업 브랜치 `maint-1`(57커밋)이다. 방식은 pstack interrogate → bug-fix다. 공격자 여섯이 범위별로 test/temp를 깨 보고 **실행으로 증명한 결함만** 보고했다. 범위는 ① 실행기·재개·회수 ② 운영 DB·PostgreSQL·이전 ③ 업로드·원본·API 경계 ④ 온톨로지 제안·버전 ⑤ 품번·등록·검색·정규화 ⑥ 웹·계약이다. 리더(opms-16)는 모든 재현 명령을 다시 돌려 재현된 것만 남겼다. 수정 담당 여섯(A~F)이 별도 worktree에서 결함마다 실패 테스트 커밋을 먼저 하고 근본 원인 수정을 그 위에 쌓았다. 리더는 각 테스트 커밋에서 실패를, 수정 커밋에서 통과를 다시 확인한 뒤 합쳤다. 계약·State·Issue 코드·Protocol 시그니처·운영 DB 스키마·settings·ontology·의존성·data/gold는 바꾸지 않았다. `job_store.py`의 결함 1건(CLI 넘겨받기의 api_action)은 슈퍼바이저가 b3-fd로 고쳤다.

### 고친 결함(23건)

| # | 증상 | 근본 원인 | 수정 위치 | 회귀 테스트 |
| --- | --- | --- | --- | --- |
| 1 | 차이가 정확히 상대 허용오차(0.05 × 11.2)인 같은 부품이 중복 후보·검색에서 빠짐 | 허용오차를 float로 곱해 0.5599… | `similarity.same_value`(Decimal) | `test_dedupe.py::test_relative_tolerance_boundary_is_exact` |
| 2 | 유니코드 하이픈(U+2010 등) 협력사 품번을 못 찾고, '-'·'/'만 적은 품번이 빈 키로 무관한 부품을 confirmed 중복으로 묶어 신규 등록을 막음 | `normalize_part_no`가 ASCII 하이픈만 지움, 빈 키를 거르는 곳 없음 | `ontology/terms.py`(Pd·U+2212, `supplier_part_no_or_none`), `seed.supplier_part_key`, dedupe·decision·두 product_repo | `test_terms`·`test_dedupe`·`test_decision`·`test_memory_product_repo`·`test_provenance`, `test_dedupe_neo4j` |
| 3 | 64자를 넘는 숫자 원문이 잘린 채 이슈 없이 저장(1.5 inch → 1.5 mm, 125 → 12) | `normalize_decimal`이 `max_value_length`로 자른 뒤 읽음 | `normalizing.py`(넘으면 숫자로 읽지 않고 원문, validate가 format) | `test_normalizing`·`test_normalize_validate` |
| 4 | 새 체계 하나만 겹쳐도 mark-synced가 반영 안 된 제안을 superseded로 끝내고, 둘 다 반영된 approved를 충돌로 묶음. 버전 화면 introduced도 틀림 | 겹침 정의가 검사(체계 제외)와 synced·compare(체계 포함)로 갈림 | `ontology/diff.py`(`is_owned_code`·`owned_codes`), `proposals/check.py`·`synced.py`, `ontology/compare.introduced` | `test_mark_synced`·`test_ontology_compare` |
| 5 | 엑셀 셀 안 줄바꿈을 그대로 옮긴 정확한 인용이 제안을 invalid로 만듦 | 인용 저장값에 줄바꿈·탭이 남는데 검사는 Cc를 거부 | `proposals/draft.py`(`flatten_breaks`, 저장 직전 한 곳) | `test_proposal_draft` |
| 6 | 체크포인트 이전을 다시 돌리면 재개가 실패한 thread를 '부분 이전'으로 보고 지우라고 안내 | '앞섬'을 링크 진부분집합으로만 판정(쓰기만 는 경우 누락) | `checkpoint_migration.py`(링크별 쓰기 포함) | `test_checkpoint_migration`, `test_migrate_checkpoints`(postgres) |
| 7 | `--apply` 없는 migrate review-payloads·review-queue·sources가 SQLite 운영 DB를 만들고 열·저널을 바꿈 | dry run도 `SqlOpsRepo`로 열어 스키마를 맞춤 | `context.migration_ops_repo`(읽기 전용 사본, 파일 없으면 종료 코드 1), cli 세 명령 | `test_payload_migration` |
| 8 | 표시 번호 중복이 남은 DB에서 `resume rv-NNNN`이 아무 건이나 골라 다른 건을 등록 | `resolve_review_id`가 개수를 보지 않음 | `ops_repo.resolve_review_id`(`AmbiguousDisplayNo`), cli `_claim` | `test_ops_concurrency`·`test_cli_resume` |
| 9 | 그래프 첫 체크포인트 전에 실패한 건은 다시 처리·`retry --from-processing`·회수 모두 EmptyInputError로 영영 failed | `retry_run`이 빈 thread를 입력 없이 재개 | `service.retry_run`(thread 없으면 `_document_input`으로 처음부터) | `test_api_claim`·`test_cli_run` |
| 10 | 직전 라운드를 CLI가 결정했으면 CLI 그래프가 아직 도는 동안 웹 재개가 진입해 한 thread에 그래프 둘(I1) | 웹 진입이 api_action·payload 라운드만 봄 | `api/requests.resume`(진입 앞·뒤 `service.paused_round`) | `test_api_claim` |
| 11 | 실행기 첫 쓰기·결과 뒤 쓰기의 일시 오류로 검토 건이 processing, api_action이 queued·running에 갇히고 영속 작업 행은 done | 쓰기가 try 밖, 일반 예외를 삼키고 done | `api/runner.py`(실패 기록 안으로, `UNRECORDED`면 `done(abandoned=True)`) | `test_runner`·`test_runner_durable` |
| 12 | 재개·업로드를 기다리는 중 화면을 떠나도 늦은 결과가 사용자를 끌고 감 | `waitForAction`에 신호 없음, 무조건 navigate | `api/client.ts`, `ReviewPage`, `UploadPage` | `review.test`·`upload.test` |
| 13 | 부품 상세에서 늦게 온 이전 품번 응답이 새 상세·내보낼 JSON을 덮음 | 효과에 live 가드 없음 | `PartsPage` | `parts.test` |
| 14 | '#' 등이 든 품번·id로 화면이 다른 주소를 요청 | 화면 주소를 인코딩 없이 만듦 | 새 `lib/paths.ts`, 화면 8곳 | `parts.test`·`history.test` |
| 15 | 처리 현황에서 이전 폴링 응답이 새 목록을 덮고 폴링이 멈춤 | 목록 요청 순번 가드 없음 | `StatusPage`(seq) | `status.test` |
| 16 | '처리 시작' 연타 시 A-02 두 번, 성공인데 409 오류 띠 | 진행 중 막기 없음 | `StatusPage` | `status.test` |
| 17 | 문서가 200건을 넘으면 처리 현황·사이드바 숫자가 틀림 | 한 쪽 안에서 셈 | `StatusPage`(서버 total·쪽 넘김), `Layout`(상태 필터 total) | `status.test`·`layout.test` |
| 18 | 스키마 버전 목록 쪽을 넘기면 고른 값이 '선택'으로 보이는데 비교는 숨은 값으로 감 | option을 현재 쪽에서만 만듦 | `ontology/VersionsPage` | `ontology.test` |
| 19 | 10KB 텍스트 한 줄로 A-25·parse가 수십 초(2차 역추적). 문단이 많으면 split_spans도 제곱 | `KV_LINE`의 공백 겹침, 문단마다 처음부터 줄 셈 | `parsing/text.py` | `test_parse` |
| 20 | 값 2칸짜리 4.8KB xlsx가 60초·4.5GB, 병합 범위는 77초·2.9GB, 열 전체 병합은 TypeError | `iter_rows`의 빈 격자, openpyxl이 열면서 병합 칸을 만듦 | `parsing/excel.py`(파일에 있는 셀만, 열기 전 병합 행 검사) | `test_parse` |
| 21 | 묶음에서 Windows로 풀면 같은 파일(끝 점·공백, 점만 있는 조각, 금지 문자)을 다른 항목으로 받아 내용이 도구마다 갈림(H31) | 중복 키가 NFC + casefold뿐 | `uploads/batch.py`(`extracted_key`) | `test_upload_batch` |
| 22 | CLI run이 표시 이름 정리를 건너뛰어 양방향 제어 문자가 저장(H10) | `path.name`을 그대로 씀 | cli run `_read_upload` | `test_cli_run` |
| 23 | 폴더 업로드 파트가 1000개를 넘으면 413 ARCHIVE_LIMIT 대신 프로젝트 형식이 아닌 400 | starlette 폼 기본 한도가 라우트보다 먼저 터짐 | `api/batches.read_form`, `routes_batches.BatchFormRoute`(상한 = `max_zip_entries`) | `test_api_batches`·`test_body_limit` |

### 사용자 반영 대기(유지보수 1차)

- **(m1) 먼저 올린 문서의 `duplicate_of`가 나중 문서를 가리킨다**: PRD는 '같은 해시의 이전 문서'인데 `ops_repo.find_earlier_doc`·`earlier_docs`가 '자기 말고 가장 먼저'를 고른다. `tests/unit/test_ops_web.py:228`이 지금 동작을 기대값으로 고정해 고치지 않았다(기대값 변경 금지). PRD대로 고칠지 정한다
- **(m2) 문자열 value_patterns도 64자에서 자른 뒤 적용한다**(`compiled.apply_value_patterns`, 예: `'m ' + '1'*62 + 'x'` → `M111…1`). `test_compiled_api.py::test_apply_value_patterns_truncates_long_input`이 잘린 결과를 기대값으로 고정해 고치지 않았다. 숫자(#3)처럼 원문 유지로 바꿀지 정한다
- **(m3) 행 500 안의 넓은 병합 범위**(A1:XFD500, 4.8KB 파일)가 154.6초·3.8GB를 쓴다. 막으려면 `settings.upload`에 병합 칸 수 또는 열 수 상한이 필요하다. → KAN-77·KAN-79(11/03)에서 파일 전체 병합 칸 수 합계 상한 `upload.max_merged_cells: 250000`(열기 전 검사)으로 반영했다
- **(m4) 처리 현황의 상태별 칩**은 계약(DocumentPage)에 상태별 개수가 없어 쪽이 나뉘면 '이 쪽 기준' 안내만 한다. 정확한 수가 필요하면 계약에 상태별 개수를 더한다
- **(m5) 재개 값을 쓰기 전에 실패한 라운드는 웹에서 다시 결정할 수 없다**(같은 라운드 api_action이 failed로 남아 같은 종류 200·다른 종류 409 ACTION_EXISTS, CLI resume만 됨). 기존 문제이고 PRD #web-api A-06 멱등 규칙(failed action_id를 다시 만들지)을 정해야 한다
- **(m6) 이미 저장된 `:SupplierPart.key`**: 유니코드 대시가 든 키와 빈 키(`X|`) 노드는 #2 뒤 조회에 쓰이지 않는다. 읽기 전용 확인: `MATCH (sp:SupplierPart)-[:OF_SUPPLIER]->(s:Supplier) RETURN s.code, sp.supplier_part_no, sp.key`를 `stores.seed.supplier_part_key(code, supplier_part_no)`와 비교한다. 다르면 재계산 대상(두 노드가 같은 새 키가 되면 사람이 판단). 11/02에 초기화한 개발 DB는 ASCII 시드뿐이라 해당 없음
- **(m7) 작은 남은 것**: A-01 폼도 starlette 기본 한도(필드 1000·파트 1MB)를 넘으면 프로젝트 형식이 아닌 400. 업로드·CLI의 협력사 품번 '-'는 운영 DB `document.supplier_part_no`에 그대로 남아 화면에 보인다(파이프라인은 '없음'으로 다룸). 메모리 큐에서 실패 기록마저 실패한 작업은 processing을 남기고 재시작 때 `fail_stale`이 정리한다. `NUMBER_WITH_UNIT`에도 같은 공백 겹침이 있으나 64자 상한 안이라 위험이 낮다
- **(m8) 정리**: 공격자 실수로 생긴 `D:\c\`(계약 사본 65개, 지워도 됨). worktree `D:\opms_wt\maint1`·`m1a`~`m1f`와 브랜치 `maint-1`·`maint-1a`~`maint-1f`(모두 test/temp에 반영됨). 나머지 정리는 '사용자 반영 대기(3차)' (f)

### 검증(maint-1, testcontainers만, 로컬 DB·.env 미사용)

unit 4164, gold 76, neo4j 191, postgres 217, load 3, web 366(typecheck·lint·build 통과), `git diff --check` 0, 커밋 표시 줄 0. 기준선(e15733a·46d7360)은 unit 4089, gold 76, neo4j 190, postgres 216, load 3, web 356.

## 3차 묶음 요약(11/02)

사용자가 11/02에 정한 여덟 가지(초기화, CLAUDE.md B안, 데모 시드 커밋, PostgreSQL 바로 도입, neosemantics 검토, 제안 그래프·웹 판단, 사이드바 스크롤, 모델 낮추기)를 슈퍼바이저(opms-56)가 설계서 → 교차 검토(25·db) → worktree 병렬 구현 → 단위별 diff 검토 → 마무리 교차 검토(B3-FIX-A·B3-FIX-B) 순서로 처리해 test/temp에 반영했다. 계약은 `contract_version` "5"(CR-010), 운영 DB 스키마는 Alembic HEAD `0002_job`, reconcile 검사는 13(작업 큐, CR-009)·14(웹 판단, CR-010)이 더해졌다.

### 지시와 처리

| # | 사용자 지시(11/02) | 처리 | 기록 |
| --- | --- | --- | --- |
| 1 | 개발 DB 초기화 | 사용자 지시로 슈퍼바이저가 실행. `data/neo4j`·`data/uploads`·`ops.sqlite`·`checkpoints.sqlite*`를 지우지 않고 `D:\opms_backup61102-dev-reset`로 옮긴 뒤 `ontology sync`(0.3.0) → `seed load`(3품목) → `seed load --seed-dir data/demo_seed`(12품목·협력사 4) → `reconcile` '어긋난 건 없음'. 데모 시드가 있어 이 DB의 신규 품번은 `P-00000000016`부터 | 이 절 |
| 2 | CLAUDE.md 개정 B안 | 슈퍼바이저가 문안을 고치고 사용자가 권한 화면에서 승인. 2차 묶음 문안 전부와 문안이 없던 셋(735874e), CR-011(9b274e9), CR-010 다섯 문장(9259533), CR-009 기술 스택·명령어·하지 말 것(7de339a) | 각 CR 절 |
| 3 | 데모 시드·샘플 새 품번으로 커밋 | D-h 규칙대로 `B-10236`~`B-10243`·`F-2002`~`F-2005` → `P-00000000004`~`P-00000000015`, 샘플 파일 이름 6개 변경, `data/samples/README.md`에 대응표(fba86a7). git 밖 원본은 `D:\opms_backup61102-untracked-samples` | 'CR-001 품번 체계' D-h |
| 4 | PostgreSQL 바로 도입(compose로 neo4j와 함께) | CR-009(M1 운영 DB·M2 체크포인터·M3 영속 작업 큐). compose `postgres`·`postgres-eval`, 의존성 다섯(M0 승인). M4 다중 프로세스·M5 outbox는 밖 | 'CR-009' 절, `docs/changes/CR-009-postgresql.md` |
| 5 | neosemantics(n10s) 검토 | **도입하지 않는다**(아래 'n10s 검토') | 이 절 |
| 6 | 제안 온톨로지를 그래프로 보고 웹에서 등록 판단 | CR-010(A-33~A-35, 서버 계산 그래프 + 직접 그린 SVG, accepted·declined, 판단 기록 표, 공용 검토자 이름 입력) | 'CR-010' 절 |
| 7 | 사이드바를 내리면서 보기 | BUG-005(메뉴 영역만 따로 스크롤, 얇은 막대) | `docs/changes/BUG-005-sidebar-scroll.md` |
| 8 | 모델을 Terra나 Luna로 | CR-011: 기본 `openai:gpt-6.1-terra`(Sol 단가의 1/2). 'GPT-6.1 Luna'는 공식 문서에 없어 GPT-6 Luna는 평가 후보로만 | D23, `docs/changes/CR-011-llm-model.md` |
| — | (교차 검토에서) | BUG-006: Host·쓰기 Origin·본문 형식 검사(DNS rebinding 방어). 뒤에 load 테스트 회귀(테스트 Host 허용 패치 범위)를 고침 | `docs/changes/BUG-006-host-and-csrf-guard.md` |
| — | (마무리 검토) | B3-FIX-A(CR-010: 덮어 그리기 순환 500 등), B3-FIX-B(CR-009: 회수 작업이 남의 processing에 들어가는 경합 등) | 각 설계서 '구현 중 달라진 점' |

### n10s 검토(11/02)

- **결론**: 도입하지 않는다. CLAUDE.md의 'Neo4j 플러그인 없음'을 그대로 둔다(7de339a에 이유 한 줄).
- **사실(11/02 확인)**: Neo4j 5.26용 릴리스는 `neosemantics-5.26.0.jar`(2025-09-02) 하나이고 jackson 2.18.0을 묶어 Neo4j 시작 실패 보고(#343)가 있다. 고친 5.26.1은 미배포. 2025.06.1은 Neo4j 2025.06.2 대상. Neo4j Labs 프로젝트로 '운영·준운영 환경용이 아님' 고지(2026-10-09). Apache-2.0
- **시험(임시 컨테이너)**: `n10s.rdf.export.cypher`는 내부 노드 id IRI를 내 표준 OWL·SKOS가 아니다. `n10s.onto.import`는 `code` 없는 `:Class`를 만들어 sync가 지우지 못한다. SHACL은 `xsd:double`을 지원하지 않고 `:Part`의 클래스가 관계라 클래스별 shape를 걸 수 없다
- **요청과의 관계**: 제안 그래프 보기는 n10s가 필요 없다(제안은 반영 전 운영 DB에만 있고, Neo4j에 넣으면 원칙 2와 sync 삭제에 걸린다). CR-010이 n10s 없이 구현했다
- **나중에 RDF가 필요하면**: `CompiledOntology`에서 파이썬으로 OWL·SKOS를 내보내는 길(rdflib 승인 필요)이 먼저다. 외부 시스템이 라이브 RDF 끝점을 요구할 때만 내보내기 전용 n10s 컨테이너를 검토한다
- 사용자가 따로 진행 중인 n10s fork 개선과는 무관하다

### 2차 묶음 미결 지적 3건(25)의 반영

| 지적 | 반영 |
| --- | --- |
| stage_review가 interrupt보다 먼저 in_review를 쓰는 틈(CLI resume claim 경합) | B2-FIX-A가 막았다(CLI resume은 그래프가 interrupt에 멈춘 뒤에만 claim). 쓰는 위치는 노드 구조상 그대로. 회수 경로의 같은 틈은 B3-FIX-B `settle`이 막는다 |
| runner.slot의 무조건 processing 쓰기 | B2-FIX-A에서 제거 |
| 워터마크가 커밋 순서 id라는 전제(PostgreSQL 시퀀스) | CR-009 G7: 쓰기는 advisory 잠금 하나로 직렬화돼 id 발급 순서 = 커밋 순서 |

### 사용자 반영 대기(3차)

남은 것: (a)·(b)·(e)·(f). (c)·(d)는 11/02에 처리했다.

- **(a) Terra 품질 확인**: `.env`에 `OPENAI_API_KEY`·`LANGSMITH_API_KEY`를 넣고 `uv run registry eval prepare` → `uv run python eval/run_eval.py --split smoke --repetitions 3`(기본 Terra). 수용 기준과 Sol 기준선은 D23·CR-011. 결과를 D23의 '실측(11/xx, Terra)'에 적는다. 안 되면 `.env`에 `LLM_MODEL=openai:gpt-6.1-sol`
- **(b) 브라우저 확인**: 2차 묶음 (c) 목록 + BUG-005(작은 창 높이·접힌 레일), BUG-006(개발 화면 흐름, Swagger 'Try it out', 다른 포트의 페이지에서 쓰기 요청이 403), CR-010(제안 목록 → 그래프·표·키보드 → 판단·검토자 이름, 검토 화면 모든 조치가 입력한 이름으로 기록)
- **(c) 운영 DB를 PostgreSQL로 전환 — 11/02 처리(사용자 지시로 슈퍼바이저 실행)**: 서버·CLI가 꺼진 것을 확인 → `.env`의 `DATABASE_URL`을 `.env.example`의 PostgreSQL 줄로 바꾸고 **비밀번호 줄 아래로 옮김**(`${POSTGRES_PASSWORD}`는 python-dotenv가 위에서부터 채우므로 앞에 있으면 빈 값이 된다) → `migrate schema --apply`(0001_baseline → 0002_job, 표지 `registry_ops_marker`, 체크포인터 개정 9) → `migrate ops-db --from sqlite:///data/ops.sqlite --apply`(14표 모두 0행, 행 수·SHA-256 검증 통과) → `data/checkpoints.sqlite`는 0바이트라 `migrate checkpoints`를 건너뜀(돌리면 '체크포인트 파일이 아니다' 종료 코드 2) → `migrate reservations`·`parts`·`review-payloads`·`review-queue`·`sources` dry run 모두 0건 → `ping` ok(로캘 builtin `C.UTF-8`, HEAD `0002_job`) → `reconcile` '어긋난 건 없음' → API를 잠깐 띄워 `/api/health` ok 확인 뒤 끔. 되돌리기는 `.env`에 남긴 주석대로 `DATABASE_URL=sqlite:///data/ops.sqlite`(SQLite 파일은 읽기 전용으로만 열었다). 단위·gold 테스트는 `.env`와 무관하게 SQLite다(전환 뒤 다시 돌려 통과)
- **(d) 평가 PostgreSQL 실제 확인 — 11/02 처리**: `.env`에 `EVAL_DATABASE_URL`(5433, `registry_eval`) → `registry eval prepare`(평가 Neo4j 노드 91개 삭제 뒤 온톨로지 0.3.0·시드 3품목, 평가 PostgreSQL 0002_job·`registry_eval_marker`). 앞뒤로 운영 PostgreSQL 20표(public·langgraph)의 정확한 행 수와 운영 Neo4j `:Part` 15개가 같았다
- **(e) 운영 배포 때**: `settings.yaml` `api.request_guard.allowed_origins`를 `[]`로(5173은 개발 전용)
- **(f) 정리**: `D:\opms_backup\`(초기화·샘플 백업), `D:\opms_wt\`(작업 폴더·메모·검토 기록), `D:\ernest_hemingway_OPMS_wt\`

## CR-009 PostgreSQL 도입: 운영 DB·체크포인터·영속 작업 큐 (11/02)

상세 설계와 근거는 [`docs/changes/CR-009-postgresql.md`](changes/CR-009-postgresql.md)(v2.1 승인, 결정 G1~G43)다. 원문(사용자, 11/02)은 "postgresql은 바로가자. neo4j 띄울 때 도커로 같이 띄우면 될 것 같은데"이고, 의존성 승인(CR-008 M0)도 같은 날 받았다. CR-008 9.2절의 계획 M1(운영 DB)·M2(체크포인터)·M3(영속 작업 큐)을 구현 설계로 바꿔 넣었고, M4(다중 프로세스)·M5(ERP·MES outbox)는 이음매만 남겼다. 교차 검토 두 차례(25·db, v2·v2.1)를 슈퍼바이저가 권고대로 반영하라고 결정했다.

구현은 3차 묶음에서 test/temp 위에 단위로 나눠 했다: C9-U0(의존성·compose·설정·`dburl`·테스트 골격, 단독 먼저) → C9-U1(운영 DB M1: 이름 규칙·PostgreSQL 엔진·Alembic 기준 개정·`migrate schema`·`ping`) → C9-U2(체크포인터 M2) → C9-U3(작업 큐 M3) ‖ C9-U4(이전 도구) ‖ C9-U5(평가·Studio·문서). 단위마다 db 검토를 받았다(`C9-U1-review-db.md`·`C9-U2-review-db.md`, 결함 없음, 권고는 다음 단위가 반영). 계약은 바뀌지 않았다(`contract_version` "5"는 CR-010 몫). 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'이다.

**번호**: reconcile 검사 13 = 작업 큐(CR-009, 확정), 14 = CR-010. 새 API는 없다.

### 결정 요약

출처: **설계** = 설계서 v2.1. **구현** = 구현 중 바꾼 것(설계서 '구현 중 달라진 점'). U3(작업 큐)의 구현 출처는 C9-U3이 채웠다. U4(이전 도구)의 구현 출처와 마무리 교차 검토(25·db, `D:\opms_wt\reviews\CR-009-final-25.md`·`CR-009-final-db.md`) 반영은 B3-FIX-B가 채웠다(**B3-FIX-B**로 표시).

| # | 결정 | 출처 |
| --- | --- | --- |
| G1 | 범위는 M1·M2·M3. M4(다중 프로세스)·M5(outbox)는 넣지 않고 이음매(G37)만 남긴다 | 설계 |
| G2 | SQLite는 1급 백엔드로 남는다. `DATABASE_URL` 기본값은 SQLite, `.env.example`이 PostgreSQL URL을 준다. 단위·gold 테스트, 데모 백엔드, 평가 target 기본, Studio는 SQLite | 설계 |
| G3 | 드라이버 이름은 정확히 `sqlite`·`postgresql+psycopg`만 받는다(설정 검증기, `dburl.backend`). **서술 정정(구현)**: 설계는 '`postgresql://`는 SQLAlchemy가 psycopg2로 해석한다'고 했지만 잠긴 SQLAlchemy 2.1.6은 드라이버를 적지 않은 `postgresql://`를 psycopg(3)으로 매핑한다. 기본 드라이버가 SQLAlchemy 판에 따라 달라진다는 사실은 같으므로 '받지 않는다'는 결정은 그대로다(U0) | 설계 → 구현(서술) |
| G4 | 의존성 판(2주 이상 지난 판 중 최신): `psycopg[binary]` 3.3.6, `psycopg-pool` 3.3.3, `langgraph-checkpoint-postgres` 3.2.0, `alembic` 1.20.0, 개발 `testcontainers[neo4j,postgres]` 4.15.0. 함께 `psycopg-binary` 3.3.6·`mako` 1.4.3·`markupsafe` 3.0.4. `langgraph-checkpoint-sqlite` 3.1.2는 남긴다 | 설계(사용자 승인 11/02) |
| G5 | Compose `postgres`·`postgres-eval`(`postgres:18.4-bookworm`, `127.0.0.1:5432`·`5433`, 이름 있는 볼륨 `registry-postgres`·`registry-postgres-eval`, builtin `C.UTF-8` initdb, `pg_isready`, 비밀번호 `:?` 필수 변수) | 설계 |
| G6 | 운영 DB와 체크포인터는 같은 데이터베이스의 다른 스키마(`public`·`langgraph`). `langgraph`는 Alembic이 아니라 `schema.py`가 만든다 | 설계 |
| G7 | 쓰기 직렬 = 쓰기 세션 첫 문장 `pg_advisory_xact_lock(OPS_WRITE_LOCK_KEY)`, 격리는 READ COMMITTED여야 한다(REPEATABLE READ면 잠금 전 스냅샷으로 옛 값을 쓴다) | 설계 |
| G8 | 읽기 = REPEATABLE READ READ ONLY(한 읽기 세션 = 한 스냅샷), 문장 검사에 `SHOW` 허용 | 설계 |
| G9 | 연결 옵션 묶음 셋(`dburl`): ⓐ 운영(`search_path=public` + 시한 셋 + `application_name`) ⓑ 체크포인터 실행(`search_path=langgraph` + 같은 시한) ⓒ setup(`search_path=langgraph` + `lock_timeout`만). 긴 명령은 `registry-migrate` 연결에서 `SET LOCAL`로 statement·idle 시한만 푼다. **구현**: psycopg 연결 문자열은 `dburl.psycopg_conninfo(url, connect_args)` 하나가 만들고, URL 질의에 `options`·`application_name`이 있으면 거부한다(설정이 정한다), 같은 질의 키가 여러 번 나와도 거부(U0) | 설계 → 구현 |
| G10 | 풀: 서버 5 + overflow 10, CLI `cli_pool_size` 2(overflow 0), `pool_timeout_seconds` 10, 체크포인터 풀 2. 조립 함수 `context.ops_repo(settings, server=)` 하나. API 수명 주기만 `server=True`(registry-api), CLI는 registry-cli(U1 검토 R1, U2) | 설계 |
| G11 | PostgreSQL 스키마는 Alembic만(기준 개정 `0001_baseline` = 지금 모델 그대로, 방언 분기 없음, SQLite는 batch 모드), SQLite는 지금 방식. 엔진은 HEAD·로캘만 확인(`SchemaOutdated`). 어긋남 검사(`alembic check`)를 SQLite·PostgreSQL 둘에서. **구현**: 기준 개정에 CR-010 표가 들어가 표 13개(G41). 개정 템플릿 `migrations/script.py.mako`를 더했다(작성 규칙을 머리 주석에). `SchemaOutdated`가 나도 엔진 실패를 기억하지 않아 다음 접근이 다시 확인한다(U1 검토 사소 1, U2가 그대로 둠) | 설계 → 구현 |
| G12 | 열 형 그대로(JSON은 `json`, 시각은 ISO 문자열, `new_part_event.id`는 `SERIAL` CACHE 1) | 설계 |
| G13 | 외래 키는 그대로, PostgreSQL만 강제한다. `test_ops_contract_pg.py`가 운영 DB 계약 테스트를 PostgreSQL로 다시 돈다. 부모를 지우는 쓰기는 자식부터. **구현**: 검토 건 없이 payload만 쓰는 Studio 전용 경로 테스트 하나는 PostgreSQL 재실행에서 사유와 함께 뺐다(외래 키로 거부되는 것이 맞다, G33) | 설계 → 구현 |
| G14 | 정렬은 바이트 순서(builtin `C.UTF-8`). NULL 정렬 규칙(새 쿼리는 NOT NULL 키 또는 `nulls_first/last`). **구현**: `migrate schema --apply`도 로캘이 다르면 개정을 적용하지 않고 거부한다(엔진·ping만이 아니라, U1) | 설계 → 구현 |
| G15 | NUL·길이 초과는 조용히 고치지 않고 `DataError`로 실패(노드 오류면 재시도 없이 failed). 업로드 단계 거절은 F9 | 설계 |
| G16 | 표시 번호 발급 코드는 그대로(G7 아래 같은 결과) | 설계 |
| G17 | 방언을 보는 곳은 `dburl.py`·`schema.py`·`context.py`·`SqlOpsRepo._create_engines`뿐(정적 검사). 개정 파일은 방언을 보지 않는다 | 설계 |
| G18 | 체크포인터를 여는 곳은 `context.open_graph_at(location)` 하나. `Path`면 SqliteSaver, `PgCheckpointLocation`이면 PostgresSaver. 위치는 운영 DB를 따른다. **구현**: `PgCheckpointLocation`에 `timeout_seconds`(풀 대기·처음 열기 시한 = `pool_timeout_seconds`)와 `shown`(가린 URL, 메시지용)을 더했다. `conninfo`는 `repr=False`. 저장기 생성 위치 정적 검사(`SAVER_PLACES`)에 `schema.py`(setup 연결의 `PostgresSaver`만)와 U4의 `checkpoint_migration.py`를 허용했다(U2) | 설계 → 구현 |
| G19 | PostgresSaver는 psycopg 풀(`autocommit`·`prepare_threshold=0`·`dict_row`) + 저장기 잠금 하나를 작업 스레드가 같이 쓴다. `setup()`은 `migrate schema --apply`에서만, 별도 setup 연결에서, 뒤에 `indisvalid` 확인. 앱은 개정만 확인. **구현**: 잠금 회귀 테스트는 라이브러리 소스를 읽지 않고 `ConnectionPool`을 상속한 기록 풀로 '연결을 빌릴 때 저장기 잠금을 쥐고 있었는가'를 본다(U2). setup은 세션 advisory 잠금(`CHECKPOINTER_SETUP_LOCK_KEY`, 운영 쓰기 잠금과 다른 키, 시도만) 아래에서만 돌고 `CREATE SCHEMA`도 그 안으로 옮겼다. 잠금을 못 쥐면 setup을 건너뛰고 문제로 보고한다. `open_graph_at`은 INVALID 인덱스를 경고 로그 한 줄로 알린다(U2 검토 R1·사소 2, U5) | 설계 → 구현 |
| G20~G23 | `SqlJobQueue`가 `JobQueue`를 구현(`durable`, `assert_held`, `done(abandoned=)`, `Job.job_id`·`attempt`), 대기열은 조립 지점에서 방언으로 고른다(`Backend.make_queue`), 넣기는 두 트랜잭션(진입 → 작업 행), 꺼내기는 `FOR UPDATE SKIP LOCKED` + 부분 고유 인덱스로 검토 건별 직렬. **구현**: 중립 위치 `registry/jobs.py`(`PIPELINE_KINDS`·`RESUME_KINDS`도 여기, `api/job_queue.py`·`api/runner.py`는 다시 내보내기), `stores/job_store.py`(`SqlJobQueue`·`SqlJobAudit`·`fail_orphans`·`supersede_for_cli`), 행 모델 `ops_repo.JobRow`, 개정 `0002_job`. 선택은 `context.uses_durable_queue`(운영 백엔드 + PostgreSQL)이고 `Backend.make_queue`·`Backend.jobs`는 기본값(메모리 큐·None)이 있다. `created_at`은 벽시계가 같거나 뒤로 가도 넣은 순서가 지켜지게 인스턴스 안에서 마이크로초씩 민다(Windows 시계 해상도). 하트비트 스레드는 처음 `take(block=True)`(작업 스레드 모드)에서 띄우고 동기 모드는 부르는 쪽이 `beat()`를 부른다 | 설계 → 구현 |
| G24·G25 | 임대·하트비트·자기 펜싱(인스턴스 ULID가 든 `claimed_by`, 경과 = max(단조, 벽시계), 여유 `safety_seconds`, 하트비트 예외는 그 회차 실패), 회수는 다른 인스턴스의 임대 만료 행만, 다음 상태는 `job_recovery.next_state` 하나(상한이면 `failed(lease_expired)`). **구현**: 자기 작업의 마지막 하트비트 성공 뒤 경과가 `lease_seconds` 이상이면 하트비트가 갱신하지 않고 '잃음'으로만 표시한다(절전 뒤 깨어남). 노드 경계(펜스)에서 직전 노드가 `node_budget`을 넘었으면 경고 로그. 상한 실패 정리의 검토 건 `failed_reason`은 `job_attempts_exhausted`, `api_action` error도 같은 값, 제안은 `failed(server_restarted)`. 회수된 propose는 다시 돌리지 않고 queued·running → `failed(server_restarted)`. **B3-FIX-B**: ① `done()`의 쓰기가 DB 오류면 그 행을 '끝내는 중'으로 쥔 채 두고 하트비트 회차마다 다시 쓴다(써지거나 펜스에 지면 놓는다. 그동안 그 행은 하트비트를 갱신하지 않고 같은 검토 건의 다음 작업은 꺼내지 않는다, 25 D1 ②) ② 상한 실패의 결과 정리를 커밋 뒤가 아니라 **회수·포기와 같은 쓰기 세션**의 문장으로 하고, 검토 건 processing → failed는 그 검토 건에 다른 살아 있는 파이프라인 작업 행이 없을 때만 한다(커밋 뒤 정리는 그 틈에 CLI가 잡은 processing을 덮을 수 있었다, 25 S1). 정리 쓰기가 실패하면 회수도 롤백되고 다음 꺼내기가 다시 한다(검사 13은 '임대가 끝난 running'으로 본다) ③ 펜스의 DB 소유 읽기 자체가 실패하면(연결 끊김·시한) LeaseLost가 아니라 시간 조건만으로 판정한다(실패 기록 앞 펜스가 DB 오류로 `_record_failed`를 건너뛰어 processing이 남지 않게, db R1) ④ 꺼내기의 사전 검사가 '꺼낼 수 있는 queued'(같은 검토 건이 running이 아닌 것, `_claim`과 같은 조건 `_ready`)만 본다(db 사소 1) ⑤ 작업 스레드 모드의 꺼내기 DB 오류는 스레드를 죽이지 않고 다음 폴링에 다시 한다 | 설계 → 구현 |
| G26·G27·G28 | 닫기는 남은 queued를 다음 시작으로 넘긴다. 영속 큐면 시작 정리가 `fail_stale`을 부르지 않고 살아 있는 작업 행이 없는 제안·`api_action`만 실패로. 검사 12는 '살아 있는 작업 행 없음' 하나(`job_store.is_live`), 검사 13(작업 큐), `retry --from-processing`은 queued·만료 running만 `failed(superseded_by_cli)`로 넘겨받는다(`job_store.supersede_for_cli`). 작업 행은 지우지 않는다. **구현**: 시작 정리는 `context.clean_up_at_start(backend, queue)`(메모리 큐 `fail_stale`, 영속 큐 `job_store.fail_orphans`: 쓰기 세션 하나에서 다시 판정해 바꾼다, 고아 `api_action` error는 `server_restarted`). 검사 12·넘겨받기는 파이프라인 작업 행만 본다(propose 작업 행 제외). 검사 13은 임대가 끝난 running·정리가 빠진 상한 실패·작업 행 없는 진행 중 제안·`api_action`을 어긋남으로, queued 수·상한 실패 누계를 정보로 센다. 넘겨받기의 claim은 같은 세션의 `ops_repo._claim`(→ `_transition`), 펜스 `attempts`가 어긋나면 `ServerBusy(None)`로 claim까지 롤백. **B3-FIX-B**: 영속 큐면 CLI의 **모든** 파이프라인 진입(`resume`의 `claim_resume`, `retry`, `retry --from-processing`. `run`은 새 검토 건이라 빼고)이 `supersede_for_cli` 규칙을 쓴다(`cli._durable_claim`, `service.claim_resume(claim=…)`): 신선한 running → 거부, queued·만료 running → 넘겨받은 뒤 claim. 그러면 CLI가 쥔 processing 아래에 재시작이 회수할 행이 남지 않는다(25 D1). `ServerBusy`는 사유 셋 `running`(임대가 살아 있음)·`retaken`(넘겨받는 사이 서버가 다시 꺼냄, 옛 `ServerBusy(None)`)·`alive`(만료 running을 쥔 서버 프로세스가 다른 작업의 하트비트를 임대 안에 씀: 노드가 멈춘 채 살아 있음, 25 R2)이고 CLI가 사유별 다음 행동을 보인다(25 S2). CLI의 영속 큐 판정은 CLI가 연 context의 설정으로 한다 | 설계 → 구현 |
| G29 | `registry migrate schema [--apply]`: 첫 줄 '서버·CLI를 끄고 실행한다…', ① Alembic → ② 체크포인터 setup → ③ 표지 표. `MIGRATE_ORDER` 맨 앞. `registry ping`이 운영 DB를 점검(연결·HEAD·로캘·체크포인터 개정·INVALID 인덱스·표지 표). **구현**: ①의 첫 트랜잭션이 로캘과 함께 **다른 표지 표**를 먼저 보고, 있으면 개정도 적용하지 않는다(표지 표 둘은 한 DB에 함께 있을 수 없다, U1 검토 R2). 둘째 줄에 'setup의 `lock_timeout`이 CREATE INDEX CONCURRENTLY 대기에도 걸려 서버를 켠 채면 INVALID가 남을 수 있다'를 안내한다(U2 검토 사소 1, U5) | 설계 → 구현 |
| G30·G31 | `migrate ops-db --from <SQLite URL>`(대상 HEAD·운영 표지·빈 운영 표, 사전 검사, 시퀀스 맞춤, 한 트랜잭션)과 `migrate checkpoints --from <경로>`(thread마다 끝까지 읽어 옮김, 부분 이전 보고·거부). 서버는 두 이전 명령을 모두 마친 뒤 켠다. **구현**(U4): 낡은 원본(이 코드가 아직 열지 않은 SQLite 파일)의 없는 표는 0행, 없는 널 허용 열은 NULL로 옮긴다(없는 NOT NULL 열·모델 밖 열·행이 있는 모델 밖 표는 거부). JSON 열은 원문을 읽어 SQL NULL과 JSON null을 구분한다. 고아 검사는 모델의 **모든** 외래 키(CR-010 판단 기록 `ontology_proposal_decision` → `ontology_proposal` 포함). 정수 자동 증가 키마다 `setval`. checkpoints 비교 값은 체크포인트 목록(ns·id·부모·쓰기 수)과 `get_state`의 values·next·interrupts. 대상에 운영 표지(`registry_ops_marker`)가 있어야 한다(checkpoints도). 원본 SQLite는 `mode=ro`. DB 오류는 종료 코드 1, 인자 오류는 2. **B3-FIX-B**: checkpoints 원본의 `SqliteSaver.setup()`(WAL 전환·CREATE·task_path 열 더하기)을 돌리지 않는다(읽기 전용 연결에서 WAL이 아닌 백업 사본·task_path 없는 옛 파일이 실패했다, db R2). ops-db dry run이 JSON의 `NaN`·`Infinity`를 '읽을 수 없는 JSON'으로 보고하고(db R3), JSON 문자열 안의 NUL은 참고로 건수·키를 보인다(PostgreSQL json은 받는다, db 사소 2). checkpoints는 원본 체크포인트를 모두 갖고 더 진행한 대상 thread를 '대상이 앞섬'으로 따로 보이고 부분 이전으로 세지 않는다(db 사소 3) | 설계 → 구현 |
| G32 | 평가 PostgreSQL(`EVAL_DATABASE_URL`). `eval prepare`는 ① PostgreSQL이고 운영 URL과 다르며(보조) ② 운영 표지가 없고 ③ 평가 표지가 있거나 빈 DB일 때만 그 DB 안에서 비운다(`DROP SCHEMA langgraph/public CASCADE` → `CREATE SCHEMA public` → `schema.apply(marker=평가 표지)`). 평가 target 기본은 임시 SQLite, `run_eval.py --ops-db eval`이면 평가 PostgreSQL. **구현**: 거부 판단(①②③)을 Neo4j 평가 DB를 비우기 **전에** 읽기만으로 먼저 하고(거부면 Neo4j도 건드리지 않는다), 비우는 트랜잭션 안(쓰기 잠금 아래)에서 ②③을 다시 본다. 운영 표지는 어느 스키마에 있어도 막는다. 평가 표지를 비우기와 같은 트랜잭션에서 다시 만든다(뒤의 apply가 실패해도 다음 prepare가 막히지 않게). `--ops-db`는 `temp`(기본)·`eval` 두 값이고, `eval`은 시작할 때 평가 표지·운영 표지 없음·HEAD를 확인한다(U5). **B3-FIX-B**: `--ops-db eval`의 확인(`eval_ops_db.check`)도 prepare와 같은 URL 비교를 먼저 한다(db R5). Neo4j 평가 DB를 비운 뒤 평가 PostgreSQL이 거부되거나 개정 적용에 문제가 있으면 '평가 DB 둘의 상태가 서로 맞지 않는다. 다시 실행하라'를 보이고 종료 코드 1(db R4. 거부 판단은 이미 Neo4j 앞의 미리 보기에서 하므로 남는 것은 잠금 안 재확인·잠금 대기 시한뿐이다. PostgreSQL 비우기를 Neo4j 앞으로 옮기면 반대로 Neo4j 거부 때 같은 어긋남이 생겨 순서는 그대로 두었다). 보고의 삭제 표 수에서 다시 만든 평가 표지 표를 뺐다(db 사소 6) | 설계 → 구현 |
| G33 | Studio는 바꾸지 않는다(`.env.studio`의 SQLite, 머리말 주석만) | 설계 |
| G34 | PostgreSQL 테스트는 `tests/postgres/`, 마커 `postgres`, testpaths 밖, testcontainers(compose와 같은 이미지·initdb 인자), CI 작업 하나. **구현**: 픽스처는 둘로 나눴다. `empty_postgres`는 컨테이너 DB인지 확인한 뒤 스키마만 비우고, `clean_postgres`는 비운 뒤 `schema.apply`(HEAD + 운영 표지)를 돈다(설계의 'clean_postgres = 지우고 migrate 함수'를 비우기와 올리기로 나눠, 빈 DB에서 시작해야 하는 apply·plan 테스트가 쓰게 했다, U1). 사용자 compose 컨테이너와 `.env`는 읽지 않는다 | 설계 → 구현 |
| G35 | 계약 변경 없음. 운영 DB 장애는 지금처럼 500(503은 F10) | 설계 |
| G36 | 비밀 값: 출력·예외에는 `dburl.shown`만. **구현**: `Settings`의 검증 오류 메시지에 입력값을 넣지 않는다(`hide_input_in_errors=True`. DB URL·Neo4j 비밀번호가 검증 오류로 새지 않게, U0). `ping`의 오류는 첫 줄만 보이고 비밀번호가 들어 있으면 가린다 | 설계 → 구현 |
| G37 | M4·M5 이음매(`registry/jobs.py`, `claimed_by`·임대·펜싱·`SKIP LOCKED`, `job.poll_seconds`, 방언 공통 SQL) | 설계 |
| G38 | 운영 DB 쓰기 규칙에 11~16을 더한다(방언 분기 위치, 새 표·열 = 모델 + Alembic 개정 + SQLite 고정 DDL, `server_default` 규칙, NULL 정렬, JSON 열 비교 금지, 이름 63바이트) | 설계 |
| G39 | `Base`에 MetaData 이름 규칙(`pk_`·`fk_`·`uq_`·`ix_`·`ck_`). 이미 이름이 있는 것은 그대로 | 설계 |
| G40 | `server_default`는 두지 않는다(행이 있는 표에 NOT NULL 열을 더할 때만) | 설계 |
| G41 | Alembic 개정은 한 줄(head 하나). CR-010 판단 표는 기준 개정에 들어갔다(CR-010 C10-0이 먼저 모델에 더했다). `0002_job`(U3)은 기준 개정 뒤에 잇고 `migrations.HEAD = "0002_job"`. 부분 인덱스 조건은 개정 파일에 상수로 고정하고 모델 상수와 같음을 단위 테스트가 본다 | 설계 → 구현 |
| G42 | `LeaseLost`는 실패가 아니라 포기. service 실행 함수의 `fence` 인자, 실패 기록 앞에서도 펜스. **구현**: 실행기는 첫 쓰기 앞·결과 뒤 자기 쓰기 앞에도 펜스를 부르고, `Runner.execute`가 결과(`abandoned`)를 돌려 `done(job, abandoned=True)`로 잇는다. 회수된 파이프라인 작업은 `{in_review, processing} → processing` 진입에 지면 시작하지 않는다(`skipped`). **B3-FIX-B**(마무리 검토 db D1·25 D1): ① `job_recovery.plan`에 `settle`을 더했다: 회수된 start·retry인데 그래프가 이미 review interrupt에서 멈춰 있으면 다시 돌리지 않고 진입하지도 않는다. 첫 시도가 interrupt 뒤 기록 전에 죽었을 수 있으므로 `service.settle_paused`가 그 라운드 payload가 없고 검토 건이 in_review면 체크포인트의 interrupt 값으로 `record_payload`(같은 queue_group·dedupe 인자)를 하고 결과 필드를 in_review → in_review 조건부 전이로 맞춘다(25 보완의 방법 A. 방법 B '그 경우만 retry'는 진입이 필요해 같은 경합이 남고 그래프도 다시 돈다. A는 기존 기록 함수를 같은 순서로 다시 쓰고, 체크포인터 읽기는 작업 스레드에서만이라 규칙 안이다). 결과는 `settled` ② 그 밖의 회수된 파이프라인 작업의 진입은 `JobQueue.enter_recovered`(새 선언): 쓰기 세션 하나에서 펜스 → 같은 검토 건에 **자기보다 나중에 넣은 살아 있는** 파이프라인 작업이 있으면 진입하지 않음(그 작업이 다음 단계를 쥔다) → 조건부 진입. 메모리 큐는 RuntimeError(다시 꺼내지 않는다) ③ propose도 제안 행을 쓰기 앞(queued → running, 결과 전이, 실패 전이, 회수 실패)마다 펜스를 부른다. 회수 뒤 다시 요청된 새 실행의 running을 옛 작업자가 이기지 않는다(25 R1) | 설계 → 구현 |
| G43 | 운영 DB 표지 표 `registry_ops_marker`(`migrate schema --apply`가 만든다). `eval prepare`는 이 표가 있으면 무조건 거부, `migrate ops-db`는 이 표가 있어야 한다 | 설계 |

U0의 세부(설계에 없던 것): `node_budget_seconds(settings)`는 요청 시한 × 시도 수 + 시도 사이 대기의 합이고, LangGraph `RetryPolicy`가 대기마다 더하는 지터(0~1초)와 `max_interval` 상한은 넣지 않는다(LLM 밖 시간과 함께 `job.safety_seconds`가 덮는다). `SqlOpsRepo`는 PostgreSQL URL에 `pg`(settings.postgres)가 없으면 생성자가 아니라 엔진을 처음 만들 때 `ValueError`로 거부한다(조립만으로는 접속하지 않는 규칙, U1).

### 운영 순서와 처음 설치

- **처음 설치(개발자)**: `.env`에 `POSTGRES_PASSWORD`·`POSTGRES_EVAL_PASSWORD`(영숫자 권장)와 `DATABASE_URL=postgresql+psycopg://registry:${POSTGRES_PASSWORD}@127.0.0.1:5432/registry` → `docker compose up -d neo4j postgres` → `uv run registry migrate schema --apply` → `uv run registry ping` → `uv run registry ontology sync` → `uv run registry seed load` → 서버. Compose는 파일 전체의 변수를 해석하므로 `neo4j`만 띄울 때도 두 비밀번호가 `.env`에 있어야 한다
- **`DATABASE_URL`을 SQLite에서 PostgreSQL로 바꾸는 순서**: 서버·CLI를 끈다 → `.env`의 `DATABASE_URL`을 바꾼다 → `registry migrate schema --apply` → (기존 데이터를 옮기려면) `registry migrate ops-db --from sqlite:///…/data/ops.sqlite --apply` → `registry migrate checkpoints --from data/checkpoints.sqlite --apply` → `registry reconcile` → 서버를 켠다. 옮기지 않으면 PostgreSQL은 빈 운영 DB로 시작한다(Neo4j의 품목·예약과 어긋날 수 있으니 개발 DB 초기화 절차 D-g와 함께 정한다). 이 시점은 사용자 몫이다
- **평가**: `.env`에 `EVAL_DATABASE_URL`(포트 5433, `postgres-eval`)을 두면 `docker compose up -d neo4j-eval postgres-eval` → `registry eval prepare`가 평가 PostgreSQL도 준비한다. 비워 두면 지금처럼 Neo4j만
- **백업**: `docker compose exec postgres pg_dump -U registry -Fc registry > <파일>`. 이름 있는 볼륨은 `data/` 밖이라 `data/` 백업에 들어가지 않고 `docker compose down -v`로 사라진다(금지 명령)

### 업그레이드 확인

| 라이브러리 | 기대는 것 | 테스트 | 결정 |
| --- | --- | --- | --- |
| langgraph-checkpoint-postgres(3.2.0) | `PostgresSaver`의 모든 접근이 저장기 잠금(`threading.Lock`, 재진입 안 함) 안에서 풀 연결을 빌리고, `list()`는 잠금을 쥔 채 yield한다 | `tests/postgres/test_checkpointer_pg.py::test_postgres_saver_cursor_runs_under_its_lock` | G19(저장기 공유) |
| langgraph-checkpoint-postgres(3.2.0) | `MIGRATIONS`의 길이 = 체크포인터 표 개정(앱 시작 확인), `setup()`의 `CREATE INDEX CONCURRENTLY`와 스키마 한정자 없는 표 이름(`search_path`가 위치를 정한다) | `test_checkpointer_pg.py`의 표 위치·멱등·개정 확인·setup 잠금 테스트 | G19·G29 |
| alembic(1.20.0) | 개정이 SQLite에서도 돈다(batch 모드), autogenerate 비교가 모델과 같다 | `tests/unit/test_migrations.py`(SQLite `alembic check`), `tests/postgres/test_schema_pg.py` | G11·G38 |
| SQLAlchemy(2.1.6) | 드라이버를 적지 않은 `postgresql://`의 기본 드라이버(지금 psycopg) — 받지 않으므로 바뀌어도 영향 없음 | `tests/unit/test_dburl.py` | G3 |
| langgraph-checkpoint-sqlite(3.1.2) | `SqliteSaver.is_setup`을 참으로 두면 `setup()`(WAL 전환·CREATE·ALTER)을 건너뛰고, `_has_task_path`가 읽기 문장의 task_path 열 유무를 정한다(`checkpoint_migration._read_only_saver`, B3-FIX-B) | `tests/unit/test_checkpoint_migration.py`의 DELETE 저널 원본·task_path 없는 원본 테스트 | G31 |

### 남은 위험·후속(설계서 8절)

| 번호 | 항목 | 언제 |
| --- | --- | --- |
| F1 | PostgreSQL 쓰기 직렬(G7) 완화(읽고-쓰기 메서드 감사, 워터마크를 커밋 순서 값으로) | M4 전 |
| F2 | SQLite 파일 DB도 Alembic으로(기존 파일 stamp, `_ADD_*` 고정 DDL 제거). 그때 **기존 SQLite 파일의 이름 없는 제약**을 이름 규칙(G39)으로 맞춘다: 외래 키 넷(`review_task.doc_id`, `review_payload.review_id`, `ontology_proposal.review_id`, `ontology_proposal_decision.proposal_id`), 기본 키, 그리고 `ontology_proposal_decision`의 두 열 UNIQUE(`proposal_id`, `seq`. 기존 파일에서는 `sqlite_autoindex_ontology_proposal_decision_1`, 규칙 이름은 `uq_ontology_proposal_decision_proposal_id_seq`). 새로 만든 SQLite 파일은 처음부터 규칙 이름이다 | 다음 스키마 변경 때 |
| F3 | 시각 열 `timestamptz` 전환 | 비교 코드 감사 뒤 |
| F4 | SQLite `PRAGMA foreign_keys=ON`(테스트의 부모 없는 쓰기 정리) | U1이 드러낸 목록으로 |
| F5 | SQLite 운영에서도 영속 큐(선택) | 요구가 생기면 |
| F6 | 임대 시각을 DB 시계로(다중 호스트). 그때까지 임대·CLI 넘겨받기(`supersede_for_cli`)의 신선/만료 판정은 서버와 CLI가 **같은 호스트(시계 하나)** 라는 전제다(docstring·README, db R6 (a)) | M4 |
| F7 | CLI `resume`·`retry`도 작업 행(임대)으로(검사 12의 CLI 몫과 `--from-processing` 제거). B3-FIX-B로 CLI 진입이 모두 남은 작업 행을 보고 넘겨받지만, CLI 자신은 작업 행을 만들지 않는다(그래서 CLI가 쥔 processing은 검사 12에 나오고, 회수된 작업의 '나중에 넣은 작업' 확인에 보이지 않는다. 그 몫은 CLI 진입의 넘겨받기가 막는다) | M4 또는 다음 실행기 변경 |
| F8 | 이미지 `postgres:18.6-bookworm`(2026-11-09 이후) | 다음 묶음 |
| F9 | NUL이 든 md·txt 업로드 거절 | 슈퍼바이저 결정(Q6) |
| F10 | 운영 DB 장애의 503 매핑(계약) | 계약 판을 올리는 CR과 함께 |
| F11 | CR-008 F1 나머지(실패한 재개 작업을 같은 라운드에 다시 넣기) | 별도 BUG·CR |
| F12 | M4(다중 프로세스)·M5(outbox). M4에서 자기 인스턴스 회수 금지(G25 ①)와 쓰기마다 펜스 토큰 확인을 다시 본다 | 이음매(G37)로 |
| 위험 R1 | 이름 있는 볼륨은 `docker compose down -v`로 사라진다 | CLAUDE.md 금지 목록(슈퍼바이저 반영), README 백업 |
| 위험 R3 | compose가 모든 서비스의 비밀번호 변수를 요구한다(`neo4j`만 띄울 때도) | README·`.env.example` |
| 위험 R7 | PostgresSaver 잠금·`MIGRATIONS` 길이는 라이브러리 내부 구조다 | 위 '업그레이드 확인' |
| 위험 R13 | Windows에서 psycopg 풀·uvicorn `--reload` 자식 프로세스의 연결 정리 | 닫는 순서(실행기 → 그래프 → 운영 DB), CLI `_pipeline`도 끝에서 context를 닫는다(U5) |
| 위험 R14 | 노드가 시간 한도(`node_limit_seconds`)를 넘겨 하트비트가 멈춘 작업은 자기 인스턴스가 회수하지 않으므로 **서버를 다시 켤 때까지 running으로 남는다**. 검사 13이 '임대가 끝난 running'으로 보고한다(db R6 (b)) | 처치는 서버 재시작(새 인스턴스가 회수). PRD #runtime '재실행', README |
| 위험 R15 | 노드가 멈춘 채 살아 있는 서버가 **그 작업 하나만** 쥐고 있으면 CLI 넘겨받기는 살아 있음을 알 수 없어 넘겨받는다. 걸린 노드가 나중에 돌아오면 체크포인트를 한 번 쓸 수 있다(G42 ③, 25 R2). 같은 프로세스가 다른 작업의 하트비트를 쓰고 있으면 `ServerBusy(alive)`로 거부한다 | `--from-processing` 안내 '서버가 켜져 있고 이 건의 노드가 멈춘 것이면 서버를 끈 뒤'. 근본은 F7(CLI 작업 행)·M4 |
| 위험 R16 | 회수된 재개 작업이 진입하지 않을 때(`skipped`: 나중에 넣은 작업이 쥠·진입에 짐) 그 `api_action`은 바꾸지 않는다. 그 행은 작업 행이 없어 다음 시작 정리(`fail_orphans`)가 failed로 바꾸고 그때까지 검사 13이 고아로 보고한다 | 지금 그대로(B3-FIX-B 범위 밖) |
| F13 | 운영 문서: `migrate checkpoints`의 부분 이전 thread를 지우는 관리자 SQL 안내가 아직 없다(명령으로 두지 않는다). `migrate ops-db`에서 `upload_batch`의 registering은 거부 사유가 아니다(검사 10e가 보고) | 운영 문서 단위 |

## 자동 제안 요청의 중복 방지: 같은 문서의 같은 종류 후보 (11/09)

사용자 결정(11/09): 한 문서의 후보가 여러 개면(예: `bolt_nut_specs.csv` 11종류·131행) 같은 종류의 후보 여러 건이 같은 새 클래스를 따로 제안하고, 하나를 반영하면 나머지는 낡은 제안이 된다. PR #22(KAN-88 후속)가 자동 요청을 기본으로 켜면 낭비가 더 커진다. **LLM 호출을 늘리지 않고 결정적 코드로 줄인다.** 같은 종류인지는 제안이 만들어지기 전에는 알 수 없으므로 둘을 쓴다. State·계약·Protocol·스키마·settings·프롬프트는 바꾸지 않았다.

| # | 결정 | 근거 |
| --- | --- | --- |
| P1 | **R1 미룸**: 같은 문서의 다른 검토 건에 같은 `base_version`의 제안이 `queued`·`running`이면 이 후보의 자동 요청을 하지 않는다. 제안 행을 만들지 않는다 | 행이 없으니 '검토 건마다 처음 한 번'(`followup.auto_request_allowed`)을 쓰지 않는다. 별도 표지·열이 필요 없다 |
| P2 | **다시 시도**: 새 실행기 알림 `Runner.subscribe_proposal`이 제안(`propose`) 작업이 어떤 결과로 끝나든 그 검토 건 id로 부르고, `auto_propose.retry_siblings`가 같은 문서의 검토 대기·제안 없는 후보를 후보 번호순으로 보며 요청이 하나 들어가면 멈춘다. 그 제안이 끝나면 다시 이어진다 | 주기 작업(스레드·타이머)을 만들지 않고 기존 `subscribe_review`와 같은 자리를 쓴다. 한 번에 하나만 요청하므로 직렬이 된다. 실패한 제안은 덮지 않으므로 다음 후보가 이어서 요청된다 |
| P3 | **R2 덮임**: 같은 문서의 다른 검토 건에 같은 `base_version`의 제안이 `draft`·`accepted`·`approved`·`applied`로 있고 그 제안 본문(수정본 우선)의 `classes[*]` 라벨·표기가 이 후보의 자기 블록(공통 블록 제외)에서 `terms.term_in_text`로 맞으면 건너뛴다. 정규화 후 2자 미만 표기는 쓰지 않는다. 덮임을 먼저 보고 미룸을 본다 | 스냅샷이 아니라 제안 본문을 본다(아직 반영 전의 새 클래스라서). 거절(`declined`·`rejected`)·실패(`failed`·`invalid`)·`superseded`는 덮지 않는다. 건너뛴 후보는 행이 없어 처음 한 번이 그대로이므로, 덮던 제안이 거절되면 다음 알림에서 다시 요청된다 |
| P4 | 판단은 순수 함수(`proposals/dedupe.judge`)와 표 테스트다. 제안 문장(라벨)은 판정에만 쓰고 로그에 남기지 않는다(원칙 16) | 검토 건·제안 id만 로그에 있다 |
| P5 | 수동 요청(A-17)은 막지 않는다. 같은 문서에 이미 덮는 제안이 있다는 안내는 계약 필드가 필요해 하지 않았다 | 사람의 선택이다. 안내가 필요하면 계약 변경으로 따로 승인받는다 |
| P6 | 판단과 요청을 프로세스 안 잠금 하나로 묶었다(`auto_propose._REQUEST_LOCK`) | 작업 스레드 둘이 같은 문서의 후보를 동시에 보면 둘 다 '진행 중 없음'으로 읽는 틈이 생긴다. 실행기는 프로세스마다 하나다 |

남은 위험: ① 알림은 프로세스 메모리 안에서만 일어난다. 서버가 죽거나 시작 정리(`fail_stale`)가 진행 중이던 제안을 `failed`로 바꾸면 미뤄 둔 후보를 다시 시도할 알림이 없다. 그 후보는 제안이 없고 버튼이 켜진 채라 검토자가 요청하거나, 같은 문서의 다음 제안 작업이 끝날 때 이어진다 ② 표기가 안 맞는 같은 종류(제안 라벨과 사양서 표기가 다름)는 덮이지 않고 따로 요청된다 ③ 표기가 맞기만 하면 덮이므로 다른 종류가 같은 말을 쓰면 건너뛸 수 있다(수동 요청으로 풀린다) ④ 문서 단위 제안 묶기(한 번의 호출로 문서 전체의 새 클래스 제안, 출력 스키마·키 변경)는 후속이다

## CR-010 온톨로지 제안 그래프 보기와 웹 등록 판단 (11/02)

상세 설계와 근거는 [`docs/changes/CR-010-proposal-graph-review.md`](changes/CR-010-proposal-graph-review.md)(v2.1 승인, 결정 G1~G15·J1~J15·X1~X10)다. 원문(사용자, 11/02)은 "웹에서 제안받은 온톨로지를 그래프로 보고 관계를 보고 등록할지 말지 판단할 수 있게 해줘"다. CR-003은 제안을 글 목록으로만 보였고 웹 승인을 'SSO 뒤 2단계'로 미뤘다(E7). 이 CR은 제안을 지금 온톨로지 안의 관계 그래프로 보이고, 웹에서 **1차 판단**(등록 승인·반려)을 남기게 했다. 반영(YAML 쓰기·커밋·sync)은 그대로 관리자 CLI다. 이 절은 결정 요약과 운영 절차만 둔다.

구현은 3차 묶음에서 test/temp 위에 단위로 나눠 했다: C10-0(접점: 계약·상태 기계·지문·운영 DB 표·`ProposalStore` 여섯 메서드·settings) → C10-1(그래프 빌더) ‖ C10-2(API·CLI·reconcile·데모) ‖ C10-3(웹 그래프 컴포넌트) ‖ C10-4(웹 목록·판단·이름 칸) → C10-5(문서). 머지는 `0cbb1b4`(C10-0), `f826541`(C10-3), `85cd456`(C10-4), `1d31f3e`(C10-1), `6d868b0`(C10-2)이다. 계약은 `contract_version` "5"(CR-010 단독)다. 본문과 달라진 점은 설계서 끝 '구현 중 달라진 점'에 적었다. PRD에는 맨 앞 'CR-010 변경', #contract(9.1절 계약 버전 기록), #web-api(A-18·A-33~A-35 행, '온톨로지 제안 그래프·웹 판단' 문단, 목록 상한·입력 상한·CR-003 문단의 상태 수·데모), #storage(10.5절 '제안 관계 그래프'와 settings `proposal_review`), #ops-db(새 표, 상태·전이, `decided_by`, '웹 판단 기록'), #runtime(payload 이전 순서, 제안 CLI, '웹 판단 정합' 검사 14)에 반영했다. 사용자는 미결 결정을 슈퍼바이저(opms-56)에게 위임했다.

### 결정 요약

출처: **설계** = 설계서 v2.1(교차 검토 25·db 두 차례 반영, 슈퍼바이저 결정 13절). **구현** = 구현 중 바꾼 것(설계서 '구현 중 달라진 점').

| # | 결정 | 출처 |
| --- | --- | --- |
| G1·G11 | 그래프는 서버가 계산한다(순수 함수 `proposals/graph.build_graph`). 노드·간선·상태·배치 칸(`lane`·`layer`·`slot`·`order`)·검사 연결을 서버가 정하고 화면은 픽셀만 정한다. 결과는 제안 상태에 기대지 않는다. **구현**: `slot`은 이진 분수(.25 …)일 수 있다. **보완(KAN-133, 11/11 CR-010 담당 합의)**: 화면 좌표는 힘 기반 배치(d3-force)로 계산한다. 배치 칸은 서버가 계속 주고 화면은 키보드 이동(`nextFocus`)과 표 순서에만 쓴다. 계약은 그대로다 | 설계 → 구현 → KAN-133 |
| G2·G3 | 기준은 Neo4j 현재 버전이고, 검사·가상 적용은 apply와 같은 함수다(`check.check_with_virtual`, `check_proposal`은 그 첫 값으로 동작 불변). '그래프에서 본 것 = apply가 받을 것' | 설계 |
| G4·G5 | 범위는 이웃만. 상한은 배치 전에 기존 문맥(형제·체계의 기존 개념·물려받은 일반 속성)부터 `more`로 접고 새·변경·충돌·조상·목표는 자르지 않는다. **구현**: 충돌 상대 클래스는 루트까지 경로째 넣고, 간선은 두 끝이 보일 때만(제약·핵심 속성 간선은 제안 클래스의 경로·계열 루트에서만) | 설계 → 구현 |
| G6·G7·G8 | 노드 id는 `diff.Change.target` 꼴. 상태는 `new`·`changed`·`existing` + `already_present`(현재에 이미 있는 제안 코드, apply가 거부할 것을 숨기지 않는다). 검사는 `check_basis`(현재 기준)와 `check_base`(생성 때만 아는 것) | 설계 |
| G9·G10·G12 | 변경 목록은 CR-007 `compare.compare` 그대로(`OntologyChangeView`). 가상 적용 컴파일이 실패하면 덮어 그리기 모드. 노드 상세(유효 속성 표·근거 인용)는 응답 안에. **구현**: `change_view`는 `proposals/graph.py`에 한 벌 더 두고 같음을 테스트로 묶었다(`proposals`가 `api`를 import하지 않는다) | 설계 → 구현 |
| G13 | 내용 지문 `content_digest = "v1:" + sha256(정규 JSON{본문, 검사 결과, new_codes, 목표 클래스})`(`proposals/digest.py`). 캐시 키·판단 행·A-35 동시성 키·apply 경고·reconcile 14가 같은 값. **구현**: 목표 클래스 규칙 `target_of`를 `records.py`로 옮기고, 지문 v1을 문자열 리터럴로 테스트한다(C10-0 db 검토 R2) | 설계 → 구현 |
| G14·G15 | `ProposalGraphService`: LRU + 동시 계산 슬롯 + 슬롯 뒤 캐시 재확인, `codes_ever` 기준 해시당 1회, `last_basis_version()`. 그래프 모듈은 `neo4j`·`sqlalchemy`·`ontology.loader`를 import하지 않는다. **구현**: 캐시 키에 `base_version`·기준 버전을 더했고, 슬롯을 놓기 전에 캐시에 넣는다. `last_basis_version()`은 `ProposalGraphBuilder` Protocol에도 있다 | 설계 → 구현 |
| J1·J2·J3 | 새 상태 `accepted`(웹 등록 승인, 관리자 반영 대기)·`declined`(웹 반려), 상태 군 `judged`(종결 아님). 전이: 웹 `draft → accepted·declined`, `accepted ↔ declined`. CLI `apply`는 `draft·accepted → approved`(declined 거부), `reject`는 `draft·invalid·accepted·declined → rejected`, `mark-synced`는 judged도 superseded로. judged로 가는 전이는 `ProposalStore.decide`만(`transition`은 거부) | 설계 |
| J4 | 판단 기록은 새 표 `ontology_proposal_decision`(덧붙이기만), 순서는 제안별 `seq`(조건부 UPDATE가 행을 잠근 뒤 `max + 1`, `UNIQUE(proposal_id, seq)`). 제안 행의 `decided_by` 등은 CLI 전용 뜻 그대로. **구현**: 표는 Alembic 개정 0003이 아니라 CR-009 기준 개정 `0001_baseline`에 들어갔다(CR-009 G41, C10-0이 먼저 머지) | 설계 → 구현 |
| J5 | 반영 게이트는 바꾸지 않는다. apply는 draft도 받고, 마지막 웹 판단을 '(본인 확인 안 됨)'과 함께 보이며, accepted인데 지문이 다르거나 `--edited`면 경고하고 계속한다. declined만 거부 | 설계(슈퍼바이저 결정 2) |
| J6·J10 | 판단 요청은 `expected_status`·`expected_digest`(A-34가 준 값 그대로)를 동시성 키로 받는다. 같은 판단의 반복은 쓰지 않고 200 `replayed`, 그 밖의 어긋남은 409 `PROPOSAL_STATE_CHANGED`. `decide`는 트랜잭션 안에서 지문을 다시 계산해 다르면 롤백(db v2 R1) | 설계 |
| J7 | 판단 가능 여부는 서버 값(`judgement.decision_options`): accept는 draft·declined이고 현재 기준 검사 오류 없음, decline은 draft·accepted(기준 무관). 막는 이유 닫힌 코드 넷. **구현**: `check_ok`가 `None`(검사 안 함, decline 경로)이면 accept는 허용도 차단도 하지 않는다 | 설계 → 구현 |
| J8 | SSO 전 보호 장치: `proposal_review.web_decisions`(기본 **true**). false면 판단 단추가 사라지고 A-35는 403 `WEB_DECISION_DISABLED`. 기본 true는 BUG-006의 Host·Origin·본문 형식 검사가 전제다(C10-5에서 근거에 한 줄 더함) | 설계(슈퍼바이저 결정 5) |
| J9 | 이름 입력은 공용 컴포넌트(`ReviewerNameField`·`reviewerName.ts`, 브라우저 저장소 `kplm.reviewer`)이고 상수 `REVIEWER = '검토자'`를 지웠다. 제안 판단과 검토 화면의 모든 재개·제안 요청이 입력한 이름을 보낸다. 이름은 본인 확인을 하지 않는다(아래 '이름 입력') | 설계(슈퍼바이저 결정 4) |
| J11·J12·J13 | CLI와의 경합은 기존 조건부 전이·원복(E38)으로 푼다. 반영 절차는 그대로(apply → 커밋 → gold·eval → PR·머지 → sync → mark-synced). accepted에서 온 superseded는 `human_approved`가 아니다 | 설계 |
| J14·J15 | declined 뒤 같은 키 재요청은 declined 행을 돌려주고 화면이 고정 안내를 보인다. 판단 이력의 '지금 유효'(`current`)는 서버가 정한다 | 설계 |
| X1·X2 | 새 API 셋: A-33 목록, A-34 그래프·판단 상태·지문, A-35 판단(응답에 그래프 없음, 화면이 A-34를 다시 읽는다). **구현**: `last_decision`은 A-18뿐 아니라 A-17(같은 키 200)·A-04(`DraftView.ontology_proposal`)에도 실린다 | 설계 → 구현 |
| X3 | 온톨로지 읽기 예외 → 응답 매핑을 `api/ontology_errors.py` 한 곳으로(CR-007 경로와 같이 씀, Neo4j 일시 오류도 503). **구현**: 새 409 `PROPOSAL_BODY_INVALID`(저장된 본문이 정규형이 아님, 원문은 로그에만) | 설계 → 구현 |
| X4·X5·X6 | 화면 `/ontology/proposals`·`/ontology/proposals/:proposalId`, 사이드바 '온톨로지 제안'(배지 없음). 새 UI 라이브러리 없이 직접 그린 SVG, 키보드·표 보기, 신뢰할 수 없는 문자열은 텍스트로만. **구현**: '전체' 칩은 서버 기본 상태(draft·invalid·accepted·declined), 그래프 링크는 본문 없는 상태에서 숨김, 덮어 그리기·상한 띠는 그래프 컴포넌트가 그린다. **보완(KAN-133)**: 좌표 계산에 d3-force(KAN-128에서 승인, UI 라이브러리 아님)를 쓴다. 검토 화면 제안 카드에도 같은 그래프를 그린다 | 설계 → 구현 → KAN-133 |
| X7 | `CONTRACT_VERSION` "5"(CR-010 단독). 저장 payload는 버전 값만 | 설계 |
| X8 | 데모: `GoldLibrary(extra=…)`가 데모 전용 짝 `data/demo/proposals/`(너트 픽스처 사본)를 읽어 제안 → 그래프 → accepted까지. 데모 판단은 서버를 끄면 사라진다(`decision.demo`, `data/demo/README.md`) | 설계 |
| X9 | reconcile 검사 14(보고만): ① 판단 없는 judged·도착 상태 불일치 ② 닫힌 값·짝 오류 ③ 판단 뒤 내용이 바뀐 accepted ④ accepted 대기(정보). **구현**: 집합 질의 둘, 종류 `orphan`(부모 없는 판단 행, ②), 판이 다른 지문은 `other_digest_version`으로 세기만 | 설계 → 구현 |
| X10 | 목록은 `ProposalStore.page`가 한 읽기 세션에서 (요약 행, 총수, 마지막 판단)을 주고 `llm_output`을 읽지 않는다. **구현**: 요약 행에 `content_digest`, 목표 클래스는 `target_of` 규칙 | 설계 → 구현 |

### 이름 입력(메모 '1차는 이름 입력 + 브라우저 저장'의 구현)

- 로그인이 없다(T7). 웹 요청의 `reviewer`는 화면의 공용 이름 칸에 입력한 값이고, 서버는 `Reviewer` 형식(1~200자, 금지 문자)만 본다. 그 이름이 실제 그 사람인지는 아무도 확인하지 않는다
- 그래서 판단 기록의 이름은 감사 참고값이다. 칸 아래 고정 안내('브라우저에 기억합니다 · 본인 확인 안 됨'), 판단 이력의 작은 표기, CLI `list`·`show`·`apply` 출력의 '(본인 확인 안 됨)'이 같은 사실을 보인다
- 온톨로지 반영의 승인 주체는 그대로 OS 사용자 + git 작성자(CLI `apply`)다(CR-003 E7 보완). SSO가 정해지면 판단자를 인증된 사용자로 바꾸고 `web_decisions` 기본값과 apply 게이트를 다시 판단한다(설계서 F1)

### 운영 절차: 웹 판단 → 반영

1. **판단(검토자, 웹)**: 검토 화면의 '관계 그래프로 보기' 또는 사이드바 '온톨로지 제안'에서 그래프·변경 목록·검사 결과를 보고 '등록 승인'(accepted) 또는 '반려'(declined, 메모 필수). 판단은 아무것도 반영하지 않는다
2. **대기열 확인(관리자)**: `uv run registry ontology proposal list --status accepted`(줄 끝에 마지막 웹 판단) → `show <id>`(판단 이력과 지문 일치 여부). `uv run registry reconcile`도 accepted 대기 수를 정보로 보인다
3. **반영**: 지금 절차 그대로 `apply <id>` → 브랜치에 커밋 → `uv run pytest -q tests/gold` → `uv run registry eval prepare` → `uv run python eval/run_eval.py --split smoke` → PR·머지 → `uv run registry ontology sync`(성공하면 mark-synced가 돌아 applied). apply가 '웹 판단과 다른 내용'·'`--edited`' 경고를 내면 관리자가 확인하고 진행한다
4. **declined**: 반려를 확정하려면 `reject <id> --reason 사유`, 반영하려면 웹에서 accept로 바꾼 뒤 apply(apply는 declined를 거부한다)
5. **정합**: reconcile 검사 14가 판단 기록의 어긋남을 보고만 한다. 고치지 않는다

### 계약 버전 4 → 5와 저장 payload

- 상태 Literal 둘에 `accepted`·`declined`, 판단·그래프·목록 모델과 `OntologyProposalView.last_decision`(응답 스키마에서 필수)을 더했다. 저장되는 `ReviewPayload`의 필드는 그대로다(E24 방식). v4 payload는 버전 값만 바꾸면 v5로 검증된다(`tests/fixtures/contracts_v4/`)
- 배포 순서: 코드 배포 → `registry migrate review-payloads --apply` → 웹 사용. 그 사이 열린 검토 화면은 A-04 409 `PAYLOAD_OUTDATED`. CR-009 데이터 이전과 같은 배포면 데이터 이전(CR-009) → payload 이전 → `registry reconcile`
- 웹 `products.ts` 머리 주석의 다음 계약 버전은 "6"이다

### CLAUDE.md 문장(설계서 7절)

설계서 7절의 다섯 문장(원칙 3·16, '하지 말 것' 두 줄, '명령어' 제안 줄)은 3차 묶음 지침에 따라 슈퍼바이저가 반영한다. 문서 단위(C10-5)는 CLAUDE.md를 고치지 않았다. 설계서 9절 C10-5 행의 '사용자 반영 대기로 DECISIONS에'는 이 지침으로 바뀌었다.

### 남은 위험·후속(설계서 11·12절과 구현)

| 항목 | 언제 |
| --- | --- |
| F1 SSO 뒤 판단자 = 인증된 사용자, 역할 검사, `web_decisions` 기본값·apply 게이트(accepted 필수) 재판단 | SSO 결정 뒤 |
| F3 CLI apply·reject도 판단 표에 `channel=cli` 행(제안 행 조건부 UPDATE 뒤 같은 트랜잭션에서 seq) | 후속 |
| F4 웹 승인 출신 superseded를 `human_approved`에 넣을지 | 요구가 생기면 |
| F5 버전 비교 화면(A-32)에 같은 그래프 컴포넌트 | 후속 |
| F6 큰 온톨로지에서 그래프 계산을 실행기 작업으로, 결과를 운영 DB에 캐시 | 규모가 커지면 |
| F7 웹에서 관리자 수정본 편집 | 2단계(CR-003) |
| F8 n10s 채택 시 내보내기(설계서 8절) | n10s 결정 뒤 |
| F9 `ontology_proposal(status, requested_at)` 복합 인덱스 | 규모가 생기면 |
| CR-009 U4 `migrate ops-db`의 고아 검사에 `ontology_proposal_decision`(부모 `ontology_proposal`)을 넣는다 | CR-009 U4 |
| CR-009 F2(SQLite도 Alembic) 때 기존 SQLite 개발 파일의 이름 없는 고유 제약(`sqlite_autoindex_ontology_proposal_decision_1`)을 이름 규칙으로 맞춘다 | CR-009 F2(목록은 CR-009 절 '남은 위험·후속') |
| `contracts.py`의 `GraphNodeView.slot` 주석('정수 또는 .5')을 '이진 분수'로 고친다(주석뿐, 스키마 변화 없음. 계약 파일이라 다음 계약 변경 때 함께) | 다음 계약 변경 |
| A-34의 상태·이력 두 읽기 세션(표시만의 차이, 받아들임). 한 세션으로 묶으려면 `ProposalStore` 메서드 추가(Protocol 변경) | 요구가 생기면 |
| 브라우저 확인(그래프·키보드·판단 패널·이름 칸, 데모 백엔드로 5.1절 흐름) | 사용자 몫 |

## CR-012 한 문서 여러 부품(다중 후보) 처리와 분할 확인 (11/05~11/06)

상세 설계와 근거는 [`docs/changes/CR-012-multi-candidate.md`](changes/CR-012-multi-candidate.md)(v1.4, 결정 M1~M17·Q1~Q6)다. 원문(사용자, 11/05)은 "csv나 md 파일 등에 여러 종류의 부품이 함께 들어올 때 부품마다 처리한다"다. PRD는 '문서 1개 = 후보 1개'였고 '카탈로그형 표(후보 N개)'를 뼈대 이후로 두었는데, 이 CR이 그것을 앞당겼다. 분할은 처음 한 번, 사람이 보지 않고, 되돌릴 수 없는 결정이라 규칙이 계속 늘 수밖에 없어서(설계서 1.3절 '구조 문제'), v1.4에서 **규칙이 분할안을 만들고 사람이 확인한 뒤에야 형제 검토 건을 만드는** 분할 확인 단계(M17)를 넣었다. 이 절은 결정 요약과 운영 절차, 설계서와 달라진 점의 요약만 둔다(달라진 점의 전체는 설계서 끝 '부록 F').

구현은 단위(C0 계약 → U1 파서·업로드 → U2a 계획·저장소 → U2b 노드·gold → U2c 분할 확인 → U3 웹 API·화면 → U4 문서)로 나눠 했고, 문서 단위(U4)의 기준은 모든 구현 단위가 병합된 커밋 `2bcf1eb`다. 계약은 `contract_version` "5"를 유지했다. PRD에는 맨 앞 'CR-012 변경', 1절 범위 표 '입력'·'인터페이스'·'테스트', #graph 끝 문단, #state(후보 입력 키 셋), #nodes(parse·map_class·extract 표와 '한 문서 여러 부품' 문단, 엑셀 표 머리글 규칙), #contract(9.1절 계약 버전 기록), #web-api(A-01~A-04·A-09·A-11·A-21·A-25~A-27·A-33 변경, A-36·A-37 행, '한 문서 여러 부품' 문단), #ops-db(열·인덱스·`0003_doc_plan`·`OpsRepo` 메서드·'문서 계획과 분할 확인', 등록 순서 2의 M15), #runtime(reconcile 검사 15, 분할 확인 CLI), #gold(다중 후보 형식·spec_09/10·`plan` 묶음), #layout, #done을 반영했다.

### 사용자 결정(11/05)

- **여러 부품일 수 있는 문서는 항상 사람이 분할안을 확인한다**(후보 2개 이상, 또는 규칙이 나누지 않았지만 애매함이 남은 경우). 확실히 하나인 문서만 확인 없이 진행한다(M17). **11/09에 바뀜**: 애매함 없이 나뉜 문서는 자동 확정하고, 애매한 문서도 규칙의 추천대로 사람 대기 없이 넘긴다('분할 자동 확정' 절 A1~A14).
- **온톨로지에 없다고 빠지면 안 된다**: 품명 칸에 값이 있는 행은 클래스 표기가 없어도 후보이고, 클래스를 못 정한 후보는 저신뢰 검토 → 온톨로지 제안(A-17)으로 간다(M16).
- **여러 부품 문서는 협력사 품번을 쓰지 않는다**(입력값·문서에서 읽은 값 모두, M9). 협력사 기능 자체는 지우지 않는다(품번 아래 구매처를 잇는 바탕이다). 구매처 연결은 후속 CR이다.

### 결정 요약

출처: **설계** = 설계서 v1.4. **구현** = 구현 중 바뀐 것(설계서 부록 F).

| # | 결정 | 출처 |
| --- | --- | --- |
| M1 | 후보 하나 = 검토 건 하나. 업로드 때 만든 검토 건이 후보 1이고, 나머지 후보는 같은 `doc_id`로 새 검토 건(`uploaded`)을 만든다. 검토·재개·대기 목록·작업 큐가 모두 `review_id` 단위라서 | 설계 |
| M2 | 분할(계획)은 그래프 밖 `planning.plan_document`가 한다(`service`가 다시 내보낸다). 형제 생성은 쓰기라 노드에 두면 interrupt 앞 부수 효과다(원칙 8). `_drive`의 실패 기록 범위 안에서 한 번 돈다 | 설계 |
| M3 | 형제는 `uploaded`로 만들어 자동 시작·A-02·CLI가 기존 길로 처리한다(작업 큐·`Job`·임대 불변). `oldest_uploaded` 정렬은 (올린 시각, 후보 번호 NULL 먼저, `review_id`)이고 NULL 위치는 `nulls_first()`로 명시한다. 결과는 순서에 기대지 않는다 | 설계 |
| M4 | 분할 규칙은 위에서부터 처음 맞는 하나. 표기는 계획 버전 스냅샷의 `class_terms()`·`property_terms()`와 settings `split.item_name_headers`(문서 양식의 단어)이고 클래스·속성 이름을 코드에 쓰지 않는다. **구현**: 규칙은 `SplitRule` 전략 목록(`split/rules.py` `DEFAULT_RULES`)이라 LLM 분할 보조 같은 규칙을 같은 모양으로 끼울 수 있다. 수준은 얕은 쪽부터 '같은 수준 제목 2개 이상 + 그중 클래스 표기 제목 2개 이상'인 첫 수준을 고르고(코드 리뷰에서 `# 개요 / # 품목 / ## 부품 ×2`가 확인 없이 single로 떨어지는 구멍을 막았다), 숨은 제목은 '클래스 표기가 든 같은 수준 제목이 보이는 것으로 2개 이상'일 때만 `sections`를 막고(설계서 3.3 규칙 2는 '하나라도 있으면'), 후보 제목 뒤 얕은 제목 재등장은 전용 이유 코드가 없어 `hidden_headings`로 낸다(7번째 코드는 계약 변경) | 설계 → 구현 |
| M5 | 계획 버전을 `source_doc.plan_version`에 남기고 여러 부품 문서의 모든 후보 그래프 입력의 `ontology_version`으로 준다. parse는 입력 버전을 고정한다 | 설계 |
| M6 | parse는 `candidate_block_ids ∪ common_block_ids`만 원문 순서로 남긴다. 하나라도 없으면 `ParseError`(재시도 없음, 그 검토 건만 failed) | 설계 |
| M7 | map_class의 후보 정렬·`direct_term`·형제 근거는 공통 블록을 뺀 자기 블록으로, 인용 검증·프롬프트는 모든 블록으로 | 설계 |
| M8 | 후보가 하나면 아무것도 바꾸지 않는다: `single`이면 `candidate_no=1`만 기록하고 블록 id 열은 null, 그래프 입력에 넣지 않아 State·payload·gold가 이 CR 전과 같다 | 설계 |
| M9 | 후보가 2개 이상인 문서는 협력사 품번을 쓰지 않는다(서비스가 입력 `supplier_part_no`를 None으로, extract가 `doc_supplier_part_no`를 None으로, `supplier_part_no_withheld`와 `DocumentView.candidate`로 알림). 공통 블록의 품번을 모든 후보가 읽어 서로 다른 부품이 같은 기존 품번과 확정 중복이 되는 것을 한 곳(extract 반환값)에서 끊는다 | 설계(사용자 결정) |
| M10 | `split.enabled: false`면 새로 계획하는 문서가 모두 `single`이다. 이미 기록된 계획은 바뀌지 않는다 | 설계 |
| M11 | CSV 파서(`parsing/csv.py`, 표준 라이브러리 `csv`, `csv.Sniffer`는 쓰지 않는다). 구분자는 '값 있는 칸이 2개 이상인 레코드 수'로 고르고 칸 수는 끝의 빈 칸을 뗀 길이로 센다. `block_id`는 레코드의 시작 줄 번호(`r{n}`). **구현**: 머리글 후보는 값이 2개 이상인 줄만 본다(한 칸짜리 제목 줄 배제). `column_mismatch`는 머리글 칸 수 기준이다. 값 있는 열이 정확히 2개인 csv는 엑셀 규칙대로 키-값 파일이라 2열 부품 목록 csv는 나뉘지 않는다. 레코드 수 상한은 `upload.max_rows_per_sheet`를 읽는 중에 적용한다(새 설정 키 없음) | 설계 → 구현 |
| M12 | 업로드·보관·열람에 csv 추가(`uploads.policy`·`sources.store`의 `DOC_EXTENSIONS`·`KEY_PATTERN`·`sources.media`). A-25는 csv 줄 범위를 `csv_spans`로 계산한다. **구현**: `(kind, text)` 투영 비교 대신 payload 블록의 kind·text가 span과 같은 블록에만 줄 범위를 준다 | 설계 → 구현 |
| M13 | 문서 구조는 파서 레지스트리의 읽기 전용 `layout(path) -> DocLayout`(블록 + 표 + 제목 + 숨은 제목 수)이다. `Block`을 바꾸지 않는다(`BlockView`·gold 불변). 파이프라인 노드는 `layout`을 부르지 않는다. **구현**: `DocLayoutSource`(`runtime_checkable` Protocol)를 `parsing/base.py`에 두고, 표 머리글 판정은 `parsing/header.py` 한 곳을 csv·엑셀·md·txt가 함께 쓴다 | 설계 → 구현 |
| M14 | 품질 신호(`plan_signals`)는 기록만 하고 분기·이슈에 쓰지 않는다(기준값을 실제 문서로 보정하기 전) | 설계 |
| M15 | 등록 확인 경로(`(doc_id, part_no)`가 이미 연결됨)에서도 연결이면 그 검토 건의 `active` 예약을 `void(linked)`로 바꾼다(두 저장소 구현). 같은 문서의 다른 후보가 먼저 그 품번을 이으면 연결이 '재실행'으로 보여 예약이 남던 누수를 막는다. Cypher·그래프 모델 불변 | 설계 |
| M16 | 품명 칸이 있는 표는 그 칸에 값이 있는 행이 모두 후보이고(온톨로지에 없는 부품 포함), 품명 칸이 빈 행은 공통 블록이다. '합계'·'소계'·'비고' 행도 분할안의 후보가 되고 담당자가 확인 화면에서 뺀다 | 설계(사용자 결정) |
| M17 | 분할 확인 단계. 후보 2개 이상 또는 `ambiguous`면 분할안만 기록하고 후보 1을 `uploaded`로 돌려 놓은 채 멈춘다(형제 없음, 자동 시작이 건너뜀, A-02는 409). 확인(A-37·CLI)이 계획을 확정하고 형제를 만든다. 확인 동작 1차는 이대로 나누기 / 나누지 않기 / 후보 빼기(뺀 후보의 블록은 공통 블록). **구현**: 저장하는 결정은 `{action, use, exclude, reviewer}`이고 시각은 `source_doc.plan_decided_at`이다. `DocPlanRecord`에 후보 1의 후보 열(`first`)을 두고 `SiblingTask`는 후보 2..N 전용이다. `plan_state`는 `plan_status`를 그대로 내보내므로 확인 없이 진행한 문서도 계획 뒤에는 `confirmed`다 | 설계 → 구현(사용자 결정) |

### 설계서 Q1~Q6의 확정

| # | 질문 | 확정 |
| --- | --- | --- |
| Q1 | A-02를 문서 단위로 둘까 | 문서 단위로 구현했다: 처리 가능한 후보를 후보 번호 순으로 자리가 있는 만큼 넣고, 일부라도 넣었으면 202다. 검토 건 단위 시작 API는 두지 않았다(자동 시작이 켜져 있어 충분하다고 본다). 화면 버튼 문구는 '이 문서 처리' |
| Q2 | 발표 전에 넣을까 | 이 문서가 정하지 않는다(설계서 9절 '일정'의 축소안: 서버·CLI까지 먼저, 웹은 뒤로). 구현은 C0~U4를 모두 병합한 상태다 |
| Q3 | 계약 버전 | 호환 검사가 통과해 "5"를 유지한다. `migrate review-payloads`는 필요 없다 |
| Q4 | 클래스 표기가 공통 블록(제목)에만 있는 카탈로그 | M7 그대로(자기 블록만). 그런 카탈로그는 모든 행이 `direct_term=false`로 저신뢰 검토로 간다. 사람이 보는 안전한 쪽이다 |
| Q5 | 같은 수준의 '비고'·'공통 사항' 제목 | 결정(11/05): 분할안에는 후보로 두고, 확인 화면에서 빼면 그 블록이 모든 후보의 공통 블록이 된다. settings 목록(`split.common_section_headings`)은 두지 않는다 |
| Q6 | `split.item_name_headers`에 더 넣을 단어 | 결정(11/05): 자재명·제품명·Item Name을 더한다. '규격'·'품번'·'Part No.'·'Material'은 치수·번호·재질 칸인 경우가 많아 넣지 않는다 |

### 승인된 변경 범위(CLAUDE.md '멈추고 물어볼 것')

State 그래프 입력 키 셋(`candidate_no`·`candidate_block_ids`·`common_block_ids`. `NODE_WRITES` 불변), `OpsRepo` 새 메서드 여섯과 뜻이 바뀐 메서드 넷, 파서 레지스트리의 읽기 전용 `layout`, 운영 DB 열 13개·고유 인덱스 1개·Alembic `0003_doc_plan`, settings `split` 절, 엑셀 표 시트 머리글 규칙, `documents_by_ids(part_no)`, 계약의 기본값 있는 필드와 새 모델(`contract_version` "5" 유지), 새 gold 파일 넷과 gold `.json`의 다중 후보 형식, extract의 `doc_supplier_part_no` 한 줄(M9), 상품 저장소 등록 확인 경로(M15). 바꾸지 않은 것: 이슈 코드, `ReviewPayload`·resume 형식, 무효화 표, 프롬프트·`versions.lock`, `ontology/`, Neo4j 그래프 모델·Cypher, 의존성, 그래프의 노드·간선, 작업 큐 `Job` 형식, 기존 gold 기대값, LLM 호출 수(후보 하나당).

### 승인된 사양 변경: 기존 테스트 기대값

기존 gold 파일과 `ontology/`의 기대값은 바꾸지 않았다. 아래 기존 테스트의 기대값은 이 CR의 결과로 바뀌었고, 이유를 함께 적는다(실패를 가리려는 변경이 아니다).

| 테스트 | 바뀐 것 | 이유 |
| --- | --- | --- |
| `tests/gold/test_gold.py` | 사양서 수 단언 8 → 단일 8 + 다중 2 | 새 사양서 spec_09·spec_10(다중 후보 형식) |
| `tests/gold/test_check_gold.py` | `len(stems)` 8 → 10 | 같은 이유 |
| `tests/unit/test_parse.py` | `len(SPECS)` 8 → 9 | `data/specs`의 md·txt·xlsx 문서에 `spec_10_mixed_sections.md`가 들어온다(spec_09는 csv라 이 확장자 목록 밖). 새 `test_parse_layout.py`는 처음부터 같은 이유로 9(+ `data/samples` 25)를 기대한다 |
| `tests/unit/test_parse.py::test_graph_records_failed_with_reason` | `graph.get_state(..).next == ("parse",)` → `()` | 계획 단계가 `_drive`의 실패 기록 범위 안에서 그래프 시작 전에 파싱 오류를 내므로 체크포인트가 생기지 않는다(검토 건은 여전히 `failed`와 이유를 기록한다) |
| `tests/unit/test_migrations.py`의 G40 규칙 테스트 둘 | `server_default`는 `supplier_part_no_withheld` 하나만 허용 | 행이 있는 표에 NOT NULL 열을 더하는 유일한 예외(설계서 4.6절) |
| `tests/unit/test_upload_batch.py` | 허용 확장자 집합에 `csv` | 업로드 형식 추가 |
| `tests/api_util.py` | 파서 조립에 `settings.split` | `build_parsers(upload, split)`로 시그니처가 넓어졌다 |

### 분할 규칙 보강: 모르면 사람에게 묻는다 (11/06)

사용자는 자유 양식 문서를 유동적으로 처리하길 원한다. 결정(11/06): **부품이 여럿일 수 있는 구조는 모두 분할 확인으로 보낸다.** 확인은 클릭 한 번이고 틀려도 고칠 수 있으며, 확인 없이 섞여 등록되는 쪽이 더 위험하다. 승인된 변경은 셋이다: ① settings `split.item_name_headers` 확장 ② `contracts.SplitReasonCode`에 일곱째 이유 코드 `unclassified_table_rows` 추가(계약 변경, 호환 검사 통과로 계약 버전 "5" 유지) ③ 분할 규칙 변경. State·Protocol·운영 DB 스키마·의존성은 바꾸지 않았다.

| # | 결정 | 근거 |
| --- | --- | --- |
| R1 | 품명 칸이 없고 부품 목록형도 속성표도 아닌 표에 데이터 행이 2개 이상이면 `single` + `ambiguous` + `unclassified_table_rows`(확인 대기), 데이터 행마다 후보인 `table_rows` 안을 `alternative`로 남긴다. 규칙은 `DEFAULT_RULES`의 마지막(`unclassified_table_rule`)이라 `class_rows_without_item_column`·제목 섹션 판단이 먼저다 | 규칙 1의 부품 목록형 판정(품명 칸 단어·속성 머리글 2개)을 못 넘는 자유 양식 표가 조용히 부품 하나로 처리되던 구멍. 제목 섹션이 나누는 문서까지 이 이유로 바꾸지 않으려고 마지막에 뒀다 |
| R2 | 측정: 기존 문서 33건(`data/specs` 8 + `data/samples` 25)과 `tests/fixtures` 문서 4건 중 새로 확인 대기가 되는 문서 0건 | 표가 있는 문서는 데이터 행 1개짜리 8건(+ fixtures 1건)과 속성표 3건뿐이라 임계값(새 settings 키)을 두지 않았다. 행 수 하한 2는 모듈 상수 `MIN_TABLE_ROWS`(`ATTRIBUTE_FIRST_COLUMN_RATIO`와 같은 방식) |
| R3 | 이유 문구는 코드별 고정 문구(`REASON_MESSAGES`)라 행 수(N)를 넣지 않고 '여럿'이라 쓴다 | 문구를 요청마다 만들면 문구 표와 계약 예시·get_args 동기 테스트의 틀이 달라진다. 행 수는 확인 화면이 `alternative`의 후보 수로 보인다 |
| R4 | 표가 둘 이상 걸리면 `alternative`를 남기지 않고, 후보 수가 `split.max_candidates`를 넘으면 안만 버린다 | 어느 표인지 정할 수 없고, 나누지 않는 안이라 상한 초과가 `ParseError`가 되면 안 된다 |
| R5 | `split.item_name_headers`에 '품명 및 규격'·'품명/규격'·'품목 및 규격'·'자재 품명'·'자재명 및 규격'·'부품명 및 규격'·'Product Name'·'Material Name'·'Part Description'·'Description of goods' 열 개를 더했다. '규격'·'품번'·'Part No.'·'Material' 단독은 그대로 넣지 않는다(Q6) | 머리글 판정이 칸 전체 일치라 흔한 복합 머리글을 목록에 둬야 한다. 정규화(`normalize_term`) 뒤 같은 표기는 하나만 둔다 |
| R6 | 줄글 문서(표·제목 없음)는 이번에도 `single`이다 | 규칙으로 알 수 없다. LLM 분할 보조는 후속 CR(LLM 출력도 같은 분할 확인을 지난다) |

### 분할 자동 확정: 애매함 없는 분할은 확인 없이 확정한다 (11/09)

사용자 결정(11/09): 분할 확인을 사람이 일일이 누르는 것이 병목이다 → **애매함 없이 나눈 문서는 자동 확정한다.** 이것은 11/05 결정 M17('후보 2개 이상이면 항상 사람 확인')을 바꾸는 것이며 사용자가 직접 승인했다. 승인된 변경은 둘이다: ① settings `split.auto_confirm`(새 키) ② 분할 확인 규칙. State·계약·Protocol·운영 DB 스키마·의존성은 바꾸지 않았다.

| # | 결정 | 근거 |
| --- | --- | --- |
| A1 | 자동 확정 조건은 코드 상수다: 권고가 `table_rows`·`sections`, 분할안 있음, 후보 2개 이상, 이유가 정확히 `[multiple_candidates]`, `alternative` 없음, `signals.ambiguous` 거짓, 후보 수 ≤ `split.auto_confirm.max_candidates`. 설정으로 이유를 더 풀 수 없다 | 애매함의 정의를 설정에 두면 운영 중 조용히 넓어진다. 설정은 조이기만 한다(`enabled`, `max_candidates` ≤ `split.max_candidates`). 판단은 순수 함수 `split.can_auto_confirm`이 하고 서비스는 부르기만 한다 |
| A2 | `settings.yaml split.auto_confirm: {enabled: true, max_candidates: 50}`. `enabled: false`면 항상 사람이 확인한다(M17 그대로) | 사용자 요청으로 기본은 켠다. 끄면 이전 동작으로 돌아가는 비상 스위치다 |
| A3 | `plan_document`가 분할안을 기록(`record_proposal`)한 뒤 같은 작업 안에서 사람이 누르는 것과 같은 `confirm_split("split", decided_by="auto-split v1")`를 부른다. 결정 기록은 `{action: split, use: proposal, exclude: [], reviewer: auto-split v1}` | 조건부 기록·형제 생성·결정 기록을 새로 만들지 않고 한 길로 쓴다. 결정자 이름에 버전을 두어 규칙이 바뀌면 올린다 |
| A4 | 두 쓰기 사이에서 죽거나 임대를 잃으면 문서는 `proposed`·후보 1 `uploaded`로 남아 사람이 확인한다. 사이에 사람이 먼저 확인하면 그 결정이 이긴다 | fail-safe. 새 쓰기(Protocol)를 만들지 않아 두 기록이 한 트랜잭션은 아니다 |
| A5 | 자동 확정 뒤 작업은 그래프를 돌리지 않고 끝난다. 후보 1과 형제는 `uploaded`이고 자동 시작이 후보 번호 순으로 이어 처리한다(`Runner._loop`이 작업이 끝날 때마다 `notify()`). 자동 시작이 꺼진 환경은 A-02나 `registry split run <문서>`로 잇는다 | 확인 뒤 후보 1의 시작은 수동 확인 경로(A-37이 `notify()`)와 같은 효과다 |
| A6 | CLI `registry run`·`retry`는 '분할 자동 확정'(후보 N개 생성) 안내·후보 표·다음 명령을 출력하고 종료 코드 0이다. 새 `registry split run <문서>`는 확정된 문서의 `uploaded` 검토 건을 후보 번호 순으로 처리한다(`split confirm --run`의 처리부) | 서버 없이 쓰는 CLI에서 자동 확정된 문서를 이어 갈 길이 없어지는 것을 막는다 |
| A7 | 웹 API·계약 변경 없음. A-36 `decision.reviewer`가 `auto-split v1`, `allowed`는 빈 목록, A-37은 409. reconcile 검사 15는 자동 확정 문서를 정상 계획으로 통과시킨다(수정 없음) | 새 계약 필드를 만들지 않는다 |
| A8 | 테스트의 기본 설정은 자동 확정을 끈다(`tests/conftest.with_auto_confirm`, `settings` 픽스처·`api_util.settings`·`gold_context`). 수동 확인 경로(M17)를 기본으로 검증하고 자동 확정을 보는 테스트만 켠다 | 기존 테스트 기대값을 바꾸지 않고, 테스트용 분기를 운영 코드에 두지 않는다 |
| A9 | **확장(같은 날 사용자 결정)**: 지금 '분할 확인 필요'가 남던 애매한 분할도 사람 대기 없이 자동으로 넘긴다. 목적은 사람이 분할 확인을 일일이 누르는 병목 제거이고, 이상한 값·누락·중복 의심은 이후 후보별 검토에서 사람이 본다. 11/05 결정 M17을 A1~A8보다 더 넓게 바꾸는 것이며 사용자가 직접 승인했다. 승인된 변경은 settings `split.auto_confirm.resolve_ambiguous`(새 키)와 분할 확인 규칙이다. State·계약·Protocol·스키마·의존성은 바꾸지 않았다 | 앞선 자동 확정은 이유가 `multiple_candidates` 하나뿐인 문서만 넘겨, 품명 칸이 불분명한 표 같은 애매한 문서가 여전히 사람을 기다렸다 |
| A10 | **추천을 그대로 따른다.** 순수 함수 `split.auto_decision`: 추천이 `table_rows`·`sections`이면 이유가 섞였어도 나누고(후보 2개 이상 `auto_confirm.max_candidates` 이하일 때), 추천이 `single`(애매해서 규칙이 나누지 않음)이면 `no_split`, 곧 문서 전체를 후보 1개로 진행한다. 후보 수가 상한을 넘으면 `None`(사람이 확인). 애매함 없는 분할은 A1 그대로 나눈다 | 규칙의 판단을 뒤집지 않는 것이 가장 예측 가능하고, 새 규칙 없이 기존 판단 하나로 정해진다 |
| A11 | **`alternative`(규칙이 물러난 안)는 자동으로 고르지 않는다** | 대안을 고르면 참고용 표가 부품 N개로 쪼개져 형제가 쏟아질 수 있다. 대안은 사람이 `--use alternative`로 고른다 |
| A12 | 설정 `split.auto_confirm.resolve_ambiguous: true`(기본 켬, 필수 키). false면 애매한 분할은 A1~A8처럼 사람이 확인하고, `enabled: false`면 모두 사람이 확인한다. 테스트 기본 설정은 `resolve_ambiguous`도 끈다(`tests/conftest.with_auto_confirm`, 켜려면 `resolve_ambiguous=True`) | 비상 스위치. 기존 수동 확인 경로 테스트의 기대값을 바꾸지 않는다 |
| A13 | 결정자는 별도 상수 `planning.AUTO_SPLIT_AMBIGUOUS_REVIEWER`(`auto-split v1 (애매함 자동 해소)`, 200자 이내 서버 상수)다. 결정 기록은 기존 형식 그대로(`{action, use, exclude, reviewer}`, 계약 변경 없음)라 A-36 `decision.reviewer`·CLI `split show`에서 '애매했는데 넘겼다'가 구분된다. `reasons`와 `ambiguous` 신호는 분할안(`plan_proposal`)과 `plan_signals`에 그대로 남는다 | 이후 자동 등록 정책(CR-NEXT '분할 신호 점검')과 감사가 애매함을 볼 수 있어야 한다 |
| A14 | 흐름은 A3~A5와 같다(`record_proposal` → `confirm_split` → fence·조건부 쓰기·중단 시 `proposed`). `no_split`이면 `single` 계획이라 후보 열이 비고(M8) 후보 1이 `uploaded`로 남아 자동 시작이 곧바로 이어 처리한다(형제 없음). `registry run`·`retry`는 '분할 자동 확정: 애매했지만(이유: …) …넘겼습니다'를 출력하고 종료 코드 0이다. reconcile 검사 15는 정상 계획으로 통과시킨다(수정 없음) | 새 쓰기 경로를 만들지 않고 한 길로 쓴다 |

남은 위험: ① `합계`·`비고`처럼 품명 칸에 글자가 있는 행(제목 섹션은 `## 비고` 같은 같은 수준 제목)도 후보가 되어 자동 확정으로 형제가 생긴다. 이후 단계(클래스 미정 → 낮은 신뢰 검토 대기)에서 사람이 반려해야 한다(M16). 단어 목록으로 거르는 것은 설계서 Q5 결정에 따라 두지 않았다 ② 자동 확정은 후보 상한(50) 안에서만 일어난다 ③ 두 쓰기 사이의 중단은 문서를 `proposed`로 남긴다(사람 확인으로 복구). **A9~A14 확장의 위험**: ④ 애매한 문서가 `no_split`으로 후보 1개 처리되면 여러 부품이 섞인 값으로 추출될 수 있다(예: 여러 표가 있는 BOM 통합 문서). 이후 검증 이슈·후보별 검토에서 사람이 본다. 후보 1개 처리에서 문서 크기·블록 수가 큰 경우를 결정적으로 거르는 방법이 있는지는 검토만 하고 구현하지 않았다 ⑤ '모든 후보 행에 온톨로지 클래스·속성 표기가 하나 이상 있어야 자동 확정' 같은 오후보 줄이기 조건은 사용자 결정 대기라 넣지 않았다 ⑥ 11/05 결정 M17을 A1~A8보다 더 넓게 바꾸는 것이다

### 분할 확인 운영 절차

1. 업로드(A-01·A-26·CLI `run`)는 지금처럼 검토 건 하나(후보 1, `uploaded`)를 만든다. 처리 시작(자동 시작·A-02·CLI)의 계획 단계가 분할안을 만든다.
2. 확실히 하나인 문서는 확인 없이 그래프로 간다. 애매함 없이 나뉜 문서(표 행/제목 구역, 이유 `multiple_candidates`뿐)는 계획 단계가 확인까지 자동으로 하고(결정자 `auto-split v1`) 후보가 `uploaded`로 생겨 자동 시작이 이어 처리한다. 그 밖에 여러 부품일 수 있는 문서는 문서 현황에 '분할 확인 필요'가 보이고 아무것도 처리하지 않는다(A-02 409 `SPLIT_CONFIRM_REQUIRED`, 자동 시작 건너뜀).
3. 담당자가 확인 화면(`/documents/:docId/split`) 또는 CLI(`registry split show <문서>` → `registry split confirm <문서> --reviewer 이름 [--no-split] [--use alternative] [--exclude 3,5] [--run]`)로 이대로 나누기 / 나누지 않기 / 후보 빼기를 고른다. 확인하면 형제 검토 건이 `uploaded`로 생기고 서버 자동 시작이 후보 번호 순으로 이어 간다(`--run`이면 CLI가 직접 처리한다).
4. 확인을 잊은 문서는 `registry reconcile`의 15e('정보: 분할 확인 대기가 오래된 문서', `split.confirm_stale_days` 7일)가 알린다. 어긋남 수에는 넣지 않는다.
5. 확인 뒤에 틀린 것을 알면 후보를 반려하고 다시 올린다(확인한 계획은 바꾸지 않는다. 다시 나누기 명령은 후속). 규칙이 문제를 일으키면 `split.enabled: false`로 새 문서를 `single`로 되돌린다(이미 기록된 계획은 그대로).
6. PostgreSQL 운영 DB는 서버·CLI를 끄고 `registry migrate schema`(`--apply` 없이 먼저 확인) → `registry migrate schema --apply`로 개정 `0003_doc_plan`을 올린다. SQLite 파일은 열 때 고정 DDL이 열과 인덱스를 더한다. 기존 행은 null·false라 데이터 이전 명령은 없다. 계약 버전이 그대로라 `migrate review-payloads`도 필요 없다.

### 설계서와 달라진 점(요약, 전체는 설계서 부록 F)

- 규칙: 숨은 제목 규칙의 범위(보이는 클래스 제목 2개 이상일 때만), 얕은 제목 재등장도 `hidden_headings`, `table_and_sections`일 때 표 행 안을 `alternative`로 남김, 후보 표시 이름(제목 섹션은 제목 글자, 표 행은 첫 블록 텍스트).
- csv: 머리글 후보는 값이 2개 이상인 줄만, `column_mismatch`는 머리글 칸 수 기준, 2열 csv는 키-값, 레코드 수 상한은 `upload.max_rows_per_sheet`, A-25 csv 줄 범위의 투영 비교 방식.
- 저장·API: `DocPlanRecord.first`와 `SiblingTask`(후보 2..N 전용), 확인 결정의 저장 형태, reconcile 15e는 어긋남 수에 넣지 않음(계획된 문서마다 `tasks_of_doc`을 부르는 N+1), `plan_state`가 확인 없이 진행한 문서도 계획 뒤에는 `confirmed`, A-11의 `plan_state` 필터가 `proposed`·`confirmed` 둘 다 받음, A-02는 문서 단위.
- 웹: 설계서의 'A-03을 쓰는 문서 상세' 화면이 코드에 없어 검토 화면의 `CandidatePanel`이 A-03을 읽는다. `BatchModal`에 묶음 문서 줄 목록을 새로 두었고, `StatusPage`가 첫 로드·새로고침·처리 시작 뒤에 A-11(`plan_state=proposed&size=1`)을 한 번 더 불러 확인 대기 수를 얻고(2초 갱신 틱에서는 부르지 않는다), 확인 대기 줄은 자동 갱신 대상에서 뺐다.

### 남은 위험·후속(설계서 9절)

| 항목 | 내용 | 다음 조치 |
| --- | --- | --- |
| LLM 분할 보조 | 표·제목이 없는 줄글 문서는 `single`로 남는다 | 별도 CR. 원칙 3 변경(계획 단계에서 LLM 호출)이 먼저이고, LLM이 분할안을 채우고 같은 확인 단계를 지난다. 근거 자료는 확인 기록(`plan_proposal.decision`) |
| 확인 화면 2차 | 1차는 '빼기'뿐이다 | 합치기·경계 옮기기. 확인 기록에서 '빼기로 부족했던' 사례가 나오면 |
| 확인 생략 | 11/09에 애매함 없는 분할(이유 `multiple_candidates`뿐)은 자동 확정으로 바뀌었다. 나머지 이유는 계속 사람이 확인한다 | `합계`·`비고` 행 같은 오후보는 자동 확정으로 형제가 생기므로 자동 확정 결정 기록(`auto-split v1`)과 반려 사례를 모아, 그런 행을 거르는 결정적 규칙(코드 상수)이 필요한지 본다. 이유를 더 풀려면 다시 승인을 받는다 |
| 다시 나누기 명령 | 확인한 계획은 바꾸지 않는다 | `registry replan <문서>`(후속 CR. 모든 후보가 등록 전·처리 중 아님일 때만, 형제 행·thread·예약 정리 포함) |
| 구매처 | M9로 여러 부품 문서의 협력사 품번이 마스터에 연결되지 않는다 | 구매처 후속 CR(근거 블록이 자기 행일 때만 문서 품번 채택, 부품 상세에서 구매처 직접 추가, 구매 정보 칸) |
| 분할 오판 | 부품 목록형 판정이 실제 협력사 문서에서 틀릴 수 있다 | `plan_signals`로 사례 수집 → `min_header_property_terms`·`item_name_headers` 보정(승인 필요). 2열 부품 목록 csv는 키-값으로 읽히므로 나뉘지 않는다 |
| reconcile 15의 N+1 | 계획이 있는 문서마다 `tasks_of_doc`을 부른다 | 문서가 많아지면 집합 질의(Protocol 변경이라 승인 필요) |
| 공통 블록의 구분 근거 | '전 품목 플랜지형' 같은 공통 문구는 모든 후보에서 구분 근거로 인정된다(M7) | 오판 사례가 나오면 구분 근거도 자기 블록만 보게 바꾼다 |
| 사용자 몫 | 데모 백엔드로 spec_09·spec_10을 올려 분할 확인 → 이대로 나누기 → 후보별 검토 화면을 브라우저에서 확인한다. push·PR·병합은 사람이 한다 | 브라우저 확인 |

## 구현 기록 (Step 0~10)

PRD에 없어 구현 중 정한 세부와, PRD와 다르게 한 것, 단계 사이에 바뀐 동작이다. 한 줄에 하나씩 적고, 바뀌면 그 줄만 고친다.
'팀 확인'이 붙은 줄은 팀이 답할 때까지 현재 구현대로 간다.

### PRD와 다르게 한 것

| Step | 내용 | 이유 | 팀 확인 |
| --- | --- | --- | --- |
| 0 | `settings.llm.reasoning_effort`는 low·medium·high·xhigh만 받는다 | GPT-6.1 Sol API가 max·minimal을 400으로 거부했다(10/30 확인). PRD 가정 2절은 max도 된다고 적었다 | v0.3.8 반영(가정 2절 모델 사양 문장. 가정은 이 문서에 있다) |
| 0 | `RegistryContext`에 `neo4j`(드라이버) 필드를 더하고 `settings`를 선택 필드로 | 저장소 구현체가 드라이버를 함께 쓴다. Studio는 `context={}`로 만들기 때문에 기본값이 필요하다 | |
| 2a | sync에서 고유 제약·인덱스 DDL은 각각 자동 커밋으로 먼저 실행하고, 온톨로지 쓰기·버전 기록만 트랜잭션 하나로 | Neo4j는 스키마 변경과 데이터 쓰기를 한 트랜잭션에 섞지 못한다. DDL은 `IF NOT EXISTS`라 멱등 | v0.3.8 반영(10.4절 5번) |
| 2b | 분류 라벨은 원본대로 "기계 부품"·"체결 부품"(띄어쓰기 있음) | PRD 9절 예시·계약 예시는 "기계부품"이다. 테스트 기대값은 원본을 따랐다 | 원본과 예시 중 어느 쪽을 고칠지 |
| 3·5 | gold `checkpoints`를 묶음(parse·llm·normalize·dedupe) → 체크포인트로 나누고, 체크포인트를 기대값이 처음 참이 되는 Step의 묶음에 둔다(D15) | 13.1절대로면 spec_01의 재추출 체크포인트(Step 6 결과)와 spec_06·07의 빈 normalize·dedupe 기대값 때문에 Step 5에서 llm 묶음을 켤 수 없었다 | PRD v0.3.7에 반영(13.1절, D15) |
| 5 | 부록 A.4 안전장치에 '개념형 값이 어휘표로 하나로 풀리면 LLM의 ambiguous를 무시하고 note만'을 더했다(D13) | 실제 모델이 'Zn'을 가끔 모호로 답해 반복 기준을 넘지 못했다 | PRD v0.3.7에 반영(부록 A.4) |
| 5 | 추출 프롬프트의 허용값 힌트에 개념별 원문 표기를 붙이고 extract.md를 0.3.1로 올렸다(본문은 그대로, 렌더링만 바뀜) | 위와 같은 이유 | PRD v0.3.7에 반영(부록 A.2) |
| 5 | 블록 JSON에서 `<`·`>`·`&`도 유니코드 이스케이프한다 | 부록 A 머리말의 `json.dumps(..., ensure_ascii=False)`만으로는 문서 안의 `</document>`가 그대로 남아 구획이 둘이 된다(인젝션 테스트) | PRD v0.3.7에 반영(부록 A 머리말) |
| 5 | `registry ping`은 그래프를 돌리지 않는다. 기본은 Neo4j·규칙 버전·파싱만, `--llm`일 때 모델 1회 | 그래프를 돌리면 ping마다 LLM 2회 비용이 든다 | PRD v0.3.7에 반영(Step 0 10번) |
| 7 | `FIND_CANDIDATES_BLOCKED`에 `USING INDEX p:Part(blocking_key)`를 넣었다(10/30, Step 8 뒤). `FIND_CANDIDATES_FAMILY`는 그대로 | 계획기가 통계에 따라 `:Class(code)` 고유 제약에서 출발해 INSTANCE_OF를 거꾸로 따라가는 계획을 골랐다(진단 결과는 '정한 세부' 7행 '인덱스 계획'). 블로킹 키 인덱스를 쓴다는 PRD 10.6절의 의도를 계획기 통계와 무관하게 지킨다 | v0.3.8 반영(10.6절 쿼리) |
| 8 | 재시도할 일시 오류 목록을 `settings.retry`가 아니라 코드(`registry/retry.py`)에 둔다. 횟수·간격만 settings | 일시 오류의 종류(Neo4j TransientError·ServiceUnavailable·SessionExpired, SQLAlchemy OperationalError, OpenAI 연결·시간 초과·속도 제한·서버 오류)는 라이브러리가 정한다. settings에 예외 이름을 문자열로 두면 오타를 잡지 못한다 | v0.3.8 반영(11절 재시도 정책, 코드에 둔다) |
| 8 | ~~`:PartReservation`은 review_id마다 노드 하나이고, 폐기한 번호는 `voided` 목록에 남긴다~~ D20으로 대체 | D20(번호마다 노드 하나) | 끝 |
| 8 | 예약의 '이미 예약된 번호 건너뛰기'(D20)는 반복이 아니라 쿼리 하나다. 순번부터 후보 1000개(`RESERVE_SCAN_WINDOW`)를 파라미터 목록으로 넘겨 예약 노드가 없는 첫 번호를 찾고, 창 안이 모두 예약돼 있으면 `ReservationWindowFull`로 예약 없이 멈춘다(10/30, Step 10 전). 메모리 저장소도 같다 | 전에는 번호마다 순번 올리기·예약 조회 2쿼리를 반복했고 상한이 없었다(예약 200개·순번 1이면 한 트랜잭션에서 405쿼리: 번호마다 2쿼리 × 201 + 잠금·active 조회·생성). 지금은 건너뛴 수와 무관하게 5쿼리다(`test_large_sequence_reset_is_one_transaction`). 창보다 크게 되돌아간 순번은 :Sequence 손상이라 조용히 훑지 않고 사람이 확인한다. 훑는 동안 순번 잠금이 다른 예약·등록을 막는다 | v0.3.9에 반영(10.6절 `reserve_part_no` ④) |
| 8 | reconcile은 운영 DB에 검토 건이 아예 없는 품목을 '어긋남'이 아니라 '이 운영 DB에 없음'으로 따로 보인다 | 운영 DB를 새로 만든 뒤(C1 시나리오) 이전 품목이 모두 어긋남으로 나오면 14절 '어긋난 건이 없음'과 맞지 않는다. 등록 기록 누락은 검토 건이 있는데 registered가 아닌 경우다 | v0.3.8 반영(11절 저장소 간 정합) |
| 10 | 운영 DB `source_doc.supplier_part_no` 컬럼과 `OpsRepo.add_source_doc(..., supplier_part_no=None)`. 이미 있는 SQLite 파일에는 고정 DDL(`_ADD_COLUMNS`)로 컬럼만 더한다(D22, 10/31 사후 승인) | 계약 `DocumentView.supplier_part_no`와 업로드 화면이 협력사 품번을 보내는데, 업로드(A-01)와 처리 시작(A-02) 사이에 둘 곳이 PRD 10.7절 표에 없다. 10/31 운영 DB(`data/ops.sqlite`)에 실제로 더해졌다 | v0.3.9(10.7절 source_doc 컬럼) |
| 10 | 실행기는 `stream_mode=["updates", "tasks"]`로 돈다(PRD는 updates) | updates는 노드가 끝난 뒤에 와서 지금 도는 단계를 보일 수 없다. tasks의 시작 이벤트로 `current_stage`를 쓰고, updates의 `__interrupt__`로 멈춤을 안다 | v0.3.9(9.2절 단계, Step 10 2번) |
| 10 | 저장(A-05)은 processing 상태에서도 받는다(화면 라운드가 현재 라운드와 같을 때) | Step 10 테스트 '반영을 넣은 뒤(실행 전) PATCH → 다음 라운드 저장분'을 지키려면 작업이 대기열에 있는 동안 저장을 받아야 한다. 가짜 API는 409였다 | v0.3.9(9.2절 A-05) |
| 10 | 반려·클래스 지정의 저장분 버리기(`discard_draft_edits`)는 작업이 끝난 뒤 실행기가 부른다 | review_action은 review 노드가 재개 값을 받은 뒤에 쓴다. 요청 때는 남길 행이 없다. 요청과 실행 사이에 저장된 값도 함께 남는다 | v0.3.9(10.7절) |
| 10 | 웹: `VITE_USE_MOCK` 변수를 없앴고, `VITE_API_BASE`는 기본 `/api/v1`(개발 서버 프록시)이다. 프록시 대상은 `REGISTRY_API_URL`(기본 `http://127.0.0.1:8000`). `scripts/build-preview.ts`·`scripts/export_web_fixtures.py`도 지웠다. `productMock.ts`는 한때 지웠다가 되살렸다(10/31): 제품 화면은 `VITE_FEATURE_PRODUCTS=true`일 때만 이것을 동적 import로 쓰고, false인 운영 빌드에는 없다 | PRD Step 10 6번의 `VITE_API_BASE=http://127.0.0.1:8000`은 `/api/v1` 접두사가 빠져 404가 난다. 가짜 API가 없으니 끌 변수도 없다. build-preview·export 스크립트는 가짜 API에만 쓰였다. productMock은 PRD 2절 범위 표·Step 0w가 '남기되 플래그로 숨긴다'고 한 확장 기능(제품·BOM)의 목업 데이터다. 서버에 제품 API가 없어 플래그를 켜면 이 데이터로 그린다 | v0.3.9(Step 10 6번, 13절 디렉터리: package.json scripts의 build:fixtures·build:preview, .env.example의 VITE_USE_MOCK, scripts/의 build-fixtures·build-preview, api/의 mockServer·fixtures를 지우고 productMock 추가) |
| 10 | 데모 백엔드 조립은 `context.build_backend`(ctx + 업로드 폴더 + 그래프 열기 + 닫기). `build_context`도 gold면 같은 조립의 ctx를 돌려준다 | 웹은 체크포인터(InMemorySaver)와 임시 폴더 정리까지 한 묶음으로 필요하다. 앱·라우트에는 분기가 없다 | v0.3.9(11절 Runtime context) |

### 정한 세부

| Step | 대상 | 정한 것 |
| --- | --- | --- |
| 0 | Neo4j | 이미지 `neo4j:5.26.32-community`(LTS). 포트는 127.0.0.1에만. `.env.studio`가 평가용 URI를 가리키면 `NEO4J_EVAL_PASSWORD`를 쓴다 |
| 0 | Studio | 한국어 Windows는 `PYTHONUTF8=1`로 띄운다(langgraph-api가 자기 파일을 cp949로 읽는다) |
| 0w | 계약 생성 | 응답 모델은 serialization, 요청 모델은 validation 스키마. 생략 가능하지만 null이 뜻 없는 필드는 `SkipJsonSchema[None]`. 요청 예시는 보낸 필드만 |
| 0w | 가짜 API | 같은 요청 → 200(기존 작업), 지난 라운드 → 409 `STALE_ROUND`, 같은 라운드의 다른 종류 → 409 `ACTION_EXISTS` 순서로 판정. 예시 데이터는 `contracts/examples`를 그대로 읽는다 |
| 0w | 웹 | TypeScript 5.9.3(typescript-eslint가 7.0 미지원). 쓰지 않던 `styles.css`·`ProductListPage`·`ProductDetailPage` 삭제, 제품 화면은 `VITE_FEATURE_PRODUCTS`로 숨김. 생성물은 `.gitattributes`로 LF 고정 |
| 1 | `build_payload` | 표시 번호(`review_no`·`doc_no`)를 키워드 인자로 받는다. review 노드가 interrupt 전에 운영 DB에서 읽고(읽기만), 기록이 없으면(Studio 직접 입력) ULID를 보인다 |
| 1 | `apply_decision` | 스냅샷 대신 스냅샷을 읽는 함수(`ontology.load`)를 받는다. 클래스 확인은 고정 버전, 재고정은 새 버전이 필요하다 |
| 1 | `service.py` | Step 10 예정이던 파일을 Step 1에 만들었다(시작 가드 테스트가 `start_run`을 쓴다). 실행이 끝나면 State의 status·라운드·품번을 `review_task`에 옮겨 적는다 |
| 1 | 승인 차단 표기 | 속성이 없는 이슈는 `code:-`(가짜 API와 같은 형식) |
| 1 | `OpsRepo` | Protocol은 Step 8·10 메서드까지 시그니처를 정하고, 구현은 id_sequence·source_doc·review_task·review_payload만 |
| 1 | 재개 후 실패 | LangGraph 1.2.18은 재개 값을 받은 노드가 예외를 내면 결과를 반영하지 않고, 입력 없이 다시 실행하면 저장된 재개 값으로 노드를 다시 돌린다(다시 interrupt하지 않음, 라운드 1번만). Step 1 테스트 n으로 고정 |
| 1 | CLI | stdout·stderr를 UTF-8로 낸다(파이프로 받을 때 cp949 깨짐 방지) |
| 1 보완 | 이슈 등록부 | `issues.ISSUE_CODES`에 코드마다 단계·종류. `make_issue`는 등록부에 없는 코드와 맞지 않는 단계를 거부한다. PRD 6절 표와 같은지 테스트한다 |
| 1 보완 | feedback 메시지 | 담당자용 문장 템플릿을 `issues.FEEDBACK_MESSAGES`에 모았다. 클래스·속성 이름은 스냅샷 라벨 |
| 1 보완 | 계약 동기화 테스트 | State 필드가 이름을 바꿔 payload로 나가는 경우는 `test_contracts.DERIVED` 대응표에 한 줄 더하는 방식으로만 예외를 둔다 |
| 1 보완 | 검토 화면 | `approve_blockers`에 없는 오류는 "직전 요청이 반영되지 않았습니다" 아래에 서버 메시지 그대로. 위의 "오류 n건"에는 feedback도 들어간다 |
| 2a | 해시 | version을 빼고 내용만으로 계산한다. 내용 없이 version만 올리면 sync는 아무것도 하지 않는다 |
| 2a | 커밋 여부 검사 | 작업 트리 전체가 아니라 `ontology/`와 `src/registry/ontology/`만 본다(스냅샷 재현에 필요한 범위) |
| 2a | 컴파일 검사 추가 | severity_defaults 코드는 이슈 등록부에 있어야 한다. 핵심·구분 속성과 규칙이 쓰는 속성은 그 클래스의 constraints에 있어야 한다. 규칙 값은 자료형에 맞아야 한다 |
| 2a | 표기 일치 | 영문→숫자도 '문자 종류가 바뀌는 곳'이라 경계다. `term_in_text("STS", "STS304")`는 참(Step 5·6 매핑·재추출에 영향 가능) |
| 2a | 모듈 | 순수 비교 함수를 `ontology/diff.py`로 뗐다(PRD 13절에 없는 파일). 통합 테스트용 시드 Cypher는 테스트 파일 안에 둔다 |
| 2a | Neo4j 드라이버 | 서버 알림(`notifications_min_severity`)을 끈다. 빈 DB에서 '없는 레이블' 경고가 쏟아지지 않게(쿼리 오류는 그대로 예외) |
| 2b | `property_specs` 순서 | 핵심 속성을 `key_properties` 순서로 먼저, 나머지는 키 순서(검토 화면 속성 표 순서) |
| 2b | 허용 개념 | `allowed`는 선택 가능한 개념만 코드순 |
| 2b | 시드 | error 이슈가 하나라도 있으면 아무것도 쓰지 않고 warning은 출력만. YAML 정수는 decimal 속성이면 float로. 개념형 `HAS_VALUE`는 그 클래스의 개념형 연결을 모두 지운 뒤 다시 잇는다 |
| 2b | 협력사 품번 | `LINK_SUPPLIER_PART`는 이미 다른 품번을 가리키면 잇지 않고 그 품번을 돌려준다(Step 8 `supplier_part_taken`이 같은 쿼리를 쓴다) |
| 2b | 짧은 표기 | `property_seen`이 무시하는 2자 미만 기준은 PRD 10.5절 문구 그대로라 settings가 아니라 코드 상수 |
| 3 | 블록 분할 | `.llm.json`의 인용이 block_id를 가리키므로 gold가 블록을 고정한다(`parse.must_contain`에 block_id). md·txt: 빈 줄로 나눈 문단은 text(`#` 제목 줄 포함), `키: 값` 줄은 원문 그대로 kv(`※ 강도 구분: A4-80`도 kv), 마크다운 표는 머리글·구분선을 블록으로 내지 않고 데이터 행마다 table_row(두 열 표도 `항목=품명 \| 값=육각볼트`). 번호는 문서 순서. Step 4 파서가 이대로 내야 한다 |
| 3 | gold 형식 | 13.1절 예시에 더한 것: must_contain의 block_id, extract의 `doc_supplier_part_no`, dedupe 후보의 `via`·`supplier_part_source`, normalize의 `presence`(spec_08). props는 명세의 모든 속성(없으면 null) |
| 3 | gold 값 | spec_02·03의 dedupe에 F-2001(0.75, suspected, capped)도 있다. 13.1절 예시는 B-10234만 적었지만(요약) 7절 공식이면 0.70 이상이다. presence는 spec_08 '무처리'·spec_06 '생지' 모두 stated_none(부록 A 규칙 5. '생지'는 is_none 개념 Plain의 표기. 처음에는 stated로 정했다가 Step 5에서 팀 결정으로 고침) |
| 3 | 클래스 없음의 매핑 신호 | 팀 확정: class_code가 null이면 `class_signals = {direct_term: false, distinguishing_ok: false, competing: LLM 답을 후보 목록으로 거른 것, sibling_evidence: []}`, `class_confidence = 0`. spec_07 gold에 고정, Step 5 map_class가 따른다 |
| 3 | spec_05 후보 | 협력사 품번으로 confirmed면 거기서 끝낸다(7절 유사도 1). 핵심 속성 점수로는 F-2001도 0.75지만 후보에 넣지 않는다 |
| 3 | gold 묶음 | 정답지 checkpoints는 묶음(parse·llm·normalize·dedupe) → 체크포인트. 각 체크포인트는 기대값이 처음 참이 되는 Step의 묶음에 둔다(D15, PRD v0.3.7). issues_by_stage는 이슈를 만드는 단계의 묶음으로 나눈다(map_class·extract → llm, normalize·validate → normalize, dedupe → dedupe): spec_01의 재추출 횟수·두 번째 시도는 normalize, spec_06·07은 normalize·dedupe 묶음이 없고 path·allowed_actions·최종 정답(`final_answers`)을 llm 묶음에서 본다. 테스트는 정답지에 있는 (사양서, 묶음)만 돈다. 예외 목록은 두지 않는다 |
| 3 | gold 비교 | 객체는 gold에 적은 키만, 목록은 길이·순서까지. issues_by_stage는 그 묶음에 적은 단계만 비교하고, 어느 묶음에도 적지 않은 단계에 이슈가 생기면 실패. 비교 함수 자체는 gold 모양 State로 따로 테스트한다(xfail이 비교 버그를 가리지 않게) |
| 3 | GoldLLM | `with_structured_output`의 스키마로 응답 묶음(class_mapping·extract)을 고른다. 준비보다 많이 부르면 실패, 남은 응답은 실패 아님(spec_06의 set_class 이후 응답) |
| 3 | 가짜 API 데이터 | 협력사·시드 품목·클래스 트리는 `scripts/export_web_fixtures.py`가 계약 모델로 검증해 내보내고 `build-fixtures.ts`가 gold·계약 예시와 묶는다(web에 YAML 파서가 없고 라벨·표시값은 스냅샷이 필요). 예시 선택은 gold의 첫 검토 모양으로 |
| 3 | 줄바꿈 | `data/specs`의 md·txt, `data/gold`, `fixtures.ts`는 `.gitattributes`로 LF 고정(파일 크기·sha256·블록 텍스트가 기대값의 일부) |
| 4 | 파싱 실패 | `ParseError`(재시도하지 않는 오류)로 그래프를 멈추고 `service.py`가 `status=failed`, `failed_reason="ParseError: <이유>"`를 남긴다(11절 영구 실패와 같은 길). State·그래프 분기는 바꾸지 않았다. 이어 실행하면 parse부터 다시 돈다 |
| 4 | 압축 해제 상한 | settings에 따로 값이 없어 `upload.max_bytes`를 xlsx 압축 해제 크기 합(ZIP 목록의 크기)에도 쓴다 |
| 4 | 빈 문서·인코딩 | 블록이 0개면 `ParseError`. 텍스트는 UTF-8(BOM 허용) → cp949 순으로 읽는다 |
| 4 | kv 판정 | `키: 값`은 콜론 뒤 공백, `키 = 값`은 등호 앞뒤 공백, 키 40자 이하. URL·`L=30mm`·콜론이 든 긴 문장은 kv가 아니다 |
| 4 | 엑셀 | 값이 있는 열이 정확히 2개면 키-값 표(머리글 행 포함, 한쪽만 있으면 text). 숫자는 정수면 `30`, 소수는 그대로(`1.25`). block_id의 열은 표의 첫 열 |
| 5 | 모델 설정 | 모델은 `.env`의 `openai:gpt-6.1-sol`(D3). Sol·Terra 모두 temperature 0을 400으로 거부한다. `SettingsChatModel`이 거부된 설정을 빼고 다시 부르고 경고를 남기며, 거부 결과를 모델별로 프로세스 안에서 기억한다(프로세스마다 첫 호출 1회만 버려진다). strict JSON Schema는 schemas.py 그대로 통과. D19 뒤로 settings의 temperature는 null이라 보내지 않는다(거부 빼기는 다른 모델용으로 남김) |
| 5 | 호출 상한 | 실행 단위는 config의 `run_id`(LangGraph `execution_info.run_id`). `service.run_config`가 실행마다 새로 만든다. run_id 없는 실행(Studio 재시도 등)은 경고 후 검토 건 단위로 센다(더 일찍 걸릴 뿐 늦게 걸리지 않는다). 초과는 `LLMCallLimitExceeded`로 failed. 상한 객체는 `RegistryContext.llm_budget`. T10(D17) 뒤로는 호출 전에 `check`(이미 상한만큼 응답을 받았으면 모델을 부르지 않음), 응답을 받은 뒤 `charge`. 일시 오류(`retry.is_transient`)로 끝난 시도는 세지 않는다 |
| 5 | 블록 직렬화 | `json.dumps(ensure_ascii=False)` 뒤에 `<`·`>`·`&`도 JSON 유니코드 이스케이프(u003c·u003e·u0026)로 바꾼다. 문서 안의 `</document>`가 구획 태그와 같은 글자가 되지 않고, JSON으로 다시 읽으면 원문 그대로다 |
| 5 | 프롬프트 | 부록 A를 바이트 그대로 옮기고, 읽을 때 `{이름}` 밖의 중괄호(JSON 예시)만 글자로 바꾼다. versions.lock은 front matter를 뺀 본문의 SHA-256. `registry prompts lock`은 본문만 바꾸고 version을 그대로 둔 프롬프트가 있으면 거부한다 |
| 5 | 후보 정렬 | rank_score는 표기가 원문에 있으면 1.0, 없으면 0.0. 같은 점수는 class_code 순. competing에서 고른 클래스 자신은 뺀다 |
| 5 | 재추출 | 대상 밖 속성의 직전 extract 이슈는 그대로 두고 대상 속성의 이슈만 새로 계산한다. 문서 협력사 품번은 직전 값을 유지한다 |
| 5 | 모호 해소(D13) | 개념형 속성에서 LLM이 ambiguous=true여도 원문 값이 어휘표(resolve_term)로 선택 가능한 개념 하나로 풀리면 모호가 아니다. extract 이슈를 내지 않고 note에 "LLM은 모호로 답했으나 어휘표로 해소"를 남긴다(예: 'Zn' = 아연도금). 어휘표도 모호하거나 못 풀면 LLM 표시를 따른다 |
| 5 | 허용값 힌트 | 속성 명세의 허용값 열에 개념별 원문 표기를 붙인다("아연도금(Zn, Zn plating)", 개념 사이는 " / "). 프롬프트 본문은 그대로이고 렌더링만 바뀌어 extract.md version을 0.3.1로 올렸다(PRD v0.3.7 부록 A도 0.3.1) |
| 5 | 테스트 모델 | 그래프를 끝까지 돌리는 테스트의 기본 context는 spec_03 gold 출력을 되풀이하는 `tests/fakes.FakeLLM`. 스텁에 기대던 시나리오 1건(register 재검증 실패)은 spec_03에 없는 강도 등급으로 바꿨다(Step 6에서 이면폭으로 다시 바꿈) |
| 6 | decimal 읽기 | "30", "30.0", "30 mm", "L=30mm", "길이: 0.98 inch"처럼 앞의 이름표(= 또는 :)를 버리고 숫자 하나와 단위를 읽는다. LLM이 준 unit이 있으면 그것을 쓴다. 숫자로 못 읽으면 원문을 value에 두고 validate가 format으로 알린다(재추출 대상). 반올림은 Decimal ROUND_HALF_UP |
| 6 | 단위 변환 실패 | unit_unconvertible이면 value=None, raw_value는 남긴다. 그래서 missing_required는 나지 않고 normalize 오류가 승인을 막는다 |
| 6 | null 표기 | 값 전체가 null_tokens와 같으면(대소문자 무시) value와 raw_value를 모두 비운다. raw_value를 남기면 필수값 검사(값·원문 둘 다 없음)를 비껴가기 때문이다. 원문은 evidence.raw_text와 note에 남는다 |
| 6 | 재추출 대상 | extract·normalize·validate 단계 이슈 중 코드가 `extract.retryable_codes`에 있는 속성. 등급은 보지 않는다(설정상 format·missing_required는 오류, evidence_mismatch는 경고). missing_required는 `property_seen`일 때만 |
| 6 | 테스트 context | 승인·등록까지 가는 그래프 테스트(경로·ids·node_writes)는 오류 없는 가짜 추출값(`FakeLLM.clean_sample`, 재질 STS316·강도 등급 A2-70. 시드와 confirmed가 되지 않아 신규 등록까지 간다), 필수값 오류 경로는 spec_03 gold 출력. register 재검증 실패 시나리오는 선택 속성 이면폭으로 바꿨다 |
| 6 | 실제 모델 확인 | `scripts/try_issues.py`가 실제 모델로 첫 검토까지 돌려 이슈 코드를 gold와 비교한다. 아직 스텁인 단계(기본 dedupe)의 이슈는 뺀다 |
| 7 | 유사도 함수 | `similarity.score_candidates(snapshot, class_code, values, candidates, *, cfg, decimal_places, inferred)`. PRD의 4개 인자에 임계값(settings.dedupe)·반올림 자리·추정 속성 목록을 더했다. 추정(inferred)은 normalize 이슈에서 읽는다 |
| 7 | 비교 제외 | 문서 값도 후보도 없거나, 기존 품번에 그 속성 값이 없으면 matched=None(분모에서 뺀다). 비교한 속성이 하나도 없으면 후보에서 뺀다. 같은 점수는 품번 순 |
| 7 | 협력사 품번 후보 | 협력사 품번으로 찾은 품번도 핵심 속성으로 matched·conflicts·part_values를 채운다(점수는 1.0 고정). 협력사 품번으로 못 찾으면 핵심 속성 조회로 넘어간다 |
| 7 | Neo4j 조회 값 | `Neo4jProductRepo`는 `properties(p)`에서 메타 필드(`RESERVED_KEYS`)를 빼고 속성값만 돌려준다. InMemory와 같은 결과인지 통합 테스트로 확인 |
| 7 | 인덱스 계획 | 진단(10/30, `test_dedupe_neo4j.py` 파일 단위 5회, 임시 기록 코드): 2회 실패, 3회 통과. 5회 모두 EXPLAIN 직전 `part_blocking_key`는 RANGE·ONLINE·populationPercent 100, `:Part` 3·`:Class` 5. 실패 계획은 `NodeUniqueIndexSeek pc:Class(code) WHERE code = $class_codes[0]` → `Expand(All) (pc)<-[:INSTANCE_OF]-(p)` → `Filter p.blocking_key = $blocking_key`(추정 행 0.2·0.06·0.003), 통과 계획은 `NodeIndexSeek p:Part(blocking_key)` → `Expand(All) (p)-[:INSTANCE_OF]->(pc)` → `Filter pc.code`(추정 행 0.0). 가설 A(클래스 고유 제약에서 출발) 맞음, 가설 B(인덱스가 ONLINE 아님) 관찰 범위에서 아님. 추정 행 수가 회차마다 다른 것으로 보아 앞 테스트들이 같은 컨테이너에서 노드를 지우고 쓴 뒤의 통계에 따라 계획이 갈린다(추정). 수정: 쿼리 힌트(PRD와 다르게 한 것 7행), `Neo4jClient.schema()`가 DDL 뒤 `CALL db.awaitIndexes()`(기본 대기)를 부른다(B는 관찰되지 않았지만 sync 직후 조회가 만드는 중인 인덱스를 만나지 않게). 테스트는 인덱스가 RANGE·ONLINE인지 확인하고, 계획 어딘가에 블로킹 키 NodeIndexSeek가 있는지 본다(실패 메시지에 연산자 전체). 검증: 파일 단위 10회, `-m neo4j` 3회(58건씩), 전체 1회(577건) 모두 통과 |
| 8 | 이력 이벤트 | stage_review는 라운드마다 code 이벤트(stage normalize)와 그 시점의 시도별 llm 이벤트(stage extract, t=시도의 retry_count)를 남긴다. 키에 현재 라운드가 들어가므로 수정 라운드마다 같은 llm 값이 그 라운드 이름으로 다시 남는다(라운드별 스냅샷). human 이벤트는 stage review, 등록은 stage register(라운드는 승인한 라운드) |
| 8 | 재개 기록 | review는 재개마다 `review_action`을 남긴다(계약에 안 맞아 반영하지 않은 결정도). human 이벤트는 반영된 edit만. 반려·보류 상태도 여기서 쓴다. 키가 결정적이라 재개 후 실패 → retry에서 한 번만 남는다 |
| 8 | 운영 DB 테이블 | evidence·evidence_event·review_action은 review_task에 외래 키를 두지 않는다. 운영 DB에 검토 건이 없는 실행(Studio 직접 입력)도 근거·이력은 남긴다. stage_review는 검토 건이 있을 때만 review_task를 갱신한다 |
| 8 | 등록 트랜잭션 | `ProductRepo.register_part(RegisterRequest)`가 10.7절 2~6을 맡는다. 중복 재판정(similarity)과 재검증(validate)은 register 노드가 함수로 넘겨 저장소 구현마다 규칙을 다시 쓰지 않는다. Neo4j는 관리 트랜잭션 안에서 예외(`Rollback`)로 롤백하고 결과를 돌려준다. InMemory는 복사본에 쓰고 성공할 때만 바꿔 넣는다 |
| 8 | link_to 대상 | 연결 대상이 트랜잭션 안에서 없어졌으면 revalidation_failed(reason link_target_missing)로 롤백한다. 개념 노드가 없어 HAS_VALUE를 못 이으면 revalidation_failed(reason concept_missing) |
| 8 | 협력사 품번 점유 | reserve는 저장할 협력사 품번이 link_to가 아닌 다른 품번에 연결돼 있으면 supplier_part_taken. link_not_found가 이미 났으면 검사하지 않는다 |
| 8 | link_conflict | 계열 밖이거나 핵심 속성 충돌이 있으면 낸다. accept_conflicts면 같은 코드를 warning으로 남겨 예약은 진행한다 |
| 8 | LangSmith 위치 | `review_task.langsmith_thread` = "<LANGSMITH_PROJECT>/threads/<review_id>". 조직·프로젝트 id 없이 만들 수 있는 위치 표기다. Threads 화면에서 metadata thread_id로 찾는다 |
| 8 | 그래프 테스트 | 오류 없는 가짜 추출값(`clean_sample`)의 재질을 STS316으로 바꿨다(시드와 confirmed가 되지 않아 신규 등록까지 간다). 등록 순간 중복 시나리오(m)는 accept_conflicts로 연결한다 |
| 9 | 평가 DB 표시 | `registry eval prepare`는 접속 URI가 `NEO4J_EVAL_URI`이고 `(:EvalMarker)`가 있을 때만 비운다. 마커가 없으면 빈 DB에서만 마커를 만든다. 비우기는 마커를 남기고 나머지 노드를 지운 뒤 sync + seed load. 스키마는 지우지 않는다(sync의 DDL이 멱등) |
| 9 | 시드 지문 | 평가 DB에 시드 해시를 따로 저장하지 않는다. 원본 시드(`plan_seed`)와 DB의 `:Part`(메타 필드를 뺀 값)·협력사 품번 키를 같은 정규 JSON으로 만든 SHA-256을 비교한다(`eval_db.check`). 평가가 남긴 품목이나 다른 데이터가 섞이면 달라진다. `:PartReservation`·`:Sequence`는 지문에 넣지 않는다 |
| 9 | target | `eval/target.py`. 호출마다 새 임시 SQLite·ULID, `service.prepare_run`으로 CLI와 같은 기록 순서, `stream_mode=["updates", "values"]`에서 review의 update 직전 values를 첫 검토 값으로. 출력은 PRD 항목 + `review_id`·`ops_db`(격리 확인용). 호출이 끝나면 운영 DB 엔진을 닫는다(Windows는 열린 SQLite 파일을 지우지 못해 첫 실험의 임시 폴더 정리가 실패했다) |
| 9 | 평가자 | `eval/evaluators.py`. 숫자는 값으로 비교(30 = 30.0, 허용 1e-6), 정답 props가 비어 있으면(저신뢰 경로) 출력도 비어야 1, issue_f1은 둘 다 비면 1, no_fabrication은 gold null 속성이 없으면 0 |
| 9 | 실험 이름·metadata | `experiment_prefix = "<model>-cm<class_mapping>-ex<extract>-rt<extract_retry>"`. metadata는 PRD 항목 + temperature·reasoning_effort·request_timeout·repetitions·split·dataset |
| 9 | retry_count metadata | `invoke_structured(..., retry_count=)`. extract가 이 시도의 번호(첫 추출 0, 재추출 1)를 넘긴다. 매핑에는 넣지 않는다 |
| 10 | 웹 요청 규칙의 자리 | 라우트는 `api/requests.py`(업로드 검사, 처리 시작 상태, 재개 요청 멱등·라운드 검사, 저장분)와 `api/views.py`(기록 → 계약 모델)만 부른다. 라우트는 동기 함수(`def`)라 FastAPI 스레드 풀에서 돈다 |
| 10 | 재개 요청 검사 순서 | 같은 action_id·같은 종류 → 200(끝난 뒤 다시 눌러도), 라운드가 다르면 409 STALE_ROUND(details: review_round, current_round), 같은 라운드 다른 종류 → 409 ACTION_EXISTS, in_review가 아니면 409 INVALID_STATE, 승인인데 저장분 → 409 PENDING_EDITS, 반영인데 저장분 없음 → 409 NO_PENDING_EDITS. 가짜 API와 같은 순서 |
| 10 | 오류 코드 | 404 DOCUMENT_NOT_FOUND·DRAFT_NOT_FOUND·ACTION_NOT_FOUND·PART_NOT_FOUND, 413 FILE_TOO_LARGE, 415 UNSUPPORTED_FILE_TYPE(확장자, xlsx는 ZIP 매직 바이트), 422 UNKNOWN_SUPPLIER·UNKNOWN_PROPERTY(그 payload의 properties에 없는 키), 429 QUEUE_FULL. 리프가 아닌 클래스 지정은 API가 미리 막지 않고 그래프(invalid_decision)가 판단한다 |
| 10 | 처리 단계 그리기 | uploaded·대기열에서 기다림(processing인데 current_stage 없음) → 업로드만 done. processing → current_stage 앞 done, 그 단계 running. in_review·needs_review → review running. rejected → review까지 done. registered → 전부 done. failed → 그 단계 failed |
| 10 | ActionView.result | review_status는 작업 뒤 상태, review_round는 새 payload의 라운드(멈추지 않았으면 State 값), part_no는 registered일 때만, returned_issues는 새 payload의 feedback 이슈(issues.py 등록부). 재개 때 feedback은 비워지므로 남은 것은 이번 작업이 만든 것이다 |
| 10 | 부품 조회 | 목록은 최근 등록부터(created_at 내림차순, 같으면 품번). `q`는 품번과 속성값에 부분 일치(대소문자 무시). 라벨("육각볼트")은 저장 값이 아니라서 검색되지 않는다. 연결 문서의 linked_at은 운영 DB review_task.updated_at(Neo4j 관계에 시각이 없다). 이 운영 DB에 없는 문서는 목록에서 빠진다 |
| 10 | 업로드 | 서버 이름 `<업로드 폴더>/{doc_id}.{확장자}`(운영 data/uploads, 데모는 임시 폴더). 표시 이름은 경로를 뗀 파일 이름. 크기는 max_bytes+1까지만 읽어 판단한다. 같은 해시의 가장 먼저 올린 문서가 duplicate_of |
| 10 | 실행기 | 자리를 먼저 잡고(`slot()`, 가득 차면 QueueFull) 운영 DB에 쓴 뒤 넣는다. 넣는 순간 processing. 작업 하나의 실패는 failed(+failed_reason)·action failed로 남기고 스레드는 계속 돈다. 닫으면 남은 작업을 마친 뒤 그래프(체크포인터)를 닫는다. 동기 모드는 run_pending()을 부른 스레드에서 돈다 |
| 10 | GoldLibrary | 호출 config의 configurable.thread_id(= review_id) → 운영 DB의 업로드 파일 SHA-256 → 같은 해시의 data/specs 사양서 .llm.json. 검토 건마다 GoldLLM 하나라 set_class 뒤 추출도 순서대로 나온다 |

### 단계 사이에 바뀐 동작

| 언제 | 전 | 후 |
| --- | --- | --- |
| 1 보완 | `approve_blockers` = error 중 reserve·register 단계 제외 | error이고 종류가 state인 이슈(D11). `invalid_decision`도 막지 않는다 |
| 1 보완 | `build_payload`가 기존 품번 값을 인자로 받음 | `DupCandidate.part_values`로 계산(D12). review는 저장소를 조회하지 않는다 |
| 1 보완 | 화면: reserve·register 이슈 옆에 "(직전 승인에서 되돌아옴)" | 승인을 막지 않는 오류를 별도 묶음으로 |
| 2b | Step 1의 임시 온톨로지(`ontology/stub.py`) | 삭제. 운영은 `Neo4jOntologySource`, 테스트는 실제 원본을 컴파일한 기준 스냅샷과 `FakeOntologySource` |
| 2b | `registry run`·`ping`이 Neo4j 없이 돌았음 | 먼저 `registry ontology sync`가 필요하다 |
| 2b | Studio가 스텁으로 돌았음 | 평가용 Neo4j(7688)에도 sync가 필요하다(Step 9 `eval prepare` 전까지 README 명령으로) |
| 4 | parse 스텁이 고정 블록 2개를 줬음(경로 무시) | 실제 파서. `registry ping`과 그래프를 끝까지 돌리는 테스트는 실제 사양서(spec_03)를 넣는다 |
| 5 | map_class·extract 스텁(첫 리프 0.9, 첫 허용 개념) | LLM + 코드 후처리. `registry ping`은 그래프를 돌리지 않고 Neo4j·규칙 버전·파싱만 확인한다(LangSmith trace 1건). `--llm`일 때만 모델을 1회 부른다 |
| 6 | normalize는 병합만, validate는 이슈 없음 | 실제 정규화·검증·재추출. 오류가 있으면 승인이 막힌다(그래프 테스트는 오류 없는 가짜 추출값으로) |
| 7 | dedupe 스텁(후보 없음) | 실제 판정. `RegistryContext.products`가 필요하다(운영 `Neo4jProductRepo`, 테스트·gold `InMemoryProductRepo`). 그래프 테스트의 오류 없는 가짜 추출값(`clean_sample`, 당시 재질 STS304)은 B-10234와 confirmed가 됐다. Step 8에서 재질을 STS316으로 바꿔 confirmed가 되지 않게 했다 |
| 8 | stage_review·reserve_part_no·register 스텁(고정 품번 P-000000, 항상 committed) | 운영 DB 기록, Neo4j 예약(P-000001부터), 등록 트랜잭션. 노드 재시도 정책. `registry reconcile` |
| CR-001 | 신규 품번 `P-000001`(6자리 코드 상수)부터, 시드는 `B-10234`·`B-10235`·`F-2001`(예약 없음) | `settings.part_no`의 11자리. 시드가 `P-00000000001`~`P-00000000003`(`origin=seed`인 `used` 예약)이고 신규는 `P-00000000004`부터. 형식은 `:Sequence`에 기록되고 다르면 예약·seed load가 멈춘다 |
| CR-001 | 등록이 커밋돼도 예약이 `active`로 남음. 반려·연결된 건의 예약도 `active`. 폐기 사유는 이슈 코드(`part_no_collision`만) | 신규 커밋 → `used`, 연결 커밋 → `void(linked)`, 반려 → `void(rejected)`, 충돌 → `void(part_no_collision)`. `void_reservation(review_id, part_no, reason)` → `void_active_reservation(review_id, reason)` |
| CR-001 | review 노드는 Neo4j에 쓰지 않음(의존 `OpsRepo`) | 반려면 `record_resume` 전에 예약을 폐기한다(의존에 `ProductRepo`). 폐기가 실패하면 검토 건이 failed가 되고 `registry retry`로 이어 간다 |
| CR-001 | 빈 번호 찾기가 예약 노드만 봄. `:Sequence`를 되돌리고 예약을 지우면 등록 단계 `part_no_collision`(C2 회귀) | 같은 번호의 `:Part`도 건너뛴다(R2). C2 회귀는 '예약 뒤 다른 경로로 같은 번호의 `:Part`가 생김'으로 재현한다 |
| CR-001 | `link_to` 입력을 그대로 조회 | 공백 제거·NFKC·대문자 뒤 정확 일치. 없으면 `link_not_found`에 `data.format_valid`, 형식이 틀리면 형식 예시 메시지 |
| CR-001 | reconcile은 등록 기록만 검사. migrate는 옛 모양 → 번호마다 노드만 | reconcile이 예약 검사 1~5를 더하고 `--apply`는 1(T8)만 고친다. migrate가 `origin` 채우기(T10)와 `used` 전환(T9)을 더한다. CLI `run`·`resume`·`retry`·`seed load`는 품번 형식 오류를 traceback 없이 안내 메시지와 종료 코드 1로 끝낸다 |
| CR-002 | 시드 `:Part.created_by_review='seed'`, 시드 `REFERS_TO.review_id='seed'`. `:Part`에 출처 속성 없음. reconcile은 `'seed'` 리터럴로 시드를 뺐음 | `:Part.record_origin`(`review`·`seed`·`import`, 처음 만들 때만). 시드에는 `created_by_review`·`REFERS_TO.review_id`가 없다. reconcile은 `record_origin=review`로 고른다 |
| CR-002 | `REFERS_TO`를 다시 연결하면 Neo4j는 `source`·`review_id`를 덮어씀(InMemory는 처음 값 유지) | 두 구현 모두 처음 연결한 쪽의 값이 남는다(`ON CREATE`) |
| CR-002 | seed load가 같은 번호의 `:Part`에 출처 확인 없이 값을 덮어씀 | 출처가 `seed`가 아니면 `SeedError`이고 아무것도 쓰지 않는다. 출처가 없으면 `registry migrate parts --apply` 안내 |
| CR-002 | `PartView.created_by_review`가 문자열(null은 `""`), 화면이 `created_by_review === 'seed'`로 문구를 고름. 계약 `contract_version` "1" | `PartView.origin`(필수)과 `created_by_review: str \| None`, 화면은 `origin` 문구 표. 계약 "2". 출처 없는 품목의 A-09는 409 `PROVENANCE_MISSING`, 옛 버전 payload의 A-04·A-05는 409 `PAYLOAD_OUTDATED` |
| CR-002 | reconcile 검사 1~5, `ReservationAudit`(`reservation_audit.py`). migrate는 `reservations`뿐, 순서 migrate → reconcile | 출처 검사 6·7a·7b·8을 더하고(보고만) 이름을 `RegistryAudit`(`registry_audit.py`)로. `migrate parts`·`migrate review-payloads`를 더하고 순서는 reservations → parts → review-payloads → reconcile |
| CR-003 | set_class가 고정 버전으로 리프를 검사하고 버전을 그대로 둠. sync 뒤 화면 목록(현재 버전)의 새 클래스를 고르면 `invalid_decision(unknown_class)` | 현재 버전 스냅샷으로 검사하고 `ontology_version`을 현재 버전으로 다시 고정한다. 버전이 달랐으면 review 단계 `ontology_changed`. 고정 버전에만 있던 클래스는 이제 `invalid_decision` |
| CR-003 | 컴파일 검사가 참조·순환(`SUBCLASS_OF`)·형식만 봄. family_root 없는 리프, 명명 위반, 클래스 간 표기 충돌이 통과. 개념 코드는 숫자로 시작해도 됨 | lint 오류 L1~L6·경고 W1~W5, 개념 `BROADER` 순환도 오류, 개념 코드는 첫 글자 영문자(`naming.py`) |
| CR-003 | sync 보호는 삭제·이동·자료형 등. 기존 품목의 새 위반은 required·min·max만 보고(`constraint_impacts`). 지운 코드를 다시 써도 조용함 | 사용 중인 개념의 selectable true→false도 막는다. 재검증 보고(`revalidation_impacts`)가 필수·범위·pattern·허용 개념·규칙을 모두 본다(막지 않음). 되살린 코드는 경고 |
| CR-003 | register의 버전 확인이 잠금이 아님(sync와 동시에 돌면 틈) | sync와 register가 현재 `:OntologyVersion`에 같은 쓰기 잠금을 잡고 잠근 뒤 버전을 다시 읽는다. 등록이 이 잠금으로 직렬화된다 |
| CR-003 | 저신뢰 매핑 건은 set_class·reject뿐(온톨로지에 없는 종류는 사실상 반려) | 검토자가 온톨로지 제안을 요청하고(A-17·A-18), 관리자가 CLI로 반영·sync하면 `class_suggestion`으로 이어 간다. 실행기 작업 `propose`는 review_task를 쓰지 않는다. API 시작 때 남은 제안 작업을 `failed(server_restarted)`로 |
| CR-003 | 계약 `contract_version` "2". `DraftView`는 payload + 문서·저장분 | 계약 "3". `DraftView`에 `ontology_proposal`·`class_suggestion`·`can_request_proposal`·`class_assignment`, `DocumentView.proposal_state`. 저장 payload 모양은 그대로(`migrate review-payloads`가 버전만 올린다) |
| CR-003 | `registry ontology sync`는 Neo4j만 씀 | sync CLI가 성공하면 제안 표시(mark-synced)를 부른다(`--allow-dirty`면 안 함). reconcile에 검사 9(제안 상태). 새 명령 `registry ontology proposal list·show·apply·revert·reject·reset·mark-synced` |

### 남은 일

| 대상 | 내용 | 맡을 Step |
| --- | --- | --- |
| 메시지 | 계약 예시(`contract_examples.py`)의 feedback 메시지가 이전 문체("연결할 품번 B-99999이 없다"). 가짜 API는 지웠고 계약 예시는 그대로다 | 계약 예시를 고칠 때 |
| 업로드 화면 | 가짜 API 예시 파일 목록(SAMPLES)을 Step 10에서 지웠다 | 끝 |
| 재시도 정책 | Step 8에서 넣었다. 예외 목록은 코드에 있다(PRD와 다르게 한 것) | 팀 확인 |
| 기록 | CLI `--supplier`의 협력사 코드 검사(`langsmith_thread`는 Step 8에서 기록) | 10 |
| 호출 상한과 재시도 | T10을 D17로 확정하고 반영했다(응답을 받은 호출만 센다) | 끝 |
| 14절 CLI 항목 | 10/30 로컬 compose Neo4j에서 1회 실행(초기화 없음, 실제 모델 Sol). sync·seed load는 변경 없음. spec_01(rv-0004, review_id 01M660GKCSWXEE5KTQTJEHD3GN) approve → P-000001 신규, :Sequence next 2, review_task registered. spec_03(rv-0005, 01M660HZ7JEB12AGAY61JA1F72) edit(재질 SUS304·강도 등급 A2-70) → B-10234 confirmed → link_to 승인 → B-10234 값 그대로, :SourceDoc 연결만 추가, review_action 2건, review_payload 2라운드, 이벤트 llm·code·human·register. 로컬 DB에 P-000001이 남아 있으므로 spec_01을 다시 돌리면 P-000001이 confirmed 중복으로 잡혀야 한다 | 끝 |
| spec_04 실제 점수 | 실제 모델(Sol)은 3회 모두 HexBolt를 경쟁 후보로 답해 매핑 점수 0.75. gold(.llm.json)는 경쟁 후보 없음·0.9다. 경로는 같다(0.70 이상) | 팀 확인(gold를 둘지 고칠지) |
| Stainless 정규화 | Step 6 테스트로 확인(사람이 넣어도, LLM이 넣어도 value=None·candidates·unresolved_concept) | 끝 |
| 사양서 추가 | '후보 없음' 사양서를 늘리면 같은 일이 생길 수 있었다. Step 7 이후에는 dedupe 묶음이 켜져 있어 생기지 않는다 | 끝 |
| gold 묶음 규칙 | Step 6에서 spec_01·08의 dedupe 묶음이 스텁 dedupe(늘 후보 없음)와 우연히 맞아 XPASS로 실패했다. 팀 승인 아래 Step 7까지 유예했고 Step 7에서 해소됐다. PRD 13.1절의 '기대값이 처음 참이 되는 Step' 원칙과 '중복 후보·dedupe 이슈는 dedupe 묶음 / path·최종 정답은 마지막 묶음' 배정이 스텁 우연 일치 때 서로 다른 답을 낸다 | 다음 PRD 개정 |
| null 표기 예시 | PRD Step 6 테스트의 '"Na"처럼 null_token과 부분만 겹치는 값'은 settings의 null_tokens에 "na"가 있어 전체 일치(null)다. 부분 일치 예는 "Na2"로 테스트했다 | v0.3.8 반영(Step 6) |
| stated_none 필수 속성 | 문자열·숫자 속성이 stated_none이면 value=None이고 raw_value(예: "-")가 남아 missing_required가 나지 않는다(PRD 10.5절 판정 그대로). 필수 속성을 '해당 없음'으로 등록할 수 있다 | 팀 확인 |
| PartReservation 그래프 모델 | D20(B안)으로 확정하고 반영했다. 운영 Neo4j는 dry run만(바뀔 노드 0개) | 끝 |
| PRD 수정 | 13.1절(gold 묶음), 부록 A.2(extract 0.3.1·허용값 힌트)·A.4(어휘표 해소)·머리말(이스케이프), Step 0 10번(ping). PRD v0.3.7에 반영됨 | 끝 |
| PRD 11절 호출 상한 | D17에 맞춰 '응답을 받은 호출만 세며, 재시도 정책의 일시 오류 재시도는 세지 않는다'로 고친다. 이번에는 PRD를 고치지 않았다 | v0.3.8 반영(11절 호출 상한) |
| PRD 10.6절 블로킹 조회 | `FIND_CANDIDATES_BLOCKED` 예시에 `USING INDEX p:Part(blocking_key)`를 넣는다(PRD와 다르게 한 것 7행). 이번에는 PRD를 고치지 않았다 | v0.3.8 반영(10.6절 쿼리, 10.3절 고정 DDL·10.4절 5번 awaitIndexes) |
| PRD 11절 타임아웃 | '재시도 정책' 항목에 'LLM 요청 하나의 타임아웃은 `settings.llm.request_timeout`(D18)이고, SDK 내부 재시도는 끈다(D17)'를 더한다. 이번에는 PRD를 고치지 않았다 | v0.3.8 반영(11절 재시도 정책, Step 0 settings) |
| PRD temperature | 부록 A 머리말('생성 설정은 settings.llm(temperature 0, …)')과 Step 0 settings 예시의 `temperature: 0`을 `null`(보내지 않음, D19)로 고친다. 이번에는 PRD를 고치지 않았다 | v0.3.8 반영(부록 A 머리말, Step 0 settings) |
| PRD 10.3절 예약 모델 | `:PartReservation` 속성(part_no, review_id, status, created_at, voided_at, void_reason)과 고유 제약 목록(`PartReservation.review_id` → `PartReservation.part_no`, review_id 인덱스)을 D20으로 | v0.3.8 반영(10.3절 표·고유 제약) |
| PRD 10.6절 예약 순서 | `reserve_part_no`(잠금 → active 조회 → 예약되지 않은 번호까지 순번 올림 → 생성)와 `void_reservation(review_id, part_no, reason)`을 D20으로 | v0.3.8 반영(10.6절, 10.7절 3-3) |
| PRD Step 2a·Step 8 문구 | Step 2a 6번 ddl 목록의 PartReservation 제약을 part_no 고유 + review_id 인덱스로, Step 8 4·5번의 예약·폐기 설명과 C2 회귀 문구를 D20으로 | v0.3.8 반영(Step 2a 6번, Step 8 4·5번·C2 회귀) |
| PRD request_timeout 값 | v0.3.8 변경 3번('임시 120초')과 Step 0 settings 예시(`request_timeout: 120`, '임시값')를 60(D18 갱신)으로 고친다. 이번에는 PRD를 고치지 않았다 | v0.3.9 |
| PRD 10.6절 예약 후보 창 | `reserve_part_no` ④를 '순번부터 후보 1000개를 쿼리 하나로 살펴 첫 빈 번호, 창이 모두 차 있으면 멈춤'으로 고친다('PRD와 다르게 한 것' 8행). 이번에는 PRD를 고치지 않았다 | v0.3.9 |
| 운영 Neo4j 흐름(10/31) | 사실: rv-0001(spec_03) edit(재질 SUS304·강도 등급 A2-70) → 3라운드 approve_blockers 0, B-10234 confirmed → link_to 승인 → registered, B-10234에 :SourceDoc 1개, 새 :Part 없음. rv-0002(spec_06) 첫 검토 set_class·reject만 → set_class HexBolt → 2라운드 차단 0·중복 후보 0 → 승인 → P-000001, :PartReservation active 1, :Sequence next 2. reconcile '어긋난 건 없음' | 끝 |
| 실제 API 확인(10/31) | 사실: uvicorn(127.0.0.1:8011) + 운영 Neo4j·실제 모델로 spec_01~08 업로드 → 8건 첫 검토까지 63.2초(작업 스레드 하나라 차례로). 7건 gold 정답과 같음, spec_06 class null(D21). spec_03 저장 → 반영(0.14초) → 같은 승인 2건 동시 → 202·200 같은 action_id, review_action approve 1건, registered. 단계 평균: map_class 3.8초, extract 5.4초(normalize~review는 관측 간격 0.1초보다 짧음), 대기 최대 54.9초. 남은 in_review 7건(rv-0003·0004·0006~0010)은 10/31 `registry resume --action reject --reject-reason OTHER --comment "Step 10 실제 API 확인용 업로드"`로 반려했다(삭제하지 않음). 운영 DB registered 3·rejected 7, Neo4j :Part 4·:SourceDoc 3·:PartReservation 1 그대로, reconcile '어긋난 건 없음' | 끝 |
| 데모 백엔드 확인(10/31) | 사실: 8건 첫 검토 payload가 gold test 실행과 같다. 처리 요청 40건 동시 → 202 21건(실행 1 + 대기 20), 429 QUEUE_FULL 19건(문서는 uploaded로 남아 다시 처리 가능) | 끝 |
| 포트 8000 | 사실: 이 PC의 127.0.0.1:8000은 `python -m http.server 8000 --directory D:\Onto_PDM`(10/23부터)이 쓰고 있다. 웹 개발 서버의 기본 프록시 대상과 같다. 확인은 8010·8011에서 했다 | 사람이 정리(그 서버를 끄거나 REGISTRY_API_URL) |
| 데모 임시 폴더 | 데모 백엔드를 강제로 끄면(수명 주기 종료 없이) `%TEMP%/registry-demo-*`가 남는다. 정상 종료(Ctrl+C)는 지운다. 시작 시 오래된 폴더 정리는 보류(10/31). 만들 때는 삭제 실패로 다른 서버가 살아 있는지 판단하지 않는다(일부 파일만 지워질 수 있다). 서버가 자기 폴더의 잠금 파일을 잡고 있고, 정리하는 쪽은 그 잠금을 잡을 수 있을 때만 폴더를 지운다 | 보류 |
| 목업 미리보기 | `web/preview/react-mockup.html`은 가짜 API로 만든 마지막 목업 미리보기다. 만드는 스크립트(`build:preview`)를 지웠으므로 더 갱신하지 않는다. `main.tsx`·`ProductsPage.tsx`의 `VITE_ROUTER=memory` 분기(단일 HTML 미리보기용)는 이제 켜는 곳이 없다. 화면 코드라 정리는 보류(10/31) | 보류 |
| 부품 검색 범위 | `q`는 품번·속성값 부분 일치 그대로다(A-08). 속성값은 CR-005의 A-22(분류 + 같음·범위 조건, 정규형 비교)로 찾고, 클래스 라벨로는 분류 트리 패널(CF3)의 거르기(라벨·코드 부분 일치)로 고른다('CR-005 부품 탐색') | 끝(CR-005) |
| CLI 협력사 검사 | 웹 업로드(422 UNKNOWN_SUPPLIER)와 CLI `run --supplier`가 같은 `service.check_supplier`로 검사한다. CLI는 아무것도 기록하기 전에 BadParameter(종료 코드 2)로 멈춘다(`test_cli_run.py`, 10/31) | 끝 |
| PRD Step 10 반영 | 'PRD와 다르게 한 것'의 Step 10 행(source_doc.supplier_part_no·D22, tasks 스트림, 처리 중 저장, 저장분 버리는 시점, 웹 변수·지운 스크립트·productMock 유지, build_backend)을 PRD에 반영한다. 13절 디렉터리의 web/ 줄(package.json scripts, .env.example 변수, scripts/, api/)도 함께 고친다. 이번에는 PRD를 고치지 않았다 | v0.3.9 |
| Step 9 단계별 지연 | 추출 호출 metadata에 `retry_count`를 넣었다(10/30). 첫 실험에서는 재추출이 한 번도 일어나지 않아 `retry_count=1` 표본은 아직 없다 | 끝 |
| Step 9 실험(10/30) | 사실: 데이터셋 `spec-extraction-v0` 8건(split smoke). 실험 `openai:gpt-6.1-sol-cm0.3.0-ex0.3.1-rt0.2.0-3f6818b2`와 extract.md version만 0.3.2로 임시로 바꾼 `openai:gpt-6.1-sol-cm0.3.0-ex0.3.2-rt0.2.0-92fce41b`(둘 다 8건 × 3회, 오류 0). 점수는 둘 다 같다: class_match 0.875, prop_accuracy 1.000, issue_f1 1.000, duplicate_verdict_accuracy 1.000, no_fabrication 0.000. 3회 반복 사이에 바뀐 값은 모든 사양서·필드에서 없다. 예상 호출 최대 144회(8 × 3 × 3 × 2), 실제 LLM 실행 84회(매핑 48, 추출 36) | 끝 |
| spec_06 class_match | 실제 모델이 3회 모두 class_code null로 답했다(gold HexBolt). 둘 다 저신뢰 경로라 issue_f1은 1이다. Step 5 판정은 'HexBolt 또는 null이면 통과'인데 평가자는 정확히 같은지만 본다. 평가자에 허용 답을 둘지, gold를 그대로 둘지 | D21(허용 답을 두지 않음, 보류) |
| 평가 DB 예약 노드 | auto 모드 승인은 dry_run이어도 `reserve_part_no`가 평가 DB에 예약 노드를 남긴다(첫 실험 뒤 6개). `:Part` 수와 시드 지문은 그대로라 다음 실험을 막지 않고, `registry eval prepare`가 지운다 | 팀 확인(그대로 둘지) |
| request_timeout 다시 정하기(D18) | 두 실험의 LLM 지연(성공 84건): class_mapping 중앙값 3.15~3.36초·p99 4.08~4.43초, extract 중앙값 4.09~4.12초·p99 4.54~5.07초, 전체 최댓값 5.07초. 제안: 30초(전체 p99의 약 6배, 노드 3회 최악 90초). 팀이 60초로 정했다(D18 갱신). 재추출 표본은 아직 없다 | 끝(표본이 생기면 다시) |
| LLM 요청 타임아웃 | D18로 `settings.llm.request_timeout: 120`(임시값)을 넣었고 Step 10 전에 60으로 바꿨다 | 끝 |
| 인덱스 계획 테스트 | 원인은 계획기가 `:Class(code)`에서 출발하는 계획을 고른 것(가설 A). 쿼리 힌트와 awaitIndexes로 고쳤다(구현 기록 '정한 세부' 7행 '인덱스 계획') | 끝 |
| CI | GitHub Actions 워크플로는 푸시 후 아직 결과를 확인하지 않았다 | 다음 PR |
| BUG-001 | 업로드 화면 '파일 선택' 버튼으로 고른 파일이 목록에 추가되지 않던 문제를 고쳐 `test/temp`에 머지했다(db44051). 브라우저 확인은 남았다(`docs/changes/BUG-001-upload-file-input.md`) | 사람이 확인 |
| 개발 DB 초기화(CR-001 D-g) | CR-001 전에 만든 개발 DB는 형식 기록이 없고 발급 이력이 있어 예약이 `PartNoFormatUnrecorded`로 멈춘다. 'CR-001 품번 체계'의 절차를 사용자가 직접 실행한다(에이전트는 실행하지 않는다) | 11/02 사용자 지시로 슈퍼바이저가 초기화('3차 묶음 요약') |
| CLAUDE.md 용어 예시 | 용어 절의 품번 예시(`B-10234`, `P-000001`)가 옛 형식이다. 사용자 영역이라 CR-001에서 고치지 않았다. 새 예시는 `P-00000000001` | 11/02 반영(B안, 735874e) |
| 미추적 시드(CR-001 D-h) | `data/demo_seed/`·`data/samples/`는 옛 번호 그대로다. 새 형식으로 바꿀 때의 규칙은 'CR-001 품번 체계'의 '미추적 시드 데이터' | 11/02 `P-00000000004`~`15`로 바꿔 커밋(fba86a7) |
| CR-002 후보 | `:Part.created_by_review='seed'`와 `REFERS_TO.review_id='seed'` 표지값을 없애고 `:Part`에도 출처를 둔다. CR-002(11/01)로 했다: `:Part.record_origin`, 표지값 제거, 처음 출처 보존, reconcile 검사 6·7·8, `migrate parts`·`migrate review-payloads`, 계약 2('CR-002 출처 기록') | 끝 |
| 개발 DB 이전·초기화(CR-002) | 개발 DB에 `'seed'` 표지값과 CR-001 이전 모양 예약이 남아 있다. 'CR-002 출처 기록'의 운영 순서로 이전하거나 CR-001 D-g 절차로 초기화한다. 사용자가 고르고 직접 실행한다(에이전트는 실행하지 않는다) | 11/02 초기화로 끝 |
| `record_origin` 인덱스 | `record_origin`으로 거르는 쿼리는 reconcile(운영 도구)뿐이고 `:Part` 전체를 훑는다. 지금 규모에서는 필요 없다. 규모가 커지면 일반 인덱스를 검토한다(CR-002 9절 미결) | 규모가 커질 때 |
| 시드 묶음 구분 | 다른 시드 묶음(`data/seed/`, `data/demo_seed/`)끼리 같은 번호면 둘 다 `seed`라 서로 덮어쓴다. 시드 묶음을 가르는 기록은 CR-002 범위 밖('CR-002 출처 기록'의 '미추적 시드 묶음') | 11/02 커밋 때 번호가 겹치지 않게 매김(데모 시드는 4~15). 묶음 구분 기록은 여전히 없음 |
| CLAUDE.md 개정(CR-003) | 기획 4.2절 ①~⑤ 문장과 '명령어' 절의 `registry ontology proposal` 한 줄('CR-003 온톨로지 제안 Agent'의 'CLAUDE.md 개정 필요'). 코딩 에이전트는 CLAUDE.md를 고치지 않는다 | 11/02 반영(B안: 사용자 지시로 슈퍼바이저가 고치고 사용자가 승인, 735874e) |
| 일괄 제안 모드(CR-003 2단계) | 반려·저신뢰 건을 묶어 제안한다. '부품이 아님'과 '분류 없음'을 어떻게 가를지(점검 G3)를 그때 정한다 | 2단계 |
| 제안 품질 eval(CR-003 2단계) | 제안 품질 평가 세트(기획 7.2, P7). 지금 테스트는 가짜 LLM뿐이고, 실제 모델 결과는 참고로만 본다 | 2단계 |
| 참고 문서 영향 분석(CR-003 2단계) | `ProposalService`의 `reference_docs`(gold 등 참고 문서의 표기 일치 후보 변화)를 조립에서 넘기지 않는다. 새 표기가 기존 문서의 후보 순위를 바꾸는지는 지금 gold·eval 회귀로만 본다 | 2단계 |
| 웹 승인(CR-003 2단계) | 승인·반영은 CLI(OS 사용자)뿐이다. 웹 승인·역할 검사·자동 PR은 검토자 식별(SSO) 결정 뒤. 그때 `decided_by`의 뜻을 '인증된 사용자 id'로 바꾼다(표 구조는 그대로) | SSO 뒤 |
| 기존 reviewer 필드 길이 | `ProposalRequestIn.reviewer`만 1~200자·공백만 거부(R3)였다. CR-004 D19로 했다: 웹 요청 모델 전부(A-05~A-07·A-12·A-13·A-17·A-19)의 `reviewer`가 `Reviewer`, `comment`가 `Comment` 타입이고 CLI `resume`도 같은 타입으로 검사한다. 그래프 계약 `ReviewDecisionIn`에는 두지 않는다 | 끝 |
| LangGraph 올림(CR-004 6.2 (a)) | 재확인 표시의 미탐 없음 논증은 `stream_mode="tasks"`의 시작 이벤트가 노드 함수보다 먼저라는 전제에 기댄다. LangGraph(지금 1.2.18)를 올릴 때 `tests/unit/test_recheck_watermark.py`의 ⑥·⑩이 회귀 항목이다('CR-004 검토 흐름'의 전제 (a)). 깨지면 워터마크를 읽는 자리를 다시 정한다 | LangGraph를 올릴 때 |
| 사이드바 검토 대기 건수(CR-004) | `Layout`의 메뉴 배지가 아직 A-11(`size=200`)로 받은 쪽의 `in_review`를 센다. A-21 `counts.total`로 바꿀지 정한다(200건을 넘으면 작게 보인다) | 후속(웹) |
| 재확인 표시 시작(CR-004 R4) | 배포 전부터 대기 중인 건은 범위·워터마크가 없어 다음 재판정(dedupe가 도는 재개) 전까지 재확인 표시가 없다. `migrate review-queue`는 묶음만 채운다(블로킹 키를 추정하지 않는다) | 그대로(다음 재판정 뒤 자연 해소) |
| 등록 직렬화 확장(CR-003 S1) | 등록 전체가 `:OntologyVersion` 쓰기 잠금 하나로 직렬화된다. 등록이 많아지면 (a) sync 진행 중 표시 + register는 잠금 없이 재확인 (b) register 잠금 구간을 버전 확인과 커밋 직전 재확인으로 나눔 중 하나를 고른다(설계서 9절) | 등록량이 늘 때 |
| sync가 모든 스냅샷을 읽는 비용 | 되살린 코드 경고와 `Neo4jOntologyHistory`가 `ALL_VERSION_SNAPSHOTS`로 모든 버전의 스냅샷 JSON을 읽어 컴파일 결과로 되살린다. 버전이 많아지면 sync·제안 생성이 느려진다. 코드 이력을 따로 저장하는 방식은 그때 검토한다. 웹의 버전 열람(CR-007, A-29~A-32)은 이 비용을 늘리지 않는다: 목록·메타데이터는 `snapshot`을 참조하지 않는 쿼리(`VERSION_LIST`·`VERSION_META`·`VERSION_PREVIOUS`)로 메타데이터만 읽고, 스냅샷은 상세·스키마·비교가 필요한 버전만 상한 있는 캐시로 읽으며, `ALL_VERSION_SNAPSHOTS`를 부르지 않는다(정적 테스트) | 버전이 많아질 때 |
| 충돌한 approved 정리(CR-003 U7) | 새 코드가 서로 겹치는 approved는 mark-synced·`reconcile --apply`가 자동으로 표시하지 않고 검사 9가 '충돌'로 보고만 한다. 사람이 git 기록으로 반영된 제안을 확인한 뒤 특정 제안을 applied·superseded로 표시하는 CLI는 아직 없다(지금은 커밋 전이면 revert·reject로 정리) | 후속 |
| 데모의 너트 제안(CR-003) | 데모 백엔드의 `GoldLibrary`는 `data/specs`·`data/gold`만 읽고 `tests/fixtures`는 읽지 않는다(운영 코드가 `tests/`에 기대지 않음). 그래서 너트 픽스처 문서는 데모에서 처리부터 되지 않고(같은 `data/specs` 사양서가 없다), `data/specs`의 저신뢰 문서(`spec_06_bolt_generic.md`)는 제안 응답이 없어 `failed(no_prepared_response)`다. 데모에서 제안 카드를 보이려면 `data/` 쪽에 준비된 응답이 필요하다(gold 변경이라 사양 변경) | 팀 확인 |
| 등록 기록 위치 | 등록 순서 7(`register.record_committed`)을 노드 모듈에서 service 층으로 옮길지 검토한다. reconcile이 노드 모듈을 import하는 의존이 생겼다(CR-001 V2) | 후속 |
| reconcile 미검사 | 운영 DB에는 있고 Neo4j에는 없는 예약 사본(`reserved_part_no`), 이 운영 DB에 없는 검토 건의 `active` 예약은 검사하지 않는다(CR-001 검사 1·2·4·5는 운영 DB에 검토 건이 있는 예약만 본다) | 후속 |
| 체크 디짓 시한(CR-001 D-d) | 넣지 않기로 했다. 넣으려면 형식이 바뀌므로 첫 운영 발급 전에만 바꿀 수 있다 | 첫 운영 발급 전 |
| 재시작 회복(CR-008 F1) | 시작 때 `processing` 검토 건 → `failed(server_restarted)`, `queued`·`running` 작업 → failed, 실패한 재개 작업을 같은 라운드에 다시 넣기(`failed → queued` 조건부). A-06 등의 동작 변경이라 별도 BUG·CR. 그때까지는 `registry retry --from-processing` | 후속(S3) |
| PostgreSQL 이전(CR-008 F2) | M0 승인·M1~M3 구현 완료(CR-009, 11/02). 남은 것은 M4·M5(CR-009 F12)와 개발 DB의 `DATABASE_URL` 전환 시점(사용자 몫) | M4·M5는 요구가 생기면 |
| LLM 429 `Retry-After`(CR-008 F3) | 노드 재시도 정책이 공급자의 `Retry-After`를 따르게 한다 | 작업 스레드 2를 켠 지금부터 |
| 대기 중 단계 표시(CR-008 F4) | 다시 처리·재개가 대기 중일 때 `current_stage`가 이전 실행의 값이라 '처리 중' 단계가 실제와 다르다(`views.stages`) | 화면 개선 때 |
| 체크포인터 `list()` 금지 검사(CR-008 F5) | `get_state_history`·`checkpointer.list`를 끝까지 읽지 않는 호출을 정적 테스트로 막는다 | 다음 실행기 변경 때 |
| 실제 모델 측정(CR-008 F6) | 작업 스레드 2·4로 실제 모델 측정(공급자 429, 호출 지연). 통과하면 `runner_workers` 4 검토 | 비용·비밀 값을 정한 뒤(S2) |
| CLAUDE.md 개정(CR-008 F7) | '명령어' 절에 부하 확인 한 줄. 문안은 CR-008 설계서 '사용자 반영 대기' | 사용자가 반영 |
| CLAUDE.md 개정(CR-006·2차 묶음) | CR-006 설계서 10절 1~4(명령어 `migrate sources`·`reconcile --verify-sources`, 단건 실행 설명, 원칙 16 보충, Studio 보관 폴더)와 문안이 없는 `migrate review-queue`·`retry --from-processing`·이전 순서. 모두 '2차 묶음 요약'의 '사용자 반영 대기 (a)'에 모았다 | 11/02 반영(735874e) |
| 부품 사이의 관계 판정 API(D38의 후속) | D38이 '범위 밖'으로 둔 짝·대체 판정 API·화면 중 **적합성 판정 API는 D40(A-42·A-43)으로 이어진다**(`fit_check`만. 구현은 병렬 진행 중이고 `CONTRACT_VERSION` 6·`contracts/`·웹 타입은 구현에서 올린다). `mates_with`·`substitutes` 판정 API와 `ontology diff`의 관계 변경 표시는 그대로 남는다 | 구현 완료 뒤 사용자 확인 |
| CR-NEXT 머리 모양 U7(D43) | 계약 6 → 7: 읽기 전용 필드 `fixed`를 `ProposedConstraintView`·`SchemaEffectivePropertyView`·`GraphEffectiveProperty`에 더하고 `CONTRACT_VERSION`·`contracts/`·`web/src/contract.gen.ts`·예시·화면 칸을 맞춘다. 끝나면 PRD 9절 표제('contract_version 6')·9.1절·9.2절의 A-18·A-31·A-34 응답 설명을 고친다(U10 체크리스트 남은 항목) | U7(진행 중) |
| CR-NEXT 머리 모양 U9(D43) | 온톨로지 0.19.0 → 0.20.0 내용(`headType`·`head_type` 개념 10개·새 리프 둘·고정 값 5개), `tests/fixtures/ontology` 복사본, `data/gold`의 `headType` 키, 버전 기대값. 사용자가 직접 승인한 작업이라 코딩 에이전트가 `PDM`에 적용한다. 끝나면 PRD #gold(13.1절)·10.1절 예시와 '예정' 표시를 고친다 | U9(U7 뒤) |
| 관계 정의 0.22.0(D45) | 온톨로지 0.21.0 → 0.22.0: `relations.yaml`의 `matesWith`에 `Cable ↔ Connector`(`match: [pinCount]`) 쌍과 정의 문장을 더하고, `tests/fixtures/ontology/relations.yaml` 복사본(픽스처 `ontology.yaml`의 버전 `0.3.0`은 일부러 그대로 둔다), `test_compile` 버전 기대값, 새 시험 `test_relation_cable_connector.py`. `registry ontology sync`는 하지 않았다(머지·검토 뒤 관리자가 한다). 챗봇은 이 쌍을 읽지 않는다. 설계만 한 것: 접시머리볼트·와셔 제외(`CR-NEXT-relation-exclusions.md`) | `ontology sync`는 머지 뒤. 제외 규칙은 Q1 도메인 확인 뒤 |
| CR-NEXT 개발 DB 반영(D43) | 관리자가 U9 병합 뒤 `registry ontology diff` → `sync`, 그 뒤 서버·CLI를 끄고 백업한 다음 `registry migrate fixed-values`(계획 → `--apply`) → `registry reconcile`. 어떤 DB에도 아직 실행하지 않았다(U8은 코드·시험만) | 사람·관리자(U9 병합 뒤) |
| CR-NEXT 재확인 힌트 노이즈(D43) | 고정 값이 다른 클래스의 새 품번 등록에도 대기 건에 '재확인' 표시가 뜰 수 있다(`ops_repo._recheck_condition`·`review_queue.matches`가 `class_codes`를 보지 않는다). 표시 노이즈이고 정합 문제는 아니다. 고치려면 운영 DB(범위 기록·`new_part_event`) 변경이라 별도 승인이 필요하다 | 요구가 생기면(별도 승인) |
| CR-NEXT 미결(D43) | `FLAT HEAD CAP SCREW`의 소켓·접시 구분(CAD 형상 확인 전에는 표기를 걸지 않는다), `driveType`(별도 CR 후보), PDM의 클래스·`fixed` 읽기 경로(설계서 Q13)와 CAD 근거 evidence(Q14), 소켓·버튼·접시 세 리프의 구분이 표기·머리 값에만 기대는 문제(Q10의 후속) | 사용자·PDM과 논의 |

### 작업 방식

- 커밋 메시지와 PR 본문에 Claude 표시(Co-Authored-By 등)를 넣지 않는다. 10/30에 기존 커밋의 표시도 히스토리를 다시 써서 지웠다(팀원 커밋과 파일 내용은 그대로).
- 변경 요청(CR)은 `docs/changes/`에 설계서를 두고 승인받은 뒤 구현한다. 승인본 본문은 고치지 않고, 구현 중 달라진 점은 설계서 끝에 덧붙인다. CR-001은 `test/temp`에서 딴 통합 브랜치(`cr-001`)와 단위별 worktree(U1~U6)로 나눠 했고, 단위를 머지하기 전에 기준선 대비 새 실패가 없는지 확인한다(설계서 8절). CR-002도 같은 방식이다(`cr-002`, U1~U6, U3‖U4 병렬). CR-003도 같다(`cr-003`, U1~U6, U3b‖U4 병렬, U1·U2도 파일이 겹치지 않아 병렬). 머지 전 교차 검토에서 나온 결함은 수정 단위(U2b·U3c·U4b)로 따로 고쳤다.
