"""온톨로지 제안 Agent(CR-003). 그래프 밖 서비스다. 노드는 이 패키지를 쓰지 않는다(RegistryContext에 넣지 않는다).

- records.py: 제안 레코드 형식, 상태 값·전이 표, 닫힌 오류 코드, 저장·이력·생성 Protocol, ProposalDeps(U3a. 다른 단위는 읽기만 한다)
- draft.py: LLM 제안 출력의 후처리 → 정규형 제안(ProposalDraft). 인용 대조, 문자열 정규화·상한, 코드 형식, 이스케이프
- check.py: 제안 검사(적용 전 검사, 가상 적용 원본의 compile + lint, '추가만' 판정) → draft·invalid
- service.py: ProposalService(ProposalGenerator 구현). 운영 DB payload → LLM 구조화 출력 1회 → draft.py → check.py. 쓰지 않는다
- followup.py: 관계 연결과 읽을 때 계산하는 화면 값(request_state·class_suggestion·proposal_state·class_assignment). 순수 함수
- apply.py: 사람이 승인한 제안을 ontology/ YAML·CSV에 덧붙이는 유일한 경로(관리자 CLI apply·revert). 커밋하지 않는다.
  웹 API와 실행기는 import하지 않는다
- digest.py: 제안 내용 지문(CR-010 G13). 판단 행·A-35 동시성 키·그래프 캐시 키·apply 경고·reconcile 14가 쓴다. 순수 함수
- graph_types.py: 제안 관계 그래프의 접점(CR-010 C10-0). BuiltGraph·ProposalGraphBuilder·ProposalNotReady·GraphBusy
- graph.py: 제안 관계 그래프 빌더(CR-010 C10-1). 현재 기준 check_with_virtual → 후보·상태·등급 → 접기 → 배치 칸. 순수 함수
- graph_service.py: ProposalGraphBuilder 구현(CR-010 G14). (지문, 기준) LRU, 계산 슬롯, codes_ever 기준 해시당 1회
- judgement.py: 웹 등록 판단 가능 여부(CR-010 J7·J8, decision_options). 순수 함수
- synced.py: sync 뒤 반영 표시(mark-synced: approved → applied, 겹친 제안 → superseded). sync CLI·reconcile 검사 9가 부른다
- 구현: stores/proposal_store.py(SqlProposalStore), ontology/source.py(FileOntologyHistory·Neo4jOntologyHistory).
  조립은 context.py 한 곳(Backend.proposals, generate = ProposalService)
"""
