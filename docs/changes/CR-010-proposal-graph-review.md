# CR-010 온톨로지 제안 그래프 보기와 웹 등록 판단

- 상태: **v1(설계 초안, 교차 검토 전)**. 3차 묶음 지침(`D:\opms_wt\batch3-brief.md`)을 따른다
- 작성: 2026-11-02, 3차 묶음 설계 세션(슈퍼바이저 opms-56 지시). 미결 결정은 '묻지 말고 정하고 근거를 남긴다'는 지침에 따라 이 문서에서 정했다
- 원문(사용자, 11/02): "웹에서 제안받은 온톨로지를 그래프로 보고 관계를 보고 등록할지 말지 판단할 수 있게 해줘."
- 기준: test/temp `735874e`, docs/PRD.md(앵커로 참조), CLAUDE.md, CR-003 설계서·기획, CR-007 설계서, web/docs/DESIGN.md
- 결정 번호: 그래프 `G1`~, 판단 `J1`~, 공통 `X1`~(3절)
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 슈퍼바이저 위임으로 확정을 요청한다):
  - **계약(contracts.py)**: `CONTRACT_VERSION` "4" → "5". `ProposalStatus`·`ProposalState`에 값 둘(`accepted`·`declined`), 새 모델, `OntologyProposalView.last_decision`. **저장되는 `ReviewPayload`의 필드는 바꾸지 않는다**(버전 값만, 5.3절)
  - **Protocol**: `ProposalStore`에 메서드 넷(`decide`·`decisions`·`last_decisions`·`page`), 새 Protocol `ProposalGraphBuilder`. 그 밖의 Protocol 시그니처는 그대로
  - **운영 DB 스키마**: 새 표 `ontology_proposal_decision`(추가만). 기존 표·열은 그대로
  - **settings.yaml**: 새 절 `proposal_review`(4.4절)
  - **CR-003 상태 기계**: 상태 둘과 전이 여섯을 더한다(3.2절). CLI `apply`·`reject`·`mark-synced`의 출발 상태가 넓어진다
  - **CLAUDE.md 문장**: 7절의 다섯 문장(사용자 반영)
- **바꾸지 않는 것**: State 필드, Issue 코드, interrupt payload·resume 형식, Neo4j 그래프 모델(새 쿼리 없음), 의존성(웹·파이썬 모두), `ontology/` 내용, gold 기대값, `diff_compiled`·lint·제안 검사의 판정, 노드 코드. **YAML 쓰기·커밋·sync는 지금처럼 관리자 CLI와 사람만 한다**

---

## 1. 배경과 현재 코드

CR-003은 제안을 만들고(웹 버튼), 관리자가 CLI로 검사·반영한다. 웹 승인은 '검토자 식별(SSO)이 정해진 뒤 2단계'로 미뤘다. 지금 화면은 제안을 **글 목록**으로만 보이고, 등록할지 판단할 길이 없다. 사용자가 원하는 것은 둘이다.

1. 제안된 클래스·속성·개념·표기를 **지금 온톨로지 안에서의 관계**(상위·계열 루트·형제·물려받는 속성·쓰는 개념 체계·표기 충돌·검사 경고)로 보는 것
2. 그 그림을 보고 **등록할지 말지 웹에서 판단**하는 것

| 무엇 | 지금 | 위치 |
|---|---|---|
| 제안 상태 | `queued·running·failed·draft·invalid·approved·applied·rejected·superseded`. 상태 군 넷(in_flight·generated·approved·closed) | `src/registry/proposals/records.py:18`, `:37-42` |
| 전이 표 | `draft → approved`(apply), `draft·invalid → rejected`(CLI reject), `approved → draft`(revert), `→ superseded`(mark-synced). 웹이 일으키는 전이는 `(없음) → queued`·`failed → queued`뿐 | `records.py:53-63` |
| `approved`의 뜻 | **원본(YAML)에 덧붙였고 sync를 기다린다.** apply가 파일을 쓰고 해시를 다시 본 뒤에만 `draft → approved` | `records.py:40`, `src/registry/proposals/apply.py:764-794` |
| 처리한 사람 | `decided_by`는 도착 상태가 approved·rejected일 때만 쓸 수 있고 revert만 지운다. `human_approved`는 'superseded이면서 decided_by가 있음'을 승인에서 온 것으로 본다(이 불변식에 기댄다) | `src/registry/stores/proposal_store.py:9-11`, `:40-42`, `:67-80`, `src/registry/proposals/followup.py:80-88` |
| CLI | `apply`는 draft(또는 재실행 approved)만, `reject`는 draft·invalid만, `mark-synced`는 draft·invalid·approved를 superseded로 | `apply.py:739`, `src/registry/cli.py:772`, `src/registry/proposals/synced.py:29` |
| 웹 API | A-17 요청, A-18 한 건 조회. **목록·판단 경로 없음** | `src/registry/api/routes_proposals.py:23-37`, PRD #web-api A-17·A-18 행 |
| 제안 화면 | 검토 화면 안의 `ProposalPanel`. 상태별 고정 문구와 클래스·속성·제약·개념을 **목록으로**, 검사 오류·경고를 문장으로 보인다. 문자열은 텍스트 노드로만 그린다(E42) | `web/src/pages/review/ProposalPanel.tsx:18-28`, `:72-139` |
| 가상 적용 | `source_of(snapshot)`(스냅샷에서 원본을 되살림, 다시 컴파일하면 같은 해시) + `apply_draft` + `compile_source(new_classes=…)` | `src/registry/proposals/check.py:122-143`, `:152-172`, `:307-329` |
| '추가만' 판정 | `diff_compiled(현재, 가상 적용)`의 `added`와 `Class:*.sibling_markers` 변경만 허용 | `check.py:344-359` |
| lint 대상 표기 | `LintFinding.target`은 `diff.Change.target`과 같은 꼴(`Class:HexBolt`, `Property:length`, `Term:<norm>`) | `src/registry/ontology/lint.py:16` |
| 버전 비교 | CR-007 `compare.compare(base, target)`(펼침·절별 개수·표기 절)과 `VersionComparer`(결과 LRU, 동시 비교 세마포어) | `src/registry/ontology/compare.py:84-90`, `:104-134` |
| 버전 열람 API | A-29~A-32. 카탈로그(`OntologyCatalog`) 스냅샷 캐시·503·409 규칙 | `src/registry/api/routes_ontology.py:68-128`, `src/registry/ontology/catalog.py:85-95` |
| 스냅샷 모델 | `CompiledClass`(parent·leaf·path·family_root·properties(유효 제약)·declared·key_properties·own_distinguishing·sibling_markers·terms) | `src/registry/ontology/compiled.py:43-58` |
| 검토자 이름 | **웹은 상수 `REVIEWER = '검토자'`**(로그인 없음, T7). 메모의 '이름 입력+브라우저 저장'(10/26)은 아직 구현되지 않았다 | `web/src/pages/review/types.ts:3` |
| 인증 | 없음. API는 `127.0.0.1`에만 바인딩(S-5) | `docs/DECISIONS.md:251`, PRD 1절 범위 표 |
| 웹 승인 보류 근거 | "승인자 식별이 sync와 같은 수준(OS 사용자 + git 작성자)", "웹 승인은 인증·역할이 정해진 뒤 2단계" | CR-003 E7(`CR-003-ontology-agent.md:53`), 기획 `CR-003-ontology-agent-plan.md:245`, `docs/DECISIONS.md:1279` |
| 데모 | 버전 하나(`FileOntologySource`)라 제안 **생성**까지만 된다(E30). `GoldLibrary`는 `data/specs`+`data/gold`의 응답만 알고, gold 응답에는 `ontology_proposal` 키가 없어 데모 제안은 늘 `failed(no_prepared_response)`다 | `src/registry/context.py:221-257`, `src/registry/llm/gold_llm.py:82-105` |
| 웹 메뉴 | 사이드바 '온톨로지' 구역에 '스키마 버전' 하나 | `web/src/components/Layout.tsx:27` |
| 계약 버전 | `CONTRACT_VERSION = "4"`, `ReviewPayload.contract_version: Literal["4"]` | `src/registry/contracts.py:20`, `:211` |
| CLAUDE.md | 원칙 3 "사람이 승인하기 전에는 어디에도 반영하지 않는 제안 데이터", 원칙 16 "제안 문장은 사람 승인 전에는 …", '하지 말 것' 자동 반영 금지·화면에서 판단 금지·새 UI 라이브러리 금지, Neo4j '플러그인 없음' | `CLAUDE.md:27-28`, `:49`, `:68-72`, `:87` |

측정(이 문서 작성 중, 본 폴더 .venv): 현행 `ontology/`(클래스 5·속성 8·개념 7·표기 57)의 `compile_ontology` 56ms, `source_of` → `compile_source` 다시 컴파일 2ms(해시 같음). 요청 하나에서 가상 적용을 컴파일해도 비용이 작다. 규모가 커질 때를 위해 결과를 캐시한다(G12).

---

## 2. 목표와 비목표

**목표**
1. 제안 한 건을 **그래프**로 본다. 새 요소(클래스·속성·개념·표기)를 지금 온톨로지의 문맥(상위 경로·계열 루트·형제 리프·물려받는 속성·쓰는 개념 체계·표기 충돌)과 함께 보고, 검사 결과(제안 검사 + lint W1~W5·L1~L6)를 해당 노드에 붙여 본다
2. **서버가** 노드·간선·상태(`new`·`changed`·`existing`)·배치 칸을 계산하고, 화면은 그리기만 한다
3. 새 UI 라이브러리 없이 **직접 그린 SVG**로, 키보드로 다룰 수 있고, 같은 내용을 **표**로도 본다
4. 제안이 지금 버전에 적용되면 무엇이 바뀌는지를 **CR-007 비교 결과 형식 그대로** 본다(현재 → 가상 적용)
5. 웹에서 **등록 승인(accept)·반려(decline)** 판단을 남긴다. 판단은 제안 상태와 판단 기록만 바꾼다
6. 관리자는 `registry ontology proposal list --status accepted`로 반영 대기열을 보고, 지금처럼 CLI로 반영한다
7. 데모 백엔드에서 표본 제안의 그래프와 판단까지 화면으로 진행된다

**비목표**
- 웹·API·실행기에서 apply·sync·커밋·PR을 부르는 것(CLAUDE.md '하지 말 것')
- 인증·역할(SSO). 이 CR은 인증을 더하지 않는다
- 제안 내용의 웹 수정(관리자 `--edited`는 CLI 그대로)
- 온톨로지 전체 그래프 탐색기(버전 화면의 그래프화는 후속)
- 그래프 확대·축소·끌기 같은 자유 배치(스크롤과 '맞춤'만)
- neosemantics(n10s) 사용(8절은 채택될 때의 관계만 적는다)

---

## 3. 결정 표

