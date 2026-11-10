// 부품 속성 검색(CR-005 5.2절, 이슈 #8). 칸은 서버 검색 칸 정의(A-23 SearchPropertyView)로만 그린다: 속성·개념 이름이 화면 코드에 없다.
// 조건 해석·일치·점수·정렬은 서버(A-22)가 하고, 화면은 서버의 display·notes·matched·message를 텍스트로만 보인다.
import { useEffect, useId, useMemo, useState, type FormEvent } from 'react';
import { ApiError, listSearchProperties } from '../../api/client';
import type { CriterionError, PartSearchCriterionView, PartSearchHit, SearchOption, SearchPropertyView } from '../../contract.gen';
import { Button, ErrorBanner, Icon, asError, type ShownError } from '../../components/ui';
import { criteriaOf, formOf, type CriterionIn, type CriterionKind, type FieldInput, type SearchForm, type SearchMode } from './searchQuery';

const KIND_LABELS: Record<CriterionKind, string> = { equals: '같음', range: '범위' };

/** 422 INVALID_CRITERIA의 details.errors(서버 CriterionError). 다른 오류면 빈 목록 */
export function criterionErrors(e: unknown): CriterionError[] {
  if (!(e instanceof ApiError) || e.code !== 'INVALID_CRITERIA') return [];
  const errors = e.details?.errors;
  if (!Array.isArray(errors)) return [];
  return errors.filter((x): x is CriterionError => !!x && typeof x === 'object' && typeof (x as CriterionError).message === 'string');
}

interface SearchPanelProps {
  classCode: string; // 'ALL'이면 칸을 그리지 않는다(분류가 있어야 서버가 칸을 정한다)
  criteria: CriterionIn[]; // 주소의 조건(마지막으로 찾은 것)
  mode: SearchMode;
  errors: CriterionError[]; // 마지막 검색의 칸별 오류(서버 문장)
  onSearch: (criteria: CriterionIn[], mode: SearchMode) => void;
  onClear: () => void;
}

export function SearchPanel({ classCode, criteria, mode, errors, onSearch, onClear }: SearchPanelProps) {
  const [open, setOpen] = useState(criteria.length > 0);
  const [fields, setFields] = useState<SearchPropertyView[] | null>(null);
  const [loadError, setLoadError] = useState<ShownError | null>(null);
  const [form, setForm] = useState<SearchForm>({});
  const [similar, setSimilar] = useState(mode === 'similar');
  const panelId = useId();
  const criteriaKey = JSON.stringify(criteria);

  // A-23은 패널을 열었을 때만, 분류가 바뀌면 다시 읽는다
  useEffect(() => {
    setFields(null);
    setLoadError(null);
    if (!open || classCode === 'ALL') return;
    let alive = true;
    listSearchProperties(classCode).then(
      (r) => { if (alive) setFields(r); },
      (e: unknown) => { if (alive) setLoadError(asError(e)); }
    );
    return () => { alive = false; };
  }, [open, classCode]);

  // 주소의 조건이 바뀌면(찾기·지우기·뒤로 가기·분류 변경) 입력 상태를 주소에 맞춘다
  useEffect(() => {
    if (fields) setForm(formOf(fields, JSON.parse(criteriaKey) as CriterionIn[]));
  }, [fields, criteriaKey]);
  useEffect(() => setSimilar(mode === 'similar'), [mode, criteriaKey]);

  const byProp = useMemo(() => {
    const m = new Map<string, CriterionError[]>();
    for (const e of errors) if (e.prop_key) m.set(e.prop_key, [...(m.get(e.prop_key) ?? []), e]);
    return m;
  }, [errors]);
  // 칸에 붙일 수 없는 오류(조건 수 초과, 이 분류에 없는 속성 등)는 칸 목록 위에 서버 문장 그대로
  const loose = fields ? errors.filter((e) => !e.prop_key || !fields.some((f) => f.prop_key === e.prop_key)) : [];

  const update = (prop: string, patch: Partial<FieldInput>) =>
    setForm((f) => ({ ...f, [prop]: { ...(f[prop] as FieldInput), ...patch } }));

  function submit(e: FormEvent) {
    e.preventDefault();
    if (fields) onSearch(criteriaOf(fields, form), similar ? 'similar' : 'all');
  }

  function clear() {
    if (fields) setForm(formOf(fields, []));
    setSimilar(false);
    onClear();
  }

  return (
    <section className="bg-surface-container-lowest rounded-panel border border-glass-edge shadow-glass">
      <button type="button" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between gap-space-sm p-space-md text-left rounded-xl hover:bg-surface-container-low focus:outline-none focus-visible:ring-2 focus-visible:ring-primary">
        <span className="flex items-center gap-space-xs font-body-md-bold text-body-md-bold text-on-surface">
          <Icon name="tune" className="text-primary" />속성으로 찾기
          {criteria.length > 0 && <span className="px-space-xs py-0.5 rounded-lg bg-status-proc-soft text-status-proc font-label-sm text-label-sm">조건 {criteria.length}개</span>}
        </span>
        <Icon name={open ? 'expand_less' : 'expand_more'} className="text-outline" />
      </button>
      {open && (
        <div id={panelId} className="px-space-md pb-space-md flex flex-col gap-space-md">
          {classCode === 'ALL' && (
            <p className="font-body-sm text-body-sm text-on-surface-variant">분류를 고르면 그 분류의 속성으로 찾을 수 있습니다.</p>
          )}
          {classCode !== 'ALL' && <ErrorBanner error={loadError} />}
          {classCode !== 'ALL' && !fields && !loadError && <p className="font-body-sm text-body-sm text-on-surface-variant">검색 칸을 불러오는 중…</p>}
          {classCode !== 'ALL' && fields && (
            <form onSubmit={submit} className="flex flex-col gap-space-md" noValidate>
              {loose.length > 0 && (
                <ul role="alert" className="p-space-sm rounded-xl bg-status-err-soft flex flex-col gap-space-xs font-body-sm text-body-sm text-status-err">
                  {loose.map((e, i) => <li key={i}>{e.message}</li>)}
                </ul>
              )}
              {fields.length === 0 && <p className="font-body-sm text-body-sm text-on-surface-variant">이 분류에는 검색할 수 있는 속성이 없습니다.</p>}
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-space-md">
                {fields.map((f) => (
                  <SearchField key={f.prop_key} field={f} input={form[f.prop_key]} errors={byProp.get(f.prop_key) ?? []}
                    onChange={(patch) => update(f.prop_key, patch)} />
                ))}
              </div>
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-space-sm">
                <label className="inline-flex items-center gap-space-xs font-body-sm text-body-sm text-on-surface">
                  <input type="checkbox" checked={similar} onChange={(e) => setSimilar(e.target.checked)} className="h-4 w-4 accent-primary" />
                  비슷한 부품도 보기(일부 조건만 맞아도)
                </label>
                <div className="flex items-center gap-space-xs self-end">
                  <Button variant="soft" icon="backspace" onClick={clear}>조건 지우기</Button>
                  <button type="submit" className="inline-flex items-center justify-center gap-space-xs h-8 px-space-md rounded-xl transition-colors bg-primary text-on-primary hover:bg-primary-container font-body-md-bold text-body-md-bold shadow-sm">
                    <Icon name="search" size={16} />찾기
                  </button>
                </div>
              </div>
            </form>
          )}
        </div>
      )}
    </section>
  );
}

