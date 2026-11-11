# KAN-130 S11: 모든 화면에서 "○○ 보여줘"는 그 화면으로 이동

사용자 요구: "스키마 구조 보여줘"가 메인 페이지로 이동하지 않는다. "모든 페이지에 대해서 이 기능('보여줘'는 해당 화면으로 이동)이 적용될 수 있어야 할 것 같다."
PRD-chatbot.md·contracts.py는 고치지 않았다(통합자가 PRD 6절 5단계의 `RELATED_LINK_SKILLS` 문장을 이 문서대로 갱신한다).

## 1. 원인과 규칙

S4가 `RELATED_LINK_SKILLS`(10개 스킬)를 "링크가 관련 화면 버튼일 뿐이라 바로 이동하지 않는" 무조건 이동 금지 목록으로 뒀다. 그래서
`ontology_schema`(스키마 구조), `class_tree`, `part_stats` 같은 분석·요약 스킬은 질문이 그 화면 자체를 물어도 이동하지 않았다.

새 규칙(이동 결정은 스킬 이름이 아니라 **결과의 `exact_link`**: 링크가 물은 내역을 화면이 정확히 보이는가):

- `RELATED_LINK_SKILLS`를 없앴다. `service.navigation_links`는 링크를 낸 스킬 결과가 **모두** `exact_link=True`일 때만 그 링크들을 이동 후보로 본다.
  하나라도 False면 이동도 되묻기도 하지 않고 답 + 버튼만 둔다(예전에는 대상이 둘 이상이면 정확성과 무관하게 되물었다). 대상이 둘 이상이고 모두 정확하면 기존처럼 되묻는다.
- 이 판단은 코드가 한다(LLM 아님). 스킬이 자기 질문 유형별로 `exact_link`를 정한다(3절). 링크 id는 서버 값(현재 버전 문자열 등)이고 서버는 URL을 주지 않는다.
- 허용 표(`SCREEN_QUERY_RULES` = 웹 `QUERY_RULES`)와 쿼리 키는 그대로다. 새 키를 만들지 않았다. 클래스 한정이 있어도 화면에 분류 필터(`class`)가 있으면 필터를 실어 이동한다(클래스 계층).
- "알려줘 = 조회, 보여줘 = 이동"(S4 1절), 이동 의도 확인(`confirm_navigation`), open_screen 우선 규칙은 그대로다.

## 2. 화면 x 질문 x 담당 스킬 x 이동 여부(점검표)

값은 `tests/unit/test_chat_screens_nav.py`(데모 계획 + 실제 스킬·서비스)와 변경 전 커밋(7c8ad11)에서 같은 질문을 돌려 확인했다(데모 가짜 LLM, 대역 데이터).

