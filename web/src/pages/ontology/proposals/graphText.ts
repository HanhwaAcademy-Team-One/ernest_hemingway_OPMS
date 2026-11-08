// 제안 관계 그래프(CR-010 5.2·5.3절)의 고정 문구 표. 서버 값(종류·상태·표식·간선 종류·검사 출처)을 문구로 옮기기만 한다.
// 판단은 하지 않는다. 문자열은 화면에서 텍스트 노드(SVG <text>·<title>, HTML 텍스트)로만 그린다.
import type { GraphEdgeView, GraphFinding, GraphNodeView, ProposalGraphView } from '../../../contract.gen';

export type GraphStatus = GraphNodeView['status'];
export type GraphNodeKind = GraphNodeView['kind'];
export type GraphLane = GraphNodeView['lane'];
export type GraphNodeFlag = GraphNodeView['flags'][number];
export type GraphEdgeKind = GraphEdgeView['kind'];

/** 그래프 상자 위 표식. existing은 표식 없이 실선이다 */
export const STATUS_MARK: Record<GraphStatus, string | null> = { new: '새', changed: '영향', existing: null };
/** 표·상세·aria에 쓰는 상태 이름 */
export const STATUS_TEXT: Record<GraphStatus, string> = { new: '새', changed: '영향받는', existing: '기존' };

export const KIND_TEXT: Record<GraphNodeKind, string> = {
  class: '클래스', property: '속성', scheme: '개념 체계', concept: '개념', term: '표기', more: '접힌 항목'
};

/** 차선 순서(왼쪽 → 오른쪽). 서버 nodes도 이 순서다 */
export const LANES: readonly GraphLane[] = ['class', 'property', 'concept', 'term'];
export const LANE_TEXT: Record<GraphLane, string> = { class: '클래스', property: '속성', concept: '개념·체계', term: '표기' };

export const FLAG_TEXT: Record<GraphNodeFlag, string> = {
  target: '목표', family_root: '계열 루트', leaf: '리프', ancestor: '조상', sibling: '형제', key: '핵심',
  blocking: '블로킹', distinguishing: '구분', sibling_marker: '형제 구분', required: '필수', reused: '재사용',
  already_present: '이미 있음', selectable: '선택 가능', none_concept: '없음 개념', collision: '충돌'
};

export const EDGE_TEXT: Record<GraphEdgeKind, string> = {
  subclass_of: '상위 클래스', declares: '제약 선언', key_property: '핵심 속성', distinguished_by: '구분 속성',
  uses_scheme: '개념 체계 사용', in_scheme: '체계 소속', broader: '상위 개념', labels: '표기 대상', collides_with: '표기 충돌'
};

export const FINDING_SOURCE_TEXT: Record<GraphFinding['source'], string> = { check_basis: '현재 기준', check_base: '생성 때' };
export const SEVERITY_TEXT: Record<GraphFinding['severity'], string> = { error: '오류', warning: '경고' };

/** 가상 적용 컴파일 실패의 이유로 보이는 서버 검사 코드: compile, lint 오류(lint:L1 … lint:L6). 판단 없이 코드로 고르기만 한다 */
const isCompileReason = (f: GraphFinding) => f.severity === 'error' && (f.code === 'compile' || /^lint:L\d$/.test(f.code));

/** 노드에 붙지 않은 검사 결과와 노드의 검사 결과에서 컴파일 실패 이유를 모은다(같은 항목은 한 번). 서버가 만든 문장 그대로다 */
export function compileReasons(view: Pick<ProposalGraphView, 'findings' | 'nodes'>): GraphFinding[] {
  const seen = new Set<string>();
  return [...view.findings, ...view.nodes.flatMap((n) => n.findings)].filter((f) => {
    const key = JSON.stringify([f.source, f.code, f.target, f.message]);
    if (!isCompileReason(f) || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/** 글자 수(코드 포인트)로 자르고 '…'를 붙인다. 전체는 <title>과 상세 패널에 있다 */
export function clip(text: string, max: number): string {
  const chars = Array.from(text);
  return chars.length <= max ? text : `${chars.slice(0, Math.max(1, max - 1)).join('')}…`;
}

export interface FindingCount {
  errors: number;
  warnings: number;
}

export function countFindings(findings: GraphFinding[]): FindingCount {
  let errors = 0;
  let warnings = 0;
  for (const f of findings) {
    if (f.severity === 'error') errors += 1;
    else warnings += 1;
  }
  return { errors, warnings };
}

/** '오류 1건, 경고 2건'. 없으면 빈 문자열 */
export function findingText({ errors, warnings }: FindingCount): string {
  const parts: string[] = [];
  if (errors) parts.push(`오류 ${errors}건`);
  if (warnings) parts.push(`경고 ${warnings}건`);
  return parts.join(', ');
}

/** aria-label에 덧붙이는 표식(색 없이도 구별하게). 상자 위 표식과 같은 것만 */
export const MARKED_FLAGS: readonly GraphNodeFlag[] = ['target', 'already_present', 'collision'];

/** 노드의 aria-label: '새 클래스 육각너트(HexNut), 상위 너트, 목표, 경고 1건'(5.3절). 상위 이름은 subclass_of 간선에서 */
export function nodeAriaLabel(node: GraphNodeView, parentLabel: string | null): string {
  const parts = [
    node.kind === 'more'
      ? `${KIND_TEXT.more} ${node.label}(${node.hidden_count ?? 0}개 숨김)`
      : `${STATUS_TEXT[node.status]} ${KIND_TEXT[node.kind]} ${node.label}(${node.code})`
  ];
  if (parentLabel !== null) parts.push(`상위 ${parentLabel}`);
  for (const flag of MARKED_FLAGS) if (node.flags.includes(flag)) parts.push(FLAG_TEXT[flag]);
  const findings = findingText(countFindings(node.findings));
  if (findings) parts.push(findings);
  return parts.join(', ');
}
