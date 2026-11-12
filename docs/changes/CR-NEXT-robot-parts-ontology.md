# CR-NEXT 협동로봇 사용설명서 기반 부품 정의와 온톨로지 확장

- 상태: **초안(승인 전)**. `ontology/`·코드·테스트·settings·contracts·web은 바꾸지 않았다. 이 문서만 있다(CLAUDE.md '멈추고 물어볼 것').
- 작성: 2026-11-11, 기준 브랜치 `KAN-130-챗봇-기능-개선` `7c19ff9`, 온톨로지 0.14.0. CR 번호는 사용자가 부여한다(그때까지 NEXT).
- 입력: `Desktop\robot`의 HCR-A(2G) 사용설명서 KR·EN V2.2(PDF), STEP 4개(HCR-3A·5A·12A 본체, 컨트롤러 HC-P2). 추출 결과 CSV는 `Desktop\robot\부품사양서_csv\`.

## 0. 한 줄 결론

지금 온톨로지는 볼트·너트·와셔 3계열뿐이라 이 문서의 부품 대부분(로봇 암·컨트롤러·케이블·핀·커버)은 들어갈 클래스가 없다. **추가만으로 클래스 11개·속성 18개·개념 5개·단위 3개를 더하면** 같은 파이프라인이 코드 수정 없이 처리한다(원칙 1, PRD #storage). 아래 초안은 `ontology/` 복사본에 적용해 **컴파일 성공, lint 오류 0·경고 0, 현재와의 diff는 추가뿐(minor, 0.14.0 → 0.15.0)**임을 실행으로 확인했다.

## 1. 입력 확인: 인코딩 문제였나

| 확인 | 결과 |
|---|---|
| PDF 한글 글자 코드 | 정상 한글 음절(U+AC00~D7A3) 47,230자. 깨진 코드(U+FFFD)는 0 |
| 깨져 보인 원인 | ① 터미널 표시(cp949 콘솔)와 `pdftotext`가 이 PDF의 폰트(맑은 고딕 부분 집합)를 못 읽어 한글이 빈칸이 된 것. 파일 자체는 정상이다 ② `` 등 171자는 Wingdings 글머리표(한글 아님) |
| 추출 방법 | `pdfplumber`로 읽어 UTF-8 파일로 저장. CSV는 UTF-8 BOM(엑셀에서 바로 열림) |
| 영문판 대조 | 구성품 표, Appendix F 사양(가반 중량·작업 반경·무게·IP·I/O·케이블 길이), 설치 볼트 표(M6·M8·M12, 15·15·25mm, 30·45·140Nm), M4×10 접지 볼트, M6 툴 볼트, M14 컨트롤러 볼트+평 와셔가 모두 KR과 일치 |
| 복원하지 못한 것 | 컨트롤러 STEP의 부품 5개 이름은 한글이 **CAD 내보내기에서 밑줄로 바뀐 것**(`______1-44077_1`)이라 원본에 정보가 없다. `\X2\` 이스케이프는 작성자 이름·상태 같은 메타데이터뿐이었다 |

## 2. 문서에서 읽은 부품과 정의

| 문서의 부품 | 근거 | 클래스(제안) | 지금 온톨로지 |
|---|---|---|---|
| 로봇 고정·접지·툴 고정·컨트롤러 고정 볼트 | 3.3~3.6 | `Bolt` 하위(머리 모양이 문서에 없다. 8절 Q3) | 클래스는 있으나 리프를 못 정한다 |
| 컨트롤러 고정용 평 와셔(M14) | 3.6 | `FlatWasher` | **있음** |
| 로봇 고정 볼트 커버(3A·5A, 4개) | 1.2, 3.3 | `BoltCover` | 없음 → 추가 |
| 위치 결정 핀(Φ5·Φ8, 2개) | 3.3 | `LocatingPin` | 없음 → 추가 |
| 전원·툴 I/O·EtherCAT·암-컨트롤러·펜던트 케이블 | 1.2, App. E·F | `Cable`(용도 개념 5개) | 없음 → 추가 |
| 커넥터(CAD: HAN 3A, JL05-2A20-29 등) | STEP | `Connector` | 없음 → 추가 |
| 로봇 암 HCR-3A·5A·12A | 1.2, App. F | `RobotArm` | 없음 → 추가 |
| 로봇 컨트롤러 | 1.2, App. F | `RobotController` | 없음 → 추가 |
| 티칭 펜던트 | 1.2, App. F | `TeachPendant` | 없음 → 추가 |
| 팔·조인트 하우징·커버·베이스(CAD) | STEP | 정의하지 않는다(D6) | 범위 밖 |
| 티칭 펜던트 고정용 브라켓 | 1.2 | 정의하지 않는다(사양이 문서에 없다. Q5) | 보류 |

## 3. 설계 결정

| 번호 | 결정 | 근거 |
|---|---|---|
| D1 | `SACC-DSI-M8MS-8CON-M8/0,5 – 1424230` 같은 제조사 품번은 **속성이 아니라 협력사 품번**이다. `:SupplierPart`와 `confirm_doc_supplier_part_no`로 다룬다 | CLAUDE.md 용어·원칙 16 |
| D2 | HCR-3A·5A·12A는 클래스가 아니라 **같은 클래스(`RobotArm`)의 서로 다른 품번**이다. 모델명을 블로킹 속성으로 둬 같은 모델만 중복 후보가 된다 | 클래스는 부품 종류(CLAUDE.md 용어). 볼트의 M6·M8과 같은 구조 |
| D3 | 블로킹 속성은 문자열·개념형만 된다. 그래서 `RobotArm`·`RobotController`·`TeachPendant`는 `modelName`, `Cable`은 `cableFunction`(개념), `Connector`는 `connectorSeries`, `LocatingPin`은 `material`(개념), `BoltCover`는 `threadSize`를 블로킹으로 둔다 | `compile.py:35 BLOCKING_DATATYPES`, lint L6 |
| D4 | 같은 부모의 리프는 구분 속성이 달라야 한다(W4, 제안 검사에서는 L5 오류). `Equipment` 아래 `RobotArm`(payload)·`RobotController`(digitalInputs), `ElectricalPart` 아래 `Cable`(cableFunction)·`Connector`(connectorSeries)는 서로 다른 필수 속성으로 구분한다. 구분할 속성이 없는 `TeachPendant`와 `BoltCover`는 중간 클래스(`OperatingDevice`·`Cover`) 아래 혼자 둔다 | `lint.py _siblings` |
| D5 | `kg`(질량)·`Nm`(토크) 단위를 `units.csv`에 더한다. `N.m`은 `Nm`과 같은 표기로 판정돼 컴파일 오류라 넣지 못한다(실행으로 확인). **`units.csv`는 제안 적용 명령이 쓰지 않으므로 관리자가 직접 더한다** | `compile.py` 단위 표기 검사, PRD 온톨로지 제안 apply 절(`units.csv`·`rules.yaml`은 쓰지 않는다) |
| D6 | 팔·하우징·베이스 같은 **자체 가공 부품**은 구매·재사용 부품이 아니라 조립품 구성이므로 정의하지 않는다. 조립품·BOM은 확장 '제품과 BOM'(D8)이다 | PRD 2절 범위 |
| D7 | 문서에 값이 없으면 추측하지 않는다. 핀 재질, 커버의 볼트 규격, 펜던트 모델명은 사용설명서에 없으므로 **필수 속성 누락(`missing_required`)으로 검토에 멈춘다**. 이게 설계 의도다 | CLAUDE.md 원칙 4 |
| D8 | 설치 볼트와 로봇의 짝(HCR-3A ↔ M6 볼트)은 단계 C로 미룬다. 지금 `mates_with`는 두 클래스가 **같은 이름의 속성**(`threadSize`)을 가져야 한다. `RobotArm`의 `mountingThreadSize`는 이름이 달라 쓸 수 없고, `threadSize`를 로봇에 붙이면 뜻이 틀어진다 | `rules/mates_with.py` |

## 4. 초안(검증 완료)

아래는 `ontology/` 복사본 끝에 덧붙인 내용이다. **실제 `ontology/`에는 적용하지 않았다.**

### 4.1 `classes.yaml`

```yaml
  # ---- 로봇 사용설명서 기반 확장(초안) ----
  Cover:
    parent: MechanicalPart
    label: {ko: 커버, en: Cover}
    definition: 부품이나 체결부를 덮어 가리고 보호하는 부품
  BoltCover:
    parent: Cover
    label: {ko: 볼트 커버, en: Bolt cover}
    definition: 고정 볼트 머리 위에 덮어 볼트를 가리고 보호하는 커버
    key_properties:
      - {prop: threadSize, blocking: true, weight: 1}
      - {prop: material, weight: 1}
  LocatingPin:
    parent: MechanicalPart
    label: {ko: 위치 결정 핀, en: Locating pin}
    definition: 부품을 정확한 위치에 맞추려고 끼우는 핀
    distinguishing_properties: [pinDiameter]
    key_properties:
      - {prop: material, blocking: true, weight: 1}
      - {prop: pinDiameter, weight: 1, tolerance: 0, tolerance_type: absolute}
      - {prop: length, weight: 1, tolerance: 0, tolerance_type: absolute}
  ElectricalPart:
    label: {ko: 전기 부품, en: Electrical part}
    definition: 전기 신호나 전력을 전달하거나 잇는 부품
  Cable:
    parent: ElectricalPart
    label: {ko: 케이블, en: Cable}
    definition: 전원·신호를 전달하는 선
    distinguishing_properties: [cableFunction]
    key_properties:
      - {prop: cableFunction, blocking: true, weight: 1}
      - {prop: length, weight: 1, tolerance: 0, tolerance_type: absolute}
      - {prop: pinCount, weight: 1, tolerance: 0, tolerance_type: absolute}
  Connector:
    parent: ElectricalPart
    label: {ko: 커넥터, en: Connector}
    definition: 케이블이나 기기를 전기적으로 이어 주는 접속 부품
    distinguishing_properties: [connectorSeries]
    key_properties:
      - {prop: connectorSeries, blocking: true, weight: 1}
      - {prop: pinCount, weight: 1, tolerance: 0, tolerance_type: absolute}
  Equipment:
    label: {ko: 장비, en: Equipment}
    definition: 단독으로 기능하는 장치
  RobotArm:
    parent: Equipment
    label: {ko: 로봇 암, en: Robot arm}
    definition: 관절로 움직여 물체를 옮기거나 조립하는 협동로봇의 팔
    distinguishing_properties: [payload]
    key_properties:
      - {prop: modelName, blocking: true, weight: 1}
      - {prop: payload, weight: 1, tolerance: 0, tolerance_type: absolute}
      - {prop: reach, weight: 1, tolerance: 0, tolerance_type: absolute}
      - {prop: repeatability, weight: 1, tolerance: 0, tolerance_type: absolute}
  RobotController:
    parent: Equipment
    label: {ko: 로봇 컨트롤러, en: Robot controller}
    definition: 로봇 암에 전원을 주고 움직임과 입출력을 제어하는 장치
    distinguishing_properties: [digitalInputs]
    key_properties:
      - {prop: modelName, blocking: true, weight: 1}
      - {prop: digitalInputs, weight: 1, tolerance: 0, tolerance_type: absolute}
      - {prop: digitalOutputs, weight: 1, tolerance: 0, tolerance_type: absolute}
  OperatingDevice:
    parent: Equipment
    label: {ko: 조작 장치, en: Operating device}
    definition: 사람이 기기를 조작하고 상태를 보는 장치
  TeachPendant:
    parent: OperatingDevice
    label: {ko: 티칭 펜던트, en: Teach pendant}
    definition: 터치스크린으로 로봇을 조작하고 프로그래밍하는 휴대용 단말
    key_properties:
      - {prop: modelName, blocking: true, weight: 1}
      - {prop: ipRating, weight: 1}
