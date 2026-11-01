# CR-004 검토 흐름 개선: 재확인 표시·중복 다시 확인, 결정 이력, 검토 사유, 대기 목록

- 상태: **v2(교차 검토 25·db 반영, 슈퍼바이저 opms-56 결정 반영, 2026-11-01).** 사용자가 미결 결정을 슈퍼바이저에게 위임했으므로 이 문서는 묻지 않고 정한 결정과 근거를 적는다
- **v2 변경 요약**(검토 번호: 25 = opms-25, db = opms-db)
  - 25 D1: payload를 기록할 때마다 조회 범위를 지금 State로 다시 계산해 쓰고, 워터마크는 '이번 실행에 dedupe가 돌았으면 이번 값, 아니면 저장된 값(없으면 0)'으로 둔다(D3, 4.6절). retry 미탐 사례를 7.1에
  - 25 D2·db D2: 설계서의 보이지 않는 문자를 모두 백슬래시-u 표기로 바꿨다(바이트 검사 통과). 입력 금지 범위를 CR-003 `draft.HIDDEN_CHARS`·`isprintable`(Cf 포함) 정의와 같게 하고, 그 정의를 새 모듈 `registry/text_safety.py`로 옮겨 함께 쓴다. JSON Schema 패턴에서 `\s`를 없앴다(엔진 차이). U+FEFF·U+200B 표본(D19, 4.1절, 7.1·7.3절)
  - db D1: 이력 결과에 `returned`(reserve·register에서 되돌아온 승인)를 더했다(D17)
  - db D3: 사건 쓰기를 `INSERT … ON CONFLICT(review_id) DO NOTHING`으로(D4, 4.4절)
  - 25 R2: `DraftView.can_recheck`를 `DraftView.resume_actions: list[ResumeAction]`으로 바꿨다. A-19 사전 검사도 같은 함수(`lifecycle.resume_actions_for`). PRD에 `allowed_actions`·`resume_actions`의 뜻을 적는다(D7·D8, U5)
  - 25 R1·db R1: 미탐 없음 논증의 전제 (a)~(d)를 6.2절에 적고 고정했다(테스트 ⑥ 필수, LangGraph 업그레이드 회귀 항목을 DECISIONS에, `sqlite_autoincrement=True`, PostgreSQL 시퀀스 CACHE 1)
  - db R2: 재확인 표시(행)와 `counts.recheck`를 SQL `EXISTS`·창 함수로. Python `review_queue.matches`와 같은 결과임을 표본 테스트로 고정. db R3: 유효 묶음 SQL·Python 동등 테스트. db R4: `_ADD_COLUMNS` 동시 시작의 duplicate column 처리. 25 R3: `group_of`를 바꾸는 변경은 `migrate review-queue --apply` 필수(D12, 4.4절)
  - 사소: `DraftEditsIn.edits` 값 길이 상한(`normalize.max_value_length`, D25), A-20은 결정이 있는 라운드 + 1의 payload만 읽는다, A-21 클래스 필터 안내 문구
  - 9절 '슈퍼바이저가 정할 것' 다섯 항목이 모두 확정됐다(9절 끝). A 번호(A-19~A-21)는 가번호다
- 작성: 2026-11-01. 기준 코드는 test/temp `4418d2e`(CR-003 U7 머지 뒤). 기준 문서는 CLAUDE.md, docs/PRD.md(앵커로 참조), docs/DECISIONS.md, CR-002·CR-003 설계서
- 원문 이슈: 사용자 이슈 목록 #3·#4·#5·#6(1절)
- 계약 버전: 2차 묶음 전체가 `CONTRACT_VERSION` "3" → "4"를 한 번만 올린다. 이 CR의 계약 변경은 4.1절 코드 조각이고, 슈퍼바이저의 C0 계약 단위가 다른 CR과 모아 구현한다
- **승인이 필요한 변경**(CLAUDE.md '멈추고 물어볼 것'. **v2에서 슈퍼바이저가 모두 승인**했다. 최종 보고에 그대로 싣는다)
  - State: `ReviewDecision.action` Literal에 `"recheck"`를 더한다(필드는 그대로, 값 하나)
  - resume 형식: `ReviewDecisionIn.action`의 타입을 새 `ResumeAction`(기존 넷 + `recheck`)으로. interrupt payload(`ReviewPayload`)의 필드·값 규칙은 그대로다(`allowed_actions`도 그대로 넷, D3)
  - 계약(contracts.py): 새 모델(`RecheckIn`, `RecheckHint`, `ReasonItem`, `DuplicatePreview`, `ReviewReasons`, `ReviewQueueQuery`, `ReviewQueueCounts`·`ReviewQueuePage`, `ReviewHistoryEntry`·`ReviewHistoryView`), `DocumentView` 필드 둘, `DraftView.resume_actions`, `ActionKind`에 `recheck`, 요청 모델의 `reviewer`·`comment` 입력 상한(`ProposalRequestIn` 포함)
  - Protocol: `OpsRepo` 메서드 추가 여섯(`new_part_watermark`, `recheck_hints`, `draft_edit_counts`, `list_review_queue`, `review_queue_counts`, `list_review_payload_issues`), 기존 메서드 인자 추가 둘(`record_payload`, `record_registration`), `list_review_actions` 반환 키 하나(4.4절). `ProductRepo`·`OntologySource`·`DocParser`·`LLM`은 그대로
  - 운영 DB 스키마: 새 표 `new_part_event`, `review_task` 열 넷(4.4절)
  - settings.yaml: 새 절 `review_queue`(키 하나)
  - 그래프 분기: `route_after_review`에 `recheck → dedupe` 한 줄, review의 조건 간선 대상에 `dedupe`
- **바꾸지 않는 것**: State 필드 목록, Issue 코드(새 코드 없음), `ReviewPayload` 필드와 `allowed_actions` 값, Neo4j 그래프 모델, `ProductRepo` Protocol, 의존성, `ontology/`, `data/gold`·gold 기대값, 품번 체계, 노드의 `NODE_WRITES`

---

## 1. 배경과 현재 코드

### #3 신규 등록 뒤 같은 부품의 검토 대기 건 재확인

A가 신규 품번으로 등록되면, A와 같은 부품일 수 있는 다른 대기 건 B의 검토 화면은 A의 품번을 모른다. B의 후보 목록은 B의 dedupe가 돈 시점의 것이다.

- 대기 건끼리는 미리 비교하지 않는다(PRD Step 7 4번 'docs/PRD.md:2053', DECISIONS 'docs/DECISIONS.md:90' "대기 건끼리 미리 경고하려면 운영 DB에 검토 대기 블로킹 키를 두는 확장")
- 안전망은 등록 순간의 재판정뿐이다. 신규 등록 트랜잭션이 `:DedupeLock`을 잡고 후보를 다시 점수 매겨 **confirmed**가 새로 보이면 `stale` → dedupe로 돌아간다(`src/registry/nodes/register.py:1-8`, `src/registry/routing.py` `route_after_register`의 `stale → dedupe`)
- 빈틈: A의 품번이 B에게 **suspected**(확정 미만)이면 재판정이 막지 않아 B는 후보를 보지 못한 채 신규로 등록된다. 점수가 기준 미만인 후보는 목록에서 빠지고 상위 `top_k`만 남는다(`src/registry/similarity.py` `score_candidates`: `value < cfg.suspected`면 버리고 `out[: cfg.top_k]`). 그래서 "B의 후보 목록에 A가 없다"는 사실로 재확인 필요 여부를 판정할 수 없다
- 후보 조회 범위는 `(family_root의 하위 클래스, blocking_key)`이고 blocking_key가 없으면 계열 전체다(`src/registry/nodes/dedupe.py:72-74`, `src/registry/stores/product_queries.py:64-78`). blocking_key는 `"<family_root>|<prop>=<value>|…"`이고 :Part에 그대로 저장된다(`src/registry/ontology/compiled.py:167-173`, `product_queries.py:13`)
- 다시 판정하는 길은 지금도 있다. 승인 시 버전 재고정(`repinned → normalize`), edit(`→ normalize`), set_class(`→ extract`), 등록 stale(`→ dedupe`)이다. 담당자가 **값을 바꾸지 않고 중복만 다시** 보는 길은 없다

### #4 승인·반려 메모를 다시 볼 수 없다

- 결정은 운영 DB `review_action.payload`에 결정 dict 그대로 남는다. `comment`·`reject_reason`·`link_to`·`class_code`·`edits`가 들어 있다(`src/registry/nodes/review.py:31-43`의 `record_resume`). 반려·클래스 지정 때 버린 저장분은 `payload.discarded_edits`에 남는다(`src/registry/stores/ops_repo.py` `discard_draft_edits`)
- 계약 `ActionView`(`src/registry/contracts.py:210-216`)는 `action_id, review_id, kind, status, result, error`뿐이라 메모가 없다. 화면은 승인·반려 모달에서 메모를 받기만 한다(`web/src/pages/review/modals.tsx`)
- 등록·반려가 끝난 검토 건은 검토 화면이 "검토 대기 상태가 아닙니다"만 그린다(`web/src/pages/ReviewPage.tsx`의 `draft.document.status !== 'in_review'` 분기)
- `OpsRepo.list_review_actions`(Protocol `ops_repo.py:175`, 구현 `ops_repo.py:552`)는 이력을 주지만 `created_at`이 없다
- 입력 상한: `ApproveIn`·`RejectIn`·`SetClassIn`의 `reviewer: str`, `comment: str = ""`에 길이 제한이 없다(`contracts.py:389-409`). CR-003 `ProposalRequestIn.reviewer`만 1~200자·공백 금지다(`contracts.py:330`, CR-003 후속 R3 "기존 reviewer 필드들은 후속 백로그")

### #5 검토 대기 목록에 검토 사유 표시

- `DocumentView`(`contracts.py:341-359`)에는 상태·단계·라운드·제안 배지만 있다. 왜 멈췄는지(승인 차단 오류, 클래스 미정, 확정 중복)는 검토 화면을 열어야 안다
- 판단 재료는 이미 운영 DB `review_payload`에 있다: `issues`(active 이슈), `approve_blockers`, `allowed_actions`, `duplicates`(`src/registry/decision.py` `build_payload`)
- 목록 조회 비용: `document_view`는 행마다 `get_source_doc`·`current_payload`·`find_earlier_doc`·`latest_action`을 부른다(`src/registry/api/views.py:50-75`). 검토 대기 화면은 `size=200`으로 부르므로(`web/src/pages/ReviewQueuePage.tsx:12`) payload 200건(블록 전체 포함)을 이미 읽는다. 이 CR은 이 비용을 늘리지 않는다(D10)

### #6 검토 대기 목록을 한눈에 보기

- `web/src/pages/ReviewQueuePage.tsx`는 A-11(`status=in_review`, `size=200`)의 표 하나다. 묶음·탭·필터·후보 미리보기가 없다
- A-11(`src/registry/api/routes_documents.py:39-47`)은 `status·page·size`만 받는다. 처리 현황(StatusPage)도 같은 경로를 쓴다
- 200건을 넘으면 화면이 아무 말 없이 잘린다

---

## 2. 목표·비목표

