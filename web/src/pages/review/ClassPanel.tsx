import { useEffect, useState } from 'react';
import { listClasses } from '../../api/client';
import type { ClassInfo, ClassNode } from '../../contract.gen';
import { leafClasses } from '../../components/Layout';
import { Button, Icon } from '../../components/ui';

interface Props {
  info: ClassInfo;
  /** 추출 전(저신뢰 매핑)이면 속성 표 대신 이 패널을 크게 보인다 */
  prominent: boolean;
  disabled: boolean;
  onSetClass: (code: string) => void;
}

/** 클래스 지정(set_class). 저신뢰 매핑의 '이 클래스로 진행'(현재 클래스로 set_class) 포함 */
export default function ClassPanel({ info, prominent, disabled, onSetClass }: Props) {
  const [leaves, setLeaves] = useState<ClassNode[]>([]);
  const [picked, setPicked] = useState('');
  useEffect(() => {
    listClasses().then((tree) => setLeaves(leafClasses(tree)), () => setLeaves([])); // A-15
  }, []);
  const others = leaves.filter((c) => c.code !== info.code);

  return (
    <section aria-label="클래스 지정" className={`rounded-xl p-space-md shadow-sm flex flex-col gap-space-md ${prominent ? 'bg-status-review-soft/40' : 'bg-surface-container-lowest'}`}>
      <div className="flex items-start gap-space-sm">
        <span className="w-7 h-7 rounded-full bg-status-review/15 flex items-center justify-center text-status-review shrink-0"><Icon name="category" /></span>
        <div className="flex flex-col gap-0.5 min-w-0">
          <span className="font-body-md-bold text-body-md-bold text-on-surface">
            {info.code ? `분류: ${info.label ?? info.code}` : '분류 없음'} <span className="font-tabular-data text-label-md text-on-surface-variant">(매핑 점수 {info.confidence.toFixed(2)})</span>
          </span>
          {info.reason && <span className="font-body-sm text-body-sm text-on-surface-variant">{info.reason}</span>}
          <span className="font-label-sm text-label-sm text-outline">
            직접 표기 {info.signals.direct_term ? '있음' : '없음'} · 구분 근거 {info.signals.distinguishing_ok ? '확인' : '없음'}
            {info.signals.sibling_evidence.length ? ` · 형제 클래스 근거 ${info.signals.sibling_evidence.join(', ')}` : ''}
          </span>
          {prominent && <span className="font-body-sm text-body-sm text-status-review">아직 속성을 추출하지 않았습니다. 클래스를 정하면 추출부터 다시 진행합니다.</span>}
        </div>
      </div>
      <div className="flex flex-col sm:flex-row gap-space-sm sm:items-center">
        {info.code && (
          <Button variant={prominent ? 'primary' : 'soft'} icon="play_arrow" disabled={disabled} onClick={() => info.code && onSetClass(info.code)}>
            이 클래스로 진행 ({info.label ?? info.code})
          </Button>
        )}
        <div className="flex items-center gap-space-xs flex-1">
          <select aria-label="다른 클래스 선택" value={picked} disabled={disabled} onChange={(e) => setPicked(e.target.value)}
            className="h-8 px-2 rounded border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary flex-1">
            <option value="">다른 리프 클래스 선택…</option>
            {others.map((c) => <option key={c.code} value={c.code}>{c.label} ({c.code})</option>)}
          </select>
          <Button icon="swap_horiz" disabled={disabled || !picked} onClick={() => onSetClass(picked)}>이 클래스로 지정</Button>
        </div>
      </div>
    </section>
  );
}
