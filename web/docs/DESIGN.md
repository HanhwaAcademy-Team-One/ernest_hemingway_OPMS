---
name: Precision Industrial Engineering PLM
colors:
  surface: '#f8f9ff'
  surface-dim: '#cbdbf5'
  surface-bright: '#f8f9ff'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#eff4ff'
  surface-container: '#e5eeff'
  surface-container-high: '#dce9ff'
  surface-container-highest: '#d3e4fe'
  on-surface: '#0b1c30'
  on-surface-variant: '#434655'
  inverse-surface: '#213145'
  inverse-on-surface: '#eaf1ff'
  outline: '#737686'
  outline-variant: '#c3c6d7'
  surface-tint: '#0053db'
  primary: '#004ac6'
  on-primary: '#ffffff'
  primary-container: '#2563eb'
  on-primary-container: '#eeefff'
  inverse-primary: '#b4c5ff'
  secondary: '#4059aa'
  on-secondary: '#ffffff'
  secondary-container: '#8fa7fe'
  on-secondary-container: '#1d3989'
  tertiary: '#006243'
  on-tertiary: '#ffffff'
  tertiary-container: '#007d57'
  on-tertiary-container: '#bdffdc'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#dbe1ff'
  primary-fixed-dim: '#b4c5ff'
  on-primary-fixed: '#00174b'
  on-primary-fixed-variant: '#003ea8'
  secondary-fixed: '#dce1ff'
  secondary-fixed-dim: '#b6c4ff'
  on-secondary-fixed: '#00164e'
  on-secondary-fixed-variant: '#264191'
  tertiary-fixed: '#85f8c4'
  tertiary-fixed-dim: '#68dba9'
  on-tertiary-fixed: '#002114'
  on-tertiary-fixed-variant: '#005137'
  background: '#f8f9ff'
  on-background: '#0b1c30'
  surface-variant: '#d3e4fe'
  slate-bg: '#F8FAFC'
  slate-paper: '#FFFFFF'
  slate-sunk: '#F1F5F9'
  slate-line: '#CBD5E1'
  slate-ink: '#0F172A'
  status-proc: '#2563EB'
  status-proc-soft: '#EFF6FF'
  status-review: '#D97706'
  status-review-soft: '#FEF3C7'
  status-err: '#DC2626'
  status-err-soft: '#FEE2E2'
  status-ok: '#059669'
  status-ok-soft: '#ECFDF5'
  doc-highlight: '#FEF08A'
typography:
  headline-lg:
    fontFamily: Inter
    fontSize: 24px
    fontWeight: '700'
    lineHeight: 32px
    letterSpacing: -0.015em
  headline-md:
    fontFamily: Inter
    fontSize: 18px
    fontWeight: '700'
    lineHeight: 24px
    letterSpacing: -0.01em
  headline-sm:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '600'
    lineHeight: 22px
    letterSpacing: -0.005em
  body-lg:
    fontFamily: Inter
    fontSize: 15px
    fontWeight: '400'
    lineHeight: 22px
  body-md:
    fontFamily: Inter
    fontSize: 13px
    fontWeight: '400'
    lineHeight: 18px
  body-md-bold:
    fontFamily: Inter
    fontSize: 13px
    fontWeight: '600'
    lineHeight: 18px
  body-sm:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
  label-md:
    fontFamily: JetBrains Mono
    fontSize: 12px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0.02em
  label-sm:
    fontFamily: JetBrains Mono
    fontSize: 11px
    fontWeight: '400'
    lineHeight: 14px
    letterSpacing: 0.04em
  tabular-data:
    fontFamily: JetBrains Mono
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
rounded:
  sm: 0.125rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  gutter: 1rem
  gutter-dense: 0.5rem
  margin: 1.5rem
  margin-mobile: 1rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 0.75rem
  space-lg: 1rem
  space-xl: 1.5rem
---

## Brand & Style

This design system delivers a high-density, engineering-grade interface purpose-built for heavy machinery, CAD/BOM ontologies, and technical asset registration across ERP and PLM platforms. Its visual identity balances technical rigor with calm visual stability, replacing skeuomorphic ornamentation and gratuitous shadows with clean architectural lines, recessed datum surfaces, and strict semantic states.

The aesthetic fuses **Modern Technical Corporate** with **Precision Blueprint Schematics**. It addresses hardware engineers, plant managers, and procurement specialists who prioritize zero data distortion, deterministic alignment of numeric telemetry, and instant cognitive triage of document parsing anomalies. 

Visual signals communicate operational state through border structures:
- Solid rules convey verified engineering parameters and canonical product master records.
- Dashed rules frame raw machine-vision inputs, unprocessed OCR document viewports, and uncommitted staging targets.
- Dotted dividers mark relational sub-hierarchies, multi-level BOM trees, and discrete line-item dependencies.

