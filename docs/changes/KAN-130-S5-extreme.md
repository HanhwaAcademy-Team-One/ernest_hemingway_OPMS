# KAN-130 S5: 한 클래스 안의 극값 부품 스킬 part_extreme

범위는 사용자 요구 "현재 볼트 중에 가장 긴 볼트가 뭐야"처럼 한 클래스(묶음) 안에서 수치 속성의 최댓값·최솟값 부품(상위 N개)을 묻는 질문에 답하는 새 스킬이다.
승인 범위 안(새 스킬·계획 프롬프트 규칙·`chat_settings.yaml` 새 키·데모 플래너·평가 문항)에서만 구현했다.
`ChatReadSource` Protocol 함수, `contracts.py`, Neo4j 모델, 운영 DB, 의존성, `settings.yaml`, `ontology/`는 바꾸지 않았다.

## 바뀐 점

| 항목 | 구현 |
|---|---|
| 새 스킬 | `src/registry/chat/skills/part_extreme.py`(`part_extreme`, 등록부 24번째). 인자: `term`(클래스 이름·코드. work_summary와 같은 `classfamily` 묶음 해석), `prop_key`(속성 코드·이름), `direction`(max·min, 기본 max), `limit`(상위 N, 기본 1), `criteria`(part_search와 같은 `CriterionArg`) |
| 계산 | 새 읽기 함수 없이 기존 통로만: `classes` → `search_properties` → `part_value_counts`(값 분포) → `search_parts`(범위 `min=max=값`, 허용오차 없음) → `parts_batch`(보이는 부품의 핵심 속성 값) |
| 설정 | `chat_settings.yaml skills.extreme_max_limit: 10`(상위 N 상한). `ChatSkillsSettings.extreme_max_limit`(1 이상, `EXTREME_LIMIT_SCHEMA_MAX`=100 이하, 필수 키), `SkillContext.extreme_max_limit`, `service.py::_run_skill` 배선 한 줄 |
| 계획 프롬프트 | `chat_plan.md` 규칙 20 추가(가장·제일·최대·최소·상위 N = part_extreme), 규칙 14의 part_stats 줄에 구분 한 문장. version 1.10.0 → 1.11.0, `registry prompts lock`으로 `versions.lock` 갱신 |
| 데모 | `data/chat/demo_plan.yaml`에 `part_extreme` 규칙(work_summary 규칙 바로 뒤, 부품 통계·온톨로지 "뭐야" 규칙보다 앞) |
| 평가 문항 | `data/chat/eval/kan130_extreme.yaml` 9문항(최대·최소·상위 2개·클래스 한정·조건 포함·개념 속성 되묻기·등록 부품 없음·클래스 없음 clarify). `eval/chat_eval.py`의 `CASE_FILES`·`SKILL_IDS`에 등록 |
| 스킬 수 23 → 24 | `test_chat_eval_cases`(`PRD_SKILL_IDS`)·`test_chat_prompts`·`test_chat_service`(`DEMO_IDS`)·`test_chat_skill_registry`·`test_chat_skills_common`·`eval/chat_eval.py`(`SKILL_IDS`) |

## 동작(스스로 정한 구현 세부)

