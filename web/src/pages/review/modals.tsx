import { useState } from 'react';
import type { DraftView } from '../../contract.gen';
import { Button, Modal } from '../../components/ui';
import { COMMENT_MAX_LEN, REJECT_REASONS, type Choice, type RejectReason } from './types';

/** 메모 칸. 길이 상한은 계약 COMMENT_MAX_LEN(maxLength는 UTF-16 단위라 서버의 문자 수 상한보다 엄격하다)이고 남은 글자 수를 보인다.
 *  금지 문자는 서버(422)가 판정하고 화면은 그 메시지를 보인다(CR-004 D19) */
function CommentField({ label, rows, value, onChange }: { label: string; rows: number; value: string; onChange: (v: string) => void }) {
  return (
    <div className="flex flex-col gap-0.5">
      <textarea aria-label={label} rows={rows} value={value} maxLength={COMMENT_MAX_LEN} onChange={(e) => onChange(e.target.value)} placeholder="메모 (선택)"
        className="p-2 rounded-xl border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary" />
      <span className="self-end font-label-sm text-label-sm text-outline font-tabular-data">{COMMENT_MAX_LEN - value.length}자 남음</span>
    </div>
  );
}

interface ApproveProps {
  draft: DraftView;
  choice: Choice;
  busy: boolean;
  /** 협력사·단가: 체크한 확인(문서의 협력사 확인·단가 변경 허용)을 승인 전에 다시 보인다. 판단이 아니라 화면 입력의 요약이다 */
  notes?: string[];
  onClose: () => void;
  onSubmit: (opts: { confirmDocSupplierPartNo: boolean; comment: string }) => void;
}

export function ApproveModal({ draft, choice, busy, notes = [], onClose, onSubmit }: ApproveProps) {
  const [confirmDoc, setConfirmDoc] = useState(false);
  const [comment, setComment] = useState('');
  const target = choice.kind === 'link' ? draft.duplicates.find((d) => d.part_no === choice.partNo) : undefined;
  const docSourced = target?.supplier_part_source === 'document';
  return (
    <Modal icon="verified" title={choice.kind === 'link' ? '기존 품번에 연결 승인' : '신규 품번 등록 승인'} onClose={onClose}
      footer={<>
        <Button onClick={onClose} disabled={busy}>취소</Button>
        <Button variant="primary" disabled={busy} onClick={() => onSubmit({ confirmDocSupplierPartNo: confirmDoc, comment })}>
          {busy ? '처리 중…' : '최종 승인'}
        </Button>
      </>}>
      <p className="font-body-md text-body-md text-on-surface-variant leading-relaxed">
        {choice.kind === 'link'
          ? <>이 문서를 <strong>{choice.partNo}</strong>에 연결합니다. 기존 품번의 값은 바뀌지 않고 문서 연결만 추가됩니다.</>
          : <>신규 품번을 발급해 등록합니다. 등록 직전에 중복을 다시 확인하며, 그 사이 같은 부품이 등록됐으면 검토로 되돌아옵니다.</>}
      </p>
      <div className="p-space-sm rounded-xl bg-slate-sunk font-label-md text-label-md flex flex-col gap-1">
        <div className="flex justify-between gap-space-sm"><span className="text-on-surface-variant">검토 건</span><span>{draft.review_no} · 라운드 {draft.review_round}</span></div>
        <div className="flex justify-between gap-space-sm"><span className="text-on-surface-variant">분류</span><span>{draft.class.label ?? '-'}</span></div>
        <div className="flex justify-between gap-space-sm"><span className="text-on-surface-variant">품번</span>
          <span className="text-primary font-bold whitespace-nowrap">{choice.kind === 'link' ? choice.partNo : '등록 시 발급'}</span></div>
      </div>
      {notes.length > 0 && (
        <ul aria-label="협력사·단가 확인" className="list-disc pl-space-lg font-body-sm text-body-sm text-on-surface">
          {notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
      {docSourced && (
        <label className="flex items-start gap-space-xs font-body-sm text-body-sm text-on-surface">
          <input type="checkbox" aria-label="문서의 협력사 품번을 마스터에 저장" checked={confirmDoc} onChange={(e) => setConfirmDoc(e.target.checked)} className="w-4 h-4 mt-0.5 accent-primary" />
          <span>문서에서 읽은 협력사 품번을 확인했고 마스터에 저장합니다. 체크하지 않으면 연결만 하고 협력사 품번은 저장하지 않습니다.</span>
        </label>
      )}
      <CommentField label="승인 메모" rows={2} value={comment} onChange={setComment} />
    </Modal>
  );
}

export function RejectModal({ defaultReason, busy, onClose, onSubmit }:
  { defaultReason: RejectReason; busy: boolean; onClose: () => void; onSubmit: (reason: RejectReason, comment: string) => void }) {
  const [reason, setReason] = useState<RejectReason>(defaultReason);
  const [comment, setComment] = useState('');
  return (
    <Modal icon="report_problem" iconClass="text-status-err" title="문서 반려" onClose={onClose}
      footer={<>
        <Button onClick={onClose} disabled={busy}>취소</Button>
        <button type="button" disabled={busy} onClick={() => onSubmit(reason, comment)}
          className="px-space-lg h-8 rounded-xl bg-status-err text-on-error font-body-md-bold text-body-md-bold hover:bg-status-err/90 shadow-sm transition-all disabled:opacity-40">반려 확정</button>
      </>}>
      <p className="font-body-md text-body-md text-on-surface-variant">반려 사유를 고르고, 필요하면 메모를 남기세요. 저장만 하고 반영하지 않은 수정은 기록으로 남고 버려집니다.</p>
      <div className="flex flex-col gap-space-xs">
        <label htmlFor="reject-reason" className="font-label-sm text-label-sm text-on-surface font-medium">반려 사유</label>
        <select id="reject-reason" value={reason} onChange={(e) => setReason(e.target.value as RejectReason)}
          className="h-8 px-2 rounded-xl border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary">
          {REJECT_REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <div className="mt-1"><CommentField label="반려 메모" rows={3} value={comment} onChange={setComment} /></div>
      </div>
    </Modal>
  );
}