### 3.1 그래프(서버)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| G1 | **그래프는 서버가 계산한다.** 새 순수 모듈 `proposals/graph.py`의 `build_graph(record, basis, *, settings, comparer) -> BuiltGraph`가 노드·간선·상태·배치 칸·검사 연결을 만들고, API는 계약 모델로 옮기기만 한다 | CLAUDE.md '화면에서 판단하지 않는다'. 무엇이 새것인지, 무엇이 물려받은 것인지, 무엇이 충돌인지는 판단이다. 파이썬에서 결정적으로 시험할 수 있다 | 화면이 `OntologyProposalView` + A-31 스키마를 받아 관계를 조립(판단이 화면에 감), 그래프 DB 질의 |
| G2 | **기준(basis)은 Neo4j 현재 버전이다.** `ctx.ontology.current_version()` → `catalog.get` → `catalog.snapshot`(CR-007 스냅샷 캐시). 제안의 `base_version`과 다르면 `basis.stale = true`이고 화면이 띠를 보인다. 저장된 `check_result`(생성 때 base 기준)는 그대로 보이고, 현재 기준 lint·컴파일 결과를 함께 붙인다(G7) | apply가 적용하는 곳은 현재 버전이다(apply 3(a), `apply.py` 4.3절). 판단은 '지금 넣으면 어떻게 되는가'여야 한다. 파이프라인 캐시를 빌리지 않는다(CR-007 V25) | base 기준(옛 그림으로 판단), 둘 다 그리기(화면이 복잡) |
| G3 | **가상 적용은 기존 함수 그대로다**: `apply_draft(source_of(current), body)` → `compile_source(issue_levels, new_classes)`. `body`는 `edited`가 있으면 수정본, 없으면 `draft`(`views.proposal_view`와 같은 규칙, `src/registry/api/views.py:253`). 컴파일이 실패하면 `basis.virtual_compiled = false`이고 **덮어 그리기 모드**(G9)로 그린다 | 제안 검사·apply와 같은 가상 적용이라 '그래프에서 본 것'과 '반영될 것'이 같다. YAML을 읽지 않는다(원칙 2) | 그래프 전용 병합 로직(규칙이 둘), `ontology/` 원본 읽기 |
| G4 | **범위는 이웃만이다.** 새 클래스마다 ① 루트까지 상위 경로 ② 부모의 기존 자식(형제, `max_siblings`까지, 넘으면 `more` 노드) ③ 새 클래스와 그 새 자식. 속성은 새 클래스(새 리프는 가상 적용 스냅샷의 유효 속성)와 새 속성. 개념 체계는 보이는 개념형 속성의 체계와 새 개념의 체계, 개념은 새 개념과 그 상위(broader) 사슬, 체계마다 기존 선택 가능 개념 `max_concepts_per_scheme`까지(넘으면 `more`). 표기는 새 클래스의 표기와 그 표기와 충돌하는 기존 대상. 전체 노드 `max_nodes`, 간선 `max_edges`를 넘으면 뒤에서 자르고 `truncated` | 온톨로지 전체를 그리면 판단에 필요한 관계가 묻힌다. 상한이 있어야 응답과 화면이 유한하다(CR-007 V11과 같은 태도) | 온톨로지 전체, 상한 없음 |
| G5 | **노드 id는 `diff.Change.target`·`LintFinding.target`과 같은 꼴**(`Class:HexNut`, `Property:nutHeight`, `Scheme:material`, `Concept:SUS304`, `Term:<norm>`). `more` 노드는 `More:<부모 id>:<종류>` | 검사 항목·lint·비교 변경을 문자열 비교 하나로 노드에 붙인다. 나중에 RDF IRI로 옮길 때도 접두 하나로 바뀐다(8절) | 순번 id, 계약마다 다른 꼴 |
| G6 | **상태는 셋이다.** `new` = 이 제안이 만든 코드(`new_codes`)나 이 제안의 표기·제약. `changed` = 현재와 가상 적용 사이 `compare.compare`의 변경이 있는 기존 코드(예: 형제 추가로 `sibling_markers`가 바뀐 리프). `existing` = 문맥. 간선도 같은 셋이다 | 사람이 '무엇이 늘고 무엇이 영향받는가'를 한눈에 본다. `changed`의 출처가 CR-007 비교라 판정 규칙이 하나다 | 새것/기존 둘(영향이 안 보임), 화면에서 비교 |
| G7 | **검사 연결**: ① 저장된 `check_result`의 오류·경고(`source=check`, base 기준) ② 현재 기준 `lint(가상 원본, 가상 스냅샷, new_classes)`에서 **현재 원본의 lint에 없던** 항목(`source=lint`) ③ 가상 적용 컴파일 오류(`source=compile`). `target`이 노드 id와 같으면 그 노드에, 아니면 그래프 머리 `findings`에 둔다. 메시지는 이미 이스케이프된 문자열이다(`check._message`, `draft.escape_text`) | W1~W5·L1~L6이 '어느 노드의 문제인가'로 보인다. 현재 원본에 이미 있던 경고를 새 문제처럼 보이지 않는다(제안 검사 `_compile`과 같은 기준, `check.py:325-327`) | 저장된 결과만(stale일 때 낡음), 모든 lint(소음) |
| G8 | **변경 목록은 CR-007 재사용**: `VersionComparer.compare(current, virtual)` 결과를 `OntologyChangeView`(A-32와 같은 모델)로 담는다. `required_bump`도 그대로 싣는다 | 버전 비교 화면과 같은 표·같은 해석. 비교 결과 LRU·세마포어를 그대로 쓴다(키가 두 해시라 제안·기준이 바뀌면 자연히 새 키) | 제안 전용 diff 표 |
| G9 | **덮어 그리기 모드**(가상 적용 컴파일 실패, 상태 `invalid` 포함): 현재 스냅샷 + 제안 본문으로 그린다. 새 클래스의 유효 속성은 부모의 유효 속성 + 제안 제약으로만 보이고 `effective_partial = true`. 변경 목록은 비운다 | 검사를 통과하지 못한 제안도 왜 안 되는지 관계로 볼 수 있어야 한다. 실패한 컴파일 결과를 지어내지 않는다(원칙 4) | 그래프 없이 오류만 |
| G10 | **배치 칸은 서버가, 픽셀은 화면이 정한다.** 노드마다 `lane`(class·property·concept·term), 클래스 차선은 `layer`(경로 깊이)와 `slot`(정수 또는 .5), 옆 차선은 `order`(0부터). 클래스 차선 칸 매기기는 4.3절 알고리즘 하나(깊이 우선, 리프에 연속 정수, 부모 = 첫·끝 자식의 가운데). 화면은 `x = slot × 칸 너비`, `y = layer × 칸 높이` 같은 상수 곱만 한다 | 정렬·겹침 회피가 서버의 결정적 함수라 같은 제안은 늘 같은 그림이다. 글꼴·화면 폭에 기대는 픽셀 계산은 화면에 둔다 | 서버 픽셀 좌표(글꼴 결합), 화면 Sugiyama 구현(판단·복잡도가 화면에), d3·elkjs·dagre(새 라이브러리, CLAUDE.md 금지) |
| G11 | **노드 상세는 응답 안에 있다.** 클래스 노드 중 새 클래스와 목표 클래스에는 `effective`(유효 속성 표: 필수·범위·선언한 클래스·핵심·블로킹·구분·상태)를 싣는다. 속성 노드는 자료형·기준 단위·체계, 새 요소는 근거 인용(`ProposalQuote`) | 노드를 고를 때마다 API를 다시 부르지 않는다. 물려받은 속성과 새 제약을 한 표에서 구별한다 | 노드별 상세 API, A-31 재사용(제안이 반영되기 전이라 없음) |
| G12 | **`ProposalGraphService`**(새 `proposals/graph_service.py`)가 `(proposal_id, updated_at, basis.hash)` 키 LRU(`graph_cache_size`)와 동시 계산 세마포어(`max_concurrent_graphs`, `graph_wait_seconds`를 넘기면 `GraphBusy` → 503 `ONTOLOGY_BUSY`)를 갖는다. 판단 상태(J7)는 캐시하지 않고 요청마다 붙인다 | CR-007 V24와 같은 형태라 운영 규칙이 하나다. 제안 행이 바뀌면 `updated_at`이 바뀌어 키가 바뀐다 | 캐시 없음(요청마다 컴파일), 전역 잠금 |
| G13 | 그래프를 만드는 쪽은 **Neo4j·YAML·체크포인터를 읽지 않는다.** 스냅샷은 카탈로그에서, 제안은 운영 DB에서만. `proposals/graph.py`는 `neo4j`·`sqlalchemy`·`registry.ontology.loader`를 import하지 않는다(정적 테스트) | 원칙 2·9, CLAUDE.md '체크포인터를 읽지 않는다' | |

