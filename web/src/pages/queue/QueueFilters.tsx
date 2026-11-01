// 검토 대기 필터(CR-004 5.1절): 클래스(A-15 트리를 펼친 선택 상자) · 협력사(A-14) · 정렬.
// 상위 클래스를 고르면 하위를 포함하는 것은 서버(A-21)가 한다. 화면은 고른 코드만 보낸다.
import type { ClassNode, SupplierView } from '../../contract.gen';
import { Icon } from '../../components/ui';
import { ORDER_LABELS, type QueueOrder } from './query';

export interface ClassOption {
  code: string;
  label: string;
  depth: number;
}

/** 트리를 깊이 우선으로 펼친다(선택 상자 순서) */
export function flattenClasses(nodes: ClassNode[], depth = 0): ClassOption[] {
  return nodes.flatMap((n) => [{ code: n.code, label: n.label, depth }, ...flattenClasses(n.children, depth + 1)]);
}

/** 선택 상자 문구. 들여쓰기는 보이는 문자로 한다(option은 앞 공백을 접는다) */
const optionText = (o: ClassOption) => `${'· '.repeat(o.depth)}${o.label} (${o.code})`;

const SELECT = 'h-8 px-2 rounded border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary';

interface Props {
  classes: ClassOption[];
  suppliers: SupplierView[];
  classCode: string | null;
  supplier: string | null;
  order: QueueOrder;
  onClass: (code: string | null) => void;
  onSupplier: (code: string | null) => void;
  onOrder: (order: QueueOrder) => void;
}

export function QueueFilters({ classes, suppliers, classCode, supplier, order, onClass, onSupplier, onOrder }: Props) {
  // 주소에 있는 값이 목록에 없어도(목록 실패, 오래된 주소) 선택 상자가 지금 값을 보이게 한다
  const classMissing = classCode !== null && !classes.some((c) => c.code === classCode);
  const supplierMissing = supplier !== null && !suppliers.some((s) => s.code === supplier);
  return (
    <div className="flex flex-col gap-space-xs">
      <div className="flex items-center gap-space-md flex-wrap">
        <label className="flex items-center gap-space-xs font-label-md text-label-md text-on-surface-variant">
          클래스
          <select aria-label="클래스" className={SELECT} value={classCode ?? ''} onChange={(e) => onClass(e.target.value || null)}>
            <option value="">전체 클래스</option>
            {classMissing && <option value={classCode}>{classCode}</option>}
            {classes.map((c) => <option key={c.code} value={c.code}>{optionText(c)}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-space-xs font-label-md text-label-md text-on-surface-variant">
          협력사
          <select aria-label="협력사" className={SELECT} value={supplier ?? ''} onChange={(e) => onSupplier(e.target.value || null)}>
            <option value="">전체</option>
            {supplierMissing && <option value={supplier}>{supplier}</option>}
            {suppliers.map((s) => <option key={s.code} value={s.code}>{s.name} ({s.code})</option>)}
          </select>
        </label>
        <label className="flex items-center gap-space-xs font-label-md text-label-md text-on-surface-variant">
          정렬
          <select aria-label="정렬" className={SELECT} value={order} onChange={(e) => onOrder(e.target.value as QueueOrder)}>
            {(Object.keys(ORDER_LABELS) as QueueOrder[]).map((o) => <option key={o} value={o}>{ORDER_LABELS[o]}</option>)}
          </select>
        </label>
      </div>
      {classCode !== null && (
        <p className="flex items-center gap-space-xs font-body-sm text-body-sm text-on-surface-variant">
          <Icon name="info" size={16} className="text-status-proc" />
          클래스가 정해지지 않은 검토 건(분류 없음)은 클래스 필터에서 빠집니다
        </p>
      )}
    </div>
  );
}