```

### 4.2 `properties.yaml`

```yaml
  # ---- 로봇 사용설명서 기반 확장(초안) ----
  modelName:        {label: {ko: 모델명, en: Model name}, datatype: string}
  payload:          {label: {ko: 가반 중량, en: Payload}, datatype: decimal, canonical_unit: kg}
  reach:            {label: {ko: 작업 반경, en: Reach}, datatype: decimal, canonical_unit: mm, assume_unit: true}
  repeatability:    {label: {ko: 반복정밀도, en: Repeatability}, datatype: decimal, canonical_unit: mm, assume_unit: true}
  weight:           {label: {ko: 무게, en: Weight}, datatype: decimal, canonical_unit: kg}
  degreesOfFreedom: {label: {ko: 자유도, en: Degrees of freedom}, datatype: decimal}
  ipRating:         {label: {ko: IP 등급, en: IP rating}, datatype: string, pattern: "^IP[0-9X]{2}$"}
  mountingThreadSize: {label: {ko: 설치 볼트 규격, en: Mounting bolt size}, datatype: string, pattern: "^M[0-9]+(\\.[0-9]+)?$"}
  mountingBoltLength: {label: {ko: 설치 볼트 길이, en: Mounting bolt length}, datatype: decimal, canonical_unit: mm, assume_unit: true}
  mountingTorque:   {label: {ko: 설치 체결 토크, en: Mounting torque}, datatype: decimal, canonical_unit: Nm}
  digitalInputs:    {label: {ko: 디지털 입력 수, en: Digital inputs}, datatype: decimal}
  digitalOutputs:   {label: {ko: 디지털 출력 수, en: Digital outputs}, datatype: decimal}
  analogInputs:     {label: {ko: 아날로그 입력 수, en: Analog inputs}, datatype: decimal}
  analogOutputs:    {label: {ko: 아날로그 출력 수, en: Analog outputs}, datatype: decimal}
  pinDiameter:      {label: {ko: 핀 지름, en: Pin diameter}, datatype: decimal, canonical_unit: mm, assume_unit: true}
  cableFunction:    {label: {ko: 케이블 용도, en: Cable function}, datatype: concept, scheme: cable_function}
  pinCount:         {label: {ko: 핀 수, en: Pin count}, datatype: decimal}
  connectorSeries:  {label: {ko: 커넥터 계열, en: Connector series}, datatype: string}
