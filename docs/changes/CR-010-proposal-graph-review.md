# CR-010 온톨로지 제안 그래프 보기와 웹 등록 판단

- 상태: **v2.1 승인(슈퍼바이저 opms-56, 2026-11-02)**. v2(교차 검토 25·db 반영)에 v2 재검토(`CR-010-review-25-v2.md` 사소 4, `CR-010-review-db-v2.md` 권고 2·사소 5)를 반영했다. `ProposalStore` 여섯 메서드 확장 승인. 3차 묶음 지침(`D:\opms_wt\batch3-brief.md`)을 따른다
- 구현: C10-0~C10-4를 test/temp에 머지했다(`6d868b0`). 마무리 교차 검토(`CR-010-final-25.md`)의 반영은 B3-FIX-A다. 본문과 달라진 점은 끝의 '구현 중 달라진 점'이고, 본문은 승인본 그대로 둔다. 결정 요약은 `docs/DECISIONS.md`의 CR-010 절이다
- 작성: 2026-11-02, 3차 묶음 설계 세션(슈퍼바이저 opms-56 지시)
- 원문(사용자, 11/02): "웹에서 제안받은 온톨로지를 그래프로 보고 관계를 보고 등록할지 말지 판단할 수 있게 해줘."
- 기준: test/temp(BUG-005·CR-011·demo_seed 머지 뒤, 이 브랜치의 `git merge test/temp`), docs/PRD.md(앵커로 참조), CLAUDE.md, CR-003 설계서·기획, CR-007 설계서, web/docs/DESIGN.md
- 검토: `D:\opms_wt\reviews\CR-010-review-25.md`(이하 25), `D:\opms_wt\reviews\CR-010-review-db.md`(이하 db). 결정 근거 칸에 `25 D1`, `db R3`처럼 적고, 반영 위치는 끝의 '검토 반영(v2)' 표에 모은다
- 결정 번호: 그래프 `G1`~, 판단 `J1`~, 공통 `X1`~(3절)
- 승인이 필요한 변경(CLAUDE.md '멈추고 물어볼 것'. 슈퍼바이저 위임으로 확정):
  - **계약(contracts.py)**: `CONTRACT_VERSION` "4" → "5"(CR-010 단독. CR-009는 계약을 바꾸지 않는다). `ProposalStatus`·`ProposalState`에 값 둘(`accepted`·`declined`), 새 모델, `OntologyProposalView.last_decision`. **저장되는 `ReviewPayload`의 필드는 바꾸지 않는다**(버전 값만, 4.10절)
  - **Protocol**: `ProposalStore`에 메서드 여섯(`decide`·`state`·`decisions`·`last_decisions`·`page`·`decision_audit`), 새 Protocol `ProposalGraphBuilder`. 그 밖의 Protocol 시그니처는 그대로
  - **운영 DB 스키마**: 새 표 `ontology_proposal_decision`(추가만, Alembic 개정 0003 가정. 4.6절). 기존 표·열은 그대로
  - **settings.yaml**: 새 절 `proposal_review`(4.4절)
  - **CR-003 상태 기계**: 상태 둘과 전이 여섯을 더한다(4.5절). CLI `apply`·`reject`·`mark-synced`의 출발 상태가 넓어진다
  - **CLAUDE.md 문장**: 7절의 다섯 문장(사용자 반영)
- **바꾸지 않는 것**: State 필드, Issue 코드, interrupt payload·resume 형식, Neo4j 그래프 모델(새 쿼리 없음), 의존성(웹·파이썬 모두), `ontology/` 내용, gold 기대값, `diff_compiled`·lint·제안 검사의 판정, 노드 코드. **YAML 쓰기·커밋·sync는 지금처럼 관리자 CLI와 사람만 한다**
- **전제(다른 단위)**: BUG-006(TrustedHostMiddleware + 쓰기 경로 비JSON 415, Origin 검사 여부는 그쪽이 정함)이 DNS rebinding·CSRF를 막는다. CR-010의 A-35는 그 위에 얹힌다(J8, 25 R4). CR-009가 Alembic 기준 개정(0001 현 스키마, 0002_job)·`MetaData(naming_convention=…)`·PostgreSQL 읽기 세션 스냅샷(`REPEATABLE READ READ ONLY`)을 먼저 넣는다(4.6절, db R1·R3)

---

## 1. 배경과 현재 코드

CR-003은 제안을 만들고(웹 버튼), 관리자가 CLI로 검사·반영한다. 웹 승인은 '검토자 식별(SSO)이 정해진 뒤 2단계'로 미뤘다. 지금 화면은 제안을 **글 목록**으로만 보이고, 등록할지 판단할 길이 없다. 사용자가 원하는 것은 둘이다.

1. 제안된 클래스·속성·개념·표기를 **지금 온톨로지 안에서의 관계**(상위·계열 루트·형제·물려받는 속성·쓰는 개념 체계·표기 충돌·검사 경고)로 보는 것
2. 그 그림을 보고 **등록할지 말지 웹에서 판단**하는 것

줄 번호는 test/temp `735874e` 기준이다(뒤에 머지된 BUG-005·CR-011은 아래 줄을 바꾸지 않았다. `Layout.tsx:27`은 머지 뒤에도 같다).

| 무엇 | 지금 | 위치 |
|---|---|---|
| 제안 상태 | `queued·running·failed·draft·invalid·approved·applied·rejected·superseded`. 상태 군 넷(in_flight·generated·approved·closed) | `src/registry/proposals/records.py:18`, `:37-42` |
| 전이 표 | `draft → approved`(apply), `draft·invalid → rejected`(CLI reject), `approved → draft`(revert), `→ superseded`(mark-synced). 웹이 일으키는 전이는 `(없음) → queued`·`failed → queued`뿐 | `records.py:53-63` |
| `approved`의 뜻 | **원본(YAML)에 덧붙였고 sync를 기다린다.** apply가 파일을 쓰고 해시를 다시 본 뒤에만 `draft → approved` | `records.py:40`, `src/registry/proposals/apply.py:764-794` |
| apply의 재검사 | 반영 직전에 현재 기준 `check_proposal` 전체(컴파일·lint·추가만·지난 코드 이력)를 다시 돌리고 오류면 거부 | `apply.py:664-669` |
| 처리한 사람 | `decided_by`는 도착 상태가 approved·rejected일 때만 쓸 수 있고 revert만 지운다. `human_approved`는 'superseded이면서 decided_by가 있음'을 승인에서 온 것으로 본다 | `src/registry/stores/proposal_store.py:9-11`, `:40-42`, `:67-80`, `src/registry/proposals/followup.py:80-88` |
| revert가 남기는 것 | approved → draft는 decided_by·decided_at·target_version만 비우고 `edited`·`new_codes`·`check_result`는 남긴다(본문이 수정본인 draft가 생길 수 있다) | `proposal_store.py:42` |
| CLI | `apply`는 draft(또는 재실행 approved)만, `reject`는 draft·invalid만, `mark-synced`는 draft·invalid·approved를 superseded로 | `apply.py:739`, `src/registry/cli.py:772`, `src/registry/proposals/synced.py:29`, `:86-91` |
| 재요청 | 같은 `proposal_key` 행이 failed가 아니면 기존 행을 돌려준다 | `proposal_store.py:127`, `followup.py:56-70` |
| 웹 API | A-17 요청, A-18 한 건 조회. **목록·판단 경로 없음** | `src/registry/api/routes_proposals.py:23-37`, PRD #web-api A-17·A-18 행 |
| 제안 화면 | 검토 화면 안의 `ProposalPanel`. 상태별 고정 문구와 클래스·속성·제약·개념을 **목록으로** 보인다. 문자열은 텍스트 노드로만 그린다(E42). 목록 배지는 `QueueRow`도 쓴다 | `web/src/pages/review/ProposalPanel.tsx:18-28`, `:31-49`, `:72-139`, `web/src/pages/queue/QueueRow.tsx:80` |
| 가상 적용·검사 | `source_of(snapshot)` + `apply_draft`(같은 코드는 **덮어쓴다**) + `compile_source(new_classes=…)`. '추가만' 판정은 `diff_compiled(현재, 가상)`. 진입점 `check_proposal`은 가상 스냅샷을 돌려주지 않는다 | `src/registry/proposals/check.py:122-143`, `:152-172`, `:307-329`, `:344-359`, `:381-396` |
| lint 대상 표기 | `LintFinding.target`은 `diff.Change.target`과 같은 꼴(`Class:HexBolt`, `Property:length`, `Term:<norm>`) | `src/registry/ontology/lint.py:16` |
| 버전 비교 | CR-007 `compare.compare(base, target)`(펼침·절별 개수·표기 절)와 `VersionComparer`(결과 LRU, 동시 비교 세마포어) | `src/registry/ontology/compare.py:84-90`, `:104-134` |
| 온톨로지 라우트 오류 | 카탈로그 예외와 Neo4j 일시 오류(`UNAVAILABLE_ERRORS`)를 404·409·503으로 바꾸는 `_mapped`(B2-FIX-B) | `src/registry/api/routes_ontology.py:6`, `:68-81`, `src/registry/stores/neo4j_client.py:25` |
| 현재 버전 읽기 | `Neo4jOntologySource.current_version()`은 매번 질의한다 | `src/registry/ontology/source.py:85-97` |
| 운영 DB 시각·id | `_now()`는 UTC **초 단위** ISO, `new_ulid()`는 같은 ms 안에서 단조가 아니다. 읽기 세션은 SQLite에서 BEGIN 하나(스냅샷 하나) | `src/registry/stores/ops_repo.py:380-381`, `:873-877`, `src/registry/ids.py:6-7` |
| 스냅샷 모델 | `CompiledClass`(parent·leaf·path·family_root·properties(유효 제약)·declared·key_properties·own_distinguishing·sibling_markers·terms) | `src/registry/ontology/compiled.py:43-58` |
| 검토자 이름 | **웹은 상수 `REVIEWER = '검토자'`**(로그인 없음, T7)를 모든 재개 요청에 넣는다 | `web/src/pages/review/types.ts:3`, `web/src/pages/ReviewPage.tsx:23`, `:189`, `:201` |
| 인증 | 없음. API는 `127.0.0.1`에만 바인딩(S-5) | `docs/DECISIONS.md:251` |
| 웹 승인 보류 근거 | "승인자 식별이 sync와 같은 수준(OS 사용자 + git 작성자)", "웹 승인은 인증·역할이 정해진 뒤 2단계" | CR-003 E7(`CR-003-ontology-agent.md:53`), 기획 `CR-003-ontology-agent-plan.md:245`, `docs/DECISIONS.md:1279` |
| 데모 | 버전 하나라 제안 **생성**까지만 된다(E30). `GoldLibrary`는 `data/specs`+`data/gold`만 알고, gold 응답에는 `ontology_proposal` 키가 없다. 운영 DB는 임시 폴더의 SQLite이고 닫을 때 지운다 | `src/registry/context.py:221-257`, `src/registry/llm/gold_llm.py:82-105` |
| 웹 메뉴 | 사이드바 '온톨로지' 구역에 '스키마 버전' 하나 | `web/src/components/Layout.tsx:27` |
| 계약 버전 | `CONTRACT_VERSION = "4"`, `ReviewPayload`·`Health`의 `Literal["4"]` | `src/registry/contracts.py:20`, `:211`, `:1116` |
| CLAUDE.md | 원칙 3 "사람이 승인하기 전에는 …", 원칙 16 "제안 문장은 사람 승인 전에는 …", '하지 말 것' 자동 반영 금지·화면 판단 금지·새 UI 라이브러리 금지, Neo4j '플러그인 없음' | `CLAUDE.md:27-28`, `:49`, `:68-72`, `:87` |

측정(본 폴더 .venv): 현행 `ontology/`(클래스 5·속성 8·개념 7·표기 57)의 `compile_ontology` 56ms, `source_of` → `compile_source` 다시 컴파일 2ms(해시 같음).

---

## 2. 목표와 비목표

**목표**
1. 제안 한 건을 **그래프**로 본다. 새 요소를 지금 온톨로지의 문맥(상위 경로·계열 루트·형제 리프·물려받는 속성·쓰는 개념 체계·표기 충돌)과 함께 보고, 검사 결과를 해당 노드에 붙여 본다
2. **서버가** 노드·간선·상태(`new`·`changed`·`existing`)·배치 칸을 계산하고, 화면은 그리기만 한다
3. 새 UI 라이브러리 없이 **직접 그린 SVG**로, 키보드로 다룰 수 있고, 같은 내용을 **표**로도 본다
4. 제안이 지금 버전에 적용되면 무엇이 바뀌는지를 **CR-007 비교 결과 형식 그대로** 본다
5. **그래프에서 본 것 = apply가 받을 것**: 그래프의 검사는 apply와 같은 `check_proposal`을 현재 기준으로 돌린 결과다(25 D1)
6. 웹에서 **등록 승인(accept)·반려(decline)** 판단을 남긴다. 판단은 제안 상태와 판단 기록만 바꾸고, **무엇을 보고 판단했는지(내용 지문)**를 남긴다
7. 관리자는 `registry ontology proposal list --status accepted`로 반영 대기열을 보고, 지금처럼 CLI로 반영한다
8. 검토 화면과 제안 판단이 **같은 이름 입력 컴포넌트**를 쓴다(상수 `REVIEWER` 제거)
9. 데모 백엔드에서 표본 제안의 그래프와 판단까지 화면으로 진행된다

**비목표**
- 웹·API·실행기에서 apply·sync·커밋·PR을 부르는 것(CLAUDE.md '하지 말 것')
- 인증·역할(SSO). Host·Content-Type 하드닝은 BUG-006 몫
- 제안 내용의 웹 수정(관리자 `--edited`는 CLI 그대로)
- 온톨로지 전체 그래프 탐색기, 자유 배치·확대(스크롤과 '맞춤'만)
- neosemantics(n10s) 사용(8절은 채택될 때의 관계만)

---

## 3. 결정 표

