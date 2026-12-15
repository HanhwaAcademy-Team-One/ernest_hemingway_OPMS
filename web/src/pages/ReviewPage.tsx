// S-03 검토. 판단(승인 가능 여부·허용 조치·이슈 등급)은 서버 값(allowed_actions, approve_blockers, pending_edits, issues)만 본다.
// 재개(반영·승인·반려·클래스 지정)는 202 ActionView를 받고 A-16을 기다려 결과로만 판정한다.
// 온톨로지 제안(CR-003)은 재개가 아니다. 버튼은 서버 값 can_request_proposal일 때만 그리고, A-17 뒤 A-18로 제안이 끝나기를 기다린다.
// 클래스 패널의 기본 선택은 서버 값 class_suggestion, '사람이 지정' 표시는 class_assignment만 본다.
// 중복 다시 확인(CR-004 A-19)은 서버 값 resume_actions에 recheck가 있을 때만 그리고, 재확인 띠는 document.recheck가 있을 때만 그린다.
// 결정 이력(A-20)은 화면 진입 때와 재개 결과 뒤에 읽는다. 검토 대기가 아닌 상태에서도 펼친 채로 보인다.
// 여러 부품이 든 문서(CR-012)면 머리에 '후보 n/N', 같은 문서의 후보 표(A-03), 협력사 품번 미사용 안내를 서버 값(document.candidate)으로 그린다.
// 협력사·단가(KAN-supplier-price): 패널(QuotePanel)은 서버 값 quote를 그리기만 한다. 협력사 확인(confirm_doc_supplier)·단가 변경 허용
// (accept_price_change)은 서버가 허용한 값(quote.can_confirm_supplier·can_accept_price_change)일 때만 체크를 그리고 승인에 싣는다.
// 고친 견적 값은 저장 없이 '서버에 반영'(A-12)의 quote_edits로만 보낸다. 값 검증은 서버가 한다.
// 모든 재개·제안 요청(A-05·A-06·A-07·A-12·A-13·A-17·A-19)의 reviewer는 머리의 이름 칸 값이다(CR-010 J9). 비면 요청을 막고 칸에 초점을 준다.
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  ApiError, PROPOSAL_IN_FLIGHT, applyDraft, approveDraft, getDraft, isAbort, recheckDraft, rejectDraft, requestProposal, saveDraftEdits,
  setDraftClass, waitForAction, waitForProposal
} from '../api/client';
import type { ActionView, DraftView, IssueView } from '../contract.gen';
import CandidateTag from '../components/CandidateTag';
import ReviewerNameField from '../components/ReviewerNameField';
import { Button, ErrorBanner, Icon, asError, btnClass, editableValue, useToast, type ShownError } from '../components/ui';
import { useReviewerName } from '../lib/reviewerName';
import { partPath } from '../lib/paths';
import CandidatePanel from './review/CandidatePanel';
import ClassPanel from './review/ClassPanel';
import DuplicatePanel from './review/DuplicatePanel';
import HistoryPanel from './review/HistoryPanel';
import { ApproveModal, RejectModal } from './review/modals';
import PropertyTable from './review/PropertyTable';
import QuotePanel, { quoteBaseline } from './review/QuotePanel';
import ProposalPanel from './review/ProposalPanel';
import SourcePanel from './review/SourcePanel';
import {
  canEdit, defaultChoice, extracted, hasConfirmed, hasConflicts, type Choice, type FieldState, type RejectReason
} from './review/types';

type Busy = null | 'save' | 'apply' | 'approve' | 'reject' | 'class' | 'recheck';
const BUSY_TEXT: Record<Exclude<Busy, null>, string> = {
  save: '저장하는 중…', apply: '서버에 반영하고 다시 검증하는 중…', approve: '승인을 처리하는 중…', reject: '반려하는 중…', class: '클래스를 바꾸고 다시 추출하는 중…',
  recheck: '중복을 다시 확인하는 중…'
};
const RECHECK_PENDING = '저장분을 서버에 반영하면 중복도 다시 확인합니다';
const RECHECK_TYPING = '저장하지 않은 입력이 있습니다. 저장하고 반영하거나 입력을 지운 뒤 다시 확인하세요';
/** 재확인 띠의 품번 목록. 서버가 앞 몇 개만 주므로 넘치는 수는 '외 n건'으로 */
const recheckParts = (h: { part_nos: string[]; total: number }) =>
  `${h.part_nos.join(', ')}${h.total > h.part_nos.length ? ` 외 ${h.total - h.part_nos.length}건` : ''}`;
