# KAN-130 S7: 짝 부품 스킬 part_mates

범위는 사용자 요구 "~~ 볼트랑 짝을 이루는 너트랑 와셔 보여줘"처럼 기준 부품(품번 하나 또는 규격)과 맞물리는 상대 분류의 등록 부품을 묻는 질문에 답하는 새 스킬이다.
온톨로지 0.13.0의 `mates_with` 규칙(`bolt_nut`: 나사 규격 같고 피치 같음, `bolt_washer`·`nut_washer`: 나사 규격 같음, `docs/changes/CR-NEXT-mating-rules.md` 4절)을 **스키마 뷰에서 읽어** 적용한다.
승인 범위 안(새 스킬·계획 프롬프트 규칙·`chat_settings.yaml` 새 키·데모 플래너·평가 문항)에서만 구현했다.
`ChatReadSource` Protocol 함수, `contracts.py`, Neo4j 모델, 운영 DB, 의존성, `settings.yaml`, `ontology/`, `data/seed`·`data/gold`, `docs/PRD-chatbot.md`는 바꾸지 않았다.

## 바뀐 점

| 항목 | 구현 |
|---|---|
| 새 스킬 | `src/registry/chat/skills/part_mates.py`(`part_mates`, 등록부 25번째, `part_extreme` 다음). 인자: `part_no`(기준 부품 품번), `term`+`criteria`(품번 대신 규격: 클래스 말 + 같음 조건 `{property, value}`), `partner_term`(찾을 짝의 클래스 말, 생략하면 규칙이 가리키는 모든 분류), `limit`(분류마다 보일 부품 수) |
| 규칙 읽기 | 읽기 통로의 `ontology_schema(None)` → `OntologySchemaView.rules` 중 `type == "mates_with"`의 `spec_json`(`with`·`blocking`·`match`)과 `applies_to`. 분류 계층은 `SchemaClassView.parent`를 따라 올라간다 |
| 읽기 통로 | 새 읽기 함수 없음: `ontology_schema`·`classes`·`part`·`part_value_counts`·`search_properties`·`search_parts`·`parts_batch`(규격이 모호할 때 후보 표에 `parts`) |
| 설정 | `chat_settings.yaml skills.mates_scan_parts: 100`(상대 분류마다 판정하려고 읽는 후보 수 상한, 스키마 상한 200), `skills.mates_max_shown: 10`(분류마다 보이는 맞는 부품 수 상한, 인자 `limit`의 기본이자 최대, 스키마 상한 50). `ChatSkillsSettings` 필수 키 2개, `SkillContext` 필드 2개, `service.py::_run_skill` 배선 두 줄 |
| 카탈로그 | `SkillRegistry.catalog()`가 args_schema의 pydantic 자동 `title`을 뺀다(`without_titles`). 아래 '카탈로그 크기' 참고 |
| 계획 프롬프트 | `chat_plan.md` 규칙 21 추가(맞는·짝 말 = `part_mates`, 인자 고르는 법, 예 둘). **version 1.11.0 → 1.12.0**, `registry prompts lock`으로 `versions.lock` 갱신 |
| 데모 | `data/chat/demo_plan.yaml`에 `part_mates` 규칙 둘(`part_extreme` 규칙 바로 뒤): 품번(또는 지금 보는 부품·최근 대화의 부품)+짝 말, 그리고 짝 말 앞의 클래스 이름 + 짝 분류 |
| 평가 문항 | `data/chat/eval/kan130_mates.yaml` 9문항. `eval/chat_eval.py`의 `CASE_FILES`·`SKILL_IDS`에 등록 |
| 스킬 수 24 → 25 | `test_chat_eval_cases`(`PRD_SKILL_IDS`)·`test_chat_prompts`·`test_chat_service`(`DEMO_IDS`)·`test_chat_skill_registry`·`test_chat_skills_common`(`SKILL_IDS`·`FOUND_ARGS`)·`eval/chat_eval.py`(`SKILL_IDS`) |

## 동작(스스로 정한 구현 세부)

