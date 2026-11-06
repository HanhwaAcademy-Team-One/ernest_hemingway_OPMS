// 검토 대기 필터(CR-004 5.1절): 묶음 · 클래스(A-15 트리를 펼친 선택 상자) · 협력사(A-14) · 정렬.
// 상위 클래스를 고르면 하위를 포함하는 것은 서버(A-21)가 한다. 화면은 고른 코드만 보낸다.
// 묶음의 개수는 서버 counts를 그대로 쓴다. 어느 탭에 어느 묶음이 속하는지는 화면이 모르므로, 묶음을 고르면 부르는 쪽이 탭을 '전체'로 둔다
import type { ClassNode, ReviewQueueCounts, SupplierView } from '../../contract.gen';
import { Icon, selectClass } from '../../components/ui';
import { GROUP_LABELS, GROUP_ORDER, ORDER_LABELS, type QueueGroup, type QueueOrder } from './query';
import { FEATURE_SUPPLIERS } from '../../lib/features';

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

const SELECT = selectClass();

interface Props {
  classes: ClassOption[];
  suppliers: SupplierView[];
  counts: ReviewQueueCounts | null; // 못 읽었으면 개수 없이 묶음 이름만
  group: QueueGroup | null;
  classCode: string | null;
  supplier: string | null;
  order: QueueOrder;
  onGroup: (group: QueueGroup | null) => void;
  onClass: (code: string | null) => void;
  onSupplier: (code: string | null) => void;
  onOrder: (order: QueueOrder) => void;
}

export function QueueFilters({ classes, suppliers, counts, group, classCode, supplier, order, onGroup, onClass, onSupplier, onOrder }: Props) {
  // 주소에 있는 값이 목록에 없어도(목록 실패, 오래된 주소) 선택 상자가 지금 값을 보이게 한다
  const classMissing = classCode !== null && !classes.some((c) => c.code === classCode);
  const supplierMissing = supplier !== null && !suppliers.some((s) => s.code === supplier);
  return (
    <div className="flex flex-col gap-space-xs">
      <div className="flex items-center gap-space-md flex-wrap">
        <label className="flex items-center gap-space-xs font-label-md text-label-md text-on-surface-variant">
          묶음
          <select aria-label="묶음" className={SELECT} value={group ?? ''} onChange={(e) => onGroup((e.target.value || null) as QueueGroup | null)}>
            <option value="">전체</option>
            {GROUP_ORDER.map((g) => <option key={g} value={g}>{GROUP_LABELS[g]}{counts ? ` (${counts[g]})` : ''}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-space-xs font-label-md text-label-md text-on-surface-variant">
          클래스
          <select aria-label="클래스" className={SELECT} value={classCode ?? ''} onChange={(e) => onClass(e.target.value || null)}>
            <option value="">전체 클래스</option>
            {classMissing && <option value={classCode}>{classCode}</option>}
            {classes.map((c) => <option key={c.code} value={c.code}>{optionText(c)}</option>)}
          </select>
        </label>
        {FEATURE_SUPPLIERS && (
          <label className="flex items-center gap-space-xs font-label-md text-label-md text-on-surface-variant">
            협력사
            <select aria-label="협력사" className={SELECT} value={supplier ?? ''} onChange={(e) => onSupplier(e.target.value || null)}>
              <option value="">전체</option>
              {supplierMissing && <option value={supplier}>{supplier}</option>}
              {suppliers.map((s) => <option key={s.code} value={s.code}>{s.name} ({s.code})</option>)}
            </select>
          </label>
        )}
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
