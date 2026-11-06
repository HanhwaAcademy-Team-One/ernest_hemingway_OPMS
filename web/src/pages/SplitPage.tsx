// S-05 분할 확인(CR-012 v1.4, A-36·A-37). 여러 부품일 수 있는 문서는 형제 검토 건을 만들기 전에 사람이 분할안을 확인한다.
// 판단은 서버 값(allowed, plan_state, reasons, decision)만 본다. 화면은 분할안의 블록을 후보별로 묶어 그리고, 체크를 푼 후보 번호를 exclude로 보낸다.
// 남은 후보가 2개 미만이어도 버튼을 막지 않는다(서버 422 SPLIT_TOO_FEW 문장을 그대로 보인다).
// 블록 텍스트와 후보 표시 이름은 문서 텍스트라 React 텍스트 노드로만 그린다(원칙 16).
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { decideSplit, getSplitProposal } from '../api/client';
import type { BlockView, SplitDecisionIn, SplitOptionView, SplitProposalView } from '../contract.gen';
import { COMMON_BG, CommonBadge } from '../components/CandidateTag';
import ReviewerNameField from '../components/ReviewerNameField';
import { Button, ErrorBanner, Icon, PageHeader, asError, btnClass, formatDate, useToast, type ShownError } from '../components/ui';
import { useReviewerName } from '../lib/reviewerName';
import { position } from './review/SourcePanel';

type View = 'proposal' | 'alternative' | 'single';
type SplitAllowed = SplitProposalView['allowed'][number];

const VIEW_LABEL: Record<View, string> = { proposal: '권장 분할', alternative: '나눠 보기', single: '나누지 않은 문서' };
/** 안을 보고 있을 때 '이대로 나누기'가 부르는 서버 허용 동작 */
const SPLIT_ALLOWED: Record<Exclude<View, 'single'>, SplitAllowed> = { proposal: 'split_proposal', alternative: 'split_alternative' };
const ACTION_LABEL: Record<SplitDecisionIn['action'], string> = { split: '이대로 나누기', no_split: '나누지 않기' };
const USE_LABEL: Record<NonNullable<SplitDecisionIn['use']>, string> = { proposal: '권장 안', alternative: '나눠 보기 안' };

const viewsOf = (v: SplitProposalView): View[] =>
  [v.proposal ? 'proposal' : 'single', v.alternative ? 'alternative' : null].filter((x): x is View => x !== null);

/** 처음 보일 탭. 확인된 문서는 고른 안, 아니면 서버 안 순서의 첫 안 */
const defaultView = (v: SplitProposalView, views: View[]): View =>
  v.decision?.action === 'split' && v.decision.use === 'alternative' && views.includes('alternative') ? 'alternative' : (views[0] as View);

const optionOf = (v: SplitProposalView, view: View): SplitOptionView | null =>
  view === 'proposal' ? v.proposal : view === 'alternative' ? v.alternative : null;

/** 규칙이 권한 것(서버 recommended와 안의 후보 수) */
function recommendation(v: SplitProposalView): string {
  if (v.recommended === 'single' || !v.proposal) return '규칙은 나누지 않기를 권합니다';
  return `규칙은 부품 ${v.proposal.candidates.length}개로 나누기를 권합니다`;
}

function BlockLine({ block, common = false }: { block: BlockView; common?: boolean }) {
  return (
    <div data-block={block.block_id} className={`p-1.5 rounded flex items-baseline gap-space-sm font-label-md text-label-md ${common ? COMMON_BG : 'text-on-surface'}`}>
      <span className="font-tabular-data text-[10px] w-14 shrink-0 truncate text-outline">{position(block)}</span>
      <span className="break-words whitespace-pre-wrap min-w-0 flex-1">{block.text}</span>
      {common && <CommonBadge />}
    </div>
  );
}

function Card({ dim = false, header, children }: { dim?: boolean; header: ReactNode; children: ReactNode }) {
  return (
    <article className={`p-space-md rounded-lg shadow-sm flex flex-col gap-space-xs ${dim ? 'bg-slate-sunk opacity-70' : 'bg-surface-container-lowest'}`}>
      <header className="flex items-center gap-space-sm pb-space-xs border-b border-surface-container font-body-md-bold text-body-md-bold text-on-surface">{header}</header>
      {children}
    </article>
  );
}

