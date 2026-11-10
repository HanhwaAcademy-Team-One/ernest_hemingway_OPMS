// 제안 웹 판단 패널(CR-010 5.4절, A-35). 무엇을 할 수 있는지는 서버 값(decision.enabled·allowed·blockers)만 본다.
// 보내는 expected_status·expected_digest는 A-34가 준 값 그대로다(J6). 화면은 상태·지문을 비교하지 않는다(서버가 409로 알린다).
// 200이면 페이지가 A-34를 다시 읽고(X2), 409·403이면 알림을 남긴 채 다시 읽는다. 503은 판단이 저장되지 않았으니 다시 시도하라고 안내한다.
// 이름·메모·이력의 문자열은 본인 확인 안 된 입력이다. 텍스트 노드로만 그리고 <bdi>로 감싼다.
import { useRef, useState } from 'react';
import { ApiError, decideProposal } from '../../../api/client';
import ReviewerNameField from '../../../components/ReviewerNameField';
import { Button, Icon, Modal, asError, formatDate } from '../../../components/ui';
import type { ProposalDecisionIn, ProposalDecisionResult, ProposalDecisionState, ProposalGraphView } from '../../../contract.gen';
import { useReviewerName } from '../../../lib/reviewerName';
import { COMMENT_MAX_LEN } from '../../review/types';
import { Badge, type Tone } from '../common';
import {
  APPLY_BY_CLI, BLOCKER_TEXT, DECISION_LABEL, DEMO_NOTICE, PREVIOUS_DECISION, STATUS_BADGE, UNVERIFIED
} from './proposalText';

type Decision = ProposalDecisionIn['decision'];
type Blocker = ProposalDecisionState['blockers'][number];

/** 판단 요청 결과를 알리는 문장(서버 응답 → 고정 문장) */
export const DECISION_NOTICE = {
  changed: '다른 곳에서 상태나 내용이 바뀌었습니다. 최신 내용을 다시 불러왔습니다. 확인한 뒤 다시 판단하세요',
  disabled: '이 서버에서는 웹 판단을 껐습니다. 최신 상태를 다시 불러왔습니다',
  notAllowed: '지금은 이 판단을 할 수 없습니다. 최신 상태를 다시 불러왔습니다',
  busy: '규칙 저장소가 잠시 바쁩니다. 판단은 저장되지 않았습니다. 잠시 뒤 다시 시도하세요',
  replayed: '같은 판단이 이미 저장돼 있습니다(다시 쓰지 않았습니다)',
  commentRequired: '반려하려면 메모에 이유를 적으세요'
} as const;

interface Notice {
  tone: Tone;
  text: string;
  /** 서버 문장과 상태·코드(있으면) */
  detail?: string;
}

const NOTICE_CLS: Record<Tone, string> = {
  ok: 'bg-status-ok-soft text-status-ok', review: 'bg-status-review-soft text-status-review', err: 'bg-status-err-soft text-status-err',
  proc: 'bg-status-proc-soft text-status-proc', neutral: 'bg-surface-container text-on-surface-variant'
};

const isBlocker = (v: unknown): v is Blocker => typeof v === 'string' && v in BLOCKER_TEXT;

/** 실패 응답 → 알림과 '다시 읽을지'. 판정은 서버 코드·상태로만 한다 */
function noticeOf(e: unknown): [Notice, boolean] {
  const err = asError(e);
  const detail = err.code ? `${err.message} (${err.status} ${err.code})` : err.message;
  if (e instanceof ApiError) {
    if (e.status === 409 && e.code === 'PROPOSAL_STATE_CHANGED') return [{ tone: 'review', text: DECISION_NOTICE.changed, detail }, true];
    if (e.status === 409 && e.code === 'DECISION_NOT_ALLOWED') {
      const raw = e.details?.blockers;
      const reasons = Array.isArray(raw) ? raw.filter(isBlocker).map((b) => BLOCKER_TEXT[b]) : [];
      return [{ tone: 'err', text: [DECISION_NOTICE.notAllowed, ...reasons].join(' · '), detail }, true];
    }
    if (e.status === 403) return [{ tone: 'err', text: DECISION_NOTICE.disabled, detail }, true];
    if (e.status === 503) return [{ tone: 'err', text: DECISION_NOTICE.busy, detail }, false];
  }
  return [{ tone: 'err', text: err.message, detail: err.code ? `${err.status} ${err.code}` : undefined }, false];
}