### 3.2 판단(상태 기계·저장)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| J1 | **새 상태 둘: `accepted`(웹 등록 승인, 관리자 반영 대기), `declined`(웹 반려, 관리자 확인 대기).** 둘 다 종결 상태가 아니다. 새 상태 군 `judged = {accepted, declined}` | 기존 `approved`는 '원본에 덧붙임'이라 웹 판단과 뜻이 다르다(apply·revert·reconcile·`class_suggestion`이 그 뜻에 기댄다). 인증 없는 판단은 되돌릴 수 있어야 한다(J4) | `approved` 재사용(파일 없이 approved → reconcile 검사 9가 오판, apply가 draft만 받음), 웹 반려를 `rejected`(종결)로 |
| J2 | **전이**: 웹(A-35) `draft → accepted·declined`, `accepted → declined`, `declined → accepted`. CLI `apply`는 `draft·accepted → approved`(declined는 거부), CLI `reject`는 `draft·invalid·accepted·declined → rejected`, `mark-synced`는 `accepted·declined`도 superseded로. revert는 지금처럼 `approved → draft` | 웹 판단은 1차 판단이고 최종(파일 쓰기·종결)은 관리자 CLI다. 상태 기계의 종결 상태(applied·rejected·superseded)는 여전히 CLI·sync만 만든다 | 웹이 종결까지, 웹 '판단 취소'(→ draft. 서로 바꾸기로 충분) |
| J3 | **`accepted`·`declined`로 가는 전이는 `ProposalStore.decide` 하나만 한다.** `transition()`은 이 둘을 도착 상태로 받지 않는다(ValueError). `decide`는 한 쓰기 트랜잭션에서 조건부 UPDATE(`WHERE proposal_id = :id AND status = :expected`)가 `rowcount == 1`일 때만 판단 행을 INSERT한다 | 상태가 바뀌면 늘 판단 기록이 있다(감사 불변식). CR-008 `write_session` 규칙 그대로 | 두 번의 쓰기(어긋남 가능), 상태만 |
| J4 | **판단 기록은 새 표 `ontology_proposal_decision`(덧붙이기만).** `decided_by`·`decided_at`·`decision_reason`(제안 행)은 **CLI 전용 뜻 그대로** 둔다 | `human_approved`가 'superseded + decided_by'로 승인 출신을 가린다(`followup.py:80-88`). 웹이 decided_by를 쓰면 declined → superseded가 승인으로 오인된다. 판단을 바꾼 이력이 남아야 인증 없는 기간의 감사가 된다 | 제안 행에 web_* 열(이력 없음), decided_by 공유 |
| J5 | **반영 게이트는 바꾸지 않는다.** apply는 draft도 계속 받는다. accepted가 아니어도 관리자가 반영할 수 있고, apply 출력에 '웹 판단: 없음/누가·언제·무엇'을 보인다. declined만 거부한다("웹에서 반려된 제안이다. 웹에서 판단을 바꾸거나 reject하라") | SSO 전의 웹 판단은 '누가'를 보증하지 못하므로 반영의 필수 조건으로 삼지 않는다. 승인 주체는 여전히 OS 사용자 + git 작성자다(CR-003 E7의 근거 유지). 웹을 끈 운영(J8)에서도 CLI 흐름이 그대로 돈다. declined를 막는 것은 사람이 반대한 것을 실수로 반영하지 않게 하려는 것이다 | apply가 accepted만(인증 없는 값이 게이트), declined도 허용(반대 판단 무시) |
| J6 | **판단 요청 형식**: `ProposalDecisionIn {reviewer: Reviewer, decision: "accept"\|"decline", expected_status: "draft"\|"accepted"\|"declined", comment: Comment}`. decline은 공백 아닌 `comment`가 필수(계약 검증기, 422) | 다른 웹 요청과 같은 `Reviewer`·`Comment` 상한·금지 문자(CR-004 D19, `contracts.py:89-93`). `expected_status`가 낙관적 동시성 키다 | 사유 선택지 Literal(제안 반려 사유 분류가 아직 없다), If-Match 헤더 |
| J7 | **판단 가능 여부는 서버 값이다**: `decision.enabled`, `decision.allowed`(`accept`·`decline` 부분집합), `decision.blockers`(닫힌 코드). 순수 함수 `proposals/judgement.py`의 `decision_options(status, basis, enabled)`가 정한다. accept는 상태가 draft·declined이고 현재 기준 가상 적용이 컴파일될 때만, decline은 draft·accepted일 때 | CLAUDE.md '화면에서 판단하지 않는다'(allowed_actions·approve_blockers와 같은 방식). 지금 버전에 컴파일되지 않는 제안을 '등록 승인'하면 관리자 대기열에 반영할 수 없는 건이 쌓인다 | 화면이 상태로 버튼 판단, stale이면 accept 금지(apply가 어차피 다시 검사하므로 과함) |
| J8 | **SSO 전 보호 장치**: settings `proposal_review.web_decisions`(기본 **true**). false면 `decision.enabled = false`, `allowed = []`, `blockers = [web_decisions_disabled]`, A-35는 403 `WEB_DECISION_DISABLED`. 그래프 보기는 끄지 않는다 | 사용자가 이 기능을 요청했다. API는 `127.0.0.1`에만 열리고(S-5), 같은 신뢰 수준에서 이미 검토 승인(부품을 Neo4j에 **등록**)을 이름만으로 받는다. 웹 판단은 그보다 약한 효과(상태 표시)이고 되돌릴 수 있으며(J1·J2), 반영은 CLI다(J5). 서버를 로컬 밖에 열거나 SSO 전에 막고 싶은 운영은 false로 둔다 | 기본 false(요청한 기능이 기본으로 안 보임), 플래그 없음(운영 선택지 없음), 인증 추가(CLAUDE.md 금지) |
| J9 | **판단자 이름은 입력받는다.** 판단 패널에 이름 칸(필수, `Reviewer` 규칙)을 두고 브라우저 저장소(`kplm.reviewer`, 읽기·쓰기 모두 try/catch)에 기억한다. 검토 화면의 상수 `REVIEWER`(T7)는 이 CR에서 바꾸지 않는다(후속 F2) | 판단 기록의 가치가 '누가'에 있다. 메모(10/26) '1차는 이름 입력 + 브라우저 저장'과 맞다. 검토 화면까지 바꾸면 범위가 커지고 다른 단위와 겹친다 | 상수 '검토자'(기록 가치 없음), 검토 화면 동시 변경 |
| J10 | **멱등과 경합**(A-35, 4.2절): 같은 판단을 다시 보내면(지금 상태 = 이 판단의 도착 상태이고, 마지막 판단 행의 판단·이름·메모가 같음) 쓰지 않고 200. 그 밖에 `status ≠ expected_status`면 409 `PROPOSAL_STATE_CHANGED`(`details.status`). 조건부 UPDATE에 지면 다시 읽어 같은 판정을 한 번 더 한다 | 버튼 두 번 누름은 1건만 남는다(검토 승인 A-06과 같은 요구). CLI apply·reject와의 경쟁은 조건부 전이 하나로 정해진다 | 클라이언트가 만든 요청 id(계약 늘어남), 마지막 쓰기 승리 |
| J11 | **CLI와의 경합 규칙**: apply의 마지막 전이는 `from_={draft, accepted}`다. apply가 파일을 쓴 뒤 웹이 accepted → declined로 바꾸면 apply 전이가 실패하고, 기존 E38대로 덧붙인 조각을 걷어 내고 실패한다. 웹 판단이 CLI reject에 지면 409. reset·시작 정리는 in_flight만 건드려 겹치지 않는다 | 기존 조건부 전이·원복 경로를 그대로 쓴다. 새 잠금이 없다 | apply가 판단을 무시하고 덮어씀 |
| J12 | **반영 뒤**: 관리자는 `proposal list --status accepted`(이름·시각·메모를 함께 보임)로 대기열을 보고 지금 절차(apply → 커밋 → gold·eval → PR·머지 → sync → mark-synced)를 따른다. 반영되면 상태는 approved → applied로 가고, 검토 건에는 지금처럼 `class_suggestion`이 뜬다(E23 그대로) | 사람 몫은 바뀌지 않는다(CLAUDE.md '적용과 머지는 온톨로지 관리자') | 웹 승인 즉시 자동 PR(2단계) |
| J13 | `accepted → superseded`는 `human_approved`에 넣지 **않는다**(지금 draft → superseded와 같은 취급). 판단 기록은 남는다 | E23의 '사람이 승인'은 CLI 승인(decided_by)이다. 바꾸면 class_suggestion 의미가 바뀐다. 필요하면 후속(F4) | 웹 승인도 human_approved |

### 3.3 공통(계약·화면·운영)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| X1 | **새 API 셋**: A-33 목록, A-34 그래프(+판단 상태), A-35 판단(4.2절). A-18 응답에는 `last_decision`만 더한다 | A-18은 검토 화면이 폴링한다. 그래프·판단 가능 여부(컴파일 필요)를 매 폴링에 계산하지 않는다 | A-18에 그래프 포함, 판단 이력 별도 API |
| X2 | A-35의 응답은 **A-34와 같은 `ProposalGraphView`**다 | 판단 뒤 화면이 같은 모델로 다시 그린다(호출 하나). 그래프는 캐시돼 있다 | `OntologyProposalView`만(판단 상태를 다시 부름) |
| X3 | **화면**: 새 경로 `/ontology/proposals`(목록), `/ontology/proposals/:proposalId`(그래프 + 판단). 사이드바 '온톨로지' 구역에 '온톨로지 제안'(`account_tree`, 배지 없음). 검토 화면 `ProposalPanel`에 '관계 그래프로 보기' 링크와 마지막 판단 한 줄 | 판단은 검토 건이 아니라 제안 단위다. 배지는 폴링을 늘린다(CR-007 V16과 같은 이유) | 검토 화면 안에 그래프(좁음), 배지 |
| X4 | **새 UI 라이브러리 없음**: SVG는 React 요소로 직접 그린다(`<svg>`, `<g>`, `<rect>`, `<path>`, `<text>`, `<title>`). 색은 tailwind 토큰(DESIGN.md)만 | CLAUDE.md '하지 말 것' | d3·cytoscape·react-flow·elkjs·dagre |
| X5 | **신뢰할 수 없는 문자열**(라벨·정의·표기·인용·메모)은 SVG `<text>`·`<title>`과 HTML 텍스트 노드로만 그린다. `dangerouslySetInnerHTML`·`innerHTML`·`foreignObject`를 쓰지 않는다(정적 검사 + vitest) | E42와 같은 원칙을 그래프에도. `foreignObject`는 HTML 문맥을 다시 연다 | 라벨에 HTML 서식 |
| X6 | **CONTRACT_VERSION "5"**. 저장 payload는 버전 값만 바뀐다(E24 방식) | 응답 Literal 값이 늘고 새 모델이 생긴다(contracts.py 머리 규칙) | 버전 유지(하위 호환 아님: 옛 화면이 모르는 상태 값) |
| X7 | **데모**: `GoldLibrary`가 `data/specs`+`data/gold` 말고 **데모 전용 짝 `data/demo/proposals/`**(사양서 + `.llm.json`)도 읽는다. 내용은 `tests/fixtures/proposals/nut_spec.md`·`nut_spec.llm.json`의 사본이다. 데모에서 너트 사양서를 올리면 저신뢰 → 제안 요청 → 그래프 → 웹 판단(accepted)까지 간다. apply 이후는 데모에서 안 된다(E30 그대로) | 데모가 Neo4j·LLM 없이 그래프를 보여야 한다. `data/gold`·`data/specs`는 gold 평가 입력이라 건드리지 않는다(E29). 테스트 픽스처를 운영 코드가 읽지 않는다 | 시작 때 제안 행 주입(검토 건·문서 행까지 지어내야 함), `data/gold`에 추가 |
| X8 | **reconcile 검사 13**(보고만): ① accepted·declined인데 마지막 판단 행이 없거나 그 `to_status`가 지금 상태와 다르다(어긋남 수에 넣음) ② accepted 대기 목록(정보, 어긋남 수에 넣지 않음) | J3 불변식을 운영에서 확인한다. 대기열을 관리자가 놓치지 않는다 | 검사 없음, --apply 수정(무엇이 맞는지 정할 근거 없음) |
| X9 | 목록 A-33은 **`ProposalStore.page`**(SQL 쪽 나눔, 최신 먼저)를 쓴다. 검토 번호는 `OpsRepo.documents_by_ids` 한 번 | `list()`는 큰 JSON 열(draft·check_result·llm_output)까지 전부 읽는다. CR-007 V13과 같은 일괄 조회 | `list()` 후 파이썬 자르기 |

---

## 4. 계약·API·저장소 변경

### 4.1 계약(contracts.py, C10-0)