### 3.1 그래프(서버)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| G1 | **그래프는 서버가 계산한다.** 새 순수 모듈 `proposals/graph.py`의 `build_graph(record, basis, *, settings, history) -> BuiltGraph`가 노드·간선·상태·배치 칸·검사 연결을 만들고, API는 계약 모델로 옮기기만 한다. `BuiltGraph`는 제안 **상태에 기대지 않는다**(판단 상태 J7은 요청마다 붙인다, db D1) | CLAUDE.md '화면에서 판단하지 않는다'. 무엇이 새것인지·물려받은 것인지·충돌인지는 판단이다 | 화면이 A-18 + A-31로 관계를 조립, 그래프 DB 질의 |
| G2 | **기준(basis)은 Neo4j 현재 버전이다.** `ctx.ontology.current_version()` → `catalog.get` → `catalog.snapshot`(CR-007 스냅샷 캐시). 제안의 `base_version`과 다르면 `basis.stale = true` | apply가 적용하는 곳이 현재 버전이다. 파이프라인 캐시를 빌리지 않는다(CR-007 V25) | base 기준, 둘 다 그리기 |
| G3 | **검사와 가상 적용은 apply와 같은 함수다**(25 D1). `check.py`에 공개 함수 `check_with_virtual(draft, *, src, current, history, settings, …) -> (ProposalCheck, CompiledOntology \| None)`를 두고 `check_proposal`은 그 첫 값을 돌려주게 바꾼다(동작 불변, 기존 테스트 그대로). 그래프는 `check_with_virtual(body, src=source_of(current), current=current, history=deps.history.codes_ever(), settings)`를 부른다. `body`는 `edited`가 있으면 수정본, 없으면 `draft` | apply는 `ontology/` 원본(`SourceFiles`)으로, 그래프는 스냅샷에서 되살린 원본으로 같은 함수를 돈다. apply 전제 3(a)가 '원본 해시 = 현재 버전 해시'라 두 원본의 컴파일 결과가 같다(U3b 구현 노트와 같은 근거). 그래서 컴파일·lint·`not_additive`·`retired_code` 판정이 apply와 같다 | 그래프 전용 컴파일+lint(v1. 추가만·이력 검사가 빠져 apply가 거부할 건을 accept 허용), `check._compile` 직접 호출(비공개) |
| G4 | **범위는 이웃만이다.** 새 클래스마다 ① 루트까지 상위 경로 ② 부모의 기존 자식(형제) ③ 새 클래스와 그 새 자식. 속성은 새 클래스(가상 스냅샷의 유효 속성)와 새 속성. 체계는 보이는 개념형 속성의 체계와 새 개념의 체계, 개념은 새 개념과 그 broader 사슬과 체계마다 기존 선택 가능 개념. 표기는 새 클래스의 표기와 그 충돌 상대 | 전체를 그리면 판단할 관계가 묻힌다 | 온톨로지 전체 |
| G5 | **상한은 배치 앞에서 우선순위로 접는다**(25 D2). 등급 A(**절대 자르지 않음**): `new`·`changed`·`already_present`·`target`·조상 경로·`collision` 노드와 그 상대·이들을 잇는 간선. 등급 B(**먼저 접음**): 기존 형제(`max_siblings`), 체계의 기존 개념(`max_concepts_per_scheme`), 물려받은 일반 속성(핵심·블로킹·구분이 아닌 것). 접은 것은 `more` 노드의 `hidden_count`로 흡수한다. 그래도 `max_nodes`·`max_edges`를 넘으면 B를 더 접고, A만으로도 넘으면 A는 그대로 두고 `truncated = true`. 배치(G11)는 접기가 끝난 노드로 한다 | 뒤에서 자르면 term 차선(충돌)이 먼저 사라지고, 클래스 차선이 잘리면 slot 구멍과 고아 노드가 생긴다. 판단에 필요한 것은 A다 | 배치 뒤 뒤에서 자르기(v1) |
| G6 | **노드 id는 `diff.Change.target`·`LintFinding.target`과 같은 꼴**(`Class:HexNut`, `Property:nutHeight`, `Scheme:material`, `Concept:SUS304`, `Term:<norm>`). `more` 노드는 `More:<부모 id>:<종류>` | 검사·lint·비교 변경을 문자열 비교 하나로 노드에 붙인다. RDF IRI로 옮길 때 접두 하나로 바뀐다(8절) | 순번 id |
| G7 | **상태는 셋 + 표식 하나다.** `new` = `draft_codes(body)`에 있고 **현재 스냅샷에 없는** 코드, 또는 이 제안의 표기·제약. 현재에 이미 있는 제안 코드는 `existing` + 플래그 `already_present`(25 D1)이고, 그 코드의 `not_additive`·`retired_code` 항목이 그 노드에 붙는다. `changed` = `compare.compare(현재, 가상)`의 변경이 있는 기존 코드(예: 형제 추가로 `sibling_markers`가 바뀐 리프). `existing` = 문맥 | '새것처럼 보이는데 apply에서 거부될' 노드를 숨기지 않는다. `changed`의 출처가 CR-007 비교라 규칙이 하나다 | `draft_codes`만으로 new(v1) |
| G8 | **검사 연결**(25 D1): ① `check_basis` = G3의 현재 기준 `check_proposal` 결과(컴파일·lint·추가만·이력 포함) ② `check_base` = 저장된 `check_result` 중 ①에 같은 (code, target, message)가 없는 것(생성 때만 아는 `no_evidence`·`limit` 경고 등). `target`이 노드 id와 같으면 그 노드에, 아니면 그래프 머리 `findings`에 둔다. 메시지는 이미 이스케이프된 문자열이다 | apply가 받을 판정을 그대로 보인다. 생성 때만 알 수 있던 사실도 잃지 않는다 | 저장된 결과만(stale일 때 낡음), 별도 lint(v1) |
| G9 | **변경 목록은 CR-007 재사용**: `compare.compare(current, virtual, max_changes=ontology_versions.max_diff_changes)`를 `OntologyChangeView`(A-32와 같은 모델)로 담는다. 그래프 슬롯 **안에서 순수 함수로** 부르고 `VersionComparer`의 세마포어는 거치지 않는다(결과는 그래프 캐시에 함께 담긴다) | 같은 표·같은 해석. 세마포어를 겹치면 최악 대기가 시한의 합이 된다(db R4) | `VersionComparer.compare`(v1, 세마포어 중첩), 제안 전용 diff |
| G10 | **덮어 그리기 모드**(가상 적용 컴파일 실패): 현재 스냅샷 + 제안 본문으로 그린다. 새 클래스의 유효 속성은 부모의 유효 속성 + 제안 제약으로만 보이고 `effective_partial = true`. 변경 목록은 비운다 | 검사를 통과하지 못한 제안도 왜 안 되는지 관계로 볼 수 있어야 한다. 실패한 결과를 지어내지 않는다(원칙 4) | 그래프 없이 오류만 |
| G11 | **배치 칸은 서버가, 픽셀은 화면이 정한다.** 노드마다 `lane`(class·property·concept·term), 클래스 차선은 `layer`(경로 깊이)와 `slot`(정수 또는 .5), 옆 차선은 `order`. 칸 매기기는 4.3절 알고리즘 하나. 정렬 기준은 **모두 코드순**(새 자식도 코드순, 25 S6)이라 입력 순서와 무관하다 | 같은 제안은 늘 같은 그림이다. 글꼴·폭에 기대는 픽셀 계산은 화면에 | 서버 픽셀 좌표, 화면 Sugiyama, d3·elkjs·dagre(새 라이브러리 금지) |
| G12 | **노드 상세는 응답 안에 있다.** 새 클래스·목표 클래스에는 `effective`(유효 속성 표: 필수·범위·선언한 클래스·핵심·블로킹·구분·상태)를, 속성 노드는 자료형·기준 단위·체계를, 새 요소는 근거 인용을 싣는다 | 노드를 고를 때마다 API를 부르지 않는다 | 노드별 상세 API |
| G13 | **내용 지문 `content_digest`**(슈퍼바이저 결정 2, 25 R2·R3, db D1·R5) = `"v1:" + sha256(canonical_json({"body": edited or draft, "check_result": check_result, "new_codes": new_codes, "target_class": target_of(record)})).hexdigest()`(정렬 키, 공백 없는 구분자, `ensure_ascii=False`, UTF-8). 접두 `v1:`은 지문 규칙의 판 표지다. 입력·정규화 규칙을 바꾸면 `v2:`로 올리고, reconcile 14 ③은 판이 다른 지문을 '판이 달라 비교하지 않음'으로 따로 센다(db v2 사소 2). 순수 함수 `proposals/digest.py`의 `content_digest(record)` 하나. 그래프 캐시 키, 판단 행, A-35 동시성 키, apply 경고, reconcile 14가 모두 이 값을 쓴다 | 초 단위 `updated_at`은 같은 초의 두 변경을 구별하지 못하고(db D1), decide는 본문을 바꾸지 않는데 `updated_at`을 바꾼다(25 R3). revert는 본문이 수정본인 draft를 남긴다(db R5) | `updated_at`(v1), 본문만(검사 결과 변화를 놓침) |
| G14 | **`ProposalGraphService`**(새 `proposals/graph_service.py`): 키 `(content_digest, basis.hash)`의 LRU(`graph_cache_size`)와 동시 계산 슬롯(`max_concurrent_graphs`). 순서는 기준 읽기(스냅샷 적재 대기는 카탈로그의 `snapshot_wait_seconds`) → 캐시 확인 → 슬롯 획득(`graph_wait_seconds`, 넘으면 `GraphBusy`) → **캐시 다시 확인**(db R4 a) → 계산 → 해제 → 저장. 슬롯 안에서 다른 세마포어를 잡지 않는다. `codes_ever()`는 `basis.hash` 키로 하나만 캐시한다(새 버전이 나오면 현재 해시도 바뀐다). 마지막으로 계산하거나 캐시에서 돌려준 기준 버전을 `last_basis_version()`으로 메모리에 둔다(decline 기록용, Neo4j 호출 없음). 503 `Retry-After`는 그 예외의 대기 값(그래프면 `graph_wait_seconds`, 스냅샷이면 `snapshot_wait_seconds`, db R4 c) | 같은 제안의 동시 첫 요청이 두 번 계산하지 않는다. 최악 대기는 스냅샷 대기 + 그래프 대기 둘뿐이다(db R4 b). `ALL_VERSION_SNAPSHOTS` 비용을 요청마다 내지 않는다 | 캐시 없음, 비교 세마포어 중첩(v1) |
| G15 | 그래프를 만드는 쪽은 **Neo4j 드라이버·YAML·체크포인터를 직접 쓰지 않는다.** 스냅샷은 카탈로그, 이력은 `OntologyHistory`, 제안은 운영 DB. `proposals/graph.py`·`graph_service.py`·`digest.py`·`judgement.py`는 `neo4j`·`sqlalchemy`·`registry.ontology.loader`를 import하지 않는다(정적 테스트) | 원칙 2·9, '체크포인터를 읽지 않는다' | |

### 3.2 판단(상태 기계·저장)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| J1 | **새 상태 둘: `accepted`(웹 등록 승인, 관리자 반영 대기), `declined`(웹 반려).** 둘 다 종결 상태가 아니다. 새 상태 군 `judged` | 기존 `approved`는 '원본에 덧붙임'이라 뜻이 다르다(apply·revert·reconcile·`class_suggestion`이 그 뜻에 기댄다). 인증 없는 판단은 되돌릴 수 있어야 한다 | `approved` 재사용, 웹 반려를 `rejected`(종결)로 |
| J2 | **전이**: 웹(A-35) `draft → accepted·declined`, `accepted → declined`, `declined → accepted`. CLI `apply`는 `draft·accepted → approved`(declined는 거부), CLI `reject`는 `draft·invalid·accepted·declined → rejected`, `mark-synced`는 `accepted·declined`도 superseded로. revert는 지금처럼 `approved → draft` | 웹 판단은 1차 판단이고 최종(파일 쓰기·종결)은 관리자 CLI다 | 웹이 종결까지, 웹 '판단 취소' |
| J3 | **`accepted`·`declined`로 가는 전이는 `ProposalStore.decide` 하나만 한다.** `transition()`은 이 둘을 도착 상태로 받지 않는다(ValueError). `decide`는 한 쓰기 트랜잭션에서 조건부 UPDATE(`WHERE proposal_id = :id AND status = :expected`)가 `rowcount == 1`일 때만, 같은 트랜잭션에서 순번을 정해(J4) 판단 행을 INSERT한다 | 상태가 바뀌면 늘 판단 기록이 있다. SQLite는 BEGIN IMMEDIATE, PostgreSQL은 UPDATE의 행 잠금으로 직렬이다(db '확인됨') | 두 번의 쓰기, 상태만 |
| J4 | **판단 기록은 새 표 `ontology_proposal_decision`(덧붙이기만)이고 순서는 제안별 순번 `seq`다**(db D3). `seq`는 UPDATE가 행을 잠근 **뒤** 같은 트랜잭션에서 `coalesce(max(seq), 0) + 1`로 정하고 `UNIQUE(proposal_id, seq)`. '마지막 판단' = `max(seq)`. `decision_id`(ULID)도 UPDATE 성공 뒤 만든다. 판단 행에 `content_digest`(G13)와 `basis_version`을 둔다. `decided_by`·`decided_at`·`decision_reason`(제안 행)은 **CLI 전용 뜻 그대로** | 초 단위 `decided_at`·비단조 ULID로는 같은 초의 두 판단 순서가 정해지지 않고, 여러 앱 서버의 시계도 믿을 수 없다(db D3). 웹이 decided_by를 쓰면 `human_approved` 불변식이 깨진다 | `decided_at` 정렬(v1), 제안 행에 web_* 열, decided_by 공유 |
| J5 | **반영 게이트는 바꾸지 않는다.** apply는 draft도 계속 받는다. apply 출력에 '웹 판단(이름은 본인 확인 안 됨): 없음 / 누가·언제·무엇'을 보인다. **accepted인데 마지막 판단의 `content_digest`가 지금 본문 지문과 다르거나 `--edited`로 반영하면 경고를 출력하고 계속한다**(슈퍼바이저 결정 2, 25 R2). declined만 거부한다 | SSO 전의 웹 판단은 '누가'를 보증하지 못한다. 승인 주체는 여전히 OS 사용자 + git 작성자(CR-003 E7 근거 유지). 관리자가 '웹 판단은 다른 본문에 대한 것'을 알고 반영한다 | apply가 accepted만, 지문이 다르면 거부(draft도 받으므로 일관성 없음) |
| J6 | **판단 요청**: `ProposalDecisionIn {reviewer: Reviewer, decision: "accept"\|"decline", expected_status: "draft"\|"accepted"\|"declined", expected_digest: str, comment: Comment}`. decline은 공백 아닌 `comment` 필수(422). `expected_digest`는 A-34가 준 `content_digest` 그대로 | 상태와 본문 둘 다 동시성 키다. 보지 않은 수정본을 승인하는 일을 막는다(db R5) | 상태만(v1), If-Match 헤더 |
| J7 | **판단 가능 여부는 서버 값이다**: `decision.enabled`, `decision.allowed`, `decision.blockers`(닫힌 코드). 순수 함수 `proposals/judgement.py`의 `decision_options(status, check_ok, enabled)`. accept는 상태가 draft·declined이고 **현재 기준 `check_proposal`에 오류가 없을 때만**(blocker `basis_check_failed`, 25 D1), decline은 draft·accepted일 때(기준과 무관, 25 R1). invalid는 blocker `invalid_proposal`(화면 문구 '관리자가 CLI로 reject', 25 S4), 그 밖의 상태는 `status_not_decidable` | apply가 거부할 건을 accepted 대기열에 쌓지 않는다. 반대 판단은 기준 버전과 무관하다 | 컴파일만으로 판정(v1), 화면이 버튼 판단 |
| J8 | **SSO 전 보호 장치**: settings `proposal_review.web_decisions`(기본 **true**, 슈퍼바이저 결정 5). false면 `enabled = false`, `allowed = []`, `blockers = [web_decisions_disabled]`, A-35는 403 `WEB_DECISION_DISABLED`. 그래프 보기는 끄지 않는다. **전제: BUG-006의 Host 검사(TrustedHostMiddleware)와 쓰기 경로 비JSON 415**(25 R4) | 사용자가 요청한 기능이다. API는 `127.0.0.1`에만 열리고, 같은 신뢰 수준에서 이미 검토 승인(Neo4j 등록)을 이름만으로 받는다. 웹 판단은 그보다 약한 효과이고 되돌릴 수 있으며 반영은 CLI다. DNS rebinding·CSRF는 이 CR만의 위험이 아니라 API 전체의 것이라 BUG-006이 함께 막는다. **기본 true는 BUG-006의 검사(Host 허용 목록, 쓰기 경로 Origin·본문 형식)가 있어야 성립한다.** 그 검사를 빼거나 서버를 로컬 밖에 열면 `web_decisions`를 false로 둔다(BUG-006 보고, test/temp `60f9865`에 머지됨) | 기본 false, 플래그 없음, 인증 추가(CLAUDE.md 금지) |
| J9 | **이름 입력은 공용 컴포넌트다**(슈퍼바이저 결정 4, 25 R5). 새 `web/src/components/ReviewerNameField.tsx` + `web/src/lib/reviewerName.ts`(브라우저 저장소 `kplm.reviewer`, 읽기·쓰기 모두 try/catch, 비면 null). 판단 패널과 **검토 화면의 모든 재개 요청**(A-05·A-06·A-07·A-12·A-13·A-17·A-19)이 이 값을 쓰고, `web/src/pages/review/types.ts:3`의 상수 `REVIEWER`를 지운다. 이름이 비면 요청 단추를 막고 이름 칸에 초점을 준다(입력 형식 검사일 뿐, 판정은 서버의 `Reviewer` 검증). CLI `apply`·`show`·`list`는 웹 판단 이름을 '(본인 확인 안 됨)'과 함께 보인다 | 판단 기록의 가치가 '누가'에 있다. 메모(10/26) '1차는 이름 입력 + 브라우저 저장' 결정의 구현이다 | 상수 유지(기록 가치 없음), 제안 판단에만(v1) |
| J10 | **멱등과 경합**(A-35, 4.7절): 같은 판단을 다시 보내면(지금 상태 = 이 판단의 도착 상태이고, 마지막 판단 행의 판단·이름·메모·지문이 같음) 쓰지 않고 200(`replayed = true`). 그 밖에 상태 ≠ `expected_status`이거나 지금 지문 ≠ `expected_digest`면 409 `PROPOSAL_STATE_CHANGED`(`details: {status, content_digest}`). 조건부 UPDATE에 지면 다시 읽어 같은 판정을 한 번 더 한다. 상태·마지막 판단은 `store.state()` 한 읽기 세션에서 읽는다(db 사소 3) | 버튼 두 번 누름은 1건만 남는다(A-06과 같은 요구) | 클라이언트 요청 id, 마지막 쓰기 승리 |
| J11 | **CLI와의 경합**: apply의 마지막 전이는 `from_={draft, accepted}`다. apply가 파일을 쓴 뒤 웹이 accepted → declined로 바꾸면 전이가 실패하고, 기존 E38대로 조각을 걷어 내고 실패한다. apply 도중 accepted → declined → accepted(ABA)가 일어나면 apply는 성공하고, 판단 행 셋이 그 과정을 그대로 남기므로 감사상 문제가 없다(25 S5). 웹 판단이 CLI reject에 지면 409. reset·시작 정리는 in_flight만 건드린다. mark-synced가 웹 판단과 겹쳐 건너뛴 행은 보고에 '건너뜀'으로 남기고 다음 실행에서 처리한다(db 사소 4) | 기존 조건부 전이·원복 경로를 그대로 쓴다 | 새 잠금 |
| J12 | **반영 뒤**: 관리자는 `proposal list --status accepted`로 대기열을 보고 지금 절차(apply → 커밋 → gold·eval → PR·머지 → sync → mark-synced)를 따른다. 반영되면 approved → applied, 검토 건에는 지금처럼 `class_suggestion`(E23 그대로) | 사람 몫은 바뀌지 않는다 | 웹 승인 즉시 자동 PR |
| J13 | `accepted → superseded`는 `human_approved`에 넣지 않는다(지금 draft → superseded와 같은 취급). 판단 기록은 남는다 | E23의 '사람이 승인'은 CLI 승인이다 | 웹 승인도 human_approved |
| J14 | **declined 뒤 재요청**(25 R6): 같은 라운드·같은 기준 버전에서는 같은 `proposal_key`라 A-17이 declined 행을 돌려준다(지금 규칙 유지). 검토 화면 `ProposalPanel`의 declined 문구에 고정 안내 "다른 제안을 받으려면 클래스를 지정해 라운드를 넘기거나, 규칙 버전이 바뀐 뒤 다시 요청하거나, 관리자에게 reject를 요청하세요"를 둔다. 웹에서 accept로 판단을 바꿀 수도 있다 | 같은 문서·같은 규칙·같은 프롬프트면 같은 제안이 나온다. 재요청 사유 코드를 늘리지 않는다 | `can_request_proposal`에 새 거부 사유 |
| J15 | **판단 이력의 '지금 유효' 여부는 서버가 정한다**(25 S3): `ProposalDecisionView.current = (to_status == 지금 상태 and content_digest == 지금 지문)`. 화면은 거짓이면 '이전 판단'으로 표기한다 | revert 뒤 draft인데 마지막 판단이 accepted로 남는다. 화면 비교는 판단이다 | 화면이 to_status 비교 |