```

### 4.3 `constraints.yaml`

```yaml
  # ---- 로봇 사용설명서 기반 확장(초안) ----
  BoltCover:
    threadSize:       {required: true}
    material:         {required: false}
  LocatingPin:
    material:         {required: true}
    pinDiameter:      {required: true, min: 0.5}
    length:           {required: false, min: 1}
  Cable:
    cableFunction:    {required: true}
    length:           {required: true, min: 1}
    pinCount:         {required: false, min: 1}
  Connector:
    connectorSeries:  {required: true}
    pinCount:         {required: false, min: 1}
  RobotArm:
    modelName:        {required: true}
    payload:          {required: true, min: 0.1}
    reach:            {required: true, min: 1}
    repeatability:    {required: false}
    weight:           {required: false}
    degreesOfFreedom: {required: false}
    ipRating:         {required: false}
    mountingThreadSize: {required: false}
    mountingBoltLength: {required: false}
    mountingTorque:   {required: false}
  RobotController:
    modelName:        {required: true}
    digitalInputs:    {required: true}
    digitalOutputs:   {required: true}
    analogInputs:     {required: false}
    analogOutputs:    {required: false}
    weight:           {required: false}
    ipRating:         {required: false}
  TeachPendant:
    modelName:        {required: true}
    ipRating:         {required: false}