| 화면(ChatScreen) | 경로 | 질문 | 담당 스킬 | 전 | 후 | 바꾼 방법 |
|---|---|---|---|---|---|---|
| upload | /upload(처리 현황으로 보냄) | 메인 페이지 보여줘 | open_screen | 이동 | 이동 | 그대로 |
| documents | /documents | 처리 현황 보여줘 | documents | 이동 | 이동 | 그대로. 비어 있어도(문서 0건) 이동(4절) |
| documents | /documents | 문서 목록 화면 열어줘 | open_screen | 이동 | 이동 | 그대로 |
| review_queue | /documents?view=queue | 검토 대기 보여줘 / 화면 열어줘 | review_queue / open_screen | 이동 | 이동 | 그대로. 비어 있어도(필터로 다 표현되면) 이동 |
| review | /review/{id} | rv-0003 보여줘 | open_screen | 이동 | 이동 | 그대로 |
| document_split | /documents/{id}/split | doc-0010 분할 확인 보여줘 | open_screen | 이동 | 이동 | 그대로(분할안이 없는 문서는 empty로 이동 안 함) |
| parts | /parts | 등록 부품 보여줘 / 부품 목록 화면 보여줘 | parts_list | 이동 | 이동 | 그대로. 비어 있어도 (필터된) 목록으로 이동 |
| parts | /parts | 부품 목록 화면 열어줘 | open_screen | 이동 | 이동 | 그대로 |
| parts | /parts(분류 필터) | 클래스 계층 보여줘 | class_tree | **버튼만** | **이동** | class_tree가 정확한 링크(클래스 한정이면 `?class=`)를 낸다 |
| parts | /parts | 클래스별 부품 수 보여줘 | part_stats(속성 없음) | 버튼만 | 이동 | 클래스별 개수는 분류 필터가 보이는 내용 |
| part | /parts/{품번} | P-00000000001 보여줘 | part_detail / open_screen | 이동 | 이동 | 그대로 |
| ontology_versions | /ontology/versions | 스키마 버전 목록 보여줘 | ontology_versions | 이동(버전이 하나면 **상세**로 감) | 이동(목록) | 목록을 물으면 항상 목록 화면 링크 |
| ontology_version | /ontology/versions/{버전} | **스키마 구조 보여줘** | ontology_schema | **버튼만** | **이동** | 클래스 한정이 없으면 exact. id = 현재 버전(`ontology_schema`의 서버 값) |
| ontology_version | 같음 | 현재 스키마 보여줘 | ontology_schema | 버튼만 | 이동 | 같음 |
| ontology_version | 같음 | 온톨로지 스키마 화면 보여줘 | open_screen(데모) / ontology_schema | 버튼만 | 이동 | 데모 계획에 규칙 추가. open_screen이 ref 없는 버전 상세를 현재 버전으로 연다 |
| ontology_version | 같음 | 버전 상세 보여줘 | open_screen | 목록으로 이동(오이동) | 현재 버전 상세로 이동 | open_screen의 `ontology_version`에 ref가 없으면 현재 버전 |
| ontology_proposals | /ontology/proposals | 제안 목록 보여줘 | ontology_proposals | 이동(0건이면 **이동 못 함**) | 이동 | 0건이어도 (상태 칩이 걸린) 목록 링크를 낸다 |
| ontology_proposal | /ontology/proposals/{id} | 제안 {id} 보여줘 | open_screen | 이동 | 이동 | 그대로(없는 제안은 empty로 이동 안 함). 데모 계획에 규칙 추가 |

화면이 보이지 못하는 조건이 걸리면 지금처럼 답 + 버튼만 둔다:

| 질문 | 스킬 | 이동 | 이유 |
|---|---|---|---|
| 볼트 클래스 속성 보여줘 | ontology_schema(class_code) | 버튼만 | 스키마 화면이 한 클래스만 보이지 못한다 |
| 볼트 필수 속성 / 용어 / 관계 | ontology_rules·search·relations | 버튼만 | 규칙·용어·관계 한 건은 스키마 화면이 그대로 보이지 못한다 |
| 재질별 개수 보여줘, M8 몇 개 | part_stats(속성·조건) | 버튼만 | 분포·조건 개수는 부품 화면이 보이지 못한다 |
| 두 부품 비교해서 보여줘 | part_compare | 버튼만(되묻지도 않음) | 비교 화면이 없다 |
| 이 부품 출처 보여줘 | part_origin | 버튼만 | 등록 방식·근거 요약은 상세 화면이 그대로 보이지 못한다 |
| 볼트 현황 정리해서 보여줘 | work_summary | 버튼만 | 검토 대기·문서·부품을 모은 요약 |
| 어제 승인된 건 보여줘 | review_activity | 버튼만 | 검토자·기간·행동의 결정 이력 |
| 협력사별 부품 수 보여줘 | supplier_stats | 버튼만 | 협력사 집계(S4에서는 목록에 없어 부품 목록으로 잘못 이동했다) |
| doc-0003 상태 보여줘(분할안 없음) | document_status | 버튼만 | 문서 한 건의 단계를 보이는 화면이 없고 목록 버튼뿐 |
| 속성 조건 부품 검색 여럿, 한글·공백 검색어, 2쪽 이상, 제안 칩에 없는 상태 | (S4 그대로) | 버튼만 | 주소 조건 표로 표현 못 함 |