const INPUT = 'h-8 w-full min-w-0 px-space-sm rounded-xl border bg-surface-container-lowest font-body-sm text-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-2 focus:ring-primary';
const inputClass = (invalid: boolean, numeric: boolean) =>
  `${INPUT} ${invalid ? 'border-[1.5px] border-status-err bg-status-err-soft' : 'border-slate-line'} ${numeric ? 'font-tabular-data text-right' : ''}`;

/** 상위 개념 그룹은 '하위 n종', 선택 가능한 개념은 '(코드)'. 그룹 여부는 서버 expands_to가 자기 코드 하나뿐인지로만 본다 */
const optionText = (o: SearchOption) =>
  o.expands_to.length === 1 && o.expands_to[0] === o.code ? `${o.label} (${o.code})` : `${o.label} · 하위 ${o.expands_to.length}종`;

function SearchField({ field: f, input = { kind: 'equals', value: '', min: '', max: '' }, errors, onChange }:
  { field: SearchPropertyView; input?: FieldInput; errors: CriterionError[]; onChange: (patch: Partial<FieldInput>) => void }) {
  const id = `sp-${f.prop_key}`;
  const errId = `${id}-err`;
  const invalid = errors.length > 0;
  const aria = { 'aria-invalid': invalid || undefined, 'aria-describedby': invalid ? errId : undefined };
  const numeric = f.datatype === 'decimal';
  const unitHint = f.canonical_unit ? `${f.canonical_unit} 또는 다른 단위` : '값';
  const range = input.kind === 'range' && f.kinds.includes('range');

  return (
    <div className="flex flex-col gap-space-xs min-w-0">
      <div className="flex items-center gap-space-xs flex-wrap">
        <label htmlFor={range ? `${id}-min` : id} className="font-label-md text-label-md text-on-surface">{f.label}</label>
        {f.blocking && <span className="px-space-xs py-0.5 rounded-lg bg-status-review-soft text-status-review font-label-sm text-label-sm">반드시 일치(정확히 같은 값)</span>}
        {f.key && <span className="px-space-xs py-0.5 rounded-lg bg-status-proc-soft text-status-proc font-label-sm text-label-sm">핵심</span>}
        {f.partial && <span className="px-space-xs py-0.5 rounded-lg bg-surface-container text-on-surface-variant font-label-sm text-label-sm">일부 분류</span>}
      </div>
      <div className="flex items-center gap-space-xs">
        {f.kinds.length > 1 && (
          <select aria-label={`${f.label} 비교`} value={input.kind} onChange={(e) => onChange({ kind: e.target.value as CriterionKind })}
            className="h-8 px-space-xs rounded-xl border border-slate-line bg-surface-container-lowest font-body-sm text-body-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary">
            {f.kinds.map((k) => <option key={k} value={k}>{KIND_LABELS[k]}</option>)}
          </select>
        )}
        {range ? (
          <>
            <input id={`${id}-min`} aria-label={`${f.label} 최소`} value={input.min} onChange={(e) => onChange({ min: e.target.value })}
              placeholder={`최소 (${unitHint})`} className={inputClass(invalid, numeric)} {...aria} />
            <span className="text-outline">~</span>
            <input id={`${id}-max`} aria-label={`${f.label} 최대`} value={input.max} onChange={(e) => onChange({ max: e.target.value })}
              placeholder={`최대 (${unitHint})`} className={inputClass(invalid, numeric)} {...aria} />
          </>
        ) : f.options.length > 0 ? (
          <select id={id} value={input.value} onChange={(e) => onChange({ value: e.target.value })} className={inputClass(invalid, false)} {...aria}>
            <option value="">(조건 없음)</option>
            {input.value && !f.options.some((o) => o.code === input.value) && <option value={input.value}>{input.value}</option>}
            {f.options.map((o) => <option key={o.code} value={o.code}>{optionText(o)}</option>)}
          </select>
        ) : (
          <input id={id} value={input.value} onChange={(e) => onChange({ value: e.target.value })}
            placeholder={unitHint} className={inputClass(invalid, numeric)} {...aria} />
        )}
        {f.canonical_unit && <span className="font-tabular-data text-label-sm text-on-surface-variant">{f.canonical_unit}</span>}
      </div>
      {invalid && (
        <p id={errId} className="font-label-sm text-label-sm text-status-err">
          {errors.map((e, i) => <span key={i} className="block">{e.message}</span>)}
        </p>
      )}
    </div>
  );
}

