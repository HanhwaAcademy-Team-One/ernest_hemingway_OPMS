import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { approveDraft, getDraft, rejectDraft, updateDraft } from '../api/client.js';
import { Button, ErrorBanner, Icon, Modal, btnClass, useToast } from '../components/ui.jsx';

const REVIEWER = '구보회';
const SAVE_DELAY_MS = 500;
const REJECT_REASONS = [
  ['DUPLICATE', '기존 등록 제품과 중복'],
  ['LOW_QUALITY', '문서 품질이 낮아 추출 불가'],
  ['NOT_PRODUCT', '제품 문서가 아님'],
  ['OTHER', '기타']
];
const SHORT = { REQUIRED_MISSING: '필수값 누락', INVALID_UNIT: '단위 오류', NOT_A_NUMBER: '숫자 아님' };
const lineNo = (id) => `L-${String(Number(id.slice(1)) + 1).padStart(2, '0')}`;

function ConfidenceChip({ value }) {
  if (value == null) return <span className="px-1.5 py-0.5 rounded bg-surface-container font-tabular-data text-label-sm text-outline">-</span>;
  const pct = Math.round(value * 100);
  const cls = pct >= 90 ? 'bg-status-ok-soft text-status-ok' : 'bg-status-review-soft text-status-review';
  return <span className={`px-1.5 py-0.5 rounded font-tabular-data text-label-sm font-medium ${cls}`}>{pct}%</span>;
}