- **규칙은 스냅샷 뷰에서만.** `CompiledOntology`·`registry.ontology.rules.mates_with`를 가져오지 않는다(원칙 9, 시험이 import 줄을 검사). 같은 판정 의미를 규칙의 `spec_json`으로 이 파일에서 다시 한다. 클래스·속성 이름(Bolt·Nut·threadSize·pitch …)은 코드에 없고(시험이 소스를 검사), 전혀 다른 이름의 세계(병·뚜껑)에서도 규칙만으로 돈다는 시험이 있다.
- **함정과 해법.** `SchemaClassView.rules`에는 선언 규칙(짝·대체)이 들어 있지 않다(컴파일러가 `DECLARATIVE` 규칙을 클래스의 `rules`에서 뺀다). `ontology_rules` 스킬처럼 클래스의 `rules`로 거르면 짝 규칙을 못 찾는다. 뷰 전체 `rules`를 유형으로 거르고, 기준 분류가 규칙의 한쪽(`applies_to`/`with`)의 **하위 분류**이면 적용한다(`mates_with.partners`·`_under`와 같은 의미). 시험이 모든 분류에서 `mates_with.partners`와 같은 결과임을 컴파일한 스냅샷과 견줘 고정한다.
- **판정 넷은 코드가 한다.** `judge`가 `mates_with.judge`와 같은 의미다(blocking이 다르면 무관, 같고 match 값이 없으면 알 수 없음, match 값이 다르면 어긋남, 모두 같으면 맞음). 값 같음은 속성 자료형을 따른다(`SchemaPropertyView.datatype`: 수치는 `isclose`, 그 밖은 문자열). 시험이 규칙 모듈의 `judge`와 모든 조합에서 같은 판정임을 견준다. 빈 문자열은 값 없음으로 읽는다(정규형에는 빈 문자열이 없어 규칙 모듈과 다르지 않다). '맞는다'는 말은 이 판정이 낸 것만 쓴다. LLM은 기준·짝 분류만 고른다.
- **기준(둘 중 하나).**
  - `part_no`: `part()`로 읽고 규칙 속성의 값은 그 부품의 값이다.
  - `term`(+`criteria`): "M8 볼트"처럼 값 집합도 지원한다. 조건에 맞는 부품들의 규칙 속성 값 분포를 `part_value_counts`로 읽어(조건이 걸린 같은 일치 판단) **속성마다 값이 하나뿐일 때만** 그 값을 기준으로 쓴다(`criteria`는 `{property, value}` 같음 조건이고 속성은 `search_properties`로 해석). 값이 여럿이거나(M8 보통 나사와 가는 나사) 값이 있는 부품과 없는 부품이 섞이면 추측하지 않고 `ambiguous`로 값 분포 표와 기준 후보 부품 표(품번·클래스)를 보여 품번이나 값을 더 달라고 한다. 모든 M8 볼트의 피치가 같다면 한 규격으로 본다(기준 부품 수를 사실로 말한다). 기준에 규칙 속성의 값이 없으면(모든 M6 볼트에 피치 없음) 판정은 '알 수 없음'이다.
  - 둘 다 없으면 `ambiguous`(되묻기). 품번이 있으면 `term`은 쓰지 않는다. 클래스 말이 여러 클래스에 걸치면 후보 클래스 표로 되묻는다.
- **후보 읽기.** 규칙의 상대 분류(또는 `partner_term`이 좁힌 하위 분류: "육각너트"면 `HexNut`에서만, "체결 부품"처럼 더 넓으면 규칙의 분류)에서 blocking 속성이 같은 부품을 `search_parts`(같음 조건, 하위 분류 포함)로 읽는다. 쪽 크기는 다른 스킬과 같은 `page_size(ctx)`이고 앞쪽 `mates_scan_parts`건까지 쪽을 넘겨 읽는다. 값은 `parts_batch`(`batch_max_parts`개씩)로 읽는다(건별 `part()` 호출 없음). 클래스 트리의 등록 부품 수가 0이면 후보를 찾으러 가지 않는다.
- **결과.** 분류마다 `맞는 부품 수`·`<blocking 이름> 같은 <분류> 수`(서버가 센 후보 수)·`어긋난 부품 수/부품`(어긋난 속성 이름)·`알 수 없는 부품 수/부품`·`맞는 <분류>`(품번 미리 보기, "외 N건")과 짝 규칙 문장("나사 규격이 같고 피치도 같으면 맞아요", 규칙에서 읽은 속성 이름), 온톨로지 버전. 표 `맞는 부품`(품번·분류·클래스·맞춘 속성·핵심 속성)은 분류마다 `mates_max_shown`(또는 `limit`)건까지다. headline은 "P-00000000004(육각볼트)에 맞는 부품은 너트 4건 · 와셔 2건이에요."(사실과 같은 값).
- **없음.** 맞는 부품이 하나도 없으면 `empty`이고 이유를 분류마다 코드 문장으로 말한다: 등록 부품 없음("맞는 너트가 아직 등록돼 있지 않아요. 너트는 등록된 부품이 없어요."), 호칭이 같은 후보 없음, 어긋남(예: "1건은 피치 값이 달라 맞지 않아요"), 알 수 없음("1건은 피치 값이 없어 맞는지 알 수 없어요"), 일부만 판정함. 짝 규칙이 없는 분류(예 체결 부품)는 그 사실을, `partner_term`이 짝 분류가 아니면(볼트에 볼트) "짝 분류가 아니에요. 짝 분류: 너트·와셔"를 낸다.
- **링크.** 기존 `_link_parts` 규칙만 쓴다(새 쿼리 키 없음). 맞는 부품이 한 건이면 부품 상세(`exact_link`), 여러 건이면 상대 분류가 하나일 때 `class` 필터 목록, 둘 이상이면 필터 없는 목록이다. 분류 목록은 맞는 부품만 담지 못하므로 `exact_link=False`(버튼만, 바로 이동하지 않음). 참조값은 기준 품번과 보이는 맞는 품번이다.
- **오류 구분.** 조건을 고쳐 다시 물으면 되는 거절(`CLASS_NOT_FOUND`·`INVALID_CRITERIA`·`SEARCH_TOO_BROAD`)은 `empty`(서버 문장), 그 밖의 저장소 장애는 기존대로 `error`다. 스키마를 못 읽으면 `empty`.
- 협력사 품번은 어디에도 싣지 않는다(`PartView.supplier_parts`를 읽지 않는다).