- **클래스 묶음**: `match_family`로 용어 하나가 가리키는 최상위 일치 클래스들(roots, 서로 겹치지 않음)을 구한다. 클래스마다 `search_properties`로 속성과 조건을 풀고, 분포를 클래스별로 읽어 숫자로 합친다. roots가 `max_rows`개를 넘으면 앞쪽만 본다.
- **속성 해석**: 코드·이름이 정확히 맞는 것이 먼저(`match_text`), 없으면 라벨의 일부가 맞는 **수치 속성**(예 '지름' → '플랜지 지름'). 둘 이상이면 모호로 되묻는다. 온톨로지에 속성 동의어 칸이 없어 라벨 부분 일치까지만 한다. 코드에 속성 이름을 박지 않는다.
- **수치만**: 계약 `Datatype`은 string·decimal·concept뿐이라 수치는 decimal이다. 개념·문자열 속성, 클래스에 없는 속성은 계산하지 않고 "쓸 수 있는 수치 속성" 표와 함께 `ambiguous`로 되묻는다. 수치 속성이 아예 없으면 그 이유를 문장으로 낸다.
- **극값 선택**: 값을 숫자로 정렬해 극값부터 값별 부품 수를 더해 `limit`개 이상이 될 때까지 고른다. 마지막 값의 동률은 모두 포함한다(`limit`는 "부품 N개"이지 "서로 다른 값 N개"가 아니다). 한 번에 `extreme_max_limit`개까지이고 넘으면 읽지 않고 `ambiguous`로 줄여 달라고 한다.
- **부품 읽기**: 고른 값마다 `search_parts`에 범위 `min=max=값`(예 `"40.0 mm"`, 허용오차 미적용)으로 묻는다. 값은 `repr(float)`로 적어 반올림 없이 같은 값을 되살린다. 사용자 조건 중 같은 속성의 것은 이 범위로 대체한다(분포가 이미 그 조건을 통과한 값이고, 같은 속성 조건 두 번은 계약이 거절한다). 표시 상한(`max_rows`)을 넘는 동률은 사실 `해당 부품`에 "외 N건"으로 줄이고 표는 truncated 경고를 단다.
- **없음·빠짐**: 클래스 묶음의 등록 부품이 0개면 empty("등록된 부품이 없어요"). 값이 없는 부품과 숫자로 읽지 못한 값(예상 밖 문자열)은 비교에서 빼고 그 수를 사실로 말한다(추측해 채우지 않는다). 클래스마다 기준 단위가 다르면 비교하지 않고 empty로 이유를 말한다.
- **facts**: 검색 클래스, 비교 속성(라벨과 코드), 방향(최댓값·최솟값), `<클래스> <속성> 최댓값|최솟값: 40 mm`, 고른 값별 부품 수(상위 N이 여러 값일 때), 값이 있는 부품 수, 빠진 부품 수, 해당 부품 수, 적용한 조건, 해당 부품(품번 미리 보기). 단위는 속성의 canonical 단위다. headline은 "볼트 길이 최댓값은 40 mm이고, 해당 부품은 1건이에요."(사실과 같은 값). 형용사("가장 긴")는 속성 이름에 따라 달라 코드가 만들지 않는다.
- **표·링크**: 표 `<속성> 극값 부품`(품번·클래스·속성 값·핵심 속성). 참조값은 보이는 품번. 링크는 기존 `_link_parts` 규칙을 그대로 쓴다: 한 건이면 부품 상세(바로 이동 가능), 여럿이면 클래스 필터가 걸린 부품 목록(`parts`의 `class` 키, 새 키 없음)이고 극값 부품만 담지 못하므로 `exact_link=False`(버튼만). 클래스가 둘 이상이면 필터 없는 목록.
- **오류 구분**: 조건을 고쳐 다시 물으면 되는 거절(`CLASS_NOT_FOUND`·`INVALID_CRITERIA`·`SEARCH_TOO_BROAD`)은 empty, 그 밖의 저장소 장애는 기존대로 error다.
- **계획 프롬프트**: "그중 제일 긴 거"처럼 직전 답의 부품들 안에서 고르는 말은 이 규칙이 아니라 규칙 6(이어 묻기)·part_detail이다(기존 `followup-longest` 문항 유지). 클래스를 말하지 않으면 clarify.
- **데모 플래너**: 클래스 이름·속성 말(길이·두께·지름 …)이 있어야 맞는다. 데모 문법은 객체 목록 인자(`criteria`)를 만들 수 없어 조건 말(M8·SUS·스테인리스·이상·이하 …)이 있는 질문은 규칙을 건너뛴다(조건을 빼고 답하면 질문과 다른 답이다). `limit`는 `(\d+)개`로 문자열("2")이 나가고 스킬이 정수로 읽는다.

## 카탈로그 크기(30,000자 상한)

스킬 하나를 더하면 카탈로그 JSON이 상한(30,000자)을 넘어(30,923자) 문구를 줄였다. 새 스킬 문구뿐 아니라 부품 스킬 공용 `CriterionArg`(part_search·part_stats·part_extreme 세 곳에 풀려 들어간다)와
`part_stats`·`part_search`·`parts_list`·`part_detail`의 설명·필드 설명을 같은 뜻으로 줄였다(`CriterionArg`의 value·min·max·unit·property, part_stats 설명에 "최대·최소 부품은 part_extreme이다" 추가). 실측은 29,995자이고 상한까지 5자뿐이다.
계획 프롬프트 전체 상한(`PLAN_PROMPT_MAX_CHARS`)은 규칙 20과 새 스킬로 41,3xx자가 되어 `test_chat_prompts.py`에서 40,000 → 42,000으로 **의식적으로 올렸다**(시험 주석이 허용하는 조정. 기대값을 맞추려는 변경이 아니라 크기 가드의 상한 조정이고 이유를 주석에 적었다).
다음 스킬을 더하면 다시 넘으므로 상한을 의식적으로 올리거나 스키마의 자동 `title` 키 제거(카탈로그 생성기, `SkillRegistry.catalog`)처럼 일반적인 축소를 해야 한다.