```python
CONTRACT_VERSION = "5"   # ReviewPayload.contract_version·Health.contract_version도 Literal["5"]

# records.py와 get_args 비교 테스트로 묶는다(E20)
ProposalStatus = Literal["queued", "running", "failed", "draft", "invalid", "accepted", "declined",
                         "approved", "applied", "rejected", "superseded"]
ProposalState = Literal["requested", "ready", "invalid", "failed", "accepted", "declined",
                        "approved", "applied", "rejected"]          # 목록 요약(followup.proposal_state)

# ---------------------------------------------------------------- CR-010 웹 판단
ProposalDecision = Literal["accept", "decline"]                       # judgement.DECISIONS와 같다
ProposalDecisionBlocker = Literal[
    "web_decisions_disabled",   # settings.proposal_review.web_decisions = false
    "status_not_decidable",     # draft·accepted·declined 밖(그 상태에서 그 판단이 전이 표에 없음 포함)
    "basis_compile_failed",     # 현재 버전 위 가상 적용이 컴파일되지 않는다(accept만 막는다)
]
DecidableStatus = Literal["draft", "accepted", "declined"]


class ProposalDecisionView(ContractModel):
    """판단 기록 한 줄(운영 DB ontology_proposal_decision). 문자열은 텍스트로만 그린다."""
    decision_id: str                 # ULID
    decision: ProposalDecision
    from_status: ProposalStatus
    to_status: ProposalStatus
    reviewer: str
    comment: str
    basis_version: str | None        # 판단할 때 본 그래프의 기준 버전
    decided_at: str                  # UTC 초 단위 ISO


class ProposalDecisionIn(ContractModel):
    """A-35 요청. decline이면 comment가 공백이 아니어야 한다(model_validator, 422)."""
    reviewer: Reviewer
    decision: ProposalDecision
    expected_status: DecidableStatus
    comment: Comment = ""


class ProposalDecisionState(ContractModel):
    enabled: bool                               # settings.proposal_review.web_decisions
    allowed: list[ProposalDecision]             # 서버가 정한 순서(accept, decline)
    blockers: list[ProposalDecisionBlocker]     # allowed에서 빠진 이유(코드순)
    history: list[ProposalDecisionView]         # 최신 먼저, max_decisions_shown까지


# ---------------------------------------------------------------- CR-010 그래프
GraphNodeKind = Literal["class", "property", "scheme", "concept", "term", "more"]
GraphStatus = Literal["new", "changed", "existing"]
GraphLane = Literal["class", "property", "concept", "term"]
GraphEdgeKind = Literal[
    "subclass_of",       # 자식 → 부모
    "declares",          # 클래스 → 속성(그 클래스 원본에 제약이 있다, declared)
    "key_property",      # 계열 루트 → 핵심 속성
    "distinguished_by",  # 클래스 → 구분 속성(own_distinguishing)
    "uses_scheme",       # 개념형 속성 → 체계
    "in_scheme",         # 개념 → 체계
    "broader",           # 개념 → 상위 개념
    "labels",            # 표기 → 대상
    "collides_with",     # 표기 → 같은 정규화 표기를 이미 가진 다른 대상
]
GraphNodeFlag = Literal[
    "target", "family_root", "leaf", "ancestor", "sibling", "key", "blocking", "distinguishing",
    "sibling_marker", "required", "reused", "selectable", "none_concept", "collision", "truncated",
]
GraphFindingSource = Literal["check", "lint", "compile"]
GraphFindingSeverity = Literal["error", "warning"]


class GraphFinding(ContractModel):
    source: GraphFindingSource
    severity: GraphFindingSeverity
    code: str                        # 제안 검사 코드, "lint:W4", "compile"
    target: str | None               # 노드 id 꼴(이스케이프됨)
    message: str                     # 이스케이프된 문장


class GraphEffectiveProperty(ContractModel):
    prop: str
    label: str
    required: bool
    min: float | None
    max: float | None
    declared_at: str                 # 이 제약을 적은 가장 가까운 클래스(자신 포함)
    key: bool
    blocking: bool
    distinguishing: bool
    status: GraphStatus              # new = 새 속성이거나 이 제안이 단 제약


class GraphNodeView(ContractModel):
    id: str                          # "Class:HexNut" 꼴(G5)
    kind: GraphNodeKind
    code: str
    label: str                       # 표시 이름(라벨 ko → en → 코드). 새 요소는 LLM 문자열(텍스트로만)
    status: GraphStatus
    lane: GraphLane
    layer: int | None                # class 차선만
    slot: float | None               # class 차선만(정수 또는 .5)
    order: int                       # 차선 안 순서(class 차선은 깊이 우선 순서)
    flags: list[GraphNodeFlag]       # 정렬
    definition: str | None
    datatype: Literal["string", "decimal", "concept"] | None
    canonical_unit: str | None
    scheme: str | None
    quote: ProposalQuote | None      # 새 요소의 근거 인용
    hidden_count: int | None         # kind == "more"일 때 숨긴 수
    effective: list[GraphEffectiveProperty] | None   # 새 클래스·목표 클래스만(G11)
    effective_partial: bool          # 덮어 그리기 모드(G9)
    findings: list[GraphFinding]


class GraphEdgeView(ContractModel):
    id: str                          # "{kind}:{source}->{target}"
    kind: GraphEdgeKind
    source: str
    target: str
    status: GraphStatus
    required: bool | None            # declares
    blocking: bool | None            # key_property


class ProposalGraphBasis(ContractModel):
    base_version: str
    basis_version: str               # 그래프를 계산한 Neo4j 현재 버전
    stale: bool                      # basis_version != base_version
    virtual_compiled: bool
    required_bump: OntologyBump | None       # 현재 → 가상 적용(G8). 컴파일 실패면 null


class ProposalGraphView(ContractModel):
    """A-34·A-35. 화면은 이 값만 그린다(노드·간선·상태·배치 칸·판단 가능 여부)."""
    proposal: OntologyProposalView
    review_no: str | None
    basis: ProposalGraphBasis
    nodes: list[GraphNodeView]       # 차선 순서(class, property, concept, term), 차선 안 order
    edges: list[GraphEdgeView]       # id순
    truncated: bool
    findings: list[GraphFinding]     # 노드에 붙지 않은 검사 결과
    changes: list[OntologyChangeView]        # CR-007 모델 그대로(G8)
    total_changes: int
    changes_truncated: bool
    decision: ProposalDecisionState


class ProposalSummaryCounts(ContractModel):
    classes: int
    properties: int
    concepts: int
    terms: int
    check_errors: int
    check_warnings: int


class OntologyProposalSummary(ContractModel):
    """A-33 목록 한 줄. target_label은 제안 본문의 라벨(LLM 문자열, 텍스트로만)."""
    proposal_id: str
    review_id: str
    review_no: str | None
    status: ProposalStatus
    base_version: str
    target_class: str | None
    target_label: str | None
    requested_by: str
    requested_at: str
    updated_at: str
    counts: ProposalSummaryCounts
    last_decision: ProposalDecisionView | None


class OntologyProposalPage(Page[OntologyProposalSummary]):
    pass

# OntologyProposalView(A-17·A-18·DraftView 안)에 한 필드
#     last_decision: ProposalDecisionView | None
```

- `REQUEST_MODELS`에 `ProposalDecisionIn`, `RESPONSE_MODELS`에 `ProposalGraphView`·`OntologyProposalPage`를 더한다
- `contract_examples.py`: 너트 제안의 그래프 예시(draft, 판단 가능), 판단 이력이 있는 accepted 예시, 덮어 그리기 모드(invalid) 예시, 목록 예시. 웹 테스트 대역이 이 예시를 응답으로 쓴다
- `web/src/api/products.ts` 머리 주석의 "contract_version 5로 올린다"를 "6"으로 고친다(CR-003 2R13과 같은 처리)

### 4.2 웹 API(PRD #web-api 표에 더할 행)

| 번호 | 요청 | 하는 일 | 쓰는 것 | 응답 |
|---|---|---|---|---|
| A-33 | `GET /ontology-proposals?status=&page=&size=` | 제안 목록. `status`는 반복 가능(ProposalStatus), 생략하면 `draft·invalid·accepted·declined`. 최신 먼저 | `ProposalStore.page`·`last_decisions`, `OpsRepo.documents_by_ids` | 200 `OntologyProposalPage`, 422 `INVALID_REQUEST`(모르는 상태, `page`가 1~`PAGE_MAX` 밖, `size`가 1~`proposal_review.max_page_size` 밖) |
| A-34 | `GET /ontology-proposals/{proposal_id}/graph` | 그래프·변경 목록·판단 상태(4.3절) | `ProposalStore`, `OntologyCatalog`(현재 버전), `VersionComparer`, `ProposalGraphService` | 200 `ProposalGraphView`, 404 `PROPOSAL_NOT_FOUND`, 409 `PROPOSAL_NOT_READY`(queued·running·failed: 본문이 없다), 409 `SNAPSHOT_UNREADABLE`, 503 `ONTOLOGY_BUSY`(+Retry-After), 409 `ONTOLOGY_NOT_SYNCED`(현재 버전 없음) |
| A-35 | `POST /ontology-proposals/{proposal_id}/decision` (`ProposalDecisionIn`) | 웹 등록 판단. 제안 상태와 판단 기록만 쓴다(4.5절 순서) | `ProposalStore.decide`, `ProposalGraphService` | 200 `ProposalGraphView`(새 판단 또는 같은 판단 반복), 403 `WEB_DECISION_DISABLED`, 404 `PROPOSAL_NOT_FOUND`, 409 `PROPOSAL_STATE_CHANGED`(`details.status`), 409 `DECISION_NOT_ALLOWED`(`details.blockers`), 422 `INVALID_REQUEST`(이름·메모 규칙, decline 메모 없음), 409·503(A-34와 같은 스냅샷 오류) |

- 라우트는 새 파일 `api/routes_proposal_review.py`이고, 규칙은 `api/requests.py`(새 함수 셋)·`proposals/judgement.py`·`proposals/graph_service.py`에 둔다(CLAUDE.md '라우트에 규칙을 넣지 않는다')
- 체크포인터·실행기를 쓰지 않는다. A-35의 쓰기는 한 트랜잭션의 UPDATE 하나 + INSERT 하나뿐이다
- 본문 상한은 `settings.api.body_limit`의 JSON 기본값을 따른다(새 경로별 값 없음)
- 새 오류 코드: `PROPOSAL_NOT_READY`·`PROPOSAL_STATE_CHANGED`·`DECISION_NOT_ALLOWED`(409), `WEB_DECISION_DISABLED`(403), `ONTOLOGY_NOT_SYNCED`(409). `ERROR_RESPONSES`에 403을 더한다

### 4.3 그래프 빌더(`proposals/graph.py`, C10-1)

입력: `record`(제안 행), `basis`(현재 버전 메타·스냅샷), `settings.proposal_review`, `comparer`. 출력: `BuiltGraph`(노드·간선·`truncated`·`findings`·변경·basis). 순서:

1. `body = record.edited or record.draft`. 없으면(`queued·running·failed`) `ProposalNotReady`
2. 가상 적용: `apply_draft(source_of(current), ProposalDraft(**body))` → `compile_source(..., new_classes=새 클래스)`. 실패하면 덮어 그리기 모드(G9)와 `source=compile` 항목
3. 새 코드 집합 `N = draft_codes(body)`(이미 있는 함수 `draft.draft_codes`), 변경 코드 집합 `C = {(section, code) | compare(current, virtual).changes}`
4. 노드 고르기(G4) → 상태 정하기(G6) → 플래그 → 상세(G11) → 검사 붙이기(G7)
5. 배치 칸(아래) → 상한 자르기(`max_nodes`·`max_edges`, 자른 노드에 걸린 간선도 뺀다) → 정렬

**클래스 차선 칸 매기기**(결정적, 한 함수 `class_layout(roots, children) -> {id: (layer, slot, order)}`):

```
자식 순서: 기존 자식(코드순) → 새 자식(제안 순서 = 부모 먼저, 코드순) → more 노드
next = 0
visit(n, depth):
    order[n] = 방문 순서(깊이 우선, 전위)
    layer[n] = depth
    if 보이는 자식이 없다: slot[n] = next; next += 1
    else: 자식을 차례로 visit(c, depth+1); slot[n] = (slot[첫 자식] + slot[끝 자식]) / 2
루트(경로의 맨 위 클래스)들을 코드순으로 visit(r, 0)
```

- 같은 layer 안에서 slot은 엄격히 늘어난다(겹치지 않음, 속성 테스트). 부모 slot은 자식 범위의 가운데라 간선이 교차하지 않는다(트리이므로)
- 옆 차선 `order`:
  - property: ① 목표 클래스(없으면 첫 새 리프)의 계열 핵심 속성(핵심 속성 순서) ② 나머지 유효 속성(선언한 클래스의 깊이, 코드) ③ 다른 새 클래스의 유효 속성 중 앞에 없던 것(같은 기준) ④ 새 속성 중 앞에 없던 것(제안 순서)
  - concept: 체계(코드순)마다 체계 노드 → 그 체계의 개념(broader 사슬을 위에서 아래로, 같은 깊이는 새 개념 먼저, 코드순) → more
  - term: 새 클래스 순서대로 그 클래스의 새 표기(제안 순서)
- 표기 충돌(`collides_with`)의 상대가 보이지 않는 대상이면 그 대상을 해당 차선 끝에 `existing` + `collision` 플래그로 더한다

**상태·플래그 규칙(요약)**