### 3.3 공통(계약·화면·운영)

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| X1 | **새 API 셋**: A-33 목록, A-34 그래프(+판단 상태·지문), A-35 판단(4.2절). A-18 응답에는 `last_decision`만 더한다 | A-18은 검토 화면이 폴링한다. 그래프를 매 폴링에 계산하지 않는다 | A-18에 그래프 포함 |
| X2 | **A-35의 응답은 `ProposalDecisionResult {proposal, decision, replayed, content_digest}`**이고 그래프는 싣지 않는다. 화면은 200을 받으면 A-34를 다시 읽는다(지문이 같아 캐시 적중). A-34가 503이면 "판단은 저장됐습니다. 그래프를 다시 불러오세요"(25 R1, db D1) | 커밋한 판단이 뒤따른 그래프 계산 실패로 오류처럼 보이지 않는다 | 응답에 그래프(v1) |
| X3 | **오류 매핑 공통화**(db D2): `routes_ontology._mapped`를 `api/ontology_errors.py`의 `ontology_errors(svc)`로 옮겨 CR-007 라우트와 새 라우트가 함께 쓴다. `UNAVAILABLE_ERRORS` → 503 `ONTOLOGY_BUSY` + Retry-After, `SnapshotBusy`·`ComparisonBusy`·`GraphBusy` → 503, `SnapshotUnreadable` → 409, `VersionNotFound` → 404, `OntologyVersionNotFound`(현재 버전 없음) → 409 `ONTOLOGY_NOT_SYNCED`. 매핑은 이 함수 한 곳이다 | Neo4j 재시작 중 A-34·A-35가 500이 되지 않는다(B2-FIX-B 규칙) | 라우트마다 except |
| X4 | **화면**: 새 경로 `/ontology/proposals`(목록), `/ontology/proposals/:proposalId`(그래프 + 판단). 사이드바 '온톨로지' 구역에 '온톨로지 제안'(`account_tree`, 배지 없음). 검토 화면 `ProposalPanel`에 '관계 그래프로 보기' 링크와 마지막 판단 한 줄 | 판단은 제안 단위다. 배지는 폴링을 늘린다 | 검토 화면 안에 그래프, 배지 |
| X5 | **새 UI 라이브러리 없음**: SVG는 React 요소로 직접 그린다. 색은 tailwind 토큰(DESIGN.md)만 | CLAUDE.md '하지 말 것' | d3·cytoscape·react-flow·elkjs·dagre |
| X6 | **신뢰할 수 없는 문자열**은 SVG `<text>`·`<title>`과 HTML 텍스트 노드로만 그린다. `dangerouslySetInnerHTML`·`innerHTML`·`foreignObject`를 쓰지 않는다(정적 검사 + vitest) | E42와 같은 원칙 | 라벨에 HTML 서식 |
| X7 | **CONTRACT_VERSION "5"**(CR-010 단독). 저장 payload는 버전 값만 바뀐다(E24 방식). 배포 순서는 4.10절 | 응답 Literal 값이 늘고 새 모델이 생긴다 | 버전 유지 |
| X8 | **데모**: `GoldLibrary`가 데모 전용 짝 `data/demo/proposals/`(사양서 + `.llm.json`, `tests/fixtures/proposals/nut_spec.*`의 사본)도 읽는다. 데모에서 너트 사양서를 올리면 저신뢰 → 제안 요청 → 그래프 → 웹 판단(accepted)까지 간다. apply 이후는 안 된다(E30). **데모 판단은 서버를 끄면 사라진다**는 문구를 판단 패널(서버 값 `decision.demo`)과 `data/demo/README.md`에 둔다(db R7) | 데모가 Neo4j·LLM 없이 그래프를 보여야 한다. `data/gold`·`data/specs`는 gold 입력이라 건드리지 않는다. 너트 사양서 해시는 `data/specs`와 겹치지 않는다(db R7 확인) | 시작 때 제안 행 주입, `data/gold`에 추가 |
| X9 | **reconcile 검사 14**(보고만. 검사 13은 CR-009 몫): `SqlProposalStore.decision_audit()` 집합 질의 하나(accepted·declined 제안 LEFT JOIN 마지막 판단 `max(seq)`, db R6). ① 판단 행이 없거나 마지막 `to_status` ≠ 지금 상태 ② 판단 행의 `decision`·`channel`·`from_status`·`to_status`가 닫힌 값 밖(CHECK 대신, db R3)이거나 **짝이 틀림**(`accept`면 `to_status = accepted`, `decline`이면 `declined`, `(from_status, to_status)`가 `WEB_DECISIONS` 안, db v2 사소 3) ③ **판단 뒤 본문이 바뀐 accepted**(마지막 판단 지문 ≠ 지금 지문, 슈퍼바이저 결정 2) ④ accepted 대기 목록(정보, 개수 + 앞 `max_waiting_reported`건). ①②③은 어긋남 수에 넣고 ④는 넣지 않는다. `from_status`가 직전 판단의 `to_status`와 이어지는지는 보지 않는다(apply·revert가 사이에 낀다) | 감사 불변식을 운영에서 확인하고 대기열을 놓치지 않는다. 제안마다 조회하는 N+1을 없앤다 | 검사 없음, --apply 수정 |
| X10 | 목록 A-33은 **`ProposalStore.page`**가 한 읽기 세션에서 `(요약 행, 총수, 마지막 판단)`을 돌려준다(db R1). 요약 행은 `llm_output`을 읽지 않는다(`load_only`, db R2). 정렬은 `requested_at DESC, proposal_id DESC`로 `_latest_first`와 같다(db 사소 2). 검토 번호는 `OpsRepo.documents_by_ids` 한 번 | `list()`는 큰 JSON 열을 전부 읽는다. 총수·행·판단이 같은 시점이어야 한다(PostgreSQL 스냅샷 격리는 CR-009 몫) | `list()` 후 자르기, 따로 읽기 |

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
    "invalid_proposal",         # 상태 invalid: 관리자가 CLI reject(25 S4)
    "status_not_decidable",     # 그 밖에 이 판단의 출발 상태가 아님
    "basis_check_failed",       # 현재 기준 check_proposal 오류(accept만 막는다, 25 D1)
]
DecidableStatus = Literal["draft", "accepted", "declined"]
ContentDigest = Annotated[str, Field(pattern=r"^v1:[0-9a-f]{64}$")]   # 판 표지 + sha256(db v2 사소 2). 어기면 422


class ProposalDecisionView(ContractModel):
    """판단 기록 한 줄(운영 DB ontology_proposal_decision). 문자열은 텍스트로만 그린다."""
    decision_id: str                 # ULID
    seq: int                         # 제안별 순번(1부터). 순서의 정본(J4)
    decision: ProposalDecision
    from_status: ProposalStatus
    to_status: ProposalStatus
    reviewer: str                    # 본인 확인 안 됨(J9)
    comment: str
    content_digest: str              # 판단 때 본 내용 지문(G13)
    basis_version: str | None        # 판단 때의 현재 버전(decline에서 읽지 못하면 null)
    decided_at: str                  # UTC 초 단위 ISO(표시용. 순서는 seq)
    current: bool                    # to_status == 지금 상태이고 지문이 같다(J15)


class ProposalDecisionIn(ContractModel):
    """A-35 요청. decline이면 comment가 공백이 아니어야 한다(model_validator, 422)."""
    reviewer: Reviewer
    decision: ProposalDecision
    expected_status: DecidableStatus
    expected_digest: ContentDigest
    comment: Comment = ""


class ProposalDecisionState(ContractModel):
    enabled: bool                               # settings.proposal_review.web_decisions
    demo: bool                                  # 데모 백엔드(판단이 서버 종료와 함께 사라진다, X8)
    allowed: list[ProposalDecision]             # 순서 accept, decline
    blockers: list[ProposalDecisionBlocker]     # allowed에서 빠진 이유(Literal 순서)
    history: list[ProposalDecisionView]         # seq 내림차순, max_decisions_shown까지


class ProposalDecisionResult(ContractModel):
    """A-35 응답(X2). 그래프는 A-34로 다시 읽는다."""
    proposal: OntologyProposalView
    decision: ProposalDecisionView               # 새로 쓴 행, replayed면 같은 내용의 기존 행
    replayed: bool
    content_digest: str


# ---------------------------------------------------------------- CR-010 그래프
GraphNodeKind = Literal["class", "property", "scheme", "concept", "term", "more"]
GraphStatus = Literal["new", "changed", "existing"]
GraphLane = Literal["class", "property", "concept", "term"]
GraphEdgeKind = Literal[
    "subclass_of",       # 자식 → 부모
    "declares",          # 클래스 → 속성(그 클래스 원본에 제약이 있다)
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
    "sibling_marker", "required", "reused", "already_present", "selectable", "none_concept", "collision",
]
GraphFindingSource = Literal["check_basis", "check_base"]   # G8
GraphFindingSeverity = Literal["error", "warning"]


class GraphFinding(ContractModel):
    source: GraphFindingSource
    severity: GraphFindingSeverity
    code: str                        # 제안 검사 코드("not_additive", "compile", "lint:W4" …)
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
    status: GraphStatus


class GraphNodeView(ContractModel):
    id: str                          # "Class:HexNut" 꼴(G6)
    kind: GraphNodeKind
    code: str
    label: str                       # 라벨 ko → en → 코드. 새 요소는 LLM 문자열(텍스트로만)
    status: GraphStatus
    lane: GraphLane
    layer: int | None                # class 차선만
    slot: float | None               # class 차선만(정수 또는 .5)
    order: int                       # 차선 안 순서(class 차선은 깊이 우선 전위 순서)
    flags: list[GraphNodeFlag]       # Literal 순서
    definition: str | None
    datatype: Literal["string", "decimal", "concept"] | None
    canonical_unit: str | None
    scheme: str | None
    quote: ProposalQuote | None      # 새 요소의 근거 인용
    hidden_count: int | None         # kind == "more"
    effective: list[GraphEffectiveProperty] | None   # 새 클래스·목표 클래스만(G12)
    effective_partial: bool          # 덮어 그리기 모드(G10)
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
    check_ok: bool                   # 현재 기준 check_proposal 오류 0(J7)
    required_bump: OntologyBump | None


class ProposalGraphView(ContractModel):
    """A-34. 화면은 이 값만 그린다(노드·간선·상태·배치 칸·판단 가능 여부)."""
    proposal: OntologyProposalView
    review_no: str | None
    content_digest: str              # A-35 expected_digest로 그대로 돌려준다(G13)
    basis: ProposalGraphBasis
    nodes: list[GraphNodeView]       # 차선 순서(class, property, concept, term), 차선 안 order
    edges: list[GraphEdgeView]       # id순
    truncated: bool                  # 등급 A만으로도 상한을 넘었다(G5)
    findings: list[GraphFinding]     # 노드에 붙지 않은 검사 결과
    changes: list[OntologyChangeView]        # CR-007 모델 그대로(G9)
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

- `REQUEST_MODELS`에 `ProposalDecisionIn`, `RESPONSE_MODELS`에 `ProposalGraphView`·`ProposalDecisionResult`·`OntologyProposalPage`
- `contract_examples.py`: 너트 제안 그래프(draft, 판단 가능), 판단 이력이 있는 accepted(이전 판단 `current=false` 한 줄 포함), 덮어 그리기 모드(invalid), `already_present` 노드가 있는 stale 예시, 판단 결과, 목록. 웹 테스트 대역이 이 예시를 응답으로 쓴다
- `web/src/api/products.ts` 머리 주석의 "contract_version 5로 올린다"를 "6"으로 고친다

### 4.2 웹 API(PRD #web-api 표에 더할 행)

| 번호 | 요청 | 하는 일 | 쓰는 것 | 응답 |
|---|---|---|---|---|
| A-33 | `GET /ontology-proposals?status=&page=&size=` | 제안 목록. `status`는 반복 가능, 생략하면 `draft·invalid·accepted·declined`. 정렬 `requested_at DESC, proposal_id DESC` | `ProposalStore.page`(한 읽기 세션), `OpsRepo.documents_by_ids` | 200 `OntologyProposalPage`, 422 `INVALID_REQUEST`(모르는 상태, `page`가 1~`PAGE_MAX` 밖, `size`가 1~`proposal_review.max_page_size` 밖) |
| A-34 | `GET /ontology-proposals/{proposal_id}/graph` | 그래프·변경 목록·판단 상태·지문(4.3절) | `ProposalStore`, `OntologySource.current_version`, `OntologyCatalog`, `OntologyHistory`, `ProposalGraphService` | 200 `ProposalGraphView`, 404 `PROPOSAL_NOT_FOUND`, 409 `PROPOSAL_NOT_READY`(queued·running·failed: 본문 없음), 409 `SNAPSHOT_UNREADABLE`, 409 `ONTOLOGY_NOT_SYNCED`, 503 `ONTOLOGY_BUSY`(그래프·스냅샷 대기 시한, **Neo4j 일시 오류**, Retry-After) |
| A-35 | `POST /ontology-proposals/{proposal_id}/decision` (`ProposalDecisionIn`) | 웹 등록 판단. 제안 상태와 판단 기록만 쓴다(4.7절) | `ProposalStore.state`·`decide`, `ProposalGraphService`(accept만) | 200 `ProposalDecisionResult`(새 판단 또는 같은 판단 반복), 403 `WEB_DECISION_DISABLED`, 404 `PROPOSAL_NOT_FOUND`, 409 `PROPOSAL_STATE_CHANGED`(`details: {status, content_digest}`), 409 `DECISION_NOT_ALLOWED`(`details.blockers`), 415(BUG-006, 비JSON), 422 `INVALID_REQUEST`, accept만: A-34와 같은 409·503 |

- 라우트는 새 파일 `api/routes_proposal_review.py`이고, 규칙은 `api/requests.py`(새 함수 셋)·`proposals/judgement.py`·`proposals/graph_service.py`·`proposals/digest.py`에 둔다. 예외 → 응답은 X3의 `ontology_errors` 하나
- 체크포인터·실행기를 쓰지 않는다. A-35의 쓰기는 한 트랜잭션의 UPDATE 하나 + `max(seq)` 읽기 + INSERT 하나뿐이다
- 본문 상한은 `settings.api.body_limit`의 JSON 기본값. Host·Content-Type 검사는 BUG-006 미들웨어가 모든 경로에 건다
- 새 오류 코드: `PROPOSAL_NOT_READY`·`PROPOSAL_STATE_CHANGED`·`DECISION_NOT_ALLOWED`·`ONTOLOGY_NOT_SYNCED`(409), `WEB_DECISION_DISABLED`(403). `ERROR_RESPONSES`에 403

### 4.3 그래프 빌더(`proposals/graph.py`, C10-1)

입력: `record`, `basis`(현재 버전 메타·스냅샷), `history`(`CodeHistory`), `settings`. 출력: `BuiltGraph`. 순서:

1. `body = record.edited or record.draft`. 없으면 `ProposalNotReady`
2. `(check, virtual) = check_with_virtual(ProposalDraft(**body), src=source_of(current), current=current, history=history, settings=settings)`. `virtual is None`이면 덮어 그리기 모드(G10)
3. 코드 집합: `N = draft_codes(body)`, `P = N ∩ codes_of(current)`(already_present), `C = {(section, code) | compare(current, virtual).changes}`
4. 후보 노드 모으기(G4) → 상태·플래그(G7) → 등급 A·B 매기기 → **접기**(G5, 아래) → 상세(G12) → 검사 붙이기(G8)
5. 배치 칸(아래) → 정렬(차선, order / 간선 id)

**접기**(배치 전, 결정적):

