# ontology_head

`tests/fixtures/ontology`의 복사본에 머리 모양을 고정 값으로 구분하는 규칙(CR-NEXT 머리 모양 온톨로지)을 더한 별도 온톨로지다.
실제 `ontology/`와 해시가 같아야 한다는 시험(`test_fixture_is_copy_of_real_ontology`)은 `tests/fixtures/ontology`만 본다. 여기는 보지 않는다.

- `headType`(concept, 체계 `head_type`): `Bolt`에 `required: false`, 개념 9개(`Hex`·`Socket`·`Button`·`Countersunk`·`Carriage`·`Eye`·`U`·`Anchor`·`HexFlange`)
- 고정 값: `HexBolt = Hex`, `HexFlangeBolt = HexFlange`, `SocketHeadBolt = Socket`, `ButtonHeadBolt = Button`, `CountersunkHeadBolt = Countersunk`
- `SocketHeadBolt`·`ButtonHeadBolt`·`CountersunkHeadBolt`는 구분 속성이 같고(`socketSize`) 머리 모양만 다르다
- 버전은 fixture 계열(0.3.1)이다

알려 둘 것: lint의 `_siblings`가 아직 쌍 단위가 아니라(CR-NEXT U2의 몫) 이 온톨로지를 컴파일하면 위 세 리프에 W4 경고가 난다.
컴파일 오류는 없다. U2가 `_siblings`를 고정 값 비교로 바꾸면 W4가 사라져야 하고, 그때 이 안내와 W4 기대를 함께 고친다.