| 대상 | new | changed | existing | 플래그 |
|---|---|---|---|---|
| 클래스 | `Class:X ∈ N` | `("class", X) ∈ C` | 그 밖 | `target`(= `target_of(record)`), `family_root`(`family_root == X`), `leaf`, `ancestor`, `sibling` |
| 속성 | `Property:p ∈ N` | `("property", p) ∈ C` | 그 밖 | `key`·`blocking`·`distinguishing`·`sibling_marker`·`required`(목표 클래스 기준), `reused`(기존 속성에 새 제약) |
| 개념·체계 | `Concept:c ∈ N`, 체계는 새 개념만 담으면 existing | `("concept", c) ∈ C` | 그 밖 | `selectable`, `none_concept` |
| 표기 | 새 클래스의 `terms` | - | 충돌 상대 | `collision`(정규화 표기가 현재 `terms`에서 다른 대상을 가리킨다) |
| 간선 | 양 끝 중 하나가 new이거나 새 제약(`declares`) | 끝 노드가 changed인 `key_property`·`distinguished_by` | 그 밖 | `required`·`blocking` 값 |

### 4.4 settings.yaml·config.py(C10-0)

```yaml
proposal_review:            # 온톨로지 제안 그래프 보기·웹 판단(CR-010). 처음 정한 값이고 운영하며 조정한다
  web_decisions: true       # false면 웹 판단(A-35)이 403이고 화면의 판단 버튼이 사라진다. SSO 전에 서버를 로컬 밖에 열면 false
  max_siblings: 12          # 새 클래스의 부모 아래 기존 형제를 그리는 수. 넘으면 '외 n개' 노드
  max_concepts_per_scheme: 20  # 체계마다 그리는 기존 선택 가능 개념 수(새 개념과 그 상위는 따로 모두)
  max_nodes: 150            # 그래프 노드 상한. 넘으면 뒤에서 자르고 truncated
  max_edges: 400            # 간선 상한
  max_decisions_shown: 20   # 판단 이력을 응답에 싣는 수(최신 먼저)
  default_page_size: 20     # A-33 size 생략 시
  max_page_size: 100        # A-33 size 상한
  graph_cache_size: 16      # (proposal_id, updated_at, 기준 해시) 그래프 LRU
  max_concurrent_graphs: 2  # 동시에 계산하는 그래프 수
  graph_wait_seconds: 10    # 계산 차례를 기다리는 시한. 넘으면 503
```

`config.py`에 `ProposalReviewSettings`(모두 양수, `max_page_size ≤ PAGE_MAX`, `default_page_size ≤ max_page_size`)를 더한다. 변경 목록 상한은 CR-007 `ontology_versions.max_diff_changes`를 그대로 쓴다(같은 `VersionComparer`).

### 4.5 상태 기계(`proposals/records.py`, C10-0)

```python
ProposalStatus = Literal["queued", "running", "failed", "draft", "invalid", "accepted", "declined",
                         "approved", "applied", "rejected", "superseded"]
STATUS_GROUPS = {
    "in_flight": {"queued", "running"},
    "generated": {"failed", "draft", "invalid"},
    "judged":    {"accepted", "declined"},          # 새 군. 웹 판단, 관리자 대기
    "approved":  {"approved"},
    "closed":    {"applied", "rejected", "superseded"},
}
TRANSITIONS = {
    "queued":   {"running", "failed"},
    "running":  {"draft", "invalid", "failed"},
    "failed":   {"queued"},
    "draft":    {"accepted", "declined", "approved", "rejected", "superseded"},   # + 웹 판단 둘
    "invalid":  {"rejected", "superseded"},
    "accepted": {"declined", "approved", "rejected", "superseded"},  # 웹 / apply / CLI reject / mark-synced
    "declined": {"accepted", "rejected", "superseded"},              # 웹 / CLI reject / mark-synced
    "approved": {"draft", "applied", "superseded"},
    "applied": set(), "rejected": set(), "superseded": set(),
}
JUDGED_STATUSES = STATUS_GROUPS["judged"]   # transition()이 도착 상태로 받지 않는다(decide만, J3)
# 판단 → (출발 상태, 도착 상태)
WEB_DECISIONS = {"accept": ({"draft", "declined"}, "accepted"), "decline": ({"draft", "accepted"}, "declined")}
```

| 전 | 후 | 누가 | 바뀌는 곳 |
|---|---|---|---|
| draft·declined | accepted | A-35 accept | 새 |
| draft·accepted | declined | A-35 decline | 새 |
| draft·**accepted** | approved | `proposal apply` | `apply.py:739`(출발 검사), `:788`(`from_={DRAFT, ACCEPTED}`) |
| draft·invalid·**accepted·declined** | rejected | `proposal reject` | `cli.py:772` |
| draft·invalid·**accepted·declined**·approved | superseded | `mark-synced` | `synced.py:29` `SUPERSEDABLE` |
| approved | draft | `apply --revert` | 그대로(판단 이력은 남고 화면은 다시 draft로 판단할 수 있다) |

- `apply`는 `declined`이면 파일을 쓰기 전에 거부한다. 출력에 마지막 웹 판단(이름·시각·판단·메모를 `json.dumps` 이스케이프로)을 보인다
- `followup.proposal_state`: accepted·declined는 이름 그대로. `request_state`는 같은 키의 행이 accepted·declined면 기존 행 200(지금 규칙 그대로)
- `ProposalPanel`(검토 화면)의 approved 문구를 '관리자가 원본에 반영했습니다 · sync 대기'로 바꿔 accepted('등록 승인됨 · 관리자 반영 대기')와 헷갈리지 않게 한다

### 4.6 운영 DB(`stores/ops_repo.py`, C10-0)

```python
class OntologyProposalDecisionRow(Base):
    __tablename__ = "ontology_proposal_decision"
    __table_args__ = (Index("ix_proposal_decision_proposal", "proposal_id", "decided_at"),)

    decision_id: Mapped[str] = mapped_column(String(26), primary_key=True)          # ULID(서버)
    proposal_id: Mapped[str] = mapped_column(String(26), ForeignKey("ontology_proposal.proposal_id"))
    decision: Mapped[str] = mapped_column(String(16))                                # accept·decline
    from_status: Mapped[str] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16))
    reviewer: Mapped[str] = mapped_column(String(200))
    comment: Mapped[str] = mapped_column(Text, default="")
    channel: Mapped[str] = mapped_column(String(8), default="web")                  # 지금은 web만(F3)
    basis_version: Mapped[str | None] = mapped_column(String(32))
    decided_at: Mapped[str] = mapped_column(default=_now)
```

- 새 표라 `create_all`이 만든다. 기존 표·열은 그대로다. SQLite 전용 문법을 쓰지 않는다(CR-008 8.4절 규칙)
- **CR-009(PostgreSQL)와의 순서**: CR-009가 Alembic(또는 버전 표 + 고정 DDL) 기준 개정을 먼저 머지하면, 이 표는 그 방식의 새 개정 하나로 더한다. CR-010이 먼저면 CR-009 기준 개정이 이 표를 흡수한다. 슈퍼바이저가 머지 순서로 정한다(9절)

`ProposalStore` 추가(Protocol + `SqlProposalStore`):

```python
@dataclass(frozen=True)
class DecisionRecord:          # records.py
    decision_id: str; proposal_id: str; decision: Literal["accept", "decline"]
    from_status: ProposalStatus; to_status: ProposalStatus
    reviewer: str; comment: str; channel: str; basis_version: str | None; decided_at: str

def decide(self, proposal_id: str, *, decision: Literal["accept", "decline"], expected: ProposalStatus,
           reviewer: str, comment: str, basis_version: str | None, decision_id: str) -> bool:
    """WEB_DECISIONS[decision]의 출발 상태에 expected가 없으면 ValueError. 한 write_session에서
    UPDATE ontology_proposal SET status=도착, updated_at WHERE proposal_id=:id AND status=:expected →
    rowcount == 1일 때만 판단 행 INSERT. 아니면 아무것도 쓰지 않고 False(J3)."""

def decisions(self, proposal_id: str, limit: int) -> list[DecisionRecord]: ...          # 최신 먼저
def last_decisions(self, proposal_ids: list[str]) -> dict[str, DecisionRecord]: ...     # 목록용, 한 쿼리
def page(self, statuses: set[ProposalStatus], offset: int, limit: int) -> tuple[list[ProposalRecord], int]: ...
```

- `transition(to ∈ JUDGED_STATUSES)`는 ValueError다(J3). `transition`의 `decided_by` 규칙(`proposal_store.py:67-80`)은 그대로다

`ProposalGraphBuilder`(새 `proposals/graph_types.py`, C10-0. C10-1 구현, C10-2는 가짜로 시험):

```python
@dataclass(frozen=True)
class BuiltGraph:
    basis: ProposalGraphBasis
    nodes: tuple[GraphNodeView, ...]
    edges: tuple[GraphEdgeView, ...]
    truncated: bool
    findings: tuple[GraphFinding, ...]
    changes: tuple[OntologyChangeView, ...]
    total_changes: int
    changes_truncated: bool

class ProposalNotReady(Exception): ...        # 본문 없음 → 409 PROPOSAL_NOT_READY
class GraphBusy(Exception): wait_seconds: float   # → 503 ONTOLOGY_BUSY
class OntologyNotSynced(Exception): ...       # 현재 버전 없음 → 409

class ProposalGraphBuilder(Protocol):
    def build(self, record: ProposalRecord) -> BuiltGraph:
        """현재 버전 기준. 카탈로그의 SnapshotBusy·SnapshotUnreadable·VersionNotFound는 그대로 올린다."""
```

- 조립: `Backend.proposal_graphs: ProposalGraphBuilder`, `ApiServices.proposal_graphs`. 운영은 Neo4j 카탈로그, 데모는 `MemoryOntologyCatalog`(CR-007 V15)와 같은 비교 서비스를 쓴다

### 4.7 A-35 처리 순서(`api/requests.py`)

1. `store.get` → 없으면 404
2. `web_decisions`가 false면 403
3. **같은 판단 반복**: `record.status == WEB_DECISIONS[decision].도착`이고 마지막 판단 행의 (decision, reviewer, comment)가 요청과 같으면 쓰지 않고 그래프 응답 200
4. `record.status != expected_status`면 409 `PROPOSAL_STATE_CHANGED`(`details.status = record.status`)
5. `built = graph_service.build(record)`(캐시) → `judgement.decision_options(record.status, built.basis, enabled)`. 요청 판단이 `allowed`에 없으면 409 `DECISION_NOT_ALLOWED`(`details.blockers`)
6. `store.decide(..., expected=expected_status, basis_version=built.basis.basis_version, decision_id=new_ulid())`. False면 다시 읽어 3을 한 번 더 보고, 아니면 409 `PROPOSAL_STATE_CHANGED`
7. 다시 읽은 행으로 그래프 응답 200(그래프는 `updated_at`이 바뀌어 새 키지만 기준 해시·본문이 같아 계산은 비교 캐시를 탄다)

### 4.8 CLI·reconcile(C10-2)

- `proposal list`: 상태 목록이 records에서 오므로 `--status accepted`가 바로 된다. 줄 끝에 마지막 웹 판단(`판단 accept · 이름 · 시각`)을 붙인다
- `proposal show`: 판단 이력(`decisions(limit=settings.proposal_review.max_decisions_shown)`)을 `json.dumps`로 덧붙인다(E42, C1 이스케이프)
- `proposal apply`: 4.5절. `proposal reject`: 출발 상태 넓힘, 메시지 "(draft·invalid·accepted·declined만)"
- `mark-synced`: `SUPERSEDABLE`에 accepted·declined
- reconcile 검사 13(X8): `ReconcileReport.proposal_decisions`(어긋남 행)·`accepted_waiting`(정보). `problem_count`에 ①만 더한다
- `ops_commands.py`: 새 문자열 `PROPOSAL_ACCEPTED_QUEUE = "uv run registry ontology proposal list --status accepted"`(화면 안내 문구가 쓴다)

