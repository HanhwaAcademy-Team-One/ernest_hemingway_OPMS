"""온톨로지 제안 Agent(CR-003). 그래프 밖 서비스다. 노드는 이 패키지를 쓰지 않는다(RegistryContext에 넣지 않는다).

- records.py: 제안 레코드 형식, 상태 값·전이 표, 닫힌 오류 코드, 저장·이력·생성 Protocol, ProposalDeps(U3a. 다른 단위는 읽기만 한다)
- 구현: stores/proposal_store.py(SqlProposalStore), ontology/source.py(FileOntologyHistory·Neo4jOntologyHistory)
"""
