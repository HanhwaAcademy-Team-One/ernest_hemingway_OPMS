# 소켓 헤드 캡 볼트(육각구멍붙이볼트) 분류 초안

- 상태: **사용자 승인(11/11)으로 `ontology/`(0.15.0)와 `tests/fixtures/ontology`에 적용했다. 커밋·`ontology sync`는 아직 하지 않았다**(CLAUDE.md: 적용·머지는 온톨로지 관리자).
- 목적: `data/samples/robot/` 시연(PDM CAD 볼트 → OPMS 등록 → 같음·후보)에 필요한 분류. 현재 온톨로지(0.14.0)에는 `HexBolt`·`HexFlangeBolt`·`WingBolt`뿐이다.
- 근거: 12A STEP의 표준 부품 설명 `SCREW-SOCKET_HEAD_CAP_SCREW-M4X15;0.7,15`, 컨트롤러의 `FLAT HEAD CAP SCREW M3*6`.
- 구분 속성 `socketSize`(육각구멍 크기, mm)는 같은 부모(`Bolt`)의 리프끼리 구분 속성이 달라야 하는 lint W4를 지키려는 것이다. 값은 CAD에 없어 시연 데이터에서 ISO 4762 관례 값(M3 2.5, M4 3)으로 채웠다.

## 내용(`ontology/` 복사본에 덧붙인 것)

```yaml
### classes.yaml
# ---- 로봇 시연: 소켓 헤드 캡 볼트(초안) ----
  SocketHeadBolt:
    parent: Bolt
    label: {ko: 육각구멍붙이볼트, en: Socket head cap screw}
    definition: 원통 머리에 육각 구멍이 있어 육각 렌치로 조이는 볼트
    distinguishing_properties: [socketSize]

### properties.yaml
# ---- 로봇 시연: 소켓 헤드 캡 볼트(초안) ----
  socketSize:       {label: {ko: 육각구멍 크기, en: Hex socket size}, datatype: decimal, canonical_unit: mm, assume_unit: true}

### constraints.yaml
# ---- 로봇 시연: 소켓 헤드 캡 볼트(초안) ----
  SocketHeadBolt:
    strengthGrade:    {required: true}
    socketSize:       {required: true, min: 1.5}
```

`vocab/terms.csv`에는 표기 8행(육각구멍붙이볼트, 소켓헤드볼트, 소켓 헤드 캡 스크류, Socket head cap screw 등)을 더했고(`렌치볼트`는 시험이 만드는 가상 클래스 `SocketBolt`의 표기와 겹쳐 L4 오류가 나므로 뺐다) `ontology.yaml`의 `version`은 0.14.0 → 0.15.0이다.

## 실행으로 확인한 것(복사본)

| 검사 | 결과 |
|---|---|
| 컴파일·lint | 성공. **오류 0, 경고 0**. 클래스 17 → 18 |
| diff | 클래스 +1, 속성 +1, `HexBolt`·`HexFlangeBolt`의 `sibling_markers` 변경 2(형제가 늘어서 생기는 값이며 제안 검사도 허용한다). bump = minor |
| 핵심 속성 | `threadSize`(블로킹)·`length`·`material`·`surfaceTreatment`·`pitch`(`Bolt`에서 상속) |

## 확인하지 못한 것

- 시험 기대값: `tests/unit/test_compile.py`가 버전 `0.14.0`을 단언한다. 적용하면 기대값 변경 승인이 필요하다.
- gold·eval·챗봇 프롬프트 크기(여유 약 25자)에 미치는 영향은 실행하지 않았다.
- `CR-NEXT-head-type-ontology`(머리 모양을 개념 속성으로 구분)와의 관계: 이 초안은 그 CR 없이 별도 리프로 구분한다. 머리 모양이 늘면 그 CR이 맞을 수 있다.

## 적용하면서 바꾼 것(11/11)

| 파일 | 변경 |
|---|---|
| `ontology/` 5파일 | 위 내용 추가, `version` 0.14.0 → 0.15.0 (추가 22줄·삭제 1줄) |
| `tests/fixtures/ontology/` 4파일 | `classes`·`properties`·`constraints`·`terms.csv`를 같은 내용으로(실제 원본과 해시가 같아야 한다). `ontology.yaml`은 시험용 버전 0.3.0이라 그대로 |
| `tests/unit/test_compile.py` | 실제 원본 버전 기대값 0.14.0 → 0.15.0, `sibling_markers` 기대값(HexBolt `["flangeDiameter","socketSize"]`, HexFlangeBolt `["socketSize"]`, SocketHeadBolt `["flangeDiameter"]`) |
| `tests/unit/test_ontology_diff.py` | 클래스 집합에 `SocketHeadBolt`, 속성 수 16 → 17, 단위 변경 시험의 속성 목록에 `socketSize` |
| `tests/unit/test_compiled_api.py` | `Bolt` 하위 목록·리프 목록·형제 표지에 `SocketHeadBolt` |

모두 클래스·속성이 하나 늘어서 생기는 기대값 변화이고, 시험을 지우거나 건너뛰지 않았다. 적용 전 기준 커밋(`3b63617`)에서 같은 시험 147개는 모두 통과했다.

## 개발 DB 반영(미실시)

`registry ontology diff`로 보면 개발 Neo4j는 **0.13.0**이다. 0.14.0(나사 방향 필수, KAN-126)도 아직 반영되지 않았고 이번 0.15.0이 더해진다. `ontology sync`는 기존 부품 재검증 보고를 내므로 실행 전에 확인이 필요하다.