const issueText = (i: IssueView) => `${i.prop_key ? `${i.prop_key}: ` : ''}${i.message}`;

export default function ReviewPage() {
  const { reviewId = '' } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [draft, setDraft] = useState<DraftView | null>(null);
  const [local, setLocal] = useState<Record<string, string>>({});
  const [choice, setChoice] = useState<Choice>({ kind: 'new' });
  const [acceptConflicts, setAcceptConflicts] = useState(false);
  const [quoteLocal, setQuoteLocal] = useState<Record<string, string>>({}); // 고친 견적 값(quote_key → 입력)
  const [confirmSupplier, setConfirmSupplier] = useState(false);
  const [acceptPriceChange, setAcceptPriceChange] = useState(false);
  const [busy, setBusy] = useState<Busy>(null);
  const [error, setError] = useState<ShownError | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [modal, setModal] = useState<null | 'approve' | 'reject'>(null);
  const [showClass, setShowClass] = useState(false);
  const [proposing, setProposing] = useState(false);
  const inFlight = useRef(false); // 이중 클릭 방지: 상태 갱신보다 먼저 막는다
  const [waitRound, setWaitRound] = useState(0); // '다시 확인'이 올려 A-18 대기를 다시 시작한다
  const [timedOut, setTimedOut] = useState<string | null>(null); // 기다리다 시간이 지난 제안 id
  const [historyKey, setHistoryKey] = useState(0); // 재개 결과 뒤 올려 A-20을 다시 읽는다
  const reviewer = useReviewerName();

  // keepError: 재개가 실패한 뒤 다시 읽을 때는 방금 보인 오류(409 등)를 지우지 않는다
  const load = useCallback(async (keepError = false) => {
    try {
      const d = await getDraft(reviewId); // A-04
      setDraft(d);
      setLocal({});
      setChoice(defaultChoice(d));
      setAcceptConflicts(false);
      setQuoteLocal({});
      setConfirmSupplier(false);
      setAcceptPriceChange(false);
      if (!keepError) setError(null);
    } catch (e) {
      setError(asError(e));
    }
  }, [reviewId]);
  useEffect(() => { void load(); }, [load]);

  // 화면을 떠나거나 검토 건이 바뀌면 끊는다. 재개 대기(A-16)는 이 신호로 멈추고, 끊긴 뒤 도착한 결과로는 이동하지 않는다
  // (늦게 끝난 결과가 이미 다른 화면에 있는 사용자를 끌고 가지 않게. 제안 대기와 같은 방식)
  const pageCtrl = useRef<AbortController | null>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    pageCtrl.current = ctrl;
    return () => ctrl.abort();
  }, [reviewId]);

  // 제안 생성은 실행기 작업이다. 진행 중인 제안이 있으면 A-18로 끝나기를 기다린 뒤 서버 값을 다시 읽는다(입력 중인 값은 두고 초안만 바꾼다)
  // 화면을 떠나거나 검토 건·제안이 바뀌면 대기를 끊고, 끊긴 대기의 결과·오류는 버린다(옛 검토 건으로 화면을 덮지 않는다)
  // 시간이 지나면 문구를 보이고 제안 카드에 '다시 확인'을 둔다(자동으로 끝없이 다시 묻지 않는다)
  const pendingProposal = draft?.ontology_proposal && PROPOSAL_IN_FLIGHT.includes(draft.ontology_proposal.status)
    ? draft.ontology_proposal.proposal_id : null;
  useEffect(() => {
    if (!pendingProposal) return;
    const ctrl = new AbortController();
    const { signal } = ctrl;
    waitForProposal(pendingProposal, { signal }) // A-18
      .then(() => getDraft(reviewId)) // A-04
      .then((next) => { if (!signal.aborted) setDraft(next); }, (e: unknown) => {
        if (signal.aborted || isAbort(e)) return;
        if (e instanceof ApiError && e.code === 'PROPOSAL_TIMEOUT') setTimedOut(pendingProposal);
        setError(asError(e));
      });
    return () => ctrl.abort();
  }, [pendingProposal, reviewId, waitRound]);
  const recheckProposal = () => {
    setTimedOut(null);
    setError(null);
    setWaitRound((n) => n + 1);
  };

  if (error && !draft) return <div className="flex flex-col gap-space-lg"><ErrorBanner error={error} /><Link to="/documents?view=queue" className={btnClass()}>검토 대기 목록</Link></div>;
  if (!draft) return <p className="text-on-surface-variant">불러오는 중…</p>;
  if (draft.document.status !== 'in_review' && !busy) {
    return (
      <div className="flex flex-col gap-space-lg pb-16">
        {/* 검토 대기가 아니면 이력만 보인다. 상태 안내 상자는 없앴다(KAN-114) */}
        <Link to="/documents" className={`self-start ${btnClass()}`}><Icon name="arrow_back" size={16} />처리 현황 보기</Link>
        <HistoryPanel reviewId={reviewId} reloadKey={historyKey} defaultOpen showPartLink />
      </div>
    );
  }

  const d = draft;
  const pendingKeys = Object.keys(d.pending_edits);
  const baseline = (key: string) => {
    if (key in d.pending_edits) return String(d.pending_edits[key] ?? '');
    const p = d.properties.find((x) => x.prop_key === key);
    return p ? editableValue(p) : '';
  };
  const values = Object.fromEntries(d.properties.map((p) => [p.prop_key, local[p.prop_key] ?? baseline(p.prop_key)]));
  const typingKeys = Object.keys(local).filter((k) => local[k] !== baseline(k));
  const fieldState = (key: string): FieldState => {
    if (typingKeys.includes(key)) return 'typing';
    if (key in d.pending_edits) return 'saved';
    return d.properties.find((p) => p.prop_key === key)?.source === 'override' ? 'applied' : 'none';
  };

  const quote = d.quote;
  const quoteBase = Object.fromEntries((quote?.values ?? []).map((v) => [v.quote_key, quoteBaseline(v)]));
  const quoteValues = Object.fromEntries(Object.keys(quoteBase).map((k) => [k, quoteLocal[k] ?? quoteBase[k] ?? '']));
  const quoteTyping = Object.keys(quoteLocal).filter((k) => k in quoteBase && quoteLocal[k] !== quoteBase[k]);
  const quoteEdits = Object.fromEntries(quoteTyping.map((k) => {
    const v = quoteLocal[k] ?? '';
    return [k, v.trim() === '' ? null : v];
  }));
  const chosenDup = choice.kind === 'link' ? d.duplicates.find((x) => x.part_no === choice.partNo) : undefined;
  const approveReasons = [
    !d.allowed_actions.includes('approve') && '아직 속성을 추출하지 않았습니다(클래스를 먼저 정하세요)',
    d.approve_blockers.length > 0 && `해결하지 않은 오류 ${d.approve_blockers.length}건`,
    pendingKeys.length > 0 && `서버에 반영하지 않은 저장분 ${pendingKeys.length}건`,
    typingKeys.length > 0 && `저장하지 않은 입력 ${typingKeys.length}건`,
    quoteTyping.length > 0 && `서버에 반영하지 않은 견적 입력 ${quoteTyping.length}건`,
    choice.kind === 'new' && hasConfirmed(d) && '확정 중복 후보가 있어 신규 등록할 수 없습니다',
    chosenDup && hasConflicts(chosenDup) && !acceptConflicts && '연결 대상과의 핵심 속성 차이를 확인해야 합니다'
  ].filter((x): x is string => typeof x === 'string');
  const canApprove = approveReasons.length === 0 && !busy;
  const errors = d.issues.filter((i) => i.level === 'error');
  // 승인을 막지 않는 오류 = 직전 요청이 반영되지 않은 이유. 단계나 코드가 아니라 서버의 approve_blockers로만 가린다
  const isFeedback = (i: IssueView) => !d.approve_blockers.includes(`${i.code}:${i.prop_key ?? '-'}`);
  const blockingErrors = errors.filter((i) => !isFeedback(i));
  const feedbackErrors = errors.filter(isFeedback);
  const warnings = d.issues.filter((i) => i.level === 'warning');
  const errorBlocks = new Set(d.properties.filter((p) => p.status === 'error' && p.block_id).map((p) => p.block_id as string));

  function onResult(view: ActionView) {
    if (view.status === 'failed' || !view.result) {
      setError({ message: view.error ?? '작업이 실패했습니다' });
      return void load(true);
    }
    const r = view.result;
    if (r.review_status === 'registered') {
      toast(`${r.part_no}에 등록했습니다`);
      navigate(r.part_no ? partPath(r.part_no) : '/parts');
    } else if (r.review_status === 'rejected') {
      toast(`${d.review_no}를 반려했습니다`);
      navigate('/documents');
    } else {
      if (r.returned_issues.length) toast(`검토로 되돌아왔습니다: ${r.returned_issues.map(issueText).join(' / ')}`, 'warn');
      else if (view.kind === 'recheck') toast('중복을 다시 확인했습니다');
      void load();
    }
  }

  async function run(kind: Exclude<Busy, null>, start: (name: string) => Promise<ActionView>) {
    if (inFlight.current) return;
    const name = reviewer.require();
    if (!name) { setModal(null); return; }
    inFlight.current = true;
    setBusy(kind);
    setError(null);
    const signal = pageCtrl.current?.signal;
    try {
      const accepted = await start(name); // 202(새 작업) 또는 200(같은 작업)
      setModal(null);
      const view = await waitForAction(accepted.action_id, { signal }); // A-16
      setHistoryKey((k) => k + 1); // 결정 이력(A-20)을 다시 읽는다
      onResult(view);
    } catch (e) {
      if (isAbort(e)) return; // 화면을 떠났다(결과는 처리 현황·결정 이력에서 본다)
      setModal(null);
      setError(asError(e));
      void load(true);
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }

  async function save() {
    if (inFlight.current || !typingKeys.length) return;
    const name = reviewer.require();
    if (!name) return;
    inFlight.current = true;
    setBusy('save');
    try {
      const edits = Object.fromEntries(typingKeys.map((k) => {
        const v = local[k] ?? '';
        return [k, v.trim() === '' ? null : v];
      }));
      const next = await saveDraftEdits(reviewId, { edits, reviewer: name, review_round: d.review_round }); // A-05
      setDraft(next);
      setLocal({});
      setError(null);
    } catch (e) {
      setError(asError(e));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }

  const round = (name: string) => ({ reviewer: name, review_round: d.review_round });
  const apply = () => run('apply', (name) => applyDraft(reviewId, { ...round(name), ...(quoteTyping.length ? { quote_edits: quoteEdits } : {}) })); // A-12
  // 협력사 확인·단가 변경 허용은 서버가 허용한 건에서 사람이 체크한 것만 보낸다
  const confirmDocSupplier = confirmSupplier && !!quote?.can_confirm_supplier;
  const acceptChange = acceptPriceChange && !!quote?.can_accept_price_change;
  const approve = (o: { confirmDocSupplierPartNo: boolean; comment: string }) => run('approve', (name) => approveDraft(reviewId, { // A-06
    ...round(name),
    link_to: choice.kind === 'link' ? choice.partNo : null,
    accept_conflicts: acceptConflicts,
    confirm_doc_supplier_part_no: o.confirmDocSupplierPartNo,
    ...(confirmDocSupplier ? { confirm_doc_supplier: true } : {}),
    ...(acceptChange ? { accept_price_change: true } : {}),
    comment: o.comment
  }));
  const reject = (reason: RejectReason, comment: string) => run('reject', (name) => rejectDraft(reviewId, { ...round(name), reject_reason: reason, comment })); // A-07
  const setClass = (code: string) => run('class', (name) => setDraftClass(reviewId, { ...round(name), class_code: code })); // A-13
  const recheck = () => run('recheck', (name) => recheckDraft(reviewId, round(name))); // A-19
  /** 승인·반려 확인 창은 이름이 있을 때만 연다(비면 이름 칸에 초점) */
  const openModal = (m: 'approve' | 'reject') => { if (reviewer.require()) setModal(m); };

  async function propose() {
    if (inFlight.current) return;
    const name = reviewer.require();
    if (!name) return;
    inFlight.current = true;
    setProposing(true);
    setError(null);
    try {
      await requestProposal(reviewId, round(name)); // A-17: 202(새 작업) 또는 200(기존 제안)
      setDraft(await getDraft(reviewId)); // 제안 카드·버튼은 서버 값으로 다시 그린다
    } catch (e) {
      setError(asError(e));
      void load();
    } finally {
      inFlight.current = false;
      setProposing(false);
    }
  }

  const isExtracted = extracted(d);
  const editable = canEdit(d) && !busy;
  // 버튼을 그릴지는 서버 값 resume_actions만 본다. 저장분이 있으면 서버도 409 PENDING_EDITS로 막는다.
  // 저장하지 않은 입력은 결과 뒤 다시 읽을 때 사라지므로 함께 막는다(승인과 같은 화면 규칙)
  const canRecheck = d.resume_actions.includes('recheck');
  const recheckBlocked = pendingKeys.length > 0 ? RECHECK_PENDING : typingKeys.length > 0 || quoteTyping.length > 0 ? RECHECK_TYPING : null;
  const recheckButton = (variant: 'primary' | 'soft') => (
    <Button variant={variant} icon="find_replace" disabled={!!recheckBlocked || !!busy} onClick={() => void recheck()} title={recheckBlocked ?? ''}>
      중복 다시 확인
    </Button>
  );
  const recheckNote = recheckBlocked && <span className="font-label-sm text-label-sm text-on-surface-variant">{recheckBlocked}</span>;

  return (
    <div className="flex flex-col w-full gap-space-lg pb-16">
      <header className="flex flex-wrap items-center justify-between gap-space-md p-space-md rounded-panel bg-surface-container-lowest border border-glass-edge shadow-glass">
        <div className="flex items-center gap-space-md min-w-0">
          <div className="flex flex-col min-w-0">
            <div className="flex items-center gap-space-xs text-on-surface font-body-md-bold text-body-md-bold min-w-0">
              <span className="font-tabular-data text-primary">{d.review_no}</span>
              <span className="text-outline">·</span>
              <span className="truncate">{d.document.filename}</span>
              <CandidateTag candidate={d.document.candidate} />
              <span className="px-1.5 rounded-lg bg-surface-container font-label-sm text-label-sm text-on-surface-variant">라운드 {d.review_round}</span>
            </div>
            <div className="flex items-center gap-space-xs text-on-surface-variant font-label-sm text-label-sm flex-wrap">
              <Icon name="account_tree" size={14} />
              {d.class.path_labels.length ? d.class.path_labels.map((p, i, arr) => (
                <span key={p} className={i === arr.length - 1 ? 'text-on-surface font-medium' : ''}>{p}{i < arr.length - 1 && <span className="ml-space-xs">›</span>}</span>
              )) : <span>분류 없음</span>}
              <span className="text-outline">· 규칙 {d.ontology_version} · {d.document.supplier ?? '사내 문서'}</span>
            </div>
          </div>
        </div>
        <div className="flex items-center gap-space-sm ml-auto flex-wrap">
          <ReviewerNameField reviewer={reviewer} layout="inline" disabled={!!busy} />
          <div className="hidden sm:flex items-center gap-1.5 px-space-sm py-1 rounded-xl bg-slate-sunk text-on-surface-variant font-label-sm text-label-sm">
            <span className={`w-2 h-2 rounded-full ${busy ? 'bg-status-proc animate-pulse' : pendingKeys.length || typingKeys.length || quoteTyping.length ? 'bg-status-review' : 'bg-status-ok'}`} />
            <span>{busy ? BUSY_TEXT[busy] : typingKeys.length ? `저장 전 입력 ${typingKeys.length}건` : pendingKeys.length || quoteTyping.length ? `반영 전 ${pendingKeys.length + quoteTyping.length}건` : '모든 수정이 반영됨'}</span>
          </div>
          {isExtracted && d.allowed_actions.includes('set_class') && (
            <Button variant="soft" icon="category" disabled={!!busy} onClick={() => setShowClass((s) => !s)}>클래스 변경</Button>
          )}
          {d.allowed_actions.includes('reject') && <Button variant="danger" icon="cancel" disabled={!!busy} onClick={() => openModal('reject')}>반려</Button>}
          {d.allowed_actions.includes('approve') && (
            <Button variant="primary" icon="task_alt" disabled={!canApprove} onClick={() => openModal('approve')}
              title={approveReasons.join(' / ')}>승인</Button>
          )}
        </div>
      </header>

      <ErrorBanner error={error} />

      {d.document.candidate && (
        <>
          <CandidatePanel docId={d.document.doc_id} currentReviewId={d.review_id} />
          {d.document.candidate.supplier_part_no_withheld && (
            <div role="note" className="p-space-md rounded-lg bg-status-proc-soft text-on-surface font-body-sm text-body-sm flex items-center gap-space-sm">
              <Icon name="info" className="text-status-proc" />여러 부품이 든 문서라 협력사 품번(업로드 입력값·문서 표기)으로 중복을 찾지 않았습니다. 속성으로만 비교했습니다
            </div>
          )}
        </>
      )}

      {d.pending_edits_stale && (
        <div role="status" className="p-space-md rounded-lg bg-status-review-soft text-on-surface font-body-sm text-body-sm flex items-center gap-space-sm">
          <Icon name="history" className="text-status-review" />저장분 중 일부는 이전 라운드에서 저장한 것입니다. 지금 화면의 값과 비교한 뒤 반영하세요.
        </div>
      )}

      {d.document.recheck && (
        <section aria-label="재확인 필요" className="p-space-md rounded-lg bg-status-review-soft text-on-surface shadow-sm flex flex-wrap items-center gap-space-sm">
          <Icon name="published_with_changes" className="text-status-review" size={20} />
          <span className="flex-1 min-w-0 font-body-md text-body-md">
            검토하는 사이 같은 조회 범위로 새 품번 <strong className="font-tabular-data">{recheckParts(d.document.recheck)}</strong>이(가) 등록됐습니다.
            중복을 다시 확인한 뒤 결정하세요
          </span>
          {canRecheck && <div className="flex flex-col items-end gap-0.5">{recheckButton('primary')}{recheckNote}</div>}
        </section>
      )}

      {errors.length + warnings.length > 0 || approveReasons.length > 0 ? (
        <section aria-label="승인 전 확인" className="p-space-md rounded-lg bg-status-review-soft text-on-surface shadow-sm flex flex-col gap-space-xs">
          <span className="font-body-md-bold text-body-md-bold text-status-review flex items-center gap-space-xs">
            <Icon name="warning" size={18} />오류 {errors.length}건 · 경고 {warnings.length}건
          </span>
          <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
            {blockingErrors.map((i) => (
              <li key={`${i.stage}-${i.code}-${i.prop_key}`} className="flex items-start gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-status-err mt-1.5 shrink-0" />
                <span><strong className="text-status-err">{i.code}</strong>{i.prop_key && ` · ${i.prop_key}`}: {i.message}</span>
              </li>
            ))}
            {warnings.map((i) => (
              <li key={`${i.stage}-${i.code}-${i.prop_key}`} className="flex items-start gap-1">
                <span className="w-1.5 h-1.5 rounded-full bg-status-review mt-1.5 shrink-0" />
                <span><strong className="text-status-review">{i.code}</strong>{i.prop_key && ` · ${i.prop_key}`}: {i.message}</span>
              </li>
            ))}
          </ul>
          {feedbackErrors.length > 0 && (
            <div role="group" aria-label="직전 요청이 반영되지 않았습니다" className="flex flex-col gap-0.5">
              <span className="font-label-sm text-label-sm text-status-err">직전 요청이 반영되지 않았습니다</span>
              <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
                {feedbackErrors.map((i) => (
                  <li key={`${i.stage}-${i.code}-${i.prop_key}`} className="flex items-start gap-1">
                    <span className="w-1.5 h-1.5 rounded-full bg-status-err mt-1.5 shrink-0" />
                    <span>{i.message}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {approveReasons.length > 0 && d.allowed_actions.includes('approve') && (
            <span className="font-label-sm text-label-sm text-on-surface-variant">승인할 수 없는 이유: {approveReasons.join(' / ')}</span>
          )}
        </section>
      ) : (
        <section className="p-space-md rounded-lg bg-status-ok-soft text-status-ok shadow-sm flex items-center gap-space-sm">
          <Icon name="check_circle" size={20} /><span className="font-body-md-bold text-body-md-bold">모든 검증을 통과했습니다. 승인할 수 있습니다.</span>
        </section>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-lg items-start">
        <SourcePanel key={d.document.doc_id} document={d.document} blocks={d.blocks} hover={hover} errorBlocks={errorBlocks} onHover={setHover} />

        <div className="lg:col-span-7 flex flex-col gap-space-lg min-w-0">
          {(!isExtracted || showClass) && d.allowed_actions.includes('set_class') && (
            <ClassPanel info={d.class} prominent={!isExtracted} disabled={!!busy} suggestion={d.class_suggestion}
              assignment={d.class_assignment} onSetClass={(code) => void setClass(code)} />
          )}

          <ProposalPanel proposal={d.ontology_proposal} canRequest={d.can_request_proposal} requesting={proposing || !!busy}
            onRequest={() => void propose()} onRecheck={pendingProposal && timedOut === pendingProposal ? recheckProposal : undefined} />

          {isExtracted && (
            <>
              <PropertyTable properties={d.properties} values={values} fieldState={fieldState} editable={editable}
                onChange={(k, v) => setLocal((prev) => ({ ...prev, [k]: v }))} onHover={setHover} />
              {quote && (
                <QuotePanel quote={quote} values={quoteValues} typingKeys={quoteTyping} editable={editable} disabled={!!busy}
                  confirmSupplier={confirmSupplier} acceptPriceChange={acceptPriceChange}
                  onChange={(k, v) => setQuoteLocal((prev) => ({ ...prev, [k]: v }))}
                  onConfirmSupplier={setConfirmSupplier} onAcceptPriceChange={setAcceptPriceChange} onHover={setHover} />
              )}
              {canEdit(d) && (
                <div className="flex items-center justify-end gap-space-sm flex-wrap">
                  <span className="font-label-sm text-label-sm text-on-surface-variant mr-auto">
                    고친 속성 값은 '저장'으로 서버에 보관하고, '서버에 반영'을 누르면 한꺼번에 다시 검증합니다. 고친 견적 값은 저장 없이 바로 반영합니다.
                  </span>
                  <Button icon="save" disabled={!typingKeys.length || !!busy} onClick={() => void save()}>저장 ({typingKeys.length})</Button>
                  <Button variant="primary" icon="published_with_changes" disabled={(!pendingKeys.length && !quoteTyping.length) || typingKeys.length > 0 || !!busy}
                    onClick={() => void apply()} title={typingKeys.length ? '저장하지 않은 입력이 있습니다' : ''}>서버에 반영 ({pendingKeys.length + quoteTyping.length})</Button>
                </div>
              )}
              {canRecheck && !d.document.recheck && (
                <div className="flex flex-wrap items-center justify-end gap-space-sm">
                  <span className="font-label-sm text-label-sm text-on-surface-variant mr-auto">값은 그대로 두고 중복 후보만 지금 부품 마스터로 다시 찾습니다.</span>
                  {recheckNote}{recheckButton('soft')}
                </div>
              )}
              <DuplicatePanel draft={d} choice={choice} acceptConflicts={acceptConflicts} disabled={!!busy}
                onChoice={(c) => { setChoice(c); setAcceptConflicts(false); }} onAcceptConflicts={setAcceptConflicts} onReject={() => openModal('reject')} />
            </>
          )}
        </div>
      </div>

      <HistoryPanel reviewId={reviewId} reloadKey={historyKey} />

      {modal === 'approve' && (
        <ApproveModal draft={d} choice={choice} busy={busy === 'approve'} notes={[
          ...(confirmDocSupplier ? [`문서의 협력사 ${quote?.supplier?.name ?? quote?.supplier?.code ?? ''}을(를) 확인하고 단가를 저장합니다`] : []),
          ...(acceptChange ? ['기존 단가를 이번 문서의 단가로 바꾸는 것을 허용합니다'] : [])
        ]} onClose={() => setModal(null)} onSubmit={(o) => void approve(o)} />
      )}
      {modal === 'reject' && (
        <RejectModal defaultReason={!d.class.code ? 'NOT_PART' : hasConfirmed(d) ? 'KEY_PROPERTY_GAP' : 'LOW_QUALITY'} busy={busy === 'reject'}
          onClose={() => setModal(null)} onSubmit={(r, c) => void reject(r, c)} />
      )}
    </div>
  );
}
