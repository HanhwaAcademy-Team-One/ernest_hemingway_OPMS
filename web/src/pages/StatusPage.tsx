// 처리 현황(KAN-114). 예전 문서 업로드·처리 현황·검토 대기 화면을 한 화면에 둔다.
// 보기는 주소 view(없으면 문서, queue면 검토 대기)로 고르고, 업로드 창은 주소 upload=1로 연다.
// 각 보기의 거르기·쪽 나눔은 보기 안에서 주소 매개변수로 한다(서버가 거른다)
import { useCallback, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Icon, PageHeader, btnClass } from '../components/ui';
import DocsView from './status/DocsView';
import QueueView from './status/QueueView';
import UploadModal from './status/UploadModal';

type View = 'docs' | 'queue';
const VIEWS: [View, string][] = [['docs', '문서'], ['queue', '검토 대기']];

export default function StatusPage() {
  const [params, setParams] = useSearchParams();
  const view: View = params.get('view') === 'queue' ? 'queue' : 'docs';
  // 보기를 바꾸면 그 보기의 거르기는 처음부터 본다(두 보기의 매개변수가 서로 다르다)
  const pickView = (v: View) => setParams(v === 'queue' ? { view: 'queue' } : {});
  // 머리의 새로고침과 업로드 완료는 지금 보기에 다시 읽으라고 알린다
  const [refreshKey, setRefreshKey] = useState(0);
  const refresh = useCallback(() => setRefreshKey((k) => k + 1), []);

  // 업로드 창. 예전 /upload 주소와 다른 화면의 '새 문서 등록'이 ?upload=1로 온다
  const uploadOpen = params.get('upload') === '1';
  const setUpload = useCallback((open: boolean) => setParams((p) => {
    const next = new URLSearchParams(p);
    if (open) next.set('upload', '1');
    else next.delete('upload');
    return next;
  }), [setParams]);
  const closeUpload = useCallback(() => setUpload(false), [setUpload]);
  // 모두 올렸으면 창을 닫고 지금 보기를 다시 읽는다(새 문서는 시작 대기로 보이고, 자동 갱신이 이어서 따라간다)
  const uploaded = useCallback(() => {
    closeUpload();
    refresh();
  }, [closeUpload, refresh]);

  return (
    <div className="flex flex-col w-full gap-space-lg pb-space-xl">
      <PageHeader title="처리 현황" sub="문서를 올리고, 처리 상태와 검토할 문서를 한 곳에서 봅니다.">
        <button type="button" onClick={refresh} className={btnClass('soft')}>
          <Icon name="sync" size={16} className="text-primary" /><span>새로고침</span>
        </button>
        <button type="button" onClick={() => setUpload(true)} className={btnClass('primary')}>
          <Icon name="add" size={16} /><span>문서 업로드</span>
        </button>
      </PageHeader>
      <div role="tablist" aria-label="보기" className="self-start inline-flex rounded bg-surface-container p-0.5">
        {VIEWS.map(([v, label]) => (
          <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => pickView(v)}
            className={`h-8 px-space-md rounded-sm font-body-md text-body-md transition-colors ${view === v ? 'bg-surface-container-lowest text-on-surface font-semibold shadow-sm' : 'text-on-surface-variant hover:text-on-surface'}`}>
            {label}
          </button>
        ))}
      </div>
      {view === 'queue' ? <QueueView refreshKey={refreshKey} /> : <DocsView refreshKey={refreshKey} />}
      {uploadOpen && <UploadModal onClose={closeUpload} onUploaded={uploaded} />}
    </div>
  );
}