interface Props {
  view: ProposalGraphView;
  /** A-35가 200이면 부른다. 페이지가 A-34를 다시 읽는다 */
  onDecided: (result: ProposalDecisionResult) => void;
  /** 409·403이면 부른다. 페이지가 최신 상태(A-34)를 다시 읽는다 */
  onStale: () => void;
  /** 판단을 저장한 뒤 A-34를 다시 읽지 못했으면 참. 지난 지문으로 다시 보내지 않게 단추를 막는다 */
  locked?: boolean;
}

export default function DecisionPanel({ view, onDecided, onStale, locked = false }: Props) {
  const reviewer = useReviewerName();
  const [comment, setComment] = useState('');
  const [commentMissing, setCommentMissing] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);
  const inFlight = useRef(false); // 이중 클릭 방지: 상태 갱신보다 먼저 막는다
  const commentRef = useRef<HTMLTextAreaElement>(null);
  const { decision, proposal } = view;
  const allowed = decision.allowed;
  const reasons = [
    ...(!decision.enabled && !decision.blockers.includes('web_decisions_disabled') ? [BLOCKER_TEXT.web_decisions_disabled] : []),
    ...decision.blockers.map((b) => BLOCKER_TEXT[b])
  ];
  const [statusLabel, statusTone] = STATUS_BADGE[proposal.status];

  async function submit(kind: Decision, name: string) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setNotice(null);
    try {
      const result = await decideProposal(proposal.proposal_id, { // A-35
        reviewer: name,
        decision: kind,
        expected_status: proposal.status as ProposalDecisionIn['expected_status'], // 받은 값 그대로(판정은 서버)
        expected_digest: view.content_digest,
        comment
      });
      setConfirm(false);
      setComment('');
      setNotice({ tone: 'ok', text: result.replayed ? DECISION_NOTICE.replayed : `${DECISION_LABEL[kind]} 판단을 저장했습니다` });
      onDecided(result);
    } catch (e) {
      setConfirm(false);
      const [n, reload] = noticeOf(e);
      setNotice(n);
      if (reload) onStale();
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  function onAccept() {
    if (!reviewer.require()) return;
    setConfirm(true);
  }
  function onDecline() {
    const name = reviewer.require();
    if (!name) return;
    if (!comment.trim()) {
      setCommentMissing(true);
      commentRef.current?.focus();
      return;
    }
    void submit('decline', name);
  }
  function onConfirmAccept() {
    const name = reviewer.require();
    if (name) void submit('accept', name);
  }

  const disabled = busy || locked;
  const showCommentMissing = commentMissing && !comment.trim();
  return (
    <div className="flex flex-col gap-space-md">
      <div className="flex items-center gap-space-sm flex-wrap">
        <span className="font-label-sm text-label-sm text-outline uppercase">지금 상태</span>
        <Badge tone={statusTone}>{statusLabel}</Badge>
      </div>
      <p className="font-body-sm text-body-sm text-on-surface-variant flex items-start gap-space-xs">
        <Icon name="terminal" size={16} className="text-outline mt-px" />{APPLY_BY_CLI}
      </p>
      {decision.demo && (
        <p role="note" className="p-space-sm rounded-xl bg-status-proc-soft text-status-proc font-body-sm text-body-sm flex items-center gap-space-xs">
          <Icon name="science" size={16} />{DEMO_NOTICE}
        </p>
      )}
      {reasons.length > 0 && (
        <ul aria-label="판단할 수 없는 이유" className="flex flex-col gap-0.5 font-body-sm text-body-sm text-on-surface">
          {reasons.map((t) => (
            <li key={t} className="flex items-start gap-1">
              <span className="w-1.5 h-1.5 rounded-full bg-status-review mt-1.5 shrink-0" /><span>{t}</span>
            </li>
          ))}
        </ul>
      )}
      {notice && (
        <div role={notice.tone === 'ok' ? 'status' : 'alert'} className={`p-space-sm rounded-xl flex flex-col gap-0.5 ${NOTICE_CLS[notice.tone]}`}>
          <span className="font-body-md-bold text-body-md-bold">{notice.text}</span>
          {notice.detail && <span className="font-label-sm text-label-sm text-on-surface-variant">{notice.detail}</span>}
        </div>
      )}

      {allowed.length > 0 && (
        <div className="flex flex-col gap-space-sm">
          <ReviewerNameField reviewer={reviewer} disabled={disabled} />
          <div className="flex flex-col gap-0.5">
            <label htmlFor="decision-comment" className="font-label-sm text-label-sm text-on-surface font-medium">
              메모{allowed.includes('decline') && <span className="text-on-surface-variant font-normal"> (반려할 때 필수)</span>}
            </label>
            <textarea id="decision-comment" ref={commentRef} rows={3} value={comment} maxLength={COMMENT_MAX_LEN} disabled={disabled}
              aria-invalid={showCommentMissing || undefined}
              onChange={(e) => { setComment(e.target.value); if (e.target.value.trim()) setCommentMissing(false); }}
              className={`p-2 rounded-xl bg-surface-container-lowest font-body-sm text-body-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-40 ${showCommentMissing ? 'border-[1.5px] border-status-err bg-status-err-soft' : 'border border-slate-line'}`} />
            <div className="flex items-center justify-between gap-space-sm">
              <span role={showCommentMissing ? 'alert' : undefined} className="font-label-sm text-label-sm text-status-err">
                {showCommentMissing ? DECISION_NOTICE.commentRequired : ''}
              </span>
              <span className="font-label-sm text-label-sm text-outline font-tabular-data">{COMMENT_MAX_LEN - comment.length}자 남음</span>
            </div>
          </div>
          <div className="flex items-center justify-end gap-space-sm flex-wrap">
            {allowed.includes('decline') && <Button variant="danger" icon="block" disabled={disabled} onClick={onDecline}>반려</Button>}
            {allowed.includes('accept') && <Button variant="primary" icon="how_to_reg" disabled={disabled} onClick={onAccept}>등록 승인</Button>}
          </div>
        </div>
      )}

      <History history={decision.history} />

      {confirm && (
        <Modal icon="how_to_reg" title="등록 승인" onClose={() => { if (!busy) setConfirm(false); }}
          footer={<>
            <Button onClick={() => setConfirm(false)} disabled={busy}>취소</Button>
            <Button variant="primary" disabled={busy} onClick={onConfirmAccept}>{busy ? '처리 중…' : '등록 승인 확정'}</Button>
          </>}>
          <p className="font-body-md text-body-md text-on-surface-variant leading-relaxed">
            새 클래스 {proposal.classes.length} · 새 속성 {proposal.properties.length} · 새 개념 {proposal.concepts.length}.
            관리자가 CLI로 반영하기 전에는 규칙이 바뀌지 않습니다.
          </p>
        </Modal>
      )}
    </div>
  );
}

