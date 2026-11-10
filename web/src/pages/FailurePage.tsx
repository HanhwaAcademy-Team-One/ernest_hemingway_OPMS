// 실패한 검토 건 화면(KAN-114 추가 기능 2). 처리 현황에서 실패한 줄의 파일명을 누르면 온다.
// 실패 단계·오류 문장은 서버 값(DocumentView.current_stage·failed_reason)을 그대로 보이고, 원문은 A-25, 원본은 A-24,
// 결정 이력은 A-20(기록이 있을 때만)으로 보인다. 다시 처리(A-02)를 해도 되는지는 서버(409·429)가 정한다.
// 오류 문장과 원문은 신뢰할 수 없는 입력이라 텍스트 노드로만 그린다
import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { downloadDocumentSource, getDocumentStatus, processDocument } from '../api/client';
import type { DocumentView } from '../contract.gen';
import {
  Button, DownloadButton, ErrorBanner, Icon, PageHeader, STAGE_LABELS, STAGE_ORDER, StatusChip, asError, btnClass, formatDate, useToast, type ShownError
} from '../components/ui';
import HistoryPanel from './review/HistoryPanel';
import SourceText from './review/SourceText';

const NO_BLOCKS: Set<string> = new Set();

/** 이 화면이 보일 검토 건 하나 */
interface Shown {
  doc: DocumentView; // 문서 정보(파일명·원본). 여러 후보 문서면 A-03의 첫 후보 뷰일 수 있다
  reviewNo: string;
  status: DocumentView['status'];
  stage: DocumentView['current_stage'];
  known: boolean; // 이 검토 건의 상태·단계를 안다
  reason: string | null;
  reasonKnown: boolean; // 오류 문장을 안다(여러 후보 문서의 둘째 이후 후보는 A-03에 문장이 없다)
}

/** 처리 현황에서 넘겨받은 줄이 주소와 맞으면 그 값을 쓴다 */
function passedDoc(state: unknown, docId: string, reviewId: string | null): DocumentView | null {
  const doc = (state as { doc?: DocumentView } | null)?.doc;
  return doc && doc.doc_id === docId && (!reviewId || doc.review_id === reviewId) ? doc : null;
}

const fromRow = (d: DocumentView): Shown =>
  ({ doc: d, reviewNo: d.review_no, status: d.status, stage: d.current_stage, known: true, reason: d.failed_reason, reasonKnown: true });

/** A-03 응답(첫 후보 뷰 + 같은 문서의 후보 요약)에서 주소의 검토 건을 고른다 */
function shownOf(view: DocumentView, reviewId: string | null): Shown {
  if (!reviewId || view.review_id === reviewId) {
    return fromRow(view);
  }
  const c = view.candidates.find((x) => x.review_id === reviewId);
  if (!c) return { doc: view, reviewNo: '-', status: view.status, stage: null, known: false, reason: null, reasonKnown: false };
  return { doc: view, reviewNo: c.review_no, status: c.status, stage: c.current_stage, known: true, reason: null, reasonKnown: false };
}

/** 주소의 문서·검토 건이 바뀌면 화면을 새로 만든다. 넘겨받은 줄은 처음 값으로만 쓰므로, 화면을 다시 쓰면 이전 문서가 남는다(PR 리뷰) */
export default function FailurePage() {
  const { docId = '' } = useParams();
  const [params] = useSearchParams();
  const reviewId = params.get('review');
  return <FailureScreen key={`${docId}?${reviewId ?? ''}`} docId={docId} reviewId={reviewId} />;
}

