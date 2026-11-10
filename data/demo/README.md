# 데모 전용 자료(data/demo)

데모 백엔드(`REGISTRY_BACKEND=gold`)만 읽는다. gold test·평가(`data/specs`·`data/gold`)의 입력이 아니다.

## proposals/

- `lock_nut_spec.md`: 풀림방지너트(나일론 삽입) 사양서. 너트 계열(육각너트·육각플랜지너트)은 있지만 풀림방지너트가 없어
  클래스 매핑이 저신뢰가 된다(KAN-112 전에는 너트 계열이 없어 육각너트 사양서를 썼다)
- `lock_nut_spec.llm.json`: 그 사양서의 가짜 LLM 응답(클래스 매핑 + 온톨로지 제안: Nut 아래 LockNut, 구분 속성 삽입재). 사양서와 짝이다
- 두 파일은 `tests/fixtures/proposals/`의 같은 이름 파일의 사본이다. 테스트(`tests/unit/test_demo_proposal_flow.py`)가 바이트가 같은지 본다. 픽스처를 바꾸면 여기도 같이 바꾼다

데모 흐름(CR-010 4.9절): `lock_nut_spec.md`를 올림 → 처리 → 저신뢰 → 온톨로지 제안 요청 → draft → '관계 그래프로 보기' → 등록 승인(accept) → accepted.
반영(apply) 이후는 데모에서 되지 않는다(버전이 하나뿐이다). 반영은 관리자가 운영 환경에서 CLI로 한다.

**데모 판단은 서버를 끄면 사라진다.** 데모 백엔드의 운영 DB는 임시 폴더의 SQLite이고 서버를 닫을 때 지운다. 판단 패널도 같은 안내를 보인다(`decision.demo`).