export default function SplitPage() {
  const { docId = '' } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const reviewer = useReviewerName();
  const [data, setData] = useState<SplitProposalView | null>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [picked, setPicked] = useState<View | null>(null); // 사용자가 고른 탭(없으면 서버 안 순서의 첫 안)
  const [excluded, setExcluded] = useState<ReadonlySet<number>>(new Set()); // 체크를 푼 후보 번호
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false); // 이중 클릭 방지: 상태 갱신보다 먼저 막는다

  // keepError: 확인이 졌을 때(409) 다시 읽어도 방금 보인 서버 문장을 지우지 않는다
  const load = useCallback(async (keepError = false) => {
    try {
      const v = await getSplitProposal(docId); // A-36
      setData(v);
      setExcluded(new Set());
      if (!keepError) setError(null);
    } catch (e) {
      setError(asError(e));
    }
  }, [docId]);
  useEffect(() => { void load(); }, [load]);

  if (!data) {
    return (
      <div className="flex flex-col gap-space-lg">
        <ErrorBanner error={error} />
        {error ? <Link to="/documents" className={`self-start ${btnClass()}`}>처리 현황</Link> : <p className="text-on-surface-variant">불러오는 중…</p>}
      </div>
    );
  }

  const views = viewsOf(data);
  const decided = data.decision;
  const view: View = picked && views.includes(picked) ? picked : defaultView(data, views);
  const option = optionOf(data, view);
  const splitAllowed = view !== 'single' && data.allowed.includes(SPLIT_ALLOWED[view]);
  const noSplitAllowed = data.allowed.includes('no_split');
  const shownExcluded: ReadonlySet<number> = splitAllowed ? excluded : new Set(decided?.action === 'split' && decided.use === view ? decided.exclude : []);

  const byId = new Map(data.blocks.map((b) => [b.block_id, b]));
  const blocksOf = (ids: string[]) => ids.map((id) => byId.get(id)).filter((b): b is BlockView => !!b);
  const covered = new Set(option ? [...option.common_block_ids, ...option.candidates.flatMap((c) => c.block_ids)] : data.blocks.map((b) => b.block_id));
  const rest = data.blocks.filter((b) => !covered.has(b.block_id));

  const toggle = (no: number) => setExcluded((prev) => {
    const next = new Set(prev);
    if (next.has(no)) next.delete(no);
    else next.add(no);
    return next;
  });
  const pickView = (v: View) => { setPicked(v); setExcluded(new Set()); };

  async function submit(body: Omit<SplitDecisionIn, 'reviewer'>) {
    if (inFlight.current) return;
    const name = reviewer.require();
    if (!name) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      await decideSplit(docId, { ...body, reviewer: name }); // A-37
      toast('분할 확인을 기록했습니다');
      navigate('/documents');
    } catch (e) {
      const err = asError(e);
      setError(err);
      if (err.code === 'SPLIT_NOT_PENDING') await load(true); // 다른 사람이 먼저 확인했다. 다시 읽은 결정 내용을 보인다
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  const split = () => submit({ action: 'split', use: view === 'alternative' ? 'alternative' : 'proposal', exclude: [...excluded].sort((a, b) => a - b) });
  const noSplit = () => submit({ action: 'no_split', use: 'proposal', exclude: [] });

  return (
    <div className="flex flex-col w-full gap-space-lg pb-16">
      <PageHeader tag={data.doc_no} title="분할 확인" sub={`${data.filename} — 여러 부품일 수 있는 문서입니다. 나누는 방식을 확인하면 부품마다 검토 건이 만들어집니다.`}>
        <Link to="/documents" className={btnClass()}><Icon name="arrow_back" size={16} />처리 현황</Link>
      </PageHeader>

      <ErrorBanner error={error} />

      <section aria-label="확인을 받는 이유" className="p-space-md rounded-lg bg-status-review-soft text-on-surface shadow-sm flex flex-col gap-space-xs">
        <span className="font-body-md-bold text-body-md-bold text-status-review flex items-center gap-space-xs"><Icon name="call_split" size={18} />{recommendation(data)}</span>
        <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
          {data.reasons.map((r) => <li key={r.code}>{r.message}</li>)}
        </ul>
      </section>

      {decided && (
        <section aria-label="확인 결과" className="p-space-md rounded-lg bg-status-ok-soft text-status-ok shadow-sm flex flex-wrap items-center gap-space-sm">
          <Icon name="check_circle" size={20} />
          <span className="flex-1 min-w-0 font-body-md-bold text-body-md-bold">
            {ACTION_LABEL[decided.action]}
            {decided.action === 'split' && ` · ${USE_LABEL[decided.use]}`}
            {decided.exclude.length > 0 && ` · 뺀 후보 ${decided.exclude.join(', ')}`}
            {` · ${decided.reviewer} · ${formatDate(decided.decided_at)}`}
          </span>
          <Link to="/documents" className={btnClass()}>문서 현황으로</Link>
        </section>
      )}

      {views.length > 1 && (
        <div role="tablist" aria-label="분할안" className="flex items-center gap-space-xs">
          {views.map((v) => (
            <button key={v} type="button" role="tab" aria-selected={v === view} onClick={() => pickView(v)}
              className={`inline-flex items-center h-8 px-space-md rounded font-body-md-bold text-body-md-bold transition-colors ${v === view ? 'bg-primary text-on-primary' : 'bg-surface text-on-surface-variant hover:bg-surface-container'}`}>
              {VIEW_LABEL[v]}
            </button>
          ))}
        </div>
      )}

      <div className="rounded-xl bg-slate-sunk p-space-md flex flex-col gap-space-md shadow-sm border-[1.5px] border-dashed border-slate-line">
        {!option && (
          <Card header={<span>문서 전체 (부품 하나로 처리)</span>}>
            {data.blocks.map((b) => <BlockLine key={b.block_id} block={b} />)}
          </Card>
        )}
        {option && option.common_block_ids.length > 0 && (
          <Card header={<><span>공통 블록</span><span className="font-label-sm text-label-sm text-on-surface-variant font-normal">모든 후보에 함께 들어갑니다</span></>}>
            {blocksOf(option.common_block_ids).map((b) => <BlockLine key={b.block_id} block={b} common />)}
          </Card>
        )}
        {option?.candidates.map((c) => {
          const off = shownExcluded.has(c.candidate_no);
          return (
            <Card key={c.candidate_no} dim={off} header={
              <>
                {splitAllowed && (
                  <input type="checkbox" checked={!off} disabled={busy} onChange={() => toggle(c.candidate_no)}
                    aria-label={`후보 ${c.candidate_no} 포함`} className="w-4 h-4 accent-primary" />
                )}
                <span className="font-tabular-data text-primary">후보 {c.candidate_no}</span>
                <span className="min-w-0 break-words">{c.label ?? '-'}</span>
                {off && <span className="font-label-sm text-label-sm text-on-surface-variant font-normal">후보에서 뺌 · 블록은 공통 블록이 됩니다</span>}
              </>
            }>
              {blocksOf(c.block_ids).map((b) => <BlockLine key={b.block_id} block={b} />)}
            </Card>
          );
        })}
        {rest.length > 0 && (
          <Card header={<span>그 밖의 블록</span>}>
            {rest.map((b) => <BlockLine key={b.block_id} block={b} />)}
          </Card>
        )}
      </div>

      {(splitAllowed || noSplitAllowed) && (
        <div className="flex flex-wrap items-center justify-end gap-space-md p-space-md rounded-lg bg-surface-container-lowest shadow-sm">
          <span className="font-label-sm text-label-sm text-on-surface-variant mr-auto">
            체크를 푼 후보는 후보에서 빼고, 그 블록은 모든 후보의 공통 블록이 됩니다. 나눈 뒤에는 바꿀 수 없습니다.
          </span>
          <ReviewerNameField reviewer={reviewer} layout="inline" disabled={busy} />
          {noSplitAllowed && <Button icon="block" disabled={busy} onClick={() => void noSplit()}>{ACTION_LABEL.no_split}</Button>}
          {splitAllowed && <Button variant="primary" icon="call_split" disabled={busy} onClick={() => void split()}>{ACTION_LABEL.split}</Button>}
        </div>
      )}
    </div>
  );
}
