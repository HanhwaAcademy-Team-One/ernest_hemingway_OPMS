import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { approveDraft, getDraft, rejectDraft, updateDraft } from '../api/client.js';
import { ErrorBanner, Modal, ScreenHeader, useToast } from '../components/ui.jsx';

const REVIEWER = '구보회';
const SAVE_DELAY_MS = 500;
const REJECT_REASONS = [
  ['DUPLICATE', '기존 제품과 중복'],
  ['LOW_QUALITY', '문서 품질이 낮아 추출 불가'],
  ['NOT_PRODUCT', '제품 문서가 아님'],
  ['OTHER', '기타']
];

export default function ReviewPage() {
  const { draftId } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [draft, setDraft] = useState(null);
  const [values, setValues] = useState({});
  const [pending, setPending] = useState({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [hl, setHl] = useState(null);
  const [modal, setModal] = useState(null);
  const timer = useRef();

  useEffect(() => {
    getDraft(draftId).then((d) => { // A-04
      setDraft(d);
      setValues(Object.fromEntries(d.attributes.map((a) => [a.key, { value: a.value ?? '', unit: a.unit ?? '' }])));
    }, setError);
  }, [draftId]);

  // 값을 고치면 잠시 뒤 바뀐 속성만 저장하고, 서버가 다시 검증한 결과를 받는다. (A-05)
  const save = useCallback(async (patch) => {
    setSaving(true);
    try {
      const d = await updateDraft(draftId, patch);
      setDraft(d);
      setError(null);
    } catch (e) {
      setError(e);
    } finally {
      setSaving(false);
    }
  }, [draftId]);

  useEffect(() => {
    if (!Object.keys(pending).length) return;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      const attributes = Object.entries(pending).map(([key, change]) => ({ key, ...change }));
      setPending({});
      save({ attributes });
    }, SAVE_DELAY_MS);
    return () => clearTimeout(timer.current);
  }, [pending, save]);

  const edit = (key, field, v) => {
    setValues((prev) => ({ ...prev, [key]: { ...prev[key], [field]: v } }));
    setPending((prev) => ({ ...prev, [key]: { ...prev[key], [field]: v } }));
  };

  if (error && !draft) return <><ScreenHeader id="S-03" title="검토" /><ErrorBanner error={error} /></>;
  if (!draft) return <p className="hint">불러오는 중…</p>;
  if (draft.status !== 'review')
    return <><ScreenHeader id="S-03" title="검토" /><div className="banner ok">이미 처리된 초안입니다. <Link className="btn link" to="/documents">처리 현황 보기</Link></div></>;

  const errorsByKey = Object.fromEntries(draft.validation.errors.map((e) => [e.attribute, e]));
  const dup = draft.duplicates[0];
  const dirty = Object.keys(pending).length > 0 || saving;
  const blockers = [
    ...draft.validation.errors.map((e) => `${draft.attributes.find((a) => a.key === e.attribute)?.label}: ${e.message}`),
    ...(dup && !draft.duplicate_decision ? ['중복 후보에 대한 판단이 필요합니다'] : []),
    ...(draft.duplicate_decision === 'same' ? ['기존 제품과 같은 제품으로 판단함 → 반려로 처리하세요'] : [])
  ];

  async function approve() {
    try {
      const r = await approveDraft(draftId, REVIEWER); // A-06
      toast(`${r.product_id}로 등록했습니다`);
      navigate(`/products/${r.product_id}`);
    } catch (e) {
      setModal(null);
      setError(e);
    }
  }

  async function reject(reason, memo) {
    try {
      await rejectDraft(draftId, { reason, memo, reviewer: REVIEWER }); // A-07
      toast(`${draft.document_id}를 반려했습니다`);
      navigate('/documents');
    } catch (e) {
      setModal(null);
      setError(e);
    }
  }

  return (
    <>
      <ScreenHeader id="S-03" title="검토" sub={`${draft.document_id} · ${draft.source.file_name} · ${draft.ontology_class.path.join(' › ')}`}>
        <span className="hint">{dirty ? '저장하고 다시 검증하는 중…' : '수정 내용은 자동 저장됩니다'}</span>
        <button type="button" className="btn danger" onClick={() => setModal('reject')}>반려</button>
        <button type="button" className="btn primary" disabled={!draft.can_approve || dirty} onClick={() => setModal('approve')}
          title={draft.can_approve ? '' : '확인할 항목을 먼저 해결하세요'}>승인</button>
      </ScreenHeader>

      <ErrorBanner error={error} />
      {blockers.length > 0 ? (
        <div className={`banner ${draft.validation.errors.length ? 'err' : 'warn'}`}>
          <strong>승인 전에 확인할 것 {blockers.length}건</strong>
          <ul>{blockers.map((b) => <li key={b}>{b}</li>)}</ul>
        </div>
      ) : (
        <div className="banner ok">모든 검증을 통과했습니다. 승인할 수 있습니다.</div>
      )}

      <div className="review">
        <div className="src" aria-label="원문">
          <div className="eyebrow">원문 (파싱 결과)</div>
          {draft.source.lines.map((l) => (
            <p key={l.line_id} className={hl === l.line_id ? 'hl' : ''}><span className="pg">{l.page}쪽</span> {l.text}</p>
          ))}
          <p className="hint">속성 행에 마우스를 올리거나 값을 누르면 원문 위치가 강조됩니다.</p>
        </div>

        <div className="stack">
          <div className="box">
            <div className="tbl-wrap">
              <table>
                <thead><tr><th>속성</th><th>값</th><th>단위</th><th>온톨로지 속성</th><th>신뢰도</th><th>검증</th></tr></thead>
                <tbody>
                  {draft.attributes.map((a) => {
                    const err = errorsByKey[a.key];
                    const checking = a.key in pending || saving;
                    return (
                      <tr key={a.key} onMouseEnter={() => setHl(a.source_line_id)} onMouseLeave={() => setHl(null)} onFocus={() => setHl(a.source_line_id)}>
                        <td className="lb">{a.label}{a.required && <span className="st-err" title="필수"> *</span>}</td>
                        <td><input className={`fin ${err ? 'bad' : ''}`} id={`v-${a.key}`} aria-label={`${a.label} 값`}
                          value={values[a.key]?.value ?? ''} onChange={(e) => edit(a.key, 'value', e.target.value)} /></td>
                        <td>{a.unit !== null
                          ? <input className={`fin u ${err?.code === 'INVALID_UNIT' ? 'bad' : ''}`} id={`u-${a.key}`} aria-label={`${a.label} 단위`}
                              value={values[a.key]?.unit ?? ''} onChange={(e) => edit(a.key, 'unit', e.target.value)} />
                          : <span className="hint">-</span>}</td>
                        <td className="map">{a.key}</td>
                        <td className="tnum hint">{a.confidence == null ? '-' : `${Math.round(a.confidence * 100)}%`}</td>
                        <td className={`st ${checking ? 'hint' : err ? 'st-err' : 'st-ok'}`}>{checking ? '확인 중' : err ? err.message : '통과'}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {dup && (
            <div className="dup">
              <div><strong>중복 후보 {draft.duplicates.length}건</strong> <span className="hint">· 기존 등록 제품과 유사도 {Math.round(dup.similarity * 100)}%</span></div>
              <div className="cmp">
                <div>
                  <div className="eyebrow">이번 문서</div>
                  {dup.diff.map((r) => <div key={r.key}>{r.label}: <span className={r.draft !== r.existing ? 'diff' : ''}>{r.draft}</span></div>)}
                </div>
                <div>
                  <div className="eyebrow">{dup.product_id} (등록됨)</div>
                  {dup.diff.map((r) => <div key={r.key}>{r.label}: <span className={r.draft !== r.existing ? 'diff' : ''}>{r.existing}</span></div>)}
                  <Link className="btn link" to={`/products/${dup.product_id}`}>기존 제품 열기</Link>
                </div>
              </div>
              {[['separate', '다른 제품이다. 새로 등록한다.'], ['same', '같은 제품이다. 등록하지 않는다 (반려).']].map(([v, label]) => (
                <label key={v} className="radio">
                  <input type="radio" name="dup" value={v} checked={draft.duplicate_decision === v}
                    onChange={() => { setDraft((d) => ({ ...d, duplicate_decision: v })); save({ duplicate_decision: v }); }} />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          )}
        </div>
      </div>

      {modal === 'approve' && (
        <Modal title="이 제품을 등록할까요?" onClose={() => setModal(null)}>
          <div className="hint">{values.name?.value} · {values.modelNumber?.value} · 속성 {draft.attributes.length}개 · BOM {draft.bom.length}종</div>
          <div>등록하면 제품 목록에 추가되고, 이 문서는 "등록 완료"로 바뀝니다.</div>
          <div className="btns">
            <button type="button" className="btn primary" onClick={approve}>등록</button>
            <button type="button" className="btn" onClick={() => setModal(null)}>취소</button>
          </div>
        </Modal>
      )}
      {modal === 'reject' && (
        <RejectModal defaultReason={draft.duplicate_decision === 'same' ? 'DUPLICATE' : 'LOW_QUALITY'} onClose={() => setModal(null)} onSubmit={reject} />
      )}
    </>
  );
}

function RejectModal({ defaultReason, onClose, onSubmit }) {
  const [reason, setReason] = useState(defaultReason);
  const [memo, setMemo] = useState('');
  return (
    <Modal title="반려 사유를 남겨 주세요" onClose={onClose}>
      <select id="reject-reason" aria-label="반려 사유" value={reason} onChange={(e) => setReason(e.target.value)}>
        {REJECT_REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <textarea id="reject-memo" rows={3} placeholder="메모 (선택)" value={memo} onChange={(e) => setMemo(e.target.value)} />
      <div className="btns">
        <button type="button" className="btn danger" onClick={() => onSubmit(reason, memo)}>반려</button>
        <button type="button" className="btn" onClick={onClose}>취소</button>
      </div>
    </Modal>
  );
}
