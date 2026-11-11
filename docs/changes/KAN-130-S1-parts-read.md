# KAN-130 S1: 챗봇 부품 읽기 통로 개선

범위는 KAN-110 결정 문서 K16 '읽기 통로 개선안' 1~4번과 '부품 비교 확장'이다(사용자 승인 범위: `ChatReadSource` 읽기 함수 추가, `ProductRepo` 읽기 조회 추가, `chat_settings.yaml` 키 추가).
Neo4j 그래프 모델·운영 DB·의존성·`settings.yaml`·`ontology/`·`contracts.py`는 바꾸지 않았다.

## 바뀐 점

| 개선안 | 구현 |
|---|---|
| 1 속성별 값 개수 집계 | `ChatReadSource.part_value_counts(class_code, prop_key, criteria)` → `PartValueCounts`. 조건이 없으면 `ProductRepo.value_counts`(Neo4j `count`·`GROUP BY` 한 번, `p[$prop_key]`, `:Class(code)` 인덱스에서 출발). 조건이 있으면 `part_search.value_counts`가 `search`와 같은 일치 판단(`_kept_rows`)으로 남긴 행의 값을 센다. `part_stats`는 이걸 쓰고 선택지별 `search_parts` 반복·`part()` 훑기·'N개 이상'·`filter_scan_rows` 의존을 없앴다 |
| 2 부품 일괄 읽기 | `ChatReadSource.parts_batch(part_nos)` → `dict[품번, PartView]`(없는 품번은 키가 없다). `ProductRepo.get_part_details`(`UNWIND`, 상세 Cypher 꼬리를 `GET_PART_DETAIL`과 공유). `part_compare`가 건별 `part()` 대신 쓰고, 한 번에 `skills.batch_max_parts`개씩 나눠 부른다 |
| 3 검토 건이 만든 부품·속성 근거 | `ChatReadSource.review_created_parts(review_id)` → 품번 목록(검토 건이 없으면 None). `ProductRepo.part_nos_created_by`(`created_by_review` 일치). `part_origin`이 검토 건 상세(`DraftView.properties`)의 **근거 종류**(문서에서 읽음·규칙으로 채움·사람 수정·값 없음)를 요약한다. 값·원문(`raw_text`)·문서 위치는 싣지 않는다 |
| 4 협력사별 부품 수 | `ChatReadSource.supplier_part_counts()` → `SupplierPartCount`(협력사 코드·이름·연결 협력사 품번 수·연결 부품 수). `ProductRepo.supplier_part_counts`. 새 스킬 `supplier_stats`(22번째) |
| 5 비교 확장 | `part_compare`가 2개 이상을 받는다. 상한은 `chat_settings.yaml skills.compare_max_parts`(6), 넘으면 `ambiguous`로 좁혀 달라고 하고 읽지 않는다. 부품이 `LISTED_PARTS_MAX`(3)를 넘으면 다른 속성을 `값 (품번들) ↔ 값 (품번들)` 글머리로 묶고, 표에는 다른 속성만 두고, 모두 같은 속성은 이름만 한 줄로 낸다 |

설정 키(`chat_settings.yaml skills`, `ChatSkillsSettings`에 필수 키로 추가): `compare_max_parts: 6`, `batch_max_parts: 20`. `batch_max_parts >= compare_max_parts`, `compare_max_parts <= COMPARE_PARTS_SCHEMA_MAX(20, 스킬 인자 스키마 상한)`를 검증한다.

## 스스로 정한 구현 세부