/** 서버가 해석한 조건(criteria[].display) 칩. 블로킹이면 '반드시 일치', 해석 메모(notes)는 칩 아래 */
export function SearchSummary({ criteria }: { criteria: PartSearchCriterionView[] }) {
  return (
    <ul aria-label="해석한 검색 조건" className="flex flex-wrap items-start gap-space-sm">
      {criteria.map((c) => (
        <li key={c.prop_key} className="flex flex-col gap-0.5 max-w-full">
          <span className="inline-flex items-center gap-space-xs px-space-sm py-0.5 rounded-lg border border-status-proc/30 bg-status-proc-soft text-status-proc font-label-md text-label-md">
            <span className="break-words">{c.display}</span>
            {c.blocking && <span className="px-space-xs rounded-lg bg-status-review-soft text-status-review font-label-sm text-label-sm">반드시 일치</span>}
          </span>
          {c.notes.map((n, i) => <span key={i} className="font-label-sm text-label-sm text-on-surface-variant">{n}</span>)}
        </li>
      ))}
    </ul>
  );
}

const HIT_MARK = { true: '✓', false: '✗' } as const;

/** 표의 '일치' 칸: similar면 서버 점수, 조건마다 서버 matched(✓ / ✗ / – 값 없음). 라벨은 같은 prop_key의 criteria 라벨 */
export function MatchCell({ hit, criteria, mode }: { hit: PartSearchHit; criteria: PartSearchCriterionView[]; mode: SearchMode }) {
  const labelOf = (prop: string) => criteria.find((c) => c.prop_key === prop)?.label ?? prop;
  return (
    <div className="flex flex-col gap-0.5 min-w-[9rem]">
      {mode === 'similar' && <span className="font-tabular-data font-label-md text-label-md text-primary">{Math.round(hit.score * 100)}%</span>}
      {hit.matched.map((m) => (
        <span key={m.prop_key} title={m.display ?? undefined}
          className={`font-label-sm text-label-sm ${m.hit === true ? 'text-status-ok' : m.hit === false ? 'text-status-err' : 'text-outline'}`}>
          {m.hit === null ? `– ${labelOf(m.prop_key)} 값 없음` : `${HIT_MARK[String(m.hit) as 'true' | 'false']} ${labelOf(m.prop_key)}${m.display ? ` ${m.display}` : ''}`}
        </span>
      ))}
    </div>
  );
}
