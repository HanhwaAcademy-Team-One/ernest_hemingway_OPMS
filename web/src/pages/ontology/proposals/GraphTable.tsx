// 제안 관계 그래프의 표 보기(CR-010 5.3절). 그래프와 같은 내용(노드 전부·간선 전부·선택 노드의 유효 속성)을 표로 보인다.
// 접힌 노드는 more 행 하나다. 서버가 준 순서(nodes는 차선·order순, edges는 id순)를 그대로 쓴다. 문자열은 텍스트 노드로만.
import type { ProposalGraphView } from '../../../contract.gen';
import { Badge, dash } from '../common';
import { EffectiveTable, GraphStatusBadge } from './NodeDetail';
import { EDGE_TEXT, FLAG_TEXT, KIND_TEXT, LANE_TEXT, STATUS_TEXT, countFindings, findingText } from './graphText';

export interface GraphTableProps {
  view: ProposalGraphView;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

const TH = 'px-space-sm py-space-xs whitespace-nowrap';
const TD = 'px-space-sm py-space-xs align-top';

function NodeTable({ view, selectedId, onSelect }: GraphTableProps) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left font-body-sm text-body-sm" aria-label="노드 표">
        <caption className="text-left font-body-md-bold text-body-md-bold text-on-surface pb-space-xs">{`노드 ${view.nodes.length}개`}</caption>
        <thead className="bg-panel-head font-label-sm text-label-sm text-on-surface-variant">
          <tr>
            {['차선', '종류', '이름', '코드', '상태', '표식', '검사', '접힌 수'].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}
          </tr>
        </thead>
        <tbody>
          {view.nodes.map((n) => {
            const selected = n.id === selectedId;
            return (
              <tr key={n.id} data-node-row={n.id} className={`border-t border-slate-line ${selected ? 'bg-status-proc-soft' : ''}`}>
                <td className={TD}>{LANE_TEXT[n.lane]}</td>
                <td className={TD}>{KIND_TEXT[n.kind]}</td>
                <th scope="row" className={`${TD} font-normal`}>
                  <button type="button" aria-pressed={selected} onClick={() => onSelect(n.id)}
                    className="text-left text-primary hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary rounded-sm break-words">
                    {n.label}
                  </button>
                </th>
                <td className={`${TD} font-label-sm text-label-sm break-all`}>{n.code}</td>
                <td className={TD}><GraphStatusBadge node={n} /></td>
                <td className={TD}>{n.flags.length ? n.flags.map((f) => FLAG_TEXT[f]).join(' · ') : '-'}</td>
                <td className={TD}>{findingText(countFindings(n.findings)) || '-'}</td>
                <td className={`${TD} font-tabular-data`}>{dash(n.hidden_count)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function EdgeTable({ view }: { view: ProposalGraphView }) {
  const name = (id: string) => {
    const n = view.nodes.find((x) => x.id === id);
    return n ? `${n.label} (${n.code})` : id;
  };
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left font-body-sm text-body-sm" aria-label="관계 표">
        <caption className="text-left font-body-md-bold text-body-md-bold text-on-surface pb-space-xs">{`관계 ${view.edges.length}개`}</caption>
        <thead className="bg-panel-head font-label-sm text-label-sm text-on-surface-variant">
          <tr>
            {['관계', '출발', '도착', '상태', '필수', '블로킹'].map((h) => <th key={h} scope="col" className={TH}>{h}</th>)}
          </tr>
        </thead>
        <tbody>
          {view.edges.map((e) => (
            <tr key={e.id} data-edge-row={e.id} className="border-t border-slate-line">
              <th scope="row" className={`${TD} font-normal`}>{EDGE_TEXT[e.kind]}</th>
              <td className={TD}>{name(e.source)}</td>
              <td className={TD}>{name(e.target)}</td>
              <td className={TD}><Badge tone={e.status === 'new' ? 'proc' : e.status === 'changed' ? 'review' : 'neutral'}>{STATUS_TEXT[e.status]}</Badge></td>
              <td className={TD}>{e.required === null ? '-' : e.required ? '예' : '아니오'}</td>
              <td className={TD}>{e.blocking === null ? '-' : e.blocking ? '예' : '아니오'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 표 보기. 노드 표·관계 표·선택 노드의 유효 속성 표 */
export function GraphTable(props: GraphTableProps) {
  const selected = props.view.nodes.find((n) => n.id === props.selectedId) ?? null;
  return (
    <div className="flex flex-col gap-space-lg">
      <NodeTable {...props} />
      <EdgeTable view={props.view} />
      {selected?.effective && <EffectiveTable node={selected} caption={`선택한 클래스 ${selected.label}(${selected.code})의 유효 속성`} />}
    </div>
  );
}

export default GraphTable;
