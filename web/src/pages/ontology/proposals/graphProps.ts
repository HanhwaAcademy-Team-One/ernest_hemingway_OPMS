// 제안 관계 그래프 컴포넌트의 props 형식(CR-010 C10-0에서 고정). C10-3이 ProposalGraph·NodeDetail을 구현하고,
// C10-4(ProposalReviewPage)는 이 형식으로만 쓴다. 두 단위가 병렬로 일하므로 형식을 바꾸려면 두 단위가 함께 바꾼다.
// 노드·간선·상태·배치 칸(layer·slot·order)·판단 가능 여부는 모두 서버 값(A-34 ProposalGraphView)이다. 화면은 그리기만 한다.
import type { GraphNodeView, ProposalGraphView } from '../../../contract.gen';

/** 그래프·표 보기 선택을 기억하는 브라우저 저장소 키(읽기·쓰기 모두 try/catch, 5.3절) */
export const GRAPH_VIEW_STORAGE_KEY = 'kplm.proposalGraphView';

/** 그래프 보기 방식. 768px 미만에서는 표가 기본이다(5.3절). 전환은 ProposalGraph 안에서 한다 */
export type GraphViewMode = 'graph' | 'table';

/** 관계 그래프(SVG + 표 보기 전환). ProposalGraph.tsx(C10-3) */
export interface ProposalGraphProps {
  /** A-34 응답 그대로 */
  view: ProposalGraphView;
  /**
   * 선택한 노드 id. null이면 컴포넌트가 처음 선택(목표 클래스, 없으면 코드순 첫 새 클래스)을 정해 onSelect로 알린다.
   * 페이지가 선택을 들고 있어 노드 상세 패널과 함께 쓴다
   */
  selectedId: string | null;
  /** 노드를 고르면(클릭·Enter·Space·Esc) 부른다 */
  onSelect: (id: string) => void;
}

/** 노드 상세 패널(aria-live="polite"). NodeDetail.tsx(C10-3) */
export interface NodeDetailProps {
  view: ProposalGraphView;
  /** 선택한 노드. 없으면 안내 문구 */
  node: GraphNodeView | null;
}
