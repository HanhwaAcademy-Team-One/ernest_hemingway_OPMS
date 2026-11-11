# ontology_head

`tests/fixtures/ontology`의 복사본에 머리 모양을 고정 값으로 구분하는 규칙(CR-NEXT 머리 모양 온톨로지)을 더한 별도 온톨로지다.
실제 `ontology/`와 해시가 같아야 한다는 시험(`test_fixture_is_copy_of_real_ontology`)은 `tests/fixtures/ontology`만 본다. 여기는 보지 않는다.

- `headType`(concept, 체계 `head_type`): `Bolt`에 `required: false`, 개념 9개(`Hex`·`Socket`·`Button`·`Countersunk`·`Carriage`·`Eye`·`U`·`Anchor`·`HexFlange`)
- 고정 값: `HexBolt = Hex`, `HexFlangeBolt = HexFlange`, `SocketHeadBolt = Socket`, `ButtonHeadBolt = Button`, `CountersunkHeadBolt = Countersunk`
- `SocketHeadBolt`·`ButtonHeadBolt`·`CountersunkHeadBolt`는 구분 속성이 같고(`socketSize`) 머리 모양만 다르다
- 버전은 fixture 계열(0.3.1)이다

알려 둘 것: lint의 `_siblings`가 쌍 단위로 고정 값을 비교하므로(CR-NEXT U2, H7) 위 세 리프는 구분 속성이 같아도
머리 모양 값이 달라 구분된 것으로 본다. 이 온톨로지를 컴파일하면 경고도 오류도 없다(`tests/unit/test_lint.py`가 고정한다).
고정 값을 하나 지우거나 다른 리프와 같게 하면 W4가 다시 나온다.