function FailureScreen({ docId, reviewId }: { docId: string; reviewId: string | null }) {
  const location = useLocation();
  const navigate = useNavigate();
  const toast = useToast();
  const passed = passedDoc(location.state, docId, reviewId);
  const [shown, setShown] = useState<Shown | null>(passed ? fromRow(passed) : null);
  const [error, setError] = useState<ShownError | null>(null);
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const hasPassed = passed !== null;

  // 처리 현황에서 넘겨받은 줄이 없으면(주소를 직접 열었으면) A-03으로 읽는다
  useEffect(() => {
    if (hasPassed) return;
    let alive = true;
    getDocumentStatus(docId).then( // A-03
      (v) => { if (alive) setShown(shownOf(v, reviewId)); },
      (e: unknown) => { if (alive) setError(asError(e)); }
    );
    return () => { alive = false; };
  }, [docId, reviewId, hasPassed]);

  async function retry() {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      await processDocument(docId); // A-02: 실패한 노드부터 다시 실행. 문서 단위라 같은 문서의 실패한 후보도 함께 다시 돈다
      toast('다시 처리를 시작했습니다');
      navigate('/documents');
    } catch (e) {
      setError(asError(e));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  if (!shown) {
    return (
      <div className="flex flex-col gap-space-lg">
        <ErrorBanner error={error} />
        {error ? <Link to="/documents" className={`self-start ${btnClass()}`}>처리 현황</Link> : <p className="text-on-surface-variant">불러오는 중…</p>}
      </div>
    );
  }

  const { doc } = shown;
  const stage = shown.stage ?? 'upload';
  const failed = shown.status === 'failed';
  return (
    <div className="flex flex-col w-full gap-space-lg pb-16">
      <PageHeader tag={`${doc.doc_no} · ${shown.reviewNo}`} title="처리 실패" sub={doc.filename}>
        <Link to="/documents" className={btnClass()}><Icon name="arrow_back" size={16} />처리 현황</Link>
        {doc.source_kind !== null && <DownloadButton label="원본 내려받기" fetcher={() => downloadDocumentSource(doc.doc_id)} />}
        {failed && <Button variant="primary" icon="replay" disabled={busy} onClick={() => void retry()}>다시 처리</Button>}
      </PageHeader>

      <ErrorBanner error={error} />

      <section aria-label="실패 내용" className="rounded-panel bg-surface-container-lowest p-space-md border border-glass-edge shadow-glass flex flex-col gap-space-sm">
        <div className="flex flex-wrap items-center gap-space-sm">
          <Icon name="error" className="text-status-err" />
          <h2 className="font-headline-sm text-headline-sm text-on-surface">실패 내용</h2>
          <StatusChip status={shown.status} />
        </div>
        {!failed && (
          <p role="status" className="font-body-md text-body-md text-on-surface-variant">
            이 검토 건은 지금 실패 상태가 아닙니다. 다시 처리했거나 다른 화면에서 이어 처리했을 수 있습니다.
          </p>
        )}
        <dl className="grid grid-cols-[max-content_1fr] gap-x-space-lg gap-y-space-xs font-body-md text-body-md">
          <dt className="text-on-surface-variant">실패 단계</dt>
          <dd className="text-on-surface">{shown.known ? `${STAGE_ORDER.indexOf(stage) + 1}/${STAGE_ORDER.length} ${STAGE_LABELS[stage]}` : '-'}</dd>
          <dt className="text-on-surface-variant">오류</dt>
          <dd className="text-status-err whitespace-pre-wrap break-words">
            {shown.reasonKnown ? shown.reason ?? '원인 미상' : '이 검토 건의 오류 내용은 처리 현황에서 파일명을 눌러 확인하세요'}
          </dd>
          <dt className="text-on-surface-variant">업로드</dt>
          <dd className="font-tabular-data text-on-surface">{formatDate(doc.uploaded_at)}</dd>
          <dt className="text-on-surface-variant">마지막 갱신</dt>
          <dd className="font-tabular-data text-on-surface">{formatDate(doc.updated_at)}</dd>
        </dl>
      </section>

      {reviewId && <HistoryPanel reviewId={reviewId} defaultOpen hideWhenEmpty />}

      <section aria-label="원문" className="flex flex-col gap-space-sm">
        <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface px-space-sm">
          <Icon name="document_scanner" className="text-primary" />원문
        </div>
        <div className="rounded-xl bg-slate-sunk p-space-md shadow-sm max-h-[640px] overflow-y-auto border-[1.5px] border-dashed border-slate-line">
          {doc.source_kind === 'text' ? (
            <SourceText docId={doc.doc_id} hover={null} errorBlocks={NO_BLOCKS} />
          ) : (
            <p className="font-body-md text-body-md text-on-surface-variant p-space-sm">
              {doc.source_kind === null
                ? '원본이 보관되지 않은 문서라 원문을 볼 수 없습니다.'
                : doc.source_kind === 'pdf'
                  ? 'PDF 원본은 이 화면에서 원문 보기를 지원하지 않습니다. 원본을 내려받아 확인하세요.'
                  : '스프레드시트(xlsx) 원본은 원문 보기를 지원하지 않습니다. 원본을 내려받아 확인하세요.'}
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
