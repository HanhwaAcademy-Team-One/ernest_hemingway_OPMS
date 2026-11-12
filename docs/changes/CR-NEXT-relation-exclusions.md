# CR-NEXT 관계 정의의 "제외": 접시머리볼트와 와셔 (설계 제안)

- 상태: **설계 제안(미구현).** 이 문서는 `ontology/`·`src/`·`tests/`를 바꾸지 않는다. 구현은 3절의 결정과 5절의 단계별 승인 뒤에 한다.
- 작성: 2026-11-12, 브랜치 `PDM`, 요청: 사용자 "접시머리볼트·와셔 제외 규칙까지 설계(관계 구조 확장)"(관계 정의를 온톨로지 0.21.0 기준으로 다시 하는 작업의 한 갈래).
- 근거: 이 저장소 읽기(`ontology/relations.yaml`·`rules.yaml`·`classes.yaml`, `src/registry/ontology/spec.py`의 `RelationPairSpec`, `rules/mates_with.py`)와 0.21.0을 컴파일해 계산한 결과(2절). **Neo4j 그래프 모델·웹 화면·계약 코드는 읽지 않았다**(4절에서 '확인 필요'로 표시한다).

## 0. 한 줄 요약

볼트의 짝 규칙은 상위 클래스 `Bolt`에 적혀 있어 하위 클래스가 모두 물려받는다. 그래서 윗면이 평평한 원뿔 머리로 체결면에 묻히는 `CountersunkHeadBolt`도 평와셔·풀림방지 와셔의 "맞는 짝"으로 나온다. 지금 구조에는 **"이 하위 클래스는 이 쌍에서 뺀다"를 적을 방법이 없다.** 가장 싼 길은 구조를 바꾸지 않고 상위 쌍을 하위 클래스별 쌍으로 나눠 적는 것(B안)이고, 구조를 넓히는 길(A안)은 컴파일러·Neo4j·계약·웹이 함께 바뀐다. 추천은 **먼저 도메인 사실을 확인하고, 확인되면 B안**이다.

## 1. 문제

`ontology/classes.yaml`은 `CountersunkHeadBolt`를 이렇게 정의한다: "윗면이 평평한 90도 원뿔 머리에 육각 구멍이 있어 체결면에 묻히는 볼트"(0.20.0). 그런데 관계 `matesWith`(`relations.yaml`)와 규칙 `bolt_washer`(`rules.yaml`, `mates_with`)는 모두 `Bolt` ↔ `Washer`로 적혀 있다.

## 2. 지금 계산되는 값(0.21.0, 직접 컴파일해 확인)

`compiled.related_classes("matesWith", 클래스)`의 결과다.

| 볼트 클래스 | 짝으로 나오는 클래스 |
| --- | --- |
| `HexBolt` | `FlatWasher`·`LockWasher`·`SpringWasher`·`ToothLockWasher`·`Washer`, 너트 계열 |
| `SocketHeadBolt`·`ButtonHeadBolt`·`CountersunkHeadBolt` | **`HexBolt`와 목록이 완전히 같다** |

즉 접시머리볼트가 평와셔와 짝이라고 나온다. 새 볼트 머리 3종이 상속으로 같은 쌍을 얻은 것은 규칙대로 계산된 결과다. 이 가운데 접시머리가 문제인지, 소켓·버튼은 괜찮은지는 도메인 확인이 필요하다(3절 Q1·Q2).

**확인하지 못한 것(도메인 사실):** 접시머리볼트에 일반 평와셔가 실제로 안 맞는지, 접시 와셔처럼 맞는 와셔가 따로 있는지, 사내 기준이 무엇인지는 이 저장소에 없다. 위 정의의 "체결면에 묻히는"이라는 문장에서 그럴 가능성이 있다고 읽을 뿐이다. **확정하지 않는다(3절 Q1).**

## 3. 먼저 정해야 할 것(도메인 담당 결정)

| # | 질문 | 왜 필요한가 |
| --- | --- | --- |
| Q1 | 접시머리볼트와 평와셔·풀림방지 와셔는 짝이 아닌가? 접시머리볼트에 맞는 와셔 종류가 따로 있는가(있으면 새 클래스가 필요한가)? | 제외의 근거다. 근거 없이 제외하면 맞는 짝을 지운다 |
| Q2 | 버튼머리볼트는 와셔와 짝으로 둔다? | 지금은 둔다. 확인만 한다 |
| Q3 | 너트와는? 접시머리볼트와 너트는 짝으로 둔다? | 나사부는 같아서 지금처럼 둔다고 가정한다 |
| Q4 | 제외가 앞으로 자주 생기는가(몇 건쯤)? | 4절 A안과 B안의 선택 기준이다 |

## 4. 대안

