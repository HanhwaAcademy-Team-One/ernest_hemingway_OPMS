"""온톨로지 제안 Agent(CR-003). 그래프 밖 서비스다. 노드는 이 패키지를 쓰지 않는다(RegistryContext에 넣지 않는다).

- records.py: 제안 레코드 형식, 상태 값·전이 표, 닫힌 오류 코드, 저장·이력·생성 Protocol, ProposalDeps(U3a. 다른 단위는 읽기만 한다)
- draft.py·check.py·service.py: LLM 출력 후처리, 제안 검사, 생성 서비스(ProposalGenerator 구현, U3b·U3c)
- followup.py: 관계 연결과 화면 값(class_suggestion 등, 읽을 때 계산, U4)
- apply.py: 사람이 승인한 제안을 원본에 덧붙이는 유일한 경로(CLI apply·--revert만 쓴다, U5). 웹·실행기는 import하지 않는다
- synced.py: sync 뒤 applied·superseded 표시(sync CLI·mark-synced, reconcile 검사 9의 판정, U5)
- 구현: stores/proposal_store.py(SqlProposalStore), ontology/source.py(FileOntologyHistory·Neo4jOntologyHistory)
"""
