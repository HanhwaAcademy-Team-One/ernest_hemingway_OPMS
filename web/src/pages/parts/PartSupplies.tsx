// 부품 상세의 협력사별 단가(KAN-supplier-price 8절). 서버가 통화별로 나눈 그룹을 그대로 그린다.
// 화면은 합산·환산·비교를 하지 않는다: 통화가 다르면 표를 따로 보이고, 단가는 서버가 준 문자열 그대로다.
// 협력사 이름은 마스터 값이라 텍스트 노드로만 그린다.
import type { PartView } from '../../contract.gen';
import { Icon } from '../../components/ui';

const SOURCE_LABEL: Record<PartView['supplies'][number]['rows'][number]['source'], string> = { input: '입력', document: '문서' };

export default function PartSupplies({ groups, total }: { groups: PartView['supplies']; total: number }) {
  const shown = groups.reduce((n, g) => n + g.rows.length, 0);
  return (
    <section aria-label="협력사 단가" className="flex flex-col gap-space-xs">
      <div className="flex items-center gap-space-xs">
        <span className="font-body-md-bold text-body-md-bold text-on-surface">협력사 단가</span>
        <span className="px-space-xs py-0.5 rounded-lg bg-surface-container text-on-surface-variant font-label-sm text-label-sm">{total}건</span>
      </div>
      {groups.length === 0 && <span className="font-body-sm text-body-sm text-on-surface-variant">저장된 협력사 단가가 없습니다.</span>}
      {groups.map((g) => (
        <div key={g.currency} role="group" aria-label={`${g.currency_label} 단가`} className="rounded-xl bg-surface-container-low overflow-hidden">
          <div className="flex items-center gap-space-xs px-space-sm py-1 bg-slate-sunk font-label-sm text-label-sm text-on-surface-variant font-semibold">
            <Icon name="payments" size={14} />{g.currency_label}<span className="font-tabular-data text-outline">{g.currency}</span>
          </div>
          <ul className="divide-y divide-surface-container">
            {g.rows.map((r) => (
              <li key={r.supplier} className="flex items-center gap-space-sm px-space-sm py-1.5">
                <span className="flex flex-col min-w-0 flex-1">
                  <bdi className="font-body-md-bold text-body-md-bold text-on-surface truncate">{r.supplier_name}</bdi>
                  <span className="font-label-sm text-label-sm text-outline">{r.supplier}</span>
                </span>
                <span className="font-tabular-data text-body-md-bold text-on-surface">{r.unit_price}</span>
                <span className="font-label-md text-label-md text-on-surface-variant">{g.currency}</span>
                <span className="px-1.5 rounded-lg bg-surface-container font-label-sm text-label-sm text-on-surface-variant">{SOURCE_LABEL[r.source]}</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {total > shown && <span className="font-label-sm text-label-sm text-on-surface-variant">{total}건 중 {shown}건만 보입니다.</span>}
    </section>
  );
}