## 카탈로그 크기(30,000자 상한)

스킬 하나를 더하면 카탈로그 JSON이 31,606자가 되어 상한(30,000자)을 넘었다(S5 뒤 29,995자, 상한까지 5자). 다른 스킬 설명을 줄이는 대신 **`SkillRegistry.catalog()`가 pydantic이 필드 이름으로 자동 생성하는 `title`을 뺀다**(`without_titles`, `registry.py`): 정보가 없고(`"title": "Part No"`) 크기만 늘린다. 설명(`description`)·제약·기본값·`$defs`는 그대로이고, 속성 이름이 `title`인 경우는 지우지 않는다(시험이 고정). S5가 '다음 스킬은 자동 title 제거 같은 일반적인 축소가 필요하다'고 남긴 방법이다. 효과는 2,765자이고 실측은 **28,841자**(상한 `CATALOG_MAX_CHARS` 30,000 그대로, 1,159자 여유)다. 계획 프롬프트 전체는 규칙 21을 더해 41,186자이고 상한(`PLAN_PROMPT_MAX_CHARS` 42,000)은 올리지 않았다.
다른 스킬의 설명·인자 설명은 바꾸지 않았다. 계획 LLM이 보는 카탈로그에서 자동 title이 빠지므로 프롬프트 version을 올렸다(1.12.0).

## 시험

- 새: `tests/unit/test_chat_skills_part_mates.py`(72개: 규칙 읽기 — 하위 분류 상속·반대쪽(with)·상위 분류 없음·`mates_with.partners`와 모든 분류에서 같음·모양이 틀린 규칙 건너뜀·부모 순환, 판정 넷과 규칙 모듈 `judge`와의 모든 조합 비교·자료형 따름·순서 무관, 품번 기준 분류별 맞음·어긋남·알 수 없음·무관, 너트·와셔 쪽 기준, `partner_term` 좁힘·더 좁은 하위 분류·짝 분류 아님, 링크·참조값, 규격 기준 — 값이 하나/같은 여러 건/모호/없음/조건 속성 모름/클래스 여럿, 기준 여러 건 모호, 등록 짝 없음·어긋남만·크기 다름·기준에 blocking 값 없음, 한도 — 분류별 표시·`limit` 상한·판정 범위 일부·일괄 읽기, 오류 구분, 다른 이름의 세계, 카탈로그·원칙 1·원칙 9 소스 검사), `tests/mates_util.py`(실제 0.13.0 규칙이 든 시험 온톨로지 스키마 뷰와 볼트·너트·와셔 부품, 가짜 서버).
  `tests/unit/test_chat_mates_real_source.py`(5개): 데모 상태에 시험용 너트·와셔를 더해 **실제** `ApiChatReadSource`·`part_search`·메모리 저장소로 같은 기대(같음 검색·값 분포·PartView 값 형·클래스별 부품 수)를 본다.
