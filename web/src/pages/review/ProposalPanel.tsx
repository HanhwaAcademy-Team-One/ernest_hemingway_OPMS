// 온톨로지 변경 제안(CR-003). 버튼을 켤지(can_request_proposal), 무엇을 보일지(status·error)는 서버 값만 본다.
// 제안의 문자열(라벨·정의·이유·인용·검사 메시지)은 문서와 LLM에서 온 신뢰할 수 없는 값이다. 모두 텍스트 노드로만 그린다(E42).
// HTML로 해석하는 경로(innerHTML 등)를 쓰지 않는다.
// CR-010: 본문이 있는 제안은 관계 그래프·웹 판단 화면으로 가는 링크를, 마지막 웹 판단(last_decision)은 한 줄로 보인다.
// '지금 유효한 판단인지'는 서버 값 current만 본다(J15). declined에는 다시 요청하는 길을 고정 안내로 둔다(J14).
import { Link } from 'react-router-dom';
import type { DocumentView, OntologyProposalView, ProposalCheckItem } from '../../contract.gen';
import { Button, Icon, btnClass, formatDate } from '../../components/ui';
import { DECISION_LABEL, PREVIOUS_DECISION, UNVERIFIED, proposalPath } from '../ontology/proposals/proposalText';

type Status = OntologyProposalView['status'];
type Tone = 'proc' | 'review' | 'err' | 'ok';

const TONE: Record<Tone, string> = {
  proc: 'bg-status-proc-soft text-status-proc',
  review: 'bg-status-review-soft text-status-review',
  err: 'bg-status-err-soft text-status-err',
  ok: 'bg-status-ok-soft text-status-ok'
};

// 상태별 제목과 설명(서버 상태 값 → 고정 문구)
const STATUS_TEXT: Record<Status, [title: string, sub: string, tone: Tone, icon: string]> = {
  queued: ['제안을 만드는 중', '요청을 받아 차례를 기다리고 있습니다. 이 검토 건의 다른 작업은 그대로 할 수 있습니다.', 'proc', 'hourglass_top'],
  running: ['제안을 만드는 중', '문서를 읽고 온톨로지 변경 제안을 만들고 있습니다.', 'proc', 'hourglass_top'],
  failed: ['제안을 만들지 못했습니다', '', 'err', 'error'],
  draft: ['제안 초안 · 관리자 검토 대기', '온톨로지 관리자가 검사하고 반영합니다. 반영되기 전에는 클래스 목록이 바뀌지 않습니다.', 'review', 'schema'],
  invalid: ['검사를 통과하지 못한 제안', '아래 오류 때문에 이 제안은 그대로 반영할 수 없습니다.', 'err', 'rule'],
  // CR-010: 웹 판단(accepted·declined)은 관리자 CLI 반영 전 단계다. approved(원본에 반영)와 헷갈리지 않게 문구를 나눈다
  accepted: ['등록 승인됨 · 관리자 반영 대기', '웹에서 등록을 승인했습니다. 관리자가 CLI로 반영하기 전에는 규칙이 바뀌지 않습니다.', 'review', 'how_to_reg'],
  declined: ['웹에서 반려됨 · 관리자 확인 대기', '웹에서 이 제안을 반려했습니다. 관리자가 확인한 뒤 정리합니다.', 'err', 'block'],
  approved: ['관리자가 원본에 반영했습니다 · sync 대기', '원본에 반영했고 규칙 반영(sync)을 기다립니다.', 'ok', 'task_alt'],
  applied: ['새 규칙에 반영됐습니다', '', 'ok', 'verified'],
  rejected: ['관리자가 반려했습니다', '', 'err', 'block'],
  superseded: ['다른 제안으로 반영됐습니다', '같은 내용이 다른 승인 제안으로 이미 반영됐습니다.', 'ok', 'verified']
};

/** 본문(제안 내용)이 아직 없는 상태. A-34가 409 PROPOSAL_NOT_READY를 내는 상태와 같다(4.2절) */
const NO_BODY: Status[] = ['queued', 'running', 'failed'];

/** declined 제안의 다시 요청 안내(J14, 고정) */
export const DECLINED_GUIDE = '다른 제안을 받으려면 클래스를 지정해 라운드를 넘기거나, 규칙 버전이 바뀐 뒤 다시 요청하거나, 관리자에게 reject를 요청하세요';

// 목록 배지(DocumentView.proposal_state → 고정 문구)
const BADGE: Record<NonNullable<DocumentView['proposal_state']>, [label: string, tone: Tone]> = {
  requested: ['제안 생성 중', 'proc'],
  ready: ['제안 검토 대기', 'review'],
  invalid: ['제안 검사 실패', 'err'],
  failed: ['제안 실패', 'err'],
  accepted: ['제안 등록 승인됨', 'review'],
  declined: ['제안 웹 반려', 'err'],
  approved: ['제안 원본 반영됨', 'ok'],
  applied: ['새 클래스 반영됨', 'ok'],
  rejected: ['제안 반려', 'err']
};

