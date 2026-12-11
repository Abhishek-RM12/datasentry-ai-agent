# Motion & Loading Specification: DataSentry

> **Status**: Ready for Implementation (Level 1: Subtle — Financial Operations Standard)  
> **Target Application**: SaaS Financial Reconciliation & Audit Workspace  
> **Motion Intensity Level**: Level 1: Subtle (Restrained & Functional)  
> **Loading Architecture**: Hybrid Coordinated Pattern (No Full-Screen Preloader + CLS-Free Content Skeletons + Live Stage Pipeline)  
> **Primary Technology Stack**: Pure CSS Transitions & Keyframes + React State (`0 KB` extra animation dependencies)

---

## 1. Internal Motion & Loading Evaluation

### Motion Intensity: Level 1 (Subtle)
1. **Project Type & Core Mission**: High-precision financial reconciliation workspace requiring rapid numeric scanning and zero distraction.
2. **Target Audience**: CA associates and managing partners in focused audit sessions (`30–90 min`).
3. **Brand Personality**: Authoritative, calm, transparent, deterministic.
4. **Approved Visual Design**: Direction 1 (Ledger-Grade Audit Cockpit) — sharp `4px–6px` geometry, `1px` hairlines, tabular numerals.
5. **Content Structure**: Persistent shell + dense data tables + 420px Evidence Inspector + guided 6-stage reconciliation workflow.
6. **UX Requirements**: Motion must communicate system state (upload transfer, backend stage progression, exception status updates, drawer transitions) without delaying access to numbers.
7. **Technical Stack**: React + Tailwind CSS transitions (`transform`, `opacity`, `border-color`, `background-color`).
8. **Performance**: `60fps` compositor-only animations; `0.00` Cumulative Layout Shift (CLS).

### Loading Strategy (per `loading-animation-selector`)
- **Initial App Load**: **No Preloader** (`FCP < 500ms`). Accountants enter the workspace immediately with zero splash-screen gating.
- **Data Fetching (Tables / KPIs)**: **Content-Level Skeleton Shimmer** matching exact card/row heights (`CLS = 0`).
- **File Upload**: **Real Transfer Progress Bar** driven by actual upload events (`XMLHttpRequest`/`axios` `onUploadProgress`), never fake `setInterval` timers.
- **Reconciliation Execution (Step 5)**: **Real Stage-Driven Pipeline Stepper** polling or streaming actual backend processing milestones (`Reading -> Validating -> Normalizing -> Matching -> Detecting Discrepancies -> Investigating Exceptions -> Preparing Results`).

---

## 2. Motion System Tokens

| Token | Value | Purpose |
| :--- | :--- | :--- |
| `--motion-instant` | `100ms` | Checkbox ticks, badge state tints, row highlight |
| `--motion-micro` | `160ms` | Button hover/press, input focus ring, tab switch |
| `--motion-standard` | `220ms` | Sidebar collapse/expand, slide-over inspector drawer, modal fade/scale |
| `--motion-toast` | `240ms` | Toast notification enter/exit slide |
| `--ease-standard` | `cubic-bezier(0.2, 0.0, 0, 1.0)` | Drawers, sidebar rail, route transitions |
| `--ease-snappy` | `cubic-bezier(0.16, 1, 0.3, 1)` | Toasts, dropdown menus, status pill updates |

---

## 3. Component Choreography & Static Isolation

### Animated Surfaces (Communicating State)
- **Sidebar Collapse/Expand**: Smooth `220ms` width transition (`240px <-> 64px`) with label opacity crossfade.
- **Page / Route Container**: Subtle `150ms` opacity fade (`0.94 -> 1`) on route mount—never blocks interaction.
- **File Upload Progress**: Determinate progress bar width driven by real upload percentage + crisp `160ms` file card mount.
- **Processing Stage Pipeline**: Step icon transitions from `pending` -> `active` (restrained `#2563EB` pulse ring) -> `completed` (`#15803D` check) strictly as backend stages complete.
- **Inspector / Mobile Drawer**: `220ms` `translateX` slide + backdrop opacity fade.
- **Exception Approval Feedback**: Brief `160ms` status badge transition (`Awaiting Approval` -> `Approved` / `Rejected` / `Resolved`) + corner toast confirmation.

### Explicitly Static Surfaces (Never Animated)
- **Financial Amounts & Table Rows**: Monetary figures, deltas, and table cell grids never slide, bounce, or count-up artificially so numbers remain immediately readable.
- **Active Form Inputs & Column Mapping Selects**: Zero motion during active editing.
- **Audit Trail Entries & Error Banners**: Immediate, stationary visibility for compliance and urgent alerts.

---

## 4. Accessibility & Reduced Motion Protocol
- Global CSS rule in `index.css`:
  ```css
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      animation-duration: 0.01ms !important;
      animation-iteration-count: 1 !important;
      transition-duration: 0.01ms !important;
      scroll-behavior: auto !important;
    }
  }
  ```
- All loading indicators include `role="status"` and `aria-live="polite"`.
