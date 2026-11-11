# KAN-130 S10: 계열이 여럿인 상위 분류(체결부품·부품)의 속성 검색·목록·개수

사용자 요구: "M8 규격을 가지는 체결부품 보여줘", "M8 체결부품 몇 개야?", "체결부품 중에 M8인 것"이 동작하게 한다.

## 원인(재현)

가짜 통로 없이 실제 읽기 통로(`ApiChatReadSource`) + 실제 검색 계산 + 메모리 저장소(데모 백엔드 + `data/demo_seed` 38건)로 돌렸다.

- 서버는 이미 상위 분류에서 속성 검색을 한다. `part_search.search_properties(Fastener)`는 하위 리프의 유효 속성 **합집합**이라
  `threadSize`가 들어 있고(`partial=False`), `search_parts(class_code=Fastener, threadSize=M8)`는 계열(Bolt·Nut·Washer)마다 읽어 합쳐 9건을 낸다.
  `length`처럼 볼트 계열에만 있는 속성도 8건(볼트)만 맞춘다. 클래스 코드 `Fastener`·`MechanicalPart`로 부르면 part_search·part_stats가 이미 답한다.
- 막힌 곳은 **클래스 이름 풀이**였다. `common.match_text`는 코드 정확 → 대소문자 무시 코드 → 이름(대소문자만 무시) 순이라
  '체결부품'(공백 없음)이 이름 '체결 부품'과 맞지 않았다. part_search·parts_list·part_stats(·review_queue의 클래스 필터)는 모두
  `pick_class`를 써서 `empty`("클래스 '체결부품'을(를) 찾지 못했어요")로 끝났다. '부품' 같은 부분 이름은 어느 단계에도 맞지 않았다.
- part_extreme·part_mates는 `classfamily.match_family`(공백 무시·부분 일치)를 써서 '체결부품'을 이미 풀었다(손대지 않음).

## 바꾼 것

| 파일 | 내용 |
| --- | --- |
| `skills/common.py` | `match_text`에 4단계(공백까지 무시한 코드·이름) 추가. `pick_class`는 일치가 없으면 `match_family`로 이름에 입력을 포함한 최상위 일치 클래스를 찾는다(하나면 그것, 여럿이면 후보 표로 되묻기, 없으면 empty). `match_property`(속성 이름: match_text → 공백 무시 부분 이름, '규격' → '나사 규격') |
| `skills/family_scope.py`(새 파일) | `family_roots`(ontology_schema의 `family_root`로 상위 분류 아래 계열 뿌리 구하기), `family_counts`(계열마다 건수), `add_family_facts` |
| `skills/parts.py` | part_search·parts_list가 계열이 둘 이상인 분류면 사실 "계열별 일치 부품 수"·"계열별 등록 부품 수"를 더한다. 속성은 `match_property` |
| `skills/part_stats.py` | 조건이 있는 개수에 "계열별 등록 부품 수"를 더한다. 속성은 `match_property` |
| `data/chat/demo_plan.yaml` | 데모 계획: 체결부품 → Fastener(목록·검색어), "체결부품 몇 개야?" 규칙 |
| `data/chat/eval/kan130_family.yaml`, `eval/chat_eval.py` | 평가 문항 5개 등록 |
| `tests/unit/test_chat_skills_family.py`, `test_chat_family_real_source.py`, `test_chat_service.py`, `test_chat_skills_part_insight.py`(읽기 목록에 `ontology_schema` 추가) | 시험 |

## 동작

- 한 번의 서버 검색이 상위 분류를 처리하고(쪽 넘김 포함), 스킬은 그 뒤에 계열마다 같은 조건으로 건수만 센다(`size=1`).
  계열에서 조건의 속성을 정하지 못하면(속성이 없다) 그 계열은 "이 조건을 쓸 수 없어 제외한 분류" 사실로 알린다. 계열이 하나뿐이면 사실을 더하지 않는다.
- 조건의 속성이 어느 계열에도 없으면 기존 문장(쓸 수 있는 속성 표 + ambiguous)이다.
- 계열 뿌리를 읽지 못하거나 계열별 읽기가 실패하면 보조 사실만 빠지고 본 답은 그대로다(로그만 남긴다).
- 이동: 속성 검색은 기존대로 `exact_link=False`(버튼만, 한 건이면 상세). parts_list는 `class`·`q` 쿼리가 있어 바로 이동한다. 새 쿼리 키는 없다.
- 프롬프트(`chat_plan.md`)는 고치지 않았다(version 1.12.0 그대로). 이름 풀이를 스킬이 맡아 계획이 '체결부품'을 그대로 줘도 된다.

## 한계(남긴 것)

- 부분 이름이 둘 이상의 최상위 클래스에 걸리면('플랜지' → 육각플랜지볼트·육각플랜지너트) 후보 표로 되묻는다(work_summary처럼 한 묶음으로 합치지 않는다).
- part_stats의 group_by(분포)는 서버 합집합 그대로이고 계열별 사실은 조건 개수에만 붙인다.
- 계열별 건수는 계열 수만큼 읽기를 더 쓴다(`search_parts` size=1, 현재 3개). 읽기 통로 함수는 늘리지 않았다.