## 3. 스킬별 `exact_link`

| 스킬 | exact_link | 링크 |
|---|---|---|
| ontology_schema | class_code 없음이면 True, 있으면 False(못 찾은 경우 포함) | 버전 상세(id = 서버가 알려 준 버전) |
| ontology_versions | 목록은 1쪽이면 True(버전이 하나여도 목록 링크). 한 건 조회는 True | 목록 또는 그 버전 상세 |
| ontology_proposals | 기존(칩·쪽 기준). 0건이어도 링크를 내고 기존 기준으로 정함 | 목록(상태 칩 필터) 또는 한 건 상세 |
| ontology_rules·search·relations | 항상 False | 버전 상세 버튼 |
| class_tree | 항상 True(분류 필터가 질문의 화면) | /parts, 클래스 한정이면 `?class=코드` |
| part_stats | 클래스별(속성·조건 없음)만 True, 나머지 False | /parts (클래스 범위면 `?class=`) |
| part_compare·part_origin·work_summary·review_activity·supplier_stats | 항상 False | 기존 링크(버튼) |
| document_status | 분할안이 있어 분할 확인 링크일 때만 True | 분할 확인 또는 처리 현황 |
| parts_list·review_queue·documents | 기존 기준 + 비어 있는 결과(total 0)도 같은 기준의 링크를 낸다 | 필터된 목록 |
| open_screen | (우선 규칙) | `ontology_version`은 ref가 없으면 현재 버전 |

## 4. 비어 있는 목록 화면으로의 이동

"제안 목록 보여줘"가 제안 0건이면 예전에는 링크가 없어 이동하지 못했다(데모 상태가 바로 이 경우). 목록 스킬(`ontology_proposals`·`parts_list`·`review_queue`·`documents`·`ontology_versions`)은
결과가 0건이어도, 질문 조건이 화면 필터로 다 표현되면 그 (비어 있는) 목록 링크를 내고 `exact_link=True`다. 화면이 보이는 내용이 곧 "0건"이다.
코드가 따로 거른 조건·한글 검색어처럼 표현 못 하는 조건이면 `exact_link=False`라 이동하지 않는다. 서비스는 이미 empty 결과의 이동을 허용했다(`NAVIGABLE_OUTCOMES`).

## 5. 바뀐 곳

서버: `service.py`(`navigation_links`만. `RELATED_LINK_SKILLS` import 제거), `skills/links.py`(`button_only`·`class_filter_link`), `skills/navigate.py`(`RELATED_LINK_SKILLS` 삭제,
ref 없는 `ontology_version` = 현재 버전, 인자 설명 8자), `skills/ontology.py`·`ontology_rules.py`·`ontology_search.py`·`ontology_relations.py`·`parts.py`·`part_stats.py`·`part_insight.py`·
`summary.py`·`activity.py`·`supplier_stats.py`·`progress.py`(링크·`exact_link` 줄만).
데모·평가: `data/chat/demo_plan.yaml`(스키마 버전 상세·제안 상세 open_screen 규칙, 스키마의 한글 클래스 이름), `data/chat/eval/kan130_screens.yaml`(신규 21문항, 화면 11종 모두),
`eval/chat_eval.py`(CASE_FILES 등록, 기대의 `navigate: true`를 empty에도 허용: 서비스 `NAVIGABLE_OUTCOMES`와 같게).
웹: `lib/paths.ts`는 **바꾸지 않았다**(11개 화면 모두 이미 경로를 만든다). 시험 `web/src/test/chatScreens.test.tsx`(16개: 화면 11종 경로·실제 라우트·useChatGo 이동·허용 표).
시험: `tests/unit/test_chat_screens_nav.py`(35개).
프롬프트: **바꾸지 않았다**(`chat_plan` 1.12.0 그대로, 카탈로그·전체 한도 변화 없음). 코드와 데모 계획만으로 해결했다.