## Colors

The color palette is engineered around industrial reliability and chromatic clarity. The background operates on high-clarity slate tones, allowing multi-tier product data grids to sit cleanly against neutral canvas depths.

- **Primary (`#2563EB`)**: Cobalt interactive core used for primary actions, active stepper operations, and focus indicators.
- **Secondary (`#1E3A8A`)**: Deep Navy foundation representing stable system framing, authoritative master headers, and persistent structural controls.
- **Tertiary (`#059669`)**: Emerald confirmation token signaling passed tolerance checks, validated BOM nodes, and finalized engineering approvals.
- **Neutral (`#64748B`)**: Slate neutral defining inactive borders, column label metadata, and tabular grid guides.

### Semantic Status Mappings
- **Processing / Parsing**: `--status-proc` (`#2563EB`) on `--status-proc-soft` (`#EFF6FF`). Used for live OCR parsing routines and active telemetry stream pipes.
- **Review Required / Pending**: `--status-review` (`#D97706`) on `--status-review-soft` (`#FEF3C7`). Directs engineering attention to unconfirmed tolerance thresholds and unmapped schema attributes.
- **Validation Failure / Missing Data**: `--status-err` (`#DC2626`) on `--status-err-soft` (`#FEE2E2`). Flags critical geometric anomalies, missing mandatory part numbers, and broken bill-of-material hierarchies.
- **Engineering Approved**: `--status-ok` (`#059669`) on `--status-ok-soft` (`#ECFDF5`). Represents formally committed revisions and validated specs.
- **Source Inspection Highlight**: `--doc-highlight` (`#FEF08A`) provides crisp inline marking over technical specifications and source drawing text.

## Typography

The typographical hierarchy is engineered for legibility across dense data tables, nested mechanical taxonomies, and precise part inspection views.

- **Primary UI & Headings**: **Inter** delivers neutral, crisp letterforms across system navigation, section summaries, and operational actions.
- **Technical & Numeric Notation**: **JetBrains Mono** manages all serial numbers, CAD dimensional parameters, revision IDs, and document pagination indexes. It enforces fixed-width numerical alignments (`font-variant-numeric: tabular-nums`) to prevent optical shifting across live updating streams and tolerance tables.
- **Eyebrow Annotations**: Compact uppercase mono headers set at 11px with extended tracking (`0.04em`) ground complex form clusters into clear operational quadrants without excessive vertical footprint.

## Layout & Spacing

The structural layout relies on an operational shell containing a high-density, variable two-column work arena:
- **Left Structural Rail**: 200px fixed navigation for global modules (BOM, Part Master, CAD Parsing, Audit Logs).
- **Primary Operational Workspace**: Fluid responsive container capped at 1440px with a 16px minimum safe boundary.

### Grid Rhythm & Responsive Behaviors
- **Split-Inspection Blueprint**: Technical registration uses a 2-panel container-queried layout (`container-type: inline-size`). The source OCR document pane and structured extraction form sit side-by-side on wide viewports (5:7 ratio). When container width drops below 920px, the panels stack sequentially to preserve data grid legibility.
- **Vertical Rhythm**: Built upon a strict 4px/8px micro-grid. Component padding scales cleanly: 4px for compact table cells and metadata badges, 8px for form fields and control buttons, 12px for card internals, and 16px to 24px between macro layout clusters.

## Elevation & Depth

This design system rejects floating blurred drop shadows, adopting an engineering-grade **Flat Tactical Depth** model based on surface containment and line weight:

1. **Base Surface Layering**:
   - Canvas Foundation: `--slate-bg` (`#F8FAFC`).
   - Active Working Panels & Cards: `--slate-paper` (`#FFFFFF`).
   - Sunken / Staging Zones (Table headers, OCR source viewers, code blocks): `--slate-sunk` (`#F1F5F9`).
2. **Boundary Definition**: Depth separation is driven by distinct border semantics:
   - Default framing: `1px solid var(--slate-line)`.
   - Structural boundary: `1.5px solid var(--slate-line)`.
   - Selected / Active inspection bounds: `1.5px solid var(--primary)`.
3. **Overlay & Stacking**:
   - Scrim backdrops utilize a tinted industrial wash: `color-mix(in srgb, var(--slate-ink) 40%, transparent)`.
   - Modals and critical review drawers mount flush against crisp `1.5px solid var(--slate-ink)` outlines, ensuring distinct foreground isolation across varied lighting and hardware monitors.

## Shapes

