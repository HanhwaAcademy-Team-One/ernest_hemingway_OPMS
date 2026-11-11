// 공용 검토자 이름 칸(CR-010 J9). 검토 화면 머리와 제안 판단 패널이 같은 컴포넌트를 쓴다.
// 상태와 저장은 useReviewerName()(lib/reviewerName.ts)이 맡고, 이 칸은 그리기와 '비었음' 안내만 한다.
import { useId } from 'react';
import { REVIEWER_MAX_LEN, REVIEWER_REQUIRED, type ReviewerName } from '../lib/reviewerName';
import { Icon } from './ui';

interface Props {
  reviewer: ReviewerName;
  /** 칸을 가로로 좁게(검토 화면 머리) 또는 세로로(판단 패널) */
  layout?: 'inline' | 'stacked';
  disabled?: boolean;
}

export default function ReviewerNameField({ reviewer, layout = 'stacked', disabled = false }: Props) {
  const id = useId();
  const hintId = `${id}-hint`;
  const showMissing = reviewer.missing && reviewer.empty;
  // 머리(inline)에서는 자리를 아끼려고 평소 안내를 숨기고 '비었음'만 보인다
  const showHint = showMissing || layout === 'stacked';
  if (reviewer.locked) {
    // KAN-124. 로그인 이름이라 고치지 않는다. 서버가 요청의 reviewer를 이 이름으로 기록한다
    return (
      <div className={`flex ${layout === 'inline' ? 'flex-row items-center' : 'flex-col'} gap-space-xs min-w-0`}>
        <span className="font-label-sm text-label-sm text-on-surface font-medium whitespace-nowrap flex items-center gap-1">
          <Icon name="verified_user" size={14} className="text-on-surface-variant" />검토자
        </span>
        <span className="font-body-sm text-body-sm text-on-surface truncate" title="로그인한 계정 이름으로 기록됩니다">{reviewer.value}</span>
      </div>
    );
  }
  return (
    <div className={`flex ${layout === 'inline' ? 'flex-row items-center' : 'flex-col'} gap-space-xs min-w-0`}>
      <label htmlFor={id} className="font-label-sm text-label-sm text-on-surface font-medium whitespace-nowrap flex items-center gap-1">
        <Icon name="person" size={14} className="text-on-surface-variant" />검토자 이름<span className="text-status-err" aria-hidden="true">*</span>
      </label>
      <div className="flex flex-col gap-0.5 min-w-0">
        <input id={id} ref={reviewer.inputRef} type="text" value={reviewer.value} maxLength={REVIEWER_MAX_LEN} required disabled={disabled}
          autoComplete="name" placeholder="이름 입력" aria-invalid={showMissing || undefined} aria-describedby={showHint ? hintId : undefined}
          onChange={(e) => reviewer.setValue(e.target.value)}
          className={`h-8 px-2 rounded-xl bg-surface-container-lowest font-body-sm text-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-40 ${layout === 'inline' ? 'w-40' : 'w-full'} ${showMissing ? 'border-[1.5px] border-status-err bg-status-err-soft' : 'border border-slate-line'}`} />
        {showHint && (
          <span id={hintId} role={showMissing ? 'alert' : undefined}
            className={`font-label-sm text-label-sm ${showMissing ? 'text-status-err' : 'text-outline'}`}>
            {showMissing ? REVIEWER_REQUIRED : '브라우저에 기억합니다 · 본인 확인 안 됨'}
          </span>
        )}
      </div>
    </div>
  );
}