```

### 4.4 `vocab/concepts.csv` · `vocab/terms.csv` · `units.csv` · `ontology.yaml`

```csv
# concepts.csv
cable_function,Power,전원,,true,false
cable_function,ToolIO,툴 I/O,,true,false
cable_function,EtherCAT,EtherCAT,,true,false
cable_function,RobotLink,로봇 암-컨트롤러 연결,,true,false
cable_function,PendantLink,티칭 펜던트-컨트롤러 연결,,true,false
# units.csv (관리자가 직접)
mass,kg,kg,1
mass,g,kg,0.001
torque,Nm,Nm,1
```

`terms.csv`는 위 클래스 7개·속성 10개의 한국어·영어 표기 행이다(map_class가 직접 표기 일치로 쓴다). `ontology.yaml`의 `version`은 `0.14.0` → `0.15.0`이다.

### 4.5 실행으로 확인한 것

| 검사 | 명령 | 결과 |
|---|---|---|
| 컴파일 | `compile_ontology(복사본)` | 성공. 클래스 17 → 28 |
| lint | `lint(원본, 스냅샷)` | **오류 0, 경고 0**(현재 원본도 경고 0) |
| diff | `diff_compiled(현재, 복사본)` | 클래스 +11, 속성 +18, 개념 +5, 단위 +3, **변경·삭제 0**, bump = minor |
| 제안 방식으로 적용 가능한가 | 추가만이므로 `registry ontology proposal apply`의 '추가만' 검사에 맞다. 단 `units.csv`는 그 명령이 쓰지 않는다(D5) | 읽어서 확인(적용은 하지 않았다) |

## 5. 문서 값이 들어가는 모습(예)

| CSV 행 | 클래스 | 속성 값 | 막히는 곳 |
|---|---|---|---|
| 로봇 암 HCR-3A | `RobotArm` | modelName=HCR-3A, payload=3 kg, reach=630 mm, repeatability=0.05 mm, weight=13 kg, degreesOfFreedom=6, ipRating=IP64, mountingThreadSize=M6, mountingBoltLength=15, mountingTorque=30 Nm | 없음 |
| 로봇 컨트롤러 | `RobotController` | digitalInputs=16, digitalOutputs=16, analogInputs=2, analogOutputs=2, weight=17.6 kg, ipRating=IP20 | **modelName**: 사용설명서에는 모델명이 없다(STEP 파일명 HC-P2만 있다). 검토에서 사람이 넣는다 |
| 티칭 펜던트 | `TeachPendant` | ipRating=IP20 | **modelName** 없음(위와 같다) |
| 암-컨트롤러 케이블 | `Cable` | cableFunction=RobotLink, length=6 m → 6000 mm(`m` 단위는 이미 있다) | 없음 |
| 툴 I/O 케이블 | `Cable` | cableFunction=ToolIO, length=0.5 m(제조사 품번 접미사 `/0,5`에서 읽은 추정, 확인 필요), pinCount=8(핀맵) | 제조사 품번 `1424230`은 협력사 품번으로 |
| 위치 결정 핀 | `LocatingPin` | pinDiameter=5 mm | **material** 없음(D7) |
| 로봇 고정 볼트 커버 | `BoltCover` | (4개, 3A·5A) | **threadSize** 없음(D7) |

## 6. 단계와 승인 항목

| 단계 | 내용 | 승인 필요 |
|---|---|---|
| A | 위 초안 중 **부품급 클래스**: `LocatingPin`, `Cover`·`BoltCover`, `ElectricalPart`·`Cable`·`Connector` + 속성·개념·표기 | `ontology/` 내용 변경, 온톨로지 제안 apply 또는 관리자 PR |
| B | **장비급 클래스**: `Equipment`·`RobotArm`·`RobotController`·`OperatingDevice`·`TeachPendant` + 속성·`units.csv`(kg·Nm). 부품 마스터에 장비를 등록할지는 제품·BOM 확장(D8)과 맞춰야 한다(Q1) | 같음 + `units.csv` 직접 수정 |
| C | 설치 볼트 ↔ 로봇 짝: `mates_with`의 `blocking`을 두 클래스의 서로 다른 속성 이름으로 쓸 수 있게 한다(예: `blocking: {from: threadSize, to: mountingThreadSize}`) | 규칙 유형 스키마·컴파일러 변경(코드), 프롬프트·계약 영향 확인 |
| 공통 | 적용 뒤 `registry ontology diff` → `sync`, gold·eval 확인, 현재 `ontology/`를 읽는 시험의 기대값(클래스 수 등) 확인. 코딩 에이전트는 적용·커밋하지 않는다 | 온톨로지 관리자 |

## 7. 확인하지 못한 것(솔직하게)

- **전체 시험을 돌리지 않았다.** 초안은 복사본에서만 컴파일했고 `ontology/`는 그대로라 gold·단위·eval은 영향이 없다. 실제 적용 때 클래스·속성이 늘어 map_class 후보 목록과 프롬프트 크기(챗봇 계획 프롬프트 한도 여유 약 25자)가 달라질 수 있다.
- 실제 LLM으로 이 사용설명서에서 값을 뽑는 정확도는 보지 않았다. 이 문서는 **부품 사양서가 아니라 사용설명서**라 한 부품의 값이 여러 쪽에 흩어져 있다. 파이프라인 입력(문서 1개 = 부품 1개 또는 부품 목록 표)에 맞추려면 Desktop의 CSV처럼 먼저 표로 정리해야 한다.
- 단위 변환(`3 kg`, `30 Nm`)을 추출·정규화 코드로 돌려 보지 않았다. 컴파일(단위가 `units.csv`에 있는지)만 확인했다.
- 컨트롤러 STEP의 커넥터 이름(HAN 3A 등)이 어느 제조사 계열인지는 문서에 없다. `connectorSeries` 값은 제조사 카탈로그로 확정해야 한다.

## 8. 질문(사용자 결정)

1. **장비(로봇 암·컨트롤러·펜던트)를 부품 마스터(`:Part`)에 등록할 대상으로 보는가?** 아니면 제품·BOM 확장으로 미루고 단계 A(부품급)만 하는가?
2. 케이블을 한 클래스(`Cable`+용도 개념)로 둘지, 용도별 클래스로 쪼갤지(지금은 한 클래스. 용도가 늘면 개념 추가만으로 된다).
3. 머리 모양을 모르는 볼트(예: 로봇 고정 볼트)를 어떻게 받을지: 검토에서 사람이 `HexBolt` 등을 고르거나, `CR-NEXT-head-type-ontology`(머리 모양 개념)를 먼저 진행.
4. `units.csv`에 `kg`·`Nm`을 더해도 되는가(관리자 직접 수정).
5. 티칭 펜던트 고정용 브라켓 등 사양이 없는 구성품은 정의를 보류해도 되는가.

> v3(11/11): 이 문서 4.1절의 `BoltCover`는 삭제하고 `Cover`를 리프로 바꾼다(`CR-NEXT-onto-pdm-merge-prep.md` 11장).
