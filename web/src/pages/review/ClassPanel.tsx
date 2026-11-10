import { useEffect, useState } from 'react';
import { listClasses } from '../../api/client';
import type { ClassAssignment, ClassInfo, ClassNode, ClassSuggestion } from '../../contract.gen';
import { leafClasses } from '../../lib/classTree';
import { Button, Icon } from '../../components/ui';

interface Props {
  info: ClassInfo;
  /** 추출 전(저신뢰 매핑)이면 속성 표 대신 이 패널을 크게 보인다 */
  prominent: boolean;
  disabled: boolean;
  /** 서버 값: 승인·반영된 온톨로지 제안이 권하는 클래스(CR-003). 있으면 기본 선택과 진행 버튼으로 보인다 */
  suggestion: ClassSuggestion | null;
  /** 서버 값: 사람이 지정한 분류. 있으면 매핑 점수 대신 '사람이 지정'을 보인다 */
  assignment: ClassAssignment | null;
  onSetClass: (code: string) => void;
}

/** 클래스 지정(set_class). 저신뢰 매핑의 '이 클래스로 진행'(현재 클래스로 set_class) 포함 */
export default function ClassPanel({ info, prominent, disabled, suggestion, assignment, onSetClass }: Props) {
  const [leaves, setLeaves] = useState<ClassNode[]>([]);
  const [picked, setPicked] = useState(suggestion?.class_code ?? '');
  useEffect(() => {
    listClasses().then((tree) => setLeaves(leafClasses(tree)), () => setLeaves([])); // A-15
  }, []);
  useEffect(() => { setPicked(suggestion?.class_code ?? ''); }, [suggestion?.class_code]);
  const others = leaves.filter((c) => c.code !== info.code);

  return (
    <section aria-label="클래스 지정" className={`rounded-xl p-space-md shadow-sm flex flex-col gap-space-md ${prominent ? 'bg-status-review-soft/40' : 'bg-surface-container-lowest'}`}>
      <div className="flex items-start gap-space-sm">
        <span className="w-7 h-7 rounded-full bg-status-review/15 flex items-center justify-center text-status-review shrink-0"><Icon name="category" /></span>
        <div className="flex flex-col gap-0.5 min-w-0">
          <span className="font-body-md-bold text-body-md-bold text-on-surface">
            {info.code ? `분류: ${info.label ?? info.code}` : '분류 없음'}{' '}
            {assignment ? (
              <span className="font-label-md text-label-md text-primary">(사람이 지정 · {assignment.reviewer} · 라운드 {assignment.review_round})</span>
            ) : (
              <span className="font-tabular-data text-label-md text-on-surface-variant">(매핑 점수 {info.confidence.toFixed(2)})</span>
            )}
          </span>
          {info.reason && !assignment && <span className="font-body-sm text-body-sm text-on-surface-variant">{info.reason}</span>}
          {!assignment && (
            <span className="font-label-sm text-label-sm text-outline">
              직접 표기 {info.signals.direct_term ? '있음' : '없음'} · 구분 근거 {info.signals.distinguishing_ok ? '확인' : '없음'}
              {info.signals.sibling_evidence.length ? ` · 형제 클래스 근거 ${info.signals.sibling_evidence.join(', ')}` : ''}
            </span>
          )}
          {prominent && <span className="font-body-sm text-body-sm text-status-review">아직 속성을 추출하지 않았습니다. 클래스를 정하면 추출부터 다시 진행합니다.</span>}
        </div>
      </div>
      {suggestion && (
        <div role="group" aria-label="반영된 온톨로지 제안" className="flex flex-col sm:flex-row sm:items-center gap-space-sm p-space-sm rounded-xl bg-status-ok-soft">
          <span className="flex items-center gap-space-xs font-body-sm text-body-sm text-on-surface flex-1">
            <Icon name="verified" size={16} className="text-status-ok" />
            승인된 온톨로지 제안이 규칙 {suggestion.ontology_version}에 반영됐습니다: {suggestion.label} ({suggestion.class_code})
          </span>
          <Button variant="primary" icon="play_arrow" disabled={disabled} onClick={() => onSetClass(suggestion.class_code)}>
            제안된 클래스로 진행 ({suggestion.label})
          </Button>
        </div>
      )}
      <div className="flex flex-col sm:flex-row gap-space-sm sm:items-center">
        {info.code && (
          <Button variant={prominent && !suggestion ? 'primary' : 'soft'} icon="play_arrow" disabled={disabled} onClick={() => info.code && onSetClass(info.code)}>
            이 클래스로 진행 ({info.label ?? info.code})
          </Button>
        )}
        <div className="flex items-center gap-space-xs flex-1">
          <select aria-label="다른 클래스 선택" value={picked} disabled={disabled} onChange={(e) => setPicked(e.target.value)}
            className="h-8 px-2 rounded-xl border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary flex-1">
            <option value="">다른 리프 클래스 선택…</option>
            {others.map((c) => <option key={c.code} value={c.code}>{c.label} ({c.code})</option>)}
          </select>
          <Button icon="swap_horiz" disabled={disabled || !picked} onClick={() => onSetClass(picked)}>이 클래스로 지정</Button>
        </div>
      </div>
    </section>
  );
}
