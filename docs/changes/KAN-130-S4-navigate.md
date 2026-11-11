# KAN-130 S4: "보여줘"는 이동, 필터된 메인 화면으로

사용자 요구: "'보여줘' 같은 표현은 메인 페이지로 이동하여서 해당 내역만 볼 수 있게 정렬 혹은 클리핑한다."
PRD-chatbot.md는 고치지 않았다(통합자가 6절 5단계·10절 이동 항목을 이 문서대로 갱신한다).

## 1. 구분 규칙: 알려줘 = 조회, 보여줘 = 이동

| 말 | wants_navigation | 결과 |
|---|---|---|
| "알려줘"·"몇 건이야"·"뭐가 있어"·"설명해줘" | false | 데이터 조회. 답과 이동 **버튼** |
| "보여줘"·"띄워줘"·"찾아서 보여줘"·"목록 보여줘"·"열어줘"·"이동해줘"·"가줘" | true | 조회 스킬의 링크로 **바로 이동**. 답은 한두 줄 요약 + "해당 화면으로 이동할게요." |
| 위 말이 있어도 "이동하지 말고"·"조회만"·"답만"·"화면은 열지 말고" | false | 조회만 |
| 화면 위치·사용법("검토 대기는 어디서 확인해?") | false | site_guide(버튼만) |

역할 분담(원칙 3: 판정은 LLM, 검증은 코드):

- LLM(`chat_plan` 1.9.0 규칙 5)이 `wants_navigation`을 정한다. 이동 주소·쿼리는 계획이 만들지 않는다.
- 코드가 `confirm_navigation(question, wants)`(service.py)로 확인한다. **끄기만 하고 켜지 않는다**:
  이동을 뜻하는 말(`MOVE_WORDS`: 보여·띄워·열어·이동·넘어가·가줘·보기 …)이 질문에 없거나,
  이동을 막는 말(`NO_MOVE_WORDS`: 이동하지·열지 말·조회만·답만 …)이 있으면 계획이 true여도 false다.
- 이동 대상은 서버(스킬)가 만든 링크뿐이다. 이동 가능 여부는 코드가 정한다(2절).

## 2. 바로 이동하는 조건(코드)

`navigation_links` → `decide_navigation`(service.py). 모두 만족해야 `navigate`가 채워진다.

1. 확인된 이동 의도(1절).
2. 결과가 found·empty이고 링크 대상이 중복 제거 후 정확히 하나.
3. 그 링크가 **물은 내역을 정확히 담는다**:
   - `navigate.RELATED_LINK_SKILLS`의 스킬(class_tree·part_stats·part_compare·part_origin·work_summary·review_activity·ontology_schema·search·rules·relations)은
     링크가 "관련 화면 버튼"일 뿐(클래스 계층 → 부품 목록)이라 이동하지 않는다.
   - `SkillResult.exact_link`(새 선택 필드, 기본 True)가 False면 이동하지 않는다. 화면이 표현하지 못하는 조건이 있어
     이동하면 화면이 답보다 넓은 결과를 보일 때다(검토 대기의 제안 상태·중복 후보·파일명, 처리 현황의 날짜·파일명·분할 계획,
     부품 속성 검색 여럿, 한글·공백 검색어, 2쪽 이상, 제안 상태 칩에 없는 상태).
4. 대상이 둘 이상(조건이 여러 화면에 걸림)이면 기존처럼 `ambiguous` 되묻기. open_screen 우선 규칙(KAN-118)은 그대로다.

이동하지 않을 때는 기존처럼 답 + 버튼이다.

## 3. 화면별 필터·정렬(허용 표)

서버 `links.SCREEN_QUERY_RULES` = 웹 `paths.ts QUERY_RULES`(시험이 키·순서·값을 맞춰 본다). 화면이 **이미 URL에서 읽는 키**만 올렸다.

| 화면 | 키 | 화면이 읽는 곳 |
|---|---|---|
| 검토 대기(`/documents?view=queue`) | tab·group·class·order | `queue/query.ts parseQueueParams` (order는 이번에 스킬 인자로 열렸다) |
| 처리 현황(`/documents`) | status | `DocsView.tsx` |
| 등록 부품(`/parts`) | class·q (신규) | `PartsPage.tsx` (class 분류 필터, q 품번·규격 검색) |
| 온톨로지 제안(`/ontology/proposals`) | status (신규, draft·invalid·accepted·declined) | `ProposalsPage.tsx` 상태 칩 |
| 스키마 버전 목록 | 없음(화면에 필터가 없다) | - |

- 화면 코드(PartsPage·ProposalsPage·DocsView·QueueView)는 **바꾸지 않았다**. 이미 주소를 초기 상태로 읽는다.
  주소 → 첫 요청·필터 표시를 `chatFilteredScreens.test.tsx`가 chatTargetPath가 만든 주소로 확인한다.