- 고친 기존 시험: 스킬 수 24 → 25(위 표), `test_chat_skills_common`·`test_chat_headline`(스킬마다 found가 나오는 대역 `source_for` — `part_mates`만 너트·와셔가 있는 세계), `test_chat_settings`(새 키·범위 오류·필수 키), `test_chat_service`(데모 규칙 시험 3개), `test_chat_skill_registry`(title 제거 시험), `test_chat_prompts`(version 1.12.0, 실측 주석), `test_chat_eval_cases`(데모 사실 시험 `test_demo_mates_facts`). `tests/chat_fakes.skill_ctx`에 `mates_scan_parts`·`mates_max_shown`(설정과 같은 100·10).
- 평가 문항 9개는 `smoke`로 두지 않았다(`smoke` 상한 20이 이미 찼다). 데모 백엔드(gold)의 등록 부품은 `data/seed`의 볼트 세 건뿐이라 **found 문항이 없다**: 품번 기준 너트·모든 짝 분류·지금 보는 볼트의 와셔·없는 품번·짝 분류가 아닌 볼트·"M8 볼트에 맞는 너트와 와셔 보여줘"·"M8 SUS304 볼트 짝 부품"은 `empty`, 규격이 모호한 "볼트랑 맞는 너트"와 기준 없는 "맞는 너트"(clarify)는 `ambiguous`다. 맞는 부품이 나오는 모양은 단위 시험이 본다.

## 남은 이슈·통합자가 알아야 할 것

1. **실제 LLM 평가는 돌리지 않았다**(키·네트워크 금지). 규칙 21과 `kan130_mates.yaml`의 실제 모델 계획 일치율은 사용자가 `eval/chat_eval.py`로 확인해야 한다. 특히 "이 볼트에 맞는 너트"처럼 지시어와 `<context>`의 품번을 쓰는지, "M8 볼트"를 `term`+`criteria`로 푸는지(속성 이름은 온톨로지 라벨, 예 '나사 규격')를 본다.
2. **S6이 `data/demo_seed`에 너트·와셔를 더해도** 평가 문항과 `test_demo_mates_facts`는 `data/seed`(데모 백엔드 gold)의 볼트 세 건을 전제로 한다. 데모 백엔드가 너트·와셔를 갖게 되면 이 문항들의 기대(`empty`)와 `test_demo_mates_facts`의 `Nut`·`Washer` 부품 수 0을 맞춰 고치고 found 문항을 더해야 한다.
3. **blocking 값이 없는 후보는 검색에 걸리지 않는다**(같음 검색). 그런 후보를 '알 수 없음'으로 세려면 후보를 훑어야 하는데 그건 일반 검색의 한계라 하지 않았다. 필수 속성이라 등록된 부품에서는 드물다. 후보가 `mates_scan_parts`를 넘으면 앞쪽만 판정했다고 말한다(검색 쪽 정렬 순서).
4. 검색의 blocking 같음은 서버 정규형(대소문자 등) 판단이고 판정은 저장된 값의 글자 비교다. 등록된 값은 정규화돼 있어 같지만, 서버가 같다고 본 후보라도 값 글자가 다르면 '무관'으로 세지 않는다(맞는다고 하지 않는 쪽).
5. 후속 스킬 가능: **대체**(`substitutes`: "플랜지볼트가 볼트와 와셔를 대신하나")와 **공구 필요**(`class_trait`: "공구 없이 조이는 볼트")는 같은 방식(스키마 뷰 `rules` 유형 필터 + `spec_json` + 분류 계층)으로 읽을 수 있다. 다만 스키마 뷰의 클래스 항목에 `trait` 선언이 없어(`CR-NEXT-mating-rules.md` 8절) 특성은 `spec_json` 안을 읽어야 한다. 강도 등급 순서는 정의돼 있지 않아 짝 규칙으로 쓰지 못한다.
6. `docs/PRD-chatbot.md`(금지 파일)는 통합자가 반영한다: 스킬 24 → 25개(`part_mates`), 설정 키 `skills.mates_scan_parts`·`skills.mates_max_shown`, 계획 프롬프트 규칙 21·version 1.12.0, 카탈로그의 자동 title 제거.
7. 충돌 가능 줄: `chat_settings.yaml`(`skills:` 끝 `quote_max_chars` 앞에 두 줄), `settings.py`(`MATES_*` 상수 두 개, `ChatSkillsSettings`의 `quote_max_chars` 다음 필드 둘), `base.py`(`SkillContext`의 `quote_max_chars` 앞 필드 둘), `service.py`(`SkillContext(...)` 배선 `extreme_max_limit` 다음 두 줄), `skills/__init__.py`(import·등록 한 줄씩, docstring 개수), `skills/registry.py`(`without_titles`와 `catalog()` 한 줄), `chat_plan.md`(규칙 20 뒤 규칙 21, version 1.12.0), `versions.lock`(chat_plan 항목: 병합 뒤 다시 `prompts lock`), `demo_plan.yaml`(`part_extreme` 규칙 뒤), `eval/chat_eval.py`(`CASE_FILES`·`SKILL_IDS`), `tests/chat_fakes.py`(`skill_ctx` 인자 둘), 스킬 수를 고정한 시험들(다른 작업이 스킬을 더하면 다시 세어야 한다), 카탈로그·계획 프롬프트 크기 상한 시험(위 실측).