## 시험

- 새: `tests/unit/test_chat_skills_part_extreme.py`(가짜 읽기 통로: 최대·최소·상위 N·동률·표시 상한 "외 N건"·조건·같은 속성 조건 대체·다른 이름의 세계(와셔)·클래스 여럿·되묻기·단위 불일치·읽기 통로 오류·원칙 1 소스 검사), `tests/unit/test_chat_extreme_part_search.py`(실제 `part_search` 계산 + 메모리 저장소),
  `tests/integration/test_chat_extreme_neo4j.py`(같은 기대를 실제 Neo4j로, `-m neo4j`), 공용 `tests/part_extreme_util.py`·`tests/part_extreme_cases.py`.
- 고친 기존 시험: 스킬 수 23 → 24(위 표), `test_chat_settings`(새 키), `test_chat_skills_common`(`pair_source`에 수치 속성 `길이`와 `FOUND_ARGS` 한 줄), `test_chat_service`(데모 규칙 시험, 데모 규칙 인자 스키마 시험이 정수 인자 자리표시자·choices로 채운 필수 인자를 다루도록),
  `test_chat_eval_cases`(데모 사실 시험 한 개 추가). `tests/chat_fakes.skill_ctx`에 `extreme_max_limit`(설정과 같은 10).
- 새 평가 문항은 `smoke`로 두지 않았다: `test_smoke_split_is_a_balanced_subset`의 smoke 상한(20)이 이미 찼다.

## 남은 이슈·통합자가 알아야 할 것

1. **실제 LLM 평가는 돌리지 않았다**(키·네트워크 금지). 규칙 20과 `kan130_extreme.yaml`의 실제 모델 계획 일치율은 사용자가 `eval/chat_eval.py`로 확인해야 한다. 특히 "지름이 제일 큰 너트"처럼 사용자 말('지름')이 온톨로지 라벨('외경'·'플랜지 지름')과 다른 경우는 라벨 부분 일치로 풀리지 않으면 수치 속성 표로 되묻는다.
2. 상위 N의 의미는 "부품 N개(동률 포함)"로 정했다. "상위 3개 값"으로 읽는 사용자와 어긋날 수 있다(사용자 결정 필요 시 `_choose` 한 곳).
3. 조건이 있고 후보가 `part_search.max_scan`을 넘으면 `part_value_counts`가 `SEARCH_TOO_BROAD`로 거절하고 스킬은 "조건을 더 넣어 달라"고 알린다(S1과 같은 한계). 조건이 없으면 Neo4j `GROUP BY`라 한계가 없다.
4. 값 분포 읽기는 수치 속성에서 float로 나온다(`_scalar`). 문자열이 섞여 나오는 경우(예상 밖)는 비교에서 빼고 수를 말한다. 극값을 못 구하는 경우는 없었다(Neo4j 통합 시험으로 확인).
5. `docs/PRD-chatbot.md`(금지 파일): 스킬 23 → 24개(`part_extreme`), 설정 키 `skills.extreme_max_limit`, 계획 프롬프트 규칙 20·version 1.11.0은 통합자가 반영해야 한다.
6. 충돌 가능 줄: `chat_settings.yaml`(`skills:` 끝 근처 `quote_max_chars` 앞), `settings.py`(상수·`ChatSkillsSettings` 필드), `base.py`(`SkillContext` 끝 필드), `service.py`(`SkillContext(...)` 배선), `skills/__init__.py`(import·등록 한 줄씩·docstring 개수), `chat_plan.md`(규칙 14 한 문장, 규칙 20 끝에 추가, version), `versions.lock`(chat_plan 항목: 병합 뒤 다시 `prompts lock`),
   `demo_plan.yaml`(work_summary 규칙 뒤), `eval/chat_eval.py`(`CASE_FILES`·`SKILL_IDS`), 스킬 수를 고정한 시험들(다른 작업이 스킬을 더하면 다시 세어야 한다), 카탈로그 크기 상한 시험(위).