- 정렬: 검토 대기만 화면에 정렬이 있다(order oldest/newest). `review_queue` 스킬에 `order` 인자를 열고 읽기 통로 A-21 쿼리에도 싣는다
  ("최근 순으로 보여줘" → 답과 이동한 화면이 같은 순서).
- 클리핑: 결과가 한 건이면 그 상세 화면(부품 상세·검토 건 상세 등)을 연다. 여러 건이면 위 필터가 걸린 목록이다.
  품번을 여러 개 짚는 클리핑은 query 값 규칙(공백·쉼표 불가, 키 4개)상 싣지 못해 대상이 둘 이상이면 되묻기다.
- 값은 서버 값도 믿지 않는다: `chatTargetPath`가 허용 표로 다시 거르고 전부 버려지면 쿼리 없이 간다(기존 규칙).

## 4. 바뀐 곳

서버: `skills/links.py`(허용 표·`screen_link`), `skills/navigate.py`(`RELATED_LINK_SKILLS`), `skills/parts.py`·`progress.py`·`ontology.py`(링크 줄과
`exact_link`), `skills/base.py`·`common.py`(`SkillResult.exact_link`, `Draft.finish(exact_link=)`), `service.py`(`confirm_navigation`·
`navigation_links`·`_answer_settings`), `settings.py`+`chat_settings.yaml`(`call.navigate_preview_facts` 1·`navigate_preview_rows` 3: 바로 이동하는 답을 한두 줄로),
`demo_llm.py`+`data/chat/demo_plan.yaml`(`open_keywords`·`explicit_open`: 데모 계획), 프롬프트 `chat_plan` 1.8.0 → **1.9.0**(`versions.lock` 갱신).
웹: `lib/paths.ts`(허용 표 확장).
시험·평가: `tests/unit/test_chat_navigate_show.py`, `web/src/test/chatFilteredScreens.test.tsx`, `chatQueryPaths.test.tsx` 확장,
`data/chat/eval/kan130_navigate.yaml`(23문항, `eval/chat_eval.py` CASE_FILES에 등록).

## 5. 기존 시험·기대값을 바꾼 곳과 이유(요구가 "보여줘=조회"를 뒤집었다)

- `data/chat/eval/site.yaml`·`followup.yaml`: 질문 문구의 "보여줘"를 "알려줘"로 바꿨다(문항의 조회 기대 값·링크·`navigate: false`는 그대로).
  "보여줘" 이동은 `kan130_navigate.yaml`이 맡는다. `eval/chat_eval.py`의 `NAVIGATION_PATTERN`을 서비스의 `MOVE_WORDS`/`NO_MOVE_WORDS`와 같게 했다.
- `tests/unit/test_chat_service.py`: 데모 계획의 "~ 보여줘" 기대 `wants_navigation`을 True로, 이동을 기대하는 시험 질문에 이동 표현을 넣었다.
- `tests/unit/test_chat_link_query.py`: 허용 표 화면 집합·"parts는 query 없음" 기대를 새 표로.
- `tests/unit/test_chat_prompts.py`: 프롬프트 version 1.9.0, 이동 절 문구.
- `tests/unit/test_chat_skills_progress.py`: `order`는 이제 유효한 인자라 잘못된 인자 목록에서 `{"order": "newest"}`를 `{"order": "sideways"}`로.

## 6. 결정과 남은 이슈

- 속성 조건 부품 검색(part_search)의 "그 범위 안에서 정렬·필터"는 하지 못했다: 화면은 `c.<속성>` 키를 읽지만 `ChatLinkTarget.query`의 키 규칙
  (`^[a-z_]{1,16}$`)과 값 규칙(영숫자·`_.-`, 공백 불가)에 맞지 않는다. 여럿이면 이동하지 않고 버튼만이다. 하려면 **계약(contracts.py) 변경 승인**이 필요하다
  (키에 `.`·대문자 허용 또는 속성 조건 전용 필드).
- 부품 목록에는 화면에 정렬이 없다(A-08에 정렬 매개변수가 없다). 정렬을 만들면 Protocol·API 변경이라 하지 않았다.
- 처리 현황에는 날짜·클래스·파일명 필터가 없다. "어제 올린 문서 보여줘"는 이동하지 않고 버튼이다.
- 한글 검색어(`q`)는 query 값 규칙 때문에 싣지 못한다(영숫자 품번·규격만). 계약의 값 패턴을 넓히려면 승인이 필요하다.
- 프롬프트 규칙 9(조건이 화면 필터로 표현되지 않으면 "보여줘"여도 wants false)는 유지했다. 코드도 같은 경우 이동하지 않는다.
- 실제 LLM이 "보여줘 = true"를 따르는지는 사용자가 `eval/chat_eval.py`로 확인해야 한다(키 없음).
