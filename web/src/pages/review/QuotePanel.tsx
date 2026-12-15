// 검토 화면의 '협력사·단가' 패널(KAN-supplier-price 8절). 서버 값(quote)을 그리기만 한다.
// 협력사가 마스터와 일치하는지·확인이 필요한지·단가 변경을 허용할 수 있는지는 서버가 정한 값(supplier.matched, can_confirm_supplier,
// can_accept_price_change)만 본다. 화면은 합산·환산·검증·비교를 하지 않는다: 통화가 달라도 기존 단가와 이번 단가를 각자 통화로 따로 보인다.
// 문서에서 읽은 협력사 이름·원문 구절은 신뢰할 수 없는 입력이라 React 텍스트 노드로만 그린다.
// 고친 값은 quote_edits로만 보낸다(검증은 서버가 한다). PropertyTable은 속성 전용이라 쓰지 않는다.
import type { QuoteValueView, QuoteView } from '../../contract.gen';
import { Icon } from '../../components/ui';

const STATUS: Record<QuoteValueView['status'], [icon: string, cls: string, text: string]> = {
  ok: ['check_circle', 'text-status-ok', '통과'],
  warning: ['warning', 'text-status-review', '경고'],
  error: ['error', 'text-status-err font-semibold', '오류']
};

/** 입력 칸의 기본값(서버 값). 숫자로 못 읽은 값은 원문을 보여 고치게 하고, 개념(통화)은 코드 또는 빈 칸이다 */
export function quoteBaseline(v: QuoteValueView): string {
  if (v.value !== null) return v.value;
  return v.datatype === 'concept' ? '' : (v.raw_value ?? '');
}

const SOURCE_LABEL = { input: '업로드에서 지정', document: '문서에서 읽음' } as const;

interface Props {
  quote: QuoteView;
  values: Record<string, string>;
  typingKeys: string[];
  editable: boolean;
  confirmSupplier: boolean;
  acceptPriceChange: boolean;
  disabled: boolean;
  onChange: (key: string, value: string) => void;
  onConfirmSupplier: (checked: boolean) => void;
  onAcceptPriceChange: (checked: boolean) => void;
  onHover: (blockId: string | null) => void;
}

function Money({ price, currency, label }: { price: string; currency: string; label: string }) {
  return (
    <div className="flex items-baseline gap-space-xs">
      <span className="w-20 font-label-sm text-label-sm text-on-surface-variant">{label}</span>
      <span className="font-tabular-data text-body-md-bold text-on-surface">{price}</span>
      <span className="font-label-md text-label-md text-on-surface-variant">{currency}</span>
    </div>
  );
}

