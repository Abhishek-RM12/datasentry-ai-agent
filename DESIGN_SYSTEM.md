# Design System: DataSentry

> **Design Direction**: Ledger-Grade Audit Cockpit (Approved Direction 1)  
> **Stitch Project**: `projects/5920925732692717919`  
> **Stitch Design System Asset**: `assets/1100962405404213096`  
> **Appearance**: Light-First High-Signal Financial Operations UI

---

## 1. Design Principles

1. **Precision Over Ornamentation**: Crisp `1px` structural borders, flat surface layering, and zero heavy drop shadows keep attention on financial figures, variance deltas, and evidence provenance.
2. **Fact vs. Inference Separation**: Deterministic accounting facts (source amounts, row IDs, exact differences) are visually separated from AI-assisted investigation hypotheses (confidence scores, cited evidence, suggested adjustments).
3. **Tabular Numeric Alignment**: Every monetary value, percentage, date, and transaction count uses `font-variant-numeric: tabular-nums` and right alignment in tables so columns scan vertically without jitter.
4. **Restrained Semantic Signals**: Green, amber, and red are reserved strictly for financial reconciliation states, materiality flags, and approval outcomes.

---

## 2. Color System

### Surface & Neutral Palette
| Token | Hex | CSS Variable | Usage |
| :--- | :--- | :--- | :--- |
| Canvas Background | `#F8FAFC` | `--bg-canvas` | App workspace background behind cards |
| Surface Primary | `#FFFFFF` | `--bg-surface` | Cards, data tables, sidebar, inspector drawer |
| Surface Subtle | `#F1F5F9` | `--bg-subtle` | Table headers, secondary panels, hover rows |
| Border Default | `#E2E8F0` | `--border-default` | Card borders, table gridlines, dividers |
| Border Strong | `#CBD5E1` | `--border-strong` | Input borders, interactive controls |
| Text Primary | `#0F172A` | `--text-primary` | Headings, monetary totals, primary table cells |
| Text Secondary | `#475569` | `--text-secondary` | Supporting copy, table sub-labels |
| Text Muted | `#64748B` | `--text-muted` | Column headers, timestamps, captions |

### Brand & Semantic Palette
| Token | Hex | Tint Background | Usage |
| :--- | :--- | :--- | :--- |
| Primary Accent | `#2563EB` | `#EFF6FF` (`#DBEAFE` border) | Primary CTAs, active nav indicator, active tab |
| Primary Hover | `#1D4ED8` | — | Primary button hover state |
| Success (Restrained) | `#15803D` | `#F0FDF4` (`#BBF7D0` border) | Matched records, Approved, Completed runs |
| Warning (Restrained) | `#B45309` | `#FFFBEB` (`#FDE68A` border) | Awaiting Approval, Date Drift, Verify Mapping |
| Danger / Discrepancy | `#B91C1C` | `#FEF2F2` (`#FECACA` border) | Unresolved Discrepancy, Critical Exception, Rejected |
| Info / Investigating | `#1E40AF` | `#EFF6FF` (`#BFDBFE` border) | Auto-Detected, Investigating, Correction Suggested |

---

## 3. Typography

- **Primary UI & Financial Sans**: `Inter`, system-ui, `-apple-system`, sans-serif
- **Monospace Provenance**: `JetBrains Mono`, ui-monospace, SFMono-Regular, monospace
- **Numeric Discipline**: `.tabular-nums { font-variant-numeric: tabular-nums; }` applied globally to all financial amounts, balances, deltas, dates, and KPI counters.

| Role | Size / Line-Height | Weight | Tracking | Usage |
| :--- | :--- | :--- | :--- | :--- |
| `page-title` | `22px / 28px` | `600` | `-0.02em` | Top-level view headings |
| `kpi-value` | `24px / 30px` | `600` | `-0.02em` | Dashboard summary metrics (`tabular-nums`) |
| `section-title` | `15px / 22px` | `600` | `-0.01em` | Card headers, inspector sections |
| `body-default` | `14px / 20px` | `400` | `0` | Form labels, evidence explanations, notes |
| `table-cell` | `13px / 18px` | `400` | `0` | Ledger & exception grid rows |
| `table-header` | `11px / 16px` | `600` | `0.04em` | Uppercase column headers (`#64748B`) |
| `mono-id` | `12px / 16px` | `500` | `0` | `EXP-001`, `BNK-4491`, `CB-9104`, audit hashes |

---

## 4. Spatial Grid, Radius & Elevation

- **Base Unit**: `4px` (`0.25rem`), primary layout rhythm in `8px` increments (`8px`, `12px`, `16px`, `20px`, `24px`).
- **Border Radius**:
  - Cards & Panels: `6px` (`rounded-md`)
  - Buttons, Inputs, Badges & Table Pills: `4px` (`rounded`)
  - Modals & Slide-Over Drawers: `8px` (`rounded-lg`)
- **Elevation**:
  - Default Cards & Tables: Flat `1px solid #E2E8F0`, zero shadow.
  - Popovers, Dropdowns & Drawers: `0 4px 12px rgba(15, 23, 42, 0.08)` + `1px solid #E2E8F0`.

---

## 5. Core Component Tokens

- **Sidebar Shell**: `240px` expanded / `64px` collapsed (`#FFFFFF`, `border-right: 1px solid #E2E8F0`). Active item uses `#EFF6FF` background with `3px` left `#2563EB` accent or `#2563EB` icon/text tint.
- **Top Sticky Context Bar**: `56px` height (`#FFFFFF`, `border-bottom: 1px solid #E2E8F0`), houses route breadcrumbs, active client scope badge, Demo Mode indicator (when active), and primary `+ Start Reconciliation` CTA.
- **Data Tables**: Header row `#F8FAFC`, `1px solid #E2E8F0` horizontal dividers, `38px–42px` row height, hover tint `#F8FAFC`, selected inspection row `#EFF6FF` with `2px` left `#2563EB` bar.
- **Status Badges**: Compact `22px` height, `4px` radius, `1px` tinted border, `11px` medium/semibold label—never oversized pill bubbles.
- **Buttons**: `36px` standard height (`32px` compact table action), `4px` radius, clear focus-visible ring (`ring-2 ring-blue-600/30`).