The geometric vocabulary prioritizes mechanical precision with compact, functional radii:
- **Level 1 (Soft)**: Standard interactive controls (inputs, buttons, segmented toolbars) utilize a compact 4px radius (`0.25rem`). 
- **Cards & Boundary Enclosures**: Outlined panels and modal containers use 6px to 8px radii, preserving structured engineering bounds without looking toy-like or oversized.
- **Badges, Screen Identifiers, and Document Tags**: Bounded with 3px to 4px corners to maintain tight bounding boxes inside dense multi-row tabular matrices.
- **Dividers**: Defined via distinct stroke patterns—solid for approved partitions, dashed for unverified staging, and dotted for hierarchical line item assemblies.

## Components

### Buttons
- **Primary**: Background `#2563EB`, text `#FFFFFF`, border `1px solid #1D4ED8`, radius 4px, height 32px (compact) or 36px (default). Internal padding: 8px 14px. Font: Inter 13px weight 500.
- **Secondary / Surface**: Background `#FFFFFF`, text `#0F172A`, border `1px solid #CBD5E1`. Hover states shift background to `#F1F5F9`.
- **Danger / Abort**: Background `#FFFFFF`, text `#DC2626`, border `1px solid #FCA5A5`. Active state: `#DC2626` background with `#FFFFFF` text.

### Inputs & Engineering Form Controls
- **Text & Numerical Inputs**: Background `#FFFFFF`, border `1px solid #CBD5E1`, radius 4px, height 32px. Focus rings display `2px solid #2563EB` with `outline-offset: 1px`.
- **Numerical Measurement Inputs**: Font `JetBrains Mono` 12px with right-aligned values and inline unit locks (e.g., `mm`, `kg`, `rpm`).
- **Validation Failure**: Border shifts to `1.5px solid #DC2626` with background tint `#FEF2F2`. Helper copy renders below at 11px Inter in `#DC2626`.

### Data Grid & BOM Trees
- **Header**: Background `#F1F5F9`, border bottom `1.5px solid #CBD5E1`, text 11px uppercase `JetBrains Mono` in `#64748B`.
- **Rows**: Default background `#FFFFFF`, alternating or hover state `#F8FAFC`. Row dividers use `1px solid #E2E8F0`. BOM child levels use `1px dotted #CBD5E1` left indent indicators.
- **Cells**: Padding 6px 10px. Tabular numeric data right-aligned in `JetBrains Mono`.

### Status Badges & Parsing Chips
- **Structure**: Height 20px, radius 4px, padding 0 6px. Typographic format: JetBrains Mono 11px weight 500.
- **Verified**: Background `#ECFDF5`, text `#059669`, border `1px solid #A7F3D0`.
- **Review Queue**: Background `#FEF3C7`, text `#D97706`, border `1px solid #FDE68A`.
- **Error / Anomaly**: Background `#FEE2E2`, text `#DC2626`, border `1px solid #FECACA`.
- **Parsing Stream**: Background `#EFF6FF`, text `#2563EB`, border `1px solid #BFDBFE`.

### OCR Inspector & Document Viewer
- **Inspection Viewport**: Sunken surface `#F1F5F9`, border `1.5px dashed #CBD5E1`, internal padding 12px.
- **Extracted Line Items**: Text set in JetBrains Mono 12px. Hover triggers background `#E2E8F0` with a 0.15s transition. Active highlighted bounding targets take `#FEF08A` background fill with `#854D0E` text.

### Modal Dialogs & Stage Steppers
- **Steppers**: Connected by a `2px solid #CBD5E1` line. Completed steps render in `#059669`; active steps render with a 1s ease-in-out breathing pulse animation (`#2563EB`); upcoming steps remain in neutral slate.
- **Modals**: Background `#FFFFFF`, perimeter frame `1.5px solid #0F172A`, radius 6px, internal padding 18px. Scrim overlay uses 40% ink opacity.