### 4.9 데모(C10-2)

- `GoldLibrary(specs_dir, gold_dir, sha_of_review, *, extra=((data/demo/proposals, data/demo/proposals),))`: 같은 폴더에 사양서와 `.llm.json`을 둔다. 해시 충돌(같은 사양서가 두 곳)은 시작할 때 ValueError
- 새 파일 `data/demo/proposals/nut_spec.md`, `nut_spec.llm.json`(`tests/fixtures/proposals/`의 사본. 픽스처와 같은지 테스트로 고정), `data/demo/README.md` 한 단락(데모 전용, gold 평가 입력이 아님)
- 데모 흐름: 업로드 → 처리 → 저신뢰(클래스 패널) → '온톨로지 제안 요청' → draft → '관계 그래프로 보기' → accept → 상태 accepted. 화면에 '반영은 관리자가 CLI로 합니다' 고정 문구

---

## 5. 화면(C10-3·C10-4)

### 5.1 경로와 구성

- 사이드바 '온톨로지' 구역: `{ to: '/ontology/proposals', icon: 'account_tree', label: '온톨로지 제안', meta: 'REVIEW' }`(배지 없음)
- `/ontology/proposals`(`ProposalsPage.tsx`): 상태 필터(기본 = 서버 기본값, 칩: 판단 대기 draft·검사 실패 invalid·등록 승인 accepted·반려 declined·전체), 표(검토 번호, 목표 클래스 라벨·코드, 상태 배지, 새 요소 개수, 검사 오류·경고, 마지막 판단, 요청 시각). 행 → 그래프 화면
- `/ontology/proposals/:proposalId`(`ProposalReviewPage.tsx`): 머리(상태 배지, 검토 건 링크, `기준 base → 현재 basis`, stale 띠 "제안 이후 규칙이 바뀌었습니다. 아래는 현재 규칙 기준입니다"), 탭 `관계 그래프`·`변경 목록`(CR-007 `DiffPage`의 변경 표를 `ontology/ChangeTable.tsx`로 떼어 함께 쓴다)·`검사 결과`, 오른쪽 열 `노드 상세` + `판단`
- 검토 화면 `ProposalPanel`: 상태가 draft·invalid·accepted·declined·approved·applied·superseded면 '관계 그래프로 보기' 링크, `last_decision`이 있으면 한 줄("웹 판단: 등록 승인 · 이름 · 시각")

### 5.2 그래프 그리기(`ProposalGraph.tsx` + 순수 `graphLayout.ts`)

- `graphLayout(view, consts) -> {width, height, nodes: [{id, x, y, w, h}], edges: [{id, d, kind, status}]}`: 상수 곱과 차선 시작점 더하기만 한다(정렬·판단 없음). 상수: 클래스 칸 168×88, 클래스 상자 148×44, 옆 차선 항목 220×32(간격 8), 차선 간격 48
- 간선: `subclass_of`는 자식 위 가운데 → 부모 아래 가운데의 꺾은선(`M x y V m H x2 V y2`). 차선을 넘는 간선(`declares`·`key_property`·`distinguished_by`·`uses_scheme`·`in_scheme`·`labels`·`collides_with`)은 **선택한 노드에 걸린 것만** 3차 베지어로 그린다. 처음 선택은 목표 클래스(없으면 첫 새 클래스). 관련 항목은 테두리를 굵게, 나머지는 배경만 옅게(글자 대비는 유지)
- 모양(DESIGN.md 뜻 그대로): `new` = 1.5px **점선(dashed)** primary 테두리 + '새' 표식(미확정 스테이징), `changed` = status-review 테두리 + '영향' 표식, `existing` = slate-line 실선. 물려받은 관계는 점선(dotted). 오류가 있으면 status-err 점 + 개수, 경고는 status-review. 색만으로 구별하지 않는다(모양·글자 표식)
- 라벨은 상자 폭에 맞춰 글자 수로 자르고 '…', 전체는 `<title>`과 상세 패널에. 모두 텍스트 노드(X5)
- 크기: `<svg viewBox>`를 쓰고 바깥 상자가 스크롤한다. '맞춤' 단추는 폭에 맞춰 축소(`width=100%`), 다시 누르면 1:1. 움직임 효과 없음
- 범례(`GraphLegend`): 상태 셋, 간선 종류, 표식

### 5.3 키보드·보조 기술

| 키 | 동작 |
|---|---|
| Tab | 그래프에 들어오면 선택 노드 하나에만 초점(roving tabindex). 다시 Tab이면 그래프를 떠나 상세·판단 패널로 |
| ↑ / ↓ | 클래스 차선: 부모 / 첫 보이는 자식. 옆 차선: 이전 / 다음 항목 |
| ← / → | 클래스 차선: 같은 layer의 이전 / 다음 slot. 옆 차선: 같은 차선에서 아무 일 없음 |
| `[` / `]` | 이전 / 다음 차선의 '선택 노드와 관련된 첫 노드'(없으면 그 차선의 첫 노드) |
| Home / End | 차선의 첫 / 끝 노드 |
| Enter / Space | 선택(상세 패널 갱신, 차선 간 간선 다시 그림) |
| Esc | 목표 클래스로 |

- 노드 `<g role="button" tabIndex aria-pressed aria-label="새 클래스 육각너트(HexNut), 상위 너트, 경고 1건">`. 그래프 `role="group" aria-label="제안 관계 그래프" aria-describedby=<키 안내>`. 상세 패널은 `aria-live="polite"`
- 초점 표시: 2px primary 외곽선(DESIGN.md 입력 초점과 같은 값)
- **표 보기**(`GraphTable.tsx`): 노드 표(차선·상태·코드·라벨·표식·검사), 관계 표(종류·출발·도착·상태·필수/블로킹), 선택 클래스의 유효 속성 표. `<caption>`과 `<th scope>`. 단추 '표로 보기/그래프로 보기'로 바꾸고 선택은 브라우저 저장소(`kplm.proposalGraphView`, try/catch). 768px 미만에서는 표가 기본
- 다음 이동 대상 계산(`nextFocus(view, id, key)`)은 서버가 준 layer·slot·order·간선만 읽는 순수 함수다(판단이 아니라 이동)

### 5.4 판단 패널(`DecisionPanel.tsx`)

- 보이는 것: 상태 문구, `decision.blockers`를 고정 문장으로(코드 → 문구 표), 이름 칸(필수, `maxLength` 200, 저장값으로 채움), 메모 칸(`maxLength` 1000, decline이면 필수 표시), 단추 '등록 승인'(`decision.allowed`에 accept가 있을 때만)·'반려'(decline이 있을 때만). `enabled`가 false면 단추 대신 "이 서버에서는 웹 판단을 껐습니다. 관리자에게 CLI 반영을 요청하세요"
- 승인은 확인 대화상자(기존 `review/modals.tsx` 형식): "새 클래스 n · 새 속성 n · 새 개념 n. 관리자가 CLI로 반영하기 전에는 규칙이 바뀌지 않습니다"
- 보내는 값: `expected_status = view.proposal.status`(받은 값 그대로). 응답 200이면 응답으로 다시 그린다. 409 `PROPOSAL_STATE_CHANGED`면 "다른 곳에서 상태가 바뀌었습니다" 알림 후 A-34를 다시 읽는다. 409 `DECISION_NOT_ALLOWED`·403도 다시 읽는다. 화면은 성공 여부를 상태 코드와 응답 값으로만 판정한다
- 판단 이력 목록(`decision.history`): 판단·이름·시각·메모(텍스트 노드)

---

## 6. 오류·경합·멱등·보안 검토

| 상황 | 결과 |
|---|---|
| 같은 승인 단추를 빠르게 두 번 | 첫 요청 draft → accepted + 행 1. 둘째는 4.7 3(같은 판단 반복)으로 200, 행 그대로 1 |
| 두 사람이 동시에 accept·decline | 조건부 UPDATE 하나만 이긴다. 진 쪽은 409 `PROPOSAL_STATE_CHANGED`(다시 읽은 상태) |
| 웹 accept와 CLI apply | apply 전이 `from_={draft, accepted}`라 순서와 무관하게 approved로 간다(웹이 먼저면 accepted → approved, apply가 먼저면 웹은 409) |
| apply가 파일을 쓴 뒤 웹 decline | apply의 마지막 전이가 실패 → 덧붙인 조각을 걷어 내고 실패(E38 경로). 관리자가 판단을 확인한다 |
| 웹 판단과 CLI reject | 조건부. 진 쪽이 409 또는 CLI 실패 메시지 |
| 판단 중 sync로 현재 버전이 바뀜 | 판단은 상태만 바꾸므로 막지 않는다. 기록의 `basis_version`이 본 그림을 남긴다. 다음 A-34는 새 기준으로 다시 계산 |
| 그래프 계산 폭주 | 세마포어 + 대기 시한 → 503 `ONTOLOGY_BUSY` + Retry-After. 결과 LRU |
| 신뢰할 수 없는 문자열 | 라벨·정의·인용은 생성 때 `text_rejected`·길이 상한을 지났다(E35). 화면은 텍스트로만 그린다(X5). 메모·이름은 `Reviewer`·`Comment` 금지 문자 규칙 |
| 인증 없음 | 3.2절 J8: 127.0.0.1 바인딩, 효과가 상태 표시뿐, 되돌릴 수 있음, 이력 표, 끄는 설정, 반영은 OS 사용자 CLI |
| 판단 기록 어긋남(수동 DB 수정 등) | reconcile 검사 13 ① |
| 그래프가 너무 큼 | `max_nodes`·`max_edges`·`more` 노드, `truncated` 띠 |

---

## 7. CLAUDE.md 문장 변경(사용자 반영. 정확한 문안)

1. 원칙 3, 둘째 줄
   - 전: `그 출력은 사람이 승인하기 전에는 어디에도 반영하지 않는 제안 데이터다. 출력은 Pydantic 스키마 + with_structured_output.`
   - 후: `그 출력은 온톨로지 관리자가 적용 명령으로 옮기기 전에는 어디에도 반영하지 않는 제안 데이터다(웹의 등록 판단은 제안 상태와 판단 기록만 바꾼다). 출력은 Pydantic 스키마 + with_structured_output.`
2. 원칙 16, 넷째 줄
   - 전: `온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 사람 승인 전에는 온톨로지·프롬프트·화면 외 어디에도 쓰지 않는다.`
   - 후: `온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 적용 전에는 운영 DB의 제안 행과 화면(텍스트로만 그린다. 그래프의 SVG 포함) 밖 어디에도 쓰지 않는다.`
   - 근거: 지금 문장은 '온톨로지·프롬프트·화면 외'가 '그 셋에는 써도 된다'로도 읽힌다. 적용 전 제안 문장이 실제로 있는 곳은 운영 DB와 화면뿐이다
3. '하지 말 것' 자동 반영 금지 줄 뒤에 이어서
   - 전: `- 온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다.`
   - 후: `- 온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다. 웹의 제안 판단(A-35)은 제안 상태(accepted·declined)와 판단 기록만 쓴다. 웹·API·실행기에서 apply·sync를 부르지 않는다.`
4. '하지 말 것' 화면 판단 줄
   - 전: `- 화면에서 판단하지 않는다. 승인 가능 여부·허용 조치·이슈 등급은 서버 값(allowed_actions, approve_blockers, pending_edits, issues)만 본다.`
   - 후: `- 화면에서 판단하지 않는다. 승인 가능 여부·허용 조치·이슈 등급은 서버 값(allowed_actions, approve_blockers, pending_edits, issues, 제안 판단의 allowed·blockers)만 본다. 제안 그래프의 노드·간선·상태·배치 칸(layer·slot·order)도 서버 값을 그리기만 한다.`
