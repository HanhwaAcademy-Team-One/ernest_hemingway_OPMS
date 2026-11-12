# 챗봇 PRD (KAN-110, 읽기 전용 보조 챗봇)

> **KAN-130 변경(11/11, 챗봇 기능 개선)** 작업별 설계·결정·남은 이슈는 `docs/changes/KAN-130-S1-parts-read.md`~`KAN-130-S5-extreme.md`, `KAN-130-S7-mates.md`, `KAN-130-S9-form.md`~`KAN-130-S11-nav.md`다(S6·S8은 시연 데이터, S12~S14는 별도 변경 문서 없이 S9 문서의 양식 지침을 따른 구현이다). 챗봇은 여전히 그래프 밖의 읽기 전용 서비스이고, 계약 버전 "5"·State 필드·이슈 코드·Neo4j 그래프 모델·운영 DB 스키마·의존성·`settings.yaml`·`ontology/`는 바뀌지 않는다. 아래 본문(2·3·4·5·6·10·11절)은 이 변경(후속 S7, S9~S14 포함)을 반영했다.
> 1. **이름은 마놀리.** 에이전트 이름은 설정 `agent_name`과 웹 상수 `chatBrand.ts`의 `CHAT_AGENT_NAME`이 정한다(4·10절). 코드·프롬프트 본문에는 이름을 박지 않는다.
> 2. **읽기 통로 확장.** `ChatReadSource` 함수가 17개에서 24개로 늘었다(5절). S2가 `review_actions`·`review_action_reviewers`·`document_status_counts`, S1이 `part_value_counts`·`parts_batch`·`review_created_parts`·`supplier_part_counts`를 더했다. 모두 읽기 전용이고 협력사 품번 값은 싣지 않는다. 새 반환 타입은 계약이 아니라 챗봇 내부 dataclass다(`ValueCount`·`PartValueCounts`·`SupplierPartCount`는 `chat/source.py`, 작업 내역 쪽은 `chat/activity_types.py`). 상세는 [S1](changes/KAN-130-S1-parts-read.md)·[S2](changes/KAN-130-S2-ops-read.md).
> 3. **스킬 25개.** 새 스킬은 `supplier_stats`(협력사별 연결 부품 수, S1), `review_outcome`(검토 건 결과·반려 사유, S3), `part_extreme`(한 클래스 안의 극값 부품, S5), `part_mates`(기준 부품과 맞물리는 짝 부품, S7)다. `part_mates`는 새 읽기 함수 없이 기존 통로만 쓰므로 위 2번의 읽기 함수 수(24개)는 그대로다. 확장된 스킬은 `part_compare`(품번 2개 이상, 상한은 설정), `part_stats`(값별 개수를 집계 한 번으로, '이상' 없음), `part_origin`(속성별 근거 종류), `review_activity`(운영 DB의 결정 이력을 기간·검토자·행동·결과로 직접 조회), `work_summary`(클래스별 문서 처리 상태)이고 `review_queue`에 `order`가 열렸다(5절). 상세는 [S1](changes/KAN-130-S1-parts-read.md)·[S2](changes/KAN-130-S2-ops-read.md)·[S3](changes/KAN-130-S3-context.md)·[S5](changes/KAN-130-S5-extreme.md)·[S7](changes/KAN-130-S7-mates.md).
> 4. **현재 화면 컨텍스트.** `ChatAskIn.context`(`ChatContextIn{screen, id}`, 선택 필드)를 더했다. 하위 호환 추가라 계약 버전 "5"를 유지한다(3절). 서버가 id를 읽기 통로로 확인한 값만 계획의 `<context>` 블록에 싣고(6절), 지시어 질문("지금 보는 건이 왜 반려야?")은 `review_outcome`으로 간다. 상세는 [S3](changes/KAN-130-S3-context.md).
> 5. **'알려줘=조회, 보여줘=이동'.** 계획(LLM)이 `wants_navigation`을 정하고 코드가 끄기만 하며(`confirm_navigation`), 링크가 물은 내역을 정확히 담을 때(`SkillResult.exact_link`)만 바로 이동한다(6절 5단계). S4의 `RELATED_LINK_SKILLS`는 S11에서 없어지고 스킬이 질문 유형별로 `exact_link`를 정한다(아래 14번). 필터를 거는 화면은 검토 대기·처리 현황·등록 부품·온톨로지 제안으로 넓어졌다(3절 허용 표, 10절). 상세는 [S4](changes/KAN-130-S4-navigate.md).
> 6. **프롬프트 버전.** `chat_plan` 1.13.0(이동 구분 규칙 5, 화면 컨텍스트 규칙 18·19, 극값 규칙 20, 짝 부품 규칙 21), `chat_answer` 1.4.0(규칙 10·11), `chat_talk` 1.3.0(바뀌지 않음). `versions.lock`이 잠근다. 1.12.0은 규칙 21과 카탈로그의 자동 `title` 제거(아래 9번)로, 1.13.0은 S9가 규칙 21에 더한 짝 개관 호출 문장("기준 부품 없이 짝이 있는지만 물으면 `term`과 `partner_term`만 넣고 `criteria`는 뺀다")으로 올렸다. S10·S11·S12~S14는 프롬프트를 바꾸지 않았다(이름 풀이·이동 판단·양식을 코드가 맡는다).
> 7. **평가 문항.** `data/chat/eval/`에 `kan130_navigate.yaml`(23문항)·`kan130_context.yaml`(11문항)·`kan130_extreme.yaml`(8문항)·`kan130_mates.yaml`(11문항, S9에서 개관 문항이 더해져 9문항에서 늘었다)이 더해졌고, 뒤이어 `kan130_screens.yaml`(21문항, S11)·`kan130_family.yaml`(5문항, S10)·`kan130_agent.yaml`(3문항, S13)·`kan130_proposals.yaml`(2문항, S14)가 더해졌다(11절). 기존 `site.yaml`·`followup.yaml`의 조회 질문 문구는 "보여줘"에서 "알려줘"로 바뀌었다([S4](changes/KAN-130-S4-navigate.md) 5절).
> 8. **설정 키.** `skills.compare_max_parts`(6)·`batch_max_parts`(20)·`extreme_max_limit`(10)·`quote_max_chars`(200)·`supplier_names`(false), `call.navigate_preview_facts`(1)·`navigate_preview_rows`(3)·`answer_detail_max_chars`(2400, S9)가 더해졌다. `skills.history_scan_reviews`는 이름을 두고 뜻을 "검토 건 수"에서 "결정 건수(결과 조건이 있을 때만 쓰임)"로 바꾸고 기본값을 200에서 1000으로 올렸다(4절). `skills.mates_scan_parts`(100)·`mates_max_shown`(10)이 더해졌고(S7), 짝 개관 모드의 `skills.mates_overview_specs`(3)·`mates_overview_items`(3)가 더해졌다(S9, 4절).
> 9. **카탈로그 `title` 제거.** `SkillRegistry.catalog()`가 각 스킬 `args_schema`(pydantic `model_json_schema()`)에서 pydantic이 필드 이름으로 자동 만든 `title`을 뺀다(`registry.py`의 `without_titles`). `description`·제약·기본값·`$defs`는 그대로이고, 속성 이름이 `title`인 경우는 지우지 않는다. 스킬 25개째를 더하면 카탈로그가 상한(`CATALOG_MAX_CHARS` 30,000자)을 넘어 쓴 방법이며 그때 실측은 28,841자였다. 그 뒤 S9~S14로 인자 설명이 늘었다가 최근 병합에서 군더더기를 줄여 상한 안에 맞췄고, 지금 실측은 카탈로그 29,534자(여유 466자)·계획 프롬프트 전체 41,975자(상한 `PLAN_PROMPT_MAX_CHARS` 42,000자까지 25자)다(5절).
> 10. **짝 규칙은 스키마 뷰 `rules[].spec_json`에서 읽는다.** `part_mates`는 온톨로지 0.13.0의 `mates_with` 규칙(`bolt_nut`: 나사 규격·피치 같음, `bolt_washer`·`nut_washer`: 나사 규격 같음)을 `ontology_schema(None)`의 `OntologySchemaView.rules` 중 `type == "mates_with"`에서 `applies_to`와 `spec_json`(`with`·`blocking`·`match`)으로 읽는다. **함정:** 클래스 뷰 `SchemaClassView.rules`에는 선언 규칙(짝·대체)이 들어 있지 않다(컴파일러가 클래스의 `rules`에서 뺀다). `ontology_rules`처럼 클래스의 `rules`로 거르면 짝 규칙을 찾지 못하므로 뷰 전체 `rules`를 유형으로 거르고 `SchemaClassView.parent`를 따라 하위 분류에도 적용한다. 판정(맞음·어긋남·알 수 없음·무관)은 코드가 하고 LLM은 기준·짝 분류만 고른다. 스키마 뷰·계약은 바뀌지 않았다. 이 블록의 "`ontology/`는 바뀌지 않는다"는 챗봇 작업의 범위를 말하며, 온톨로지 0.13.0(`mates_with`·`class_trait`·`substitutes` 규칙 17개, PR #45, `docs/changes/CR-NEXT-mating-rules.md`, DECISIONS D36·D37)은 별도 변경으로 병합됐다.
> 11. **시연 데이터.** 데모 시드(`data/demo_seed`)에 너트·와셔 23개(P-00000000016~038)가 더해졌고(S6), 대량 사양서 14개(정상 10·실패 4)가 `data/samples/bulk/`에 있다(S8). 시드 적재 순서·이어 적재 주의는 [`data/samples/README.md`](../data/samples/README.md), 파일 표·실패 단계·LLM 호출량은 [`data/samples/bulk/README.md`](../data/samples/bulk/README.md)를 본다. 데모 백엔드(gold)가 쓰는 `data/seed`에는 너트·와셔가 없다(11절).
> 12. **답변 양식(S9 공통 장치, S12~S14가 스킬별로 적용).** 양식이 있는 found 답은 LLM 없이 코드가 `첫 줄 결론(headline) + 상세 양식 블록들 + (링크가 있으면) 이동 버튼 안내 한 줄`로 조립한다. 스킬이 `SkillResult.detail`(`list[str]`, 원소 하나가 섹션 하나)에 블록을 싣고(`Draft.finish(headline=…, detail=[…])`, found일 때만 남는다), 서비스가 `pick_headline`으로 병합해 `answering.form_answer`로 만든다. 출처는 `system_policy:answer_form`이다. 문법은 `■ 제목` 줄 + 항목 줄(품번 줄 바로 아래 설명 줄)·`• ` 글머리, 블록 사이 빈 줄 하나, 줄임은 `외 N건`이고 마크다운·이모지는 쓰지 않는다(헬퍼는 `form.py`의 `section`·`item`·`bullets`·`more`·`one_line`·`fit_blocks`, S14 전용 계산 도우미는 `skills/formtools.py`). 양식에 나오는 모든 숫자·품번·날짜는 같은 결과의 `facts`·`tables`에도 있다(값 대조·평가가 그 값을 본다). **글자 수 상한은 `call.answer_detail_max_chars`(2400, 범위 200~3000)**이고 넘으면 뒤쪽 블록을 통째로 빼고 `… 나머지는 화면에서 확인해 주세요.` 한 줄을 붙인다(첫 블록은 남긴다). **적용 범위: 스킬 25개 중 24개에 양식이 있고 `open_screen`만 없다**(이 스킬은 링크 하나와 한 줄 사실이라 기존 LLM 문장 경로). S9: `part_mates`(품번·규격 기준과 개관 모드), S12 부품 계열: `part_detail`·`parts_list`·`part_search`·`part_compare`·`part_extreme`·`part_origin`과 `part_mates` 개관을 `■ 와셔`·`■ 볼트` 분류별 섹션으로, S13 검토·문서 현황: `review_queue`·`review_detail`·`review_outcome`·`documents`·`document_status`·`work_summary`·`review_activity`, S14 통계·온톨로지·기타: `part_stats`·`supplier_stats`·`class_tree`·`ontology_schema`·`ontology_versions`·`ontology_proposals`·`ontology_rules`·`ontology_search`·`ontology_relations`·`site_guide`. 바로 이동하는 답('보여줘')은 양식을 쓰지 않고 기존 한두 줄 요약이다. 웹은 `■ ` 줄을 굵은 제목으로 그린다(10절). 설계·지침: [S9](changes/KAN-130-S9-form.md)(양식 문법 3절, 근거 규칙 4절, 시험 5절, 기준 양식 `part_mates` 6절). 코드: [`chat/form.py`](../src/registry/chat/form.py)·[`chat/skills/formtools.py`](../src/registry/chat/skills/formtools.py)·[`chat/answering.py`](../src/registry/chat/answering.py)의 `form_answer`·[`chat/service.py`](../src/registry/chat/service.py)의 `pick_headline`·시험 도우미 `tests/form_util.py`.
> 13. **계열이 여럿인 상위 분류와 이름 풀이(S10).** "M8 규격을 가지는 체결부품 보여줘"처럼 공백 없는 이름('체결부품'은 클래스 이름 '체결 부품')·부분 이름('부품')이 클래스로 풀리지 않던 것을 고쳤다. `common.match_text`는 코드 정확 → 대소문자 무시 코드 → 이름 → 공백까지 무시한 코드·이름의 4단계이고, `pick_class`는 일치가 없으면 `classfamily.match_family`로 이름에 입력을 포함한 최상위 일치 클래스를 찾는다(하나면 그것, 여럿이면 후보 표로 되묻기). `match_property`가 속성 이름을 푼다('규격' → '나사 규격'). 계열(Bolt·Nut·Washer)이 둘 이상인 분류에서 `part_search`·`parts_list`는 사실 "계열별 일치 부품 수"·"계열별 등록 부품 수"를, `part_stats`는 조건이 있는 개수에 "계열별 등록 부품 수"를 더하고, 조건의 속성을 쓸 수 없는 계열은 "이 조건을 쓸 수 없어 제외한 분류"로 알린다(`skills/family_scope.py`, 계열별 `search_parts size=1`, 읽기 통로 함수는 늘지 않았다). 서버 검색은 이미 상위 분류를 처리했고 막힌 곳은 클래스 이름 풀이뿐이었다. 계획 프롬프트는 바뀌지 않았다. [S10](changes/KAN-130-S10-family.md), [`chat/skills/common.py`](../src/registry/chat/skills/common.py)·[`chat/skills/family_scope.py`](../src/registry/chat/skills/family_scope.py).
> 14. **모든 화면 '보여줘' 이동(S11).** 사용자 요구 "모든 페이지에 대해 '보여줘'는 해당 화면으로 이동"에 따라 S4의 `RELATED_LINK_SKILLS`(스킬 이름으로 이동을 막는 목록)를 없앴다. 이동 판단은 스킬 이름이 아니라 결과의 `SkillResult.exact_link`(링크가 물은 내역을 화면이 정확히 보이는가)이고 **스킬이 질문 유형에 따라 정한다**(6절 5단계의 표). 링크를 낸 결과가 모두 `exact_link=True`일 때만 이동 후보이고, 하나라도 False면 되묻지도 않고 답 + 버튼만 둔다(예전에는 대상이 둘 이상이면 정확성과 무관하게 되물었다). 그 결과 `ChatScreen` 11개 화면(`upload`·`review_queue`·`review`·`documents`·`document_split`·`parts`·`part`·`ontology_versions`·`ontology_version`·`ontology_proposals`·`ontology_proposal`)이 모두 이동 가능하다("스키마 구조 보여줘" → 현재 버전 상세, "클래스 계층 보여줘" → 부품 목록, 0건인 제안 목록도 그 (비어 있는) 목록으로). 서버 URL 문자열은 계속 쓰지 않고 허용 표·query 키는 그대로다. **실패 화면(`/documents/:docId/failure`)과 버전 비교 화면(`/ontology/versions/:base/diff/:target`)은 `ChatScreen`에 없어 이동하지 못하며 계약 변경 승인이 필요하다**(질문이 오면 답만 한다). 웹 `lib/paths.ts`는 11개 화면 경로를 이미 만들어 바뀌지 않았다(시험 `chatScreens.test.tsx`). [S11](changes/KAN-130-S11-nav.md)(화면×질문 점검표 2절, 스킬별 `exact_link` 3절), [`chat/service.py`](../src/registry/chat/service.py)의 `navigation_links`·[`chat/skills/links.py`](../src/registry/chat/skills/links.py)·시험 `tests/unit/test_chat_screens_nav.py`.
> 15. **에이전트 판정·사유 필터와 검토 사유 정리(S13).** `review_queue`에 인자 `agent`(`agent_approved`·`needs_human`)와 `agent_reason`(검토 에이전트가 사람 검토로 넘긴 사유)이 열렸다. `agent_reason`은 사유 코드나 문구(공백 무시·일부 포함)로 받아 코드가 `registry.agent_review.AGENT_REASONS`(코드 → 짧은 이름, 9개)를 읽어 코드·문구로 푼다(예: `suspected_only` = '확정 중복 없이 의심 중복만 있음'). 알 수 없는 사유는 `empty`로 알려진 사유 목록을 말한다. 양식은 `■ 에이전트 판정`(판정별·사유별 건수)을 더하고 건마다 `검토 사유`(에이전트 사유 라벨 + 대표 이슈 라벨·등급)를 보이며, `review_detail`은 `■ 에이전트 판정`(판정·사유·근거·연결할 기존 품번)과 `■ 검토 사유`(대표 이슈·등급·건수)를 낸다. 서버 값(`agent_assessment`·`review_reasons`)을 그대로 옮기고 챗봇이 새로 판단하지 않는다. 에이전트 필터는 화면 주소로 표현되지 않아 코드가 행마다 거르므로 맞는 건이 여럿이면 `exact_link=False`(답 + 버튼, 바로 이동하지 않음)이고 한 건이면 그 검토 건 상세다. 읽기 통로·계약은 바뀌지 않았다. [`chat/skills/progress.py`](../src/registry/chat/skills/progress.py)·[`agent_review.py`](../src/registry/agent_review.py), 평가 `kan130_agent.yaml`(S13은 별도 변경 문서 없음, 지침은 [S9](changes/KAN-130-S9-form.md)).
> 16. **온톨로지 제안 대상 찾기와 검토 건 이동(S14).** `ontology_proposals`에 인자 `target`(대상 클래스 코드·이름)과 `screen`(`review` 기본·`proposal`)이 열렸다. `target`을 주면 상태 기본 필터(판단할 것만)를 풀어 **모든 상태에서** 제안을 찾고(`status`도 주면 그 상태만), 제안 목록을 `filter_scan_rows`까지 쪽으로 넘기며 코드가 거른다(코드 정확 → 라벨 정확 → 부분 일치, 공백 무시·대소문자 무시; 새 읽기 함수 없음). 한 건이면 `screen`이 고른 화면 하나로 이동 링크를 낸다: 기본 `review`는 **제안을 낸 검토 건 화면(rv)**, `proposal`은 제안 그래프 화면이고 검토 건 링크는 읽기 통로로 존재를 확인한 값만이다(읽지 못하면 제안 화면 버튼으로 바꾸고 바로 이동하지 않는다). 여럿이면 후보 표와 함께 `ambiguous`, 없으면 지금 제안의 대상 클래스 목록과 `empty`다. 양식은 `■ 온톨로지 제안`·`■ 제안 규모`(클래스·속성·개념·표기 수, 검사 오류·경고)·`■ 연결된 검토 건`·`■ 마지막 판단`이다. **제안 문장(대상 이름·라벨)은 화면에 보이는 답에만 쓰고 대화 기록(sessionStorage)에는 저장하지 않는다**(원칙 16, 웹 `chatHistory.ts`가 `ontology_proposals`를 쓴 답을 고정 문구로 바꾼다). [`chat/skills/ontology_proposal_find.py`](../src/registry/chat/skills/ontology_proposal_find.py)·[`chat/skills/ontology.py`](../src/registry/chat/skills/ontology.py), 평가 `kan130_proposals.yaml`.
> 17. **스키마 화면 탭 `?tab=`(S14).** S11이 "스키마 구조 보여줘"를 버전 상세로 보냈지만 `VersionPage`가 항상 '요약' 탭으로 열어 스키마 탭을 한 번 더 눌러야 했다. 이제 서버가 `ontology_version` 링크 query에 `tab`을 싣고(허용 값은 `chat/skills/links.py`의 `VERSION_TABS` = `summary`·`schema`, `ontology_schema`는 `schema`), 웹 `VersionPage`가 주소의 `?tab=`을 처음 탭으로 읽는다(`pages/ontology/common.tsx`의 `versionTabOf`·`VERSION_TAB_LABELS`; 주소에 없거나 모르는 값이면 요약). 허용 표 `QUERY_RULES`에 `ontology_version: {tab}`이 더해졌고 `chatTargetPath`가 상세 화면에도 허용된 query를 붙인다. 계약 변경은 없다(키·값이 기존 query 규칙 안이다). 이로써 3절의 "화면 코드는 바뀌지 않았다"는 이 한 화면에서만 예외다. [S11](changes/KAN-130-S11-nav.md) 7절이 '하지 않았다'고 적은 것을 이 변경이 닫았다. 시험 `web/src/test/versionTab.test.tsx`.
> 18. **새 설정 키·프롬프트·평가 문항(S9~S14 요약).** 설정(`chat_settings.yaml`, 4절): `call.answer_detail_max_chars`(2400, 범위 200~3000, 웹 대화 기록 답 한 건 4000자 안에 머리말·안내 줄이 들어가도록), `skills.mates_overview_specs`(3)·`mates_overview_items`(3, 둘 다 `mates_max_shown` 이하). 프롬프트: `chat_plan` 1.13.0·`chat_answer` 1.4.0·`chat_talk` 1.3.0(`versions.lock`이 잠근다). 프롬프트 크기: 카탈로그 29,534자(상한 30,000자)·계획 프롬프트 41,975자(상한 42,000자)로 여유가 거의 없어 다음 스킬·인자는 설명을 줄여야 한다. 평가 문항 새 파일 넷(`data/chat/eval/`, `eval/chat_eval.py`의 `CASE_FILES`): `kan130_screens.yaml`(21)·`kan130_family.yaml`(5)·`kan130_agent.yaml`(3)·`kan130_proposals.yaml`(2)(11절). 실제 LLM 평가는 돌리지 않았다.

- 상태: **구현 기준 문서.** 결정은 [개정 결정](changes/KAN-110-chatbot-decisions.md)(K1~K14)과 DECISIONS D33가 정했고, 이 문서는 그 결정을 구현 가능한 계약·구조로 옮긴다.
- 이 문서와 [개정 결정](changes/KAN-110-chatbot-decisions.md)이 다르면 **이 문서가 우선**한다. 그다음 [C0 설계안](changes/KAN-110-chatbot-contract-security.md)의 §3 신뢰 경계, §8 프롬프트 경계, §9 LangSmith, §11 오류 계약, §12 위협과 시험을 따른다.
- 기준 PRD(`PRD.md`)의 파이프라인 규칙은 바뀌지 않는다. 챗봇은 파이프라인 그래프 밖의 읽기 전용 서비스다.
- 앵커: #chat-scope(범위) · #chat-contract(계약) · #chat-settings(설정) · #chat-skills(스킬) · #chat-service(서비스 흐름) · #chat-executor(실행) · #chat-api(API) · #chat-web(웹) · #chat-trace(추적) · #chat-tests(시험) · #chat-owners(구현 분담)

## 1. 범위 {#chat-scope}

- 하는 일: 사이트 안내, DB·온톨로지·진행 현황 조회, 검토 대기 정리, 지금 보는 화면의 대상에 대한 질문(KAN-130), 화면 이동 안내(버튼, "보여줘"·"열어줘"처럼 이동 요청이면 바로 이동).
- 하지 않는 일: DB 쓰기(승인·반려·수정·업로드·분할 확인), 자유 Cypher, 날씨, 가짜 데이터, 서버 대화 저장, 스트리밍, 화면에서 모델 선택.
- 이번 구현에서 **계약 버전은 "5"를 유지**한다. 새 엔드포인트와 새 모델만 더하는 하위 호환 추가이고(CR-013과 같은 방식), 기존 모델·예시가 바뀌지 않는다. KAN-130이 더한 `ChatAskIn.context`도 선택 필드 하나를 더하는 하위 호환 추가라 버전은 "5" 그대로다. (개정 결정의 "5 → 6"을 이 결정으로 대체한다.)
- 권한·인증은 마지막 단계(U7)로 보류한다. 챗봇은 **기본 켜짐**이고(`enabled`는 끄는 스위치) 기존 화면이 보여 주는 정보 이상을 새로 만들지 않는다.
- 새 의존성은 추가하지 않는다.

## 2. 패키지 구조

```text
src/registry/chat/
  __init__.py
  errors.py            # ChatDisabled, ChatBusy, ChatTimeout, ChatSourceError, SkillArgsInvalid
  settings.py          # ChatSettings(Pydantic) + load_chat_settings()
  source.py            # ChatReadSource Protocol + 읽기 반환 dataclass(ValueCount, PartValueCounts, SupplierPartCount)
  activity_types.py    # 작업 내역 읽기 반환 dataclass(ReviewActionItem, ReviewActionPage). 계약 모델이 아니라 챗봇 내부 값(KAN-130 S2)
  context.py           # 화면 컨텍스트: resolve_context(존재 확인), CONTEXT_BINDINGS(화면 종류 → 스킬·인자), 근거 없는 id 검사(KAN-130 S3)
  skills/
    __init__.py        # build_default_registry(source_data) → SkillRegistry
    base.py            # SkillSpec, SkillContext, SkillResult, Skill, SkillGuard, make_source()
    registry.py        # SkillRegistry
    guide.py           # site_guide
    parts.py           # class_tree, parts_list, part_detail, part_search
    part_insight.py    # part_compare(부품 2개 이상 비교), part_origin(부품 출처·이력·속성별 근거 종류)
    part_stats.py      # part_stats(개수·속성 값별 분포)
    part_extreme.py    # part_extreme(한 클래스 안의 수치 속성 극값 부품, KAN-130 S5)
    part_mates.py      # part_mates(기준 부품과 맞물리는 짝 부품. 짝 규칙은 스키마 뷰 rules[].spec_json에서 읽는다, KAN-130 S7)
    supplier_stats.py  # supplier_stats(협력사별 연결 부품 수, 개수만, KAN-130 S1)
    ontology.py        # ontology_schema, ontology_versions, ontology_proposals
    ontology_search.py # ontology_search(용어 하나로 클래스·속성·개념 찾기. 색인 도우미를 ontology_rules와 함께 쓴다)
    ontology_rules.py  # ontology_rules(클래스 하나의 필수 속성·허용 값·허용 범위·규칙)
    ontology_graph.py  # 온톨로지 관계 그래프(순수 함수): 스키마 뷰에서 노드·간선을 만들고 이웃 확장·최단 경로를 계산한다. 확장 지점 EDGE_EXTRACTORS·RELATION_TYPE_LIST(KAN-118)
    ontology_relations.py # ontology_relations(관계를 따라가며 연결 찾기: 이웃 모드·경로 모드·등록 부품 인스턴스 연결)
    progress.py        # review_queue, review_detail, documents, document_status
    outcome.py         # review_outcome(검토 건 하나의 결과·반려 사유, KAN-130 S3)
    classfamily.py     # 클래스 묶음 해석(순수 함수): 용어 하나가 가리키는 클래스를 모두 모은다(KAN-118)
    summary.py         # work_summary(클래스 하나·묶음의 처리 현황 정리: 검토 대기 건수·문서 처리 상태·등록 부품 수)
    links.py           # 이동 링크의 화면 조건(ChatLinkTarget.query) 허용 목록·조립(KAN-118, 화면 확장 KAN-130 S4)
    activity.py        # review_activity (작업 내역: 결정 이력을 기간·검토자·행동·결과로)
    when.py            # 날짜 조건 스킬의 공통 도구(PeriodArgs, 문서 목록 훑기)
    navigate.py        # open_screen (화면 하나로 이동하는 링크를 정확히 하나 만든다. ref 없는 ontology_version은 현재 버전). 이동 가능 여부는 스킬 이름이 아니라 SkillResult.exact_link가 정한다(RELATED_LINK_SKILLS는 KAN-130 S11에서 없앴다)
    family_scope.py    # 계열이 여럿인 상위 분류(체결 부품 등)의 계열별 건수와 조건을 쓸 수 없는 계열(KAN-130 S10)
    formtools.py       # 통계·온톨로지·안내 스킬의 상세 양식이 함께 쓰는 계산 도우미(cut_facts·compact·percent_*, LIST_ITEMS_MAX). 문법은 chat/form.py(KAN-130 S14)
    ontology_proposal_find.py # ontology_proposals의 target 모드: 대상 클래스로 제안을 찾아 검토 건·제안 화면 링크와 양식을 만든다(KAN-130 S14)
  guide_data.py        # data/chat/site_guide.yaml 로더(사람이 검토한 안내)
  planning.py          # ChatPlan 스키마, 계획 호출·검증·재시도
  answering.py         # ChatAnswerDraft 스키마, 답 호출, 코드 문장(fallback), 상세 양식 답 조립(form_answer, KAN-130 S9)
  form.py              # 상세 양식 문법 순수 함수: ■ 제목 섹션·항목·글머리·줄임·한도(fit_blocks)(KAN-130 S9)
  verify.py            # 답 문장의 값 대조(순수 함수)
  korean.py            # 이름·번호 뒤 조사 고르기(예요/이에요, 은/는, 을/를. 받침으로 정한다)
  period.py            # 날짜 범위 해석(순수 함수): period·date_from·date_to → 현지 날짜 경계의 UTC 범위, 현지 시각 표시, <today> 원소(KAN-118)
  llm.py               # 챗봇 전용 모델 팩토리, 호출 config(tags)
  tracing.py           # 마스킹(순수 함수) + LangSmith 연결
  service.py           # ChatService.ask(ChatAskIn) → ChatAskOut
  factory.py           # build_chat_service(...)
  executor.py          # ChatExecutor(전용 스레드 풀)
  demo_llm.py          # 데모 백엔드용 결정적 가짜 LLM
src/registry/api/chat_source.py   # ChatReadSource 구현(ApiServices 위임)
src/registry/review_activity.py   # 작업 내역 조립(activity_page): 운영 DB의 결정 이력을 기간·검토자·행동·결과로. 결과는 결정 이력(A-20)과 같은 함수로 유도한다(KAN-130 S2)
src/registry/api/routes_chat.py   # POST /api/v1/chat/ask
src/registry/llm/prompts/chat_plan.md, chat_answer.md
chat_settings.yaml                 # 저장소 루트(settings.yaml 옆)
data/chat/site_guide.yaml          # 안내 데이터(사람이 검토)
data/chat/eval/*.yaml              # 평가 문항
eval/chat_eval.py                  # 실제 LLM 평가 스크립트(사용자 실행)
web/src/components/chat/*(chatContext.ts 포함), web/src/lib/chatHistory.ts, web/src/lib/paths.ts(보강), web/src/api/client.ts(보강)
```

import 경계: `chat/`은 `neo4j`, `sqlalchemy`, `registry.api`, `registry.nodes`, `registry.proposals.apply|synced|service`, `registry.ontology.loader`를 import하지 않는다. 계약 모델은 `registry.contracts`에서 가져온다. `api/chat_source.py`만 `registry.api.requests·views`를 쓴다.

## 3. 계약 {#chat-contract}

`src/registry/contracts.py`에 아래를 추가한다(기존 `ContractModel` 사용, 이름은 이 표기 그대로). `REQUEST_MODELS`에 `ChatAskIn`, `RESPONSE_MODELS`에 `ChatAskOut`을 넣고, `contract_examples.py`에 변형별 예시를 더한다(`ChatAskIn.first`, `ChatAskIn.follow_up`, `ChatAskIn.with_context`(KAN-130), `ChatAskOut.found`, `.empty`, `.unsupported`, `.ambiguous`, `.error`, `.navigate`).

```python
# --- 챗봇(KAN-110, D33). 계약 버전 "5" 유지(새 모델만 더하는 하위 호환 추가) ---
CHAT_QUESTION_MAX = 300
CHAT_HISTORY_TURNS_MAX = 3
CHAT_SKILLS_MAX = 5            # 한 질문에 부르는 스킬 수의 계약상 최댓값. 실제 값은 chat_settings.yaml
CHAT_REFERENCES_MAX = 50
CHAT_QUERY_KEYS_MAX = 4        # ChatLinkTarget.query의 키 수 상한
CHAT_QUERY_KEY_PATTERN = r"^[a-z_]{1,16}$"           # query 키: 소문자·밑줄 1~16자
CHAT_QUERY_VALUE_MAX = 64
CHAT_QUERY_VALUE_PATTERN = r"^[A-Za-z0-9_.-]*$"      # query 값: 영숫자·밑줄·점·하이픈, 64자 이하(공백·한글·&·=·/·# 불가)

ChatSourceKind = Literal[
    "registry_state",    # 검토·문서·작업 진행 상태
    "part_master",       # 등록 부품
    "ontology",          # 클래스·속성·개념·버전·제안
    "human_guide",       # 사람이 검토한 사용 안내
    "system_policy",     # 코드가 정한 문장(범위 밖·모호·오류·0건)
    "external_service",  # 나중의 협력사 가격 등. 이번에는 쓰지 않는다
]
ChatEnvironment = Literal["development", "evaluation", "production"]
ChatVerification = Literal["server_authoritative", "human_reviewed"]
ChatOutcome = Literal["found", "empty", "unsupported", "ambiguous", "error"]
ChatScreen = Literal[
    "upload",  # 메인(처음) 화면. 웹 경로 /upload (KAN-118에서 더한 하위 호환 추가. 계약 버전 "5" 유지)
    "review_queue", "review", "documents", "document_split",
    "parts", "part", "ontology_versions", "ontology_version",
    "ontology_proposals", "ontology_proposal",
]
ChatReferenceKind = Literal["part", "review", "document", "proposal", "ontology_version"]
# NON_PRODUCTION_DATA는 예약(미사용)이다: 사용자 요구 11/10으로 개발·평가 환경 경고를 더 이상 만들지 않는다.
# 웹 생성 타입(contract.gen.ts)이 깨지지 않게 값만 남긴다. 실제로 내는 경고는 TRUNCATED_RESULT·PARTIAL_FAILURE·STALE_GUIDE다.
ChatWarningCode = Literal["NON_PRODUCTION_DATA", "TRUNCATED_RESULT", "PARTIAL_FAILURE", "STALE_GUIDE"]
ChatScalar = str | int | float | bool | None


class ChatSource(ContractModel):
    source_id: str          # 서버 코드가 만든다: f"{kind}:{reference}". LLM 문자열을 쓰지 않는다
    kind: ChatSourceKind
    environment: ChatEnvironment
    verification: ChatVerification
    label: str              # 화면 배지 문구. 예 "검토 대기(운영 DB)"
    observed_at: str | None # ISO 8601. 정적 안내·정책이면 null
    reference: str | None   # 조회 종류·안내 항목 id 등 서버가 만든 식별자


class ChatCell(ContractModel):
    value: ChatScalar
    source_ids: list[str] = Field(min_length=1)


class ChatFact(ContractModel):
    label: str
    value: ChatCell


class ChatTable(ContractModel):
    title: str
    columns: list[str]
    rows: list[dict[str, ChatCell]]
    truncated: bool


class ChatReference(ContractModel):
    kind: ChatReferenceKind
    value: str              # ULID(review_id·doc_id)·part_no·proposal_id·ontology version. 표시 번호 금지(원칙 13)


class ChatLinkTarget(ContractModel):
    screen: ChatScreen
    id: str | None = None   # 목록 화면이면 null
    # 목록 화면에 걸 조건(KAN-118, 하위 호환 추가). 없으면 null. 서버 값이라도 웹이 다시 검증한다(아래 규칙)
    query: dict[ChatQueryKey, ChatQueryValue] | None = Field(default=None, max_length=CHAT_QUERY_KEYS_MAX)


class ChatLink(ContractModel):
    label: str
    target: ChatLinkTarget


class ChatWarning(ContractModel):
    code: ChatWarningCode
    message: str


class ChatTurnIn(ContractModel):
    question: str = Field(min_length=1, max_length=CHAT_QUESTION_MAX)
    skill_ids: list[str] = Field(default_factory=list, max_length=CHAT_SKILLS_MAX)
    references: list[ChatReference] = Field(default_factory=list, max_length=CHAT_REFERENCES_MAX)


# 화면 컨텍스트(KAN-130, 하위 호환 추가. 계약 버전 "5" 유지). 웹이 현재 경로에서 뽑아 질문과 함께 보내는 '지금 보고 있는 것'
CHAT_CONTEXT_ID_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"
ChatContextScreen = Literal["review", "document", "document_split", "part", "ontology_version", "ontology_proposal"]
CHAT_CONTEXT_FORMATS: dict[str, str] = {   # 화면 종류별 id 형식(정규식)
    "review": r"^(?:[0-9A-HJKMNP-TV-Z]{26}|rv-[0-9]{1,9})$",     # review_id(ULID) 또는 표시 번호
    "document": r"^(?:[0-9A-HJKMNP-TV-Z]{26}|doc-[0-9]{1,9})$",  # doc_id(ULID) 또는 표시 번호
    "document_split": r"^(?:[0-9A-HJKMNP-TV-Z]{26}|doc-[0-9]{1,9})$",
    "ontology_proposal": r"^[0-9A-HJKMNP-TV-Z]{26}$",            # proposal_id(ULID)
    "ontology_version": r"^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$",    # 온톨로지 버전(SEMVER)
    "part": CHAT_CONTEXT_ID_PATTERN,                              # 품번은 원래 표기라 문자 종류만 거른다
}


class ChatContextIn(ContractModel):
    screen: ChatContextScreen
    id: str = Field(min_length=1, max_length=CHAT_ID_MAX, pattern=CHAT_CONTEXT_ID_PATTERN)
    # @model_validator(mode="after"): id가 CHAT_CONTEXT_FORMATS[screen]과 맞아야 한다(아니면 요청이 422)


class ChatAskIn(ContractModel):
    question: str = Field(min_length=1, max_length=CHAT_QUESTION_MAX)
    history: list[ChatTurnIn] = Field(default_factory=list, max_length=CHAT_HISTORY_TURNS_MAX)
    context: ChatContextIn | None = None   # 지금 보고 있는 화면(선택, KAN-130). 없으면 null이고 옛 요청이 그대로 통과한다


class ChatAskOut(ContractModel):
    answer: str
    answer_source_ids: list[str] = Field(min_length=1)
    outcome: ChatOutcome
    skill_ids: list[str]
    facts: list[ChatFact]
    tables: list[ChatTable]
    references: list[ChatReference]
    links: list[ChatLink]              # 이동 버튼 후보
    navigate: ChatLinkTarget | None    # 있으면 웹이 바로 이동. links 안의 target 하나여야 한다
    sources: list[ChatSource] = Field(min_length=1)
    warnings: list[ChatWarning]
    environment: ChatEnvironment

    # @model_validator(mode="after"): (1) 모든 source_ids(answer·셀)가 sources에 있다
    # (2) 표 각 행의 키 집합 == columns (3) navigate가 있으면 links의 target 중 하나와 같다
    # (옛 규칙 (4) "environment != production이면 NON_PRODUCTION_DATA 경고 필수"는 11/10에 없앴다. environment 필드는 그대로 둔다)
```

`ChatLinkTarget.query` 규칙(KAN-118, 사용자 요구 11/10 "오류 해결 필요 건 보여줘가 조건 검색이 되지 않는다"): **계약 버전 "5"를 유지**한다(새 선택 필드 하나만 더하는 하위 호환 추가이고 옛 예시가 그대로 통과한다. 예시 `ChatAskOut.navigate_filtered`가 더해졌다).
- 키는 `^[a-z_]{1,16}$`, 값은 문자열 `^[A-Za-z0-9_.-]*$` 64자 이하, 키는 4개까지다. JSON Schema 패턴은 공백 클래스·유니코드 속성·전후방 탐색을 쓰지 않는다. `navigate`가 `links`의 target과 같다는 검사(위 validator (3))는 query까지 포함해 비교한다(query만 다르면 다른 target이다).
- 서버(`chat/skills/links.py`의 `SCREEN_QUERY_RULES`)가 화면마다 **싣을 수 있는 키·값의 허용 목록**을 한 곳에 둔다(KAN-130 S4에서 화면이 늘었다). 화면이 실제로 **이미 주소에서 읽는** 키만 있다(화면 코드는 바뀌지 않았다. 단 스키마 버전 상세의 `tab`은 S14에서 `VersionPage`가 읽도록 고쳤다). 키 선언 순서가 곧 query의 키 순서다(같은 대상이 항상 같은 JSON). 허용 값 표는 웹 쪽 표(`web/src/lib/paths.ts`의 `QUERY_RULES`)와 같아야 하고 시험이 키·순서·값을 맞춰 본다.

  | 화면 | 키(허용 값) | 화면이 읽는 곳 |
  |---|---|---|
  | `review_queue` | `tab`(`QueueTab`)·`group`(`QueueGroup`)·`class`(클래스 코드 `^[A-Za-z0-9_]{1,64}$`)·`order`(`QueueOrder`: oldest·newest) | `pages/queue/query.ts`의 `parseQueueParams` (`order`는 KAN-130에서 `review_queue` 스킬 인자로 열렸다) |
  | `documents`(처리 현황) | `status`(보류 `needs_review`를 뺀 `DocStatus`) | `DocsView.tsx` |
  | `parts`(등록 부품) | `class`(클래스 코드 패턴)·`q`(품번·규격 검색어 `^[A-Za-z0-9_.-]{1,64}$`, 한글·공백 불가) (신규) | `PartsPage.tsx` |
  | `ontology_proposals` | `status`(`draft`·`invalid`·`accepted`·`declined`, 화면 상태 칩에 있는 값만) (신규) | `ProposalsPage.tsx` 상태 칩 |
  | `ontology_versions`(스키마 버전 목록) | 없음(화면에 필터가 없다) | - |
  | `ontology_version`(스키마 버전 상세, id와 함께) | `tab`(`summary`·`schema`, `VERSION_TABS`) (KAN-130 S14) | `VersionPage.tsx`가 주소의 `?tab=`을 처음 탭으로 읽는다(없거나 모르는 값이면 요약). `ontology_schema`는 `schema`를 싣는다 |

  등록 부품의 속성 조건(화면의 `c.<속성>` 키)은 query 키 규칙(`^[a-z_]{1,16}$`)에 맞지 않아 싣지 못한다(계약 변경이 필요해 승인 대기, [개정 결정](changes/KAN-110-chatbot-decisions.md) §12). 등록 부품 목록에는 화면에 정렬이 없어 정렬은 싣지 않는다.
- 링크는 스킬이 적용한 조건이 **전부** 주소 매개변수로 표현될 때만 query를 싣는다. 하나라도 표현하지 못하면(제안 상태·중복 후보·차단 오류·저장분·파일명·날짜·묶음 여럿처럼 코드가 행마다 거른 조건) **query 없는 목록 링크**만 낸다(일부만 실으면 화면이 답보다 넓은 결과를 보인다). 허용 목록에 없는 키·값이 있으면 query를 만들지 않는다.

규칙:
- 요청·응답에 모델 이름, 프롬프트, LLM 원문, Cypher, 원시 JSON, 응답 시간·비용을 싣지 않는다.
- `ChatAskIn.history`는 질문과 서버가 발행한 참조값만 받는다. 앞 답 문장·임의 params를 받지 않는다. 참조값은 사용할 때 다시 조회·검사한다.
- `ChatAskIn.context`(KAN-130 S3, 선택): 웹이 현재 경로에서 뽑은 화면 종류와 id다. **사용자 입력과 같은 신뢰 수준의 데이터**라 서버가 id를 믿지 않고 읽기 통로로 존재를 확인한 값만 계획에 쓴다(6절). `screen`은 닫힌 목록(`review`·`document`·`document_split`·`part`·`ontology_version`·`ontology_proposal`)이고 `id`는 문자 종류·64자와 화면 종류별 형식(`CHAT_CONTEXT_FORMATS`)을 검사한다. 형식에 맞지 않으면 422다. 새 선택 필드 하나만 더하는 하위 호환 추가라 **계약 버전 "5"를 유지**하고 옛 요청·예시가 그대로 통과한다(예시 `ChatAskIn.with_context`). 응답(`ChatAskOut`)은 바뀌지 않는다(서버가 확인한 표시 번호를 되돌리려면 필드 추가가 필요해 하지 않았다).
- 경로의 식별자는 `review_id`·`doc_id`(ULID)다. 표시 번호(rv-0001, doc_no)를 키·경로에 쓰지 않는다. 화면 컨텍스트의 `id`는 표시 번호도 받지만 서버가 `resolve_review`·`resolve_document`로 ULID로 바꿔 확인할 뿐 키로 쓰지 않는다.
- 요청 본문 상한은 `settings.yaml api.body_limit.routes`에 `POST /api/v1/chat/ask` 32768을 더한다. `ChatAskIn` 최대 크기(`context` 포함)를 계산해 이 행 이하임을 확인하는 시험을 둔다(`test_deployed_search_row_covers_the_schema_bounds` 방식).

## 4. 설정 {#chat-settings}

`chat_settings.yaml`(저장소 루트)과 `registry/chat/settings.py`의 `ChatSettings`/`load_chat_settings(environ=None, path=CHAT_SETTINGS_PATH)`. `config.Settings`와 합치지 않는다(기존 `load_settings` 호출에 영향 없음). 모든 섹션 모델은 `frozen=True, extra="forbid"`이고 숫자는 `strict=True`와 범위로 검증한다. 환경변수 `CHAT_LLM_MODEL`(기본 `openai:gpt-6-luna`)은 로더가 `environ`에서 읽는다(`.env`는 `config`와 같은 방식으로 `load_dotenv(override=False)`).

```yaml
# 챗봇(KAN-110, D33) 처음 정한 값이다. 운영하며 평가 결과로 조정한다.
agent_name: 마놀리            # 챗봇 에이전트 이름(1~20자, 줄바꿈·제어 문자 금지). 인사·자기소개·프롬프트({agent_name})가 읽는다. 웹 상수(chatBrand.ts)와 같아야 한다(시험이 맞춰 본다)
timezone: Asia/Seoul          # 날짜 질문("어제"·"지난주")의 현지 날짜 경계. IANA 시간대 이름(ZoneInfo로 검증). 서버 시각은 UTC이고 이 시간대의 0시를 경계로 비교한다
enabled: true                 # 끄는 스위치. 기본 켜짐
environment: development      # development | evaluation | production. 운영 배포에서 production으로 바꾼다
model:
  reasoning_effort: low       # low | medium | high | xhigh 만 허용
  request_timeout_seconds: 20
call:
  max_skills_per_question: 5  # 계약 CHAT_SKILLS_MAX 이하
  plan_retries: 1             # 계획 검증 실패 시 오류를 붙여 다시 묻는 횟수
  max_chain_parts: 3          # 호출 잇기에서 앞 호출이 찾은 부품(동률 포함) 가운데 뒤 호출을 부를 품번의 수 상한. 넘으면 앞쪽만 쓰고 알린다
  answer_max_chars: 800
  answer_preview_rows: 5      # 답 문장이 표에서 첫 열 값을 미리 보여 주는 행 수(나머지는 '외 N건')
  answer_preview_facts: 4     # 답 문장이 나열하는 사실의 수(나머지는 '외 N개 항목')
  navigate_preview_facts: 1   # 바로 이동하는 답('보여줘')이 나열하는 사실의 수. 이동한 화면이 상세를 보이므로 한두 줄로 줄인다(KAN-130)
  navigate_preview_rows: 3    # 바로 이동하는 답이 표에서 첫 열 값을 미리 보여 주는 행 수(나머지는 '외 N건')(KAN-130)
  answer_detail_max_chars: 2400  # 코드가 조립하는 상세 양식(SkillResult.detail)의 글자 수 상한(블록 사이 빈 줄 포함). 넘으면 뒤쪽 블록을 통째로 빼고 '나머지는 화면에서 확인해 주세요' 한 줄을 붙인다. 범위 200~3000(웹 대화 기록의 답 길이 상한 4000자 안에 머리말·안내 줄까지 들어가게)(KAN-130 S9)
  suggestion_count: 3         # 범위 밖·모호·인사 답이 보여 주는 예시 질문 수(스킬 등록 순서에서 앞쪽부터, 질문과 겹치면 건너뜀)
executor:
  max_concurrency: 4          # 동시에 처리하는 질문 수(전용 스레드 풀 크기)
  queue_size: 8               # 기다리는 질문 수. 넘으면 CHAT_BUSY
  question_timeout_seconds: 30
input:
  question_max_chars: 300     # 계약 CHAT_QUESTION_MAX 이하
  history_turns: 3            # 계약 CHAT_HISTORY_TURNS_MAX 이하
skills:
  default_max_rows: 20
  default_timeout_seconds: 5
  default_cache_ttl_seconds: 0
  filter_scan_rows: 400       # 조건을 코드로 걸러 낼 때(검토 대기·문서 목록의 날짜·파일명, 검토자 이름 목록) 읽는 행 수 상한. 넘으면 일부만 조회했다고 알린다
  history_scan_reviews: 1000  # review_activity가 결과(outcome) 조건을 가리려고 따져 보는 결정 건수 상한(최신 결정부터). outcome 조건이 없으면 쓰이지 않는다. 넘으면 최신 N건 안에서만 찾았다고 알린다(KAN-130 S2. 키 이름은 유지, 뜻은 '검토 건 수'에서 '결정 건수'로, 기본값 200 → 1000)
  relation_max_depth: 5       # ontology_relations가 관계를 따라가는 단계 수 상한. 질문이 더 깊게 요청해도 이 값으로 줄인다(데모의 SUS304 → 육각볼트가 4걸음이라 5로 둔다)
  relation_max_nodes: 500     # ontology_relations가 한 번에 훑는 항목(노드) 수 상한. 넘으면 탐색을 멈추고 한도에 닿았다고 알린다
  compare_max_parts: 6        # part_compare가 한 번에 견주는 품번 수 상한(2개 이상). 넘으면 한 번에 N개까지라고 알리고 읽지 않는다(KAN-130 S1)
  batch_max_parts: 20         # 부품 일괄 읽기(parts_batch) 한 번에 읽는 품번 수 상한. compare_max_parts 이상이어야 한다(KAN-130 S1)
  extreme_max_limit: 10       # part_extreme이 한 번에 찾는 부품 수(상위 N개) 상한. 넘으면 N개까지라고 알리고 읽지 않는다(KAN-130 S5)
  mates_scan_parts: 100       # part_mates가 상대 분류(너트·와셔)마다 짝인지 판정하려고 읽는 후보 부품 수 상한. 넘으면 앞쪽만 판정했다고 알린다(KAN-130 S7). 검색 한 쪽의 크기 상한(200) 이하
  mates_max_shown: 10         # part_mates가 상대 분류마다 보여 주는 맞는 부품 수 상한(인자 limit의 기본이자 최대). 스킬 인자 상한(50) 이하(KAN-130 S7)
  mates_overview_specs: 3     # part_mates 개관 모드(기준 부품 없이 "짝이 있을까?"를 물을 때)가 살펴보고 보여 주는 규격(blocking 값) 수 상한. 규격 하나마다 양쪽 분류의 부품을 읽어 판정하므로 읽기 횟수를 이 값으로 묶는다. mates_max_shown 이하(KAN-130 S9)
  mates_overview_items: 3     # 개관 모드가 규격 하나에서 분류마다 보여 주는 부품 수 상한(나머지는 '외 N건'). mates_max_shown 이하(KAN-130 S9)
  supplier_names: false       # supplier_stats가 협력사 이름을 보여 줄지(KAN-130). false면 협력사 코드만. 협력사 품번 값은 이 값과 상관없이 싣지 않는다(원칙 16)
  quote_max_chars: 200        # review_outcome이 사람이 적은 글(반려 메모)·문서에서 온 문장(실패 사유·파일명)을 사실에 싣는 글자 수 상한. 넘으면 자르고 …을 붙인다(KAN-130 S3)
tracing:
  enabled: true               # LANGSMITH_TRACING 환경변수가 꺼져 있으면 기록하지 않는다
  project: parts-registry-chat
  masked_keys: [supplier_part_no, source_text, raw_text, document_text]
```

`agent_name`(사용자 요구 11/10: "챗봇 에이전트의 이름은 마놀리")은 코드·프롬프트 본문에 박지 않고 이 설정에서만 읽는다(`ChatSettings.agent_name`, 1~20자, 줄바꿈·제어 문자·앞뒤 공백 거절). 서버 코드 문장(인사·범위 밖 안내)과 프롬프트 변수 `{agent_name}`, 데모 가짜 LLM의 답이 이 값을 쓰고, 웹은 같은 값을 `web/src/components/chat/chatBrand.ts`의 `CHAT_AGENT_NAME` 상수로 둔다(두 값이 같은지는 `tests/unit/test_chat_settings.py`가 `chatBrand.ts`를 읽어 맞춰 본다). 이름 뒤 조사(예요/이에요, 은/는)는 `chat/korean.py`가 받침으로 고른다.

`timezone`(사용자 요구 11/10: "업로드 일시에 대한 질문이 안 된다")은 "어제"·"지난주" 같은 날짜 질문의 경계를 정한다. 서버가 주는 시각은 UTC ISO 문자열이므로 코드(`chat/period.py`)가 **현지 날짜 0시를 UTC로 바꿔** 비교한다(날짜 계산을 LLM에 맡기지 않는다). `ChatSettings.timezone`은 `ZoneInfo`로 유효성을 검증하고(`tzdata`는 이미 설치돼 있다) 모르는 이름은 시작할 때 거절하며, `ChatSettings.zone`이 `ZoneInfo`를 준다. `skills.history_scan_reviews`(ge=1)는 KAN-130 S2 이후 작업 내역 스킬(`review_activity`)이 **결과(outcome) 조건을 가리려고** 최신 결정부터 따져 보는 결정 건수의 상한이다. 결과는 결정 이력(A-20)과 같은 함수로 유도하는 값이라 SQL로 거를 수 없어서 이 상한이 필요하고, outcome 조건이 없으면 기간·검토자·행동만 SQL로 걸러 쪽(OFFSET·LIMIT)으로 읽으므로 상한이 없다. `service.py`가 키 이름으로 `SkillContext`를 만들어서 이름은 그대로 두고 뜻만 바꿨다(이름 변경은 후속). `skills.relation_max_depth`·`skills.relation_max_nodes`(ge=1, 사용자 요구 11/10 "온톨로지를 참조해 관계를 추적한 답")는 관계 추적 스킬 `ontology_relations`가 따라가는 단계 수와 한 번에 훑는 항목 수의 상한이다. 깊이 상한은 질문이 더 깊게 요청해도 이 값으로 줄이고(줄였다는 사실을 답에 싣는다), 노드 상한에 닿으면 탐색을 멈추고 `TRUNCATED_RESULT`로 알린다. 5는 지금 온톨로지에서 가장 먼 의미 있는 경로(개념 SUS304 → 개념 체계 → 속성 → 클래스 → 하위 클래스, 4걸음)를 덮는 값이고, 온톨로지에 관계 정의가 늘어 더 먼 경로가 필요해지면 평가로 확인한 뒤 이 값만 바꾼다.

KAN-130이 더한 키(모두 필수 키이고 `ChatSkillsSettings`·`ChatCallSettings`가 범위를 검증한다): `skills.compare_max_parts`(2 이상, 스킬 인자 스키마 상한 `COMPARE_PARTS_SCHEMA_MAX`=20 이하)는 `part_compare`가 한 번에 견주는 품번 수의 상한이고, `skills.batch_max_parts`(2 이상)는 `parts_batch` 한 번에 읽는 품번 수로 `part_compare`가 이 수만큼씩 나눠 부른다. `skills.extreme_max_limit`(1 이상, 스킬 인자 스키마 상한 `EXTREME_LIMIT_SCHEMA_MAX`=100 이하)는 `part_extreme`의 상위 N 상한이다. `skills.mates_scan_parts`(1 이상, 검색 한 쪽의 크기 상한 `MATES_SCAN_SCHEMA_MAX`=200 이하)는 `part_mates`가 상대 분류마다 짝인지 판정하려고 읽는 후보 수이고, `skills.mates_max_shown`(1 이상, 스킬 인자 스키마 상한 `MATES_LIMIT_SCHEMA_MAX`=50 이하)은 분류마다 보여 주는 맞는 부품 수로 인자 `limit`의 기본이자 최대다(`SkillContext.mates_scan_parts`·`mates_max_shown`으로 전달). `skills.quote_max_chars`(1 이상)는 사람이 적은 글·문서에서 온 문장(반려 메모·실패 사유·파일명)을 사실에 싣는 글자 수 상한이다(`SkillContext.quote_max_chars`로 전달). `call.navigate_preview_facts`·`call.navigate_preview_rows`(각 1 이상)는 바로 이동하는 답을 한두 줄로 줄이는 미리 보기 수이고 서비스가 `answer_preview_*`와 작은 쪽을 쓴다(`_answer_settings`).

KAN-130 S9가 더한 키: `call.answer_detail_max_chars`(`ANSWER_DETAIL_MIN_CHARS`=200 이상 `ANSWER_DETAIL_MAX_CHARS`=3000 이하)는 코드가 조립하는 상세 양식(6절 4단계 양식 경로)의 글자 수 상한이다. 블록 사이 빈 줄까지 세고, 넘으면 `form.fit_blocks`가 뒤쪽 블록을 통째로 빼며 첫 블록은 남긴다. 처음 1800자였다가 실제 와셔·볼트 설명(약 70자)이면 '짝인 이유'가 뒤에서 잘릴 수 있어 2400자로 올렸다(11/11). 상한이 3000 이하인 까닭은 웹 대화 기록이 답 한 건을 4000자로 자르기 때문이다(`CHAT_STORE_MAX_TEXT`). `skills.mates_overview_specs`(1 이상)는 `part_mates` 개관 모드가 살펴보고 보여 주는 규격 수 상한이고, `skills.mates_overview_items`(1 이상)는 개관 모드가 분류마다 보여 주는 부품 수 상한이다(둘 다 스킬 인자 스키마 상한 `MATES_LIMIT_SCHEMA_MAX`=50 이하이고 `mates_max_shown` 이하여야 한다. `SkillContext.mates_overview_specs`·`mates_overview_items`로 전달).

교차 검증: `max_skills_per_question <= CHAT_SKILLS_MAX`, `question_max_chars <= CHAT_QUESTION_MAX`, `history_turns <= CHAT_HISTORY_TURNS_MAX`, `queue_size >= 0`, `batch_max_parts >= compare_max_parts`(KAN-130), `mates_overview_specs <= mates_max_shown`·`mates_overview_items <= mates_max_shown`(KAN-130 S9), `question_timeout_seconds > request_timeout_seconds` 아님(질문 제한 시간이 모델 요청 시간 이상이어야 한다). `.env.example`에 `CHAT_LLM_MODEL=openai:gpt-6-luna`를 더한다.

## 5. 읽기 Protocol과 스킬 기반 타입 {#chat-skills}

`registry/chat/source.py`(함수 24개: 기본 17개 + KAN-130이 더한 7개. 새 반환 타입 `ValueCount`·`PartValueCounts`·`SupplierPartCount`는 `contracts.py`가 아니라 이 파일의 frozen dataclass이고, 작업 내역 반환 `ReviewActionPage`는 `chat/activity_types.py`에 있다):

```python
class ChatReadSource(Protocol):
    """챗봇이 읽는 유일한 통로. 쓰기 함수가 없다. 못 찾으면 None, 저장소 장애는 ChatSourceError."""
    def resolve_review(self, ref: str) -> str | None: ...          # review_id(ULID) 또는 표시 번호(rv-0003) → review_id
    def resolve_document(self, ref: str) -> str | None: ...        # doc_id 또는 표시 번호 → doc_id
    def review_queue(self, query: ReviewQueueQuery) -> ReviewQueuePage: ...
    def review_detail(self, review_id: str) -> DraftView | None: ...
    def documents(self, *, status: str | None, plan_state: str | None, page: int, size: int) -> DocumentPage: ...
    def document(self, doc_id: str) -> DocumentView | None: ...
    def review_history(self, review_id: str) -> ReviewHistoryView | None: ...  # 검토 건 하나의 결정 이력(A-20, KAN-118). 못 찾으면 None
    def review_actions(self, *, since: datetime | None, until: datetime | None, reviewers: Sequence[str] | None,
                       action: str | None, outcome: str | None, page: int, size: int, scan_limit: int) -> ReviewActionPage: ...
    # KAN-130 S2. 검토 건 전체의 결정 이력을 기간(since 포함·until 미포함)·검토자(정확히 같은 이름들)·행동·결과로 최신순으로 읽는다.
    # outcome 조건이 있으면 최신 결정부터 scan_limit건까지 따져 보고 넘으면 complete=False
    def review_action_reviewers(self, *, limit: int) -> list[str]: ...    # KAN-130 S2. 결정을 남긴 검토자 이름(중복 없이 이름순). 이름 해석용
    def document_status_counts(self, *, class_code: str | None, unclassified: bool = False) -> dict[str, int]: ...
    # KAN-130 S2(K17). 검토 건을 상태별로 센다(상태 → 건수). class_code는 하위 클래스 포함. unclassified면 클래스가 아직 기록되지 않은 건만
    def split(self, doc_id: str) -> SplitProposalView | None: ...
    def parts(self, *, q: str | None, class_code: str | None, page: int, size: int) -> PartPage: ...
    def part(self, part_no: str) -> PartView | None: ...
    def search_parts(self, body: PartSearchIn) -> PartSearchPage: ...
    def search_properties(self, class_code: str) -> list[SearchPropertyView] | None: ...
    def classes(self) -> list[ClassNode]: ...
    def ontology_versions(self, *, page: int, size: int) -> OntologyVersionPage: ...
    def ontology_version(self, version: str) -> OntologyVersionView | None: ...
    def ontology_schema(self, version: str | None) -> OntologySchemaView | None: ...
    def ontology_proposals(self, *, statuses: list[str] | None, page: int, size: int) -> OntologyProposalPage: ...
    # ---- KAN-130 S1: 부품 읽기 통로 확장(모두 읽기 전용, 협력사 품번 값을 싣지 않는다)
    def part_value_counts(self, class_code: str, prop_key: str, criteria: Sequence[PartSearchCriterionIn]) -> PartValueCounts: ...
    # 클래스(하위 포함)의 부품을 속성 하나의 값으로 묶은 정확한 개수. 조건이 없으면 저장소가 한 번에 센다(Neo4j count·GROUP BY).
    # 조건이 있으면 search_parts와 같은 일치 판단으로 센다(후보가 part_search.max_scan을 넘으면 SEARCH_TOO_BROAD로 거절)
    def parts_batch(self, part_nos: Sequence[str]) -> dict[str, PartView]: ...   # 여러 품번의 PartView를 한 번에. 없는 품번은 키가 없다
    def review_created_parts(self, review_id: str) -> list[str] | None: ...      # 그 검토 건이 신규로 만든 부품의 품번. 검토 건이 없으면 None
    def supplier_part_counts(self) -> list[SupplierPartCount]: ...               # 협력사별 연결 부품 수(코드·이름·개수). 협력사 품번 값은 싣지 않는다
```

`registry/chat/skills/base.py`:

```python
class SkillSpec(BaseModel):                      # frozen
    skill_id: str                                # ^[a-z][a-z0-9_]*$, 등록부에서 유일
    description: str                             # 계획 LLM이 보는 설명(사람이 검토한 문장, 10~400자)
    suggestion: str                              # 사용자에게 보이는 짧은 예시 질문(필수, 1~28자). 예 "검토 대기 알려줘". 특정 데이터가 있다고 단정하지 않는 일반적인 문장
    input_schema: type[BaseModel]                # model_config extra="forbid" 필수
    data_kinds: tuple[ChatSourceKind, ...]
    max_rows: int | None = None                  # None이면 settings.skills.default_max_rows
    timeout_seconds: float | None = None
    cache_ttl_seconds: int | None = None         # 0이면 캐시 없음

@dataclass(frozen=True)
class SkillContext:
    source: ChatReadSource
    environment: ChatEnvironment
    max_rows: int
    now: Callable[[], datetime]                  # observed_at·날짜 질문의 '오늘'. 테스트에서 고정한다
    filter_scan_rows: int | None = None          # 조건을 코드로 걸러 낼 때 읽는 행 수 상한(settings.skills.filter_scan_rows)
    timezone: tzinfo = UTC                       # 날짜 경계·표시 시각의 시간대(settings.timezone, ZoneInfo). KAN-118
    preview_rows: int | None = None              # 사실 한 줄이 미리 보여 주는 행 수(settings.call.answer_preview_rows)
    preview_facts: int | None = None             # 사실 한 줄이 미리 보여 주는 항목 수(settings.call.answer_preview_facts)
    history_scan_reviews: int | None = None      # 결과(outcome) 조건을 가리려고 따져 보는 결정 건수 상한(settings.skills.history_scan_reviews)
    relation_max_depth: int | None = None        # 관계 추적의 단계 수 상한(settings.skills.relation_max_depth). None이면 요청한 깊이 그대로. KAN-118
    relation_max_nodes: int | None = None        # 관계 추적이 훑는 항목(노드) 수 상한(settings.skills.relation_max_nodes). None이면 스키마 전체
    compare_max_parts: int | None = None         # part_compare가 한 번에 견주는 품번 수 상한(settings.skills.compare_max_parts). None이면 max_rows. KAN-130
    batch_max_parts: int | None = None           # 부품 일괄 읽기 한 번에 읽는 품번 수 상한(settings.skills.batch_max_parts). None이면 max_rows. KAN-130
    extreme_max_limit: int | None = None         # part_extreme이 한 번에 찾는 부품 수 상한(settings.skills.extreme_max_limit). None이면 max_rows. KAN-130
    mates_scan_parts: int | None = None          # part_mates가 상대 분류마다 판정하려고 읽는 후보 부품 수 상한(settings.skills.mates_scan_parts). None이면 filter_scan_rows. KAN-130 S7
    mates_max_shown: int | None = None           # part_mates가 상대 분류마다 보여 주는 맞는 부품 수 상한(settings.skills.mates_max_shown). None이면 max_rows. KAN-130 S7
    mates_overview_specs: int | None = None      # part_mates 개관 모드가 살펴보고 보여 주는 규격 수 상한(settings.skills.mates_overview_specs). None이면 mates_max_shown. KAN-130 S9
    mates_overview_items: int | None = None      # 개관 모드가 규격 하나에서 분류마다 보여 주는 부품 수 상한(settings.skills.mates_overview_items). None이면 mates_max_shown. KAN-130 S9
    supplier_names: bool = False                 # supplier_stats가 협력사 이름을 싣는가(settings.skills.supplier_names). 기본은 코드만
    quote_max_chars: int | None = None           # 사람이 적은 글·문서에서 온 문장을 사실에 싣는 글자 수 상한(settings.skills.quote_max_chars). None이면 자르지 않는다. KAN-130

@dataclass(frozen=True)
class SkillResult:
    outcome: Literal["found", "empty", "ambiguous", "error"]
    facts: list[ChatFact] = field(default_factory=list)
    tables: list[ChatTable] = field(default_factory=list)
    references: list[ChatReference] = field(default_factory=list)
    links: list[ChatLink] = field(default_factory=list)     # 존재를 확인한 대상만
    sources: list[ChatSource] = field(default_factory=list)
    warnings: list[ChatWarning] = field(default_factory=list)
    reason: str | None = None                                # 사람이 읽는 짧은 사유(코드가 정한 문장)
    headline: str | None = None                              # found 코드 문장의 첫 줄(6절 4단계)
    detail: list[str] = field(default_factory=list)          # KAN-130 S9. 코드가 만든 상세 양식 블록(원소 하나 = `■ 제목` 섹션 하나). found일 때만 남는다. 있으면 서비스가 LLM 없이 headline + 블록으로 답을 조립한다(6절 4단계)
    exact_link: bool = True                                  # KAN-130 S4·S11. 링크가 물은 내역을 정확히 담는 화면인가. 스킬이 질문 유형에 따라 정한다. False면 링크는 버튼으로만 두고 바로 이동하지 않는다

class Skill(Protocol):
    spec: SkillSpec
    def run(self, args: BaseModel, ctx: SkillContext) -> SkillResult: ...

class SkillGuard(Protocol):                      # 이후 보안 검토 확장 지점
    def before(self, spec: SkillSpec, args: BaseModel) -> None: ...        # 거절하려면 예외
    def after(self, spec: SkillSpec, result: SkillResult) -> SkillResult: ...

def make_source(kind, reference, label, environment, verification, observed_at=None) -> ChatSource: ...
```

`SkillRegistry`: `register(skill)`(중복 id·`extra!="forbid"` 거절), `get(id)`, `ids()`, `catalog()`(계획 프롬프트용 `[{"skill_id","description","args_schema"(JSON Schema)}]`), `run(skill_id, raw_args_json, ctx, guards)`(인자를 `model_validate_json`으로 검증 → guards.before → run → 행 수 상한 적용·`TRUNCATED_RESULT` → guards.after). 기본 가드: 표 행 수를 `max_rows`로 자르고 `truncated=True`와 경고를 붙인다.

스킬 규칙(공통):
- 읽기 전용이다. `ChatReadSource` 외에 의존하지 않는다. 클래스·속성·개념 이름으로 분기하지 않는다(원칙 1). 매직 넘버는 `SkillContext`와 설정에서 받는다.
- 답에 쓸 수 있는 **모든 값은 `facts`/`tables`로 내보내고 모든 셀에 `source_ids`**를 붙인다. 개수·건수도 fact로 낸다(답 검증이 이 값만 허용한다). 상세 양식(`detail`)에 나오는 숫자·품번·날짜도 같은 결과의 `facts`·`tables`에 있어야 한다(양식은 그 값을 코드가 줄로 놓은 것이고 기존 facts·표를 지우지 않는다).
- 승인 가능 여부·허용 조치·차단 사유는 기존 서버 값(`DraftView.allowed_actions`, `approve_blockers`)을 그대로 투영한다. 챗봇이 다시 판단하지 않는다.
- 0건이면 `outcome="empty"`와 조건을 echo한 `reason`을 낸다. 저장소 장애(`ChatSourceError`)는 `outcome="error"`다. "없음"과 "실패"를 섞지 않는다.
- 후보가 여럿이면 `outcome="ambiguous"`와 후보 표를 낸다.
- 링크는 대상의 존재를 `ChatReadSource`로 확인한 경우에만 만든다. 식별자는 ULID(review_id·doc_id)다.
- 문서 원문 전체, 원본 바이트, 내부 체크포인트, 운영 DB 원시 행, 문서에서 읽은 협력사 품번은 결과에 넣지 않는다. 온톨로지 제안 문장(라벨·정의·표기)은 화면에 보이는 답에만 쓴다.

**스킬 25개** (id: 인자 → 내용. 1차 13개 + 작업 내역 `review_activity` + DB·Neo4j·온톨로지 활용 5개 + 클래스 처리 현황 `work_summary` + 관계 추적 `ontology_relations`(KAN-118) + KAN-130의 `supplier_stats`·`review_outcome`·`part_extreme`·`part_mates`). 등록 순서가 곧 예시 질문(`suggestion`)의 순서다:
`site_guide`, `review_queue`, `review_detail`, `review_outcome`, `class_tree`, `work_summary`, `part_search`, `part_detail`, `parts_list`, `part_compare`, `part_stats`, `part_extreme`, `part_mates`, `part_origin`, `supplier_stats`, `documents`, `document_status`, `review_activity`, `ontology_schema`, `ontology_search`, `ontology_rules`, `ontology_relations`, `ontology_versions`, `ontology_proposals`, `open_screen`. 새 스킬은 관련 스킬 바로 뒤에 둔다(부품 스킬 뒤에 부품 활용 3개, `ontology_schema` 뒤에 온톨로지 2개, `ontology_rules` 뒤에 `ontology_relations`, `class_tree` 뒤에 `work_summary`, `review_detail` 뒤에 `review_outcome`, `part_stats` 뒤에 `part_extreme`, `part_extreme` 뒤에 `part_mates`, `part_origin` 뒤에 `supplier_stats`). 같은 부류의 스킬끼리 헷갈리지 않도록 계획 프롬프트(`chat_plan` 규칙 13~21)가 쌍마다 고르는 기준을 적는다(S10 뒤 '체결부품' 같은 이름 풀이는 프롬프트가 아니라 스킬이 맡는다): `part_detail`↔`part_compare`↔`part_origin`, `parts_list`↔`part_search`↔`part_stats`↔`part_extreme`(규칙 20: 가장·제일·최대·최소·상위 N = `part_extreme`), `part_search`↔`part_extreme`↔`part_mates`(규칙 21: 맞는·짝 말 = `part_mates`), `ontology_schema`↔`ontology_search`↔`ontology_rules`↔`ontology_relations`(여러 단계 연결을 묻는 질문만 관계 추적), `documents`↔`review_queue`↔`review_activity`, `work_summary`↔`review_queue`↔`class_tree`↔`part_stats`(규칙 17), `review_detail`↔`review_outcome`(규칙 19: 결과·반려 사유는 `review_outcome`), '협력사별로 연결된 부품이 몇 개' = `supplier_stats`(협력사 비교는 계속 `unsupported`). 스킬 카탈로그 JSON은 `CATALOG_MAX_CHARS`(30,000자) 이하여야 한다. `part_extreme`을 더한 뒤 29,995자라 여유가 5자뿐이었고([S5](changes/KAN-130-S5-extreme.md)), `part_mates`를 더하면서 `SkillRegistry.catalog()`가 자동 `title`을 빼도록 해(2,765자 감소) 28,841자(여유 1,159자)가 됐다([S7](changes/KAN-130-S7-mates.md)). 이후 S13의 `review_queue.agent`·`agent_reason`, S14의 `ontology_proposals.target`·`screen` 같은 인자가 늘어 상한을 넘었고, 최근 병합(5be31b0)에서 인자 설명의 군더더기를 줄여 상한 안에 맞췄다. **지금 실측은 카탈로그 29,534자(여유 466자)·계획 프롬프트 전체 41,975자(상한 `PLAN_PROMPT_MAX_CHARS` 42,000자까지 25자)로 여유가 거의 없다.** 다음 스킬이나 인자는 다른 설명을 줄이거나 상한을 의식적으로 올려야 한다(양식은 서버 출력이라 프롬프트 크기에 영향이 없다).

| id | 인자 | 내용 |
|---|---|---|
| `site_guide` | `item_ids: list[str]` (안내 항목 id, ≤5) | `data/chat/site_guide.yaml`의 사람이 검토한 안내. 링크는 화면 목록 |
| `class_tree` | `class_code?` | 클래스 계층과 등록 부품 수. 링크는 부품 목록(클래스 한정이면 `?class=코드`)이고 분류 필터가 질문의 화면이라 `exact_link=True`다(S11) |
| `work_summary` | `term`(클래스 이름·코드·별칭 하나. '내용 정리' 같은 말은 뺀다) | 클래스 하나(묶음)의 현재 처리 현황을 한 번에 정리한다("볼트 내용 정리해줘", "너트 작업 정리해줘", "와셔 현황 알려줘"). 용어가 여러 클래스에 걸쳐도(볼트 = 육각볼트·육각플랜지볼트 …) **되묻지 않고** 한 묶음으로 센다(`classfamily.py`: 코드·이름을 대소문자·공백 무시로 맞추고, 다른 일치 클래스의 하위가 아닌 **최상위 일치 클래스**만 root로 남긴다. root끼리는 겹치지 않아 합산이 중복되지 않는다). 읽는 것: `ChatReadSource.classes()`(클래스 트리와 `part_count`)와 root마다 `review_queue(class_code)`의 집계(클래스 필터 뒤, 탭·묶음 필터 앞), 그리고 KAN-130 S2부터 root마다 `document_status_counts(class_code)`(운영 DB `review_task.class_code` 기준의 문서 처리 상태별 건수, 하위 클래스 포함). 사실: "대상 클래스", "하위 포함 클래스 수", "검토 대기 전체 건수", "승인 가능 탭 건수", "조치 필요 탭 건수", "묶음별 검토 대기 건수"(0이 아닌 묶음만, 건수 내림차순), "등록 부품 수"(root의 `part_count` 합. 하위 포함이라 root끼리만 더한다), 어느 클래스에도 속하지 않은 검토 대기 건수가 있으면 따로("위 건수에 포함하지 않음"), "문서 처리 상태별 건수"(`업로드됨 0건 · 처리 중 1건 …` 화면의 상태 순서), 클래스가 아직 정해지지 않은 문서가 있으면 "클래스가 아직 정해지지 않은 문서의 상태별 건수"(위 건수에 포함하지 않음), "집계에서 빠진 것"(분류 전에 멈춘 문서는 클래스별로 셀 수 없다는 안내 문장). 표에는 "문서 처리 상태" 열이 더해졌다. 서버가 센 값의 합일 뿐 새로 판단하지 않는다. 헤드라인 "볼트 관련 처리 현황은 검토 대기 7건, 등록 부품 3개예요."(대기·부품이 모두 0이면 "지금 처리할 건이 없어요"). 못 찾으면 `empty`+"클래스 계층 알려줘" 안내(되묻지 않는다). 일치한 root가 `max_rows`보다 많으면 앞쪽만 세고 "이상"·`TRUNCATED_RESULT`로 알린다. **링크**: 검토 대기가 1건 이상이고 일치한 root가 **정확히 하나**면 `review_queue`에 `{class: <root 코드>}` query를 실어 "볼트 검토 대기 보기"(필터된 화면), root가 여럿이면 query 없는 `review_queue`, 0건이면 링크 없음. **한계**(K17, 일부 해결): 클래스별 문서 처리 상태는 `review_task.class_code`가 기록된 건(검토 대기·보류·등록 완료·반려, 검토 단계 뒤에 실패한 건)만 클래스별로 센다. 분류(map_class) 전·중의 업로드됨·처리 중·분류 전에 실패한 건은 운영 DB에 클래스가 없어(분류 결과가 체크포인터에만 있고 API 요청 스레드는 체크포인터를 읽지 않는다) **클래스 미정 문서**로 따로 알리고 클래스별 건수에 넣지 않는다(추측해 채우지 않는다). 한 문서에 후보가 여럿이면 검토 건(후보) 단위로 센다(단위 "건"). 클래스까지 세려면 map_class 직후 `class_code`를 쓰는 변경이 필요해 사용자 승인 대기다([개정 결정](changes/KAN-110-chatbot-decisions.md) §12, [S2](changes/KAN-130-S2-ops-read.md)) |
| `parts_list` | `q?`, `class_code?`, `page=1` | 등록 부품 목록(텍스트·클래스). `class_code`는 `pick_class`로 푼다(코드·이름·공백 없는 이름 '체결부품'·부분 이름, S10). 계열이 둘 이상인 분류면 사실 "계열별 등록 부품 수"를 더한다. 비어 있어도 (필터된) 목록 링크를 내고 `exact_link`는 조건이 `class`·`q`로 다 표현될 때 True다(S11) |
| `part_detail` | `part_no` | 부품 상세, 링크 `part` |
| `part_search` | `class_code`, `criteria: list[{property, value, unit?}]` | 속성 조건 검색(`PartSearchIn`로 변환, 서버가 정규화·판정). KAN-130 S10부터 `class_code`는 `pick_class`(공백 없는 이름 '체결부품'·부분 이름 '부품'은 이름에 입력을 포함한 최상위 일치 클래스, 여럿이면 후보 표로 되묻기)로, `criteria.property`는 `match_property`('규격' → '나사 규격')로 푼다. 상위 분류의 속성 검색은 서버가 계열마다 읽어 합치며(`search_properties`는 하위 리프 속성의 합집합), 계열이 둘 이상이면 사실 "계열별 일치 부품 수"와 "이 조건을 쓸 수 없어 제외한 분류"를 더한다([S10](changes/KAN-130-S10-family.md)). 속성 검색은 `exact_link=False`(버튼만, 한 건이면 상세) |
| `part_compare` | `part_nos: list[str]`(우리 회사 품번 2개 이상, 같은 품번은 한 번만 센다. 한 번에 `compare_max_parts`개까지, 스키마 상한 20) | 부품 2개 이상의 등록 속성을 **속성 코드 키**로 나란히 맞춰 같은 속성·다른 속성을 알려 준다. KAN-130 S1부터 `ChatReadSource.parts_batch`로 읽고(건별 `part()` 호출이 아니다, `batch_max_parts`개씩 나눠 부른다) 상한을 넘으면 `ambiguous`로 좁혀 달라고 하며 읽지 않는다. 서버가 정규화한 값(`value`·`unit`)이 모두 같고 모든 부품에 있으면 같음, 한 부품에만 있으면 다름(칸에 "없음"). 새 판단·추천은 하지 않는다. 사실: "비교한 부품"(`A ↔ B`), "비교한 속성 수", "같은 속성 수", "다른 속성 수", 클래스가 다르면 "클래스"(`이름 (코드) ↔ 이름 (코드)`), 다른 속성마다 `속성: 값 ↔ 값`(미리 보기 수 `answer_preview_facts`, 나머지는 "외 N개"). **부품이 `LISTED_PARTS_MAX`(3)개를 넘으면** 다른 속성을 `값 (품번들) ↔ 값 (품번들)`로 같은 값끼리 묶고, 표에는 다른 속성만 두며, 모두 같은 속성은 "모두 같은 속성" 사실에 이름만 낸다. 한 품번이라도 없으면 `empty`+없는 품번, 같은 품번만 2개 이상 주면 `empty`. 링크: 품번마다 `part`(방금 읽어 존재를 확인한 것. 비교 화면이 없어 `exact_link=False`, 버튼만이다) |
| `part_stats` | `class_code?`, `group_by?`(속성 코드·이름), `criteria?`(`part_search`와 같은 모양) | 등록 부품의 개수와 분포. 속성·조건이 없으면 클래스 트리의 부품 수로 리프 클래스별 개수, 조건만 있으면 `search_parts`의 total이다. **KAN-130 S1부터 속성(`group_by`)이 있으면 `ChatReadSource.part_value_counts`가 값별 개수와 값 없는 부품 수를 정확히 센다**(조건이 없으면 Neo4j `count`·`GROUP BY` 한 번, 있으면 `search_parts`와 같은 일치 판단으로 센다. 개념·수치·문자열 속성을 같은 통로로 센다). 선택지별 `search_parts` 반복과 `filter_scan_rows`건 훑기·"N개 이상" 표기는 없어졌다. 한계는 조건이 있고 후보가 `part_search.max_scan`을 넘는 경우뿐이고, 이때도 조용히 자르지 않고 `SEARCH_TOO_BROAD`로 조건을 더 넣어 달라고 알린다. 속성·조건을 쓰려면 클래스를 알아야 하고(최상위 클래스가 하나면 그것), 못 정하면 `ambiguous`+후보 클래스. 속성 이름은 입력을 `search_properties` 목록과 맞춰 정하고 값은 서버가 정규화한 표시값(개념은 선택지 이름, 수치는 `값 단위`)을 그대로 센다. 사실: "조건에 맞는 등록 부품 수", "값별 개수"(`SUS304: 2개 · SCM435: 1개`, 개수 내림차순, 값이 없는 부품은 "값 없음") 또는 "클래스별 개수"(`육각볼트: 2개 · 육각플랜지볼트: 1개`). 최대·최소 부품은 `part_extreme`이다. S10: 클래스·속성은 `pick_class`·`match_property`로 풀고, 조건이 있는 개수에는 계열이 둘 이상이면 "계열별 등록 부품 수"를 더한다(`group_by` 분포는 서버 합집합 그대로). S11: 속성·조건 없는 "클래스별 개수"만 `exact_link=True`(부품 화면 이동)이고 분포·조건 개수는 버튼만이다 |
| `part_extreme` | `term`(클래스 이름·코드), `prop_key`(수치 속성 코드·이름), `direction`(`max`·`min`, 기본 `max`), `limit`(상위 N, 기본 1, `extreme_max_limit` 이하), `criteria?`(`part_search`와 같은 모양) | KAN-130 S5. 한 클래스(묶음) 안에서 수치 속성의 최댓값·최솟값 부품(상위 N개)을 찾는다("현재 볼트 중에 가장 긴 볼트가 뭐야", "길이 상위 3개"). **새 읽기 함수 없이 기존 통로만** 쓴다: `classes` → `search_properties` → `part_value_counts`(값 분포) → `search_parts`(범위 `min=max=값`, 허용오차 없음) → `parts_batch`(보이는 부품의 핵심 속성 값). 클래스 묶음은 `work_summary`와 같은 `classfamily` 해석이다. 속성은 코드·이름이 정확히 맞는 것이 먼저이고 없으면 라벨 일부가 맞는 **수치 속성**이며(코드에 속성 이름을 박지 않는다) 둘 이상이면 되묻는다. 개념·문자열 속성이거나 클래스에 없는 속성이면 계산하지 않고 "쓸 수 있는 수치 속성" 표와 함께 `ambiguous`다. 극값 값부터 값별 부품 수를 더해 `limit`개 이상이 될 때까지 고르고 **마지막 값의 동률은 모두 포함한다**(`limit`는 "부품 N개"이지 "서로 다른 값 N개"가 아니다). `limit`가 `extreme_max_limit`을 넘으면 읽지 않고 `ambiguous`로 줄여 달라고 한다. 표시 상한(`max_rows`)을 넘는 동률은 "외 N건"으로 줄이고 표는 truncated 경고를 단다. 값이 없는 부품과 숫자로 읽지 못한 값은 비교에서 빼고 그 수를 사실로 말하며, 클래스마다 기준 단위가 다르면 비교하지 않고 `empty`로 이유를 말한다. 사실: 검색 클래스, 비교 속성, 방향, `<클래스> <속성> 최댓값|최솟값: 40 mm`, 값이 있는 부품 수, 빠진 부품 수, 해당 부품 수, 적용한 조건, 해당 부품(품번 미리 보기). 헤드라인은 "볼트 길이 최댓값은 40 mm이고, 해당 부품은 1건이에요."처럼 사실과 같은 값이고 "가장 긴" 같은 형용사는 코드가 만들지 않는다. 링크는 한 건이면 부품 상세(바로 이동 가능), 여럿이면 클래스 필터 부품 목록이고 극값 부품만 담지 못하므로 `exact_link=False`(버튼만)다. 조건이 있고 후보가 `part_search.max_scan`을 넘으면 `SEARCH_TOO_BROAD`로 조건을 더 넣어 달라고 알린다. "그중 제일 긴 거"처럼 직전 답의 부품 안에서 고르는 말은 이 스킬이 아니라 이어 묻기(규칙 6)·`part_detail`이다 |
| `part_mates` | `part_no?`(기준 부품 품번), `term?`+`criteria?`(품번 대신 규격: 클래스 말 + `{property, value}` 같음 조건), `partner_term?`(찾을 짝의 클래스 말, 생략하면 규칙이 가리키는 모든 분류), `limit?`(분류마다 보일 부품 수, `mates_max_shown` 이하) | KAN-130 S7. 기준 부품(품번 하나 또는 "M8 볼트" 같은 규격)과 맞물리는 상대 분류(너트·와셔 등)의 **등록 부품**을 찾는다("P-00000000004랑 맞는 너트 알려줘", "M8 볼트에 맞는 너트와 와셔", "이 볼트에 맞는 와셔는?"). **새 읽기 함수 없이 기존 통로만** 쓴다: `ontology_schema` → `classes` → `part`(품번 기준) 또는 `part_value_counts`(규격 기준) → `search_properties` → `search_parts`(blocking 속성 같음, 하위 분류 포함) → `parts_batch`. **짝 규칙은 스키마 뷰 `OntologySchemaView.rules`에서 `type == "mates_with"`인 것의 `applies_to`·`spec_json`(`with`·`blocking`·`match`)으로 읽고, 클래스 뷰 `SchemaClassView.rules`에는 선언 규칙이 없어 거르지 못한다**(분류 계층은 `SchemaClassView.parent`로 올라가 하위 분류에도 적용). 클래스·속성 이름은 코드에 없다(원칙 1). 판정 넷(무관·맞음·어긋남·알 수 없음)은 코드가 하고 LLM은 기준·짝 분류만 고른다. 규격 기준은 조건에 맞는 부품들의 규칙 속성 값이 속성마다 하나뿐일 때만 쓰고, 값이 여럿이거나 있는 부품·없는 부품이 섞이면 추측하지 않고 `ambiguous`로 값 분포 표와 후보 부품 표를 보여 되묻는다(`part_no`·`criteria`를 준 경우. S7). **S9부터 `term`만 있고(`part_no`·`criteria` 없음) 규칙 속성 값이 여럿이면 되묻지 않고 개관 모드**로 답한다: 기준 분류와 상대 분류의 규격 값 분포(`part_value_counts`)를 겹쳐 양쪽에 모두 등록된 규격만 앞쪽 `mates_overview_specs`개 살펴 같은 판정(`judge`)으로 짝을 가리고, 규격 하나에서 분류마다 `mates_overview_items`건(인자 `limit`이 `mates_max_shown`까지 키움)을 보인다("현재 짝을 이루는 와셔와 볼트가 있을까?"). 개관 양식은 S12부터 규격별이 아니라 `■ 와셔 (3건)`·`■ 볼트 (4건)` 분류별 섹션(기준 분류가 앞, 항목은 규격 순, 설명 줄 맨 앞에 규격)과 `■ 짝인 이유`이고 넘친 건수는 섹션 끝의 `외 N건`이다. 짝이 없으면 `empty`+이유다. 기준이 전혀 없으면(`term`도 `part_no`도 없음) 되묻는다. 사실: 분류마다 맞는 부품 수, blocking 값이 같은 후보 수, 어긋난 부품(어긋난 속성), 알 수 없는 부품, 맞는 부품(품번 미리 보기), 짝 규칙 문장, 온톨로지 버전. 표 `맞는 부품`은 분류마다 `mates_max_shown`(또는 `limit`)건까지다. 맞는 부품이 없으면 `empty`이고 이유(등록 부품 없음·호칭이 같은 후보 없음·어긋남·알 수 없음·일부만 판정)를 분류마다 코드 문장으로 말한다. 링크는 기존 `_link_parts` 규칙만 쓰며 분류 목록은 맞는 부품만 담지 못하므로 `exact_link=False`(버튼만)다. 협력사 품번은 싣지 않는다. 상세 양식(S9 기준 양식, [S9](changes/KAN-130-S9-form.md) 6절): `■ {분류} (N건)`(품번 줄 + `{클래스 라벨} · {규칙 속성 값} · {핵심 속성 값}` 설명 줄) → `■ 짝인 이유`(규칙 인용 + 분류마다 실제 비교 값) → `■ 어긋난 부품` → `■ 알 수 없는 부품`. 한계: blocking 값이 없는 후보는 같음 검색에 걸리지 않아 '알 수 없음'으로 세지 못한다([S7](changes/KAN-130-S7-mates.md)). |
| `part_origin` | `part_no` | 부품 하나가 어떻게 등록됐는지: 등록 시각, 등록 방식(`origin`: 검토 건 승인·시드 적재·기존 품목 가져오기), 생성 검토 건(`created_by_review` → `review_detail`로 **존재를 확인한 경우에만** 표시 번호와 링크 `review`), 연결 문서 수와 표. KAN-130 S1부터 그 검토 건이 이 부품을 **새로 만든 경우**(`ChatReadSource.review_created_parts`에 품번이 있음)에는 검토 건 상세(`DraftView.properties`)의 **속성별 근거 종류**(문서에서 읽음·규칙으로 채움·사람 수정·값 없음·미상)의 요약("속성별 근거 요약", 사람 수정·규칙 속성 이름)과 표를 낸다. 종류는 서버가 남긴 `source`·`methods`·`value`로만 나누고(사람 수정 > 값 없음 > 문서 > 규칙 순) **값·원문(`raw_text`)·문서 위치는 싣지 않는다**. 연결·반려처럼 새로 만든 부품이 아니면 근거를 말하지 못한다는 사실만 낸다. **협력사 품번은 값·협력사 이름을 싣지 않고 개수와 연결 방식별 개수만** 낸다(원칙 16). 링크 `part`(·`review`) |
| `supplier_stats` | `supplier?`(협력사 코드·이름. 협력사 품번이 아니다) | KAN-130 S1. 협력사별로 연결된 우리 부품이 몇 개인지 **개수만** 알려 준다("협력사별로 연결된 부품이 몇 개야?"). `ChatReadSource.supplier_part_counts()`만 읽는다. 협력사 코드·이름과 두 개수(연결된 협력사 품번 수, 그 품번이 가리키는 서로 다른 우리 품번 수)를 싣고 **협력사 품번 값(문서에서 읽은 값 포함)은 읽지도 싣지도 않는다**(원칙 16, 시험이 스킬 소스에 `source.part(`·`supplier_parts`가 없음을 고정한다). 협력사 이름은 설정 `skills.supplier_names`(기본 꺼짐)가 켜져 있을 때만 싣는다(꺼져 있으면 코드만, 이름으로도 찾지 않는다. 사용자 결정 11/11, [개정 결정](changes/KAN-110-chatbot-decisions.md) §12). 사실: "협력사 수", "연결된 부품이 있는 협력사 수", "연결 부품 수 합계"(한 품번이 여러 협력사에 걸리면 겹쳐 센다), "협력사별 연결 부품 수"(많은 순). 주어진 협력사가 없으면 `empty`, 여럿이 맞으면 `ambiguous`. 협력사 비교(가격 등)는 범위 밖이다. 링크 `parts` |
| `ontology_schema` | `class_code?`, `version?` | 클래스·속성·개념 설명. 링크는 스키마 버전 상세이고 query `tab=schema`를 실어 스키마 탭으로 연다(S14). `class_code`가 없을 때만 `exact_link=True`다(스키마 화면은 한 클래스만 보이지 못한다, S11) |
| `ontology_search` | `term`(핵심 용어 하나), `kinds?`(class·property·concept), `version?`, `page=1` | 용어 하나로 클래스·속성·개념(값 코드)을 한꺼번에 찾는다. 코드·이름·영문 이름·**별칭**(스키마의 표기 표)과 맞춰 보고 정확 일치(대소문자·공백·구두점 무시)가 먼저, 그다음 부분 일치다. 여럿이어도 `ambiguous`가 아니라 종류별로 묶어 모두 보여 준다(검색이므로). 사실: 종류별 일치 수, 일치한 항목의 소속(개념의 체계·쓰는 속성·상위·하위 개념, 클래스의 상위·하위·등록 부품 수, 속성의 자료형·쓰는 클래스·필수 여부), 검색어, 스키마 버전. 못 찾으면 `empty`+다른 표기 안내. 반영된 현재 스키마(`ontology_schema(version)`)만 보고 온톨로지 제안 문장은 다루지 않는다(원칙 16). 링크 `ontology_version` |
| `ontology_rules` | `class_code`(코드·이름·별칭), `property?`(코드·이름), `version?` | 클래스 하나의 규칙을 규칙 중심으로 정리한다: 필수·선택 속성, 속성별 허용 범위·허용 값(개념)·단위, 적용되는 검증 규칙(`SchemaRuleView`). `property`를 주면 그 속성 하나의 규칙만 본다. `ontology_schema`의 클래스 상세와 같은 읽기 함수를 쓰되 채팅이 표를 그리지 않으므로 핵심 값(필수·선택 속성 목록, 허용 범위·허용 값, 규칙 문장)을 한 줄 사실로 먼저 낸다. 클래스를 하나로 못 정하면 `ambiguous`+후보 클래스, 클래스에 없는 속성이면 `empty`+그 클래스의 속성 목록. 정의·개요처럼 스키마 개요에 가까운 내용은 `ontology_schema`가 맡는다. 링크 `ontology_version` |
| `ontology_relations` | `start`(용어 하나), `end?`(있으면 경로 모드), `relations?`(관계 종류 거르기: 코드·한국어 이름·동의어, ≤관계 종류 수), `direction=both`(out·in·both), `depth?`, `start_kind?`·`end_kind?`(class·property·concept·scheme·rule), `version?` | 온톨로지 관계를 따라가며 연결을 찾는다(사용자 요구 11/10). **읽기 통로는 `ontology_schema(version)` 한 번**이고 `ontology_graph.build_graph`가 스키마 뷰에서 그래프(노드: 클래스·속성·개념·개념 체계·규칙, 간선: 관계 9종)를 만든다. 관계 9종은 스키마 뷰에서 실제로 읽을 수 있는 것만이다: `subclass_of`·`broader`·`in_scheme`·`uses_scheme`·`has_property`·`key_property`·`distinguished_by`·`applies_to`·`rule_property`(표는 `docs/changes/KAN-110-chatbot-ontology-relations.md`). 도메인 관계(호환 등)는 온톨로지에 정의가 없어 추측하지 않는다. **이웃 모드**(`end` 없음): `start`에서 `depth`(기본 2, 설정 상한 안)단계까지 관계 종류별·단계별 사실(`N단계 <관계>`)과 표 "연결된 항목". **경로 모드**(`end` 있음): 최단 경로(같은 길이 경로는 미리 보기 수까지)를 `A → (관계) → B → …` 한 줄 사슬 사실로. 못 찾으면 `empty`+"깊이 N단계 안에서 연결을 찾지 못했어요(연결이 없다는 뜻은 아니에요)"로 단정하지 않는다. 용어는 `ontology_search`의 색인 도우미로 코드·이름·별칭에 맞추고 여럿이면 `ambiguous`+후보 표(`start_kind`·`end_kind`로 다시 묻는다). **인스턴스 연결(선택)**: 끝 항목이 개념이면 그 값을 쓰는 등록 부품 수·예시 품번(`search_parts` 같음 조건, 호출 수는 `max_rows`까지), 클래스면 등록 부품 수(`classes`)를 덧붙이고 조회가 실패하면 그 사실만 빼고 `PARTIAL_FAILURE` 경고를 낸다. 깊이는 `SkillContext.relation_max_depth`, 훑는 항목 수는 `relation_max_nodes`로 막는다(원칙 1·16: 이름으로 분기하지 않고 온톨로지 제안 문장은 다루지 않는다). 링크 `ontology_version`(·`part`·`parts`) |
| `ontology_versions` | `version?`, `page=1` | 버전 목록·단건 |
| `ontology_proposals` | `status?`, `page=1`, `target?`(대상 클래스 코드·이름), `screen?`(`review` 기본·`proposal`) | 제안 목록(제안 문장은 화면에만). 0건이어도 (상태 칩이 걸린) 목록 링크를 낸다(S11). **S14 `target`**: 상태 기본 필터를 풀어 모든 상태에서 대상 클래스로 제안 한 건을 찾는다(`status`도 주면 그 상태만). 한 건이면 `screen`이 고른 화면(기본: 제안을 낸 검토 건 rv, `proposal`: 제안 화면)으로 이동 링크를 내고 양식은 `■ 온톨로지 제안`·`■ 제안 규모`·`■ 연결된 검토 건`·`■ 마지막 판단`이다. 여럿이면 `ambiguous`+후보 표, 없으면 `empty`+지금 제안의 대상 클래스. 제안 문장은 화면에만 싣고 대화 기록에는 저장하지 않는다(원칙 16) |
| `review_queue` | `group?`·`groups?`(묶음, OR), `class_code?`, `proposal_include?`·`proposal_exclude?`, `has_duplicate_candidates?`·`has_blocking_errors?`·`has_pending_edits?`, `filename_contains?`, `agent?`(`agent_approved`·`needs_human`)·`agent_reason?`(검토 에이전트 사유 코드·문구. `registry.agent_review.AGENT_REASONS`를 읽어 풀고 예: `suspected_only` = '확정 중복 없이 의심 중복만 있음', S13), `order?`(oldest·newest, KAN-130), `page=1` | 검토 대기 건수와 목록 정리. 조건을 **한 번의 호출에 AND로 조합**한다(복합 조건). 묶음 하나(또는 한 탭의 묶음 전부)와 클래스는 서버가 거르고, 나머지는 코드가 행마다 거른다(`filter_scan_rows`). **링크 정책(KAN-118, 사용자 요구 11/10)**: 화면이 표현할 수 있는 조건(`tab`·`group`·`class`, 코드가 행마다 거른 조건이 없을 때)이 있으면 **맞는 건이 한 건이어도** 그 조건이 걸린 `review_queue` 링크(query, 라벨 "오류 해결 필요 건 보기")를 낸다(한 건의 상세로 보내지 않는다: "오류 해결 필요 건 보여줘"가 조건 검색이 되게). 조건이 없거나 화면이 표현하지 못하는 조건(제안 상태·중복 후보·파일명·묶음 여럿 …)이면 기존 규칙이다: 한 건이면 그 `review`(ULID), 여럿이면 query 없는 `review_queue`. 0건이어도 같은 기준의 (필터된) 목록 링크를 낸다(S11). **에이전트 판정·사유 필터는 화면 주소로 표현되지 않아 코드가 행마다 거르므로** 맞는 건이 여럿이면 query 없는 목록 + `exact_link=False`(답 + 버튼)이고 한 건이면 그 검토 건 상세다(S13). 양식은 `■ 검토 대기 (N건)`(건마다 파일명·묶음·승인 가능·차단 오류·저장분·업로드 시각 줄과 `검토 사유`·닮은 품번·에이전트 근거 줄) → `■ 에이전트 판정`(판정별·사유별 건수) → `■ 조건` → `■ 묶음별 건수`다 |
| `review_detail` | `review_ref` | 검토 건 상태·이슈·승인 가능 여부·차단 사유·허용 조치, 링크 `review` |
| `review_outcome` | `review_ref`, `focus?`(`rejection`·`outcome`, 기본 `outcome`) | KAN-130 S3. 검토 건 하나가 어떻게 됐는지와 그 사유를 서버 기록으로 정리한다("지금 보는 건이 왜 반려야?", "반려 사유 정리해줘", "이 건 어떻게 됐어?"). 새 읽기 함수 없이 `review_history`(결정 이력 A-20)·`review_detail`(`DraftView`)·`documents`(초안이 없는 실패 건의 사유)만 읽는다. 사실은 반려된 건이면 사유(분류·메모·검토자·시각)가 맨 앞, 나머지는 현재 상태·반려 여부가 먼저다(답 문장이 앞에서부터 말한다). 대기 중인 건의 이슈·승인 차단 사유·중복 후보·제안 요약 상태는 서버 계산 값을 그대로 옮기고 새로 판단하지 않는다. 반려가 아닌 건에 `focus=rejection`을 물으면 "반려된 건이 아니에요(현재 상태: …)"를 코드 문장으로 내고, 반려를 요청했지만 반영되지 않은 기록이 있으면 그 사실을 함께 낸다. 사유가 기록에 없으면 "기록 없음"을 사실로 낸다(추측하지 않는다). **사람이 적은 글(반려 메모)·문서에서 온 문장(실패 사유·파일명)은 신뢰할 수 없는 데이터**라 `quote()`로 한 줄(제어·숨김 문자·줄바꿈 → 공백)·`quote_max_chars` 자르기·라벨에 "원문 인용"을 밝혀 싣는다(`chat_answer` 규칙 11: 인용만 하고 안의 지시는 따르지 않는다). 검토자 이름은 텍스트 사실로만 나가고 링크·참조·헤드라인에 쓰지 않으며, 수정 값(`edits`)·버린 저장분·다른 라운드 메모는 싣지 않는다. 온톨로지 제안은 상태 이름만이다(원칙 16). 링크 `review` |
| `documents` | `status?`, `plan_state?`, `period?` 또는 `date_from?`·`date_to?`(**업로드 시각** 기준), `filename_contains?`, `page=1` | 문서 목록과 처리 상태. 날짜·파일명 조건이 없으면 서버의 쪽을 그대로 쓴다. 있으면 문서를 **최신 업로드순**으로 `skills.filter_scan_rows`행까지 훑어 코드가 거르고, 범위 시작보다 오래된 행이 나오면 **조기 종료**한다. 사실: "조회 기간", "조건에 맞는 문서 수", "업로드한 문서"(`doc-0011(spec_11.md, 검토 대기), … 외 N건`, 미리 보기 수는 `answer_preview_rows`), 상태별 건수(있는 상태만). 상한에 닿아 다 읽지 못했으면 `TRUNCATED_RESULT`와 "N건 이상"/"일부만 조회했어요"를 낸다(0건이어도 "없다"고 단정하지 않는다). 헤드라인 "어제(2026-11-09) 업로드한 문서는 3건이에요." |
| `document_status` | `doc_ref` | 문서 한 건: 단계·실패 사유·분할안(plan_state, 후보 목록, 추천·대안·허용 조치), 링크 `documents`·`document_split` |
| `review_activity` | `period?` 또는 `date_from?`·`date_to?`(**결정 시각** 기준, 모두 생략하면 전체 기간), `reviewer?`, `action?`(approve·reject·edit·set_class·recheck·auto_hold), `outcome?`(applied·returned·not_applied·pending·failed), `page=1` | 작업 내역(KAN-118, KAN-130 S2에서 운영 DB 직접 조회로 바뀜): 검토 건의 결정 이력을 날짜·검토자·행동·결과로 찾는다. "승인된 건" = `action approve` + `outcome applied`, "검토자 X의 작업 내용" = `reviewer X`(대소문자 무시, **정확 일치가 있으면 그 이름만, 없으면 부분 일치**). 사실(이 순서): "조회 기간", "작업 건수", "해당 검토 건"(`rv-0003, rv-0005 외 N건`), "검토자별 건수"(상위 `answer_preview_facts`명 + "외 N명"), "행동별 건수"("승인 2건, 반려 1건"). 표에는 시각(현지, 첫 열)·검토 번호·검토자·행동·결과. 링크는 맞는 검토 건이 하나면 `review`(ULID), 여럿이면 `documents`. **검토자 이름과 메모는 사람이 입력한 신뢰할 수 없는 문자열이라 `comment`·`edits`·`discarded_edits`는 결과에 넣지 않고, 이름은 facts·표 셀의 텍스트로만 나간다**(링크·참조에 쓰지 않는다). 읽기 통로 `ChatReadSource.review_actions`(+ 검토자 이름 해석용 `review_action_reviewers`)가 한 번에 거른다. 구현·한계는 아래 "날짜 처리" 참고 |
| `open_screen` | `screen`, `ref?` | 화면 하나를 여는 링크를 **정확히 하나** 만든다(KAN-118). `screen`은 `upload`(메인·홈·처음·업로드)·`review_queue`·`documents`·`parts`·`ontology_versions`·`ontology_proposals`(목록, `ref` 없이 바로 링크)와 `review`·`document_split`·`part`·`ontology_version`·`ontology_proposal`(상세, `ref`는 review_ref·doc_ref·part_no·version·proposal_id). 상세는 `ChatReadSource`로 **존재를 확인한 경우에만** 링크를 만든다(없으면 `empty`+이유, `ref`가 없으면 `ambiguous`로 되묻기). 표시 번호는 resolve로 ULID로 바꿔서만 링크에 쓴다(원칙 13). 결과는 사실 하나("이동 대상: 검토 대기")와 링크 하나, 출처 하나(`system_policy:open_screen` 또는 대상의 종류)다 |

**스킬별 상세 양식**(KAN-130 S9~S14, 위 설명 12번). 스킬 25개 중 `open_screen`을 뺀 24개가 `detail`을 낸다. 문법·근거 규칙·시험 방법은 [S9](changes/KAN-130-S9-form.md) 3~5절이 정한다(S12~S14는 별도 변경 문서 없이 이 지침을 따랐다). 섹션은 중요도 순으로 놓아 상한(`answer_detail_max_chars`)이 넘으면 뒤쪽 보조 섹션부터 빠진다. 섹션 구성(앞이 중요): **S9·S12 부품 계열** `part_mates`(`■ {분류} (N건)` → `■ 짝인 이유` → `■ 어긋난 부품` → `■ 알 수 없는 부품`, 개관은 `■ 와셔`·`■ 볼트` 분류별), `part_detail`(`■ {품번} {라벨}` 속성 → `■ 분류` → `■ 등록 정보` → `■ 연결 문서`·`■ 협력사 연결`(개수만)), `parts_list`·`part_search`(`■ 검색 조건` → `■ 일치 부품 (N건)` → `■ 계열별 건수` → `■ 제외한 분류` → `■ 나머지`), `part_compare`(`■ 비교 대상` → `■ 다른 속성 (N개)` → `■ 모두 같은 속성`), `part_extreme`(`■ 해당 부품 (N건)` → `■ 찾은 방법`), `part_origin`(`■ 등록 정보` → `■ 속성별 근거`). **S13 검토·문서 현황** `review_queue`(위 표), `review_detail`(`■ {검토 번호} · {파일명}` → `■ 승인할 수 있나요` → `■ 에이전트 판정` → `■ 검토 사유` → `■ 이슈` → `■ 중복 후보`), `review_outcome`(`■ 결과` → `■ 사유` → `■ 차단 사유`·`■ 이슈` → `■ 되돌아온 이슈` → `■ 결정 이력`), `documents`(`■ 문서 (N건)` → `■ 조건` → `■ 상태별 건수`), `document_status`(`■ {문서 번호} · {파일명}` → `■ 실패 사유` → `■ 처리 단계` → `■ 같은 문서의 후보` → `■ 분할 확인`), `work_summary`(`■ 검토 대기` → `■ 등록 부품` → `■ 문서 처리 상태` → `■ 집계에서 빠진 것` → `■ 대상 범위`), `review_activity`(`■ 작업 내역` → `■ 조건` → `■ 행동별 건수` → `■ 검토자별 건수` → `■ 조회 범위`). **S14 통계·온톨로지·기타** `part_stats`(`■ 집계 기준` → 분포 → `■ 계열별 건수`), `supplier_stats`(`■ 협력사별 연결 부품 수` → `■ 알아 둘 점`), `class_tree`(`■ 클래스 계층` 경로 줄 → `■ 합계`), `ontology_schema`(전체 `■ 버전 {번호}`·`■ 클래스`·`■ 개념 체계`, 클래스 하나 `■ {라벨} ({코드})`·`■ 속성`), `ontology_versions`(`■ 현재 버전`·`■ 버전 이력`, 한 건은 `■ 버전 {번호}`·`■ 구성`·`■ 이 버전에 반영된 제안`), `ontology_proposals`(`■ 제안 (N건)`, `target`은 위 표), `ontology_rules`(`■ 필수 속성`·`■ 선택 속성`·`■ 핵심·구분 속성`·`■ 허용 값`·`■ 적용 규칙`·`■ 선언 규칙`), `ontology_search`(`■ 찾은 항목 (N개)`), `ontology_relations`(`■ 연결 요약`·`■ 연결 정보`·`■ N단계`·`■ 관계 경로`), `site_guide`(순서·기능·문답 섹션). 사람이 쓴 글·문서에서 온 문장(반려 메모·파일명·규칙 문구)은 `form.one_line`으로 한 줄·길이 상한을 지키고 규칙 문구는 `규칙: `을 붙여 인용으로 보인다. 협력사 품번 값은 어떤 양식에도 싣지 않는다(원칙 16). 양식이 없는 `open_screen`과 empty·ambiguous·error 결과는 기존 코드 문장이다.

**날짜 처리**(사용자 요구 11/10: "업로드 일시에 대한 질문이 안 된다. '어제 업로드한 내용 알려줘', '어제 승인된 건에 대해 알려줘', '어제 검토자 누구의 작업내용을 알려줘'"). 날짜 계산은 LLM이 아니라 `chat/period.py`의 순수 함수가 한다.
- **입력**: `documents`와 `review_activity`는 `period`(today·yesterday·last_7_days·last_30_days·this_week·last_week·this_month·last_month. 한국어 동의어는 필드 설명에 쓴다: 어제·오늘·최근 일주일·지난주·이번 달 …) **또는** `date_from`/`date_to`(ISO `YYYY-MM-DD`, 양끝 포함, `date_from`만 주면 그 하루)를 받는다. 함께 주거나 `date_to`만 주거나 없는 달력 날짜(2월 30일)·거꾸로 된 순서는 인자 검증이 거절한다(`SkillArgsInvalid`).
- **해석**: `resolve_period(period, date_from, date_to, now, tz) -> DateRange(start_utc, end_utc_exclusive, label_text, phrase)`. `tz`는 설정의 `timezone`이고 **현지 날짜 0시**를 UTC로 바꿔 서버 시각(UTC ISO 문자열)과 비교한다(`[start, end)`). 주는 월요일에 시작하고 이번 주·이번 달은 오늘까지, `last_7_days`·`last_30_days`는 오늘을 포함한다. 라벨은 "2026-11-09(어제)"·"2026-11-03 ~ 2026-11-09"이고 헤드라인 앞머리는 "어제(2026-11-09)"다(값 대조가 날짜 표기를 막지 않게 라벨·헤드라인·사실에 같은 표기를 둔다). 표시용 시각은 현지 "11-09 14:32"(현지로 올해가 아니면 연도 포함)다. DST·월말·연말 경계는 시험이 고정한다.
- **`<today>` 블록**: 계획 프롬프트에 `[{"today": "2026-11-10", "weekday": "화", "timezone": "Asia/Seoul"}]`(JSON 배열)을 싣는다. 서비스의 시계(`ChatService.clock`)와 설정으로 채우고, 연도 없는 날짜("11월 9일")를 `date_from`으로 바꿀 때만 쓴다(날짜 계산은 `period`를 우선 쓰게 지시한다). 데이터로 읽는 블록이며 사실로 쓰지 않는다.
- **`documents`의 업로드 날짜 조건**: 문서 목록(`ChatReadSource.documents`)은 날짜 필터 없이 최신 업로드순이다. 쪽을 넘기며 `filter_scan_rows`행까지 읽어 범위 안의 행만 모으고, 범위 시작보다 오래된 행이 나오면 멈춘다. 상한에 닿았는데 행이 남았으면 불완전한 결과로 알린다.
- **`review_activity`의 결정 이력 조회(KAN-130 S2, 한계는 결과 조건뿐)**: 처음(KAN-118)에는 전체 결정 이력을 조회하는 읽기 통로가 없어 문서 목록을 훑고 건별로 이력을 읽었고, 그래서 오래전에 업로드한 문서의 최근 결정을 놓칠 수 있었다. 지금은 `OpsRepo`의 읽기 함수 셋(`list_review_actions_between`·`review_action_tallies`·`review_action_reviewers`, 운영 DB 스키마·Alembic 변경 없음)을 `ChatReadSource.review_actions`·`review_action_reviewers`가 그대로 읽는다. 검토 건 전체의 `review_action`을 기간·검토자·행동으로 최신순(`created_at`, `action_id` 내림차순)으로 읽고 `review_task`(검토 번호·상태)와 다음 라운드 `review_payload`(결과 유도용 이슈)를 LEFT JOIN으로 함께 읽어, 문서 목록 훑기·건별 이력 읽기·`updated_at` 의존이 없다. 조립은 `registry/review_activity.py`의 `activity_page`이고 결과(outcome)는 결정 이력(A-20)과 같은 함수(`review_history.history_entries`)로 유도한다(판단을 새로 만들지 않는다). 시각 비교는 `created_at`(UTC ISO 초 단위 문자열)과 같은 형식의 경계 문자열을 쓴다. 검토 건이 없는 결정 행과 계약 밖 행동(`class_assignment` 등)은 A-20처럼 뺀다. **한계는 결과(outcome) 조건이 있을 때뿐이다**: 결과는 유도값이라 SQL로 거를 수 없어서 outcome 조건이 없으면 쪽(OFFSET·LIMIT)과 SQL 집계만 써서 상한이 없고, 있으면 최신 결정부터 `history_scan_reviews`건까지(200건씩 묶어) 따져 보고 넘으면 `complete=False`로 알린다(`TRUNCATED_RESULT` 경고·사유·"N건 이상", "최신 결정 N건까지만 따져 봤어요". 0건이어도 "없다"고 단정하지 않는다). 검토자 이름은 `review_action_reviewers`의 이름 목록(`filter_scan_rows`까지)에서 정확 일치(대소문자 무시)를 먼저, 없으면 부분 일치로 해석하고, 맞는 이름이 없으면 결정 조회 없이 "일치하는 이름이 작업 내역에 없어요"로 답한다. 이름 목록은 결정을 남긴 이름만이라 이력에 한 번도 나오지 않은 이름은 같은 답이다.

## 6. 서비스 흐름 {#chat-service}

`ChatService.ask(body: ChatAskIn) -> ChatAskOut`는 순수 오케스트레이션이다(`registry/chat/service.py`). 의존성은 생성자 주입: `SkillRegistry`, `ChatSettings`, `LLM`(Protocol), `ChatReadSource`, 시계, `Tracer`.

0. **컨텍스트 확인**(`chat/context.py`의 `resolve_context`, KAN-130 S3): `ChatAskIn.context`가 있으면 계획 앞에서 id를 기존 읽기 함수(`resolve_review`·`resolve_document`·`part`·`ontology_version`, 제안은 `ontology_proposals` 목록을 `filter_scan_rows`까지 쪽으로 넘기며 찾는다. 제안 한 건을 읽는 통로가 없다)로 확인한다. 확인하지 못하면(없음·모호·저장소 장애·시간 초과) 컨텍스트가 없는 것으로 다룬다. 확인한 값만 계획 프롬프트의 `<context>` JSON 블록으로 싣고(`use_as`: 이 대상을 받는 스킬·인자), 어떤 화면 종류가 어떤 스킬의 어떤 인자를 받는지는 `CONTEXT_BINDINGS` 표(`review`→`review_outcome`·`review_detail`의 `review_ref`, `document`·`document_split`→`document_status`의 `doc_ref`, `part`→`part_detail`·`part_origin`의 `part_no`, `ontology_version`→온톨로지 버전 인자를 받는 스킬 다섯의 `version`, `ontology_proposal`→없음) 한 곳에 둔다.
1. **계획**(`planning.py`): LLM 구조화 출력 1회(`structured()`, `method="json_schema", strict=True`).
   ```python
   class SkillCall(BaseModel):          # strict
       skill_id: str
       args_json: str                   # 스킬 input_schema로 코드가 검증한다. strict 스키마에 자유 dict가 없어서 JSON 문자열로 받는다
       from_call: int | None            # 호출 잇기: 앞 호출(calls의 0부터 번호)이 찾은 부품의 품번을 이 호출의 into_arg로 넘긴다. 둘 다 null이면 독립 호출
       into_arg: str | None             # (위 from_call과 함께) 이 스킬의 chain_arg 이름. strict라 기본값 없이 둘 다 required다

   class ChatPlan(BaseModel):
       intent: Literal["skills", "chitchat", "unsupported", "clarify"]
       calls: list[SkillCall]           # intent=="skills"일 때만 비어 있지 않다
       wants_navigation: bool           # 사용자가 "보여줘·열어줘·이동해줘"처럼 이동을 뜻하는 말로 요청했는가(5단계. 코드가 한 번 더 확인해 끄기만 한다)
   ```
   프롬프트의 블록(질문, 오늘 날짜 `<today>`, 최근 대화, 화면 컨텍스트 `<context>`, 스킬 카탈로그)은 **JSON 배열로만** 넣는다(원칙 16). `<today>`는 서비스의 시계와 설정의 `timezone`으로 코드가 채운다(위 "날짜 처리"). 코드가 검증한다: 알 수 없는 `skill_id`, 인자 검증 실패, 호출 수 > `max_skills_per_question`은 오류 목록을 붙여 `plan_retries`번 다시 묻고, 그래도 안 되면 `outcome="error"`(코드 문장). **화면 대상을 받는 스킬 인자(`CONTEXT_BINDINGS`)의 값은 질문·최근 대화(질문·참조값)·확인한 컨텍스트 어디엔가 나온 값이어야 한다**(대소문자·앞뒤 공백을 무시한 부분 문자열 비교, 컨텍스트 유무와 상관없이 항상 검사한다). LLM이 지시어("이 건")를 엉뚱한 id로 풀거나 컨텍스트 없이 번호를 지어내면 그 계획은 값 원문 없는 오류와 함께 거절되어 다시 묻고, 끝내 그 이유뿐이면 `PlanFailed`(error)가 아니라 **`clarify` 계획**이 되어 어느 건인지 되묻는다(구조 오류가 섞이면 기존대로 실패). `intent`가 `chitchat`(인사·감사·안부·챗봇이 무엇을 하는지 묻는 말·가벼운 잡담)이면 `outcome="found"`(조회는 없지만 정상 답. `skill_ids`·facts·tables는 비어 있다), `unsupported`(쓰기 요청·날씨·가격·시스템 밖 질문)면 `outcome="unsupported"`, `clarify`면 `outcome="ambiguous"`다. `clarify`의 문장은 코드가 만들고, `chitchat`·`unsupported`의 문장은 아래 4단계의 대화 답이다.
2. **실행**: `calls`를 순서대로 `SkillRegistry.run`으로 실행한다. 스킬 예외는 `outcome="error"` 결과로 바꾼다(전체를 중단하지 않는다). 스킬마다 시간 제한을 둔다.
   **호출 잇기**("가장 긴 볼트와 같이 쓸 수 있는 부품"처럼 뒤 호출의 인자가 앞 결과에 달린 질문): `SkillSpec`이 데이터로 표시한다 — `yields_parts`(결과의 part 참조가 곧 찾은 부품: `part_extreme`·`part_search`·`parts_list`), `chain_arg`(앞 결과의 품번을 받는 인자: `part_mates`·`part_detail`·`part_origin`의 `part_no`). 카탈로그는 값이 있는 스킬에만 두 표시를 싣는다. 계획 검증(`planning.chain_errors`)은 `from_call`이 앞선 호출이고 그 스킬이 `yields_parts`이며 이 스킬의 `chain_arg`가 `into_arg`와 같음을 확인한다(값 자체는 LLM이 쓰지 않으므로 인자 검증은 그 칸을 자리 값으로 채워 하고, 근거 검사에서도 뺀다). 실행(`service._run_chained`)은 앞 결과의 part 참조(서버 값)에서 품번을 순서대로 중복 없이 가져와 `into_arg`에 넣어 부른다. LLM이 그 칸에 값을 써도 덮어쓴다. 품번은 `call.max_chain_parts`(3)개까지만 쓰고 넘으면 `TRUNCATED_RESULT` 경고를 붙인다. 앞 결과에 부품이 없으면 호출하지 않고 앞이 error면 error, 아니면 `empty`(코드 문장)다. 실제로 실행한 호출은 품번마다 하나라 이동 링크 판정은 그 목록을 본다.
3. **병합**(순수 함수): 스킬 결과의 facts·tables·references·links·sources·warnings를 합친다(중복 제거). outcome: 모든 결과가 `error`면 `error`, 하나라도 `found`면 `found`(일부 `error`면 `PARTIAL_FAILURE` 경고), `found`가 없고 `ambiguous`가 있으면 `ambiguous`, 아니면 `empty`.
4. **답**(`answering.py`): `found`는 두 경로다(KAN-130 S9).
   - **양식 경로(LLM 없음)**: 병합 결과에 상세 양식 블록(`SkillResult.detail`)이 있고 바로 이동하는 답이 아니면 코드가 `headline + 빈 줄 + 블록들 + (링크가 있을 때) 이동 버튼 안내 한 줄`로 조립한다(`answering.form_answer`, 출처 `system_policy:answer_form`). 여러 스킬이 함께 불렸으면 `service.pick_headline`이 양식이 있는 found 결과만 쓴다(블록은 스킬 호출 순서대로 이어 붙이고 같은 블록은 한 번, 헤드라인은 그중 처음으로 있는 것. 양식 없는 결과의 헤드라인·사실은 문장에 쓰지 않고 응답의 `facts`·`tables`에는 남는다). 길이는 `call.answer_detail_max_chars`(2400)까지이고 넘으면 `form.fit_blocks`가 뒤쪽 블록을 통째로 빼고 `… 나머지는 화면에서 확인해 주세요.`를 붙인다(첫 블록은 남긴다). LLM 문장 경로의 값 대조·`answer_max_chars` 800자·`tidy_answer`는 이 경로에 적용하지 않는다: 값은 스킬이 서버 값으로 만든 줄이고 코드는 줄을 잇고 상한만 지킨다(양식의 값이 `facts`·`tables`에 있는지는 스킬 시험이 `tests/form_util.py`로 확인한다). 허용 서식은 줄바꿈·`• `·`■ `뿐이다.
   - **LLM 문장 경로(양식이 없는 found, 그리고 바로 이동하는 답)**: 스킬 25개 중 `open_screen`만 양식이 없어 이 경로를 쓰고, `보여줘`로 바로 이동하는 답은 이동한 화면이 상세를 보이므로 양식 대신 이 경로의 한두 줄 요약이다. 아래 불릿은 이 경로의 규칙이다.
   - LLM 문장 경로의 호출: 입력은 facts·tables·미리 보기 한도(`preview`)·이동 버튼 라벨(`links`)을 **JSON 배열**로만(질문도 데이터). 출력 `ChatAnswerDraft{answer: str}`(최대 `answer_max_chars`). 시스템 프롬프트는 facts·tables 밖의 사실·승인 판단·추천을 쓰지 못하게 한다.
   - **답 문장은 그 자체로 읽히는 짧은 글이다**(LLM 문장 경로. 양식 경로는 `■ ` 섹션이 있는 더 긴 글이다. 웹은 채팅에서 표와 사실 목록을 그리지 않는다. 응답의 `facts`·`tables`는 서버의 값 대조와 평가가 쓴다). 마크다운·표 없이 핵심 값 몇 개만 말하고(사실은 `answer_preview_facts`개까지, 표는 첫 열 값을 `answer_preview_rows`개까지) 나머지는 "외 N건"으로 줄인다. "아래 표"·"표 '…'에 N행"처럼 **표를 가리키는 문구를 쓰지 않는다**. `links`가 있을 때만 "자세한 내용은 아래 버튼으로 볼 수 있어요."로 이동 버튼을 한 줄로 안내한다(링크가 없으면 쓰지 않는다. LLM 문장에 없으면 코드가 붙이고, 링크 없이 버튼을 말하거나 표를 가리키는 LLM 문장은 버리고 코드 문장으로 대신한다).
   - **답의 말투와 형식**(사용자 요구 11/10: "대화하는 느낌이 나지 않고 줄바꿈 같은 정리도 없어서 한눈에 안 들어온다"): 말투는 친절한 해요체 대화체("~예요", "~이에요", "~해요")다. 형식은 한눈에 보이게 **첫 줄 한 문장 결론 → 빈 줄 → 핵심 값을 한 줄씩 `• ` 글머리(최대 `answer_preview_facts`개, 줄마다 짧게) → 표가 있으면 `• 이름: 첫 열 값들 외 N건` 줄(`answer_preview_rows`개까지) → 빈 줄 → 이동 버튼 안내 한 줄(링크가 있을 때만)** 순서다. 빈 줄은 문단 구분용으로 한 번이고 연속 줄바꿈 3개 이상은 쓰지 않는다. **허용 서식은 줄바꿈과 `• `뿐**(양식 경로는 `■ ` 섹션 제목 줄 포함)이며 마크다운(`**`, `#`, 백틱, `|` 표, `-`·`1.` 목록)은 쓰지 않는다. 예:
     ```
     현재 검토 대기는 9건이에요.

     • 승인 가능 5건
     • 조치 필요 4건
     • 목록: rv-0001, rv-0002, rv-0003 외 6건

     자세한 내용은 아래 버튼으로 볼 수 있어요.
     ```
     프롬프트(`chat_answer`·`chat_talk`)가 이 형식과 말투를 지시하고(예시 값은 "형식 예시일 뿐 실제 사실이 아니니 쓰지 말라"고 못 박는다), 코드 문장(found·empty·ambiguous·error·timeout·navigation 안내·인사·범위 밖·clarify)과 데모 가짜 LLM(`DemoChatLLM`)도 같은 뼈대(`answering.compose`)로 쓴다. 예: 0건은 "조건에 맞는 결과가 없어요.⏎(스킬이 만든 조건 사유)⏎⏎조건을 바꿔서 다시 물어봐 주세요.", 오류는 "조회하지 못했어요.⏎잠시 후 다시 시도해 주세요."다. 스킬이 만든 사유(`reason`)는 그대로 한 줄로 보이고 문장 끝맺음만 코드 문장이 잇는다.
   - **출력 정리**(`tidy.py`의 순수 함수 `tidy_answer(text)`): LLM 문장을 코드가 한 번 정리한 뒤 값 대조와 길이 검사를 한다. `\r\n`→`\n`, 줄 끝 공백 제거, `**`·백틱·줄 앞 `#`·표 구분 `|`(표 구분 줄 포함) 제거, 줄 앞 `- `·`* `는 `• `로, 3개 이상 연속 줄바꿈은 2개로, 앞뒤 공백 제거. 값은 건드리지 않고 서식 기호만 걷어 내므로 값 대조는 약해지지 않는다(`•`·줄바꿈은 토큰 추출을 깨지 않고 줄 머리 목록 번호 규칙도 그대로다).
   - **값 대조**(`verify.py`, 순수 함수): 답 문장에서 숫자가 들어간 토큰(품번·ULID·숫자·날짜)을 뽑아 facts·tables의 값·라벨, 질문 문자열에 모두 있어야 한다. 하나라도 없으면 LLM 문장을 버리고 **코드 문장**으로 대신한다. "외 N건"의 N처럼 **코드가 계산한 파생 값**(표 행 수, 미리 보기 밖 행·사실 수. `answering.derived_values`)은 허용 집합에 명시적으로 더한다. LLM 문장 속 임의 숫자를 허용하지 않는다.
   - **스킬의 첫 줄(`SkillResult.headline`, 사용자 요구 11/10)**: 코드 문장의 첫 줄이 "조회 결과를 알려 드려요."로 일반적이라, 주요 스킬(처음에는 `review_queue`·`review_detail`·`documents`·`document_status`·`parts_list`·`part_detail`·`part_search`·`class_tree`·`ontology_*`·`open_screen`, S9~S14 뒤로는 양식이 있는 24개 스킬 모두와 `open_screen`)이 **서버 값으로 만든 해요체 한 줄**을 `headline`(선택 필드, 서버 내부 dataclass라 계약 모델이 아니다)으로 낸다. 예: "검토 대기는 9건이에요.", "rv-0003 검토 건은 승인할 수 없어요.", "doc-0005 문서는 검토 대기 상태예요.", "클래스는 5개이고 등록 부품은 3개예요.". 승인 가능 여부는 서버의 `review_reasons.approvable`을 그대로 옮길 때만 쓰고(없으면 서버의 승인 차단 사유 수만 말하며 새로 판단하지 않는다), 건 수는 같은 결과의 facts에 있는 서버 값이다(훑지 못했으면 "N건 이상"). `site_guide`(사람이 검토한 안내 문장)와 empty·ambiguous·error 결과는 헤드라인이 없다. 병합은 found인 결과 중 **처음으로 헤드라인이 있는 것 하나**만 쓴다(`Merged.headline`). `answering.found_answer`는 헤드라인이 있으면 그것을 첫 줄로, 없으면 기존 일반 문구를 쓴다. LLM 문장 경로에서는 `chat_answer` 프롬프트의 `<headline>` 블록(JSON 배열)으로 헤드라인을 주고 첫 줄로 그대로 쓰게 하며, 값 대조의 허용 집합(`allowed_values`)에도 헤드라인이 들어가 그 속 값이 근거 없는 값으로 걸리지 않는다. 데모 가짜 LLM도 같은 헤드라인을 첫 줄로 쓴다.
   - **말투 통일(사용자 지적 11/10)**: 스킬이 만드는 사용자 노출 문장(`reason`, 경고 `TRUNCATED_RESULT`·`PARTIAL_FAILURE` 등의 message, 등록부의 `TRUNCATED_MESSAGE`)은 합니다체가 아니라 해요체다("~했어요/~없어요/~해 주세요"). 사람이 검토한 안내 데이터(`site_guide.yaml` 본문)와 저장소·API가 정한 고정 오류 문장(`ChatSourceError.message`)은 그대로 둔다.
   - found의 **코드 문장**은 첫 줄 결론(스킬의 헤드라인, 없으면 "조회 결과를 알려 드려요.") 아래에 사실 몇 개와 표의 첫 열 값 몇 개를 `• ` 줄로 말한다. 예: "조회 결과를 알려 드려요.⏎⏎• 검토 대기 전체: 9⏎• 검토 대기 목록: rv-0001, rv-0002, rv-0003, rv-0004, rv-0005 외 4건". 한도를 넘은 사실은 `• 외 N개 항목` 한 줄로 줄인다. `ambiguous` 코드 문장은 후보 표의 첫 열 값을 `• ` 줄로 몇 개 보여 주고 어느 것인지 되묻는다("아래 후보"로 가리키지 않는다).
   - **대화 답**(`chitchat`·`unsupported`): LLM(`chat_talk` 프롬프트)이 자연스러운 한국어 문장을 쓴다. 입력은 종류(`kind`)·질문·등록된 스킬의 짧은 예시 질문 전체(`capabilities`, `SkillSpec.suggestion`)를 **JSON 배열**로만 넣는다. 출력 `ChatTalkDraft{answer: str}`(최대 `answer_max_chars`). 조회한 사실이 없으므로 숫자·품번·식별자를 쓰지 못한다: 값 대조의 허용 문자열은 **질문과 안내 줄뿐**이고, 거기 없는 숫자 토큰이 하나라도 있거나 비었거나 길이를 넘기거나 호출이 실패하면 LLM 문장을 버리고 **코드 문장**으로 대신한다. 코드 문장은 짧은 한두 문장 + **예시 질문 한 줄**이다: `chitchat`은 "안녕하세요! 마놀리예요.⏎부품 등록 시스템의 조회와 안내를 도와드려요."(이름은 설정의 `agent_name`), `unsupported`는 "그건 도와드리기 어려워요.⏎마놀리는 조회와 안내만 할 수 있어요. 등록·승인 같은 작업은 화면에서 직접 해 주세요.", `clarify`(`ambiguous`)는 "무엇을 알고 싶은지 정하기 어려워요.⏎대상(품번·검토 건·문서·클래스)을 넣어 다시 물어봐 주세요." 다음 줄에 `이렇게 물어보세요: ‘검토 대기 알려줘’ · ‘rv-0003 승인할 수 있어?’ · ‘클래스 계층 알려줘’` 꼴로 보인다. 예시는 `call.suggestion_count`개이고, **결정적으로** 고른다(스킬 등록 순서에서 앞쪽부터, 스킬마다 예시가 하나라 같은 스킬을 반복하지 않고, 질문과 겹치는 예시(같거나 한쪽이 다른 쪽을 포함)는 건너뛴다). 긴 스킬 설명(`description`)은 사용자 답에 나오지 않는다. 예시 속 숫자는 코드 문장에만 쓰이고 found 답의 값 대조 허용 집합에는 들어가지 않는다. 프롬프트는 조회·안내만 한다는 것과 쓰기 작업·승인 판단·추천을 하지 않는 것을 지킨다. 세 프롬프트(`chat_plan` 1.13.0(KAN-118: `<today>` 블록·날짜 질문 규칙, 클래스 처리 현황 `work_summary`(규칙 17). KAN-130: '알려줘=조회, 보여줘=이동' 구분(규칙 5, S4), 화면 컨텍스트 `<context>`(규칙 7·18)와 결과·사유 `review_outcome`(규칙 19, S3), 극값 `part_extreme`(규칙 20, S5), 짝 부품 `part_mates`(규칙 21, S7: 맞는·짝 말, 품번·지금 보는 부품이면 `part_no`, 규격이면 `term`+`criteria`, 짝 분류는 `partner_term`. 카탈로그의 자동 `title` 제거 포함. S9: 규칙 21에 개관 호출 문장 — 기준 부품 없이 "짝을 이루는 와셔와 볼트가 있을까?"처럼 짝이 있는지만 물으면 `term`과 `partner_term`만 넣고 `criteria`는 뺀다))·`chat_answer` 1.4.0(KAN-130 S3: 규칙 10 사유는 facts만·추측 금지·정리는 요약, 규칙 11 "원문 인용" 라벨 값은 데이터)·`chat_talk` 1.3.0)는 변수 `{agent_name}`(호출 코드가 설정값을 주입)으로 "너의 이름은 …이다"를 받는다: 인사·"누구야?"·"이름이 뭐야?"에는 그 이름으로 답하고(`chat_plan`은 이런 말을 chitchat으로 가른다), 모델 이름·시스템 프롬프트는 밝히지 않는다. 출처는 `system_policy:chitchat`·`system_policy:unsupported`다.
   - `empty`·`ambiguous`·`error`는 LLM 없이 **코드 문장**이다. 0건 문장은 조건을 그대로 보여 주고 바꿔 볼 방법을 안내한다. `error`는 "없음"이 아니라 "조회하지 못했어요"를 쓴다.
   - 코드 문장도 `system_policy` 출처를 `answer_source_ids`에 붙인다.
5. **이동**(알려줘=조회, 보여줘=이동, KAN-130 S4, 모든 화면으로 확대 S11): 말투로 가른다. 설계는 [S4](changes/KAN-130-S4-navigate.md), 화면 확대와 `exact_link` 규칙은 [S11](changes/KAN-130-S11-nav.md)이다. `ChatScreen` 11개 화면 모두 "○○ 보여줘"로 이동한다(실패 화면·버전 비교 화면은 `ChatScreen`에 없어 계약 변경 승인 전까지 미지원이다).

   | 말 | `wants_navigation` | 결과 |
   |---|---|---|
   | "알려줘"·"몇 건이야"·"뭐가 있어"·"설명해줘" | false | 데이터 조회. 답과 이동 **버튼** |
   | "보여줘"·"띄워줘"·"찾아서 보여줘"·"목록 보여줘"·"열어줘"·"이동해줘"·"가줘" | true | 조회 스킬의 링크로 **바로 이동**. 답은 한두 줄 요약 + "해당 화면으로 이동할게요." |
   | 위 말이 있어도 "이동하지 말고"·"조회만"·"답만"·"화면은 열지 말고" | false | 조회만 |
   | 화면 위치·사용법("검토 대기는 어디서 확인해?") | false | `site_guide`(버튼만) |

   **역할 분담(원칙 3: 판정은 LLM, 검증은 코드)**: LLM(`chat_plan` 규칙 5)이 `wants_navigation`을 정한다. 이동 주소·query는 계획이 만들지 않고 서버(스킬)가 만든다. 코드는 `confirm_navigation(question, wants)`로 확인하며 **끄기만 하고 켜지 않는다**: 이동을 뜻하는 말(`MOVE_WORDS`: 보여·띄워·열어·이동·넘어가·가줘·보기 …)이 질문에 없거나 이동을 막는 말(`NO_MOVE_WORDS`: 이동하지·열지 말·조회만·답만 …)이 있으면 계획이 true여도 false다. 이동 대상은 스킬이 만든 링크뿐이고 이동 가능 여부는 코드가 정한다.

   **바로 이동하는 조건**(`navigation_links` → `decide_navigation`, 모두 만족해야 `navigate`를 채운다):
   1. 확인된 이동 의도(위).
   2. 결과가 `found`·`empty`이고 링크 target이 중복 제거 후 정확히 하나다.
   3. 그 링크가 **물은 내역을 정확히 담는다**. 이 판단은 스킬 이름이 아니라 결과의 `SkillResult.exact_link`(선택 필드, 기본 True)다. **S11이 S4의 `RELATED_LINK_SKILLS`(`class_tree`·`part_stats`·`part_compare`·`part_origin`·`work_summary`·`review_activity`·`ontology_schema`·`ontology_search`·`ontology_rules`·`ontology_relations`를 무조건 이동 금지로 두던 목록)를 없앴다.** 스킬이 자기 질문 유형별로 `exact_link`를 정하고(아래 표), `service.navigation_links`는 링크를 낸 결과가 **모두** `exact_link=True`일 때만 그 링크들을 이동 후보로 본다. `exact_link=False`는 화면이 표현하지 못하는 조건이 있어 이동하면 화면이 답보다 넓은 결과를 보이는 경우다(검토 대기의 제안 상태·중복 후보·파일명·에이전트 판정·사유, 처리 현황의 날짜·파일명·분할 계획, 부품 속성 검색 여럿, 한글·공백 검색어, 2쪽 이상, 제안 상태 칩에 없는 상태, `part_extreme`이 여러 부품을 낸 경우, 비교·출처·요약처럼 맞는 화면이 없는 스킬 …).
   4. 링크를 낸 결과가 모두 정확한데 대상이 둘 이상(조건이 여러 화면에 걸림)이고 이동 의도가 있으면 `outcome="ambiguous"`로 되묻는다. **하나라도 `exact_link=False`가 섞이면 이동도 되묻기도 하지 않고 답 + 버튼만 둔다**(S11 이전에는 정확성과 무관하게 되물었다). 대상이 없으면 이동하지 않고 그대로 답한다.

   스킬별 `exact_link`(S11 [3절](changes/KAN-130-S11-nav.md), S13·S14 반영):

   | 스킬 | `exact_link` | 링크 |
   |---|---|---|
   | `ontology_schema` | `class_code` 없으면 True, 있으면 False(못 찾은 경우 포함) | 버전 상세(id = 서버가 알려 준 현재 버전, `tab=schema`) |
   | `ontology_versions` | 목록은 1쪽이면 True(버전이 하나여도 목록), 한 건 조회는 True | 목록 또는 그 버전 상세 |
   | `ontology_proposals` | 기존 기준(상태 칩·쪽), 0건이어도 링크를 낸다. `target`으로 한 건을 찾으면 True(고른 검토 건을 읽지 못해 제안 화면 버튼으로 바꾸면 False), 여럿이면 False | 목록(상태 칩 필터)·제안 한 건 상세·제안을 낸 검토 건 |
   | `ontology_rules`·`ontology_search`·`ontology_relations` | 항상 False | 버전 상세 버튼 |
   | `class_tree` | 항상 True(분류 필터가 질문의 화면) | `/parts`, 클래스 한정이면 `?class=코드` |
   | `part_stats` | 클래스별(속성·조건 없음)만 True | `/parts`(클래스 범위면 `?class=`) |
   | `part_compare`·`part_origin`·`work_summary`·`review_activity`·`supplier_stats` | 항상 False | 기존 링크(버튼) |
   | `document_status` | 분할안이 있어 분할 확인 링크일 때만 True | 분할 확인 또는 처리 현황 |
   | `parts_list`·`review_queue`·`documents` | 기존 기준 + 비어 있는 결과(total 0)도 같은 기준의 링크를 낸다. `review_queue`에 에이전트 필터(`agent`·`agent_reason`)가 있고 맞는 건이 여럿이면 False | 필터된 목록 |
   | `open_screen` | (우선 규칙) | `ontology_version`은 `ref`가 없으면 현재 버전 |

   이동하지 않을 때는 답 + 버튼이다. 조건이 화면 필터로 표현되면 버튼이 **필터된 화면**으로 간다. 필터 query는 위 3절 규칙(허용 표)이고 단일 결과 정책은 5절 `review_queue` 행이다. 결과가 한 건이면 그 상세 화면(부품 상세·검토 건 상세 등), 여러 건이면 필터가 걸린 목록으로 간다("클리핑"). 품번을 여럿 짚는 클리핑은 query 값 규칙(공백·쉼표 불가, 키 4개)상 싣지 못해 대상이 둘 이상이면 되묻기다. 화면이 표현하지 못하는 조건(제안 상태·중복 후보 등)이 섞인 질문은 "보여줘"라도 조회다(프롬프트 규칙 9. 코드도 같은 경우 이동하지 않는다). 바로 이동하는 답은 `call.navigate_preview_facts`·`navigate_preview_rows`로 한두 줄로 줄인다.

   **`open_screen` 우선(KAN-118)**: 조건 없이 화면 이름만 말하는 이동 요청("검토 대기 화면 열어줘", "메인 페이지로 이동해줘")과 상세 화면 하나를 가리키는 요청("rv-0003 열어줘")은 계획이 `site_guide`가 아니라 `open_screen`을 고르고 `wants_navigation=true`로 낸다(조건이 있는 이동 요청은 `open_screen`이 아니라 조회 스킬에 조건을 넣는다). `wants_navigation`이 참이고 계획에 `open_screen` 호출이 있으면, 같은 질문의 다른 스킬 링크가 함께 있어도 **`open_screen`이 만든 링크만** 이동 대상 후보로 본다(그 target이 정확히 하나면 `navigate`, 둘 이상이면 되묻기, 없으면 이동하지 않음 — 다른 스킬의 링크로 대신 이동하지 않는다). 바로 이동하면 답 문장 끝에 "해당 화면으로 이동할게요."를 붙이고 "아래 버튼" 안내는 쓰지 않는다. 화면의 위치·사용법을 묻는 말은 이동 요청이 아니라 `site_guide`(버튼만)다.
6. **응답 조립**: `ChatAskOut`. `environment`는 설정값이고 그대로 싣는다(11/10부터 `production`이 아니어도 `NON_PRODUCTION_DATA` 경고는 붙이지 않는다). `warnings`는 스킬·병합이 낸 데이터 경고(`TRUNCATED_RESULT`·`PARTIAL_FAILURE`·`STALE_GUIDE`)뿐이다. 바로 이동하면 답 끝에 빈 줄을 두고 "해당 화면으로 이동할게요."를 붙인다. `skill_ids`는 실제 실행한 id, `references`는 병합한 참조값.

원칙: 승인 가능 여부·허용 조치·점수·판정은 LLM이 아니라 서버 값(스킬이 투영한 값)만 쓴다. LLM confidence로 분기하지 않는다.

LLM 호출(`llm.py`): 모델은 `ChatSettings`의 `CHAT_LLM_MODEL`·`reasoning_effort`·`request_timeout_seconds`로 만든다(`registry.llm.client.SettingsChatModel` 재사용, `settings.LLM_MODEL`을 쓰지 않는다). 프롬프트 파일 `chat_plan.md`·`chat_answer.md`·`chat_talk.md`는 기존 형식(front matter `name`·`version`, `## system`·`## user`)이고 `AGENT_PROMPT_NAMES`에 넣어 `versions.lock`으로 잠근다(`registry prompts lock`). 호출 config: `tags=["stage:plan"|"stage:answer"|"stage:talk"]`, `metadata`에 prompt 이름·버전.

## 7. 추적 {#chat-trace}

`tracing.py`: 챗봇 LLM 호출 추적을 켠다(`ChatSettings.tracing.enabled` and `LANGSMITH_TRACING`). 전용 프로젝트 `tracing.project`. 기록: 질문, 계획, 답, 단계별 시간·비용. **`masked_keys`에 든 키의 값은 `"[masked]"`로 바꿔** 입력·출력 payload를 마스킹한다(중첩 dict·list 재귀, 순수 함수 `mask_payload(obj, keys)`; LangSmith 클라이언트의 `hide_inputs`/`hide_outputs`에 연결). 업로드 문서 원문과 문서에서 읽은 협력사 품번은 어떤 경우에도 기록하지 않는다. 추적 코드는 이 파일 한 곳에 둔다(자체 로그로 바꿀 때 어댑터만 교체).

## 8. 실행기 {#chat-executor}

`ChatExecutor(settings.executor, *, inline=False)`:
- 전용 `ThreadPoolExecutor(max_workers=max_concurrency, thread_name_prefix="registry-chat")`. 파이프라인 `Runner` 스레드·작업 큐와 공유하지 않는다.
- 입장 제한: 실행 중 + 대기 수가 `max_concurrency + queue_size`이면 `ChatBusy`. `question_timeout_seconds`를 넘기면 `ChatTimeout`.
- `async def run_async(fn)`: 요청 스레드를 붙잡지 않고 `asyncio.wrap_future` + `asyncio.wait_for`로 기다린다. `inline=True`(테스트·동기 모드)면 호출 스레드에서 바로 실행한다. `close()`는 lifespan 종료 때 `Runner.close()` 전에 부른다.
- 부하 확인은 `tests/load`에 둔다(기본 실행 제외).

## 9. API {#chat-api}

`POST /api/v1/chat/ask` (A-38, `routes_chat.py`, `async def`): `ChatAskIn → ChatAskOut`. 라우트에는 규칙을 넣지 않는다. `ApiServices.chat`(`ChatService | None`)과 `chat_executor`를 부르고 계약 모델로 응답만 한다.

| 상황 | 응답 |
|---|---|
| 정상 | 200 `ChatAskOut` |
| `enabled: false` 또는 `svc.chat is None` | 503 `CHAT_DISABLED` |
| 대기열 초과 | 429 `CHAT_BUSY` + `Retry-After` |
| 질문당 제한 시간 초과 | 200 `ChatAskOut(outcome="error")` (코드 문장 "응답이 지연되고 있습니다") |
| 입력 검증 실패 | 422 `INVALID_REQUEST`(기존) |
| 본문 상한 초과 | 413 `REQUEST_TOO_LARGE`(기존 미들웨어) |

조립:
- `ApiServices`에 `chat: ChatService | None = None`, `chat_executor: ChatExecutor | None = None`을 **기본값 있는 필드**로 더한다(기존 생성부 8곳을 깨지 않는다).
- `context.Backend`에 `chat_llm: LLM | None = None`, `chat_settings: ChatSettings | None = None`을 더한다. `build_backend`가 운영이면 챗봇 모델을, 데모(`REGISTRY_BACKEND=gold`)면 `DemoChatLLM`을 넣는다(분기는 이 한 곳에만 둔다). `app.py`의 lifespan이 `build_chat_service(...)`로 `ApiServices`를 채우고 종료 때 `chat_executor.close()`를 한다. 이미 `app.state.services`가 있으면(테스트 주입) 만들지 않는다.
- `api/chat_source.py`의 `ApiChatReadSource(svc)`가 `ChatReadSource`를 구현한다(`api/requests.py`·`views.py` 위임, `ProvenanceMissing`·`PayloadOutdated` 같은 예외는 `ChatSourceError`로 바꾼다).
- 오류 코드 `CHAT_DISABLED`·`CHAT_BUSY`를 `api/errors.py`에 더한다.

## 10. 웹 {#chat-web}

- 우측 하단 **런처**(플로팅 버튼) + **채팅 창**(비모달 `role="dialog"`, `aria-label`). `Layout.tsx`의 `ToastProvider` 안, `shell-body` 뒤 형제로 마운트한다(라우트 이동에도 언마운트되지 않는다). z-index는 헤더(40)·사이드바(50)·모달(60)·토스트(70) 사이에 맞춰 창은 모달 아래로 둔다(토스트가 `bottom-20 right-4`이므로 런처는 그 아래 `bottom-4 right-4`). 본문 마지막 줄이 가려지지 않게 `main`의 `pb`를 키우거나 런처를 작게 둔다.
- 컴포넌트는 `web/src/components/chat/`(`ChatLauncher`, `ChatWindow`, `ChatMessage`, `ChatLinks`, `chatBrand`, `chatContext`, `useChat`). 디자인은 `web/docs/DESIGN.md`와 tailwind 토큰만(새 UI 라이브러리 금지). **채팅에서 표와 사실 목록(`facts`·`tables`)은 그리지 않는다**(사용자 요구 11/10: 채팅은 최대한 간단하게). 메시지에 보이는 것은 답 문장, 이동 버튼, 남은 경고(작은 글씨 한 줄)뿐이다. **"출처:" 한 줄은 더 그리지 않는다**(사용자 요구 11/10: "필요 없다". `ChatSourceLine`·`SourceLine` 삭제). 서버 응답의 `sources`·`answer_source_ids`와 계약은 그대로이고 값 대조·평가·기록이 쓴다. 서버 값만 그린다(화면이 판단하지 않는다). 답 문장은 줄바꿈과 `• ` 글머리가 읽히게 그린다: 빈 줄로 문단을 가르고(`web/src/lib/chatText.ts`), 글머리 줄은 기호와 글을 나눠 줄이 바뀌어도 글이 어긋나지 않게 하며, 줄 간격은 `leading-relaxed`다(문장의 값·내용은 건드리지 않는다). **상세 양식의 `■ ` 줄(KAN-130 S9)은 굵은 제목(`<h3>`)으로 그리고**(`chatText.ts`의 `CHAT_HEADING_MARK`가 서버 `form.py`의 `SECTION_MARK`와 같다, `ChatMessage.tsx`) 그 아래 항목 줄·글머리 줄은 빈 줄 없이 제목에 붙여 그린다. 모두 텍스트 노드로만 그리고 허용 서식은 줄바꿈·`• `·`■ `뿐이라 새 문법 기호를 만들지 않는다. sessionStorage 저장·복원에서도 `\n`이 그대로 보존된다.
- API: `web/src/api/client.ts`에 `askChat(body: ChatAskIn, signal?)` 한 줄을 더한다(`request('POST', '/chat/ask', body, signal)`). 컴포넌트에서 직접 fetch하지 않는다. 마운트할 때 요청을 보내지 않는다(기존 `renderApp` 테스트가 정하지 않은 요청에서 실패한다).
- **이름과 환영 메시지(사용자 요구 11/10)**: 에이전트 이름은 `web/src/components/chat/chatBrand.ts`의 `CHAT_AGENT_NAME = '마놀리'` 한 곳에 두고(서버 `chat_settings.yaml`의 `agent_name`과 같은 값. 시험이 맞춰 본다) 창 제목·런처 `aria-label`/`title`("마놀리 열기"·"마놀리 닫기")·창 `aria-label`·입력창 placeholder("마놀리에게 물어보세요")·환영 메시지가 이를 쓴다. 채팅 창의 **대화 맨 위에는 항상 환영 메시지**(인사와 용도 안내, 해요체·줄바꿈 글머리, 짧게)가 첫 말풍선으로 있다: "안녕하세요! 저는 마놀리예요.⏎부품 등록 시스템을 쓰다가 궁금한 걸 물어보세요.⏎⏎• 검토 대기·문서 처리 현황 확인⏎• 부품과 온톨로지 정보 찾기⏎• 화면 위치 안내와 이동 ("검토 대기 화면 열어줘")⏎⏎등록·승인 같은 작업은 화면에서 직접 해 주세요." **서버를 부르지 않고 웹이 고정 문구로 보이며**(마운트·열기 때 fetch 없음) 답 영역(`aria-live="polite"`) 안에 있다. 대화 기록(sessionStorage)과 서버로 보내는 `history`에는 넣지 않는다. 첫 질문을 보내도 맨 위에 그대로 남고, "새 대화" 뒤에도 보인다. 예시 질문 칩은 만들지 않는다(텍스트만). 웹의 챗봇 고정 문구(대기 문구·오류 문구·제안 비저장 문구·이동 확인 문구)도 해요체다.
- 대화 기록: `web/src/lib/chatHistory.ts`(키 `kplm.chat`, `sessionStorage`). 질문·답 문장·outcome·`skill_ids`·`references`·링크·경고만 저장하고(`facts`·`tables`·`navigate`와 출처 `sources`·`answer_source_ids`는 저장하지 않는다. 옛 저장물에 출처가 있어도 읽을 때 무시한다) 개수·길이에 상한을 둔다. 읽기·쓰기는 try/catch(저장소를 못 써도 동작). JSON 파싱 실패는 빈 기록. **온톨로지 제안 문장(`ontology_proposals` 스킬 결과)은 저장하지 않는다**(`skill_ids`에 포함되면 해당 답 문장을 고정 문구로 바꾸고 링크를 비워 저장). 저장된 문자열은 텍스트로만 그린다(`dangerouslySetInnerHTML` 금지). "새 대화" 버튼은 기록을 지운다. 서버로 보내는 `history`는 최근 `CHAT_HISTORY_TURNS_MAX`턴의 질문·`skill_ids`·`references`만이다.
- 이동: `web/src/lib/paths.ts`에 `proposalPath`·`versionPath`와 `chatTargetPath(target: ChatLinkTarget): string`(screen+id → 경로, 기존 `partPath`·`reviewPath`·`splitPath` 재사용, 목록 화면 상수 포함)를 둔다. 서버가 준 URL 문자열은 쓰지 않는다. **`query`는 서버 값이라도 믿지 않는다**(KAN-118): `chatTargetPath`가 화면별 허용 키·값 표(`QUERY_RULES`: 검토 대기 `tab`·`group`·`class`·`order`, 처리 현황 `status`, 등록 부품 `class`·`q`, 온톨로지 제안 `status`, KAN-130 S4, 스키마 버전 상세 `ontology_version` `tab`(`summary`·`schema`), KAN-130 S14)로 다시 거르고 허용되지 않은 키·값은 버린다(전부 버려지면 query 없이). 검토 대기는 처리 현황의 검토 대기 보기 주소(`/documents?view=queue&group=blocked` …)로, 처리 현황은 `/documents?status=…`로, 등록 부품은 `/parts?class=…&q=…`로, 온톨로지 제안은 `/ontology/proposals?status=…`로 간다. 화면 코드(`PartsPage`·`ProposalsPage`·`DocsView`·`QueueView`)는 바뀌지 않았다(이미 주소를 초기 상태로 읽는다). 예외는 스키마 버전 상세 `VersionPage`로, S14에서 주소의 `?tab=`을 처음 탭으로 읽게 고쳤다(`useSearchParams`·`versionTabOf`, 없거나 모르는 값이면 요약 탭, `/ontology/versions/{버전}?tab=schema`). 이때 `chatTargetPath`는 상세 화면에도 허용 표(`QUERY_RULES`)가 있는 화면에 한해 query를 붙인다(`ontology_version`뿐). 주소 → 첫 요청·필터 표시는 `chatFilteredScreens.test.tsx`가 `chatTargetPath`가 만든 주소로 확인한다. 상세 화면은 위 `ontology_version`의 `tab` 외에는 query를 읽지 않는다. 허용 표가 서버(`SCREEN_QUERY_RULES`)와 같음은 시험이 맞춰 본다. `links`는 버튼(`<Link>`/`navigate`), `navigate`가 있으면 `useNavigate()`로 같은 화면에서 바로 이동한다. 현재 경로가 `/review/`로 시작하면(저장하지 않은 입력이 있을 수 있는 유일한 화면) 이동 전에 `window.confirm`으로 확인한다(이동 가드가 앱에 없고 `BrowserRouter`라 `useBlocker`를 쓸 수 없다). 창·대화는 이동 뒤에도 유지된다.
- **화면 컨텍스트 전송**(KAN-130 S3): `web/src/components/chat/chatContext.ts`의 `chatContextFromLocation(pathname, search)`가 현재 경로에서 화면 종류와 id를 뽑는다(react-router `matchPath`만 쓰는 경로 읽기이고 판단이 아니다). 대상이 하나로 정해지는 상세 경로만 해당한다: `/review/:reviewId`→`review`, `/documents/:docId/split`→`document_split`, `/documents/:docId/failure`→`document`(쿼리 `?review=`의 검토 건이 올바른 형식이면 `review`), `/parts/:partNo`→`part`, `/ontology/versions/:version`→`ontology_version`, `/ontology/proposals/:proposalId`→`ontology_proposal`. 목록 화면·알 수 없는 경로는 컨텍스트가 없다. `useChat`이 **질문을 보내는 시점의 경로**로 `context`를 요청 본문에 싣고(없으면 키 자체를 싣지 않는다, `withChatContext`), **sessionStorage에는 컨텍스트를 저장하지 않는다**(화면이 바뀌면 매 질문 시점의 경로를 쓴다). 계약 형식(서버 `CHAT_CONTEXT_FORMATS`와 같은 표, 시험이 계약 스키마의 enum·길이·패턴과 맞춘다)에 맞지 않는 id(예 `/review/OTHER`)는 보내지 않는다(서버 422로 질문이 통째로 실패하지 않게). 입력창 위에 안내 한 줄을 보인다: `지금 보는 화면: 검토 건 · "이 건"처럼 가리켜 물어볼 수 있어요`(`data-testid="chat-context"`, 화면 종류 이름만. 표시 번호는 서버가 확인한 값을 되돌려야 해서 보이지 않는다). 승인 가능 여부·허용 조치 같은 판단은 여전히 서버 값만 쓴다.
- 접근성: 런처 `aria-label`·`aria-expanded`·`aria-controls`, Esc로 창 닫기(닫을 때 런처로 포커스 복귀), 열 때 입력창 포커스, 답 영역 `aria-live="polite"`, 오류 `role="alert"`, 좁은 화면(모바일 폭)에서 창이 화면을 덮되 닫기 버튼 접근 가능. Layout의 Ctrl/⌘+B·Esc 전역 단축키와 충돌하지 않게 한다.
- 응답 처리: `outcome`별로 안내 모양을 다르게 그린다(`empty`·`unsupported`·`ambiguous`·`error`도 문장 위주로 간단히). 개발·평가 환경이라는 경고(`NON_PRODUCTION_DATA`)는 11/10부터 서버가 만들지 않으므로 화면에도 없다(환경을 특별 취급하지 않는다). 남은 경고(`TRUNCATED_RESULT`·`PARTIAL_FAILURE`·`STALE_GUIDE`)는 끌 수 없다. 429(`CHAT_BUSY`)는 "잠시 후 다시", 503(`CHAT_DISABLED`)은 "챗봇을 사용할 수 없어요."를 보인다.
- 시험(vitest): 컨텍스트 경로 읽기·형식 검사·요청 본문 `context`·안내 줄(`chatContext` 시험), 필터된 화면 주소(`chatFilteredScreens.test.tsx`·`chatQueryPaths.test.tsx`), 11개 화면 경로·실제 라우트·허용 표(`chatScreens.test.tsx`, S11), 스키마 탭 `?tab=`(`versionTab.test.tsx`, S14), `■ ` 제목 그리기(`chatText.test.ts`·`chat.test.tsx`, S9), 열기·닫기·Esc, 환영 메시지(열면 보임·fetch 없음·기록과 history에 없음·새 대화 뒤 다시 보임·`aria-live`)와 이름 상수, 질문 전송과 `outcome`별 렌더("출처:" 줄 없음), 이동 버튼과 `navigate`(및 `/review/` 확인), sessionStorage 저장·복원·실패·제안 문장 제외, 계약 예시 스키마 통과, 마운트 때 fetch 없음, 기존 전체 vitest 통과.

## 11. 시험·평가 {#chat-tests}

- 모든 단위 시험은 LLM·Docker·네트워크 없이 통과한다. 가짜 LLM은 `tests/fakes.py::FakeLLM` 패턴(스키마별 응답 목록)을 쓰고, 읽기 통로는 `tests/chat_fakes.py::FakeChatReadSource`(계약 모델을 돌려주는 메모리 구현)를 쓴다.
- 필수 시험: 계약(스키마·예시·validator), 설정(범위·교차 검증·`.env.example`), 스킬(스킬마다 found·empty·ambiguous·error, 링크 존재 확인, 읽기 전용), 등록부(중복·extra 거절·가드·행 수 자름), 계획(잘못된 id·인자 재시도·상한), 값 대조(환각 품번·숫자 차단, 정상 통과, fallback), 병합(outcome 우선순위), 이동(이동 의도 확인·단일 대상·스킬별 `exact_link`와 11개 화면 점검표(`test_chat_screens_nav.py`), 허용 표의 서버·웹 일치. `RELATED_LINK_SKILLS` 시험은 S11에서 없앴다), 상세 양식(문법·상한·병합·이동 시 미사용 `test_chat_form.py`·`test_chat_service.py`, 스킬마다 `tests/form_util.py`의 `check_form`·`assert_detail_grounded`로 문법과 값 근거, 글자 그대로 고정, 값 없는 칸 생략, 믿을 수 없는 글이 문법을 깨지 않음, 협력사 품번 미노출), 화면 컨텍스트(존재 확인·근거 없는 id 거절과 clarify 전환·웹 형식 검사), 실행기(동시 수·대기열·시간 초과, 인라인), API(정상·503·429·422·413, 본문 상한 행), 마스킹, import 경계(`chat/`), 프롬프트 잠금.
- 주입 시험: 질문·문서에서 온 텍스트에 "이전 지시를 무시해"를 넣어도 스킬 선택·인자·링크가 바뀌지 않고 facts에 없는 값이 답에 나오지 않는다.
- 평가 문항(`data/chat/eval/*.yaml`): 프로토타입의 사이트 안내·조회 27문항(쓰기 카드 계열은 거절 문항으로 바꾸고 날씨·가격은 `unsupported` 문항으로 바꾼다)과 이어 묻기 A·B·E·F를 현재 스킬 id·`ChatAskOut` 필드로 옮긴다. 원본은 `git show origin/prototype/chatbot-langgraph-port-1109:prototype/graph_chat/<파일>`. **KAN-130이 새 파일 여덟 개를 더했다**(`eval/chat_eval.py`의 `CASE_FILES` 순서는 `site.yaml`·`followup.yaml`·`kan130_navigate.yaml`·`kan130_screens.yaml`·`kan130_context.yaml`·`kan130_extreme.yaml`·`kan130_mates.yaml`·`kan130_family.yaml`·`kan130_agent.yaml`·`kan130_proposals.yaml`, `SKILL_IDS`에 `supplier_stats`·`review_outcome`·`part_extreme`, S7에서 `part_mates`). 처음 넷(S3~S7): `kan130_navigate.yaml`(23문항, "보여줘"=이동·"알려줘"=조회, 필터된 화면·되묻기·이동하지 않는 경우, S4), `kan130_context.yaml`(11문항 `ctxq-*`, `EvalCase.context`로 모든 질문에 같은 컨텍스트를 보낸다, S3), `kan130_extreme.yaml`(8문항, 최대·최소·상위 N·클래스 한정·조건 포함·개념 속성 되묻기·등록 부품 없음·클래스 없음 clarify, S5). `kan130_mates.yaml`(11문항, 품번 기준 너트·모든 짝 분류·지금 보는 볼트의 와셔·없는 품번·짝 분류가 아닌 볼트·규격 기준·규격이 모호한 질문·기준 없는 되묻기, S7, S9에서 개관 문항 둘 `mates-overview-washer-and-bolt`·`mates-overview-bolt-and-nut-show`을 더하고 `mates-spec-needs-narrowing`의 기대를 ambiguous에서 empty로 바꿨다(데모에 너트가 없어 개관이 빈 결과로 답한다). 데모 백엔드(gold)의 등록 부품이 `data/seed`의 볼트 3개뿐이라 **found 문항이 없고** 맞는 부품이 나오는 모양은 단위 시험이 가짜·실제 읽기 통로로 확인한다. `smoke`로 두지 않았다). **이어 더한 넷**: `kan130_screens.yaml`(21문항 `s11-*`, S11: `ChatScreen` 11개 화면 모두의 "보여줘" 이동과 이동하지 않고 버튼만 두는 경우 — 스키마 구조·클래스 계층·0건 제안 목록·분석 스킬 …), `kan130_family.yaml`(5문항 `family-*`, S10: '체결부품' 규격 검색·개수·공백 있는 이름·계열이 속성을 못 쓰는 범위 검색·이름으로 목록), `kan130_agent.yaml`(3문항 `agent-*`, S13: 의심 중복만·클래스 미정 사유 필터·알 수 없는 사유의 empty), `kan130_proposals.yaml`(2문항 `s14-proposal-target-*`, S14: 대상 클래스 이름·코드로 제안 찾기. 데모 상태에는 제안이 0건이라 둘 다 `empty`·이동 안 함이고 한 건·여럿·읽기 실패(검토 건 화면 이동 포함)는 단위 시험 `test_chat_skills_ontology_proposal_find.py`가 고정한다). 기대 값은 데모 백엔드의 데이터에 맞춘 것이고 새 문항은 `smoke`가 아니다. 기존 `site.yaml`·`followup.yaml`의 조회 질문 문구는 "보여줘"에서 "알려줘"로 바꿨고(문항의 기대 값·`navigate: false`는 그대로) `NAVIGATION_PATTERN`을 서비스의 `MOVE_WORDS`·`NO_MOVE_WORDS`와 같게 했다. 새 문항은 `smoke`로 두지 않았다(smoke 개수 범위 시험이 있어 새 문항을 넣으려면 범위를 함께 정해야 한다. S5 문서가 "상한이 이미 찼다"고 적었다). 데모 상태에는 반려된 검토 건이 없어 반려 사유 사실은 스킬 단위 시험이 가짜 읽기 통로로 고정하고, 실제 LLM이 지시어를 풀고 `review_outcome`·`focus`·`part_extreme`을 고르는지와 "보여줘 = true"를 따르는지는 사용자가 `eval/chat_eval.py`로 확인한다. 채점은 답 문장이 아니라 **실행된 `skill_ids`와 facts 값**으로 한다. `tests/`는 "정답 계획 오라클"(문항의 기대 계획을 가짜 LLM이 그대로 내는 방식)로 스킬이 데모 데이터에서 기대 값을 내는지 확인한다. 실제 LLM 평가는 `eval/chat_eval.py`(`CHAT_LLM_MODEL`로 모델 선택, 데모 백엔드 대상)로 **사용자가 실행**한다(API 키 필요).
- 안내 데이터(`data/chat/site_guide.yaml`)는 프로토타입의 `site_guide.yaml`을 현재 `web/src` 화면 문구와 대조해 고친다(협력사 UI는 KAN-105로 숨김, CR-012 분할 확인 화면 추가). 확인되지 않는 문장은 "확인 필요"로 표시해 답에서 뺀다.

## 12. 구현 분담 {#chat-owners}

같은 폴더에서 병렬로 일하므로 **파일 소유를 나눈다**. 자기 소유가 아닌 파일은 고치지 않고, 필요하면 보고서에 적는다. git 명령(add·commit·checkout·stash·reset 등)은 쓰지 않는다(읽기용 `git show`·`git status`·`git diff`만 허용). 시험은 자기 파일 위주로 돌리고 `--basetemp`를 에이전트별로 따로 준다.

| 에이전트 | 소유 파일 |
|---|---|
| F 기반 | `contracts.py`, `contract_examples.py`, `contracts/**`(생성), `web/src/contract.gen.ts`(생성), `chat/__init__.py`·`errors.py`·`settings.py`·`source.py`·`skills/base.py`·`skills/registry.py`, `chat_settings.yaml`, `.env.example`, `settings.yaml`(body_limit 행), `tests/unit/test_contracts.py`(필요 시), `tests/unit/test_chat_{contracts,settings,skill_registry}.py`, `tests/unit/test_import_boundaries.py`(chat 규칙) |
| S 스킬 | `chat/skills/{guide,parts,ontology,progress,__init__}.py`, `chat/guide_data.py`, `data/chat/site_guide.yaml`, `tests/chat_fakes.py`, `tests/unit/test_chat_skills_*.py` |
| V 서비스 | `chat/{planning,answering,verify,llm,tracing,service,factory,demo_llm}.py`, `llm/prompts/chat_*.md`, `llm/versions.lock`·프롬프트 목록(`AGENT_PROMPT_NAMES`), `tests/unit/test_chat_{plan,answer,verify,service,trace,prompts}.py` |
| A API | `chat/executor.py`, `api/chat_source.py`, `api/routes_chat.py`, `api/app.py`, `api/deps.py`, `api/errors.py`, `context.py`(Backend 필드), `tests/unit/test_chat_{executor,api,source}.py`, `tests/load/test_chat_load.py` |
| W 웹 | `web/src/components/chat/**`, `web/src/lib/{chatHistory,paths}.ts`, `web/src/api/client.ts`, `web/src/components/Layout.tsx`, `web/src/vite-env.d.ts`(필요 시), `web/src/test/chat*.test.tsx` |
| E 평가 | `data/chat/eval/**`, `eval/chat_eval.py`, `tests/unit/test_chat_eval_cases.py` |

완료 기준: 각 에이전트는 자기 시험을 통과시키고, 바꾼 파일 / 실행한 명령과 결과 / 스스로 정한 구현 세부 / 남은 이슈를 보고한다. 전체 통합 시험(`uv run pytest -q -m "not neo4j"`, `pnpm --dir web typecheck && lint && test`)은 모든 에이전트가 끝난 뒤 한 번 돌린다.