```
B 후보를 묶음별로 정한다: 부모별 기존 형제, 체계별 기존 개념, 물려받은 일반 속성(목표 클래스 기준)
묶음마다 설정 상한(max_siblings, max_concepts_per_scheme)까지만 남기고(코드순 앞) 나머지를 more 노드 하나로
while 노드 수 > max_nodes 또는 간선 수 > max_edges:
    남은 B가 가장 많은 묶음(동률은 묶음 id순)에서 코드순 뒤 하나를 more로 옮긴다
    남은 B가 없으면 truncated = true로 두고 멈춘다(A는 자르지 않는다)
접힌 노드에 걸린 간선은 more 노드로 옮기지 않고 뺀다(more는 개수만 보인다)
등급 B는 위 세 묶음뿐이고, 그 밖의 노드는 모두 등급 A다(목표 클래스의 핵심·블로킹·구분 속성, 체계 노드,
새 개념의 broader 사슬, more 노드 포함, 25 v2 S3)
```

**클래스 차선 칸 매기기**(`class_layout(roots, children) -> {id: (layer, slot, order)}`):

```
자식 순서: 기존 자식(코드순) → 새 자식(코드순) → more 노드
next = 0
visit(n, depth):
    order[n] = 방문 순서(깊이 우선, 전위)
    layer[n] = depth
    if 보이는 자식이 없다: slot[n] = next; next += 1
    else: 자식을 차례로 visit(c, depth+1); slot[n] = (slot[첫 자식] + slot[끝 자식]) / 2
루트(경로의 맨 위 클래스)들을 코드순으로 visit(r, 0)
```

- 조상 경로는 등급 A라 접기 뒤에도 트리가 끊기지 않는다. 같은 layer 안에서 slot은 엄격히 늘어난다(속성 테스트). 부모 slot은 자식 범위의 가운데라 트리 간선이 교차하지 않는다
- 옆 차선 `order`:
  - property: ① 목표 클래스(없으면 코드순 첫 새 리프)의 계열 핵심 속성(핵심 속성 순서) ② 나머지 유효 속성(선언한 클래스의 깊이, 코드) ③ 다른 새 클래스의 유효 속성 중 앞에 없던 것(같은 기준) ④ 새 속성 중 앞에 없던 것(코드순) ⑤ more
  - concept: 체계(코드순)마다 체계 노드 → 그 체계의 개념(broader 사슬 위에서 아래로, 같은 깊이는 new → changed → existing, 그 안에서 코드순) → more
  - term: 새 클래스(코드순)마다 그 클래스의 새 표기(정규화 표기순). 충돌 상대가 보이지 않는 대상이면 해당 차선의 등급 A 구역 끝에 `existing` + `collision`으로 더한다

**상태·플래그 규칙(요약)**

| 대상 | new | changed | existing | 플래그 |
|---|---|---|---|---|
| 클래스 | `Class:X ∈ N \ P` | `("class", X) ∈ C` | 그 밖(`P`면 `already_present`) | `target`, `family_root`, `leaf`, `ancestor`, `sibling` |
| 속성 | `Property:p ∈ N \ P` | `("property", p) ∈ C` | 그 밖 | `key`·`blocking`·`distinguishing`·`sibling_marker`·`required`(목표 클래스 기준), `reused` |
| 개념·체계 | `Concept:c ∈ N \ P` | `("concept", c) ∈ C` | 그 밖 | `selectable`, `none_concept` |
| 표기 | 새 클래스의 `terms` | - | 충돌 상대 | `collision` |
| 간선 | 끝 하나가 new이거나 새 제약(`declares`) | 끝 노드가 changed인 `key_property`·`distinguished_by` | 그 밖 | `required`·`blocking` |

### 4.4 settings.yaml·config.py(C10-0)

```yaml
proposal_review:            # 온톨로지 제안 그래프 보기·웹 판단(CR-010). 처음 정한 값이고 운영하며 조정한다
  web_decisions: true       # false면 웹 판단(A-35)이 403이고 화면의 판단 단추가 사라진다. SSO 전에 서버를 로컬 밖에 열면 false
  max_siblings: 12          # 새 클래스의 부모 아래 기존 형제를 그리는 수. 넘으면 '외 n개' 노드
  max_concepts_per_scheme: 20  # 체계마다 그리는 기존 선택 가능 개념 수(새 개념과 그 상위는 따로 모두)
  max_nodes: 150            # 그래프 노드 상한. 기존 문맥부터 접고, 새·변경·충돌·조상은 접지 않는다
  max_edges: 400            # 간선 상한
  max_decisions_shown: 20   # 판단 이력을 응답·CLI show에 싣는 수(최신 먼저)
  max_waiting_reported: 50  # reconcile 검사 14의 accepted 대기 목록 길이(개수는 전부 센다)
  default_page_size: 20     # A-33 size 생략 시
  max_page_size: 100        # A-33 size 상한
  graph_cache_size: 16      # (내용 지문, 기준 해시) 그래프 LRU
  max_concurrent_graphs: 2  # 동시에 계산하는 그래프 수
  graph_wait_seconds: 10    # 계산 차례를 기다리는 시한. 넘으면 503
```

`config.py`에 `ProposalReviewSettings`(모두 양수, `max_page_size ≤ PAGE_MAX`, `default_page_size ≤ max_page_size`). 변경 목록 상한은 CR-007 `ontology_versions.max_diff_changes`를 그대로 쓴다.

### 4.5 상태 기계(`proposals/records.py`, C10-0)

```python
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
    "draft":    {"accepted", "declined", "approved", "rejected", "superseded"},
    "invalid":  {"rejected", "superseded"},
    "accepted": {"declined", "approved", "rejected", "superseded"},  # 웹 / apply / CLI reject / mark-synced
    "declined": {"accepted", "rejected", "superseded"},              # 웹 / CLI reject / mark-synced
    "approved": {"draft", "applied", "superseded"},
    "applied": set(), "rejected": set(), "superseded": set(),
}
JUDGED_STATUSES = STATUS_GROUPS["judged"]   # transition()이 도착 상태로 받지 않는다(decide만, J3)
WEB_DECISIONS = {"accept": ({"draft", "declined"}, "accepted"), "decline": ({"draft", "accepted"}, "declined")}
```

| 전 | 후 | 누가 | 바뀌는 곳 |
|---|---|---|---|
| draft·declined | accepted | A-35 accept | 새 |
| draft·accepted | declined | A-35 decline | 새 |
| draft·**accepted** | approved | `proposal apply` | `apply.py:739` 출발 검사 `(DRAFT, APPROVED)` → `(DRAFT, ACCEPTED, APPROVED)`, `:788` `from_={DRAFT, ACCEPTED}`, `:792` 실패 메시지 '(draft → approved)' → '(draft·accepted → approved)'(25 S5) |
| draft·invalid·**accepted·declined** | rejected | `proposal reject` | `cli.py:772`, 메시지 `:776` |
| draft·invalid·**accepted·declined**·approved | superseded | `mark-synced` | `synced.py:29` `SUPERSEDABLE`, 보고에 '건너뜀'(J11) |
| approved | draft | `apply --revert` | 그대로(판단 이력은 남고 `current=false`로 보인다) |

- `apply`: declined이면 파일을 쓰기 전에 거부. 출력에 마지막 웹 판단(이름 '(본인 확인 안 됨)', 시각, 판단, 메모를 `json.dumps` 이스케이프로)과 J5의 지문·`--edited` 경고
- `followup.proposal_state`: accepted·declined는 이름 그대로. `request_state`는 그대로(J14)
- `ProposalPanel` 문구: accepted '등록 승인됨 · 관리자 반영 대기', declined '웹에서 반려됨 · 관리자 확인 대기' + J14 안내, approved '관리자가 원본에 반영했습니다 · sync 대기'(accepted와 헷갈리지 않게)

### 4.6 운영 DB(`stores/ops_repo.py`, C10-0)

```python
class OntologyProposalDecisionRow(Base):
    __tablename__ = "ontology_proposal_decision"
    __table_args__ = (UniqueConstraint("proposal_id", "seq"),)   # 이름은 CR-009 naming_convention이 붙인다

    decision_id: Mapped[str] = mapped_column(String(26), primary_key=True)    # ULID(UPDATE 성공 뒤 생성)
    proposal_id: Mapped[str] = mapped_column(String(26), ForeignKey("ontology_proposal.proposal_id"))
    seq: Mapped[int]                                                          # 제안별 1부터(J4)
    decision: Mapped[str] = mapped_column(String(16))                         # accept·decline
    from_status: Mapped[str] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16))
    reviewer: Mapped[str] = mapped_column(String(200))                        # = REVIEWER_MAX_LEN
    comment: Mapped[str] = mapped_column(Text, default="")                   # server_default 없음(CR-009 G40)
    channel: Mapped[str] = mapped_column(String(8), default="web")
    content_digest: Mapped[str] = mapped_column(String(80))                 # "v1:" + 64자. 판이 늘어도 여유
    basis_version: Mapped[str | None] = mapped_column(String(32))
    decided_at: Mapped[str] = mapped_column(default=_now)
```

- **인덱스**: `UNIQUE(proposal_id, seq)` 하나가 FK 조회·마지막 판단·이력을 덮는다(db 사소 1). PostgreSQL은 FK 열을 자동 색인하지 않지만 앞 열이 `proposal_id`다
- **CHECK 없음**: 닫힌 값(`decision`·`channel`·`from_status`·`to_status`)은 다른 표처럼 CHECK 없이 두고 reconcile 14 ②가 값과 짝을 보고한다(상태 Literal이 바뀔 때마다 개정이 생기지 않게, db R3)
- **server_default 없음**: CR-009 G40(기준·새 개정은 `server_default`를 두지 않고, 이미 행이 있는 표에 NOT NULL 열을 더할 때만 둔다)을 따른다. 모든 쓰기가 ORM이라 파이썬 기본값으로 충분하다(db v2 R2)
- **제약 이름**: 두 열 고유 제약 이름 규칙(`column_0_N_name`)은 CR-009에 전달됐다. CR-010은 그 규약을 따른다
- **이전 방식**(슈퍼바이저 결정 6 + 추가 결정): CR-009가 Alembic 기준 개정 **0001(현 스키마)**·**0002_job**과 `MetaData(naming_convention=…)`(ix·uq·fk·pk·ck)를 먼저 넣는다. CR-010의 새 표는 **개정 0003 하나**(`0003_proposal_decision`)로 더하고, SQLite 개발 경로는 CR-009가 정한 방식(`create_all` 또는 고정 DDL)을 따른다. 제약 이름은 naming_convention이 정하므로 CR-010은 이름을 직접 쓰지 않는다. 완료 기준에 'metadata ↔ DB 비교(`alembic check` 또는 CR-009의 같은 도구)가 빈 차이'를 둔다. CR-009 설계서가 나오면 슈퍼바이저가 개정 번호와 SQLite 경로를 최종 확인한다
- **삭제 순서**: 지금 제안 행을 지우는 경로는 없다. CR-009가 평가 DB 정리·reset에서 표를 지우게 되면 `ontology_proposal_decision`을 먼저 지운다(PostgreSQL은 FK를 강제한다, db R3)
- **시각 열**: `decided_at`은 다른 표처럼 `_now()` 문자열이다. CR-009가 시각 열 형식(`timestamptz`)이나 키 열 콜레이션(`COLLATE "C"`)을 바꾸면 이 표도 같은 개정에 넣는다(db 사소 2·6)

`ProposalStore` 추가(Protocol + `SqlProposalStore`. 읽기 메서드 하나 = `read_session` 하나, 쓰기 메서드 하나 = `write_session` 하나):

```python
@dataclass(frozen=True)
class DecisionRecord:          # records.py
    decision_id: str; proposal_id: str; seq: int; decision: Literal["accept", "decline"]
    from_status: ProposalStatus; to_status: ProposalStatus; reviewer: str; comment: str
    channel: str; content_digest: str; basis_version: str | None; decided_at: str

@dataclass(frozen=True)
class ProposalSummaryRecord:   # records.py. llm_output을 읽지 않는다(load_only, db R2)
    proposal_id: str; review_id: str; doc_id: str; status: ProposalStatus; base_version: str
    target_class: str | None; requested_by: str; requested_at: str; updated_at: str
    body: dict[str, Any] | None          # edited or draft(개수·target_label용)
    check_result: dict[str, Any] | None

def decide(self, proposal_id: str, *, decision: Literal["accept", "decline"], expected: ProposalStatus,
           reviewer: str, comment: str, expected_digest: str, basis_version: str | None) -> DecisionRecord | None:
    """WEB_DECISIONS[decision]의 출발 상태에 expected가 없으면 ValueError. 한 write_session에서
    ① UPDATE ontology_proposal SET status=도착, updated_at WHERE proposal_id=:id AND status=:expected
    ② rowcount == 1이면 같은 트랜잭션에서 그 행(draft·edited·check_result·new_codes·target_class)을 다시 읽어
       digest.content_digest로 계산한다. expected_digest와 다르면 DigestMismatch를 던져 롤백한다(db v2 R1)
    ③ SELECT coalesce(max(seq), 0) + 1 … WHERE proposal_id=:id(행 잠금 뒤라 직렬)
    ④ decision_id = new_ulid()로 판단 행 INSERT(content_digest = expected_digest) → 그 행.
    ①이 0이면 아무것도 쓰지 않고 None(J3·J4)."""

def state(self, proposal_id: str) -> tuple[ProposalRecord, DecisionRecord | None] | None: ...  # 한 읽기 세션
def decisions(self, proposal_id: str, limit: int) -> list[DecisionRecord]: ...        # seq 내림차순
def last_decisions(self, proposal_ids: list[str]) -> dict[str, DecisionRecord]: ...   # CLI list용, 한 쿼리
def page(self, statuses: set[ProposalStatus], offset: int, limit: int
         ) -> tuple[list[ProposalSummaryRecord], int, dict[str, DecisionRecord]]: ...  # 한 읽기 세션(db R1)
def decision_audit(self, waiting_limit: int) -> DecisionAudit: ...   # reconcile 14, 집합 질의 하나(db R6)
```

- 마지막 판단 질의는 `max(seq)` 부분 질의 JOIN(SQLite·PostgreSQL 공통). 윈도 함수가 필요 없다
- `transition(to ∈ JUDGED_STATUSES)`는 ValueError(J3). `decided_by` 규칙은 그대로
- ③의 지문 대조(reconcile 14)는 지문 계산에 본문이 필요하므로 `decision_audit`가 accepted 행의 `draft`·`edited`·`check_result`·`new_codes`·`target_class`를 함께 읽고 `digest.content_digest`로 비교한다(검사 대상은 judged 상태 행뿐이라 작다)
- PostgreSQL 읽기 세션의 스냅샷 격리(`REPEATABLE READ READ ONLY`)는 CR-009가 넣는다. CR-010은 '한 메서드 = 한 읽기 세션'만 지킨다(슈퍼바이저 결정 6)

`ProposalGraphBuilder`(새 `proposals/graph_types.py`, C10-0. C10-1 구현, C10-2는 가짜로 시험):

```python
@dataclass(frozen=True)
class BuiltGraph:              # 제안 상태에 기대지 않는다(G1)
    content_digest: str
    basis: ProposalGraphBasis
    nodes: tuple[GraphNodeView, ...]
    edges: tuple[GraphEdgeView, ...]
    truncated: bool
    findings: tuple[GraphFinding, ...]
    changes: tuple[OntologyChangeView, ...]
    total_changes: int
    changes_truncated: bool

class ProposalNotReady(Exception): ...            # 409 PROPOSAL_NOT_READY
class GraphBusy(Exception): wait_seconds: float   # 503 ONTOLOGY_BUSY

class ProposalGraphBuilder(Protocol):
    def build(self, record: ProposalRecord) -> BuiltGraph:
        """현재 버전 기준. 카탈로그·Neo4j 예외(SnapshotBusy·SnapshotUnreadable·VersionNotFound·
        OntologyVersionNotFound·UNAVAILABLE_ERRORS)는 그대로 올리고 X3이 바꾼다."""
```

- 조립: `Backend.proposal_graphs`, `ApiServices.proposal_graphs`. 운영은 Neo4j 카탈로그와 `Neo4jOntologyHistory`, 데모는 `MemoryOntologyCatalog`와 `FileOntologyHistory`

### 4.7 A-35 처리 순서(`api/requests.py`)

1. `store.state(id)` → 없으면 404. `digest = content_digest(record)`
2. `web_decisions`가 false면 403
3. **같은 판단 반복**: 상태 = 이 판단의 도착 상태이고 마지막 판단의 (decision, reviewer, comment, content_digest) = (요청, 요청, 요청, `expected_digest`)면 쓰지 않고 200 `replayed = true`
4. 상태 ≠ `expected_status` 또는 `digest` ≠ `expected_digest`면 409 `PROPOSAL_STATE_CHANGED`(`details: {status, content_digest}`)
5. 허용 판정
   - accept: `built = graph_service.build(record)`(캐시, X3 오류 매핑) → `decision_options(status, built.basis.check_ok, enabled)`. `basis_version = built.basis.basis_version`
   - decline: `decision_options(status, None, enabled)`(기준 불필요, 25 R1). `basis_version = graph_service.last_basis_version()`이다. 이 프로세스가 마지막으로 계산하거나 캐시에서 돌려준 그래프의 기준 버전(메모리 값)이고 Neo4j를 부르지 않는다. 없으면 null(25 v2 S2, db v2 사소 4)
   - 요청 판단이 `allowed`에 없으면 409 `DECISION_NOT_ALLOWED`(`details.blockers`)