export default function ReviewPage() {
  const { draftId } = useParams();
  const navigate = useNavigate();
  const toast = useToast();
  const [draft, setDraft] = useState(null);
  const [values, setValues] = useState({});
  const [pending, setPending] = useState({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [hover, setHover] = useState(null);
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
      setDraft(await updateDraft(draftId, patch));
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

  if (error && !draft) return <div className="flex flex-col gap-space-lg"><ErrorBanner error={error} /><Link to="/review" className={btnClass()}>검토 대기 목록</Link></div>;
  if (!draft) return <p className="text-on-surface-variant">불러오는 중…</p>;
  if (draft.status !== 'review')
    return (
      <div className="p-space-lg rounded-lg bg-status-ok-soft text-status-ok flex items-center justify-between gap-space-md">
        <span className="font-body-md-bold">이미 처리된 초안입니다.</span>
        <Link to="/documents" className={btnClass()}>처리 현황 보기</Link>
      </div>
    );

  const errorsByKey = Object.fromEntries(draft.validation.errors.map((e) => [e.attribute, e]));
  const labelOf = (key) => draft.attributes.find((a) => a.key === key)?.label;
  const dup = draft.duplicates[0];
  const dirty = Object.keys(pending).length > 0 || saving;
  const errorLines = new Set(draft.attributes.filter((a) => errorsByKey[a.key]).map((a) => a.source_line_id));
  const blockers = [
    ...draft.validation.errors.map((e) => ({ tone: 'bg-status-err', title: labelOf(e.attribute), text: e.message, key: e.attribute })),
    ...(dup && !draft.duplicate_decision ? [{ tone: 'bg-status-review', title: '중복 판정', text: `기존 제품 ${dup.name}과 유사도 ${Math.round(dup.similarity * 100)}%`, key: 'dup' }] : []),
    ...(draft.duplicate_decision === 'same' ? [{ tone: 'bg-status-review', title: '중복 판정', text: '같은 제품으로 판단함. 반려로 처리하세요', key: 'same' }] : [])
  ];
  const pages = [...new Set(draft.source.lines.map((l) => l.page))];
  const okCount = draft.attributes.length - draft.validation.errors.length;

  const focusFirstError = () => {
    const first = draft.validation.errors[0];
    if (first) document.getElementById(`v-${first.attribute}`)?.focus();
    else document.getElementById('dup-separate')?.focus();
  };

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
    <div className="flex flex-col w-full gap-space-lg pb-16">
      <header className="flex flex-wrap items-center justify-between gap-space-md p-space-md rounded-lg bg-surface-container-lowest shadow-sm">
        <div className="flex items-center gap-space-md min-w-0">
          <span className="inline-flex items-center px-space-sm py-0.5 rounded bg-primary text-on-primary font-label-md text-label-md font-semibold tracking-wider whitespace-nowrap">S-03 검토</span>
          <div className="flex flex-col min-w-0">
            <div className="flex items-center gap-space-xs text-on-surface font-body-md-bold text-body-md-bold min-w-0">
              <span className="font-tabular-data text-primary">{draft.document_id}</span>
              <span className="text-outline">·</span>
              <span className="truncate">{draft.source.file_name}</span>
            </div>
            <div className="flex items-center gap-space-xs text-on-surface-variant font-label-sm text-label-sm flex-wrap">
              <Icon name="account_tree" size={14} />
              {draft.ontology_class.path.map((p, i, arr) => (
                <span key={p} className={i === arr.length - 1 ? 'text-on-surface font-medium' : ''}>{p}{i < arr.length - 1 && <span className="ml-space-xs">›</span>}</span>
              ))}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-space-md ml-auto flex-wrap">
          <div className="hidden sm:flex items-center gap-1.5 px-space-sm py-1 rounded bg-slate-sunk text-on-surface-variant font-label-sm text-label-sm">
            <span className={`w-2 h-2 rounded-full ${dirty ? 'bg-status-proc animate-pulse' : 'bg-status-ok'}`} />
            <span>{dirty ? '저장하고 다시 검증하는 중…' : '수정 내용은 자동 저장됩니다'}</span>
          </div>
          <Button variant="danger" icon="cancel" onClick={() => setModal('reject')}>반려</Button>
          <Button variant="primary" icon="task_alt" disabled={!draft.can_approve || dirty} onClick={() => setModal('approve')}
            title={draft.can_approve ? '' : '확인할 항목을 먼저 해결하세요'}>승인 및 등록</Button>
        </div>
      </header>

      <ErrorBanner error={error} />

      {blockers.length > 0 ? (
        <section className="p-space-md rounded-lg bg-status-review-soft text-on-surface shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-space-md">
          <div className="flex items-start gap-space-md">
            <div className="w-8 h-8 rounded-full bg-status-review/20 flex items-center justify-center shrink-0 mt-0.5"><Icon name="warning" className="text-status-review" size={20} /></div>
            <div className="flex flex-col gap-0.5">
              <span className="font-body-md-bold text-body-md-bold text-status-review">승인 전에 확인할 항목 {blockers.length}건</span>
              <div className="flex flex-wrap items-center gap-x-space-md gap-y-1 font-body-sm text-body-sm text-on-surface">
                {blockers.map((b, i) => (
                  <span key={b.key} className="flex items-center gap-1">
                    <span className={`w-1.5 h-1.5 rounded-full ${b.tone}`} />
                    <strong>{i + 1}. {b.title}</strong>: {b.text}
                  </span>
                ))}
              </div>
            </div>
          </div>
          <button type="button" onClick={focusFirstError}
            className="self-end md:self-center shrink-0 px-space-md py-1 rounded bg-surface-container-lowest text-status-review font-label-md text-label-md hover:bg-surface-container transition-colors shadow-sm">
            확인할 위치로 이동
          </button>
        </section>
      ) : (
        <section className="p-space-md rounded-lg bg-status-ok-soft text-status-ok shadow-sm flex items-center gap-space-sm">
          <Icon name="check_circle" size={20} /><span className="font-body-md-bold text-body-md-bold">모든 검증을 통과했습니다. 승인할 수 있습니다.</span>
        </section>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-space-lg items-start">
        <div className="lg:col-span-5 flex flex-col gap-space-sm">
          <div className="flex items-center justify-between px-space-sm">
            <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
              <Icon name="document_scanner" className="text-primary" /><span>원문 (파싱 결과)</span>
            </div>
            <span className="px-1.5 py-0.5 rounded bg-surface-container font-label-sm text-label-sm text-on-surface-variant">총 {pages.length}페이지</span>
          </div>
          <div className="rounded-xl bg-slate-sunk p-space-md flex flex-col gap-space-md shadow-sm max-h-[780px] overflow-y-auto border-[1.5px] border-dashed border-slate-line">
            {pages.map((pg) => {
              const lines = draft.source.lines.filter((l) => l.page === pg);
              return (
                <article key={pg} className="p-space-md rounded-lg bg-surface-container-lowest shadow-sm flex flex-col gap-space-sm">
                  <header className="flex items-center justify-between pb-space-xs border-b border-surface-container">
                    <span className="font-label-sm text-label-sm text-on-surface-variant uppercase tracking-wider font-semibold">PAGE {String(pg).padStart(2, '0')}</span>
                    <span className="font-label-sm text-label-sm text-outline">{lineNo(lines[0].line_id)} - {lineNo(lines[lines.length - 1].line_id)}</span>
                  </header>
                  <div className="flex flex-col font-label-md text-label-md text-on-surface leading-relaxed gap-1">
                    {lines.map((l) => {
                      const isHover = hover === l.line_id;
                      const isErr = !hover && errorLines.has(l.line_id);
                      return (
                        <div key={l.line_id} onMouseEnter={() => setHover(l.line_id)} onMouseLeave={() => setHover(null)}
                          className={`p-1.5 rounded transition-colors flex items-baseline gap-space-sm ${isHover ? 'bg-doc-highlight text-slate-ink' : isErr ? 'bg-doc-highlight/70 text-slate-ink' : 'hover:bg-surface-container'}`}>
                          <span className={`font-tabular-data text-[10px] w-7 shrink-0 ${isErr ? 'text-status-review font-bold' : 'text-outline'}`}>{lineNo(l.line_id)}</span>
                          <div className="flex flex-col gap-0.5">
                            <span className="break-words">{l.text}</span>
                            {isErr && <span className="font-body-sm text-body-sm text-status-review font-medium">※ 검증 오류가 있는 속성의 근거 위치입니다</span>}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </article>
              );
            })}
          </div>
        </div>

        <div className="lg:col-span-7 flex flex-col gap-space-lg min-w-0">
          <div className="flex flex-col gap-space-sm">
            <div className="flex items-center justify-between px-space-sm flex-wrap gap-space-xs">
              <div className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
                <Icon name="table_chart" className="text-primary" /><span>추출 속성 검증</span>
              </div>
              <span className="font-label-sm text-label-sm text-on-surface-variant">
                {draft.attributes.length}개 속성 ({okCount} 통과 / {draft.validation.errors.length} 오류)
              </span>
            </div>
            <div className="rounded-xl bg-surface-container-lowest shadow-sm overflow-x-auto">
              <div className="min-w-[600px]">
                <div className="grid grid-cols-12 bg-slate-sunk px-space-md py-space-sm font-label-sm text-label-sm text-on-surface-variant font-semibold">
                  <div className="col-span-3">속성명 / 키</div>
                  <div className="col-span-5">추출값 및 단위</div>
                  <div className="col-span-2 text-center">신뢰도</div>
                  <div className="col-span-2 text-right">검증</div>
                </div>
                <div className="flex flex-col divide-y divide-surface-container font-body-md text-body-md">
                  {draft.attributes.map((a) => {
                    const err = errorsByKey[a.key];
                    const checking = a.key in pending || saving;
                    const numeric = a.unit !== null;
                    return (
                      <div key={a.key} onMouseEnter={() => setHover(a.source_line_id)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(a.source_line_id)}
                        className={`grid grid-cols-12 items-center px-space-md py-2 transition-colors ${err ? 'bg-status-err-soft/40' : 'hover:bg-surface'}`}>
                        <div className="col-span-3 flex flex-col min-w-0">
                          <span className={`font-body-md-bold text-body-md-bold flex items-center gap-0.5 ${err ? 'text-status-err' : ''}`}>
                            {a.label}{a.required && <span className="text-status-err font-bold">*</span>}
                          </span>
                          <span className={`font-label-sm text-label-sm truncate ${err ? 'text-status-err/70' : 'text-outline'}`}>{a.key}</span>
                        </div>
                        <div className="col-span-5 pr-space-sm flex items-center gap-1.5">
                          <input id={`v-${a.key}`} aria-label={`${a.label} 값`} value={values[a.key]?.value ?? ''}
                            onChange={(e) => edit(a.key, 'value', e.target.value)}
                            placeholder={a.required ? '입력 필수' : ''}
                            className={`w-full h-8 px-2 rounded border-0 shadow-sm focus:outline-none focus:ring-2 focus:ring-primary ${numeric ? 'font-tabular-data text-label-md text-right' : 'font-body-md text-body-md'} ${err && err.code !== 'INVALID_UNIT' ? 'bg-surface-container-lowest ring-[1.5px] ring-status-err text-status-err placeholder:text-status-err/50' : 'bg-surface text-on-surface focus:bg-surface-container-lowest'}`} />
                          {numeric && (
                            <input id={`u-${a.key}`} aria-label={`${a.label} 단위`} value={values[a.key]?.unit ?? ''}
                              onChange={(e) => edit(a.key, 'unit', e.target.value)}
                              className={`w-16 h-8 px-2 rounded border-0 font-label-sm text-label-sm text-center shrink-0 focus:outline-none focus:ring-2 focus:ring-primary ${err?.code === 'INVALID_UNIT' ? 'bg-surface-container-lowest ring-[1.5px] ring-status-err text-status-err' : 'bg-slate-sunk text-on-surface-variant'}`} />
                          )}
                        </div>
                        <div className="col-span-2 text-center"><ConfidenceChip value={a.confidence} /></div>
                        <div className={`col-span-2 flex items-center justify-end gap-1 font-label-md text-label-md text-right ${checking ? 'text-outline' : err ? 'text-status-err font-semibold' : 'text-status-ok'}`}>
                          <Icon name={checking ? 'progress_activity' : err ? 'error' : 'check_circle'} size={16} className={checking ? 'animate-spin' : ''} />
                          <span title={err?.message}>{checking ? '확인 중' : err ? SHORT[err.code] || err.message : '통과'}</span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>

          {dup && (
            <section className="rounded-xl bg-surface-container-lowest p-space-md shadow-sm flex flex-col gap-space-md">
              <div className="flex items-center justify-between gap-space-sm flex-wrap">
                <div className="flex items-center gap-space-sm">
                  <span className="w-7 h-7 rounded-full bg-status-review/15 flex items-center justify-center text-status-review"><Icon name="find_replace" /></span>
                  <div className="flex flex-col">
                    <span className="font-body-md-bold text-body-md-bold text-on-surface">중복 후보 {draft.duplicates.length}건</span>
                    <span className="font-label-sm text-label-sm text-on-surface-variant">기존 등록 제품과 유사도 {Math.round(dup.similarity * 100)}%</span>
                  </div>
                </div>
                <span className="px-2 py-0.5 rounded bg-status-review-soft text-status-review font-label-sm text-label-sm font-bold">{Math.round(dup.similarity * 100)}% SIMILARITY</span>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-space-md">
                {[['현재 문서 추출본 (신규)', draft.document_id, 'draft', 'bg-surface-container-low', 'text-primary'],
                  ['기존 등록 제품', dup.product_id, 'existing', 'bg-slate-sunk', 'text-secondary']].map(([title, id, side, bg, tone]) => (
                  <div key={side} className={`p-space-md rounded-lg flex flex-col gap-space-xs ${bg}`}>
                    <div className="flex items-center justify-between">
                      <span className={`font-label-sm text-label-sm font-bold ${side === 'draft' ? 'text-primary' : 'text-on-surface-variant'}`}>{title}</span>
                      {side === 'existing'
                        ? <Link to={`/products/${id}`} className="font-label-sm text-label-sm font-tabular-data text-secondary underline">{id}</Link>
                        : <span className="font-label-sm text-label-sm text-outline">{id}</span>}
                    </div>
                    <div className="flex flex-col gap-1 mt-space-xs font-label-md text-label-md text-on-surface">
                      {dup.diff.map((r, i) => (
                        <div key={r.key} className={`flex justify-between py-0.5 ${i < dup.diff.length - 1 ? 'border-b border-surface-container' : ''}`}>
                          <span className="text-on-surface-variant">{r.label}</span>
                          <span className={`font-tabular-data ${r.draft !== r.existing ? `font-semibold ${tone}` : ''}`}>{r[side]}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <div className="flex flex-col sm:flex-row items-stretch gap-space-md pt-space-xs">
                {[['separate', '다른 제품이다 (새로 등록)', '사양 차이를 확인했고 새 제품으로 등록합니다', 'accent-primary'],
                  ['same', '같은 제품이다 (등록 취소)', '등록하지 않고 반려로 처리합니다', 'accent-status-review']].map(([v, title, desc, accent]) => (
                  <label key={v} className={`flex-1 flex items-center gap-space-sm p-space-sm rounded-lg cursor-pointer transition-colors ${draft.duplicate_decision === v ? 'bg-surface-container ring-[1.5px] ring-primary' : 'bg-surface hover:bg-surface-container'}`}>
                    <input type="radio" id={`dup-${v}`} name="dup-decision" value={v} checked={draft.duplicate_decision === v}
                      onChange={() => { setDraft((d) => ({ ...d, duplicate_decision: v })); save({ duplicate_decision: v }); }}
                      className={`w-4 h-4 cursor-pointer ${accent}`} />
                    <div className="flex flex-col">
                      <span className="font-body-md-bold text-body-md-bold text-on-surface">{title}</span>
                      <span className="font-label-sm text-label-sm text-on-surface-variant">{desc}</span>
                    </div>
                  </label>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>

      {modal === 'approve' && (
        <Modal icon="verified" title="제품 등록 확정" onClose={() => setModal(null)}
          footer={<>
            <Button onClick={() => setModal(null)}>취소</Button>
            <Button variant="primary" onClick={approve}>최종 승인 및 등록</Button>
          </>}>
          <p className="font-body-md text-body-md text-on-surface-variant leading-relaxed">
            <strong>{values.modelNumber?.value}</strong> 제품을 등록합니다. 등록하면 제품 목록에 추가되고 이 문서는 "등록 완료"로 바뀝니다.
          </p>
          <div className="p-space-sm rounded bg-slate-sunk font-label-md text-label-md flex flex-col gap-1">
            <div className="flex justify-between gap-space-sm"><span className="text-on-surface-variant">제품명</span><span className="text-right">{values.name?.value}</span></div>
            <div className="flex justify-between gap-space-sm"><span className="text-on-surface-variant">속성 · BOM</span><span>{draft.attributes.length}개 · {draft.bom.length}종</span></div>
            <div className="flex justify-between gap-space-sm"><span className="text-on-surface-variant">제품 ID</span><span className="text-primary font-bold">등록 시 발급</span></div>
          </div>
        </Modal>
      )}
      {modal === 'reject' && (
        <RejectModal defaultReason={draft.duplicate_decision === 'same' ? 'DUPLICATE' : 'LOW_QUALITY'} onClose={() => setModal(null)} onSubmit={reject} />
      )}
    </div>
  );
}

function RejectModal({ defaultReason, onClose, onSubmit }) {
  const [reason, setReason] = useState(defaultReason);
  const [memo, setMemo] = useState('');
  return (
    <Modal icon="report_problem" iconClass="text-status-err" title="문서 반려" onClose={onClose}
      footer={<>
        <Button onClick={onClose}>취소</Button>
        <button type="button" onClick={() => onSubmit(reason, memo)}
          className="px-space-lg h-8 rounded bg-status-err text-on-error font-body-md-bold text-body-md-bold hover:bg-status-err/90 shadow-sm transition-all">반려 확정</button>
      </>}>
      <p className="font-body-md text-body-md text-on-surface-variant">반려 사유를 고르고, 필요하면 메모를 남기세요.</p>
      <div className="flex flex-col gap-space-xs">
        <label htmlFor="reject-reason" className="font-label-sm text-label-sm text-on-surface font-medium">반려 사유</label>
        <select id="reject-reason" value={reason} onChange={(e) => setReason(e.target.value)}
          className="h-8 px-2 rounded border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm focus:outline-none focus:ring-2 focus:ring-primary">
          {REJECT_REASONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <textarea id="reject-memo" rows={3} value={memo} onChange={(e) => setMemo(e.target.value)} placeholder="메모 (선택)"
          className="p-2 rounded border-0 bg-surface font-body-sm text-body-sm text-on-surface shadow-sm mt-1 focus:outline-none focus:ring-2 focus:ring-primary" />
      </div>
    </Modal>
  );
}
