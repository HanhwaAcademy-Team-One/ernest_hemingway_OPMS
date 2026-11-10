"""읽기 전용 보조 챗봇(KAN-110, D33). 파이프라인 그래프 밖의 서비스다.

- 이 패키지는 neo4j·sqlalchemy·registry.api·registry.nodes를 import하지 않는다(tests/unit/test_import_boundaries.py).
  읽기는 ChatReadSource Protocol 하나로만 한다. 구현은 registry/api/chat_source.py에 있다.
- 계약 모델(ChatAskIn·ChatAskOut 등)은 registry.contracts에서 가져온다.
"""