- 새 반환 타입(`ValueCount`·`PartValueCounts`·`SupplierPartCount`)은 `contracts.py`를 건드리지 않으려고 `chat/source.py`의 frozen dataclass로 뒀다. 코어(`part_search`)는 챗봇을 import하지 않고 자기 `ValueCounts`를 돌려주며 `api/chat_source.py`가 옮긴다.
- 조건이 있는 값별 개수를 Cypher로 옮기지 않았다. 허용오차(핵심 속성 수치 같음)·개념 펼침·블로킹 정규형 같은 일치 판단은 `part_search` 한 곳에만 있어야 해서다(두 곳에 쓰면 어긋난다). 대신 `search`가 이미 쓰는 후보 읽기(`max_scan` 안, 넘으면 `SEARCH_TOO_BROAD`로 정직하게 거절)를 거친다. 조건이 없는 경우(클래스 전체 분포)가 훑기 한계의 주 원인이었고 그쪽은 완전히 집계로 바뀌었다. 한계는 '조건이 있고 후보가 `part_search.max_scan`을 넘는 경우'뿐이며, 이때도 '이상'이 아니라 조건을 더 넣어 달라는 거절이다.
- `part_search.search`를 `_kept_rows`(해석→계획→후보 읽기→일치·점수·남김)와 정렬·쪽 자르기로 나눴다. 동작은 같다(기존 `test_part_search.py` 통과).
- 값 없는 부품은 `None` 묶음으로 센다(`값 없음`). 표시값은 스킬이 만든다: 개념은 검색 선택지 이름(없으면 코드), 수치는 `f"{값:g} {정규 단위}"`, 문자열은 그대로.
- `part_value_counts`는 `search_parts`와 같은 동시 검색 상한(`search_gate`) 안에서 읽는다(`ApiChatReadSource._searching`).
- `part_origin`의 근거 요약은 그 검토 건이 이 부품을 새로 만든 경우(`review_created_parts`에 품번이 있음)에만 낸다. 아니면(연결 등) 그 사실만 말한다. 근거 종류는 서버가 남긴 `PropertyView.source`·`methods`·`value`만으로 나눈다(`evidence_kind`): 사람 수정(`override` 또는 methods에 human) > 값 없음 > 문서(methods에 llm) > 규칙(methods에 code) > 미상.
- `supplier_stats`는 협력사 코드·이름과 개수만 싣는다. 협력사 이름은 비교 축이라 싣는다(기존 `part_origin`은 부품 단위라 협력사 이름도 싣지 않는다). 협력사 품번 값을 읽는 통로가 없다(시험이 스킬 소스에 `source.part(`·`supplier_parts`가 없음을 고정한다). 개수 합계는 한 부품이 여러 협력사에 걸리면 겹쳐 센다(협력사별 수의 합).
- 새 스킬을 위해 `data/chat/demo_plan.yaml`(데모 계획표)에 `supplier_stats` 규칙을, `data/chat/eval/site.yaml`에 평가 문항 `supplier-stats-counts`를 더했다. `eval/chat_eval.py`의 `SKILL_IDS`에 `supplier_stats`를 더했다.
- 새 Neo4j 쿼리에 인덱스를 더하지 않았다. `PARTS_OF_REVIEW`는 `:Part` 레이블 스캔이라 부품이 수만 건이 되면 `created_by_review` 인덱스가 필요하다(그래프 모델·DDL 변경이라 이번 범위 밖).

## 기대값을 고친 기존 시험(이유)

- 스킬 개수 21 → 22: `test_chat_skills_common`·`test_chat_skill_registry`·`test_chat_service`·`test_chat_prompts`·`test_chat_eval_cases`(`PRD_SKILL_IDS`에 `supplier_stats`). 새 스킬 때문이다.
- `ChatReadSource` Protocol 메서드 수 17 → 21: `test_chat_source`. 읽기 함수 4개 추가 때문이다.
- `test_chat_skills_part_insight`의 `part_stats`·`part_compare` 시험: 구현 방식(건별 `part()`·선택지별 `search_parts`·훑기 상한의 '이상')이 바뀌어 그 호출·문구를 단언하던 시험을 새 방식(집계 한 번·일괄 읽기 한 번·'이상' 없음)에 맞게 다시 썼다. 같은 입력의 개수·헤드라인·표 값은 그대로다. `part_compare`가 4개 이상을 거절하던 시험은 스키마 상한 초과 거절로 바꿨다.
- `test_chat_settings`: 새 필수 키와 교차 검증 시험을 더했다.

## 통합자가 해야 할 일 / 남은 이슈