### B안. 상위 쌍을 하위 클래스별 쌍으로 나눠 적는다 — 구조 변경 없음

`Bolt → Washer` 한 쌍을 지우고 와셔를 쓰는 볼트마다 쌍을 적는다.

```yaml
- {from: HexBolt,        to: Washer, match: [threadSize], prefer: [material, surfaceTreatment]}
- {from: HexFlangeBolt,  to: Washer, match: [threadSize], prefer: [material, surfaceTreatment]}
- {from: HandTightBolt,  to: Washer, match: [threadSize], prefer: [material, surfaceTreatment]}
- {from: SocketHeadBolt, to: Washer, match: [threadSize], prefer: [material, surfaceTreatment]}
- {from: ButtonHeadBolt, to: Washer, match: [threadSize], prefer: [material, surfaceTreatment]}
# CountersunkHeadBolt는 적지 않는다
```

- 바뀌는 곳: `ontology/relations.yaml`, **`rules.yaml`의 `bolt_washer`도 같은 모양으로**(둘이 같은 짝을 내야 한다), 버전 0.22.0 → 0.23.0, `tests/fixtures/ontology` 복사본, 시험 기대값.
- 장점: 컴파일러·Neo4j·계약·웹을 건드리지 않는다. "한 클래스 쌍에 맞는 규칙은 하나여야 한다"는 기존 검사를 그대로 지킨다.
- 단점: **새 볼트 클래스를 만들 때마다 쌍을 직접 더해야 한다.** 빠뜨리면 그 클래스는 와셔 짝이 사라진다(지금은 상속으로 자동이다). 시험이 `Bolt` 하위 리프마다 와셔 짝이 있는지(제외 목록만 예외) 확인하게 해 빠뜨림을 막는다.

### A안. 쌍에 제외(`except`)를 적을 수 있게 구조를 넓힌다

```yaml
- from: Bolt
  to: Washer
  match: [threadSize]
  except: [CountersunkHeadBolt]   # 이 클래스(와 그 하위)는 이 쌍에서 뺀다
```

- 바뀌는 곳(확인한 것): `spec.py`의 `RelationPairSpec`에 필드, `loader.py`·`compile.py`(제외 클래스가 `from`의 하위인지 검사), `compiled.py`의 `relation_rule`·`related_classes`, `COMPILER_VERSION`과 해시·비교(diff) 규칙, `rules/mates_with.py`(규칙 쪽에도 같은 필드가 없으면 두 정의가 어긋난다).
- 바뀌는 곳(**확인 필요, 읽지 않았다**): Neo4j 그래프 모델과 `registry ontology sync`, `contracts.py`의 스키마 뷰와 계약 생성(`registry contracts export`·`pnpm --dir web gen:types`), 웹 스키마·비교 화면, 챗봇 `ontology_relations`·`part_mates`, gold·eval 기대값.
- 장점: 새 하위 클래스가 상속으로 쌍을 자동으로 얻고, 예외만 적는다.
- 단점: 위 범위가 크고 계약 버전이 오를 수 있다. 예외가 1~2건뿐이면 비용이 이득보다 크다.

### C안(권하지 않는다). 쌍은 두고 안내만 한다

`prefer`는 속성 값 비교용이라 "이 클래스에는 비권장" 같은 안내를 담지 못한다. 분류의 특성(`class_trait`)으로 안내 필드를 새로 만들어야 하고, 판정은 여전히 "짝"이라고 나온다. 문제를 가리기만 한다.

## 5. 추천과 단계

**추천: Q1을 확인한 뒤 B안.** Q4가 "앞으로도 제외가 여럿 생긴다"이면 그때 A안을 별도 CR로 올린다.

| 단계 | 내용 | 승인 |
| --- | --- | --- |
| S0 | Q1~Q4를 도메인 담당에게 확인한다. 접시머리볼트용 와셔 클래스가 필요하면 별도 CR | 필요 |
| S1 | B안: `relations.yaml`·`rules.yaml`을 나눠 적고 버전 0.23.0, 픽스처 복사본·시험 갱신, "하위 리프마다 와셔 짝이 있다(제외 목록만 예외)" 시험 추가 | `ontology/` 내용 변경이라 승인 필요 |
| S2 | (조건부) A안 구현. `spec.py`·컴파일러·Neo4j·계약·웹·gold·eval 단계별 설계 | CLAUDE.md '멈추고 물어볼 것' 전부 해당 |

## 6. 이 문서가 바꾸지 않은 것

`ontology/`·`src/`·`tests/`·`data/gold/`는 이 문서로 바꾸지 않았다. 같은 날 별도로 한 `Cable ↔ Connector` 쌍 추가(온톨로지 0.22.0)는 이 제안과 무관하다.
