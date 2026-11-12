// 버전 하나의 스키마 전체(A-31) 열람. 순서와 depth는 서버 값 그대로이고, 거르기 입력은 표시만 거른다(CR-007 5.3절).
import { useState, type ReactNode } from 'react';
import type { OntologySchemaView, SchemaClassView } from '../../contract.gen';
import { Icon } from '../../components/ui';
import { Badge, Chips, Json, LevelBadge, dash } from './common';

type Tab = 'classes' | 'properties' | 'concepts' | 'rules' | 'units' | 'terms' | 'severity';
const TABS: [Tab, string][] = [
  ['classes', '클래스'], ['properties', '속성'], ['concepts', '개념'], ['rules', '규칙'],
  ['units', '단위'], ['terms', '표기'], ['severity', '등급 기본값']
];

/** 표시 거르기: 넣은 글자가 칸 중 하나에 들어 있으면 보인다(대소문자 무시) */
const matches = (q: string, ...fields: (string | null)[]) => {
  const n = q.trim().toLowerCase();
  return !n || fields.some((f) => f !== null && f.toLowerCase().includes(n));
};

const TH = 'py-space-xs px-space-sm font-semibold';
const TD = 'py-space-xs px-space-sm align-top';

function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left">
        <thead><tr className="bg-panel-head text-outline uppercase font-label-sm text-label-sm">{head.map((h) => <th key={h} className={TH}>{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-surface-container font-body-sm text-body-sm text-on-surface">{children}</tbody>
      </table>
    </div>
  );
}

const yes = (b: boolean) => (b ? '예' : '아니오');
const mono = (s: string) => <span className="font-tabular-data">{s}</span>;
const severityText = (s: Record<string, string>) => Object.entries(s).map(([k, v]) => `${k}: ${v}`).join(', ') || '-';

function ClassDetail({ c }: { c: SchemaClassView }) {
  return (
    <div className="flex flex-col gap-space-sm p-space-sm bg-slate-bg rounded-xl">
      <p className="font-body-sm text-body-sm text-on-surface-variant">{c.definition || '정의 없음'} · 계열 루트 {dash(c.family_root)} · {c.leaf ? '리프' : '비리프'}</p>
      <div className="flex flex-col gap-space-xs">
        <span className="font-label-sm text-label-sm text-outline uppercase">유효 제약</span>
        <Table head={['속성', '필수', '고정 값', '최소', '최대', '등급']}>
          {c.properties.map((p) => (
            <tr key={p.prop_key}>
              <td className={TD}>{mono(p.prop_key)}</td><td className={TD}>{yes(p.required)}</td>
              <td className={TD}>{p.fixed ? mono(p.fixed) : '-'}</td>
              <td className={TD}>{dash(p.min)}</td><td className={TD}>{dash(p.max)}</td><td className={TD}>{severityText(p.severity)}</td>
            </tr>
          ))}
        </Table>
      </div>
      <div className="flex flex-col gap-space-xs">
        <span className="font-label-sm text-label-sm text-outline uppercase">핵심 속성</span>
        <Table head={['속성', 'blocking', 'weight', 'tolerance']}>
          {c.key_properties.map((k) => (
            <tr key={k.prop}>
              <td className={TD}>{mono(k.prop)}</td><td className={TD}>{yes(k.blocking)}</td><td className={TD}>{k.weight}</td>
              <td className={TD}>{k.tolerance === null ? '-' : `${k.tolerance}${k.tolerance_type ? ` (${k.tolerance_type})` : ''}`}</td>
            </tr>
          ))}
        </Table>
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-space-md gap-y-space-xs font-body-sm text-body-sm">
        <dt className="text-outline">구분 속성</dt><dd><Chips items={c.distinguishing} /></dd>
        <dt className="text-outline">이 클래스의 구분 속성</dt><dd><Chips items={c.own_distinguishing} /></dd>
        <dt className="text-outline">sibling_markers</dt><dd><Chips items={c.sibling_markers} /></dd>
        <dt className="text-outline">규칙</dt><dd><Chips items={c.rules} /></dd>
        <dt className="text-outline">표기</dt><dd><Chips items={c.terms} /></dd>
      </dl>
      <div className="flex flex-col gap-space-xs">
        <span className="font-label-sm text-label-sm text-outline uppercase">원본 제약</span>
        <Json value={c.declared_json} />
      </div>
    </div>
  );
}

function ClassTree({ schema, q }: { schema: OntologySchemaView; q: string }) {
  const [open, setOpen] = useState<Set<string>>(new Set());
  const toggle = (code: string) => setOpen((s) => {
    const next = new Set(s);
    if (next.has(code)) next.delete(code); else next.add(code);
    return next;
  });
  const rows = schema.classes.filter((c) => matches(q, c.code, c.label, c.label_en, ...c.terms));
  return (
    <ul className="flex flex-col gap-0.5">
      {rows.map((c) => {
        const expanded = open.has(c.code);
        return (
          <li key={c.code} data-testid="class-row" data-depth={c.depth} style={{ paddingLeft: `${c.depth * 1.25}rem` }}>
            <div className={c.depth ? 'border-l border-dotted border-slate-line pl-space-sm' : ''}>
              <button type="button" aria-expanded={expanded} onClick={() => toggle(c.code)}
                className="w-full flex items-center gap-space-sm px-space-sm py-1 rounded-xl text-left hover:bg-slate-bg">
                <Icon name={expanded ? 'expand_more' : 'chevron_right'} size={16} className="text-outline" />
                <span className="font-tabular-data text-label-md text-on-surface">{c.code}</span>
                <span className="font-body-sm text-body-sm text-on-surface-variant">{c.label}</span>
                {c.leaf && <Badge tone="neutral">leaf</Badge>}
              </button>
              {expanded && <ClassDetail c={c} />}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function TabBody({ tab, schema, q }: { tab: Tab; schema: OntologySchemaView; q: string }) {
  switch (tab) {
    case 'classes':
      return <ClassTree schema={schema} q={q} />;
    case 'properties':
      return (
        <Table head={['키', '라벨', '형식', '단위', '단위 가정', '개념 체계', '패턴', '표기', '값 형식 변환']}>
          {schema.properties.filter((p) => matches(q, p.key, p.label, p.label_en, ...p.terms)).map((p) => (
            <tr key={p.key}>
              <td className={TD}>{mono(p.key)}</td><td className={TD}>{p.label}{p.label_en ? ` (${p.label_en})` : ''}</td>
              <td className={TD}>{p.datatype}</td><td className={TD}>{dash(p.canonical_unit)}</td><td className={TD}>{yes(p.assume_unit)}</td>
              <td className={TD}>{dash(p.scheme)}</td><td className={TD}>{p.pattern === null ? '-' : mono(p.pattern)}</td>
              <td className={TD}><Chips items={p.terms} /></td><td className={TD}><Json value={p.value_patterns_json} /></td>
            </tr>
          ))}
        </Table>
      );
    case 'concepts':
      return (
        <Table head={['체계', '코드', '대표 라벨', '상위', '선택 가능', '없음 개념', '표기']}>
          {schema.concepts.filter((c) => matches(q, c.scheme, c.code, c.pref_label, ...c.terms)).map((c) => (
            <tr key={`${c.scheme}:${c.code}`}>
              <td className={TD}>{c.scheme}</td><td className={TD}>{mono(c.code)}</td><td className={TD}>{c.pref_label}</td>
              <td className={TD}>{dash(c.broader)}</td><td className={TD}>{yes(c.selectable)}</td><td className={TD}>{yes(c.is_none)}</td>
              <td className={TD}><Chips items={c.terms} /></td>
            </tr>
          ))}
        </Table>
      );
    case 'rules':
      return (
        <Table head={['id', '유형', '적용 대상', '등급', '메시지', '명세']}>
          {schema.rules.filter((r) => matches(q, r.rule_id, r.type, r.applies_to, r.message)).map((r) => (
            <tr key={r.rule_id}>
              <td className={TD}>{mono(r.rule_id)}</td><td className={TD}>{r.type}</td><td className={TD}>{mono(r.applies_to)}</td>
              <td className={TD}><LevelBadge level={r.severity} /></td><td className={TD}>{r.message}</td><td className={TD}><Json value={r.spec_json} /></td>
            </tr>
          ))}
        </Table>
      );
    case 'units':
      return (
        <Table head={['키', '표기', '차원', '기준 단위', '배율']}>
          {schema.units.filter((u) => matches(q, u.key, u.unit, u.dimension, u.canonical_unit)).map((u) => (
            <tr key={u.key}>
              <td className={TD}>{mono(u.key)}</td><td className={TD}>{u.unit}</td><td className={TD}>{u.dimension}</td>
              <td className={TD}>{u.canonical_unit}</td><td className={TD}>{u.factor}</td>
            </tr>
          ))}
        </Table>
      );
    case 'terms':
      return (
        <Table head={['정규화', '대표 표기', '대상']}>
          {schema.terms.filter((t) => matches(q, t.norm, t.text, ...t.targets.map((x) => x.code))).map((t) => (
            <tr key={t.norm}>
              <td className={TD}>{mono(t.norm)}</td><td className={TD}>{t.text}</td>
              <td className={TD}><Chips items={t.targets.map((x) => `${x.type}:${x.code}`)} /></td>
            </tr>
          ))}
        </Table>
      );
    case 'severity':
      return (
        <Table head={['이슈 코드', '등급']}>
          {Object.entries(schema.severity_defaults).filter(([k]) => matches(q, k)).map(([k, v]) => (
            <tr key={k}><td className={TD}>{mono(k)}</td><td className={TD}><LevelBadge level={v} /></td></tr>
          ))}
        </Table>
      );
  }
}

export default function SchemaView({ schema }: { schema: OntologySchemaView }) {
  const [tab, setTab] = useState<Tab>('classes');
  const [filters, setFilters] = useState<Partial<Record<Tab, string>>>({});
  const q = filters[tab] ?? '';
  const label = TABS.find(([t]) => t === tab)?.[1] ?? '';
  return (
    <div className="flex flex-col gap-space-md">
      <div role="tablist" aria-label="스키마 절" className="flex flex-wrap gap-space-xs">
        {TABS.map(([t, name]) => (
          <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`h-8 px-space-md rounded-full font-body-sm text-body-sm transition-colors ${tab === t ? 'bg-primary-container text-on-primary' : 'bg-panel-head text-on-surface hover:bg-surface-container'}`}>
            {name}
          </button>
        ))}
      </div>
      <input type="search" aria-label={`${label} 거르기`} placeholder="글자로 거르기" value={q}
        onChange={(e) => setFilters((f) => ({ ...f, [tab]: e.target.value }))}
        className="h-8 max-w-sm px-space-sm rounded-xl bg-surface-container-lowest border border-slate-line font-body-sm text-body-sm text-on-surface placeholder:text-outline focus:outline-none focus:ring-1 focus:ring-primary" />
      <div role="tabpanel" aria-label={label}><TabBody tab={tab} schema={schema} q={q} /></div>
    </div>
  );
}