export default function QuotePanel({
  quote, values, typingKeys, editable, confirmSupplier, acceptPriceChange, disabled, onChange, onConfirmSupplier, onAcceptPriceChange, onHover
}: Props) {
  const s = quote.supplier;
  const conflict = quote.price_conflict;
  return (
    <section aria-label="협력사·단가" className="flex flex-col gap-space-sm">
      <div className="flex items-center gap-space-xs px-space-sm font-body-md-bold text-body-md-bold text-on-surface">
        <Icon name="request_quote" className="text-primary" /><span>협력사·단가</span>
      </div>
      <div className="rounded-panel bg-surface-container-lowest border border-glass-edge shadow-glass p-space-md flex flex-col gap-space-md">
        {s && (
          <div className="flex flex-col gap-space-xs" onMouseEnter={() => onHover(s.block_id)} onMouseLeave={() => onHover(null)}>
            <div className="flex items-center gap-space-xs flex-wrap">
              <span className="w-20 font-label-sm text-label-sm text-on-surface-variant">협력사</span>
              {s.code ? (
                <>
                  <span className="font-body-md-bold text-body-md-bold text-on-surface">{s.name ?? s.code}</span>
                  <span className="font-tabular-data text-label-md text-outline">{s.code}</span>
                  {s.source && <span className="px-1.5 rounded-lg bg-surface-container font-label-sm text-label-sm text-on-surface-variant">{SOURCE_LABEL[s.source]}</span>}
                </>
              ) : (
                <span className="font-body-md text-body-md text-on-surface-variant">정해지지 않음</span>
              )}
            </div>
            {s.doc_name !== null && (
              <div className="flex items-center gap-space-xs flex-wrap" title={s.raw_text ?? ''}>
                <span className="w-20 font-label-sm text-label-sm text-on-surface-variant">문서의 협력사</span>
                <bdi className="font-body-md text-body-md text-on-surface break-words">{s.doc_name}</bdi>
                <span className={`px-1.5 rounded-lg font-label-sm text-label-sm ${s.matched ? 'bg-status-ok-soft text-status-ok' : 'bg-status-review-soft text-status-review'}`}>
                  {s.matched ? '마스터와 일치' : '마스터에 없음'}
                </span>
              </div>
            )}
            {quote.can_confirm_supplier && (
              <label className="flex items-start gap-space-xs font-body-sm text-body-sm text-on-surface">
                <input type="checkbox" aria-label="문서의 협력사 확인" checked={confirmSupplier} disabled={disabled}
                  onChange={(e) => onConfirmSupplier(e.target.checked)} className="w-4 h-4 mt-0.5 accent-primary" />
                <span>
                  문서의 협력사가 <strong>{s.name ?? s.code}</strong>({s.code})임을 확인하고 이 부품의 단가를 저장합니다.
                  확인하지 않으면 단가 없이 등록합니다.
                </span>
              </label>
            )}
          </div>
        )}

        {conflict && (
          <div role="group" aria-label="단가 충돌" className="p-space-sm rounded-xl bg-status-review-soft flex flex-col gap-space-xs">
            <span className="font-body-md-bold text-body-md-bold text-status-review flex items-center gap-space-xs">
              <Icon name="compare_arrows" size={18} />같은 협력사·부품에 이미 다른 단가가 있습니다
            </span>
            <span className="font-label-sm text-label-sm text-on-surface-variant">
              협력사 {conflict.supplier} · 품번 {conflict.part_no}. 단가는 덮어쓰지 않았습니다.
            </span>
            <Money label="기존 단가" price={conflict.existing_unit_price} currency={conflict.existing_currency} />
            <Money label="이번 문서" price={conflict.unit_price} currency={conflict.currency} />
            {quote.can_accept_price_change && (
              <label className="flex items-start gap-space-xs font-body-sm text-body-sm text-on-surface">
                <input type="checkbox" aria-label="단가 변경 허용" checked={acceptPriceChange} disabled={disabled}
                  onChange={(e) => onAcceptPriceChange(e.target.checked)} className="w-4 h-4 mt-0.5 accent-primary" />
                <span>기존 단가를 이번 문서의 단가로 바꾸는 것을 확인했습니다(승인할 때 함께 보냅니다).</span>
              </label>
            )}
          </div>
        )}

        <div className="overflow-x-auto">
          <div className="min-w-[560px]">
            <div className="grid grid-cols-12 bg-slate-sunk px-space-sm py-space-xs rounded-lg font-label-sm text-label-sm text-on-surface-variant font-semibold">
              <div className="col-span-2">항목</div>
              <div className="col-span-4">값</div>
              <div className="col-span-4">원문 근거</div>
              <div className="col-span-2 text-right">검증</div>
            </div>
            <div className="flex flex-col divide-y divide-surface-container font-body-md text-body-md">
              {quote.values.map((v) => {
                const [icon, cls, text] = STATUS[v.status];
                const typing = typingKeys.includes(v.quote_key);
                const err = v.status === 'error';
                const inputCls = `w-full h-8 px-2 rounded-xl border-0 shadow-sm focus:outline-none focus:ring-2 focus:ring-primary disabled:opacity-60 ${err ? 'bg-surface-container-lowest ring-[1.5px] ring-status-err' : 'bg-surface focus:bg-surface-container-lowest'}`;
                return (
                  <div key={v.quote_key} onMouseEnter={() => onHover(v.block_id)} onMouseLeave={() => onHover(null)} onFocus={() => onHover(v.block_id)}
                    className={`grid grid-cols-12 items-center px-space-sm py-2 gap-y-1 ${err ? 'bg-status-err-soft/40' : ''}`}>
                    <div className="col-span-2 flex flex-col min-w-0">
                      <span className={`font-body-md-bold text-body-md-bold ${err ? 'text-status-err' : ''}`}>{v.label}</span>
                      <span className="font-label-sm text-[10px] text-outline truncate">{v.quote_key}</span>
                    </div>
                    <div className="col-span-4 pr-space-sm flex flex-col gap-0.5">
                      {v.datatype === 'concept' ? (
                        <select aria-label={`${v.label} 값`} disabled={!editable} value={values[v.quote_key] ?? ''}
                          onChange={(e) => onChange(v.quote_key, e.target.value)} className={`${inputCls} font-body-md text-body-md`}>
                          <option value="">{v.raw_value && v.value === null ? `선택 필요 (원문: ${v.raw_value})` : '선택 안 함'}</option>
                          {v.candidates?.length ? (
                            <optgroup label="후보">
                              {v.allowed.filter((a) => v.candidates?.includes(a.code)).map((a) => <option key={`c-${a.code}`} value={a.code}>{a.label}</option>)}
                            </optgroup>
                          ) : null}
                          <optgroup label="선택 가능한 값">
                            {v.allowed.filter((a) => !v.candidates?.includes(a.code)).map((a) => <option key={a.code} value={a.code}>{a.label}</option>)}
                          </optgroup>
                        </select>
                      ) : (
                        <input aria-label={`${v.label} 값`} disabled={!editable} value={values[v.quote_key] ?? ''} inputMode="decimal"
                          onChange={(e) => onChange(v.quote_key, e.target.value)} placeholder={v.value === null && v.raw_value ? `원문: ${v.raw_value}` : ''}
                          className={`${inputCls} font-tabular-data text-label-md text-on-surface placeholder:text-outline`} />
                      )}
                      <div className="flex items-center gap-space-xs flex-wrap min-h-[14px]">
                        {typing && <span className="px-1 rounded-lg font-label-sm text-[10px] bg-status-proc-soft text-status-proc">입력 중</span>}
                        {!typing && v.source === 'override' && <span className="px-1 rounded-lg font-label-sm text-[10px] bg-status-ok-soft text-status-ok">반영됨 · 검토자 입력</span>}
                        {v.candidates?.length ? <span className="font-label-sm text-[10px] text-status-review">모호: {v.candidates.join(' · ')}</span> : null}
                      </div>
                    </div>
                    <div className="col-span-4 flex flex-col min-w-0" title={v.raw_text ?? ''}>
                      <span className="font-label-sm text-label-sm text-on-surface truncate">{v.raw_text ?? '-'}</span>
                      <span className="font-label-sm text-[10px] text-outline">{v.presence === 'not_found' ? '원문에 없음' : `${v.methods.join('→')}`}</span>
                    </div>
                    <div className={`col-span-2 flex items-center justify-end gap-1 font-label-md text-label-md text-right ${cls}`}>
                      <Icon name={icon} size={16} /><span>{text}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
