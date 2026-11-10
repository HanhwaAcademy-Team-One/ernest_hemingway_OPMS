// 처리 현황(KAN-114). 예전 문서 업로드·처리 현황·검토 대기 화면을 한 화면에 둔다.
// 보기는 주소 view(없으면 문서, queue면 검토 대기)로 고른다. 업로드는 머리의 '문서 업로드' 단추나 화면에 끌어다 놓기로
// 보기 위의 업로드 대기열에 쌓고 거기서 올린다. 대기열은 앱 셸(Layout)에 있어 다른 화면에 갔다 와도 남는다.
// 각 보기의 거르기·쪽 나눔은 보기 안에서 주소 매개변수로 한다(서버가 거른다)
import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Icon, PageHeader, btnClass } from '../components/ui';
import DocsView from './status/DocsView';
import QueueView from './status/QueueView';
import { UploadButton, UploadQueuePanel, UploadQueueProvider, useSharedUploadQueue } from './status/UploadQueue';

type View = 'docs' | 'queue';
const VIEWS: [View, string][] = [['docs', '문서'], ['queue', '검토 대기']];

/** 앱 셸 밖에서 그릴 때(테스트·단독)는 이 화면 안에 대기열을 둔다 */
export default function StatusPage() {
  return useSharedUploadQueue() ? <StatusScreen /> : <UploadQueueProvider><StatusScreen /></UploadQueueProvider>;
}

function StatusScreen() {
  const [params, setParams] = useSearchParams();
  const view: View = params.get('view') === 'queue' ? 'queue' : 'docs';
  // 보기를 바꾸면 그 보기의 거르기는 처음부터 본다(두 보기의 매개변수가 서로 다르다)
  const pickView = (v: View) => setParams(v === 'queue' ? { view: 'queue' } : {});
  // 머리의 새로고침과 업로드 완료는 지금 보기에 다시 읽으라고 알린다
  const [refreshKey, setRefreshKey] = useState(0);
  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);

  // 올리기가 끝나 하나라도 올라갔으면 지금 보기를 다시 읽는다(새 문서는 시작 대기로 보이고, 자동 갱신이 이어서 따라간다).
  // 처음 그릴 때의 값은 이미 반영된 것이라 건너뛴다(다른 화면에 있는 동안 끝난 올리기는 돌아올 때 새로 읽는 목록에 들어 있다)
  const { queue, uploadedVersion } = useSharedUploadQueue() as NonNullable<ReturnType<typeof useSharedUploadQueue>>;
  const seenUpload = useRef(uploadedVersion);
  useEffect(() => {
    if (uploadedVersion === seenUpload.current) return;
    seenUpload.current = uploadedVersion;
    refresh();
  }, [uploadedVersion, refresh]);

  return (
    <div className="page-fill relative flex flex-col w-full gap-space-lg pb-space-xl md:pb-0" {...queue.dropProps}>
      {queue.dragOver && (
        <div aria-hidden="true" className="pointer-events-none absolute inset-0 z-30 rounded-xl border-2 border-dashed border-primary bg-status-proc-soft/60 flex items-center justify-center">
          <span className="flex items-center gap-space-sm px-space-md py-space-sm rounded-xl bg-surface-container-lowest shadow-sm font-body-md-bold text-body-md-bold text-primary">
            <Icon name="cloud_upload" />놓으면 업로드 대기열에 더합니다
          </span>
        </div>
      )}
      <PageHeader title="처리 현황">
        <button type="button" onClick={refresh} className={btnClass('soft')}>
          <Icon name="sync" size={16} className="text-primary" /><span>새로고침</span>
        </button>
        <UploadButton queue={queue} />
      </PageHeader>
      <UploadQueuePanel queue={queue} />
      <div role="tablist" aria-label="보기" className="self-start inline-flex gap-0.5 rounded-seg bg-white/55 border border-glass-edge p-[3px]">
        {VIEWS.map(([v, label]) => (
          <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => pickView(v)}
            className={`h-8 px-space-md rounded-seg-item font-body-md text-body-md transition-colors ${view === v ? 'bg-surface-container-lowest text-on-surface font-semibold shadow-seg' : 'text-on-surface-variant hover:text-on-surface'}`}>
            {label}
          </button>
        ))}
      </div>
      {view === 'queue' ? <QueueView refreshKey={refreshKey} /> : <DocsView refreshKey={refreshKey} />}
    </div>
  );
}