export function ProposalBadge({ state }: { state: DocumentView['proposal_state'] }) {
  if (!state) return null;
  const [label, tone] = BADGE[state];
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded font-label-sm text-label-sm font-semibold whitespace-nowrap ${TONE[tone]}`}>
      <Icon name="schema" size={14} />{label}
    </span>
  );
}

function CheckList({ title, items, tone }: { title: string; items: ProposalCheckItem[]; tone: Tone }) {
  if (!items.length) return null;
  return (
    <div className="flex flex-col gap-0.5">
      <span className={`font-label-sm text-label-sm ${tone === 'err' ? 'text-status-err' : 'text-status-review'}`}>{title} {items.length}건</span>
      <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
        {items.map((i, n) => (
          <li key={`${i.code}-${i.target ?? '-'}-${n}`} className="flex items-start gap-1">
            <span className={`w-1.5 h-1.5 rounded-full mt-1.5 shrink-0 ${tone === 'err' ? 'bg-status-err' : 'bg-status-review'}`} />
            <span><strong className="font-tabular-data">{i.code}</strong>{i.target ? ` · ${i.target}` : ''}: {i.message}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Quote({ text }: { text: string }) {
  return <span className="font-tabular-data text-label-sm text-on-surface-variant">“{text}”</span>;
}

function Contents({ p }: { p: OntologyProposalView }) {
  const empty = !p.classes.length && !p.properties.length && !p.constraints.length && !p.concepts.length;
  if (empty) return null;
  return (
    <div className="flex flex-col gap-space-sm">
      {p.classes.length > 0 && (
        <div className="flex flex-col gap-space-xs">
          <span className="font-label-md text-label-md text-on-surface-variant">새 클래스</span>
          {p.classes.map((c) => (
            <div key={c.code} className="flex flex-col gap-0.5 p-space-sm rounded bg-surface-container-lowest">
              <span className="font-body-md-bold text-body-md-bold text-on-surface">
                {c.label_ko} <span className="font-tabular-data text-label-md text-on-surface-variant">({c.code} · 상위 {c.parent})</span>
                {p.target_class === c.code && <span className="ml-space-xs px-1.5 rounded bg-primary text-on-primary font-label-sm text-label-sm">이 문서의 클래스</span>}
              </span>
              <span className="font-body-sm text-body-sm text-on-surface-variant">{c.definition}</span>
              {c.terms.length > 0 && <span className="font-label-sm text-label-sm text-outline">표기: {c.terms.join(', ')}</span>}
              {c.key_properties.length > 0 && (
                <span className="font-label-sm text-label-sm text-outline">핵심 속성: {c.key_properties.map((k) => `${k.prop}${k.blocking ? '(필수 일치)' : ''}`).join(', ')}</span>
              )}
              {c.distinguishing.length > 0 && <span className="font-label-sm text-label-sm text-outline">구분 속성: {c.distinguishing.join(', ')}</span>}
              <Quote text={c.quote.quote} />
            </div>
          ))}
        </div>
      )}
      {p.properties.length > 0 && (
        <div className="flex flex-col gap-space-xs">
          <span className="font-label-md text-label-md text-on-surface-variant">새 속성</span>
          <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
            {p.properties.map((x) => (
              <li key={x.key} className="flex flex-col">
                <span>{x.label_ko} <span className="font-tabular-data text-on-surface-variant">({x.key} · {x.datatype}{x.canonical_unit ? ` · ${x.canonical_unit}` : ''}{x.scheme ? ` · ${x.scheme}` : ''})</span></span>
                <Quote text={x.quote.quote} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {p.constraints.length > 0 && (
        <div className="flex flex-col gap-space-xs">
          <span className="font-label-md text-label-md text-on-surface-variant">제약</span>
          <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
            {p.constraints.map((x) => (
              <li key={`${x.class_code}-${x.prop}`}>
                <span className="font-tabular-data">{x.class_code}.{x.prop}</span> · {x.required ? '필수' : '선택'}
                {x.required !== x.suggested_required && <span className="text-on-surface-variant"> (제안은 {x.suggested_required ? '필수' : '선택'})</span>}
                {x.reused && <span className="text-on-surface-variant"> · 기존 속성</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {p.concepts.length > 0 && (
        <div className="flex flex-col gap-space-xs">
          <span className="font-label-md text-label-md text-on-surface-variant">새 개념</span>
          <ul className="flex flex-col gap-0.5 font-body-sm text-body-sm">
            {p.concepts.map((x) => (
              <li key={`${x.scheme}-${x.code}`} className="flex flex-col">
                <span>{x.pref_label} <span className="font-tabular-data text-on-surface-variant">({x.scheme}:{x.code}{x.broader ? ` · 상위 ${x.broader}` : ''})</span></span>
                <Quote text={x.quote.quote} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** 마지막 웹 판단 한 줄. 이름은 본인 확인 안 된 입력이라 <bdi>로 감싼다 */
function LastDecision({ d }: { d: NonNullable<OntologyProposalView['last_decision']> }) {
  return (
    <p data-testid="last-decision" className="flex items-center gap-space-xs flex-wrap font-label-sm text-label-sm text-on-surface-variant">
      <Icon name="gavel" size={14} />
      <span>마지막 웹 판단: {DECISION_LABEL[d.decision]}</span>
      {!d.current && <span className="px-1.5 rounded bg-surface-container text-on-surface-variant">{PREVIOUS_DECISION}</span>}
      <span>· <bdi>{d.reviewer}</bdi> ({UNVERIFIED}) · {formatDate(d.decided_at)}</span>
      {d.comment && <span className="min-w-0 break-words">· <bdi>{d.comment}</bdi></span>}
    </p>
  );
}

function sub(p: OntologyProposalView): string {
  const [, text] = STATUS_TEXT[p.status];
  if (p.status === 'failed') return p.error ?? ''; // 서버가 준 오류 코드별 고정 문장만 보인다(E42)
  if (p.status === 'applied') return p.applied_version ? `규칙 버전 ${p.applied_version}에 반영됐습니다.` : '';
  if (p.status === 'rejected') return p.decision_reason ? `반려 사유: ${p.decision_reason}` : '';
  return text;
}

interface Props {
  proposal: OntologyProposalView | null;
  /** 서버 값 can_request_proposal: 누르면 새 작업이 생긴다 */
  canRequest: boolean;
  requesting: boolean;
  onRequest: () => void;
  /** 주면 '다시 확인'을 그린다. 화면이 진행 중인 제안을 기다리다 시간이 지났을 때만 준다(A-18 대기를 다시 시작) */
  onRecheck?: () => void;
}

/** 온톨로지 제안 카드와 요청 버튼(A-17). 제안이 없고 요청도 못 하면 그리지 않는다 */
export default function ProposalPanel({ proposal, canRequest, requesting, onRequest, onRecheck }: Props) {
  if (!proposal && !canRequest) return null;
  const head = proposal ? STATUS_TEXT[proposal.status] : null;
  return (
    <section aria-label="온톨로지 제안" className="rounded-xl p-space-md shadow-sm flex flex-col gap-space-md bg-surface-container-lowest">
      <div className="flex items-start gap-space-sm">
        <span className={`w-7 h-7 rounded-full flex items-center justify-center shrink-0 ${head ? TONE[head[2]] : TONE.review}`}><Icon name={head ? head[3] : 'schema'} /></span>
        <div className="flex flex-col gap-0.5 min-w-0 flex-1">
          <span className="font-body-md-bold text-body-md-bold text-on-surface">{head ? head[0] : '맞는 클래스가 없나요?'}</span>
          <span className="font-body-sm text-body-sm text-on-surface-variant">
            {proposal ? sub(proposal) : '문서를 근거로 새 클래스·속성을 담은 온톨로지 변경 제안을 받을 수 있습니다. 제안은 자동으로 반영되지 않습니다.'}
          </span>
          {proposal && (
            <span className="font-label-sm text-label-sm text-outline">
              요청 {proposal.requested_by} · 기준 규칙 {proposal.base_version}{proposal.request_count > 1 ? ` · 요청 ${proposal.request_count}회` : ''}
            </span>
          )}
        </div>
        {onRecheck && <Button variant="soft" icon="refresh" onClick={onRecheck}>다시 확인</Button>}
        {canRequest && (
          <Button variant="primary" icon="auto_awesome" disabled={requesting} onClick={onRequest}>
            {proposal ? '제안 다시 요청' : '온톨로지 제안 요청'}
          </Button>
        )}
      </div>
      {proposal && (
        <>
          {proposal.status === 'declined' && (
            <p role="note" className="p-space-sm rounded bg-status-err-soft text-on-surface font-body-sm text-body-sm">{DECLINED_GUIDE}</p>
          )}
          {(proposal.last_decision || !NO_BODY.includes(proposal.status)) && (
            <div className="flex items-center justify-between gap-space-sm flex-wrap">
              {proposal.last_decision ? <LastDecision d={proposal.last_decision} /> : <span />}
              {!NO_BODY.includes(proposal.status) && (
                <Link to={proposalPath(proposal.proposal_id)} className={btnClass('soft')}>
                  <Icon name="account_tree" size={16} /><span>관계 그래프로 보기</span>
                </Link>
              )}
            </div>
          )}
          {proposal.reason && <p className="font-body-sm text-body-sm text-on-surface">{proposal.reason}</p>}
          <Contents p={proposal} />
          {proposal.check && (
            <div className="flex flex-col gap-space-xs">
              <CheckList title="검사 오류" items={proposal.check.errors} tone="err" />
              <CheckList title="검사 경고" items={proposal.check.warnings} tone="review" />
              {proposal.check.impacts.length > 0 && (
                <ul className="flex flex-col gap-0.5 font-label-sm text-label-sm text-on-surface-variant">
                  {proposal.check.impacts.map((t, n) => <li key={`${n}-${t}`}>영향: {t}</li>)}
                </ul>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
