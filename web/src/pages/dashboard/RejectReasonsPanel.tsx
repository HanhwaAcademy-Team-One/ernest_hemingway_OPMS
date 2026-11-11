// 반려 사유 비율(KAN-128 2차, A-40). 사유 순서·건수·기간 길이는 서버 값을 그대로 그린다. 사유 이름은 반려 창의 문구와 같다.
import { useEffect, useState } from 'react';
import { getRejectReasons, type RejectPeriod } from '../../api/client';
import { ErrorBanner, Icon, asError, type ShownError } from '../../components/ui';
import type { RejectReasonStatsView } from '../../contract.gen';
import { rejectReasonLabel } from '../review/types';
import { PANEL, PANEL_HEAD, PANEL_NOTE, PANEL_TITLE, Segment } from './panelStyle';

export default function RejectReasonsPanel({ refreshKey }: { refreshKey: number }) {
  const [period, setPeriod] = useState<RejectPeriod>('all');
  const [data, setData] = useState<RejectReasonStatsView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    getRejectReasons(period) // A-40
      .then((v) => { if (live) setData(v); })
      .catch((e: unknown) => { if (live) setError(asError(e)); });
    return () => { live = false; };
  }, [period, refreshKey]);

  const max = Math.max(1, ...(data?.items.map((i) => i.count) ?? []));
  return (
    <section aria-labelledby="dash-reject" className={PANEL}>
      <header className={PANEL_HEAD}>
        <h2 id="dash-reject" className={PANEL_TITLE}><Icon name="block" className="text-primary-container" />반려 사유 비율</h2>
        {data && <Segment label="기간" value={period} onChange={setPeriod} options={[['all', '전체'], ['recent', `최근 ${data.recent_days}일`]]} />}
      </header>
      <div className="p-space-md flex flex-col gap-space-md">
        <ErrorBanner error={error} />
        {data && (<>
          <span className={PANEL_NOTE}>반려 <b className="text-on-surface">{data.total}</b>건</span>
          <ul className="m-0 p-0 list-none flex flex-col gap-space-md">
            {data.items.map(({ reason, count }) => (
              // 줄 높이는 이름 아래에 사유 코드가 있던 때(16px + 14px)와 같게 둬 막대 간격을 유지한다
              <li key={reason} className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)_4.75rem] items-center gap-space-sm min-h-[30px]">
                <span className="font-body-sm text-body-sm text-on-surface truncate" title={rejectReasonLabel(reason)}>{rejectReasonLabel(reason)}</span>
                <span className="block h-3 rounded-full bg-panel-head overflow-hidden">
                  <span className="block h-full rounded-full bg-status-err" style={{ width: `${(count / max) * 100}%` }} />
                </span>
                <span className="text-right font-label-md text-label-md text-on-surface whitespace-nowrap">
                  {count}건 <span className="text-outline">{data.total ? Math.round((count / data.total) * 100) : 0}%</span>
                </span>
              </li>
            ))}
          </ul>
          {data.unknown > 0 && <span className={PANEL_NOTE}>사유를 읽을 수 없는 옛 기록 {data.unknown}건은 막대에서 뺐습니다.</span>}
        </>)}
      </div>
    </section>
  );
}