## 6. 기존 시험·기대값을 바꾼 곳과 이유

- `tests/unit/test_chat_navigate_show.py`: `RELATED_LINK_SKILLS` 시험 제거, "관련 링크 스킬은 이동 금지"를 "exact_link가 정한다"로 바꾸고, `class_tree` "보여줘"가 부품 화면으로 이동하는 시험과
  분석 스킬(part_compare)이 버튼만 두는 시험을 더했다. 정확/부정확이 섞이면 버튼만 두는 시험(이전에는 되물었다)을 더했다.
- `tests/unit/test_chat_link_query.py`: 비어 있는 검토 대기가 이제 필터 링크를 내고(`..._empty_links_the_filtered_screen`), 정확한 링크 둘을 되묻는 시험의 두 번째 호출을
  정확한 조건(`class_pending`)으로 바꿨다(부정확한 링크와 섞이면 되묻지 않고 버튼만이라서).
- `tests/unit/test_chat_skills_parts.py`·`test_chat_skills_common.py`: 0건·지시문 검색어 결과가 이제 (필터된 또는 query 없는) 링크를 가진다(`exact_link`로 구분).
- `tests/unit/test_chat_skills_ontology.py`: 버전이 하나뿐인 목록은 상세가 아니라 목록 링크.
- `tests/unit/test_chat_skills_navigate.py`: `ontology_version`은 ref 없이도 현재 버전으로 열린다(나머지 상세 화면은 그대로 되묻는다).
- `data/chat/eval/kan130_navigate.yaml`: `nav130-proposals-empty`(이동 true, 제안 목록 링크), `nav130-versions`(목록 링크), `nav130-class-tree-stays-a-button` →
  `nav130-class-tree-opens-parts`(이동 true). 요구가 "보여줘 = 해당 화면 이동"을 넓혔기 때문이다.

## 7. 승인이 필요한 항목

- **실패 화면**(`/documents/:docId/failure?review=`)과 **버전 비교 화면**(`/ontology/versions/:base/diff/:target`)은 `ChatScreen`에 없어 챗봇이 이동할 수 없다.
  이동하려면 `contracts.py`의 `ChatScreen`(과 두 화면의 id 규칙: 실패 화면은 문서 id + 검토 id, 비교는 기준·대상 버전 둘)을 바꿔야 한다(계약 변경, 승인 필요). 지금은 질문이 오면 답만 한다.
- **스키마 구조 탭**: 버전 상세(`VersionPage`)는 항상 "요약" 탭으로 열리고 "스키마" 탭은 화면 상태(주소 쿼리 아님)다. 그래서 "스키마 구조 보여줘"는 버전 상세로 가지만
  스키마 탭을 한 번 더 눌러야 구조가 보인다. 탭까지 열려면 `VersionPage`가 주소 쿼리(`?tab=schema`)를 읽게 하고 서버·웹 허용 표에 `ontology_version: {tab}`을 더해야 한다
  (화면 변경 + 새 쿼리 키: 이 작업의 범위 밖이라 하지 않았다).
- 속성 조건 부품 검색의 이동(S4 6절)은 그대로 계약 변경 승인이 필요하다.

## 8. 결정과 남은 이슈

- 한 건이면 상세로 가는 S4 클리핑(부품 목록·제안 목록)은 그대로 두고, 버전 목록만 항상 목록으로 바꿨다("스키마 버전 목록 보여줘"가 데모 상태(버전 1개)에서 상세로 가던 문제).
  같은 이유로 "제안 목록 보여줘"가 제안 한 건이면 그 제안 상세로 간다(S4 결정, 바꾸지 않았다).
- 이동 대상이 정확한 링크 둘 이상이면 되묻기, 정확하지 않은 결과가 하나라도 섞이면 버튼만이다.
- 실제 LLM이 "스키마 구조 보여줘"에 `ontology_schema`(class_code 없이)를 고르는지는 사용자가 `eval/chat_eval.py`로 확인해야 한다(키 없음). 프롬프트는 바꾸지 않았다.