6. `store.decide(..., expected=expected_status, expected_digest=body.expected_digest, basis_version=…)`. None이면 1부터 한 번 더 판정해 3이면 200, 아니면 409. `DigestMismatch`(5에서 기다리는 사이 본문이 바뀜)면 행 0이고 409 `PROPOSAL_STATE_CHANGED`(db v2 R1)
7. 200 `ProposalDecisionResult`(다시 읽은 제안 + 판단 행). 그래프는 싣지 않는다(X2)

쓰기 트랜잭션 안에는 컴파일·Neo4j 대기가 없다(5가 6보다 먼저 끝난다, CR-008 8.4절 규칙 7).

### 4.8 CLI·reconcile(C10-2)

- `proposal list`: `--status accepted`가 바로 된다. 줄 끝에 마지막 웹 판단(`판단 accept · 이름(본인 확인 안 됨) · 시각`)
- `proposal show`: 판단 이력(`decisions(limit=max_decisions_shown)`)을 `json.dumps`로(E42, C1 이스케이프), 지금 지문과 각 판단 지문의 일치 여부
- `proposal apply`: 4.5절·J5. `proposal reject`: 출발 상태 넓힘. `mark-synced`: `SUPERSEDABLE` 넓힘·건너뜀 보고
- reconcile **검사 14**(X9): `ReconcileReport.proposal_decisions`(①②③ 행)·`accepted_waiting`(④ 개수 + 앞 n건). `problem_count`에 ①②③
- `ops_commands.py`: `PROPOSAL_ACCEPTED_QUEUE = "uv run registry ontology proposal list --status accepted"`

### 4.9 데모(C10-2)

- `GoldLibrary(specs_dir, gold_dir, sha_of_review, *, extra=((data/demo/proposals, data/demo/proposals),))`. 해시 충돌은 시작할 때 ValueError
- 새 파일 `data/demo/proposals/nut_spec.md`, `nut_spec.llm.json`(픽스처 사본, 같음을 테스트), `data/demo/README.md`(데모 전용, gold 평가 입력이 아님, **데모 판단은 서버를 끄면 사라진다**)
- 데모 흐름: 업로드 → 처리 → 저신뢰 → 제안 요청 → draft → '관계 그래프로 보기' → accept → accepted. 화면에 '반영은 관리자가 CLI로 합니다'(고정)와 데모 문구(`decision.demo`)

### 4.10 배포 순서(계약 v5, 25 S1)

- 코드 배포 → `registry migrate review-payloads --apply`(버전 값만) → 웹 사용. 그 사이 열린 검토 화면은 A-04 409 `PAYLOAD_OUTDATED`
- CR-009(PostgreSQL 이전)와 같은 배포면 '데이터 이전(CR-009) → payload 이전 → reconcile' 순서. README '데이터 이전 순서' 줄에 이 순서를 더한다(C10-5)
- 운영 DB 개정 0003은 CR-009 개정 0001·0002 뒤에 적용된다

---

## 5. 화면(C10-3·C10-4)

### 5.1 경로와 구성

- 사이드바 '온톨로지' 구역에 `{ to: '/ontology/proposals', icon: 'account_tree', label: '온톨로지 제안', meta: 'REVIEW' }`(배지 없음). BUG-005(사이드바 자체 스크롤)가 머지된 `Layout.tsx` 위에서 한 줄만 더한다
- `/ontology/proposals`(`ProposalsPage.tsx`): 상태 칩(판단 대기 draft·검사 실패 invalid·등록 승인 accepted·반려 declined·전체), 표(검토 번호, 목표 클래스 라벨·코드, 상태 배지, 새 요소 개수, 검사 오류·경고, 마지막 판단, 요청 시각). 행 → 그래프 화면
- `/ontology/proposals/:proposalId`(`ProposalReviewPage.tsx`): 머리(상태 배지, 검토 건 링크, `기준 base → 현재 basis`, stale 띠 "제안 이후 규칙이 바뀌었습니다. 아래는 현재 규칙 기준입니다"), 탭 `관계 그래프`·`변경 목록`(CR-007 `DiffPage`의 변경 표를 `ontology/ChangeTable.tsx`로 떼어 함께 씀)·`검사 결과`(현재 기준·생성 때 구분), 오른쪽 열 `노드 상세` + `판단`
- 검토 화면 `ProposalPanel`: 그래프 링크(본문이 있는 상태), `last_decision` 한 줄(`current`가 거짓이면 '이전 판단'), declined 안내(J14). 검토 화면의 모든 재개 요청은 공용 이름 칸 값을 쓴다(J9)

### 5.2 그래프 그리기(`ProposalGraph.tsx` + 순수 `graphLayout.ts`)

- `graphLayout(view, consts) -> {width, height, nodes: [{id, x, y, w, h}], edges: [{id, d, kind, status}]}`: 상수 곱과 차선 시작점 더하기만 한다. 상수: 클래스 칸 168×88, 클래스 상자 148×44, 옆 차선 항목 220×32(간격 8), 차선 간격 48
- 간선: `subclass_of`는 꺾은선(`M x y V m H x2 V y2`). 차선을 넘는 간선은 **선택한 노드에 걸린 것만** 3차 베지어. 처음 선택은 목표 클래스(없으면 코드순 첫 새 클래스). 관련 항목은 테두리를 굵게, 나머지는 배경만 옅게
- 모양(DESIGN.md 뜻 그대로): `new` = 1.5px **점선(dashed)** primary 테두리 + '새' 표식, `changed` = status-review 테두리 + '영향' 표식, `existing` = slate-line 실선, `already_present` = status-err 테두리 + '이미 있음' 표식. 물려받은 관계는 점선(dotted). 오류 개수 점(status-err), 경고(status-review). 색만으로 구별하지 않는다
- 라벨은 글자 수로 자르고 '…', 전체는 `<title>`과 상세 패널에(X6)
- `<svg viewBox>`, 바깥 상자 스크롤, '맞춤' 단추. 움직임 효과 없음. 범례 `GraphLegend`

### 5.3 키보드·보조 기술

| 키 | 동작 |
|---|---|
| Tab | 그래프에 들어오면 선택 노드 하나에만 초점(roving tabindex). 다시 Tab이면 상세·판단 패널로 |
| ↑ / ↓ | 클래스 차선: 부모 / 첫 보이는 자식. 옆 차선: 이전 / 다음 항목 |
| ← / → | 클래스 차선: 같은 layer의 이전 / 다음 slot |
| `[` / `]` | 이전 / 다음 차선의 '선택 노드와 관련된 첫 노드'(없으면 그 차선의 첫 노드) |
| Home / End | 차선의 첫 / 끝 노드 |
| Enter / Space | 선택(상세 갱신, 차선 간 간선 다시 그림) |
| Esc | 목표 클래스로 |

- 노드 `<g role="button" tabIndex aria-pressed aria-label="새 클래스 육각너트(HexNut), 상위 너트, 경고 1건">`. 그래프 `role="group" aria-label="제안 관계 그래프" aria-describedby=<키 안내>`. 상세 패널 `aria-live="polite"`. 초점 2px primary 외곽선
- **표 보기**(`GraphTable.tsx`): 노드 표·관계 표·선택 클래스 유효 속성 표(`<caption>`, `<th scope>`). 선택은 `kplm.proposalGraphView`(try/catch). 768px 미만에서 표가 기본. 접힌 노드는 more 행 하나로
- 이동 대상 계산 `nextFocus(view, id, key)`는 서버가 준 layer·slot·order·간선만 읽는 순수 함수다

### 5.4 판단 패널(`DecisionPanel.tsx`)과 공용 이름 칸(`ReviewerNameField.tsx`)

- `ReviewerNameField`: 이름(필수, `maxLength` 200), 저장값으로 채우고 바꾸면 저장(try/catch). 검토 화면 머리와 판단 패널이 같은 컴포넌트를 쓴다. `useReviewerName()` 훅이 값과 '비었음'을 준다
- 판단 패널: 상태 문구, `decision.blockers`를 코드 → 고정 문장 표로(예: `invalid_proposal` "검사 오류가 있는 제안입니다. 관리자가 CLI로 반려(reject)합니다", `basis_check_failed` "현재 규칙에 적용하면 검사 오류가 납니다. 등록 승인할 수 없습니다"), 메모(`maxLength` 1000, decline이면 필수 표시), 단추 '등록 승인'·'반려'(`allowed`에 있을 때만). `enabled`가 거짓이면 "이 서버에서는 웹 판단을 껐습니다". `demo`면 "데모 판단은 서버를 끄면 사라집니다"
- 승인 확인 대화상자(`review/modals.tsx` 형식): "새 클래스 n · 새 속성 n · 새 개념 n. 관리자가 CLI로 반영하기 전에는 규칙이 바뀌지 않습니다"
- 보내는 값: `expected_status = view.proposal.status`, `expected_digest = view.content_digest`(받은 값 그대로). 200이면 A-34를 다시 읽는다(503이면 "판단은 저장됐습니다" + 다시 불러오기). 409 `PROPOSAL_STATE_CHANGED`면 "다른 곳에서 상태나 내용이 바뀌었습니다" 후 다시 읽기. 409 `DECISION_NOT_ALLOWED`·403도 다시 읽기
- 판단 이력(`decision.history`): 판단·이름('본인 확인 안 됨' 작은 표기)·시각·메모, `current`가 거짓이면 '이전 판단'

---

## 6. 오류·경합·멱등·보안 검토

| 상황 | 결과 |
|---|---|
| 같은 승인 단추 두 번 | 첫 요청 draft → accepted + 행 1(seq 1). 둘째는 4.7 3으로 200 `replayed`, 행 그대로 1 |
| 동시에 같은 판단 둘 | 둘 다 4를 지나고 하나만 UPDATE에 이긴다. 진 쪽은 다시 읽어 3에서 200, 행 1 |
| 두 사람이 accept·decline | 조건부 UPDATE 하나만 이긴다. 진 쪽 409. 이긴 쪽 seq가 정해진다 |
| 같은 초 안의 accept → decline | seq 1·2로 순서가 정해진다(시각·ULID와 무관, J4) |
| revert로 본문이 수정본인 draft가 된 뒤 옛 화면에서 accept | 지문 불일치 409(J6) |
| 판단 뒤 `apply --edited` | apply가 경고하고 계속(J5). reconcile 14 ③은 accepted일 때만 보므로 approved가 된 행은 보고하지 않는다 |
| 웹 accept와 CLI apply | apply 전이 `from_={draft, accepted}`. 웹이 먼저면 accepted → approved, apply가 먼저면 웹 409 |
| apply가 파일을 쓴 뒤 웹 decline | apply 마지막 전이 실패 → 조각 걷어 냄(E38) |
| apply 도중 ABA | apply 성공, 판단 행 셋이 남음(J11) |
| 판단 중 sync | 판단은 상태만 바꾼다. `basis_version`이 판단 때의 기준을 남긴다 |
| A-34를 본 뒤 sync가 일어나고 accept | accept는 **새 기준**(apply가 볼 기준)으로 다시 판정한다. 새 기준에서 검사가 실패하면 409 `DECISION_NOT_ALLOWED`, 통과하면 accepted이고 판단 행의 `basis_version`은 새 기준이라 화면이 보여 준 기준과 다를 수 있다. 요청에 `expected_basis_version`은 받지 않는다(판정은 새 기준이 맞고, 기록이 그 사실을 남긴다, 25 v2 S4) |
| 5단계 대기 중 본문이 바뀜(apply --edited 후 --revert) | `decide`가 트랜잭션 안에서 지문을 다시 계산해 롤백, 409(db v2 R1) |
| Neo4j 재시작 중 A-34·accept | 503 `ONTOLOGY_BUSY` + Retry-After(X3). decline은 기준 없이 진행(`basis_version` null) |
| 그래프 계산 몰림 | 슬롯 + 대기 시한 → 503, 슬롯 뒤 캐시 재확인. 최악 대기 = 스냅샷 대기 + 그래프 대기 |
| 판단 커밋 뒤 그래프 실패 | A-35는 이미 200(X2). 화면이 A-34를 다시 읽는다 |
| 상한 초과 | 기존 문맥부터 접힘(G5). 새·충돌·조상은 남는다 |
| 신뢰할 수 없는 문자열 | 생성 때 `text_rejected`·길이 상한(E35), 화면은 텍스트로만(X6), 이름·메모는 `Reviewer`·`Comment` |
| 인증 없음 | 3.2절 J8: 127.0.0.1 바인딩 + BUG-006 Host·Content-Type 검사, 효과가 상태 표시뿐, 되돌릴 수 있음, 이력·지문, 끄는 설정, 반영은 OS 사용자 CLI |
| 판단 기록 어긋남·모르는 값 | reconcile 14 ①② |

---

## 7. CLAUDE.md 문장 변경(사용자 반영. 정확한 문안)

1. 원칙 3, 둘째 줄
   - 전: `그 출력은 사람이 승인하기 전에는 어디에도 반영하지 않는 제안 데이터다. 출력은 Pydantic 스키마 + with_structured_output.`
   - 후: `그 출력은 온톨로지 관리자가 적용 명령으로 옮기기 전에는 어디에도 반영하지 않는 제안 데이터다(웹의 등록 판단은 제안 상태와 판단 기록만 바꾼다). 출력은 Pydantic 스키마 + with_structured_output.`
2. 원칙 16, 넷째 줄(25 R7)
   - 전: `온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 사람 승인 전에는 온톨로지·프롬프트·화면 외 어디에도 쓰지 않는다.`
   - 후: `온톨로지 제안의 입력 문서도 신뢰할 수 없는 데이터다. 제안 문장(라벨·정의·표기)은 적용 전에는 운영 DB의 제안 행, 화면과 CLI 출력(텍스트·이스케이프로만 그린다. 그래프의 SVG 포함), LLM 추적(LangSmith) 밖 어디에도 쓰지 않는다.`
   - 근거: 지금 문장은 '온톨로지·프롬프트·화면 외'가 '그 셋에는 써도 된다'로도 읽힌다. 적용 전 제안 문장이 실제로 있는 곳은 운영 DB, 화면·CLI 출력, LLM 추적이다
3. '하지 말 것' 자동 반영 금지 줄
   - 전: `- 온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다.`
   - 후: `- 온톨로지 제안을 자동 반영하는 경로(자동 커밋, 자동 sync, Neo4j 직접 쓰기)를 만들지 않는다. 웹의 제안 판단(A-35)은 제안 상태(accepted·declined)와 판단 기록만 쓴다. 웹·API·실행기에서 apply·sync를 부르지 않는다.`
4. '하지 말 것' 화면 판단 줄
   - 전: `- 화면에서 판단하지 않는다. 승인 가능 여부·허용 조치·이슈 등급은 서버 값(allowed_actions, approve_blockers, pending_edits, issues)만 본다.`
   - 후: `- 화면에서 판단하지 않는다. 승인 가능 여부·허용 조치·이슈 등급은 서버 값(allowed_actions, approve_blockers, pending_edits, issues, 제안 판단의 allowed·blockers)만 본다. 제안 그래프의 노드·간선·상태·배치 칸(layer·slot·order)도 서버 값을 그리기만 한다.`
5. '명령어' 온톨로지 제안 줄
   - 전: `- 온톨로지 제안(관리자, 서버와 같은 DATABASE_URL로): uv run registry ontology proposal list | show <id> | apply <id> [--edited PATH] |`
   - 후: `- 온톨로지 제안(관리자, 서버와 같은 DATABASE_URL로): uv run registry ontology proposal list [--status accepted(웹 등록 승인 = 반영 대기)] | show <id> | apply <id> [--edited PATH] |`

바꾸지 않는 문장: '새 UI 라이브러리를 추가하지 않는다'(이 CR이 지킨다), '인증을 추가하지 않는다'(J8은 설정 스위치이지 인증이 아니다), Neo4j '플러그인 없음'(8절, n10s 검토 결과에 따라 슈퍼바이저가 정한다).

---

## 8. neosemantics(n10s)를 나중에 도입한다면

이 설계는 n10s에 **기대지 않는다.** 그래프는 파이썬에서 `CompiledOntology` 스냅샷·`OntologyHistory`·운영 DB 제안 행으로만 만들고, Neo4j에는 새 쿼리·쓰기가 없다. 채택되면 다음과 같이 맞물린다.