1. **`chat/service.py::_run_skill`의 `SkillContext(...)`에 두 줄을 더해야 한다**(이 작업의 금지 파일이라 손대지 않았다): `compare_max_parts=self.settings.skills.compare_max_parts, batch_max_parts=self.settings.skills.batch_max_parts`. 넣기 전에는 `SkillContext`의 두 필드가 `None`이라 `part_compare`의 상한이 `max_rows`(20)로, 일괄 읽기 크기도 `max_rows`로 동작한다(오류는 없다).
2. **`src/registry/llm/prompts/chat_plan.md`(금지 파일, 수정·version 올림 필요)**: 규칙 13의 'part_compare 품번 2~3개 … 넷 이상이면 clarify로 3개 이하로 좁혀 달라고 한다' 문장을 '2개 이상(한 번에 서버 설정 상한까지)'으로 고치고, `supplier_stats` 구분 규칙을 더해야 한다('협력사별로 연결된 부품이 몇 개' = `supplier_stats`, '협력사 비교'(가격 등)는 계속 unsupported). 스킬 카탈로그는 등록부에서 자동 생성되므로 `supplier_stats`는 이미 카탈로그에 들어 있다(카탈로그 JSON 27,410자, 시험 상한 30,000). 프롬프트 본문을 바꾸면 `versions.lock` 시험이 version 올림을 요구한다.
3. `docs/PRD-chatbot.md`(금지 파일): 스킬 21 → 22개(`supplier_stats`), `ChatReadSource` 함수 4개, 설정 키 2개, `part_compare` 2~3개 제한 문장, 5절 '협력사 품번 값은 개수만' 규칙에 `supplier_stats` 반영이 필요하다. `docs/changes/KAN-110-chatbot-decisions.md`의 K16 '개선안'·'부품 비교는 2~3개만' 항목도 처리 완료로 고칠 곳이다.
4. 데모 계획표(`demo_plan.yaml`)의 `part_compare` 규칙은 아직 `require_list ... max: 3`이다. 4개 이상 질문을 데모 LLM이 `part_compare`로 보내려면 `max`를 올려야 한다(데모 전용, 이번에는 기존 동작을 유지했다).
5. 다른 작업과 겹칠 수 있는 줄은 아래 '충돌 지점'에 적었다.

## 충돌 지점(공용 파일에서 건드린 곳)

- `chat_settings.yaml`: `skills:` 맨 끝(`relation_max_nodes` 다음)에 키 2개.
- `src/registry/chat/settings.py`: `AGENT_NAME_MAX_CHARS` 아래 상수 `COMPARE_PARTS_SCHEMA_MAX`, `ChatSkillsSettings` 끝에 필드 2개와 `_batch_covers_compare` 검증.
- `src/registry/chat/skills/base.py`: `SkillContext` 끝에 필드 2개(`compare_max_parts`, `batch_max_parts`).
- `src/registry/chat/skills/__init__.py`: import 한 줄, 등록 한 줄(`PartOriginSkill()` 다음 `SupplierStatsSkill()`), docstring의 스킬 개수(21 → 22).
- `src/registry/chat/source.py`: 위쪽에 dataclass 3개, `ChatReadSource` 끝에 함수 4개.
- `tests/chat_fakes.py`: `FakeChatReadSource`(생성자 키워드 3개, 메서드 4개), `demo_source`의 `supplier_counts`, `skill_ctx` 인자 2개.
- 스킬 개수·Protocol 메서드 수를 고정한 시험(위 목록)과 `eval/chat_eval.py::SKILL_IDS`, `tests/unit/test_chat_service.py::DEMO_IDS`, `tests/unit/test_chat_eval_cases.py::PRD_SKILL_IDS`: 다른 작업이 스킬·함수를 더하면 합쳐 다시 세어야 한다.
- `data/chat/demo_plan.yaml`: `ontology_relations` 규칙 앞에 `supplier_stats` 규칙(키워드 `협력사별`이 관계 추적의 '연결' 규칙보다 먼저 맞아야 한다). `data/chat/eval/site.yaml`: 문항 1개.
- 스킬 카탈로그 크기 시험(`CATALOG_MAX_CHARS` 30,000): 이 작업 뒤 27,410자. 다른 작업이 스킬을 더하면 넘칠 수 있다.
