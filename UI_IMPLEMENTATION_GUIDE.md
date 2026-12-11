# UI Implementation Guide: DataSentry

> **Status**: Approved Art Direction & Design Specification  
> **Source Stitch Project**: `projects/5920925732692717919`  
> **Design System Asset**: `assets/1100962405404213096`  
> **Author**: Antigravity UI Art Direction Agent  
> **Important Note**: Stitch screen generations represent design prototypes and visual source-of-truth. Production frontend implementation uses React + TypeScript + Vite + Tailwind CSS + Lucide React + Recharts following this guide.

---

## 1. Executive Art Direction & Selected Concept
- **Approved Direction Name**: **Direction 1 — Ledger-Grade Audit Cockpit**
- **Design Philosophy**: High-signal, low-chrome financial operations workspace modeled on institutional close tools. Prioritizes rapid exception triage, crisp tabular numerals, strict client scope separation, and transparent separation of deterministic accounting math from AI-assisted investigation.
- **Target Audience & Mental Model**: CA firm associates, senior accountants, and audit reviewers reconciling client bank statements against cashbooks across multiple entities.
- **Visual Posture**: Structured Utility Cockpit (Compact-Balanced density, light-first `#F8FAFC` / `#FFFFFF` surfaces, `1px #E2E8F0` hairlines, `4px–6px` geometry).

---

## 2. Global Design System Tokens

*(Full color, typography, and component token tables are documented in [DESIGN_SYSTEM.md](./DESIGN_SYSTEM.md).)*

- **Fonts**: `Inter` (UI + `tabular-nums`) and `JetBrains Mono` (exception IDs, source row IDs, reference codes, audit hashes).
- **Primary Accent**: `#2563EB` (`#1D4ED8` hover)
- **Surfaces**: `#F8FAFC` canvas, `#FFFFFF` surface, `#F1F5F9` subtle surface, `#E2E8F0` borders.
- **Semantics**: Success `#15803D`, Warning `#B45309`, Danger `#B91C1C`.

---

## 3. Screen Inventory & Generated Stitch Prototypes

| Screen Name | Screen Type | Stitch Screen ID | Resource Name | Key Components & Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **Overview Dashboard** | Main Workspace | `4ee1712be50840bf8458714d5863b64d` | `projects/5920925732692717919/screens/4ee1712be50840bf8458714d5863b64d` | 5 real-data KPIs, 6-month Reconciled vs Exceptions chart, Status Overview, Recent Runs, Priority Exceptions queue |
| **Reconciliation Workbench** | Split Cockpit | `e25e8e0bc65e434a8717f5822662c84b` | `projects/5920925732692717919/screens/e25e8e0bc65e434a8717f5822662c84b` | 9-metric bridge strip, tabbed queue (Exceptions/Matched/Unmatched/Duplicates), 420px Evidence & Approval Inspector |
| **Step 4: Column Mapping** | Guided Wizard | `9fc33379ace64a41b630a739c342d3df` | `projects/5920925732692717919/screens/9fc33379ace64a41b630a739c342d3df` | 6-stage stepper, side-by-side Bank CSV & Cashbook XLSX mapping tables, confidence badges, 4-row raw data preview |

---

## 4. Component-Level Specifications

### Navigation & App Shell
- **Sidebar**: Fixed collapsible left rail (`240px` expanded, `64px` collapsed) with firm badge (`Apex & Co. Chartered Accountants` / configurable workspace name), 8 navigation routes (`Overview`, `Clients`, `Reconciliation`, `Transactions`, `Exceptions`, `Reports`, `Audit Trail`, `Settings`), and authenticated accountant footer (`A. Mehta, CA` + sign-out).
- **Top Context Bar**: `56px` sticky bar with dynamic breadcrumb, active client/environment badge (`Demo Auth / Sample Mode` when applicable), and `+ Start Reconciliation` quick action.

### Data Tables & Split Workbench
- **Reconciliation Bridge Strip**: Compact horizontal KPI bar displaying `Bank Txns`, `Cashbook Entries`, `Matched`, `Unmatched Bank`, `Unmatched Cashbook`, `Duplicates`, `Amount Discrepancies`, `Bank Charges`, and `Unresolved Variance`.
- **Exception Table + 420px Inspector**: Selecting an exception row highlights it in `#EFF6FF` and updates the right-hand inspector without navigating away. The inspector strictly renders:
  1. **Verified Deterministic Facts**: Side-by-side Bank Statement row vs. Cashbook Ledger row, exact expected vs. actual amounts, and deterministic variance.
  2. **AI Investigation Hypothesis**: Explanation, cited evidence bullets, confidence indicator (`High`/`Medium`/`Low` + `%`), and recommended adjustment.
  3. **Approval Control Bar**: Audit comment input, `Approve Correction`, `Reject`, and `Mark Manually Resolved` actions.

### Reconciliation Refinement Notes (Observed from Stitch Review)
- Ensure column mapping target dropdowns (`Transaction Reference`, `Transaction Date`) have adequate min-width (`170px`) so text never truncates.
- Wrap raw file preview tables in `overflow-x-auto` containers inside mapping cards so wide CSV/XLSX sheets never clip card borders.
- Keep left exception table columns compact (`Exception ID`, `Type`, `Description`, `Variance`, `Confidence`, `Status`) so all columns stay legible alongside the `420px` inspector at `1366px` and `1440px` viewports.

---

## 5. Responsive Breakpoint Matrix

| Breakpoint | Target Screen | Layout Behavior | Navigation Adaptation |
| :--- | :--- | :--- | :--- |
| **Desktop (`>= 1280px`)** | Full Audit Cockpit | Persistent `240px` sidebar + 2-pane split workbench (`62%` table / `38%` inspector) | Expanded sidebar (collapsible to `64px`) |
| **Laptop (`1024px–1279px`)** | Compact Cockpit | Collapsible sidebar defaults compact (`64px` or toggleable) + split workbench (`380px` inspector) | Rail or toggleable sidebar |
| **Tablet (`768px–1023px`)** | Stacked + Drawer | Single-column tables; Evidence Inspector opens as slide-over drawer | Collapsible overlay drawer |
| **Mobile (`< 768px`)** | Linear Mobile View | Single-column KPIs & horizontally scrollable tables; full-screen inspector sheet | Top mobile bar + slide-in nav drawer |