| 측면 | n10s가 들어올 때 | 이 CR의 태도 |
|---|---|---|
| 제안을 Neo4j에 넣기 | `n10s.rdf.import`·`n10s.onto.import`로 가상 적용 결과를 넣으면 '반영 전 제안이 정본 저장소에 들어가는' 경로가 된다 | **하지 않는다.** CLAUDE.md '자동 반영 금지·Neo4j 직접 쓰기 금지', 원칙 2 |
| 내보내기 | 반영된 버전 스냅샷을 SKOS/OWL로 내보낼 수 있다 | 노드 id 꼴(G6)은 접두 하나로 IRI(`<ns>Class/HexNut`)에 대응시키기 위해서다. 내보내기는 CR-007 후속(`registry ontology export`) |
| 검사 | `n10s.validation.shacl` | CR-003 E9(SHACL 안 씀)와 충돌. 제안 검사는 sync 전 단계라 Neo4j에 데이터가 없다. 그래프의 검사는 apply와 같은 `check_proposal`(G3) |
| 그래프 모델 | n10s는 `:Resource`·`uri`·`n10s_unique_uri` 제약을 요구한다 | 지금 모델(`:Class`·`:Concept`…)과 겹칠 수 있다. n10s 검토의 몫. 이 CR의 응답 모델은 Neo4j 모델과 무관하다 |
| 그리기 | n10s는 화면을 주지 않는다 | 웹 그래프는 계속 SVG 직접 그리기 |
| 운영 | 플러그인 설치, CLAUDE.md '플러그인 없음' 변경, testcontainers 이미지 변경 | 이 CR은 그 어느 것도 요구하지 않는다 |

---

## 9. 구현 단위

```
CR-009 C9-0(Alembic 0001·0002, naming_convention) ─▶ C10-0 접점 ─┬─▶ C10-1 그래프 빌더(서버) ──────┐
                                                                  ├─▶ C10-2 API·CLI·reconcile·데모 ──┼─▶ C10-5 문서
                                     BUG-005(머지됨)·BUG-006 ──┐  ├─▶ C10-3 웹 그래프 컴포넌트 ──┬───┘
                                                               └──┴─▶ C10-4 웹 목록·판단·이름 칸 ─┘
        (C10-1 ‖ C10-2 ‖ C10-3 ‖ C10-4 병렬. C10-4는 C10-3 컴포넌트를 props 형식으로만 쓴다)
```

| 단위 | 범위 | 파일 | 선행 |
|---|---|---|---|
| C10-0 접점 | 계약 v5(4.1절 전부, 예시), records(상태·전이·`WEB_DECISIONS`·`DecisionRecord`·`ProposalSummaryRecord`), `digest.py`, `graph_types.py`, 운영 DB 행 모델과 Alembic 개정 0003(+ CR-009가 정한 SQLite 경로), `SqlProposalStore`의 `decide`·`state`·`decisions`·`last_decisions`·`page`·`decision_audit`와 `transition` 거부, settings 절·config, 계약 생성물, v4 payload 사본 테스트, 웹 형식 고정(`ProposalPanel` 상태 문구·배지 표 두 줄과 approved 문구, `graphProps.ts`) | `src/registry/contracts.py`, `src/registry/contract_examples.py`, `contracts/`(생성), `web/src/contract.gen.ts`(생성), `src/registry/proposals/records.py`, 새 `src/registry/proposals/digest.py`, 새 `src/registry/proposals/graph_types.py`, `src/registry/stores/ops_repo.py`, CR-009가 정한 개정 폴더의 새 `0003_proposal_decision.py`, `src/registry/stores/proposal_store.py`, `src/registry/config.py`, `settings.yaml`, `web/src/api/products.ts`(주석), `web/src/pages/review/ProposalPanel.tsx`, 새 `web/src/pages/ontology/proposals/graphProps.ts`, 새 `tests/fixtures/contracts_v4/`, `tests/unit/test_contracts.py`, `tests/unit/test_records.py`, `tests/unit/test_proposal_store.py`, `tests/unit/test_ops_schema.py`, `tests/unit/test_config.py`, 새 `tests/unit/test_proposal_digest.py`, `web/src/test/proposal.test.tsx`(배지·`QueueRow`, 25 S2) | CR-009 C9-0(Alembic 0001·0002, naming_convention) |
| C10-1 그래프 빌더 | `check_with_virtual`(check.py 공개 함수, `check_proposal` 동작 불변), `build_graph`(4.3절: 접기·배치·상태·검사 연결·덮어 그리기), `class_layout`, `ProposalGraphService`(LRU·슬롯·재확인·이력 캐시), `judgement.decision_options` | `src/registry/proposals/check.py`, 새 `src/registry/proposals/graph.py`, 새 `src/registry/proposals/graph_service.py`, 새 `src/registry/proposals/judgement.py`, 새 `tests/unit/test_proposal_graph.py`, 새 `tests/unit/test_proposal_layout.py`, 새 `tests/unit/test_proposal_judgement.py`, 새 `tests/unit/test_proposal_graph_service.py`, `tests/unit/test_proposal_check.py`(그대로 통과 + `check_with_virtual` 사례) | C10-0 |
| C10-2 API·CLI·운영 | A-33~A-35, `ontology_errors` 공통화(X3), 조립, CLI list·show·apply·reject, `SUPERSEDABLE`·건너뜀 보고, reconcile 검사 14, `ops_commands`, 데모 GoldLibrary `extra`와 `data/demo/proposals/`·README, import 경계 | 새 `src/registry/api/routes_proposal_review.py`, 새 `src/registry/api/ontology_errors.py`, `src/registry/api/routes_ontology.py`(공통 함수로), `src/registry/api/requests.py`, `src/registry/api/views.py`(`last_decision`), `src/registry/api/errors.py`, `src/registry/api/app.py`, `src/registry/api/deps.py`, `src/registry/context.py`, `src/registry/cli.py`, `src/registry/proposals/apply.py`, `src/registry/proposals/synced.py`, `src/registry/proposals/followup.py`, `src/registry/service.py`, `src/registry/ops_commands.py`, `src/registry/llm/gold_llm.py`, 새 `data/demo/proposals/`, 새 `data/demo/README.md`, 새 `tests/unit/test_api_proposal_review.py`, `tests/unit/test_api_ontology.py`(공통화 회귀), `tests/unit/test_proposal_cli.py`, `tests/unit/test_proposal_apply.py`, `tests/unit/test_mark_synced.py`, `tests/unit/test_reconcile.py`, `tests/unit/test_followup.py`, `tests/unit/test_gold_llm.py`, `tests/unit/test_import_boundaries.py`, 새 `tests/unit/test_demo_proposal_flow.py` | C10-0(빌더는 가짜 `ProposalGraphBuilder`. 실제 연결은 C10-1 머지 뒤 `context.py` 한 곳) |
| C10-3 웹 그래프 | `graphLayout.ts`·`nextFocus.ts`(순수), `ProposalGraph.tsx`, `GraphTable.tsx`, `GraphLegend.tsx`, `NodeDetail.tsx` | 새 `web/src/pages/ontology/proposals/` 아래 파일, 새 `web/src/test/proposalGraph.test.tsx`, 새 `web/src/test/graphLayout.test.ts` | C10-0 |
| C10-4 웹 목록·판단·이름 칸 | `client.ts`(A-33~A-35), `ProposalsPage`, `ProposalReviewPage`, `DecisionPanel`, `ChangeTable`(DiffPage에서 떼어 냄), `App.tsx` 경로, `Layout.tsx` 메뉴 한 줄, **공용 `ReviewerNameField`·`reviewerName.ts`, 상수 `REVIEWER` 제거와 검토 화면 재개 요청의 이름 전달**(J9), `ProposalPanel` 링크·마지막 판단·declined 안내 | `web/src/api/client.ts`, 새 `web/src/pages/ontology/proposals/ProposalsPage.tsx`·`ProposalReviewPage.tsx`·`DecisionPanel.tsx`, 새 `web/src/pages/ontology/ChangeTable.tsx`, `web/src/pages/ontology/DiffPage.tsx`, `web/src/App.tsx`, `web/src/components/Layout.tsx`, 새 `web/src/components/ReviewerNameField.tsx`, 새 `web/src/lib/reviewerName.ts`, `web/src/pages/review/types.ts`, `web/src/pages/ReviewPage.tsx`, `web/src/pages/review/ProposalPanel.tsx`, 새 `web/src/test/proposalReview.test.tsx`, 새 `web/src/test/reviewerName.test.tsx`, `web/src/test/review.test.tsx`, `web/src/test/proposal.test.tsx`, `web/src/test/ontology.test.tsx` | C10-0, BUG-005(머지됨) |
| C10-5 문서 | PRD #web-api(A-33~A-35, A-18 비고, 웹 재개 요청의 reviewer는 화면 입력), #ops-db(새 표·개정 0003), #storage(settings 절), #runtime(CLI·reconcile 14), CR-003 상태 표 각주, DECISIONS(G·J·X 요약, CR-003 E7 보완, 메모 '이름 입력' 결정 구현), README 데이터 이전 순서(4.10절), CLAUDE.md 7절 문안은 **사용자 반영 대기**로 DECISIONS에 | `docs/PRD.md`, `docs/DECISIONS.md`, `README.md` | C10-2·C10-4 |

**파일 겹침 규칙**
- `ProposalPanel.tsx`: C10-0(표 두 줄·문구) → C10-4(링크·마지막 판단·안내). 순서대로 머지
- `Layout.tsx`: BUG-005는 머지됐다. C10-4는 그 위에서 한 줄만 고친다
- `context.py`·`deps.py`·`routes_ontology.py`: C10-2만. C10-1은 `ProposalGraphService` 생성자만 정한다
- `check.py`: C10-1만(공개 함수 하나, 동작 불변)
- `contracts.py`: C10-0만. CR-009는 계약을 바꾸지 않는다(슈퍼바이저 확인)
- `stores/ops_repo.py`·개정 폴더: C10-0은 CR-009 C9-0 뒤. reconcile 검사 13은 CR-009, CR-010은 14
- `api/app.py`: BUG-006 미들웨어와 겹칠 수 있다. 라우터 등록 한 줄만 고친다

---

## 10. 테스트 계획

### 10.1 단위(파이썬, LLM·Docker·네트워크 없음)

| 파일 | 사례 |
|---|---|
| `test_records.py`(추가) | 상태 군이 모든 상태를 서로소로 덮음, `judged`의 나가는 전이, 종결 상태에서 나가는 전이 없음, `WEB_DECISIONS`가 전이 표 안 |
| `test_proposal_digest.py` | 같은 내용 → 같은 지문(키·dict 순서 무관), 본문·check_result·new_codes·target_class 중 하나만 바꿔도 다름, `edited` 우선, `v1:` 접두와 길이, 계약 `ContentDigest` 정규식과 같은 꼴 |
| `test_proposal_store.py`(추가) | `decide` 성공 → 상태·`updated_at`·판단 행(seq 1), UPDATE 뒤 다시 읽은 지문 ≠ `expected_digest` → `DigestMismatch`·상태 그대로·행 0, 기대 상태 불일치 → None·행 0, 출발 상태 밖 → ValueError, `transition(to=accepted)` → ValueError, 같은 초 안 accept → decline → seq 1·2이고 마지막이 decline, 차례로 같은 기대 상태 `decide` → 둘째 None, `state` 한 세션, `decisions` seq 내림차순·상한, `last_decisions` 한 쿼리(문장 수), `page` 총수·순서(`requested_at DESC, proposal_id DESC`, CLI `list`와 같음)·마지막 판단·**SQL에 `llm_output` 없음**(문장 기록, db R2)·한 세션, `decision_audit` 집합 질의(①②③④ 사례) |
| `test_ops_schema.py`(추가) | 새 표·고유 제약, `server_default` 없음(CR-009 G40), metadata ↔ DB 비교가 빈 차이(CR-009 도구) |
| `test_proposal_graph.py` | 너트 제안(`tests/fixtures/ontology`): MechanicalPart·Fastener(ancestor), Bolt(sibling), Nut(new, family_root), HexNut(new, target, leaf). threadSize existing + key·blocking·reused, nutHeight new. 형제 리프 변경 → changed(`compare`와 같음). 표기 충돌 → `collision`·`collides_with`. **현재에 이미 있는 nutHeight(두 버전 픽스처) → existing + `already_present` + `not_additive` 항목, `check_ok = false`**(25 D1). 검사 출처: 현재 기준 항목은 `check_basis`, 저장된 것 중 다른 것만 `check_base`. edited 우선. 컴파일 실패 → 덮어 그리기. **상한을 넘어도 new·changed·collision·조상·target은 남고 형제·기존 개념부터 more로 접힘, 고아 노드 없음, slot 구멍 없음**(25 D2). 입력 순서를 섞어도 같은 JSON(25 S6). `changes` = `compare.compare(current, virtual)` |
| `test_proposal_check.py`(추가) | `check_with_virtual`의 첫 값이 `check_proposal`과 같음(기존 사례 전부), 가상 스냅샷이 apply의 가상 결과와 같은 해시, **원본 동치**: 실제 `ontology/`·`tests/fixtures/ontology`를 읽은 `SourceFiles`와 `source_of(compile(같은 원본))`로 너트 제안을 검사하면 errors·warnings가 같다(lint가 `SourceFiles`의 key_properties·definition을 읽으므로 G3 전제를 고정, 25 v2 S1) |
| `test_proposal_layout.py` | 같은 layer slot 엄격 증가, 부모 = 자식 가운데, 리프 연속 정수, 자식 순서(기존 → 새 → more, 각 코드순), 루트 여럿, 무작위 트리 속성 테스트(고정 시드) |
| `test_proposal_judgement.py` | (상태 11 × enabled 2 × check_ok 셋(참·거짓·None)) 표: allowed·blockers. decline은 check_ok와 무관, invalid → `invalid_proposal` |
| `test_proposal_graph_service.py` | 같은 지문·같은 기준 → 빌드 1회, 지문만 바뀌면(같은 초) 다시 빌드(db D1), **decide 뒤 같은 지문 → 빌드 0회**, 슬롯 가득 → `GraphBusy`(이벤트로 순서, sleep 없음), 슬롯을 기다린 뒤 다른 요청이 넣은 결과로 적중(db R4 a), `codes_ever` 기준 해시당 1회 |
| `test_api_proposal_review.py` | A-33 기본 상태·필터·쪽·422·검토 번호 일괄. A-34 200/404/409(NOT_READY·SNAPSHOT_UNREADABLE·NOT_SYNCED)/503(GraphBusy·SnapshotBusy, **Neo4j `ServiceUnavailable`** → Retry-After, db D2). A-35: accept·decline 200, 같은 판단 두 번 → 행 1·`replayed`, 기대 상태 불일치 409, **기대 지문 불일치 409**(revert로 본문이 수정본이 된 사례, db R5), 허용 밖 409(blockers), 꺼짐 403, decline 메모 없음 422, 지문 형식 422(`v1:` 없음·길이), **decline은 Neo4j 장애 중에도 200이고 Neo4j를 부르지 않음(`basis_version`은 마지막 그래프 기준 또는 null)**(25 R1·v2 S2), **1단계 뒤·`decide` 앞에 가짜 저장소가 본문을 바꿈 → 409·행 0**(db v2 R1), accept는 그때 503이고 행 0, 동기 모드에서 CLI reject 먼저 → 409. 체크포인터·실행기를 쓰면 실패하는 대역으로 '쓰지 않음' 고정 |
| `test_api_ontology.py`(회귀) | 공통화 뒤 A-29~A-32 오류 응답이 그대로 |
| `test_proposal_apply.py`(추가) | accepted에서 apply → approved, declined → 쓰기 전 거부, 파일을 쓴 뒤 상태를 declined로 바꾸는 가짜 저장소 → 원복, ABA → 성공, 출력에 마지막 웹 판단 '(본인 확인 안 됨)', **지문이 다른 accepted·`--edited` → 경고 후 계속** |
| `test_proposal_cli.py`(추가) | `list --status accepted`(마지막 판단), `show`의 판단 이력(`json.dumps`, C1 이스케이프, 지문 일치 여부), reject가 accepted·declined에서 됨 |
| `test_mark_synced.py`(추가) | accepted·declined → superseded, 웹 판단과 겹쳐 건너뛴 행 보고, `human_approved`가 accepted 출신 superseded에 거짓(J13) |
| `test_reconcile.py`(추가) | 검사 14 ① 판단 행 없는 accepted·to_status 불일치 ② 모르는 decision·channel 값, decision↔to_status 짝 틀림 ③ 판단 뒤 지문이 바뀐 accepted ④ 대기 목록 상한·개수, ①②③만 어긋남 수 |
| `test_contracts.py`(추가) | `CONTRACT_VERSION == "5"`, Literal들이 records·judgement와 같음(`get_args`), 새 예시 스키마, v4 payload 사본이 버전만 올려 v5로 통과하고 `plan_payloads`가 모두 upgrade |
| `test_import_boundaries.py`(추가) | `registry.api.*`·`api/runner.py`가 `proposals.apply`·`proposals.synced`를 import하지 않음(유지), `graph.py`·`graph_service.py`·`digest.py`·`judgement.py`가 `neo4j`·`sqlalchemy`·`registry.ontology.loader`를 import하지 않음 |
| `test_gold_llm.py`(추가) | `extra` 응답을 해시로 찾음, 해시 중복 → ValueError |
| `test_demo_proposal_flow.py` | 데모 백엔드 + TestClient: 너트 업로드 → 처리 → A-17 → A-34(HexNut new·target, `decision.demo`) → A-35 accept → accepted. `data/demo/proposals/`가 픽스처 사본과 같음, gold·eval 목록과 겹치지 않음 |