**목표**
1. (#3) 검토 대기 건 B의 마지막 중복 판정 뒤에 B의 후보 조회 범위로 다른 검토 건이 신규 품번을 등록하면, 목록과 검토 화면에 **'재확인 필요'**와 그 품번을 보인다. 담당자는 **'중복 다시 확인'(recheck)** 재개로 값을 그대로 두고 dedupe만 다시 돌려 새 후보가 반영된 화면을 본다
2. (#4) 검토 건마다 결정 이력(누가·언제·무엇을·메모·반려 사유·연결 품번·고친 값·결과)을 API와 화면으로 다시 본다. 등록·반려가 끝난 건도 본다
3. (#5) 목록의 각 검토 건에 서버가 계산한 검토 사유(묶음, 승인 가능 여부, 대표 이슈 코드와 개수, 1순위 후보)를 준다. 이슈 코드는 issues.py 등록부 그대로이고 새 코드 체계를 만들지 않는다
4. (#6) 검토 대기 화면을 탭(전체·승인 가능·조치 필요), 사유 묶음, 클래스·협력사 필터, 1순위 후보 미리보기, 재확인 배지로 바꾼다. 필터·탭·개수·쪽 나눔은 서버가 한다(D11)

**비목표**
- 대기 건끼리의 사전 비교(B와 C가 서로 같은 부품인지). 여전히 하지 않는다(DECISIONS 중복 판정 시점 결정 유지). 이 CR은 '대기 건 ↔ 새로 등록된 품번'만 본다
- 자동 재확인(시스템이 B를 스스로 재개). D5에서 버린다
- 협력사 품번 연결(A가 기존 품번에 연결하며 :SupplierPart를 더한 일)로 생긴 변화의 재확인 표시. reserve·register의 `supplier_part_taken`이 막는다(9절 후속)
- 시드·들여오기(`record_origin=seed|import`)로 생긴 품번의 재확인 표시(9절 후속)
- 목록 조회의 기존 N+1(행마다 payload 읽기) 최적화(9절 후속)
- 검토자 인증. 이력의 `reviewer`는 입력한 이름이다(메모리 '검토자 권한·SSO 미결')
- 이력 CLI 명령

---

## 3. 결정 목록

출처: **설계** = 이 문서에서 정한 것, **원칙 n** = CLAUDE.md 원칙, **PRD** = 앵커.

### 3.1 #3 재확인

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| D1 | '재확인 필요'는 **저장된 표지가 아니라 읽을 때 계산**한다. 재료는 운영 DB의 새 표 `new_part_event`(신규 품번 등록 사건, id는 이 DB 안의 단조 증가 순번)와 `review_task`의 B 쪽 기록 셋(`dedupe_family`·`dedupe_blocking_key`·`dedupe_watermark`)이다. B가 재확인 필요 ⇔ B가 `in_review`이고, `id > B.dedupe_watermark`이며 `review_id ≠ B`인 사건 중 범위가 맞는 것이 있다 | 표지를 저장하면 '언제 지우는가'가 경합을 만든다(B의 dedupe 조회와 A의 커밋이 엇갈리면 표지를 잘못 지운다). 워터마크 비교는 지울 것이 없어 어긋날 수 없다. 모든 재판정 경로(edit·set_class·repin·stale·recheck)가 같은 규칙으로 워터마크를 올린다 | A 커밋 때 B마다 표지 행을 쓰고 B의 stage_review에서 지움(경합에서 표지를 잃음), Neo4j에서 B의 범위로 `created_at` 이후 품번을 행마다 조회(목록에 Neo4j 왕복 200회, 시각 해상도) |
| D2 | **범위가 맞다** = `event.family_root == B.dedupe_family`이고 (`B.dedupe_blocking_key`가 null이거나 `event.blocking_key == B.dedupe_blocking_key`). B가 다시 dedupe를 돌리면 그 품번을 조회할 수 있는가와 같은 뜻이다(blocked 조회는 같은 블로킹 키, 블로킹 값이 없으면 계열 전체) | dedupe의 조회 규칙(`find_candidates`)을 그대로 옮긴 것이라 '다시 돌려도 안 보일 품번'을 알리지 않는다. 블로킹 키 문자열에 family_root가 들어 있어 계열이 다른 키는 같을 수 없다 | blocking_key만 비교(B의 블로킹 값이 없을 때 놓침), 클래스 코드 비교(하위 클래스를 놓침) |
| D3 | 워터마크는 **B의 dedupe 노드가 시작되는 순간** 그래프를 돌린 쪽(`service._drive`)이 읽는다(`max(new_part_event.id)`, 없으면 0). 그래프가 interrupt에서 멈추면 payload와 **한 트랜잭션**에서 범위·워터마크를 쓴다. **(v2, 25 D1) 범위는 payload를 기록할 때마다 지금 State로 다시 계산해 쓴다.** 워터마크는 이번 실행에서 dedupe가 돌았으면 이번에 읽은 값, 돌지 않았으면 저장된 값을 그대로 두고 저장된 값이 없으면 0이다. 워터마크를 올리는 것은 dedupe가 실제로 돈 실행뿐이다 | 워터마크 이하의 사건은 그 Neo4j 커밋이 워터마크를 읽기 전에 끝났으므로 B의 dedupe 조회가 반드시 본다(6.2절). 워터마크 뒤의 사건은 봤을 수도 있지만 표시한다(보수적, 오탐은 무해). payload와 같은 트랜잭션이라 화면의 후보와 워터마크가 어긋나지 않는다. 범위를 매번 다시 쓰는 이유: edit로 블로킹 값이 M8 → M10으로 바뀐 뒤 dedupe(M10)는 돌았는데 interrupt 전에 실패하면, retry는 dedupe 다음 노드부터 이어 이번 실행에 dedupe가 없다. 범위를 '돈 실행에서만' 쓰면 옛 범위(M8)가 남아 M10 신규 등록을 놓친다. 범위는 지금 값으로 쓰고 워터마크는 옛 값(더 작다)을 두면 놓치지 않는다 | dedupe 노드가 운영 DB에 직접 쓰기(실패 시 payload보다 앞선 워터마크가 남음), stage_review에서 읽기(dedupe 조회 뒤라 사건을 놓침), State에 워터마크 필드(State 변경), 범위를 dedupe가 돈 실행에서만 쓰기(v1, retry 미탐) |
| D4 | 사건은 **등록 순서 7(`record_registration`)과 한 트랜잭션**에서, 신규 등록(`link`가 아님)이 커밋됐을 때만 쓴다. 멱등 키는 A의 `review_id`(ULID, 고유 제약)이고 **`INSERT … ON CONFLICT(review_id) DO NOTHING`**으로 쓴다(v2, db D3. 'SELECT 뒤 INSERT'는 reconcile `--apply`와 등록 재실행이 겹치면 고유 제약 위반으로 등록 순서 7 전체가 롤백된다). `part_no`·`blocking_key`(:Part에 저장한 값과 같은 `RegisterRequest.blocking_key`)·`family_root`·`class_code`·`ontology_version`을 남긴다. reconcile `--apply`도 같은 함수(`record_committed`)로 다시 쓴다 | 등록 기록과 사건이 따로 실패하지 않는다. 품번은 Neo4j `:Sequence`에서 온 번호라 운영 DB의 멱등 키로 쓰지 않는다(원칙 13). dry_run·rolled_back·stale·연결은 새 품번이 없다 | 사건을 별도 호출로(둘 사이에 죽으면 사건만 빠짐), part_no 고유 키(원칙 13) |
| D5 | 재확인은 **사람이 누르는 재개 조치 `recheck`**다. 시스템이 B를 스스로 재개하지 않는다 | 자동 재개는 담당자가 보는 중에 라운드를 올려 STALE_ROUND·저장분 stale을 만들고, 대기 건이 많은 계열에서는 등록 한 건마다 dedupe 작업이 줄줄이 생긴다. 사람이 판단할 때 한 번 다시 보면 충분하다 | A 커밋 뒤 실행기가 대상 B마다 recheck 작업을 넣음, 새로고침 없이 표시만(suspected 빈틈이 남음) |
| D6 | `recheck`는 **dedupe → stage_review → review**만 다시 돈다. `apply_decision`은 모든 재개에 공통인 ①(reserve·register 이슈 비움, review 단계 교체)만 하고 다른 State를 바꾸지 않는다. 라우터 `route_after_review`에 `action == "recheck" → "dedupe"`(invalid_decision 검사 다음). 무효화 표(INVALIDATION)에 새 사건을 더하지 않는다(dedupe가 자기 단계를 교체한다) | 값·명세·사람 수정값·추출 시도를 그대로 두고 후보만 지금 마스터로 다시 계산한다. 등록 stale 경로(`register → dedupe`)와 같은 길이라 새 노드가 없다. LLM을 부르지 않는다 | set_class(같은 클래스)로 재추출(LLM 비용, 사람 수정값을 지움), 빈 edit 허용(edit 계약의 뜻이 흐려짐), 새 노드 |
| D7 | **`allowed_actions`(payload)에는 `recheck`를 넣지 않는다**(v2 확정). 재개 값 검증 기준은 새 함수 `lifecycle.resume_actions_for(allowed)` = `allowed` + (추출 뒤면 `recheck`)이고, `lifecycle.resume_actions(state)` = `resume_actions_for(allowed_actions(state))`다. 화면은 새 `DraftView.resume_actions: list[ResumeAction]`(서버가 payload의 `allowed_actions`에 같은 함수를 적용한 값, in_review가 아니면 빈 목록)에 `recheck`가 있는지만 본다(v2, 25 R2). 뜻: `allowed_actions` = 승인 흐름의 주 조치(payload에 저장, gold가 고정), `resume_actions` = 재개로 받는 전체 조치(서버가 읽을 때 계산, 저장하지 않음). PRD #contract에 이 두 문장을 적는다(U5) | gold 기대값(`data/gold/*.json` 체크포인트 `allowed_actions`가 정확히 넷, `tests/gold/test_gold.py:118`)을 바꾸지 않는다(CLAUDE.md 하지 말 것). 저장되는 payload의 값도 그대로라 v3 payload가 변환 없이 v4가 된다. 판단은 lifecycle 한 곳이다(원칙 6). 목록 필드라 조치가 늘어도 필드가 늘지 않는다 | `FULL_ACTIONS`에 recheck(gold 기대값 변경, '하지 말 것'과 충돌), 화면이 `allowed_actions`에 approve가 있으면 버튼을 그림(화면 판단), `can_recheck: bool`(v1, 조치마다 필드가 는다) |
| D8 | 재확인 요청(A-19)은 다른 재개와 같은 멱등·검사 규칙(`action_id = "{review_id}-r{round}"`, 200·STALE_ROUND·ACTION_EXISTS·INVALID_STATE)에 둘을 더한다: `"recheck" not in lifecycle.resume_actions_for(payload["allowed_actions"])`(추출 전)이면 409 `INVALID_STATE`(`details.reason: "not_extracted"`. 화면의 `resume_actions`와 같은 함수), 반영하지 않은 저장분이 있으면 409 `PENDING_EDITS`(승인과 같은 코드, 문장은 '반영하면 중복도 다시 확인합니다'). 저장분을 버리지 않는다 | 저장분이 있으면 A-12 반영(edit)이 normalize부터 돌아 dedupe도 다시 한다. 재확인으로 라운드만 올리면 저장분이 '이전 라운드 것'으로 보인다. 검사는 그래프도 다시 한다(방어) | 저장분을 버림(사람 입력 손실), 저장분을 edit로 함께 반영(재확인의 뜻이 바뀜) |
| D9 | 표시할 새 품번은 사건 순서로 앞의 `settings.review_queue.recheck_part_nos_max`(기본 5)개와 전체 수(`total`)다. 품번만 보이고 라벨은 보이지 않는다 | 목록 조회에서 Neo4j를 읽지 않는다. 블로킹 값이 없는 B는 계열 전체가 범위라 사건이 많을 수 있다. 라벨·비교표는 재확인 뒤 payload의 후보로 본다 | 전부 보임(응답 크기 상한 없음), 라벨 조회(Neo4j 왕복) |

### 3.2 #5·#6 검토 사유와 대기 목록

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| D10 | 검토 사유(`DocumentView.review_reasons`)는 **읽을 때 payload에서** 순수 함수 `review_queue.review_reasons(payload, pending_edit_count)`로 계산한다. `document_view`가 이미 읽는 payload를 쓰므로 조회가 늘지 않는다(저장분 수는 쪽 단위로 한 번에 센다). `in_review`가 아니거나 payload가 없으면 null | payload와 사유가 어긋날 수 없다. 체크포인터를 읽지 않는다(CLAUDE.md). 새 이슈 코드 없이 issues.py 등록부(코드·kind)와 payload의 `approve_blockers`·`allowed_actions`만 쓴다 | 요약 JSON을 review_task에 저장(두 번째 정본, 요약 형식이 바뀔 때마다 이전) |
| D11 | 묶음(`QueueGroup`) 다섯 값은 서버가 정한 순서로 고른다: ① `class_pending` 추출 전(`allowed_actions`에 approve 없음) ② `blocked` `approve_blockers`가 있음 ③ `pending_edits` 반영하지 않은 저장분이 있음 ④ `link_required` confirmed 후보가 있음(신규 불가, 연결로만 승인) ⑤ `approvable`. `approvable`(bool)은 ④·⑤다. 화면은 이 두 값으로 탭·묶음을 그린다 | 화면이 우선순위를 판단하지 않는다. 승인 가능 = approve 허용 + blockers 없음 + 저장분 없음(PRD 9.2 '목업 → 계약 대응'의 `can_approve`)과 같은 뜻이다. confirmed 중복은 승인을 막지 않지만 신규를 막아 담당자 행동이 다르므로 따로 묶는다 | 화면이 issues로 묶음 계산, 이슈 등급만으로 탭(feedback 오류를 차단으로 오인) |
| D12 | **탭·묶음 필터와 개수는 서버가 SQL로** 한다. 그래서 payload에서 계산한 묶음 ①②④⑤를 payload와 같은 트랜잭션에서 `review_task.queue_group`에 저장하고(③은 저장분에 따라 바뀌므로 읽을 때 `EXISTS draft_edit`로 덮는다), 새 목록 경로 A-21이 이 열과 `class_code`·`supplier`로 거르고 센다. 이미 있는 검토 건은 `registry migrate review-queue --apply`로 채운다. 채우기 전인 건(`queue_group` null)은 개수의 `unsummarized`로 세고 '전체' 탭에만 나온다. 사유 자체(D10)는 채우기 전에도 보인다 | 200건을 넘는 대기열에서 화면이 받은 쪽만 묶으면 탭 개수와 쪽 나눔이 틀린다. 저장하는 것은 열 하나뿐이고 정본(payload)과 같은 트랜잭션·같은 함수(`group_of`)라 어긋나지 않는다. 이전 명령은 dry run 기본·멱등이다(CR-002·CR-003 이전 명령과 같은 형식). **(v2, 25 R3) `group_of`나 그것이 읽는 규칙(issues.py의 kind, lifecycle의 차단 판단)을 바꾸는 변경은 배포 절차에 `registry migrate review-queue --apply`를 반드시 넣는다**(저장된 열이 새 규칙보다 늦는다). `MIGRATE_ORDER` 설명과 PRD #ops-db에 이 문장을 둔다 | 화면에서 묶기(200건 넘으면 틀림), 모든 in_review payload를 읽어 Python으로 거름(블록 포함 payload 전체 로드) |
| D13 | 새 목록 경로 **A-21 `GET /review-queue`**를 둔다. A-11은 바꾸지 않는다(처리 현황이 그대로 쓴다). 쿼리는 계약 모델 `ReviewQueueQuery`(FastAPI 쿼리 매개변수 모델, 모르는 매개변수는 422)로 받는다: `tab`(all·approvable·needs_action), `group`, `class`(리프 또는 상위, 현재 스냅샷의 하위 전부. A-08과 같은 뜻), `supplier`, `order`(기본 `oldest`), `page`, `size`(1~200, 기본 50). 응답은 `ReviewQueuePage` = 쪽 + `counts`(탭·묶음·재확인 수, 탭·묶음 필터 적용 전, 클래스·협력사 필터 적용 후) | 대기열은 오래 기다린 건부터 보는 것이 맞다(FIFO). 쿼리 타입을 계약에서 생성해 화면이 같은 Literal을 쓴다. A-11의 뜻을 바꾸면 처리 현황이 흔들린다 | A-11에 매개변수 추가(목적이 다른 두 화면이 한 경로), 개수 전용 경로 따로 |
| D14 | 대표 이슈(`ReviewReasons.reasons`)는 payload `issues`를 코드별로 묶은 것이다(코드, 등록부의 짧은 이름, 등급, kind, 개수). 순서: 승인 차단(error·state) → feedback → 그 밖의 error → warning, 같은 무리 안에서는 처음 나온 단계 순. 짧은 이름은 issues.py 등록부 `IssueCode`에 새 필드 `label`로 둔다(코드 27개 전부, 테스트로 고정). 등록부에 없는 코드(옛 payload)는 이름을 코드 그대로, kind를 `state`로 둔다 | 새 코드 체계가 아니라 기존 코드의 표시 이름이다. 이름이 서버 한 곳에 있어 화면이 코드별 문구표를 두지 않는다 | 화면에 코드 → 문구 표(두 번째 등록부), 이슈 메시지를 그대로(길고 속성마다 다름) |
| D15 | 1순위 후보 미리보기(`top_duplicate`)는 payload `duplicates[0]`(점수 내림차순)의 품번·라벨·점수·판정·경로다. Neo4j를 읽지 않는다 | payload가 이미 라벨(`part_label`)을 계산해 두었다 | 목록에서 마스터 조회 |

### 3.3 #4 결정 이력

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| D16 | 새 경로 **A-20 `GET /reviews/{review_id}/history`** → `ReviewHistoryView`. 상태와 무관하게(등록·반려·실패 포함) 읽는다. 원천은 운영 DB `review_action`(결정)과 `review_payload`(다음 라운드의 이슈)뿐이다 | 등록·반려 뒤에도 메모를 본다(#4의 요지). `/drafts`는 검토 초안이라 끝난 건의 이력에 맞지 않는다. 체크포인터를 읽지 않는다 | `DraftView`에 이력 필드(끝난 건에서 못 봄, 초안 응답이 커짐), `ActionView`에 메모(웹 재개만 있고 CLI 결정이 빠짐) |
| D17 | 결과(`outcome`)는 기록에서 유도한다: 라운드 r의 결정 다음 payload(r+1)가 있으면 위에서부터 ① review 단계에 `invalid_decision`이 있으면 `not_applied` ② (v2, db D1) reserve·register 단계(`lifecycle.INVALIDATION["resume"]`) 이슈가 있으면 `returned`(결정은 반영됐지만 품번 예약·등록에서 되돌아왔다. stale의 `duplicate_appeared`, `supplier_part_taken`, `link_not_found` 등) ③ 그 밖은 `applied`. 다음 payload가 없으면 검토 건 상태가 registered·rejected·needs_review면 `applied`, failed면 `failed`, 그 밖은 `pending`. `returned_issues`는 다음 payload의 feedback 이슈(issues.py 등록부)다 | 웹·CLI·auto 결정을 같은 규칙으로 보인다. 기존 기록(이 CR 전 행)에도 그대로 맞는다. 계약에 맞지 않아 반영하지 않은 결정도 `review_action`에 남으므로(`record_resume`) 구분해야 한다 | review_action에 `applied` 열 추가(옛 행은 모름), api_action 결과만(CLI 결정 빠짐) |
| D18 | 이력 항목은 저장된 결정을 **계약 타입으로 걸러** 만든다(순수 함수 `review_history.history_entries`). 값이 계약에 맞지 않으면(옛 행, Studio 직접 입력) 그 필드만 null·빈 값으로 두고, `action`이 `HistoryAction`이 아니면 항목을 빼고 `omitted`로 센다(로그는 action_id만, 본문은 남기지 않는다). 메모는 `COMMENT_MAX_LEN`자로 자르고 `comment_truncated`로 알린다 | 응답 검증이 옛 데이터 때문에 500이 되지 않는다. 몰래 고치지 않고 잘랐다는 사실을 보인다 | 저장값 그대로(옛 행 하나가 전체 응답을 깨뜨림), 행 생략을 숨김 |
| D19 | **입력 상한**을 웹 요청 모델에 둔다: `reviewer`는 1~200자, 공백만 금지(`Reviewer` 타입), `comment`는 0~1000자(`Comment` 타입). **금지 문자(v2, 25 D2·db D2)는 CR-003 `escape_text(keep_printable=True)`가 '안전'으로 보는 정의와 같다**: `str.isprintable()`이 거짓인 문자(Cc·Cf·Zl·Zp·공백 밖의 Zs·Cn·Co·Cs. 양방향 문자 U+202A~202E·U+2066~2069, 너비 없는 문자 U+200B~200F, U+FEFF가 여기 든다)와 `HIDDEN_CHARS`. 단 `Comment`는 탭·줄바꿈(LF·CR)을 허용한다. 정의를 새 모듈 `registry/text_safety.py`(`HIDDEN_CHARS`·`is_hidden`·`unsafe_chars`)로 옮겨 `proposals/draft.py`가 다시 내보내고 계약 검증기가 함께 쓴다. 판정의 정본은 pydantic `AfterValidator`(Python 함수)이고, JSON Schema `pattern`은 화면이 미리 거르는 보조로 그 부분집합(C0 제어, U+007F~009F, U+200B~200F, U+2028~202E, U+2060~2069, U+FEFF)만 백슬래시-u 표기로 적는다. 패턴에 `\s`·전후방 탐색·유니코드 속성 이스케이프를 쓰지 않는다. 대상: `DraftEditsIn`·`ApplyIn`·`ApproveIn`·`RejectIn`·`SetClassIn`·`RecheckIn`·`ProposalRequestIn`. CLI `registry resume`는 같은 타입을 `TypeAdapter`로 검사한다. **`ReviewDecisionIn`(그래프 계약)에는 두지 않는다** | 이력 화면이 사람 입력을 다시 보이므로 경계에서 막는다(원칙 16의 정신). 금지 정의가 둘이면 어긋난다(CR-003 E35와 같은 정의 하나). 유니코드 범주와 `\s`는 엔진(Rust regex, ECMAScript)마다 달라(U+FEFF는 ECMAScript `\s`에만 든다) 패턴에 넣지 않고 Python으로 판정한다. 패턴 ⊆ 검증기임을 표본 테스트가 고정한다. 패턴의 백슬래시-u 표기는 Rust regex와 ECMAScript(u 플래그) 모두 읽는다. `ReviewDecisionIn`에 두면, 배포 전에 받아 체크포인트에 든 재개 값이 노드 재실행 때 새 규칙으로 `invalid_decision`이 되어 이미 기록한 `review_action`과 State가 어긋날 수 있다 | 상한 없음(현재), ReviewDecisionIn에도 상한, 표시할 때만 거름 |
| D20 | 상한 값 `REVIEWER_MAX_LEN = 200`, `COMMENT_MAX_LEN = 1000`은 contracts.py의 이름 있는 상수다(settings가 아님) | JSON Schema에 들어가는 계약 값이라 내보내기 결과가 설정 파일에 따라 달라지면 안 된다. 200은 CR-003 `ProposalRequestIn`·운영 DB `requested_by String(200)`과 같다. 1000은 메모 두세 문단 | settings.yaml(계약이 환경마다 달라짐) |
| D21 | 화면은 사람·LLM 문자열을 **텍스트 노드로만** 그리고, 메모·이름은 `<bdi>`로 감싸 `whitespace-pre-wrap break-words`로 그린다. 로그·LangSmith 메타데이터에 메모를 새로 넣지 않는다 | React가 이스케이프한다. `<bdi>`는 저장된 옛 값에 양방향 문자가 있어도 주변 표시를 뒤집지 않는다(새 UI 라이브러리 없음) | 서버가 HTML 이스케이프한 문자열(이중 이스케이프), 마크다운 렌더 |

### 3.4 구현 배치

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| D22 | 범위 계산은 새 순수 함수 `similarity.dedupe_scope(snapshot, class_code, values) -> DedupeScope | None` 하나로 한다. dedupe 노드(후보 조회)와 `service._drive`(범위 기록)가 같은 함수를 쓴다. 등록 사건 쪽은 `register.new_part_scope(state, snapshot)`이 같은 함수를 부르고 `link_to`가 있으면 None이다 | 조회와 표시의 범위가 다르면 오탐·누락이 생긴다. 한 곳에서 정의한다 | 각자 계산 |
| D23 | 화면의 새 API 호출 함수(`listReviewQueue`·`recheckDraft`·`getReviewHistory`)와 그 타입 선언, 테스트 대역의 `draftOf` 기본값(`resume_actions`: payload의 `allowed_actions` 그대로. recheck가 필요한 테스트는 직접 준다)은 **C0 계약 단위**가 함께 더한다(v2 확정) | 웹 두 단위(W1 대기 목록 ‖ W2 검토 화면)가 `client.ts`·`fetchStub.ts`에서 겹치지 않는다 | 웹 단위마다 추가(같은 파일 충돌) |
| D25 | (v2, 사소) A-05 저장분 값이 문자열이면 길이가 `settings.normalize.max_value_length`(지금 64)를 넘을 때 422 `INVALID_REQUEST`(`details: {prop_keys, max_length}`)로 막는다. 키 수는 이미 '이 화면에 있는 속성만'(422 `UNKNOWN_PROPERTY`)이라 속성 정의 수를 넘지 않으므로 새 설정이 없다. 검사는 `requests.save_edits`(웹 API 규칙)가 하고 계약 모델에는 두지 않는다 | normalize는 이 길이에서 값을 잘라 정규식을 적용하므로(역추적 방지) 더 긴 값은 잘린 채 검증된다. 이력 화면이 고친 값을 다시 보인다. 계약 스키마가 설정에 따라 달라지면 안 된다(D20) | 계약에 고정 상한(설정과 둘이 됨), 상한 없음 |
| D24 | 새 응답 필드에는 기본값(`= None`, `= False`, `= Field(default_factory=list)`)을 준다. 응답 모델은 serialization 스키마라 생성 타입에서는 여전히 필수다 | C0만 머지된 상태에서도 기존 `document_view`·`draft_view`가 그대로 돈다(뷰 함수를 C0가 고치지 않는다). 채우는 일은 U3가 하고 테스트가 지킨다 | 기본값 없이 C0가 뷰에 None을 채움(C0가 views.py를 만짐) |

---

## 4. 계약 변경, API, 운영 DB·Neo4j

### 4.1 #contract (contracts.py, C0)

`CONTRACT_VERSION`은 묶음 공통으로 "4"(C0가 올린다). 아래는 이 CR이 더하거나 바꾸는 것 전부다.

```python
from typing import Annotated  # 이미 있는 import 줄에 더한다
from pydantic import AfterValidator  # 이미 있는 pydantic import 줄에 더한다
from registry import text_safety  # 표준 라이브러리만 쓰는 새 모듈(아래). 순환 import 없음

# ---- CR-004 검토 흐름(재확인·이력·사유·대기 목록)

ResumeAction = Literal["approve", "edit", "set_class", "reject", "recheck"]  # 재개 값. allowed_actions(ReviewAction)에는 recheck가 없다(D7)
ActionKind = Literal["apply", "approve", "reject", "class", "recheck"]  # 기존 Literal 교체
HistoryAction = Literal["approve", "edit", "set_class", "reject", "recheck", "auto_hold"]  # review_action.action
HistoryOutcome = Literal["applied", "returned", "not_applied", "pending", "failed"]  # returned: v2 db D1(D17)
QueueGroup = Literal["class_pending", "blocked", "pending_edits", "link_required", "approvable"]
QueueTab = Literal["all", "approvable", "needs_action"]
QueueOrder = Literal["oldest", "newest"]

REVIEWER_MAX_LEN = 200  # 운영 DB requested_by String(200)·CR-003 ProposalRequestIn과 같은 상한(D20)
COMMENT_MAX_LEN = 1000  # 승인·반려·클래스 지정·재확인 메모(D20). 화면 textarea maxLength도 이 값(web 상수로 옮긴다)
# 금지 문자의 정본은 Python 검증기다(D19, v2): CR-003 escape_text(keep_printable=True)와 같은 정의
# (str.isprintable() 거짓 = Cc·Cf·Zl·Zp·공백 밖의 Zs·Cn·Co·Cs, 그리고 HIDDEN_CHARS). JSON Schema pattern은 화면이 미리 거르는
# 보조로 그 부분집합만 적는다. 패턴에는 \s·전후방 탐색·유니코드 속성 이스케이프를 쓰지 않는다(Rust regex와 ECMAScript가 다르게 읽는다).
# 패턴 문자열은 백슬래시-u 표기만 쓴다(소스에 보이지 않는 문자를 넣지 않는다. test_source_chars가 지킨다)
_PATTERN_BAD = r"\u0000-\u001F\u007F-\u009F\u200B-\u200F\u2028-\u202E\u2060-\u2069\uFEFF"
_PATTERN_TEXT_BAD = r"\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u200B-\u200F\u2028-\u202E\u2060-\u2069\uFEFF"
_TEXT_ALLOW = frozenset({"\t", "\n", "\r"})  # 메모에만 허용


def _visible_name(value: str) -> str:
    bad = text_safety.unsafe_chars(value)
    if bad:
        raise ValueError(f"쓸 수 없는 문자가 있습니다: {', '.join(bad)}")  # 표기만 싣고 원문은 싣지 않는다
    if not value.strip():
        raise ValueError("공백만으로 된 이름은 쓸 수 없습니다")
    return value


def _visible_text(value: str) -> str:
    bad = text_safety.unsafe_chars(value, allow=_TEXT_ALLOW)
    if bad:
        raise ValueError(f"쓸 수 없는 문자가 있습니다: {', '.join(bad)}")
    return value


Reviewer = Annotated[str, Field(min_length=1, max_length=REVIEWER_MAX_LEN, pattern=rf"^[^{_PATTERN_BAD}]+$"),
                     AfterValidator(_visible_name)]
Comment = Annotated[str, Field(max_length=COMMENT_MAX_LEN, pattern=rf"^[^{_PATTERN_TEXT_BAD}]*$"),
                    AfterValidator(_visible_text)]
```

```python
# src/registry/text_safety.py (새 모듈, C0. 표준 라이브러리만 import한다. contracts.py가 import하므로)
# CR-003 proposals/draft.py의 HIDDEN_CHARS·is_hidden을 그대로 옮기고 draft.py는 여기서 다시 내보낸다(정의 하나, 25 D2·db D2)
HIDDEN_CHARS: tuple[tuple[int, int], ...] = ...  # draft.py의 표 그대로

def is_hidden(ch: str) -> bool: ...

def unsafe_chars(text: str, *, allow: frozenset[str] = frozenset()) -> list[str]:
    """allow 밖에서 str.isprintable()이 거짓이거나 is_hidden인 문자의 표기("U+202E" 형식) 목록. 처음 나온 순, 중복 없음.
    escape_text(keep_printable=True)가 '안전'으로 두는 문자와 정확히 반대다(테스트로 고정)."""
```

```python
class ReviewDecisionIn(ContractModel):
    """Command(resume=...)로 받는 값. state.ReviewDecision과 필드가 같다(auto_hold는 계약에 없다).
    입력 상한(Reviewer·Comment)은 두지 않는다: 체크포인트에 든 옛 재개 값이 재실행 때 새 규칙에 걸리지 않게(D19)."""

    action: ResumeAction  # ← ReviewAction에서 바뀜. 나머지 필드·검증기는 그대로(recheck는 추가 필드가 없다)
    ...
```

요청 모델의 `reviewer`·`comment` 타입만 바꾼다(필드 이름·기본값은 그대로):

```python
class DraftEditsIn(ContractModel):
    edits: dict[str, Scalar]
    reviewer: Reviewer
    review_round: int

class ApplyIn(ContractModel):
    reviewer: Reviewer
    review_round: int

class ApproveIn(ContractModel):
    reviewer: Reviewer
    review_round: int
    link_to: str | None = None
    accept_conflicts: bool = False
    confirm_doc_supplier_part_no: bool = False
    comment: Comment = ""

class RejectIn(ContractModel):
    reviewer: Reviewer
    review_round: int
    reject_reason: RejectReason
    comment: Comment = ""

class SetClassIn(ContractModel):
    reviewer: Reviewer
    review_round: int
    class_code: str
    comment: Comment = ""

class ProposalRequestIn(ContractModel):
    """A-17 요청. reviewer는 Reviewer 타입(1~200자, 공백만·제어 문자 금지. CR-004 D19로 다른 요청과 맞춘다)."""
    reviewer: Reviewer
    review_round: int


class RecheckIn(ContractModel):
    """A-19 중복 다시 확인(recheck). 값은 그대로 두고 dedupe만 다시 돈다(CR-004 D6)."""

    reviewer: Reviewer
    review_round: int
    comment: Comment = ""
```

목록·초안 응답:

```python
class RecheckHint(ContractModel):
    """이 검토 건의 마지막 중복 판정 뒤, 같은 조회 범위(블로킹 키, 없으면 같은 계열)로 다른 검토 건이 신규 등록한 품번(D1·D2).
    화면은 '재확인 필요' 배지와 A-19를 보인다. 품번만 있고 라벨은 재확인 뒤 payload의 후보로 본다(D9)."""

    part_nos: list[str]  # 등록 순, 앞에서 settings.review_queue.recheck_part_nos_max개
    total: int  # 전체 사건 수(part_nos보다 클 수 있다)


class ReasonItem(ContractModel):
    """검토 사유의 대표 이슈 하나. 코드는 issues.py 등록부 그대로다(새 코드 체계가 아니다, D14)."""

    code: str
    label: str  # 등록부의 짧은 이름(IssueCode.label). 등록부에 없는 옛 코드면 code 그대로
    level: Level
    kind: Literal["state", "feedback"]
    count: int  # payload active 이슈 중 이 코드의 수(속성마다 하나씩)


class DuplicatePreview(ContractModel):
    """payload duplicates[0](점수 내림차순)의 요약(D15)."""

    part_no: str
    label: str
    score: float
    verdict: Verdict
    via: Literal["supplier_part_no", "key_props"]


class ReviewReasons(ContractModel):
    """검토 대기 건이 멈춘 이유. 읽을 때 운영 DB의 현재 라운드 payload와 저장분 수로 계산한다(D10·D11). 화면은 판단하지 않고
    group·approvable로 묶고 reasons를 칩으로 그린다."""

    group: QueueGroup
    approvable: bool  # group ∈ {link_required, approvable}: approve 허용 + 차단 오류 없음 + 저장분 없음
    blocker_count: int  # len(payload.approve_blockers)
    pending_edit_count: int
    reasons: list[ReasonItem]  # D14 순서
    returned: bool  # feedback 이슈가 있다(직전 요청이 반영되지 않았거나 되돌아왔다)
    duplicate_count: int
    top_duplicate: DuplicatePreview | None


class DocumentView(ContractModel):
    ...  # 기존 필드 그대로, 끝에 둘을 더한다
    review_reasons: ReviewReasons | None = None  # in_review이고 payload가 있을 때만(D10)
    recheck: RecheckHint | None = None  # in_review이고 재확인할 새 품번이 있을 때만(D1)


class DraftView(ReviewPayload):
    ...  # 기존 필드 그대로, 끝에 하나를 더한다
    # 재개로 받는 전체 조치(D7, v2 25 R2): in_review면 lifecycle.resume_actions_for(allowed_actions), 아니면 []. 저장하지 않는다.
    # allowed_actions(위, payload에 저장)는 승인 흐름의 주 조치이고 gold가 고정한다. 화면은 'recheck' in resume_actions만 본다
    resume_actions: list[ResumeAction] = Field(default_factory=list)


class ReviewQueueQuery(ContractModel):
    """A-21 쿼리(FastAPI 쿼리 매개변수 모델). 모르는 매개변수는 422(extra=forbid)."""

    tab: QueueTab = "all"
    group: QueueGroup | SkipJsonSchema[None] = None  # 주면 tab 안의 묶음이어야 한다(아니면 422)
    class_code: str | SkipJsonSchema[None] = Field(default=None, alias="class", max_length=64)  # 리프 또는 상위(하위 전부)
    supplier: str | SkipJsonSchema[None] = Field(default=None, max_length=64)  # 협력사 코드(A-14)
    order: QueueOrder = "oldest"  # 업로드 시각 기준
    page: int = Field(default=1, ge=1)
    size: int = Field(default=50, ge=1, le=200)  # A-11과 같은 상한

    @model_validator(mode="after")
    def _group_in_tab(self) -> ReviewQueueQuery:
        if self.group is not None and self.group not in QUEUE_TAB_GROUPS[self.tab]:
            raise ValueError(f"{self.group}은(는) {self.tab} 탭의 묶음이 아니다")
        return self


# 탭 → 묶음. review_queue.py와 ops 쿼리가 이 표를 쓴다(get_args는 typing에서 import). 검증기는 호출 때 이 이름을 읽으므로
# 클래스 정의 뒤에 둬도 된다
QUEUE_TAB_GROUPS: dict[str, frozenset[str]] = {
    "all": frozenset(get_args(QueueGroup)),
    "approvable": frozenset({"link_required", "approvable"}),
    "needs_action": frozenset({"class_pending", "blocked", "pending_edits"}),
}


class ReviewQueueCounts(ContractModel):
    """탭·묶음 필터 적용 전, 클래스·협력사 필터 적용 후의 in_review 건수(D13)."""

    total: int  # = approvable_total + needs_action_total + unsummarized
    approvable_total: int  # link_required + approvable ('승인 가능' 탭)
    needs_action_total: int  # class_pending + blocked + pending_edits ('조치 필요' 탭. unsummarized는 '전체' 탭에만)
    class_pending: int
    blocked: int
    pending_edits: int
    link_required: int
    approvable: int
    unsummarized: int  # queue_group이 비어 있는 건(registry migrate review-queue 전, D12). '전체' 탭에만 나온다
    recheck: int  # 재확인 표시가 있는 건


class ReviewQueuePage(Page[DocumentView]):
    counts: ReviewQueueCounts


class ReviewHistoryEntry(ContractModel):
    """review_action 한 행(D16~D18). 사람 입력 문자열은 화면이 텍스트로만 그린다(D21)."""

    action_id: str
    review_round: int  # 결정할 때 본 라운드
    action: HistoryAction
    reviewer: str
    decided_at: str  # review_action.created_at
    comment: str  # "" = 메모 없음. COMMENT_MAX_LEN자로 자른 값
    comment_truncated: bool
    reject_reason: RejectReason | None
    class_code: str | None  # set_class
    link_to: str | None  # approve(연결)
    accept_conflicts: bool
    confirm_doc_supplier_part_no: bool
    edits: dict[str, Scalar]  # edit(서버에 반영한 값)
    discarded_edits: dict[str, Scalar]  # reject·set_class 때 버린 저장분
    outcome: HistoryOutcome  # D17
    returned_issues: list[IssueView]  # 다음 라운드 payload의 feedback 이슈


class ReviewHistoryView(ContractModel):
    """A-20. 상태와 무관하게 읽는다."""

    review_id: str
    review_no: str
    status: DocStatus
    part_no: str | None  # registered일 때
    entries: list[ReviewHistoryEntry]  # 라운드순
    omitted: int  # 계약에 맞지 않아 뺀 기록 수(D18)
```

목록 갱신:

```python
REQUEST_MODELS = (ReviewDecisionIn, DraftEditsIn, ApplyIn, ApproveIn, RejectIn, SetClassIn, ProposalRequestIn,
                  RecheckIn, ReviewQueueQuery)
RESPONSE_MODELS = (..., ReviewQueuePage, ReviewHistoryView)  # 기존 목록 끝에 둘
```

C0의 함께 할 일(이 CR분): `contract_examples.py`에 예시 `resume.recheck`, `ActionView.recheck_done`, `DocumentView.spec03_in_review`(review_reasons·recheck 채운 것), `ReviewQueuePage.example`, `ReviewHistoryView.registered`(approve 메모·되돌아옴·invalid 결정 포함), 422 예시 하나(`reviewer` 공백), `DraftView` 예시의 `resume_actions`. `src/registry/text_safety.py`(새, `proposals/draft.py`의 정의를 옮기고 draft.py는 다시 내보냄). `web/src/api/client.ts`의 함수 셋과 그 타입 선언, `fetchStub.draftOf`의 `resume_actions` 기본값(payload의 `allowed_actions` 그대로, D23). `state.ReviewDecision.action` Literal에 `"recheck"`(State 동기화 테스트가 `ResumeAction` + `auto_hold`와 비교).

```ts
// web/src/api/client.ts (C0)
// A-19 중복 다시 확인
export const recheckDraft = (reviewId: string, body: RecheckIn) => request<ActionView>('POST', `/drafts/${seg(reviewId)}/recheck`, body);
// A-20 결정 이력(상태와 무관)
export const getReviewHistory = (reviewId: string) => request<ReviewHistoryView>('GET', `/reviews/${seg(reviewId)}/history`);
// A-21 검토 대기 목록. class는 예약어라 키 이름을 문자열로 둔다
export const listReviewQueue = (params: Partial<ReviewQueueQuery> = {}) =>
  request<ReviewQueuePage>('GET', `/review-queue${qs(params as Record<string, string | number | undefined>)}`);
```

저장된 `ReviewPayload`의 모양·값 규칙은 바뀌지 않는다. v3 payload는 버전 값만 바꾸면 v4로 검증된다(`registry migrate review-payloads --apply`, 변환 규칙 없음). `tests/fixtures/contracts_v3/` 사본은 C0가 둔다(CR-003의 v2 사본과 같은 방식).

### 4.2 #state·#graph·#routing·#nodes

- **State**(`src/registry/state.py`): `ReviewDecision.action`에 `"recheck"`. 필드 목록 변경 없음
- **#graph**(`src/registry/graph.py:65`): `add_conditional_edges("review", routing.route_after_review, ["review", "extract", "normalize", "dedupe", "reserve_part_no", END])`. PRD 그림에 `review -->|recheck · 중복만 다시| dedupe`
- **#routing**(`src/registry/routing.py` `route_after_review`): invalid_decision 검사 바로 다음에

  ```python
  if action == "recheck":
      return "dedupe"  # 값은 그대로, 후보만 지금 마스터로 다시 계산한다(CR-004 D6)
  ```
  PRD 8절 표에 행 `| | recheck | dedupe → stage_review → review |`
- **lifecycle**(`src/registry/lifecycle.py`):

  ```python
  RECHECK = "recheck"

  def resume_actions_for(allowed: Sequence[str]) -> list[str]:
      """재개로 받는 전체 조치(D7). allowed는 allowed_actions(State에서 계산한 값이나 payload에 저장된 값)다.
      중복 다시 확인(recheck)은 추출 뒤(allowed가 FULL_ACTIONS를 모두 포함)에만 더한다.
      decision(재개 값 검증)·views(DraftView.resume_actions)·requests(A-19 사전 검사)가 이 함수 하나를 쓴다."""
      return [*allowed, RECHECK] if set(FULL_ACTIONS) <= set(allowed) else list(allowed)

  def resume_actions(state: Mapping[str, Any]) -> list[str]:
      """재개 값 검증 기준(State). payload의 allowed_actions(승인 흐름의 주 조치)와 다르다(D7)."""
      return resume_actions_for(allowed_actions(state))
  ```
  `allowed_actions`의 docstring에서 '재개 값 검증 기준' 문구를 `resume_actions`로 옮기고 'payload에 저장, gold가 고정하는 승인 흐름의 주 조치'라고 적는다
- **decision**(`src/registry/decision.py` `_contract_error`): `allowed = lifecycle.resume_actions(state)`로 바꾼다. 메시지의 허용 조치 목록도 이 값이다. `apply_decision`에는 분기를 더하지 않는다(recheck는 ①만, ⑥ repinned=False). `ACTION_LABELS`(issues.py)에 `"recheck": "중복 다시 확인"`
- **NODE_WRITES·NODE_STAGES**: 변경 없음(review가 이미 decision·issues_by_stage·review_round를 쓴다. dedupe는 duplicates·dedupe 단계)
- **auto 모드**: `auto_decide`는 recheck를 내지 않는다
- **dedupe 노드**(`src/registry/nodes/dedupe.py:70-75`): 조회 범위를 `similarity.dedupe_scope`로 얻는다(동작 동일, D22)

```python
# src/registry/similarity.py
@dataclass(frozen=True)
class DedupeScope:
    family_root: str
    blocking_key: str | None  # None이면 계열 전체 조회

def dedupe_scope(snapshot: CompiledOntology, class_code: str | None,
                 values: Mapping[str, PropValue]) -> DedupeScope | None:
    """dedupe의 후보 조회 범위. 클래스가 없거나 family_root가 없으면 None(조회하지 않는다).
    dedupe 노드·service(범위 기록)·register(신규 등록 사건)가 같은 함수를 쓴다(CR-004 D22)."""
```

### 4.3 #web-api

| ID | 메서드 · 경로 | 하는 일 | 쓰는 것 | 응답 |
| --- | --- | --- | --- | --- |
| A-19 | `POST /drafts/{review_id}/recheck` (`RecheckIn`) | 중복 다시 확인. 값은 그대로 두고 dedupe부터 다시 돌아 다음 라운드로 멈춘다. 저장분을 버리지 않는다 | 실행기 → `Command(resume=recheck)` | 202 `ActionView`(kind `recheck`), 200(같은 action_id·같은 종류), 404 `DRAFT_NOT_FOUND`, 409 `STALE_ROUND`·`ACTION_EXISTS`·`INVALID_STATE`(`details.status`, 또는 `details.reason: "not_extracted"`)·`PENDING_EDITS`(`details.prop_keys`), 422 `INVALID_REQUEST`, 429 `QUEUE_FULL` |
| A-20 | `GET /reviews/{review_id}/history` | 결정 이력. 상태와 무관 | `OpsRepo.list_review_actions`, `OpsRepo.list_review_payload_issues`, `OpsRepo.get_review_task` | 200 `ReviewHistoryView`, 404 `DRAFT_NOT_FOUND` |
| A-21 | `GET /review-queue?tab=&group=&class=&supplier=&order=&page=&size=` | 검토 대기 목록(in_review만). 필터·탭·개수·쪽 나눔은 서버가 한다 | `OpsRepo.list_review_queue`·`review_queue_counts`·`recheck_hints`·`draft_edit_counts`, 현재 스냅샷(`class`의 하위) | 200 `ReviewQueuePage`, 422 `INVALID_REQUEST`(모르는 매개변수, tab 밖의 group, 범위 밖 size) |

- **A-19 검사 순서**(`requests.resume`, 기존 순서에 둘): 같은 action_id·같은 종류 → 200 → 라운드가 다르면 409 `STALE_ROUND` → 같은 라운드 다른 종류 → 409 `ACTION_EXISTS` → `in_review`가 아니면 409 `INVALID_STATE` → **recheck이고 `"recheck" not in lifecycle.resume_actions_for(payload["allowed_actions"])`면 409 `INVALID_STATE`(`reason: not_extracted`)**(v2, 25 R2. 다른 종류의 사전 검사는 지금처럼 그래프에 맡긴다. 이미 있는 409·invalid_decision 동작을 바꾸지 않기 위해서다) → approve·**recheck**이고 저장분이 있으면 409 `PENDING_EDITS` → 실행기 자리 → 202. `DECISION_ACTION["recheck"] = "recheck"`, `JobKind`·`PIPELINE_KINDS`에 `recheck`, `DISCARDS_DRAFTS`는 그대로. PENDING_EDITS 문장은 종류별로: 승인은 기존 문장, 재확인은 "반영하지 않은 저장분이 있습니다. 서버에 반영하면 중복도 다시 확인합니다"
- **A-16**: `kind`에 `recheck`가 온다. 결과는 기존과 같다(보통 `review_status=in_review`, 다음 라운드)
- **A-20 조립**: 라우트(`api/routes_history.py`, 새 파일)는 `review_history.history_view(ops, review_id)`를 부르고 없으면 404만 한다. 이 함수가 `get_review_task`·`list_review_actions`를 읽고, **결정이 있는 라운드 r마다 r+1의 payload만**(`list_review_payload_issues(review_id, rounds)`, v2 사소) 읽어 순수 함수 `history_entries`로 만든다. 라벨·판단 없음
- **A-21 조립**: 라우트(`api/routes_queue.py`, 새 파일)는 `requests.review_queue(svc, query)`만 부른다. 그 함수가 `class`를 현재 스냅샷의 `descendants`로 펼치고(A-08과 같은 뜻, 모르는 클래스면 빈 목록 → 0건), ops로 쪽·개수를 읽고, `requests.documents`로 `DocumentView`를 만든다(검토 사유·재확인 포함). 재확인 수(`counts.recheck`)와 행의 재확인 표시는 SQL로 한다(v2, db R2. `review_queue_counts`의 `recheck`, `recheck_hints`). payload를 읽지 않는다. 클래스 필터는 `review_task.class_code` 기준이라 클래스가 정해지지 않은 건(저신뢰 매핑의 분류 없음)은 빠진다. 화면이 이를 안내한다(5.1절)
- **A-01·A-03·A-11·A-04의 `document`**: `DocumentView.review_reasons`·`recheck`가 함께 채워진다(같은 `requests.documents`). A-11 경로·매개변수는 그대로
- **A-04**: `DraftView.resume_actions` = `lifecycle.resume_actions_for(payload["allowed_actions"]) if task.status == "in_review" else []`
- **A-05**(v2, D25): `requests.save_edits`가 문자열 값의 길이를 `settings.normalize.max_value_length`와 비교해 넘으면 422 `INVALID_REQUEST`(`details: {prop_keys, max_length}`, 값 원문 없음). 키 수는 기존 422 `UNKNOWN_PROPERTY`가 화면의 속성으로 묶는다
- **오류 본문**: 모두 기존 형식(`{"error": {code, message, details}}`). 새 오류 코드 없음(`INVALID_STATE`의 새 `details.reason` 값 `not_extracted` 하나)

### 4.4 #ops-db (U1, U4)

**새 표 `new_part_event`**(create_all이 만든다)

```python
class NewPartEventRow(Base):
    """CR-004. 검토 건이 신규 품번을 등록한 사건. 등록 순서 7(record_registration)과 한 트랜잭션에서 쓴다.
    id는 이 운영 DB 안의 순서(검토 대기 건의 dedupe_watermark와 비교)일 뿐 다른 저장소의 키로 쓰지 않는다(원칙 13).
    멱등 키는 등록한 검토 건의 review_id(ULID)다. 추가만 하고 지우지 않는다."""

    __tablename__ = "new_part_event"
    __table_args__ = (UniqueConstraint("review_id", name="uq_new_part_event_review"),
                      Index("ix_new_part_event_family", "family_root", "id"),
                      # SQLite가 지운 행의 rowid를 다시 쓰지 않게(AUTOINCREMENT). 워터마크는 id가 줄지 않는다는 전제다(6.2 (b))
                      {"sqlite_autoincrement": True})

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(26))
    part_no: Mapped[str] = mapped_column(String(32))
    class_code: Mapped[str] = mapped_column(String(64))
    family_root: Mapped[str]  # 길이 제한 없음(PostgreSQL에서 길이 초과로 등록 기록이 실패하지 않게)
    blocking_key: Mapped[str | None]  # :Part.blocking_key와 같은 값(RegisterRequest.blocking_key)
    ontology_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[str] = mapped_column(default=_now)
```

**`review_task` 새 열 넷**(모두 null 허용). 이미 있는 파일에는 `_ADD_COLUMNS`(고정 DDL)가 더한다

```python
# ReviewTaskRow
queue_group: Mapped[str | None] = mapped_column(String(16))  # CR-004 D12. 현재 payload의 묶음(pending_edits 제외)
dedupe_family: Mapped[str | None]  # CR-004 D3. 마지막 dedupe의 조회 범위
dedupe_blocking_key: Mapped[str | None]
dedupe_watermark: Mapped[int | None]  # 마지막 dedupe 노드가 시작될 때의 max(new_part_event.id)

_ADD_COLUMNS = (
    ("source_doc", "supplier_part_no", "ALTER TABLE source_doc ADD COLUMN supplier_part_no VARCHAR"),
    ("review_task", "queue_group", "ALTER TABLE review_task ADD COLUMN queue_group VARCHAR(16)"),
    ("review_task", "dedupe_family", "ALTER TABLE review_task ADD COLUMN dedupe_family VARCHAR"),
    ("review_task", "dedupe_blocking_key", "ALTER TABLE review_task ADD COLUMN dedupe_blocking_key VARCHAR"),
    ("review_task", "dedupe_watermark", "ALTER TABLE review_task ADD COLUMN dedupe_watermark INTEGER"),
)
```

SQLite·PostgreSQL 공통 문법만 쓴다. 기존 표에 인덱스를 더하지 않는다(9절 후속). `ReviewTaskRecord`에 네 키를 더하고 `_task_record`가 채운다.

**`_add_missing_columns` 동시 시작**(v2, db R4): 프로세스 둘(API와 CLI)이 동시에 시작해 둘 다 '열 없음'을 보고 ALTER하면 뒤쪽이 duplicate column으로 실패한다. 열마다 자기 트랜잭션(`engine.begin()`)에서 ALTER하고, DB 오류(`OperationalError`·`ProgrammingError`)가 나면 `inspect`를 새로 만들어 다시 살펴본다. 열이 이제 있으면 넘어가고, 없으면 원래 오류를 다시 던진다. 한 번에 한 열이라 실패해도 앞 열은 남고 다음 시작이 이어 간다.

**사건 쓰기**(v2, db D3): `record_registration`은 `new_part`가 있으면 방언의 insert 구문으로 `INSERT … ON CONFLICT (review_id) DO NOTHING`을 쓴다(`sqlalchemy.dialects.sqlite.insert`·`sqlalchemy.dialects.postgresql.insert`의 `on_conflict_do_nothing(index_elements=["review_id"])`, `session.bind.dialect.name`으로 고른다. 그 밖의 방언은 엔진을 만들 때 `NotImplementedError`). 문자열 조립 없음.

**PostgreSQL 전제**(6.2 (c)): `new_part_event.id`의 시퀀스는 CACHE 1(기본값)이다. 다중 세션이 번호를 미리 받아 두는 CACHE > 1이면 id 순서와 발급 시각 순서가 크게 어긋나 6.2절 논증이 성립하지 않는다. 이전 스크립트·운영 문서에 이 전제를 적고, PostgreSQL 전환 때 `test_ops_schema`에 시퀀스 `cache_size = 1` 확인을 더한다.

**OpsRepo Protocol 변경**(기존 메서드의 인자 추가는 기본값이 있어 하위 호환)

```python
class OpsRepo(Protocol):
    # ---- 기존 메서드 인자 추가(U1)
    def record_payload(self, review_id: str, review_round: int, payload: Mapping[str, Any], *,
                       queue_group: str | None = None, dedupe: Mapping[str, Any] | None = None) -> None:
        """한 트랜잭션: payload 행(같은 라운드는 덮어씀) + review_task.queue_group(주면) + dedupe 범위 셋
        (dedupe = {family_root, blocking_key, watermark}. 주면 셋을 그대로 쓰고, None이면 건드리지 않는다.
        watermark가 None이면 범위 둘만 쓰고 저장된 워터마크를 두며, 저장된 값도 없으면 0을 쓴다(v2, D3)).
        review_task가 없는 실행(Studio)은 payload만 쓴다."""

    def record_registration(self, review_id: str, part_no: str, final_values: Mapping[str, Any],
                            events: list[Mapping[str, Any]], *, new_part: Mapping[str, Any] | None = None) -> None:
        """기존 등록 순서 7에 더해, new_part({class_code, family_root, blocking_key, ontology_version})를 주면
        같은 트랜잭션에서 new_part_event를 INSERT … ON CONFLICT(review_id) DO NOTHING으로 쓴다(v2, db D3)."""

    # ---- CR-004 대기열(U1)
    def new_part_watermark(self) -> int:
        """max(new_part_event.id). 없으면 0."""

    def recheck_hints(self, review_ids: Sequence[str], cap: int) -> dict[str, tuple[list[str], int]]:
        """검토 건마다 (재확인할 새 품번 앞 cap개(id순), 전체 수). 사건이 없는 건은 키가 없다(v2, db R2).
        한 문장: review_task t JOIN new_part_event e ON 재확인 조건(아래) WHERE t.review_id IN (...),
        ROW_NUMBER() OVER (PARTITION BY t.review_id ORDER BY e.id) ≤ cap인 행과 COUNT(*) OVER (PARTITION BY t.review_id).
        창 함수는 SQLite 3.25+·PostgreSQL 공통이다."""

    def draft_edit_counts(self, review_ids: Sequence[str]) -> dict[str, int]:
        """검토 건마다 저장분(draft_edit) 수. 없는 건은 키가 없다."""

    def list_review_queue(self, *, groups: Collection[str] | None, include_unsummarized: bool,
                          class_codes: Sequence[str] | None, supplier: str | None, order: str, page: int,
                          size: int) -> tuple[list[ReviewTaskRecord], int]:
        """status=in_review. 묶음은 '유효 묶음'(queue_group이 link_required·approvable이고 저장분이 있으면 pending_edits)으로
        거른다. groups None = 묶음으로 거르지 않음. include_unsummarized면 queue_group null도 넣는다.
        class_codes None = 거르지 않음, [] = 0건. order: oldest·newest(source_doc.uploaded_at, review_id)."""

    def review_queue_counts(self, *, class_codes: Sequence[str] | None, supplier: str | None) -> dict[str, int]:
        """유효 묶음별 in_review 건수 + "unsummarized"(queue_group null) + "recheck"(재확인 조건의 EXISTS가 참인 건).
        키는 QueueGroup 다섯과 unsummarized·recheck. 한 문장(묶음마다 func.sum(case(...)))."""

    # ---- CR-004 이력(U4)
    def list_review_actions(self, review_id: str) -> list[dict[str, Any]]:
        """기존 반환에 "created_at"을 더한다(라운드순)."""

    def list_review_payload_issues(self, review_id: str, rounds: Sequence[int]) -> dict[int, list[dict[str, Any]]]:
        """주어진 라운드의 payload issues만(없는 라운드는 키가 없다). 이력의 결과 유도(D17)에만 쓴다. A-20은 결정이 있는
        라운드 + 1만 넘긴다(v2 사소, 모든 라운드의 블록을 읽지 않게)."""
```

'유효 묶음'은 방언 전용 JSON 함수 없이 SQLAlchemy `case()`·`exists()`로 만든다(`case((and_(queue_group.in_(("link_required","approvable")), exists(draft_edit where review_id)), "pending_edits"), else_=queue_group)`). 개수는 묶음마다 `func.sum(case(...))`로 한 문장에 센다. Python `review_queue.effective_group`과 같은 규칙이라 둘이 같은 결과임을 표본 표(묶음 다섯 × 저장분 있음·없음 × null)로 테스트한다(v2, db R3).

**재확인 조건(SQL)**(v2, db R2): `EXISTS (SELECT 1 FROM new_part_event e WHERE e.family_root = t.dedupe_family AND e.id > t.dedupe_watermark AND e.review_id <> t.review_id AND (t.dedupe_blocking_key IS NULL OR e.blocking_key = t.dedupe_blocking_key))`. `t.dedupe_family`가 null이면 비교가 거짓이라 표시하지 않는다(의도). `review_id <> t.review_id`는 둘 다 NOT NULL 열이라 null 비교 문제가 없다(CR-002 D4는 Cypher 출처 속성의 규칙이고 여기는 운영 DB의 NOT NULL 키다). 인덱스 `ix_new_part_event_family(family_root, id)`를 쓴다. Python `review_queue.matches(scope, event)`는 이 조건의 정의 문서이자 테스트 기준이고, 같은 표본(같은 계열·같은 키, B 키 null, 다른 키, 다른 계열, 이벤트 키 null, 워터마크 경계 =·+1, 자기 자신, 범위 null)에서 SQL과 결과가 같음을 테스트한다.

**이전**: `registry migrate review-queue [--apply]`(새 모듈 `src/registry/queue_migration.py`, `ops_commands.MIGRATE_REVIEW_QUEUE`). in_review 검토 건마다 현재 payload로 `review_queue.group_of`를 계산해 `queue_group`이 다르면 고친다. 기본 dry run(바꿀 건수·건 목록만 출력), `--apply`는 한 트랜잭션에서 '읽은 라운드가 그대로인 건'만 쓴다(그 사이 새 라운드가 생긴 건은 record_payload가 이미 맞게 썼다). 다시 돌리면 0건. `MIGRATE_ORDER`를 `reservations → parts → review-payloads → review-queue → reconcile`로. **`review_queue.group_of`나 그것이 읽는 규칙(issues.py kind, lifecycle 차단 판단)을 바꾸는 변경은 배포 때 `registry migrate review-queue --apply`가 필수다**(v2, 25 R3. `ops_commands.MIGRATE_REVIEW_QUEUE` 주석과 PRD #ops-db에 같은 문장). 범위·워터마크는 채우지 않는다: 기존 대기 건은 다음 재판정(어떤 재개든 dedupe가 돌면) 뒤부터 재확인 표시가 생긴다(9절 R4. payload의 속성값으로 블로킹 키를 다시 만드는 추정을 하지 않는다)

### 4.5 #neo4j·#storage: 변경 없음

새 라벨·속성·쿼리 없음. `:DedupeLock`·stale 재판정은 그대로다. `ProductRepo` Protocol 그대로(데모 백엔드의 `InMemoryProductRepo`도 그대로).

### 4.6 #runtime·설정·등록부

- **service**(`src/registry/service.py:122-140` `_drive`):

  ```python
  watermark: int | None = None

  def started(name: str) -> None:
      nonlocal watermark
      if name == "dedupe":  # dedupe가 후보를 조회하기 전에 읽는다(D3). 한 실행에서 여러 번 돌면 마지막 값
          watermark = ops.new_part_watermark()
      if on_node is not None:
          on_node(name)

  payload = _stream(graph, ctx, graph_input, config, started)
  ...
  if payload is not None:
      ops.record_payload(review_id, payload["review_round"], payload,
                         queue_group=review_queue.group_of(payload),
                         dedupe=dedupe_mark(ctx, values, watermark))  # v2: 매번 범위를 다시 계산한다(D3)
  ```
  `dedupe_mark`는 `similarity.dedupe_scope(snapshot(values.ontology_version), values.class_code, values.normalized)`로 `{family_root, blocking_key, watermark}`를 만든다. 범위가 None이면 `family_root`·`blocking_key`를 None으로 써서 옛 범위를 지운다. `watermark`는 이번 실행에서 dedupe가 돌았으면 그 값, 아니면 None이고, None이면 `record_payload`가 저장된 워터마크를 두고 저장된 값이 없으면 0을 쓴다(v2, 25 D1: retry가 dedupe 다음부터 이어도 범위는 지금 값, 워터마크는 옛 값이라 미탐이 없다). 노드가 아니라 그래프를 돌린 쪽이 쓰므로 원칙 8(interrupt 앞 부수 효과 없음)과 같은 자리다(payload 기록과 같다)
- **register**(`src/registry/nodes/register.py`):

  ```python
  def new_part_scope(state: PipelineState, snapshot: CompiledOntology) -> dict[str, Any] | None:
      """신규 등록이면 new_part_event 값, 연결이면 None. build_request와 같은 값(project() 뒤 값, D22)."""

  def record_committed(ops: OpsRepo, state: PipelineState, part_no: str, final_values: dict[str, Any],
                       new_part: Mapping[str, Any] | None) -> None: ...
  ```
  `register()`는 committed일 때 `new_part_scope(state, snapshot)`을 넘긴다. reconcile `--apply`(`service._reconcile_registrations`)는 그 검토 건 State의 `ontology_version` 스냅샷으로 같은 함수를 불러 넘긴다(`_reconcile_registrations`에 `ontology` 인자 추가). 운영 DB의 고유 제약이라 다시 써도 한 건이다
- **settings.yaml** 새 절(config.py에 `ReviewQueueSettings`)

  ```yaml
  review_queue:              # 검토 대기 목록(CR-004)
    recheck_part_nos_max: 5  # '재확인 필요'에 보일 새 품번 수. 나머지는 total로만 센다(D9)
  ```
- **issues.py**: `IssueCode`에 `label: str`(D14). `_state(label, *stages)`·`_feedback(label, *stages)`로 바꾸고 27개 코드에 짧은 이름을 단다(예: `missing_required` 필수값 누락, `unresolved_concept` 개념 미해소, `duplicate_confirmed` 확정 중복, `low_confidence` 분류 불확실, `duplicate_appeared` 새 중복 등장, `invalid_decision` 결정 반영 안 됨). 전체 표는 U1이 PRD 6절 코드표에 열로 더한다. `ACTION_LABELS["recheck"] = "중복 다시 확인"`
- **review_queue.py**(새 순수 모듈, U1): `group_of(payload) -> QueueGroup`(①②④⑤), `effective_group(group, pending) -> QueueGroup`, `review_reasons(payload, pending_edit_count) -> ReviewReasons`, `recheck_hint(found: tuple[list[str], int] | None) -> RecheckHint | None`(ops `recheck_hints`의 값을 계약 모델로), `matches(scope, event) -> bool`(D2. SQL 재확인 조건의 정의 문서이자 동등 테스트 기준, v2 db R2). 판단은 lifecycle·issues 등록부를 부른다(이 모듈은 그 값을 묶을 뿐)
- **review_history.py**(새 순수 모듈 + 조립 함수, U4): `history_entries(actions, payload_issues, status) -> tuple[list[ReviewHistoryEntry], int]`, `history_view(ops, review_id) -> ReviewHistoryView | None`
- **CLI**: `registry resume --action` 도움말에 `recheck`. `--reviewer`·`--comment`를 `TypeAdapter(Reviewer)`·`TypeAdapter(Comment)`로 검사(실패하면 `typer.BadParameter`). 새 명령 `registry migrate review-queue [--apply]`

---

## 5. 화면 변경

디자인은 web/docs/DESIGN.md와 tailwind 토큰만 쓰고 새 UI 라이브러리를 더하지 않는다. 판단은 서버 값(`review_reasons.group`·`approvable`, `recheck`, `resume_actions`, `pending_edits`, `allowed_actions`, `approve_blockers`)만 본다.

### 5.1 검토 대기(S-03, `web/src/pages/ReviewQueuePage.tsx`, W1)

- 데이터: A-21(`listReviewQueue`). A-11 호출을 없앤다. 쿼리 상태는 URL 검색 매개변수(`useSearchParams`)에 둬 새로 고쳐도 남는다
- **탭**: 전체(`counts.total`) · 승인 가능(`counts.approvable_total`) · 조치 필요(`counts.needs_action_total`). 탭을 바꾸면 `tab`을 보내고 쪽을 1로
- **묶음**: 받은 쪽의 행을 `review_reasons.group` 순서(class_pending → blocked → pending_edits → link_required → approvable, `review_reasons`가 null인 행은 끝의 '사유 미계산')로 소제목 아래 나눠 그린다. 소제목 옆 숫자는 `counts`의 그 묶음 수다(쪽 안의 수가 아니다). 소제목을 누르면 `group`을 보낸다(그 묶음만). 묶음 문구표는 화면 텍스트일 뿐 판단이 아니다(`StatusChip`과 같은 방식): 클래스 지정 필요 / 오류 해결 필요 / 저장분 반영 필요 / 기존 품번 연결 필요 / 승인 가능
- **필터**: 클래스(A-15 트리를 펼친 선택 상자, 상위를 고르면 하위 포함) · 협력사(A-14 선택 상자, '전체'). 바꾸면 `class`·`supplier`를 보낸다. 클래스를 고르면 필터 옆에 '클래스가 정해지지 않은 검토 건(분류 없음)은 클래스 필터에서 빠집니다' 안내를 둔다(v2 사소, A-21이 `review_task.class_code` 기준). 정렬: 오래된 순(기본) / 최근 순
- **행**: 검토 건(review_no·doc_no) · 파일명 + 배지(제안 `ProposalBadge`, **재확인 필요** `recheck`, 직전 요청 반영 안 됨 `returned`) · 사유 칩(`reasons` 앞 3개를 `label ×count`로, 등급 색은 `level`, 나머지는 `+n`) · 1순위 후보(`top_duplicate`: 품번·라벨·점수·판정 칩, 없으면 '후보 없음') · 협력사 · 라운드 · 업로드 일시 · '검토하기'
- **재확인 배지**: `재확인 필요 · 새 품번 {total}` 칩, `title`에 `part_nos`를 쉼표로(넘치면 '외 n'). 탭 머리 오른쪽에 `counts.recheck`건
- **쪽 나눔**: `total > size`면 아래에 쪽 이동(이전·다음, `page`/`ceil(total/size)`). 지금처럼 말없이 자르지 않는다
- **빈 상태**: 탭·필터 결과가 0건이면 '조건에 맞는 검토 대기 문서가 없습니다'와 필터 초기화 버튼. 전체가 0건이면 기존 문구
- **사유 미계산 안내**: `counts.unsummarized > 0`이면 탭 아래 정보 띠 '일부 검토 건의 사유 묶음이 아직 계산되지 않았습니다(관리자: registry migrate review-queue --apply)'

### 5.2 검토 화면(S-04, `web/src/pages/ReviewPage.tsx`, W2)

- **재확인 띠**(`document.recheck`가 있을 때, 오류 목록 위): '검토하는 사이 같은 조회 범위로 새 품번 {part_nos}이(가) 등록됐습니다. 중복을 다시 확인한 뒤 결정하세요' + '중복 다시 확인' 주 버튼
- **'중복 다시 확인' 버튼**: `resume_actions`에 `recheck`가 있을 때만 그린다(띠가 없으면 중복 후보 패널 머리의 보조 버튼). `pending_edits`가 비어 있지 않으면 비활성 + 설명 '저장분을 서버에 반영하면 중복도 다시 확인합니다'. 누르면 A-19 → `waitForAction` → `onResult`(기존 흐름: in_review면 다시 읽기). `Busy`에 `'recheck'`('중복을 다시 확인하는 중…')
- **결정 이력 패널**(`web/src/pages/review/HistoryPanel.tsx` 새 파일): A-20을 화면 진입 때와 재개 결과 뒤에 읽는다. 접을 수 있는 카드 '검토 이력 {entries.length}건'. 항목: 라운드 · 조치 문구(승인/연결 승인 {link_to}/수정 반영/클래스 지정 {class_code}/반려/중복 다시 확인/자동 보류) · 검토자(`<bdi>`) · 시각(`formatDate`) · 결과 칩(`outcome`: 반영됨/되돌아옴/반영 안 됨/처리 중/실패) · 반려 사유 문구(`REJECT_REASONS` 표) · 메모(`<bdi className="whitespace-pre-wrap break-words">`, `comment_truncated`면 '(길어서 잘림)') · 고친 값·버린 저장분(키: 값, 텍스트) · `returned_issues`(message 텍스트). `omitted > 0`이면 '표시할 수 없는 기록 n건'
- **검토 대기가 아닌 상태**(지금의 '검토 대기 상태가 아닙니다' 화면): 그 아래에 같은 이력 패널을 펼친 채로 그린다(등록·반려 뒤 메모를 본다). registered면 부품 상세 링크(`/parts/{part_no}`, 이력 응답의 `part_no`)
- **메모 입력**: 승인·반려 모달의 textarea에 `maxLength={COMMENT_MAX_LEN}`(web 상수, 계약 값과 같음을 vitest가 생성 스키마로 고정)와 남은 글자 수
- **처리 현황(StatusPage)**: 등록·반려된 행에 '이력' 링크(`/review/{review_id}`)

---

## 6. 오류·경합·멱등·보안 검토

### 6.1 멱등

- A-19는 다른 재개와 같은 `action_id`(라운드 단위)다. 이중 클릭은 200 같은 작업, 같은 라운드 다른 종류는 409 `ACTION_EXISTS`. 그래프 안의 `review_action`도 같은 키다
- `new_part_event`는 `review_id` 고유 제약과 `ON CONFLICT DO NOTHING`. 등록 노드 재실행·reconcile `--apply` 반복, 둘이 겹쳐도 한 건이고 등록 순서 7이 롤백되지 않는다(v2, db D3)
- `record_payload`의 `queue_group`·dedupe 범위는 같은 라운드 재기록 때 같은 값으로 덮인다(같은 payload·같은 State에서 계산)
- `migrate review-queue --apply`는 조건부 쓰기라 다시 돌리면 0건

### 6.2 경합(재확인 표시가 틀리지 않는 이유)

등록 A: Neo4j 커밋(t1) → 운영 DB `record_registration` 트랜잭션에서 사건 id 발급·커밋(t2). 대기 건 B: dedupe 노드 시작 때 워터마크 W 읽기(t3) → Neo4j 후보 조회(t4) → interrupt → payload와 W 기록.

- 사건 id ≤ W이면 그 사건 트랜잭션은 t3 전에 id를 받았다. 그 전에 A의 Neo4j 커밋(t1)이 끝났으므로 t1 < t3 < t4, B의 조회는 A의 품번을 본다 → 표시하지 않는 것이 옳다
  - PostgreSQL처럼 순번이 커밋 순서와 다를 수 있어도 같다: B가 본 max가 W라면 id ≤ W인 사건 트랜잭션은 모두 t3 전에 id를 받았고, id를 받기 전에 Neo4j 커밋을 마쳤다. 아직 커밋하지 않은 id ≤ W 사건은 B가 읽을 때 보이지 않을 뿐 그 Neo4j 커밋은 이미 끝났다
- 사건 id > W이면 B가 봤을 수도 있지만 표시한다(오탐). 담당자가 재확인하면 사라진다. 놓치는 경우(미탐)는 없다
- 웹 실행기는 작업 스레드 하나라 A의 등록과 B의 재확인이 겹치지 않는다. 겹치는 것은 CLI와 API를 동시에 돌릴 때뿐이고, 위 논증은 그때도 성립한다
- 실행이 dedupe 뒤에 실패하면 워터마크를 쓰지 않아 옛 값이 남는다(보수적). retry가 dedupe 뒤 노드부터 이으면 범위는 그 retry가 payload를 기록할 때 지금 값으로 다시 쓰이고 워터마크는 옛 값이다(v2, 25 D1. 오탐만, 미탐 없음)

**논증의 전제**(v2, 25 R1·db R1. 하나라도 깨지면 미탐이 생길 수 있어 테스트·문서로 고정한다)
- (a) LangGraph `stream_mode="tasks"`의 시작 이벤트(입력이 있는 것)는 그 노드 함수가 실행되기 **전에** 나온다(`service._stream`이 이 이벤트로 `on_node`를 부른다, `src/registry/service.py:109-120`). 고정: 7.1 ⑥(가짜 dedupe 노드가 함수 안에서 사건을 더하면 표시된다)과 ⑩(on_node("dedupe")가 노드 함수보다 먼저 불린다는 순서 기록 테스트)을 **필수**로 두고, DECISIONS에 'LangGraph를 올릴 때 이 두 테스트가 회귀 항목'이라는 행을 더한다(U5)
- (b) `new_part_event.id`는 줄지 않고 다시 쓰이지 않는다. SQLite는 `sqlite_autoincrement=True`(AUTOINCREMENT)로 지운 행의 번호를 재사용하지 않는다. 표는 추가만 한다
- (c) PostgreSQL로 옮기면 id 시퀀스는 CACHE 1이다(4.4절). id 발급은 사건 트랜잭션 안에서, A의 Neo4j 커밋 뒤에 일어난다
- (d) A의 운영 DB 등록 기록(등록 순서 7)이 실패하면 reconcile `--apply`가 다시 쓸 때까지 사건이 없어 그동안 B에 표시되지 않는다. 이 상태는 reconcile의 '등록 기록 누락'(`mismatched`)으로 이미 보고되고, 안전망(stale 재판정)은 그대로다
- 안전망은 그대로다: 재확인 표시를 무시하고 신규 승인해도 confirmed는 등록 순간 stale로 되돌아온다

### 6.3 라운드·STALE_ROUND

- recheck도 라운드를 하나 쓴다. 같은 검토 건을 연 다른 담당자는 다음 요청에서 409 `STALE_ROUND`를 받고 새로 고친다(기존 규칙)
- 저장분이 있으면 recheck를 막아(D8) '이전 라운드 저장분'이 생기지 않는다
- recheck 재개도 ①로 reserve·register 단계 이슈(직전 승인이 되돌아온 이유)를 비운다. 다른 재개와 같고 PRD 9절 문장 그대로다

### 6.4 그래프 안전

- recheck를 추출 전에 보내면(CLI·Studio) `resume_actions`에 없어 `invalid_decision`(사유 action)으로 다시 멈춘다. 웹은 그 전에 409
- dedupe만 다시 돌아도 `normalized`·`issues_by_stage`의 다른 단계는 그대로라 approve_blockers는 dedupe 단계만 바뀐다(`duplicate_confirmed`가 새로 생기면 link_required, 사라지면 그 반대)
- 규칙 버전이 바뀐 뒤의 recheck는 고정 버전으로 돈다. 승인 때 기존 repin이 새 버전으로 다시 확인한다

### 6.5 신뢰할 수 없는 입력

- `reviewer`·`comment`: 길이와 금지 문자(D19, CR-003 정의 재사용: 출력할 수 없는 문자 전부와 HIDDEN_CHARS. 양방향·너비 없는 문자·U+FEFF 포함). 422 본문의 `details`에 입력 원문을 되돌려 싣지 않는다(기존 422 처리기가 pydantic 오류의 `input`을 빼는지 U4가 확인하고, 아니면 빼도록 고친다)
- 이력 화면은 텍스트 노드와 `<bdi>`만 쓴다(D21). `dangerouslySetInnerHTML` 금지(기존 정적 검사가 있으면 그대로, 없으면 W2가 vitest 소스 검사 하나를 더한다)
- 이력 응답은 저장값을 계약 타입으로 거른다(D18). 옛 행의 긴 메모는 잘라서 보인다
- 쿼리 매개변수: Literal·길이 상한·extra forbid. `class`·`supplier` 문자열은 SQL 바인딩으로만 쓴다(조립 없음)
- 메모는 로그에 남기지 않는다(이력 조립의 경고 로그는 action_id만)
- 기존 사항: 재개 값은 LangSmith trace의 review 노드 입력에 들어간다(이번 변경 전부터). 9절 R6

### 6.6 비용

- 목록(A-21, size 50 기본·200 상한): 기존 `document_view` 조회(행마다 4회) + 쪽 단위로 저장분 수 1회 + 재확인 힌트 1문장(창 함수) + 개수 1문장(재확인 수 포함). payload를 더 읽지 않는다
- 이력(A-20): 결정이 있는 라운드 + 1의 payload만 읽는다(v2). 결정이 많은 큰 문서에서는 여전히 무거울 수 있다(9절 R5)

---

## 7. 테스트 계획

규칙이 필요한 단위 테스트는 `tests/fixtures/ontology`를 `compile_ontology()`로 쓴다. 경합은 실행기 동기 모드로 순서를 정한다(sleep 없음). Neo4j가 필요한 새 테스트는 없다(사건·워터마크·목록은 운영 DB만 쓴다). 기존 `uv run pytest -q`(Docker) 전체가 그대로 통과해야 한다.

### 7.1 단위(`-m "not neo4j"`)

**라우팅·lifecycle·decision(U2)**
- `test_routing.py`: `recheck → "dedupe"`; recheck + review 단계 `invalid_decision` → `"review"`(분기마다 한 줄)
- `test_lifecycle.py`: `resume_actions_for`(FULL_ACTIONS → 다섯, CLASS_ONLY → 둘, 빈 목록 → 빈 목록); `resume_actions(state)` = `resume_actions_for(allowed_actions(state))`; `allowed_actions`는 여전히 넷(gold와 같은 값)
- `test_decision.py`: 추출 뒤 recheck → delta가 공통 ①과 `decision`·`repinned=False`뿐(overrides·normalized·class_code·ontology_version 없음); 추출 전 recheck → `invalid_decision`(action, 메시지에 '중복 다시 확인', 허용 목록 '클래스 지정, 반려'); 라운드가 다르면 stale_round; 규칙 버전이 바뀌어도 repin하지 않음
- 계약·State 동기화 테스트: `ReviewDecision.action` = `ResumeAction` + `auto_hold`
- `test_graph_paths.py`: 가짜 노드로 추출 뒤 recheck 재개 → 경로 `review → dedupe → stage_review → review`, extract·normalize·LLM 호출 0, `review_round` +1, overrides 유지, 새 payload의 duplicates가 바뀐 마스터를 반영
- auto 모드: `auto_decide`가 recheck를 내지 않음(기존 테스트 유지)

**재개 API·실행기(U2)**
- `test_api_flow.py`·`test_runner.py`: A-19 202 → run_pending → A-16 done(kind recheck, review_status in_review, 라운드 +1); 이중 요청 200 같은 action_id; 옛 라운드 409 STALE_ROUND; 같은 라운드 approve 뒤 recheck 409 ACTION_EXISTS; in_review 아님 409 INVALID_STATE; 추출 전 payload 409 INVALID_STATE `reason=not_extracted`(실행기에 넣지 않음); 저장분 있음 409 PENDING_EDITS(문장이 재확인용); 대기열 가득 429; 저장분을 지우지 않음
- `test_cli_*`: `registry resume --action recheck` 경로; `--reviewer ' '`·제어 문자, `--comment` 1001자 → BadParameter

**기록·범위·사건(U1)**
- `test_dedupe.py`: `dedupe_scope` — 블로킹 값 있음/없음/클래스 없음/family_root 없음; dedupe 노드가 이 함수로 같은 `find_candidates` 인자를 넘김(기존 테스트 통과)
- `test_service_web.py`(또는 새 `test_recheck_watermark.py`): ① 첫 실행이 범위·워터마크(사건 없으면 0)·queue_group을 payload와 함께 기록 ② 다른 검토 건의 신규 등록 사건 뒤 B의 `DocumentView.recheck`에 그 품번 ③ B가 recheck → 표시 사라짐 ④ edit 반영·set_class·repin·stale 경로도 워터마크를 올림(경로마다) ⑤ dedupe가 돌지 않은 재개(차단 오류로 approve → review, reserve가 되돌림)는 워터마크·범위 그대로 ⑥ dedupe 노드 안(가짜 노드)에서 사건을 더한 경우 → 표시됨(id > W, 보수적) ⑦ dedupe 뒤 노드에서 예외 → 워터마크 옛 값 ⑧ 저신뢰 경로(dedupe 없음) → 범위 null, 표시 없음 ⑨ 자기 자신의 사건 제외 ⑩ (v2 필수, 6.2 (a)) `on_node("dedupe")` 호출이 dedupe 노드 함수 본문보다 먼저라는 순서 기록(가짜 노드가 호출 순서 목록에 쓴다) ⑪ (v2, 25 D1) **retry 미탐 사례**: 블로킹 M8로 멈춘 B → edit로 M10 반영, dedupe(M10)는 돌고 stage_review에서 예외(failed) → 그 사이 다른 검토 건이 M10으로 신규 등록 → `registry retry` → B의 범위가 M10으로 기록되고 워터마크는 M8 때 값 → `DocumentView.recheck`에 그 품번이 보인다 ⑫ dedupe가 돌지 않았는데 범위가 처음 생기는 경우(저장된 워터마크 없음) → 0을 쓴다 ⑥과 ⑩은 6.2 전제 (a)의 회귀 방어라 빼지 않는다(skip 금지)
- `test_register` 계열(`test_reservation_flow.py` 등 기존 위치): 신규 committed → 사건 1건(family_root·blocking_key가 `RegisterRequest`와 같음); 연결 → 없음; dry_run·rolled_back·stale → 없음; 등록 노드 재실행 → 1건; `test_reconcile.py`: `--apply`가 사건을 한 번 씀(이미 있으면 그대로); (v2, db D3) 같은 review_id 사건이 이미 있는 상태에서 `record_registration(new_part=…)`이 예외 없이 끝나고 review_task가 registered가 됨(ON CONFLICT DO NOTHING, 등록 기록이 롤백되지 않음); `NewPartEventRow`의 SQLite DDL에 AUTOINCREMENT(6.2 (b))
- `review_queue` 순수 함수(새 `test_review_queue.py`): `group_of` 분기마다(추출 전/차단/confirmed/승인 가능, 차단+confirmed는 blocked); `effective_group`(저장분 있음 × 다섯 묶음); `review_reasons` 순서·개수 집계·등록부에 없는 코드·feedback만 있을 때 `returned`·`top_duplicate` 있음/없음; `matches`(같은 계열·같은 키/키 null인 B/다른 키/다른 계열); `recheck_hint`(None·값)
- `test_ops_web.py`·`test_ops_schema.py`: 새 표·열이 create_all과 `_ADD_COLUMNS`로 생김(옛 파일에서 열 추가); `list_review_queue` 탭·묶음·클래스(빈 목록 → 0건)·협력사·정렬·쪽, 저장분이 있으면 유효 묶음 pending_edits, null 묶음은 include_unsummarized일 때만; `review_queue_counts` 키 일곱과 합; `draft_edit_counts`; `recheck_hints` 상한·total·워터마크 이하 제외
- (v2, db R2) **SQL ↔ Python 동등 표본**: 4.4절 재확인 조건의 표본(같은 계열·같은 키, B 키 null, 다른 키, 다른 계열, 사건 키 null, id = W·W+1, 자기 자신, 범위 null)마다 `recheck_hints`·`counts.recheck`의 결과가 `review_queue.matches`와 같다
- (v2, db R3) **유효 묶음 동등 표본**: 묶음 다섯 × 저장분 있음·없음 × queue_group null에서 `list_review_queue`·`review_queue_counts`의 SQL 유효 묶음이 `review_queue.effective_group`과 같다
- (v2, db R4) `_add_missing_columns`: 첫 ALTER가 duplicate column 오류를 내는 가짜 엔진(또는 두 엔진으로 같은 파일을 차례로 열고, 사이에 열을 먼저 더함) → 다시 살펴보고 넘어감, 열이 정말 없으면 원래 오류
- `test_issues.py`: 등록부 모든 코드에 비지 않은 `label`; `ACTION_LABELS`에 recheck
- `test_config.py`: `review_queue.recheck_part_nos_max`
- 새 `test_queue_migration.py`: dry run은 쓰지 않음; apply가 다른 행만 고침; 다시 돌리면 0건; 읽은 뒤 새 라운드가 생긴 건은 쓰지 않음; `MIGRATE_ORDER` 문자열

**목록·사유 API(U3)**
- `test_api.py`: A-21 기본(tab all, oldest), 탭·묶음·클래스(상위 → 하위 포함)·협력사, tab 밖 group 422, 모르는 매개변수 422, size 201 422; `counts`가 탭 필터 전 값; `counts.recheck`; 쪽 나눔 total
- `DocumentView.review_reasons`: A-03·A-11·A-21이 같은 값; in_review 아님 → null; payload 없음 → null
- `DraftView.resume_actions`: 추출 뒤 in_review → 다섯(recheck 포함), 추출 전 → set_class·reject, in_review 아님 → 빈 목록. A-19 사전 검사가 같은 함수를 씀(추출 전 409와 `resume_actions`에 recheck 없음이 같은 표본에서 함께 성립)
- A-05 값 길이(D25): `normalize.max_value_length`+1자 문자열 → 422(`details.prop_keys`, 값 원문 없음), 그 길이 → 통과, 숫자 값은 검사 밖
- A-21 클래스 필터: 클래스 미정(class_code null) 건은 `class`를 주면 빠지고, 주지 않으면 나온다
- `test_demo_backend.py`: 데모 백엔드에서 A-21·A-19·A-20이 돈다(Neo4j·LLM 없이)
- `test_import_boundaries.py`: 새 라우트 모듈이 neo4j·sqlalchemy를 import하지 않음(기존 규칙)

**이력(U4)**
- 새 `test_review_history.py`(순수): 결과 다섯 가지(다음 payload에 invalid_decision → not_applied; (v2, db D1) reserve 단계 `duplicate_unresolved`·`link_not_found`, register 단계 `duplicate_appeared`(stale)·`supplier_part_taken` → returned; invalid_decision과 reserve 이슈가 함께면 not_applied; 둘 다 없음 → applied; 없음 + registered → applied, failed → failed, processing → pending); `returned_issues`가 feedback만; `discarded_edits`; 잘못된 `reject_reason` → null; 모르는 action → 빠지고 omitted +1; 메모 1001자 → 잘림 + `comment_truncated`; 라운드순
- `test_api.py`: A-20 404; uploaded(결정 없음) → 빈 entries; 웹 approve(메모) → registered 뒤 이력에 메모·link_to·applied·part_no; CLI 결정도 보임; 신규 승인이 stale로 되돌아온 건 → 그 항목이 returned와 `duplicate_appeared`; `list_review_payload_issues`에 결정 라운드 + 1만 넘김(호출 기록)
- 입력 상한: A-05·A-06·A-07·A-12·A-13·A-17·A-19에 `reviewer` ''·'  '·201자·'\u0007'·'\u202E' → 422, `comment` 1001자·'\u0000' → 422, 줄바꿈·탭·이모지·한글 → 통과. 422 `details`에 입력 원문이 없음
- 입력 금지 문자 표본(v2, 25 D2·db D2. 테스트 소스에도 리터럴을 쓰지 않고 `chr(0x…)`·백슬래시-u 표기로 만든다): U+FEFF만, U+200B만, U+200B + 'kim', U+200E, U+2028, U+00A0(공백 밖 Zs), U+3000, HIDDEN_CHARS 대표(U+3164, U+FE0F, U+E0041) → 422; 'kim', '김대영', 'Kim O\'Neil', 이모지 → 통과. 각 표본에서 `text_safety.unsafe_chars`의 판정이 `escape_text(keep_printable=True)`가 바꾸는 문자와 같음
- `test_contracts.py`: `REVIEWER_MAX_LEN`·`COMMENT_MAX_LEN`이 스키마의 maxLength와 같음; 예시가 스키마를 통과; 스키마의 `pattern` 문자열에 `\s`·`(?=`·`(?!`·`\p{`가 없음; contracts.py·text_safety.py 소스에 보이지 않는 문자 리터럴 없음(기존 `test_source_chars.py` 대상에 들어 있는지 확인)

### 7.2 gold

- `uv run pytest -q tests/gold`: 그대로 통과(`allowed_actions` 넷 유지, D7). gold 기대값·`GOLD_STAGES` 변경 없음

### 7.3 웹(`pnpm --dir web test`)

- `contract.test.ts`: 새 예시가 스키마 통과; **같은 표본 표**(7.1의 금지 문자 표본 + `\s` 엔진 차이 표본 U+FEFF·U+180E·U+0085)를 ajv로 검사해, 패턴이 거부한 표본은 pydantic도 거부함(패턴 ⊆ 검증기). 패턴은 통과하고 검증기만 거부하는 표본(U+00A0, U+3000, HIDDEN_CHARS)은 목록으로 고정한다(서버 422가 정본); web `COMMENT_MAX_LEN` 상수가 스키마 maxLength와 같음
- 새 `queue.test.tsx`(W1): 탭 개수가 `counts` 값; 탭·묶음·클래스·협력사·정렬을 바꾸면 요청 쿼리가 바뀜; 행이 묶음 소제목 아래 서버 `group`대로; 사유 칩 앞 3개와 `+n`; `top_duplicate` 표시/없음; 재확인 배지와 title; `returned` 배지; `review_reasons` null 행은 '사유 미계산'; `unsummarized` 안내; 쪽 이동; 빈 상태·필터 초기화; 오류 배너
- `review.test.tsx`·새 `history.test.tsx`(W2): `resume_actions`에 recheck가 없으면 버튼 없음; `document.recheck`가 있으면 띠; 저장분이 있으면 버튼 비활성과 설명; 누르면 A-19 → A-16 → A-04 다시 읽기; 409 오류 배너; 이력 패널 항목 문구·결과 칩·반려 사유 문구·잘림 표시·omitted; 메모 `<script>`·`\u202E`가 텍스트로 보이고 `<bdi>` 안에 있음; 검토 대기가 아닌 상태에서 이력이 펼쳐져 있음; 승인·반려 textarea maxLength
- `pnpm --dir web typecheck`·`lint`·`build`

---

## 8. 구현 단위 표

C0는 슈퍼바이저의 묶음 계약 단위다. 그 뒤 백엔드 U1·U2·U4와 웹 W1·W2가 병렬로 구현한다. U3는 U1 뒤다. 문서 U5는 마지막이다.

| 단위 | 범위 | 소유 파일 | 선후 · 병렬 | 완료 기준 명령 |
| --- | --- | --- | --- | --- |
| C0 | 4.1절 계약 전부(묶음 v4에 합쳐서), 예시, `state.ReviewDecision` Literal, `text_safety.py`(CR-003 정의 이동), `client.ts` 함수 셋과 타입 선언, `fetchStub.draftOf` 기본값(`resume_actions`), `contracts_v3` 사본 | `src/registry/contracts.py`, `src/registry/text_safety.py`(새), `src/registry/proposals/draft.py`(정의를 옮기고 다시 내보내기만), `src/registry/contract_examples.py`, `src/registry/state.py`(Literal 한 곳), `contracts/`(생성), `web/src/contract.gen.ts`(생성), `web/src/api/client.ts`, `web/src/test/fetchStub.ts`, `tests/fixtures/contracts_v3/`, `tests/unit/test_contracts.py` | 먼저. 다른 CR의 계약과 함께 | `uv run registry contracts export && pnpm --dir web gen:types`; `uv run pytest -q tests/unit/test_contracts.py tests/unit/test_payload_migration.py`; `pnpm --dir web typecheck && pnpm --dir web test` |
| U1 | 기록 쪽: 운영 DB 표·열·Protocol 대기열 메서드, `record_payload`·`record_registration` 인자, `service._drive` 워터마크·범위·묶음 기록, register 사건, `dedupe_scope`, `review_queue.py`, issues 등록부 이름, settings, `migrate review-queue` | `src/registry/stores/ops_repo.py`(대기열 절), `src/registry/service.py`, `src/registry/nodes/register.py`, `src/registry/nodes/dedupe.py`, `src/registry/similarity.py`, `src/registry/review_queue.py`(새), `src/registry/queue_migration.py`(새), `src/registry/issues.py`, `src/registry/config.py`, `settings.yaml`, `src/registry/ops_commands.py`, `src/registry/cli.py`(migrate 명령만), 7.1 U1 테스트 | C0 뒤. U2·U4·W1·W2와 병렬 | `uv run pytest -q -m "not neo4j"`; `uv run pytest -q tests/gold` |
| U2 | recheck 재개: lifecycle·decision·routing·graph, 실행기 JobKind, `requests.resume`의 recheck 검사, A-19 라우트, CLI resume 도움말·입력 상한 | `src/registry/lifecycle.py`, `src/registry/decision.py`, `src/registry/routing.py`, `src/registry/graph.py`, `src/registry/api/runner.py`, `src/registry/api/requests.py`(`resume`·`DECISION_ACTION`·PENDING_EDITS 문장만), `src/registry/api/routes_drafts.py`, `src/registry/cli.py`(resume만), 7.1 U2 테스트 | C0 뒤. U1·U4·W1·W2와 병렬 | `uv run pytest -q -m "not neo4j"`; `uv run pytest -q tests/gold` |
| U3 | 읽기 쪽: `document_view`의 `review_reasons`·`recheck`, `draft_view`의 `resume_actions`, `requests.documents`의 쪽 단위 저장분 수·재확인 힌트, `requests.save_edits`의 값 길이(D25), `requests.review_queue`, A-21 라우트 | `src/registry/api/views.py`, `src/registry/api/requests.py`(`documents`·`review_queue`·`save_edits`만), `src/registry/api/routes_queue.py`(새), `src/registry/api/app.py`(라우터 한 줄), 7.1 U3 테스트 | **U1 뒤**(ops 메서드·review_queue.py). U2와 같은 `requests.py`의 다른 함수 → 머지 순서 U2 → U3, 충돌은 U3가 푼다 | `uv run pytest -q -m "not neo4j"`; `REGISTRY_BACKEND=gold uv run uvicorn registry.api.app:app --host 127.0.0.1`로 A-21 수동 확인 |
| U4 | 이력: `review_history.py`, A-20 라우트, ops 이력 메서드 둘, 입력 상한 422 검사(`details`에 원문 없음) | `src/registry/review_history.py`(새), `src/registry/api/routes_history.py`(새), `src/registry/api/app.py`(라우터 한 줄), `src/registry/stores/ops_repo.py`(이력 절: `list_review_actions`의 created_at, `list_review_payload_issues`), `src/registry/api/errors.py`(필요할 때만), 7.1 U4 테스트 | C0 뒤. U1·U2·U3·W1·W2와 병렬. ops_repo.py는 U1과 다른 절(머지 순서 U1 → U4), app.py는 U3와 한 줄씩 | `uv run pytest -q -m "not neo4j"` |
| W1 | 검토 대기 화면(5.1) | `web/src/pages/ReviewQueuePage.tsx`, `web/src/pages/queue/*`(새, 필요하면), `web/src/test/queue.test.tsx`(새) | C0 뒤. W2와 병렬. 계약 예시로 개발, U3 머지 뒤 데모 백엔드로 확인 | `pnpm --dir web typecheck && pnpm --dir web lint && pnpm --dir web test && pnpm --dir web build` |
| W2 | 검토 화면 재확인 띠·버튼, 이력 패널, 메모 상한, 처리 현황 이력 링크(5.2) | `web/src/pages/ReviewPage.tsx`, `web/src/pages/review/HistoryPanel.tsx`(새), `web/src/pages/review/modals.tsx`, `web/src/pages/review/types.ts`(조치·결과 문구), `web/src/pages/StatusPage.tsx`(링크 한 줄), `web/src/test/review.test.tsx`, `web/src/test/history.test.tsx`(새) | C0 뒤. W1과 병렬. U2·U4 머지 뒤 데모 백엔드로 확인 | W1과 같음 |
| U5 | 문서: PRD #graph(그림의 간선)·#routing(표 행)·#issues(코드표 이름 열)·#contract(resume 예시 recheck, v4 기록, **`allowed_actions` = 승인 흐름의 주 조치(payload 저장, gold 고정), `resume_actions` = 재개로 받는 전체 조치(서버 계산, 저장 안 함)** 두 문장)·#web-api(A-19~A-21, DocumentView·DraftView 필드, 입력 상한, A-05 값 길이)·#ops-db(새 표·열, 이전 순서, 'group_of를 바꾸면 migrate review-queue --apply 필수', PostgreSQL CACHE 1 전제)·#runtime(service의 범위·워터마크 기록, 6.2 전제 (a)~(d))·Step 7 4번 보충 문장, DECISIONS(D1~D25 요약 행, 'docs/DECISIONS.md:90' 갱신, **'LangGraph를 올릴 때 7.1 ⑥·⑩이 회귀 항목'** 행), 이 설계서 '구현 중 달라진 점' | `docs/PRD.md`, `docs/DECISIONS.md`, `docs/changes/CR-004-review-workflow.md` | 모든 단위 머지 뒤 | 앵커 검색(`#graph` 등)으로 대조, `uv run pytest -q`(Docker) 전체 |

**같은 파일을 여러 단위가 고치는 경우**: `requests.py`(U2 `resume` ↔ U3 `documents`·`review_queue`, 머지 U2 → U3), `ops_repo.py`(U1 대기열 절 ↔ U4 이력 절, 머지 U1 → U4), `cli.py`(U1 migrate ↔ U2 resume, 서로 다른 명령), `app.py`(U3·U4 각 한 줄). 모두 서로 다른 함수·절이라 겹치지 않는다.

**U1 ↔ U3 접점 고정**(U1 착수 때 슈퍼바이저가 확인): 4.4절 Protocol 시그니처(`recheck_hints`·`review_queue_counts`의 `recheck` 키 포함)와 `review_queue.py`의 함수 시그니처(`group_of`, `effective_group`, `review_reasons`, `recheck_hint`, `matches`). U3는 이 시그니처로 가짜 없이 SQLite 메모리 DB에서 테스트한다.

**다른 CR과 겹칠 수 있는 파일**(슈퍼바이저 조정): `contracts.py`·`contract_examples.py`·`contract.gen.ts`(C0에서 합침), `api/views.py`(document_view·draft_view), `api/requests.py`, `api/app.py`, `web/src/api/client.ts`, `web/src/pages/ReviewPage.tsx`, `web/src/test/fetchStub.ts`, `settings.yaml`·`config.py`, `stores/ops_repo.py`(`_ADD_COLUMNS`·Protocol 끝), `service.py`(`_drive`), `issues.py`, `cli.py`, `ops_commands.py`(`MIGRATE_ORDER`), `docs/PRD.md`·`docs/DECISIONS.md`.

**실행 전 확인**(CLAUDE.md): 각 worktree에서 `.venv/pyvenv.cfg`의 version이 `.python-version`과 같은지 본다. `uv sync`가 `.venv`를 다시 만들려 하면 멈춘다.

---

## 9. 남은 위험·후속

### 위험

- **R1 오탐**: 워터마크 뒤 사건은 B가 봤어도 표시한다(6.2절). 블로킹 값이 없는 B는 계열의 모든 신규 등록에 표시된다. 둘 다 '한 번 더 확인'일 뿐이다. 잦으면 B의 블로킹 값을 채우는 것이 근본 해결이다
- **R2 다른 출처의 품번**: 시드 적재·들여오기(`record_origin=import`, CR-002 6절)로 생긴 품번은 사건을 남기지 않아 표시되지 않는다. 들여오기를 만들 때 같은 `new_part_event`를 쓰게 한다(후속 F1)
- **R3 협력사 품번 연결**: A가 기존 품번에 연결하며 협력사 품번을 저장하면 B의 협력사 품번 조회 결과가 바뀔 수 있으나 표시하지 않는다. reserve·register의 `supplier_part_taken`이 막는다(후속 F2)
- **R4 배포 직후**: 이미 대기 중인 건은 범위·워터마크가 없어 다음 재판정 전까지 재확인 표시가 없다(이 CR 전과 같다). 묶음은 `migrate review-queue`로 바로 채운다
- **R5 이력 비용**: A-20은 결정이 있는 라운드 + 1의 payload를 읽는다(v2). 라운드가 수십 개인 큰 문서에서 느려지면 payload의 `issues`만 따로 저장하는 열을 검토한다(후속 F4)
- **R6 LangSmith**: 재개 값(메모 포함)은 이미 review 노드 입력으로 trace에 들어간다. 메모에 민감 정보를 쓰지 말라는 화면 안내 문구를 둘지 운영 정책으로 정한다
- **R7 gold와 recheck**: recheck가 `allowed_actions`에 없어 화면은 `resume_actions`를 따로 본다(D7).
- **R9 LangGraph 스트림 순서**(6.2 (a)): tasks 모드 시작 이벤트가 노드 실행 뒤로 바뀌면 미탐이 생길 수 있다. 7.1 ⑥·⑩이 잡고 DECISIONS의 업그레이드 회귀 항목으로 남긴다
- **R10 패턴과 검증기의 차이**: 화면(ajv)은 패턴만 보므로 U+00A0·U+3000·HIDDEN_CHARS가 든 입력은 서버 422로 처음 알게 된다. 화면은 서버 메시지를 보인다(D19) 나중에 gold를 재정의할 때(사양 변경으로 승인되면) `allowed_actions`에 합칠 수 있다
- **R8 입력 상한의 비대칭**: `ReviewDecisionIn`에는 상한이 없다(D19). 웹·CLI 밖(Studio)에서 넣은 긴 메모는 이력에서 잘려 보인다

### 후속

- F1 들여오기 경로의 `new_part_event` 기록(R2)
- F2 협력사 품번 연결 사건과 B의 협력사 품번 범위(R3)
- F3 `review_task(status, queue_group)` 인덱스(고정 DDL `CREATE INDEX IF NOT EXISTS`), A-21의 `recheck=true` 필터
- F4 목록의 행마다 payload 읽기(N+1) 제거: `review_round`·사유를 payload 없이 만드는 요약 열(D10의 버린 대안을 규모가 요구할 때)
- F5 검토자 인증 뒤 `reviewer`를 로그인 사용자로(메모리 '검토자 권한·SSO 미결')
- F6 `registry review history <id>` CLI(운영자용)

### 슈퍼바이저 결정(v2에서 모두 확정)

1. D7: recheck는 `allowed_actions` 밖에 두고 `resume_actions`(`DraftView.resume_actions`, `lifecycle.resume_actions_for`)로 받는다. gold 기대값은 그대로다
2. D23: C0가 `client.ts`의 새 API 함수와 그 타입 선언, `fetchStub.draftOf` 기본값까지 맡는다
3. D19·D20: `Reviewer` 200자·`Comment` 1000자로 확정. `ProposalRequestIn.reviewer`에도 같은 `Reviewer` 타입을 적용한다
4. D13: A-21 기본 정렬은 `oldest`
5. 승인: State Literal `recheck`, OpsRepo 메서드·인자(4.4절), `new_part_event` 표, `review_task` 열 넷, settings `review_queue.recheck_part_nos_max`, `IssueCode.label`

---

## 구현 중 달라진 점

C0·U1~U4·W1·W2 구현에서 설계 본문과 달라진 것을 모았다(각 단위 보고와 코드로 대조). 본문은 그대로 두고 여기에만 적는다. 결정 요약은 `docs/DECISIONS.md`의 CR-004 절, 구현 기준 문안은 PRD #graph·#issues·#routing·#contract·#web-api('검토 흐름')·#ops-db('검토 대기 묶음과 재확인')·#runtime('재확인 기록')이다.

### API 번호

본문의 가번호 A-19~A-21이 그대로 확정 번호다(슈퍼바이저). 코드·계약·웹·PRD·DECISIONS 모두 이 번호를 쓴다. 묶음의 다른 번호는 CR-005 A-22·A-23, CR-006 A-24~A-28, CR-007 A-29~A-32다.

### 달라진 점

| 단위 | 자리 | 설계 | 구현 | 이유 |
|---|---|---|---|---|
| C0 | `Comment` 허용 문자(D19, 4.1절 `_TEXT_ALLOW`) | 탭·LF·CR | 탭·LF·CR에 더해 U+3000(전각 공백)·U+00A0(줄바꿈 없는 공백). `Reviewer`는 그대로 엄격하다 | 슈퍼바이저 후속(25 v2 사소): 한국어 IME·붙여넣기에서 흔하다. Python 3.12 문자표에 없는 새 이모지(Cn) 거부는 의도로 표본 표에 적었다 |
| U1 | 사건 쓰기(D4, 4.4절) | 방언별 `INSERT … ON CONFLICT(review_id) DO NOTHING` | CR-008 U1 도우미 `insert_or_ignore`(저장점 `begin_nested` + `IntegrityError`). 이미 있으면 저장점만 되돌리고 등록 기록은 그대로 커밋한다. `record_payload`·`record_registration`은 `write_session`, 대기열 조회는 `read_session` | 슈퍼바이저 결정(CR-008 v2 db 확인, 규칙 4가 이 지시를 대체). 결과(한 건, 등록 기록이 롤백되지 않음)는 같다 |
| U1 | `dedupe_mark`의 범위(D3, 4.6절) | `dedupe_scope(snapshot(values.ontology_version), class_code, normalized)` | 추출 뒤(`lifecycle.is_extracted`: 클래스와 명세가 있음)이고 버전이 있을 때만 계산한다. 추출 전(저신뢰 매핑 등 dedupe가 돌지 않는 상태)이면 `family_root`·`blocking_key`를 null로 써 옛 범위를 지운다 | dedupe가 돌지 않는 State에서 범위를 만들면 '다시 돌려도 안 보일' 범위가 남는다. set_class 전 저신뢰 경로(7.1 ⑧)에서 표시가 생기지 않게 |
| U1 | `IssueCode.label`(D14, 4.6절) | 새 필드 `label` | `IssueCode(kind, stages, label="")`의 **세 번째 필드**(기본값 `""`). `_state(label, *stages)`·`_feedback(label, *stages)`가 첫 인자로 받는다. 등록부 27개 코드 모두 비지 않은 고유 이름이고 테스트가 고정한다. PRD 6절 코드표의 '이름' 열은 U5가 더했고 등록부와 같은지 `test_issues.py`가 본다 | 기존 `IssueCode(kind, stages)` 호출을 깨지 않게 기본값을 두었다 |
| U1 | `migrate review-queue --apply`(4.4절 '이전') | 한 트랜잭션 | 건마다 쓰기 트랜잭션 하나(`replace_queue_group`: 읽은 라운드보다 새 payload가 없고 저장된 값이 읽은 값과 같을 때만). 출력에 '읽은 뒤 바뀌어 건너뜀 n건' | 슈퍼바이저 후속: busy_timeout 5초 동안 API를 막지 않게. 조건부 쓰기라 결과는 같고 다시 돌리면 0건이다 |
| U1 | `recheck_hints`의 상한(4.4절) | `ROW_NUMBER() … ≤ cap` | 창 함수를 서브쿼리(`.subquery()`) 안에서 매기고 바깥 `WHERE rn <= cap`. `_add_missing_columns`는 열마다 쓰기 엔진의 `begin()`(BEGIN IMMEDIATE)이고 `database is locked`도 다시 살펴보는 경로다 | 슈퍼바이저 후속: 창 함수는 WHERE에 못 쓴다. 동시 시작의 잠금 실패도 duplicate column과 같게 |
| U1 | 테스트 기대값 변경 | — | `test_part_migration.py`(`MIGRATE_ORDER` 문자열과 하위 명령 목록에 `review-queue`), `test_payload_migration.py`(`review-payloads --apply` 뒤 '다음' 안내가 `MIGRATE_REVIEW_QUEUE`), `test_ops_concurrency.py`(`_add_missing_columns`가 살펴보는 열 목록에 CR-004 열 넷) | 이전 순서에 `review-queue`를 정합 확인 앞에 넣은 설계(4.4절) 그대로의 결과다. 판정 규칙은 바뀌지 않았다 |
| U1 | 테스트 파일 | `test_register` 계열·`test_ops_web.py`·`test_ops_schema.py` | 새 `test_new_part_event.py`(사건·reconcile·AUTOINCREMENT), `test_ops_review_queue.py`(대기열 SQL·SQL ↔ Python 동등 표본), `test_recheck_watermark.py`(7.1 ①~⑫), `test_review_queue.py`, `test_queue_migration.py` | 기존 파일과 겹치지 않게 |
| U2 | `ACTION_LABELS`(4.2절, 소유 U1) | U1이 `issues.py`에 `"recheck": "중복 다시 확인"` | U2도 같은 줄을 고쳤다(소유 밖, 값은 같음). 머지에서 U1의 두 줄 형식을 남겼다 | `decision._contract_error`의 `invalid_decision` 메시지가 `ACTION_LABELS`로 조치 이름을 만든다(추출 전 recheck → '지금은 중복 다시 확인을(를) 할 수 없습니다', `test_decision.py`) |
| U2 | A-19 추출 전 409(D8, 4.3절) | `details.reason: "not_extracted"` | `details: {reason: "not_extracted", status}`(`status`는 검토 건 상태, 이 경로에서는 늘 `in_review`) | 다른 `INVALID_STATE`가 `details.status`를 싣는 꼴과 맞췄다. 화면은 `reason`만 본다 |
| U2 | 테스트 파일 | `test_api_flow.py`·`test_runner.py`·`test_cli_*` | 새 `test_recheck_api.py`(A-19 흐름·검사 순서·422), `test_runner.py`(recheck 작업), `test_cli_resume.py`(입력 상한 BadParameter) | 기존 파일과 겹치지 않게 |
| U3 | `document_view` 조립(D10, 4.3절) | `requests.documents`가 쪽 단위 저장분 수·재확인 힌트를 읽어 `DocumentView` | `views.document_view(..., *, queue: QueueFacts \| None = None)` 키워드 인자. 목록(A-11·A-21)은 `views.queue_facts(ctx, tasks)`로 쪽 단위 두 문장(저장분 수, 재확인 힌트)을 읽어 넘기고, 단건(A-01·A-03·A-04)은 없으면 그 검토 건 하나만 읽는다 | 단건 경로를 고치지 않고 목록 비용(6.6절)을 지킨다 |
| U3 | 테스트 파일 | `test_api.py` | 새 `test_api_review_queue.py`(A-21·사유·`resume_actions`·A-05 값 길이), A-19 라우트 422 표본(`BAD_REVIEWERS`)은 `test_api_history.py`, 데모 백엔드 A-19~A-21은 `test_demo_backend.py`, 라우트의 저장소 드라이버 import 금지는 `test_import_boundaries.py` | 기존 파일과 겹치지 않게. 묶음 통합(batch2 `1300397`)에서 `test_api_review_queue.py` 픽스처를 CR-006의 `upload_dir` 제거·`download_gate`에 맞췄다(기대값 그대로) |
| U4 | 결과 유도(D17, 4.6절 `review_history.py`) | 다음 payload에 invalid_decision → not_applied, reserve·register 이슈 → returned, 그 밖 applied. 없으면 상태로 | 같은 규칙을 `outcome_of(next_issues, status)`로: `invalid_decision`은 **review 단계**의 것만 보고 reserve·register 이슈보다 먼저 본다(둘 다면 not_applied), 되돌아옴의 단계는 `lifecycle.INVALIDATION["resume"]`. 상태 규칙은 `SETTLED_STATUSES = {registered, rejected, needs_review}` → applied, failed → failed, 그 밖(uploaded·processing·in_review) → pending. 결정이 없는 라운드는 읽지 않는다(`decision_rounds` = 결정 라운드 + 1) | 단계를 함께 봐야 다른 단계의 같은 코드에 흔들리지 않는다 |
| U4 | 이력 항목 거르기(D18) | 계약 밖 `action`만 빼고 `omitted` | 그에 더해 항목을 만들 수 없는 행(라운드가 정수가 아니어 `ReviewHistoryEntry` 검증 실패 등)도 빼고 `omitted`로 센다(로그는 `action_id`만). 정렬은 (라운드, `created_at`) | 옛 행 하나가 응답 전체를 500으로 만들지 않게(D18의 취지) |
| U4 | 테스트 파일 | `test_api.py` | 새 `test_api_history.py`(A-20 흐름·입력 상한 422·`details`에 원문 없음)와 `test_review_history.py`(순수 함수) | 기존 파일과 겹치지 않게. 422 처리기는 이미 pydantic 오류의 `input`을 싣지 않아(`loc`·`msg`만) `errors.py`를 고치지 않았다 |
| W1 | 대기 화면 파일(8절 W1) | `ReviewQueuePage.tsx`, `pages/queue/*`(필요하면) | `pages/queue/QueueFilters.tsx`·`QueueRow.tsx`·`query.ts`로 나눴다. 쿼리 상태는 주소 검색 매개변수에 두되 기본값(`tab=all`, `order=oldest`, `page=1`)은 주소에서 뺀다 | 주소가 짧고 기본 화면의 주소가 하나다. 새 UI 라이브러리 없음 |
| W1 | `proposal.test.tsx` | — | 목록 제안 배지 테스트의 대역만 A-11 → A-21(`ReviewQueuePage.example` 위에 행 셋, A-14·A-15는 빈 목록)로 바꿨다. 기대값은 그대로 | 검토 대기 화면이 A-11을 부르지 않는다 |
| W2 | '중복 다시 확인' 보조 버튼 자리(5.2절) | 띠가 없으면 중복 후보 패널 머리의 보조 버튼 | 중복 후보 패널(`DuplicatePanel`) **바로 위 한 줄**(설명 '값은 그대로 두고 중복 후보만 지금 부품 마스터로 다시 찾습니다' + 보조 버튼). 띠가 있으면 띠의 주 버튼만 그린다. 비활성 조건은 저장분(`pending_edits`)에 더해 **저장하지 않은 입력**도('저장하지 않은 입력이 있습니다. 저장하고 반영하거나 입력을 지운 뒤 다시 확인하세요') | `DuplicatePanel`을 고치지 않고 같은 자리에 둔다. 입력 중인 값이 있는데 재확인하면 다음 라운드에서 그 입력의 근거가 바뀐다(서버는 저장분만 안다) |
| W2 | 오류 배너(기존 동작 수정) | — | 재개가 실패한 뒤 다시 읽을 때(`load(keepError)`) 방금 보인 오류 배너(409 등)를 지우지 않는다 | 기존 화면은 실패 직후 다시 읽기가 배너를 지워 409 이유가 사라졌다(설계 7.3 W2 '409 오류 배너' 항목을 지키려면 필요했다) |
| W2 | `proposal.test.tsx` | — | 대역에 A-20 경로 한 줄(`ReviewHistoryView.registered`). 기대값은 그대로 | 검토 화면이 진입 때 이력을 읽는다 |
| U5 | PRD 예시 테스트 | — | `test_contracts.py`의 PRD resume 예시 줄 수 7 → 8(recheck 한 줄)과 그 줄이 계약을 통과하는지 확인. `test_issues.py`에 PRD 6절 '이름' 열 = `IssueCode.label` 비교를 더했다 | 설계 8절 U5가 PRD #contract에 recheck 예시를, #issues에 이름 열을 더한다 |
| B2-FIX-B | 목록 조회(6.6절·D10·D11, 25 S3·db 사소) | `requests.documents`가 행마다 `get_source_doc`·`current_payload`(+`find_earlier_doc`·`latest_action`)를 읽고, 카드 `group`은 payload의 `group_of` | 쪽 단위 묶음 읽기 넷(`OpsRepo.source_docs_by_ids`·`current_payloads`·`earlier_docs`·`latest_actions`, `views.PageReads`)으로 문장 수가 쪽 크기와 무관하다(200건 기준 약 800 → 일정). 카드 `group`은 저장된 `queue_group`(+저장분이면 `pending_edits`)이고 저장값이 없을 때만 payload로 계산한다. `latest_action`은 같은 라운드 동점이면 나중에 만든 것(`created_at`·`action_id` 내림차순). `ReviewQueueQuery.page` 상한 `PAGE_MAX`(10만, 넘으면 422) | 규칙이 바뀌고 `migrate review-queue` 전이면 카드와 탭이 어긋났다. 큰 `page`는 int64 넘침으로 500이었다. 동점 규칙이 없으면 단건·묶음 읽기가 다른 작업을 고를 수 있다 |

### 남은 일(묶음 후속)

- 사이드바 메뉴의 검토 대기 건수가 아직 A-11(`size=200`)로 센다. A-21 `counts.total`로 바꿀지 정한다(DECISIONS '남은 일')
- 배포 전부터 대기 중인 건은 다음 재판정 전까지 재확인 표시가 없다(9절 R4, 의도)
- LangGraph를 올릴 때 7.1 ⑥·⑩이 회귀 항목이다(6.2 (a), DECISIONS '남은 일')
- PRD #layout 디렉터리 트리의 새 파일(`review_queue.py`·`review_history.py`·`queue_migration.py`·`text_safety.py`·`api/routes_queue.py`·`api/routes_history.py`·웹 `pages/queue/*`·`review/HistoryPanel.tsx`)은 묶음 문서 마무리 단위가 함께 반영한다