### Glass Shell (2026-11 UI 개편)
화면 바탕을 블루 틴트 단색으로 깔고, 사이드바·상단 머리는 반투명 유리, 표·카드는 불투명 흰 패널로 둔다. 로고·아이콘(Material Symbols)·사이드바 접기는 그대로다.
- **Page**: `page` `#e7ecf8` 단색. `index.html`의 `<body class="bg-page …">`가 바탕이다.
- **Glass (사이드바·머리·챗봇)**: 배경 `glass` `rgba(255,255,255,.5)`, 테두리 `1px solid` `glass-edge` `rgba(255,255,255,.95)`, `backdrop-filter: blur(24px) saturate(150%)`(`backdrop-blur-xl backdrop-saturate-150`), 그림자 `shadow-glass`. 데스크톱에서는 화면 가장자리에서 10px 띄운다(`--shell-gap`). 본문(`<main>`)은 좌우 여백을 같은 간격으로 두고 폭 제한 없이 늘어나, 표·카드의 좌우 끝이 상단 바와 같다. 모서리: 사이드바 `rounded-panel`(14px), 머리 `rounded-xl`, 챗봇 `rounded-glass`(18px).
- **Panel (표·카드)**: 배경 `#FFFFFF`, 테두리 `glass-edge`, 그림자 `shadow-glass`, 모서리 `rounded-panel`(14px). 표 머리 `panel-head` `#f4f6fb`.
- **Floating (챗봇 창)**: `shadow-float`.
- **Hover on glass**: `bg-white/60`. 유리 위 입력창은 `bg-white/85`.
- **Page title**: 화면 제목(PageHeader)은 패널 없이 바탕 위에 둔다.
- **Table**: 표 머리 `bg-panel-head`, 묶음(그룹) 행 `bg-group-row` `rgba(245,158,11,.07)`.
- **Buttons**: 모서리 `rounded-xl`(8px). Primary `bg-primary-container` + `shadow-btn-primary`(hover `bg-primary`). Secondary `bg-white/70` + `border-slate-line/60` + `shadow-hl`. Soft `bg-panel-head`. 선택 상자도 Secondary와 같은 모양.
- **Tabs**: 세그먼트(보기 전환)는 바깥 `rounded-seg`(10px)·안쪽 `rounded-seg-item`(7px), 선택 칸 흰 바탕 + `shadow-seg`. 바탕 위에서는 `bg-white/55` + `border-glass-edge`, 패널 안에서는 `bg-panel-head`. 알약 탭은 `rounded-full`, 선택 `bg-primary-container`.
- **Chips**: 모서리 `rounded-lg`(4px).
- **Corners**: 2px(`rounded`) 모서리는 쓰지 않는다. 필터·보기 전환 묶음은 알약(`rounded-full`, 선택 `bg-primary-container`, 안 고른 칸 `bg-panel-head`), 단추·입력창·선택 상자·목록 항목·아이콘 단추는 `rounded-xl`(8px), 24px 이하 아이콘 단추는 `rounded-lg`(4px). 알림·안내 상자와 정보 칸도 `rounded-xl`, 작은 글자 칩은 `rounded-lg`. 처리 단계 막대 조각·글자 링크 초점 테두리·원문 글자 줄 강조만 `rounded-sm`을 쓴다.
- **Chatbot**: 데스크톱 창은 유리(`bg-glass` + blur, `rounded-glass` 18px, `shadow-float`), 머리·입력 줄은 `bg-white/40`. 모바일 전체 화면은 글이 비치지 않게 불투명(`bg-surface-container-lowest`)으로 둔다. 말풍선·답 상자 모서리 `rounded-full`(12px), 질문 말풍선 `bg-primary-container`. 런처는 `bg-primary-container` 원 + `border-white/40` + `shadow-fab`.
- 모바일(768px 미만)은 사이드바를 드로어로 열고 가장자리에서 띄우지 않는다.
- **Charts (대시보드 그래프, 2026-11)**: 칸 공통 모양은 `pages/dashboard/panelStyle.tsx`가 정한다.
  - **글꼴**: 한글 이름·설명·범례·축 글자는 Inter(`font-body-*`, 다른 화면의 탭·표와 같다). 숫자·코드만 JetBrains Mono(`font-label-md`, `tabular-nums`). 모노체에 한글을 쓰면 자간이 붙어 글자가 벌어져 보인다.
  - **머리 줄**: 칸 머리는 `min-h-[52px]`로 같다(기간 탭이 있는 칸과 없는 칸이 나란해도 구분선이 맞는다).
  - **도넛**: 고리 14px(올리면 18px)·조각 사이 틈 2.5, 중앙 숫자는 Inter 28 700, 아래에 막대 그래프와 같은 범례(점 + 이름 + 값).
  - **막대·선**: 막대 높이 12px `rounded-full`·트랙 `bg-panel-head`·조각 사이 1px 틈, 선 그래프 격자는 `stroke-outline-variant/70` 점선(0% 기준선만 실선), 색은 의미 토큰(`status-*`)과 `primary-container`만 쓴다.
  - **힘 그래프**: 반발력(`GRAPH_TUNING.charge`)을 크게(-1500) 두어 원이 한가운데 뭉치지 않게 한다. 화면 맞춤의 최소 배율(0.3) 안에 들어야 하므로 더 키우면 가장자리가 잘린다.
- **Fill screen (처리 현황)**: 데스크톱에서 표 패널이 화면 아래(사이드바 아래 끝)까지 채우고, 표 행만 패널 안에서 스크롤한다(`.page-fill`). 화면 제목·보기 탭·필터·표 머리(sticky)·쪽 이동은 그 자리에 있다. 쪽 이동 줄은 챗봇 런처에 가리지 않게 오른쪽을 비운다(`md:pr-24`).