### 10.2 통합(`@pytest.mark.neo4j`)

- `test_proposal_flow_neo4j.py`(추가): sync(0.3.0) → 너트 제안 → A-35 accept → `proposal apply`(accepted에서) → 임시 git 커밋 → sync(0.4.0) → applied → `class_suggestion`. sync 뒤 A-34는 HexNut을 existing(`already_present`)으로 그린다
- `test_proposal_graph_neo4j.py`: Neo4j 카탈로그·`Neo4jOntologyHistory` 두 버전에서 stale 기준 계산, `retired_code`가 노드에 붙음
- PostgreSQL 경로는 CR-009 컨테이너 테스트에 `decide` 경합(두 연결, 순서는 테스트가 정함)을 더한다(CR-009 머지 뒤)

### 10.3 웹(vitest, 계약 예시를 응답으로 쓰는 fetch 대역)

| 파일 | 사례 |
|---|---|
| `graphLayout.test.ts` | 같은 입력 → 같은 좌표, 상자 겹침 없음, 차선 순서, `subclass_of` 경로 문자열 |
| `proposalGraph.test.tsx` | 노드 수 = 응답 노드 수, 상태별 표식('새'·'영향'·'이미 있음'), 키보드(↑ 부모·↓ 자식·←/→ 형제·`[`/`]` 차선·Esc 목표·Home/End), roving tabindex(초점 가능한 노드 1개), Enter로 상세 갱신(aria-live), 라벨 `<img src=x onerror=alert(1)>` → `img` 없음·글자 그대로, `foreignObject` 없음, 표 보기 전환 시 같은 노드·간선 수, 768px 미만 표 기본, 저장소 접근이 throw해도 렌더 |
| `proposalReview.test.tsx` | 판단 단추는 `decision.allowed`에 있을 때만, blockers 문구(`invalid_proposal`·`basis_check_failed`), enabled 거짓·demo 문구, `expected_status`·`expected_digest`가 받은 값 그대로, 200 → A-34 다시 읽기, 그 A-34가 503 → '판단은 저장됐습니다', 409 → 알림 + 다시 읽기, 이력의 '이전 판단'(`current=false`), stale 띠, 변경 목록 탭 |
| `reviewerName.test.tsx` | 저장값 채움, 바꾸면 저장, 저장소 throw에도 동작, 비면 요청 단추 막힘 |
| `review.test.tsx`(수정) | 검토 화면 재개 요청(A-05·A-06·A-07·A-12·A-13·A-17·A-19) 본문의 `reviewer`가 입력한 이름. 상수 '검토자'가 소스에 없음 |
| `proposal.test.tsx`(추가) | 그래프 링크 조건, 마지막 판단 한 줄·'이전 판단', declined 안내, 새 상태 문구·배지(검토 화면·`QueueRow`) |
| `ontology.test.tsx`(추가) | 사이드바 '온톨로지 제안' 항목, `ChangeTable`로 떼어 낸 DiffPage가 같은 결과 |
| `contract.test.ts` | 새 예시가 ajv 스키마 통과 |

완료 기준 명령: `uv run pytest -q -m "not neo4j"`, `uv run pytest -q tests/gold`(기대값 변화 없음), `uv run pytest -q`(Docker), `pnpm --dir web typecheck`·`lint`·`test`·`build`, `uv run registry contracts export && pnpm --dir web gen:types` 뒤 생성물 차이 없음, metadata ↔ DB 비교 빈 차이, 데모 백엔드로 5.1절 흐름을 화면에서 확인.

### 10.4 gold

gold 기대값은 바뀌지 않는다. 파이프라인 노드·State·이슈를 건드리지 않는다.

---

## 11. 위험

| 위험 | 대응 |
|---|---|
| accepted와 approved를 헷갈린다 | 문구를 나눈다(4.5절), 판단 패널에 '반영은 CLI' |
| 인증 없는 판단의 감사 가치 | J8·J9·이력·지문, CLI 출력의 '본인 확인 안 됨', 반영 게이트로 쓰지 않음(J5). SSO 뒤 F1 |
| 그래프가 판단을 흐린다 | 이웃만, 차선 간 간선은 선택 노드만, 기존 문맥부터 접기, 표 보기 |
| 그래프와 apply 판정의 차이 | 같은 `check_proposal`(G3). 남는 차이는 원본 출처(스냅샷 vs `ontology/`)뿐이고 apply 전제 3(a)로 같은 컴파일 결과다 |
| `codes_ever` 비용(`ALL_VERSION_SNAPSHOTS`) | 기준 해시당 1회 캐시(G14). 규모가 커지면 DECISIONS '남은 일'의 이력 비용 항목과 함께 |
| 요청 스레드 컴파일 비용 | 수 ms~수십 ms(1절), LRU·슬롯. 커지면 F6 |
| 계약 v5 이전 | 버전 값만, 배포 순서 4.10절 |
| CR-009와 운영 DB 개정 순서 | 0001·0002(CR-009) → 0003(CR-010). 슈퍼바이저가 CR-009 설계서로 최종 확인 |
| BUG-006과 `app.py` 겹침 | 라우터 한 줄. 미들웨어는 BUG-006 |
| 검토 화면 이름 입력 전환으로 기존 vitest 대량 수정 | C10-4 범위에 포함, 테스트 대역에 이름 저장값을 미리 넣는 도우미 하나 |
| 데모 판단 소실 오해 | `decision.demo` 문구, `data/demo/README.md` |

---

## 12. 후속

| # | 내용 | 시점 |
|---|---|---|
| F1 | SSO 뒤: 판단자 = 인증된 사용자 id, 역할(검토자 / 온톨로지 관리자) 검사, `web_decisions` 기본값 재검토, apply 게이트(accepted 필수) 재판단 | SSO 결정 뒤 |
| F3 | CLI apply·reject도 판단 표에 `channel=cli` 행을 남겨 감사 이력을 한 곳에. 이때도 **제안 행을 먼저 조건부 UPDATE(행 잠금)한 뒤** 같은 트랜잭션에서 seq를 정한다(J4 직렬성, db v2 사소 5) | 후속 |
| F4 | 웹 승인 출신 superseded를 `human_approved`에 넣을지(J13) | 요구가 생기면 |
| F5 | 버전 비교 화면(A-32)에 같은 그래프 컴포넌트로 클래스 트리 변화를 그림 | 후속 |
| F6 | 큰 온톨로지에서 그래프 계산을 실행기 작업으로 옮기고 결과를 운영 DB에 캐시 | 규모가 커지면 |
| F7 | 웹에서 관리자 수정본(`--edited`) 편집 | 2단계(CR-003) |
| F8 | n10s 채택 시 8절 표의 내보내기 | n10s 결정 뒤 |
| F9 | 상태 필터 + 정렬 복합 인덱스 `ontology_proposal(status, requested_at)`(db 사소 2) | 규모가 생기면 |

(v1의 F2 '검토 화면 이름 입력'은 이번 범위(J9·C10-4)로 들어왔다.)

---

## 13. 슈퍼바이저 결정(v2에서 확정)

| 항목 | 결정 |
|---|---|
| `web_decisions` 기본값 | true(J8) |
| 판단자 이름 | 공용 컴포넌트로 검토 화면과 함께, `REVIEWER` 제거는 C10-4(J9) |
| apply의 accepted 필수 스위치 | 두지 않음(J5) |
| 내용 지문 | 판단 행 `content_digest`, A-35 `expected_digest`, 캐시 키, apply 경고, reconcile 14 ③(G13·J5·J6·X9) |
| DNS rebinding·CSRF | BUG-006 위에 얹힘(J8) |
| CR-009 관계 | Alembic 0001·0002·naming_convention은 CR-009, CR-010 새 표는 0003. 읽기 세션 스냅샷은 CR-009, CR-010은 page·last_decisions를 한 읽기 세션에서(4.6절) |
| reconcile 검사 번호 | 13은 CR-009, CR-010은 14(X9) |
| 계약 버전 | "5"는 CR-010 단독(X7) |
| `data/demo/proposals` | 허용(X8) |

---

## 검토 반영(v2)

| 지적 | 요지 | 반영 위치 |
|---|---|---|
| 25 D1 | accept 판정·new 상태가 apply 검사보다 약함 | G3(`check_with_virtual`), G7(`already_present`), G8(`check_basis`·`check_base`), J7(`basis_check_failed`), 4.1(Literal), 4.3, 10.1 `test_proposal_graph.py`·`test_proposal_check.py` |
| 25 D2 | 상한 자르기가 배치 뒤·뒤에서 | G5(등급 A·B, 배치 전 접기), 4.3 '접기', 10.1 |
| 25 R1 | decline이 그래프 실패에 막힘 | J7, X2(응답 형식), 4.7 5, 6절, 10.1 `test_api_proposal_review.py` |
| 25 R2 | 무엇을 판단했는지 기록 없음 | G13, J4(`content_digest`), J5(apply 경고), 4.6 |
| 25 R3 | 캐시 키를 본문 해시로 | G13·G14 |
| 25 R4 | DNS rebinding·CSRF | 머리 '전제', J8(BUG-006 위), 4.2, 6절 |
| 25 R5 | 이름 입력 공용화 | J9, 5.4, 9절 C10-4, 10.3 `reviewerName.test.tsx`·`review.test.tsx`, 13절 |
| 25 R6 | declined 뒤 재요청 | J14, 4.5 문구, 5.1 |
| 25 R7 | 원칙 16 문안 | 7절 2 |
| 25 S1 | 계약 v5 배포 순서 | 4.10, C10-5 README |
| 25 S2 | `QueueRow` 배지 | 1절 표, C10-0 파일 목록 |
| 25 S3 | 이전 판단 표시 | J15, 4.1 `current`, 5.1·5.4 |
| 25 S4 | invalid 이유 | J7, 4.1 `invalid_proposal`, 5.4 |
| 25 S5 | apply 바꿀 곳·ABA | 4.5 표, J11 |
| 25 S6 | 자식 정렬 모호 | G11, 4.3(모두 코드순) |
| db D1 | 캐시 키가 초 단위 `updated_at` | G13·G14, X2, 10.1 `test_proposal_graph_service.py` |
| db D2 | Neo4j 일시 오류 500 | X3(`ontology_errors` 공통화), 4.2, 4.6 `ProposalGraphBuilder` 설명, 10.1 |
| db D3 | 마지막 판단 순서 미정 | J4(`seq`, 잠금 뒤 순번·ULID), 4.6 표·`decide`, 10.1 `test_proposal_store.py` |
| db R1 | page·마지막 판단 한 세션, 스냅샷 격리 | X10, 4.6(`page` 반환형, CR-009 몫 명시) |
| db R2 | page가 큰 JSON 읽음 | X10, 4.6 `ProposalSummaryRecord`, 10.1 |
| db R3 | naming_convention·server_default·흡수 | 4.6(이름은 CR-009 규약, CHECK 없음 + reconcile, 삭제 순서, 완료 기준 빈 차이). server_default는 v2.1에서 뺐다(db v2 R2) |
| db R4 | 세마포어 중첩·재확인 | G9(VersionComparer 세마포어 안 거침), G14(순서·재확인·Retry-After) |
| db R5 | 본문 바뀐 뒤 판단 | G13, J6(`expected_digest`), 4.7 4, 6절 |
| db R6 | reconcile 집합 질의·모르는 값·상한 | X9(검사 14), 4.4 `max_waiting_reported`, 4.6 `decision_audit` |
| db R7 | 데모 판단 소실 | X8(`decision.demo`), 4.9, 5.4 |
| db 사소 1 | 인덱스 | 4.6(`UNIQUE(proposal_id, seq)` 하나) |
| db 사소 2 | page 정렬·콜레이션 | X10, 4.6 시각 열, F9 |
| db 사소 3 | 3단계 한 세션 | J10(`state()`), 4.7 1 |
| db 사소 4 | mark-synced 건너뜀 | J11, 4.5 표 |
| db 사소 5 | 길이 일치 | 4.6 주석(확인만) |
| db 사소 6 | 시각 열 형식 | 4.6 시각 열 |
| db 사소 7 | 요청마다 Neo4j 두 번 | 확인만(X1 유지, 지금 규모 문제 없음) |
| 슈퍼바이저 추가 | 검사 번호 14, 개정 0003, naming_convention은 CR-009, 계약 "5" 단독 | X9, 4.6, 4.10, 9절, 13절 |

## 검토 반영(v2.1)

| 지적 | 요지 | 반영 위치 |
|---|---|---|
| 25 v2 S1 | 실제 원본 대 `source_of` 검사 동치 | 10.1 `test_proposal_check.py` |
| 25 v2 S2 · db v2 사소 4 | decline의 `current_version()` 대기 | 4.7 5(decline은 `graph_service.last_basis_version()`, Neo4j 호출 없음, 없으면 null), 10.1 |
| 25 v2 S3 | 등급이 비어 있는 노드 | 4.3 '접기'(그 밖은 모두 A) |
| 25 v2 S4 | A-34 뒤 기준이 바뀐 accept | 6절 표 행 추가. `expected_basis_version`은 받지 않는다 |
| db v2 R1 | `decide`가 지문을 트랜잭션 안에서 다시 보지 않음 | 4.6 `decide`(UPDATE 뒤 행을 읽어 다시 계산, 다르면 롤백, 인자 `expected_digest`), 4.7 6, 6절, 10.1 |
| db v2 R2 | `server_default`가 CR-009 G40과 어긋남 | 4.6 행 모델·목록(뺐다), 10.1 `test_ops_schema.py` |
| db v2 사소 1 | 두 열 고유 제약 이름 | CR-009 쪽 `column_0_N_name` 검토로 전달됨(슈퍼바이저). 4.6 '제약 이름' |
| db v2 사소 2 | 지문 판 표지 | G13(`v1:` 접두), 4.1 `ContentDigest`(422 형식), 4.6 `String(80)`, X9 ③ |
| db v2 사소 3 | reconcile 14 ② 짝 검사 | X9 ②, 4.6 'CHECK 없음', 10.1 `test_reconcile.py` |
| db v2 사소 5 | F3 cli 판단 행의 직렬성 | 12절 F3 |

---

## 구현 중 달라진 점

C10-0~C10-4 구현(test/temp `6d868b0`)에서 본문과 달라진 것을 모았다. 본문은 승인본 그대로 두고 여기에만 적는다. 결정 요약은 `docs/DECISIONS.md`의 CR-010 절, 구현 기준 문안은 PRD #web-api('온톨로지 제안 그래프·웹 판단')·#storage(10.5절 '제안 관계 그래프'와 settings `proposal_review`)·#ops-db('온톨로지 제안'의 상태·전이와 '웹 판단 기록')·#runtime('온톨로지 제안 CLI'·'웹 판단 정합')이다.