5. '명령어' 온톨로지 제안 줄
   - 전: `- 온톨로지 제안(관리자, 서버와 같은 DATABASE_URL로): uv run registry ontology proposal list | show <id> | apply <id> [--edited PATH] |`
   - 후: `- 온톨로지 제안(관리자, 서버와 같은 DATABASE_URL로): uv run registry ontology proposal list [--status accepted(웹 등록 승인 = 반영 대기)] | show <id> | apply <id> [--edited PATH] |`

바꾸지 않는 문장: '새 UI 라이브러리를 추가하지 않는다'(이 CR이 지킨다), '인증을 추가하지 않는다'(J8은 설정 스위치이지 인증이 아니다), Neo4j '플러그인 없음'(8절, n10s 검토 결과에 따라 슈퍼바이저가 따로 정한다).

---

## 8. neosemantics(n10s)를 나중에 도입한다면

이 설계는 n10s에 **기대지 않는다.** 그래프는 파이썬에서 `CompiledOntology` 스냅샷과 운영 DB 제안 행으로만 만들고, Neo4j에는 새 쿼리·쓰기가 없다. 채택되면 다음과 같이 맞물린다.

| 측면 | n10s가 들어올 때 | 이 CR의 태도 |
|---|---|---|
| 제안을 Neo4j에 넣기 | `n10s.rdf.import`·`n10s.onto.import`로 가상 적용 결과를 Neo4j에 넣으면 '반영 전 제안이 정본 저장소에 들어가는' 경로가 된다 | **하지 않는다.** CLAUDE.md '자동 반영 금지·Neo4j 직접 쓰기 금지', 원칙 2. 제안 그래프는 반영 전 데이터라 운영 DB와 화면에만 있다 |
| 내보내기 | 반영된 버전(`:OntologyVersion` 스냅샷)을 SKOS/OWL로 내보내는 일은 n10s로 할 수 있다 | 노드 id를 `Class:HexNut` 꼴로 둔 것(G5)은 접두 하나로 IRI(`<ns>Class/HexNut`)에 대응시키기 위해서다. 내보내기는 CR-007 F(`registry ontology export`)의 후속이다 |
| 검사 | `n10s.validation.shacl`로 SHACL 검사를 Neo4j 안에서 할 수 있다 | CR-003 E9(SHACL 안 씀, compile lint로)와 충돌한다. 채택하더라도 제안 검사는 sync 전 단계라 Neo4j에 데이터가 없다. 그래프의 검사 연결(G7)은 lint·제안 검사 결과를 그대로 쓴다 |
| 그래프 모델 | n10s는 `:Resource`·`:Class`·`uri` 등 자기 모델과 `n10s_unique_uri` 제약을 요구한다 | 지금 Neo4j 그래프 모델(`:Class`·`:Concept`…)과 겹칠 수 있다. 그 결정은 n10s 검토(슈퍼바이저)의 몫이고, 이 CR의 그래프 응답 모델은 Neo4j 모델과 무관하다 |
| 그리기 | n10s는 화면을 주지 않는다(Neo4j Browser·Bloom은 운영자 도구) | 웹 그래프는 계속 SVG 직접 그리기다 |
| 운영 | 플러그인 설치(이미지 설정), CLAUDE.md '플러그인 없음' 문장 변경, testcontainers 이미지 변경 | 이 CR은 그 어느 것도 요구하지 않는다 |

---

## 9. 구현 단위

```
C10-0 접점(계약·상태 기계·저장·설정) ─┬─▶ C10-1 그래프 빌더(서버) ──────┐
                                      ├─▶ C10-2 API·CLI·reconcile·데모 ──┼─▶ C10-5 문서
                                      ├─▶ C10-3 웹 그래프 컴포넌트 ──┬───┘
                                      └─▶ C10-4 웹 목록·판단 화면 ───┘
       (C10-1 ‖ C10-2 ‖ C10-3 ‖ C10-4 병렬. C10-4는 C10-3 컴포넌트를 props 형식으로만 쓴다)
```