/** 판단 이력(서버 seq 내림차순 그대로). current가 거짓이면 '이전 판단'(J15) */
function History({ history }: { history: ProposalDecisionState['history'] }) {
  if (!history.length) return <p className="font-body-sm text-body-sm text-on-surface-variant">아직 웹 판단이 없습니다</p>;
  return (
    <section aria-label="판단 이력" className="flex flex-col gap-space-xs">
      <h3 className="font-label-md text-label-md text-on-surface-variant">판단 이력</h3>
      <ol className="flex flex-col divide-y divide-surface-container">
        {history.map((h) => (
          <li key={h.decision_id} data-testid="decision-history" className="py-space-xs flex flex-col gap-0.5 font-body-sm text-body-sm">
            <div className="flex items-center gap-space-xs flex-wrap">
              <Badge tone={h.decision === 'accept' ? 'ok' : 'err'}>{DECISION_LABEL[h.decision]}</Badge>
              {!h.current && <Badge tone="neutral">{PREVIOUS_DECISION}</Badge>}
              <span className="inline-flex items-center gap-1 min-w-0 text-on-surface">
                <Icon name="person" size={14} /><bdi className="break-words min-w-0">{h.reviewer}</bdi>
                <span className="font-label-sm text-label-sm text-outline">({UNVERIFIED})</span>
              </span>
              <span className="font-tabular-data text-label-sm text-on-surface-variant">{formatDate(h.decided_at)}</span>
            </div>
            {h.comment && <bdi className="text-on-surface-variant break-words whitespace-pre-wrap">{h.comment}</bdi>}
          </li>
        ))}
      </ol>
    </section>
  );
}