| 단위 | 내용 | 이유 |
|---|---|---|
| C10-0 | `OntologyProposalView.last_decision`은 파이썬 기본값 `None`이고 JSON Schema에서는 필수다(직렬화 기준). 채우는 것은 C10-2의 `api/views.py` | C10-0만 머지돼도 기존 뷰 함수(A-17·A-18·`DraftView`)가 그대로 돌게 한다(CR-004 D24와 같은 방식) |
| C10-0 | 4.6절 Protocol에 없던 `ProposalGraphBuilder.last_basis_version()`을 더했다(구현은 C10-1 `ProposalGraphService`, 가짜는 `tests/fakes.FakeGraphBuilder`) | 4.7절 5의 decline 경로가 Neo4j를 부르지 않고 기준 버전을 남기려면 라우트가 Protocol로 그 값을 읽어야 한다 |
| C10-0 | `proposals/records.py`에 판단 도우미를 더했다: `DECISIONS`(판단 Literal 순서), `decision_target(decision)`(도착 상태), `is_replay(...)`(4.7절 3의 같은 판단 반복 판정), `DigestMismatch(proposal_id, expected, current)`, 판단 경로 Literal `DecisionChannel = "web"`과 `DECISION_CHANNELS`, reconcile 14 결과형 `DecisionAudit`·`DecisionProblem` | 판정을 라우트·저장소·reconcile이 같은 함수로 하게 한다. 닫힌 값은 CHECK 대신 이 목록으로 reconcile 14 ②가 본다 |
| C10-0 | `decision_audit`는 집합 질의 **둘**이다(① judged 제안 LEFT JOIN 마지막 판단, ② 값·짝이 틀린 판단 행). X9·4.6절은 '하나' | 제안 쪽에서 출발하는 질의로는 판단 행 쪽의 틀린 값을 모두 볼 수 없다. 둘 다 한 읽기 세션 안의 집합 질의라 N+1은 없다 |
| C10-0 | 운영 DB 새 표는 Alembic 개정 0003이 아니라 CR-009 C9-U1의 기준 개정 `0001_baseline`에 들어갔다(제약 이름 `pk_ontology_proposal_decision`·`fk_ontology_proposal_decision_proposal_id_ontology_proposal`·`uq_ontology_proposal_decision_proposal_id_seq`) | C10-0이 C9-U1보다 먼저 머지됐다. CR-009 G41('CR-010이 먼저 머지되면 기준 개정이 그 표까지 담는다')을 따랐다. 4.6절 '이전 방식'과 4.10절의 '0003'은 이 행으로 읽는다 |
| C10-0 | 웹 상태 문구: `ProposalPanel`에 accepted '등록 승인됨 · 관리자 반영 대기', declined '웹에서 반려됨 · 관리자 확인 대기', approved '관리자가 원본에 반영했습니다 · sync 대기'. 목록 배지(`ProposalBadge`, `QueueRow`도 씀)의 approved는 '제안 원본 반영됨' | accepted('웹 등록 승인')와 approved('원본에 덧붙임')를 배지에서도 헷갈리지 않게 한다(11절 첫 위험) |
| C10-1 | 그래프 캐시 키는 `(content_digest, base_version, basis_version, basis_hash)`다. G14는 `(content_digest, basis.hash)` | 지문은 `base_version`을 담지 않는데 응답의 `basis.base_version`·`stale`이 그 값이다. 내용이 같은 두 버전은 해시가 같을 수 있어 `basis_version`도 키에 둔다 |
| C10-1 | 계산한 그래프를 **슬롯을 놓기 전에** 캐시에 넣는다. G14는 '계산 → 해제 → 저장' | 슬롯을 기다리던 같은 키 요청이 다시 확인(db R4 a)할 때 결과를 보게 한다. 놓은 뒤 넣으면 그 사이에 같은 그래프를 한 번 더 계산할 수 있다 |
| C10-1 | 클래스 차선 `slot`은 정수 또는 .5만이 아니라 **이진 분수**(.25, .75 …)일 수 있다. 부모 slot = 첫·끝 자식 slot의 가운데이고, 자식이 부모이면 가운데의 가운데가 된다. `contracts.py`의 `GraphNodeView.slot` 주석은 B3-FIX-A S2에서 고쳤다(타입이 float라 스키마는 같다) | 4.3절 알고리즘을 그대로 구현한 결과다. 같은 layer에서 엄격 증가·부모가 자식 가운데라는 속성은 그대로이고 화면은 곱하기만 한다 |
| C10-1 | `judgement.decision_options(status, check_ok, enabled)`의 `check_ok`는 `bool \| None`이다. `None`은 '기준 검사를 하지 않음'(A-35 decline 경로)이고, 그때 accept는 `allowed`에도 `blockers`에도 넣지 않는다 | decline 판정은 기준과 무관해야 하고(25 R1), 검사하지 않은 accept를 허용하거나 `basis_check_failed`로 막는 것은 둘 다 거짓이다. accept 판정에는 늘 참·거짓을 넘긴다 |
| C10-1 | 표기 충돌 상대가 기존 클래스이면 그 클래스를 **루트까지의 경로와 함께** 넣는다(경로 전체가 등급 A) | G4는 '충돌 상대'만 적었다. 상대만 넣으면 클래스 차선에 부모 없는 고아 노드가 생기고 칸 매기기(4.3절)가 트리를 이루지 않는다 |
| C10-1 | 간선 범위 규칙: 두 끝이 모두 보이는 노드일 때만 만든다(접힌 노드에 걸린 간선은 `more`로 옮기지 않고 뺀다). `declares`는 제안 클래스의 경로 위 클래스의 원본 제약과 제안의 제약만, `key_property`는 제안 클래스의 계열 루트에서만, `distinguished_by`는 보이는 클래스마다 자기 `own_distinguishing`, `uses_scheme`·`in_scheme`·`broader`는 보이는 개념형 속성·개념에서 | 4.3절은 간선 종류만 정했다. 이웃 범위(G4) 밖의 제약·핵심 속성 간선까지 그리면 판단할 관계가 묻힌다 |
| C10-1 | 변경 목록 변환 `change_view`를 `proposals/graph.py`에 한 벌 더 두었다(`api/ontology_views.change_view`와 같음을 `test_proposal_graph.py`가 고정) | `proposals`는 `registry.api`를 import하지 않는다(import 경계). 같은 변환이 둘이 되는 대신 같음을 테스트로 묶었다 |
| C10-2 | 새 오류 **409 `PROPOSAL_BODY_INVALID`**: 저장된 제안 본문(`edited` 또는 `draft`)을 그래프 빌더가 정규형 `ProposalDraft`로 읽지 못하면(pydantic `ValidationError`) A-34와 A-35 accept가 409다(`details: {errors: 개수}`, 원문은 로그에만). 매핑은 `api/ontology_errors.py` 한 곳이다. B3-FIX-A R1부터 도메인 예외 `ProposalBodyInvalid`만 매핑한다 | 요청이 아니라 저장된 데이터의 문제라 422가 아니고, 500으로 두면 원인을 알 수 없다. 4.2절 오류 목록에 없던 코드다 |
| C10-2 | `ProposalSummaryRecord`에 `content_digest`(저장소가 행에서 계산)를 더했고, `target_class`는 `target_of`와 같은 규칙(수정본의 `target_class` 먼저, 없으면 행의 값)이다 | 목록의 마지막 판단도 `current`(J15)를 서버가 정해야 한다. `body`만으로는 그것이 수정본인지 알 수 없다 |
| C10-2 | `target_of`를 `proposals/followup.py`에서 `proposals/records.py`로 옮겼다(`target_from`은 열 값 형태). `followup`은 그것을 쓴다. 지문 v1은 고정 레코드의 **문자열 리터럴**로 테스트한다(`test_proposal_digest.py`) | C10-0 db 검토 R2: 지문의 입력 규칙이 지문 모듈 밖에 있으면 바뀌어도 모르고, 저장소의 import 사슬이 길어진다. 리터럴이 바뀌면 판(`v1:`)을 올려야 한다 |
| C10-2 | reconcile 14에 종류 **`orphan`**(부모 제안 행이 없는 판단 행)을 더했다(②로 센다). declined 행은 본문을 읽지 않는다(③은 accepted만 비교). 판이 다른 지문은 `other_digest_version`으로 세어 정보 줄로만 보인다 | C10-0 db 검토 R1·사소 1. SQLite는 외래 키를 강제하지 않는다. CR-009 U4 `migrate ops-db`의 고아 검사에도 이 표를 넣는다(슈퍼바이저 메모) |
| C10-2 | CLI `reject`의 실패 문장이 '(draft·invalid·accepted·declined만)'으로 바뀌었다. `apply`는 declined면 파일을 쓰기 전에 '웹에서 반려(declined)된 제안이라 반영하지 않는다. 반영하려면 웹에서 등록 승인(accept)으로 바꾸고, 반려를 확정하려면 `registry ontology proposal reject`'로 멈춘다 | 출발 상태가 넓어진 것(4.5절)을 문장에 맞췄다. declined는 관리자가 다음 할 일을 알아야 한다 |
| C10-2 | A-17(같은 키의 기존 행 200)과 A-04(`DraftView.ontology_proposal`)도 `last_decision`을 싣는다. X1은 A-18만 적었다 | 같은 `OntologyProposalView`라 어느 경로로 보든 같은 값이어야 한다 |
| C10-2 | A-34는 (제안 행, 마지막 판단)을 `store.state()` 한 읽기 세션에서, 판단 이력은 `store.decisions()`로 **두 번째 세션**에서 읽는다. 그 사이 판단이 들어오면 이력에 응답의 `proposal.status`보다 새 판단이 보일 수 있다(그 행의 `current`는 앞에서 읽은 상태로 계산된다). 받아들였다 | 표시에만 영향이 있다. 판단(A-35)의 동시성 키는 상태와 지문이고 이력이 아니다. 한 세션으로 묶으려면 Protocol 메서드를 하나 더 늘려야 한다 |
| C10-2 | API 테스트는 `tests/fakes.FakeGraphBuilder`(노드 하나, `check_ok`·`basis_version`·`raises`로 상황을 정함)로 하고, 실제 빌더는 C10-1 머지 뒤 `context.py`의 `proposal_graph_builder` 한 곳에서 연결했다(운영: Neo4j 카탈로그·`Neo4jOntologyHistory`, 데모: `MemoryOntologyCatalog`·`FileOntologyHistory`). Neo4j 통합 테스트(`test_proposal_flow_neo4j.py`)는 실제 빌더로 A-34·A-35 accept → apply(accepted) → sync 뒤 `already_present`를 본다 | 9절 '빌더는 가짜'대로다. 실제 연결을 한 곳에 둬 단위 사이 파일 겹침을 없앴다 |
| C10-2 | mark-synced는 읽은 뒤 상태가 바뀌어 조건부 전이에 진 행을 `skipped`로 모아 '건너뜀 n건(… 다시 실행하면 처리한다)'으로 보고한다. reconcile은 어긋남이 없을 때도 accepted 대기 정보 줄(`registry ontology proposal list --status accepted` 안내)을 보인다 | J11·db 사소 4. 대기열(④)은 어긋남이 아니지만 놓치지 않게 한다 |
| C10-3 | 그래프 컴포넌트가 덮어 그리기 띠(`virtual_compiled = false`)와 상한 띠(`truncated`), 노드에 붙지 않은 검사 결과를 직접 그린다(C10-4 페이지에서는 뺐다, `0c71f2c`). props는 C10-0의 `graphProps.ts` 형식이다 | 그래프를 쓰는 곳마다 같은 띠를 다시 만들지 않게 한다(F5의 비교 화면 재사용 대비) |
| C10-3 | 상태 표식은 5.2절의 '새'·'영향'·'이미 있음'에 '충돌'·'목표'를 더했고, 검사는 원(오류)·마름모(경고) + 건수로 그린다. 선택 클래스의 물려받은 속성(`declared_at`이 자신이 아닌 것)은 점선, 클래스 차선 `more` 노드에는 보조선을 둔다 | 색만으로 구별하지 않는다(5.2절). 충돌·목표도 판단에 쓰는 표지라 글자로 보인다 |
| C10-4 | 검토자 이름: 공용 `ReviewerNameField` + `useReviewerName()`(`kplm.reviewer`, try/catch)이고 상수 `REVIEWER`는 지웠다. 검토 화면의 **모든** 재개·제안 요청(A-05·A-06·A-07·A-12·A-13·A-17·A-19)과 A-35가 입력한 이름을 보낸다. 비면 요청을 막고 칸에 초점을 준다. 칸 아래 고정 안내 '브라우저에 기억합니다 · 본인 확인 안 됨' | J9 그대로다. 이름이 화면 입력이라 본인 확인이 없다는 사실을 입력하는 자리에서 보인다 |
| C10-4 | 목록 칩 '전체'는 `status`를 보내지 않아 **서버 기본 상태**(draft·invalid·accepted·declined)를 보인다. 종결·진행 중 제안은 칩에 없고 주소 `?status=`도 칩에 있는 값만 받는다 | 판단할 것만 모으는 화면이다. 기본 상태 집합은 서버가 정하고(A-33) 화면은 그 값을 따른다 |
| C10-4 | `ProposalPanel`의 '관계 그래프로 보기' 링크는 queued·running·failed(본문 없음)에서 숨긴다(목록은 B3-FIX-A S3에서 `client.ts`의 `PROPOSAL_NO_BODY`로 옮겼다) | 그 상태의 A-34는 409 `PROPOSAL_NOT_READY`다 |
| B3-FIX-A D1 | 덮어 그리기 모드(G10)에서 부모를 만들지 못한 클래스(모르는 부모·순환·자기 부모)는 `parent = None`이다(`path = [code]`와 같은 루트). 순환은 코드순으로 처음 들어간 클래스에서 따라가 되돌아온 자리에서 끊는다(그 클래스가 루트, 나머지는 그 아래). 순환 간선(`subclass_of`)은 그리지 않고 원인은 검사 결과(`compile`)로 보인다. `class_layout`은 루트에서 닿지 않는 노드도 코드순으로 루트처럼 방문해 모든 입력 노드에 칸을 준다(방어) | 전에는 `path`만 루트처럼 만들고 `parent`는 원래 코드로 남아, 칸 매기기(부모 필드로 루트를 정함)가 순환 노드를 방문하지 못하고 A-34가 `KeyError`로 500이었다(CR-010-final-25 D1). LLM의 순환 제안은 invalid로 저장되고 A-33 기본 목록에 보이므로 그 행에서 그래프가 열려야 한다 |
| B3-FIX-A R1 | 409 `PROPOSAL_BODY_INVALID`는 도메인 예외 `ProposalBodyInvalid(proposal_id, errors)`(`proposals/graph_types.py`, `ValueError`)만 바꾼다. `build_graph`가 저장된 본문의 `ProposalDraft.model_validate` 실패만 이 예외로 바꿔 올리고, `api/ontology_errors.py`는 pydantic `ValidationError`를 더 이상 매핑하지 않는다 | 공용 문맥 관리자의 `ValidationError` 매핑이 CR-007 라우트(A-29~A-32)와 빌더 안의 응답·계약 모델 조립 결함까지 '저장된 본문 문제' 409로 가렸다(final-25 R1). 이제 그런 결함은 500으로 드러난다 |
| B3-FIX-A S1 | A-17이 경합으로 기존 행을 돌려받는 200(`store.request`의 `created = False`)도 `last_decision`을 싣는다 | 기존 행 200 경로와 같은 `OntologyProposalView`여야 한다 |
| B3-FIX-A S2 | `GraphNodeView.slot` 주석을 '정수 또는 이진 분수(.5·.25·.75 …)'로 고쳤다(위 C10-1 행). 파이썬 주석이라 생성 스키마·`contract.gen.ts`는 바뀌지 않는다(`CONTRACT_VERSION` "5" 그대로) | 주석과 알고리즘을 맞춘다 |
| B3-FIX-A S3 | '관계 그래프로 보기' 링크를 숨기는 상태를 `ProposalPanel`의 지역 목록에서 `web/src/api/client.ts`의 `PROPOSAL_NO_BODY`로 옮겼다. 계약에 서버 값(`has_body` 등)을 더하지 않고, `tests/unit/test_contracts.py`가 그 목록이 서버 전이 표에서 유도한 '본문 없는 상태'(draft·invalid에서 닿을 수 없는 상태 = queued·running·failed)와 같음을, vitest가 계약 `ProposalStatus` 안의 값임을 고정한다(`PROPOSAL_IN_FLIGHT`와 같은 방식) | 계약 변경 없이 상태가 늘 때 어긋남을 테스트가 잡는다. 서버 값으로 바꾸려면 `OntologyProposalView` 필드가 늘어 계약 변경이라 이번 범위에서 하지 않았다 |
| B3-FIX-A S4 | A-34·A-35 accept에서 현재 버전의 카탈로그 메타·스냅샷이 없으면(`VersionNotFound`, 메타를 읽은 뒤 사라진 경우 포함) `ProposalGraphService`가 `OntologyVersionNotFound`로 바꿔 409 `ONTOLOGY_NOT_SYNCED`다(전에는 404 `ONTOLOGY_VERSION_NOT_FOUND`). CR-007 라우트의 `VersionNotFound` → 404는 그대로다 | 4.2절 A-34의 404는 `PROPOSAL_NOT_FOUND`뿐이고, 이 경로는 버전을 받지 않는다. 현재 버전 노드는 있는데 카탈로그가 없는 상태는 sync가 끝나지 않은 것이라 다시 시도로 풀리지 않고 관리자의 sync가 필요하다(503이 아니다) |
| B3-FIX-A S5 | `codes_ever()`(Neo4j)를 계산 슬롯을 잡기 **전에** 읽는다(캐시에 없을 때만, 기준 해시당 한 번 그대로) | 슬롯 안은 순수 계산만 남는다. 기준 해시가 바뀐 첫 계산에서 Neo4j가 느려도 다른 제안의 요청이 `graph_wait_seconds` 뒤 503이 되지 않는다(final-25 S5) |
| B3-FIX-A | `settings.yaml`(과 PRD 사본·`config.py` 주석)의 `graph_cache_size` 설명을 실제 캐시 키 `(내용 지문, 제안 base_version, 기준 버전, 기준 해시)`로 고쳤다. 값은 그대로다 | 위 C10-1 캐시 키 행과 맞춘다 |
| 전제 | BUG-006(Host·Origin·본문 형식 검사)이 test/temp `60f9865`로 먼저 머지됐다. A-35의 비JSON 본문은 그 미들웨어가 415 `UNSUPPORTED_MEDIA_TYPE`, 허용 밖 출처의 쓰기는 403 `FORBIDDEN_ORIGIN`으로 막는다. J8 근거에 한 줄을 더했다 | 웹 판단 기본 true(J8)의 전제다 |

**문서(C10-5)**: PRD #layout 디렉터리 트리의 새 파일(`api/routes_proposal_review.py`·`api/ontology_errors.py`, `proposals/digest.py`·`graph.py`·`graph_service.py`·`graph_types.py`·`judgement.py`, `web/src/pages/ontology/proposals/`)은 3차 묶음 문서 마무리가 한 번에 반영한다(2차 묶음 CR-005 U6과 같은 방식). CLAUDE.md 7절 다섯 문장은 슈퍼바이저가 반영한다.
