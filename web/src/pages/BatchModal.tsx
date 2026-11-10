// 묶음 업로드 한 건(CR-006 A-27)을 보이는 창. 문서 수·건너뜀 목록·압축 원본 내려받기(A-28)는 서버 값으로만 그린다.
// 건너뜀 판정은 서버가 했다. 화면은 이유 코드를 표시 이름으로 바꿔 보일 뿐이다.
// 여러 부품이 든 파일은 documents에 검토 건이 여러 줄로 나온다(CR-012). 개수는 파일(doc_id) 기준이고 줄마다 '후보 n/N'을 붙인다.
import { useEffect, useState } from 'react';
import { downloadBatchSource, getUploadBatch } from '../api/client';
import type { BatchSkipView, UploadBatchRef, UploadBatchView } from '../contract.gen';
import CandidateTag from '../components/CandidateTag';
import { Button, DownloadButton, ErrorBanner, Modal, asError, formatDate, type ShownError } from '../components/ui';

/** 건너뜀 이유의 표시 이름(계약 BatchSkipReason 전부) */
export const SKIP_REASON_LABELS: Record<BatchSkipView['reason'], string> = {
  unsafe_path: '안전하지 않은 경로',
  system_file: 'OS·숨김 파일',
  symlink: '심볼릭 링크',
  encrypted: '암호화된 항목',
  unsupported_compression: '지원하지 않는 압축 방식',
  nested_archive: '압축 안의 압축 파일',
  unsupported_type: '지원하지 않는 형식',
  name_too_long: '이름이 너무 김',
  too_large: '크기 초과',
  empty: '빈 파일',
  not_xlsx: '올바른 xlsx가 아님',
  duplicate_path: '같은 경로가 이미 있음'
};
const STATUS_LABEL: Record<UploadBatchView['status'], string> = { registering: '등록 중(또는 도중에 멈춤)', complete: '등록 완료' };

export default function BatchModal({ batch, onClose }: { batch: UploadBatchRef; onClose: () => void }) {
  const [view, setView] = useState<UploadBatchView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);

  useEffect(() => {
    let alive = true;
    getUploadBatch(batch.batch_id).then( // A-27
      (v) => { if (alive) setView(v); },
      (e: unknown) => { if (alive) setError(asError(e)); }
    );
    return () => { alive = false; };
  }, [batch.batch_id]);

  const files = view ? new Set(view.documents.map((d) => d.doc_id)).size : 0;
  return (
    <Modal icon={batch.kind === 'archive' ? 'folder_zip' : 'folder'} title={`묶음 ${batch.filename}`} onClose={onClose}
      footer={<Button onClick={onClose}>닫기</Button>}>
      <ErrorBanner error={error} />
      {!view && !error && <p className="font-body-sm text-body-sm text-on-surface-variant">불러오는 중…</p>}
      {view && (
        <div className="flex flex-col gap-space-sm">
          <dl className="grid grid-cols-[auto_1fr] gap-x-space-md gap-y-1 font-body-sm text-body-sm">
            <dt className="text-outline">종류</dt><dd className="text-on-surface">{view.kind === 'archive' ? '압축 파일' : '폴더'}</dd>
            <dt className="text-outline">협력사</dt><dd className="text-on-surface">{view.supplier ?? '사내 문서'}</dd>
            <dt className="text-outline">상태</dt><dd className="text-on-surface">{STATUS_LABEL[view.status]}</dd>
            <dt className="text-outline">올린 시각</dt><dd className="text-on-surface font-tabular-data">{formatDate(view.uploaded_at)}</dd>
            <dt className="text-outline">문서</dt><dd className="text-on-surface font-semibold">{files}건 <span className="font-normal text-outline">(파일 수 기준)</span></dd>
            {view.documents.length !== files && (
              <><dt className="text-outline">검토 건</dt><dd className="text-on-surface font-semibold">{view.documents.length}건 <span className="font-normal text-outline">(여러 부품이 든 파일은 부품마다 한 건)</span></dd></>
            )}
            <dt className="text-outline">건너뜀</dt><dd className="text-on-surface font-semibold">{view.skipped.length}건</dd>
          </dl>
          {view.archive_stored && (
            <div className="flex items-center justify-between gap-space-sm p-space-sm rounded-xl bg-surface-container-low">
              <span className="font-body-sm text-body-sm text-on-surface">압축 원본 내려받기</span>
              <DownloadButton label="압축 원본 내려받기" fetcher={() => downloadBatchSource(view.batch_id)} />
            </div>
          )}
          {view.documents.length > 0 && (
            <ul aria-label="묶음 문서" className="max-h-48 overflow-y-auto flex flex-col divide-y divide-surface-container rounded-xl bg-slate-sunk">
              {view.documents.map((d) => (
                <li key={d.review_id} className="flex items-center justify-between gap-space-sm px-space-sm py-1">
                  <span className="font-tabular-data text-label-sm text-on-surface break-all min-w-0">{d.relative_path ?? d.filename}</span>
                  <CandidateTag candidate={d.candidate} showLabel={false} />
                </li>
              ))}
            </ul>
          )}
          {view.skipped.length > 0 && (
            <div className="flex flex-col gap-1">
              <span className="font-body-md-bold text-body-md-bold text-on-surface">건너뛴 항목</span>
              <ul aria-label="건너뛴 항목" className="max-h-48 overflow-y-auto flex flex-col divide-y divide-surface-container rounded-xl bg-slate-sunk">
                {view.skipped.map((s, i) => (
                  <li key={`${i}-${s.path}`} className="flex items-baseline justify-between gap-space-sm px-space-sm py-1">
                    <span className="font-tabular-data text-label-sm text-on-surface break-all min-w-0">{s.path}</span>
                    <span className="font-label-sm text-label-sm text-status-review whitespace-nowrap">{SKIP_REASON_LABELS[s.reason]}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