| 단위 | 범위 | 파일 | 선행 |
|---|---|---|---|
| C10-0 접점 | 계약 v5(4.1절 전부, 예시), records 상태·전이·`WEB_DECISIONS`·`DecisionRecord`, `graph_types.py`(BuiltGraph·Protocol·예외), 운영 DB 행 모델, `SqlProposalStore`의 `decide`·`decisions`·`last_decisions`·`page`와 `transition` 거부, settings 절·config, 계약 생성물, v4 payload 사본 테스트, 웹 형식 고정(`ProposalPanel`의 상태 문구·배지 표에 두 상태 추가, `web/src/pages/ontology/proposals/graphProps.ts`에 그래프 컴포넌트 props 형식) | `src/registry/contracts.py`, `src/registry/contract_examples.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성), `src/registry/proposals/records.py`, 새 `src/registry/proposals/graph_types.py`, `src/registry/stores/ops_repo.py`, `src/registry/stores/proposal_store.py`, `src/registry/config.py`, `settings.yaml`, `web/src/api/products.ts`(주석), `web/src/pages/review/ProposalPanel.tsx`(표 두 줄과 approved 문구), 새 `web/src/pages/ontology/proposals/graphProps.ts`, 새 `tests/fixtures/contracts_v4/`, `tests/unit/test_contracts.py`, `tests/unit/test_records.py`, `tests/unit/test_proposal_store.py`, `tests/unit/test_ops_schema.py`, `tests/unit/test_config.py` | 없음(CR-009 운영 DB 개정 방식과 순서는 슈퍼바이저) |
| C10-1 그래프 빌더 | `build_graph`(4.3절), `class_layout`, 상태·플래그·상세·검사 연결, 덮어 그리기 모드, `ProposalGraphService`(LRU·세마포어), `judgement.decision_options` | 새 `src/registry/proposals/graph.py`, 새 `src/registry/proposals/graph_service.py`, 새 `src/registry/proposals/judgement.py`, 새 `tests/unit/test_proposal_graph.py`, 새 `tests/unit/test_proposal_layout.py`, 새 `tests/unit/test_proposal_judgement.py`, 새 `tests/unit/test_proposal_graph_service.py` | C10-0 |
| C10-2 API·CLI·운영 | A-33~A-35 라우트·요청 함수·뷰, 오류 코드, 조립(`Backend`·`ApiServices`, 운영·데모), CLI list·show·apply·reject, `SUPERSEDABLE`, reconcile 검사 13, `ops_commands`, 데모 GoldLibrary `extra`와 `data/demo/proposals/`, import 경계 테스트 확장 | 새 `src/registry/api/routes_proposal_review.py`, `src/registry/api/requests.py`, `src/registry/api/views.py`(`last_decision`), `src/registry/api/errors.py`, `src/registry/api/app.py`, `src/registry/api/deps.py`, `src/registry/context.py`, `src/registry/cli.py`, `src/registry/proposals/apply.py`, `src/registry/proposals/synced.py`, `src/registry/proposals/followup.py`(proposal_state), `src/registry/service.py`, `src/registry/ops_commands.py`, `src/registry/llm/gold_llm.py`, 새 `data/demo/proposals/`, 새 `data/demo/README.md`, 새 `tests/unit/test_api_proposal_review.py`, `tests/unit/test_proposal_cli.py`, `tests/unit/test_proposal_apply.py`, `tests/unit/test_mark_synced.py`, `tests/unit/test_reconcile.py`, `tests/unit/test_followup.py`, `tests/unit/test_gold_llm.py`, `tests/unit/test_import_boundaries.py`, 새 `tests/unit/test_demo_proposal_flow.py` | C10-0(빌더는 가짜 `ProposalGraphBuilder`로 시험, 실제 연결은 C10-1 머지 뒤 `context.py` 한 곳) |
| C10-3 웹 그래프 | `graphLayout.ts`(순수), `nextFocus.ts`(순수), `ProposalGraph.tsx`(SVG·키보드), `GraphTable.tsx`, `GraphLegend.tsx`, `NodeDetail.tsx` | 새 `web/src/pages/ontology/proposals/` 아래 파일들, 새 `web/src/test/proposalGraph.test.tsx`, 새 `web/src/test/graphLayout.test.ts` | C10-0 |
| C10-4 웹 목록·판단 | `client.ts`(A-33~A-35), `ProposalsPage.tsx`, `ProposalReviewPage.tsx`, `DecisionPanel.tsx`, `ChangeTable.tsx`(DiffPage에서 떼어 냄), `App.tsx` 경로, `Layout.tsx` 메뉴 한 줄, `ProposalPanel` 링크·마지막 판단 | `web/src/api/client.ts`, 새 `web/src/pages/ontology/proposals/ProposalsPage.tsx`·`ProposalReviewPage.tsx`·`DecisionPanel.tsx`, 새 `web/src/pages/ontology/ChangeTable.tsx`, `web/src/pages/ontology/DiffPage.tsx`, `web/src/App.tsx`, `web/src/components/Layout.tsx`, `web/src/pages/review/ProposalPanel.tsx`, 새 `web/src/test/proposalReview.test.tsx`, `web/src/test/proposal.test.tsx`, `web/src/test/ontology.test.tsx` | C10-0(그래프 자리는 `graphProps.ts` 형식. C10-3 머지 전에는 `GraphTable` 자리표시로 시험) |
| C10-5 문서 | PRD #web-api(A-33~A-35, A-18 비고), #ops-db(새 표), #storage(settings 절), #runtime(CLI·reconcile 13), CR-003 상태 표 각주, DECISIONS(G·J·X 요약, CR-003 E7 보완), README 운영 순서 한 줄, CLAUDE.md 7절 문안은 **사용자 반영 대기**로 DECISIONS에 적는다 | `docs/PRD.md`, `docs/DECISIONS.md`, `README.md` | C10-2·C10-4 |

**파일 겹침 규칙**
- `ProposalPanel.tsx`: C10-0(표 두 줄·approved 문구) → C10-4(링크·마지막 판단). 순서대로 머지
- `Layout.tsx`: C10-4가 메뉴 한 줄. **BUG-005(사이드바 스크롤)와 겹친다.** BUG-005를 먼저 머지하고 C10-4가 그 위에서 고친다
- `context.py`·`deps.py`: C10-2만. C10-1은 `ProposalGraphService` 생성자만 정한다
- `contracts.py`: C10-0만. 다른 3차 단위가 계약을 바꾸면 "5"를 같이 쓰도록 슈퍼바이저가 순서를 정한다(지침)
- `stores/ops_repo.py`: C10-0만. CR-009(PostgreSQL)와 겹친다(4.6절)

---

## 10. 테스트 계획

### 10.1 단위(파이썬, LLM·Docker·네트워크 없음)

| 파일 | 사례 |
|---|---|
| `test_records.py`(추가) | 상태 군이 모든 상태를 서로소로 덮음, `judged`에서 나가는 전이, 종결 상태에서 나가는 전이 없음, `WEB_DECISIONS`의 출발·도착이 전이 표 안 |
| `test_proposal_store.py`(추가) | `decide` 성공 → 상태·`updated_at`·판단 행 1, 기대 상태 불일치 → False이고 행 0·상태 그대로, 출발 상태 밖 → ValueError, `transition(to=accepted)` → ValueError, 둘이 같은 기대 상태로 차례로 `decide` → 둘째 False, `decisions` 최신 먼저·상한, `last_decisions` 한 쿼리(문장 수 세기), `page` 총수·순서·빈 상태 집합 |
| `test_proposal_graph.py` | `tests/fixtures/ontology` + 너트 제안: MechanicalPart(ancestor)·Fastener(ancestor)·Bolt(sibling, existing)·Nut(new, family_root)·HexNut(new, target, leaf). threadSize는 existing + key·blocking·reused, nutHeight는 new. 형제 리프 추가로 바뀐 리프는 changed(`compare` 변경과 같음). 표기 충돌 픽스처 → `collision` 노드와 `collides_with` 간선. lint 경고가 노드에, 현재 원본에 있던 경고는 빠짐. 저장된 check 항목이 target대로 붙고 모르는 target은 머리 findings. edited가 있으면 수정본. invalid(컴파일 실패) → 덮어 그리기, `effective_partial`, changes 빈 목록. 상한(`max_siblings`·`max_nodes`) → more 노드·truncated·걸린 간선 제거. `changes`가 `compare.compare(current, virtual)`과 같음. 두 버전(기준 ≠ 현재) → stale. 결과가 입력 순서와 무관(같은 입력 두 번 → 같은 JSON) |
| `test_proposal_layout.py` | 같은 layer에서 slot 엄격 증가, 부모 slot = 첫·끝 자식 가운데, 리프 slot 연속 정수, 순서 규칙(기존 → 새 → more), 루트 여럿, 무작위 트리 속성 테스트(표준 라이브러리 `random` + 고정 시드) |
| `test_proposal_judgement.py` | (상태 11 × enabled 2 × compiled 2) 표: allowed·blockers가 4.1절 정의와 같음 |
| `test_proposal_graph_service.py` | LRU 적중(빌드 1회), `updated_at` 바뀌면 다시 빌드, 세마포어 가득 → `GraphBusy`(시간은 테스트가 정한 이벤트로, sleep 없음), 카탈로그 예외 전달 |
| `test_api_proposal_review.py` | A-33 기본 상태·필터·쪽·422·검토 번호 일괄. A-34 200/404/409(NOT_READY·SNAPSHOT_UNREADABLE·NOT_SYNCED)/503+Retry-After. A-35: accept·decline 200, 같은 판단 두 번 → 행 1, 기대 상태 불일치 409, 허용 밖 409(blockers), 꺼짐 403, decline 메모 없음 422, 이름 금지 문자 422, 동기 모드에서 CLI reject를 먼저 실행 → 409. 체크포인터·실행기를 쓰면 실패하는 대역으로 '쓰지 않음' 고정. 응답 문자열이 계약 예시 스키마를 통과 |
| `test_proposal_apply.py`(추가) | accepted에서 apply → approved, declined에서 apply → 쓰기 전 거부(파일 그대로), 파일을 쓴 뒤 전이 직전에 상태를 declined로 바꾸는 가짜 저장소 → 원복, 출력에 마지막 웹 판단 |
| `test_proposal_cli.py`(추가) | `list --status accepted`, `show`의 판단 이력(`json.dumps`, C1 이스케이프), reject가 accepted·declined에서 됨 |
| `test_mark_synced.py`(추가) | accepted·declined가 superseded로, `human_approved`가 accepted 출신 superseded에 거짓(J13) |
| `test_reconcile.py`(추가) | 검사 13 ①(판단 행 없는 accepted, to_status 불일치) 보고·개수, ② 대기 목록은 개수 밖 |
| `test_contracts.py`(추가) | `CONTRACT_VERSION == "5"`, `ProposalStatus`·`ProposalDecision`이 records·judgement와 같음(`get_args`), 새 예시 스키마 검사, **v4 payload 사본이 버전만 올려 v5 `ReviewPayload`로 통과하고 `plan_payloads`가 모두 upgrade** |
| `test_import_boundaries.py`(추가) | `registry.api.*`·`api/runner.py`가 `proposals.apply`·`proposals.synced`를 import하지 않음(유지), `proposals/graph.py`·`graph_service.py`·`judgement.py`가 `neo4j`·`sqlalchemy`·`registry.ontology.loader`를 import하지 않음 |
| `test_gold_llm.py`(추가) | `extra` 폴더의 응답을 해시로 찾음, 해시 중복 → ValueError |
| `test_demo_proposal_flow.py` | 데모 백엔드 + TestClient: `data/demo/proposals/nut_spec.md` 업로드 → 처리 → `run_pending` → A-17 → `run_pending` → A-34(HexNut new·target) → A-35 accept → accepted. `data/demo/proposals/`가 `tests/fixtures/proposals/`의 사본과 같음 |
| `test_source_chars.py` | 그대로 통과(새 파일에 보이지 않는 문자 없음) |

### 10.2 통합(`@pytest.mark.neo4j`)

- `test_proposal_flow_neo4j.py`(추가): sync(0.3.0) → 너트 제안(가짜 LLM) → **A-35 accept** → `proposal apply`(accepted에서) → 임시 git 커밋 → sync(0.4.0) → applied → `class_suggestion`. A-34가 sync 전(기준 0.3.0)과 같은 그래프 구조를, sync 뒤에는 HexNut을 existing으로 그림
- `test_proposal_graph_neo4j.py`: Neo4j 카탈로그 두 버전에서 stale 기준 계산

### 10.3 웹(vitest, 계약 예시를 응답으로 쓰는 fetch 대역)

| 파일 | 사례 |
|---|---|
| `graphLayout.test.ts` | 같은 입력 → 같은 좌표, 상자가 겹치지 않음, 차선 순서, `subclass_of` 경로 문자열 |
| `proposalGraph.test.tsx` | 노드 수 = 응답 노드 수, 상태별 표식 글자('새'·'영향'), 키보드: ↑ 부모·↓ 자식·←/→ 형제·`[`/`]` 차선·Esc 목표, roving tabindex(초점 가능한 노드 1개), Enter로 상세 갱신(aria-live), 라벨 `<img src=x onerror=alert(1)>` → `img` 요소 없음·글자 그대로, `foreignObject` 없음, 표 보기 전환 시 같은 노드·간선 수, 768px 미만에서 표 기본, 저장소 접근이 throw해도 렌더 |
| `proposalReview.test.tsx` | 판단 단추는 `decision.allowed`에 있을 때만, blockers 문구, enabled false 문구, 이름 비면 보내지 않음(입력 형식 검사만, 판정은 서버), decline 메모 필수 표시, `expected_status`가 받은 상태 그대로, 200 응답으로 다시 그림, 409 → 알림 + 다시 읽기, 이력 목록, stale 띠, 변경 목록 탭이 CR-007 표와 같은 열 |
| `proposal.test.tsx`(추가) | 검토 화면 '관계 그래프로 보기' 링크 조건, 마지막 판단 한 줄, 새 상태 문구·배지 |
| `ontology.test.tsx`(추가) | 사이드바 '온톨로지 제안' 항목, DiffPage가 떼어 낸 `ChangeTable`로 같은 결과 |
| `contract.test.ts` | 새 예시가 ajv 스키마 통과 |

완료 기준 명령: `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`(기대값 변화 없음), `uv run pytest -q`(Docker), `pnpm --dir web typecheck`·`lint`·`test`·`build`, `uv run registry contracts export && pnpm --dir web gen:types` 뒤 생성물 차이 없음, 데모 백엔드로 5.1절 흐름을 화면에서 확인.

### 10.4 gold

gold 기대값은 바뀌지 않는다. 파이프라인 노드·State·이슈를 건드리지 않는다. `tests/gold`가 그대로 통과해야 한다.

---

## 11. 위험

| 위험 | 대응 |
|---|---|
| '등록 승인(accepted)'과 '반영(approved)'을 사람이 헷갈린다 | 문구를 나눈다(4.5절): accepted '등록 승인됨 · 관리자 반영 대기', approved '관리자가 원본에 반영함 · sync 대기'. 판단 패널에 '반영은 CLI' 고정 문구 |
| 인증 없는 판단이 감사 가치가 약하다 | J8·J9·이력 표. 반영 게이트로 쓰지 않는다(J5). SSO 뒤 F1 |
| 그래프가 복잡해 오히려 판단을 흐린다 | 이웃만(G4), 차선 간 간선은 선택한 노드만, 상한·more, 표 보기 |
| 기준 버전이 바뀐 제안(stale) | 현재 기준으로 다시 계산(G2), 띠, accept는 현재 기준 컴파일 통과일 때만(J7) |
| 요청 스레드의 컴파일 비용 | 지금 규모 수 ms~수십 ms(1절 측정). LRU·세마포어(G12). 커지면 F6 |
| 계약 v5 이전 | 버전 값만 바뀌는 이전(`migrate review-payloads --apply`). 배포 순서는 CR-003 5.2절과 같다 |
| CR-009와 운영 DB 스키마 동시 변경 | 새 표 하나, 추가만. 머지 순서와 개정 방식은 슈퍼바이저(4.6절) |
| BUG-005와 `Layout.tsx` 겹침 | BUG-005 먼저 머지(9절) |
| 데모 전용 파일이 gold로 오인됨 | `data/demo/README.md`, gold·eval이 `data/demo`를 읽지 않음을 테스트(`test_demo_proposal_flow.py`가 gold 목록과 겹치지 않음 확인) |
| `slot`이 .5 단위라 칸 폭이 좁아짐 | 칸 폭 상수가 상자 폭보다 넓다(168 > 148). 형제가 많으면 more로 접는다 |

---

## 12. 후속

| # | 내용 | 시점 |
|---|---|---|
| F1 | SSO 뒤: 판단자 = 인증된 사용자 id, 역할(검토자 / 온톨로지 관리자) 검사, `web_decisions` 기본값 재검토. 그때 apply 게이트(accepted 필수)를 다시 판단 | SSO 결정 뒤 |
| F2 | 검토 화면의 상수 `REVIEWER`(T7)를 이 CR의 이름 칸(브라우저 저장)과 같은 방식으로 | 다음 웹 묶음 |
| F3 | CLI apply·reject도 판단 표에 `channel=cli` 행을 남겨 감사 이력을 한 곳에 | 후속 |
| F4 | 웹 승인 출신 superseded를 `human_approved`에 넣을지(J13) | 요구가 생기면 |
| F5 | 버전 비교 화면(A-32)에도 같은 그래프 컴포넌트로 클래스 트리 변화를 그림 | 후속 |
| F6 | 큰 온톨로지에서 그래프 계산을 실행기 작업으로 옮기고 결과를 운영 DB에 캐시 | 규모가 커지면 |
| F7 | 웹에서 관리자 수정본(`--edited`) 편집 | 2단계(CR-003) |
| F8 | n10s 채택 시 8절 표의 내보내기 | n10s 결정 뒤 |

---

## 13. 슈퍼바이저가 정할 것(이 문서의 기본 결정과 대안)

1. `proposal_review.web_decisions` 기본값: 이 문서는 **true**(J8). 대안 false(운영에서 켬)
2. 판단자 이름 입력을 제안 판단에만 먼저 넣는 것(J9). 대안: 검토 화면도 함께(F2를 이번에)
3. apply가 accepted를 요구하지 않는 것(J5). 대안: settings로 '판단 필수' 스위치
4. `ontology_proposal_decision`을 CR-009 운영 DB 개정과 어떤 순서로 머지할지(4.6절)
5. `Layout.tsx` 머지 순서(BUG-005 → C10-4)
6. 다른 3차 단위가 계약을 바꾸는지(바꾸면 "5"를 함께 쓴다)
7. `data/demo/proposals/`를 새로 두는 것(X7). 대안: 데모에서 그래프를 보이지 않음
