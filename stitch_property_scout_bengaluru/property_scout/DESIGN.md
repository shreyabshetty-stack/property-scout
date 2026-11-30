---
name: Property Scout
colors:
  surface: '#fcf8fb'
  surface-dim: '#dcd9dc'
  surface-bright: '#fcf8fb'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#f6f3f5'
  surface-container: '#f0edef'
  surface-container-high: '#eae7ea'
  surface-container-highest: '#e4e2e4'
  on-surface: '#1b1b1d'
  on-surface-variant: '#414844'
  inverse-surface: '#303032'
  inverse-on-surface: '#f3f0f2'
  outline: '#717973'
  outline-variant: '#c1c8c2'
  surface-tint: '#3f6653'
  primary: '#012d1d'
  on-primary: '#ffffff'
  primary-container: '#1b4332'
  on-primary-container: '#86af99'
  inverse-primary: '#a5d0b9'
  secondary: '#2c694e'
  on-secondary: '#ffffff'
  secondary-container: '#aeeecb'
  on-secondary-container: '#316e52'
  tertiary: '#152b1c'
  on-tertiary: '#ffffff'
  tertiary-container: '#2a4131'
  on-tertiary-container: '#93ad98'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#c1ecd4'
  primary-fixed-dim: '#a5d0b9'
  on-primary-fixed: '#002114'
  on-primary-fixed-variant: '#274e3d'
  secondary-fixed: '#b1f0ce'
  secondary-fixed-dim: '#95d4b3'
  on-secondary-fixed: '#002114'
  on-secondary-fixed-variant: '#0e5138'
  tertiary-fixed: '#cee9d3'
  tertiary-fixed-dim: '#b3cdb7'
  on-tertiary-fixed: '#092012'
  on-tertiary-fixed-variant: '#354c3b'
  background: '#fcf8fb'
  on-background: '#1b1b1d'
  surface-variant: '#e4e2e4'
typography:
  display:
    fontFamily: Inter
    fontSize: 40px
    fontWeight: '600'
    lineHeight: 48px
    letterSpacing: -0.022em
  headline-lg:
    fontFamily: Inter
    fontSize: 32px
    fontWeight: '600'
    lineHeight: 38px
    letterSpacing: -0.021em
  headline-lg-mobile:
    fontFamily: Inter
    fontSize: 26px
    fontWeight: '600'
    lineHeight: 32px
    letterSpacing: -0.018em
  headline-md:
    fontFamily: Inter
    fontSize: 22px
    fontWeight: '600'
    lineHeight: 28px
    letterSpacing: -0.017em
  headline-sm:
    fontFamily: Inter
    fontSize: 17px
    fontWeight: '600'
    lineHeight: 22px
    letterSpacing: -0.015em
  body-lg:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: 24px
    letterSpacing: -0.011em
  body-md:
    fontFamily: Inter
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 20px
    letterSpacing: -0.006em
  body-sm:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
    letterSpacing: 0em
  label-md:
    fontFamily: Inter
    fontSize: 13px
    fontWeight: '500'
    lineHeight: 18px
    letterSpacing: -0.005em
  label-sm:
    fontFamily: Inter
    fontSize: 11px
    fontWeight: '500'
    lineHeight: 14px
    letterSpacing: 0.02em
  mono-data:
    fontFamily: JetBrains Mono
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 16px
    letterSpacing: -0.01em
  mono-metric:
    fontFamily: JetBrains Mono
    fontSize: 14px
    fontWeight: '500'
    lineHeight: 18px
    letterSpacing: -0.02em
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  gutter: 1.25rem
  gutter-desktop: 1.5rem
  margin: 1rem
  margin-tablet: 1.5rem
  margin-desktop: 2.5rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 1rem
  space-lg: 1.5rem
  space-xl: 2.25rem
---

## Brand & Style

This design system establishes an Apple-inspired architectural editorial interface for an AI-native real estate scouting assistant in Bengaluru. The target audience comprises discerning tech professionals, expatriates, and modern urbanites seeking rental homes across hyper-dense, rapidly evolving micro-markets (such as Indiranagar, Koramangala, and Outer Ring Road).

The visual language draws heavily from macOS Sonoma and iPadOS interface design conventions: pristine neutrality, surgical typography, expansive canvas whitespace, and tactile control clarity. The design posture replaces informal conversational tropes with calm, institutional intelligence. No emoji or illustrative whimsy is permitted. Visual authority is achieved through structural restraint, tabular precision, and deliberate botanical accents that evoke Bengaluru's historic garden-city legacy against its high-tech landscape.

## Colors

The palette operates on calibrated levels of brightness and architectural neutrality:

- **Canvas & Primary Surfaces**: Pure white (`#ffffff`) serves as the base plane for cards and primary inspection panels.
- **Secondary Surfaces & Shell**: Cool institutional grey (`#f5f5f7`) grounds sidebar rails, master search strips, and underlying page canvases.
- **Borders & Separators**: Hairline strokes configured strictly at `rgba(0, 0, 0, 0.08)`. For high-density divider lines inside tables and metrics panels, use `rgba(0, 0, 0, 0.05)`.
- **Text & Foreground**: Primary body and headlines utilize `#1d1d1f`. Secondary metadata, telemetry labels, and assistive text use `#6e6e73`.
- **Accent Strategy**: 
  - Primary Brand Accent: Deep architectural forest green (`#1b4332`), applied to high-intent actions, primary interactive states, and active navigation nodes.
  - Secondary Accent: Mid-tone forest green (`#2d6a4f`), applied to secondary focus states, key map pin anchors, and progress rings.
  - Telemetry & Status Mint: Soft mint green background (`#d8f3dc`) paired with deep green text (`#1b4332`) for availability confirmations, deposit verifications, and verified listing chips.

## Typography

Typography relies on a clean, geometric sans-serif baseline executed in Inter, paired with JetBrains Mono for system metrics, reference identifiers, and geospatial coordinates.

Key typographical guidelines:
- **Tabular Figures**: Force `font-feature-settings: "tnum" 1, "cv05" 1` across all rental figures, deposit calculations, square footage displays, and metro travel-time estimations to guarantee vertical alignment in lists and comparisons.
- **Monospace Telemetry**: Use JetBrains Mono exclusively for rental agreement hash IDs, scout run IDs, commute transit latency stamps (`ETA 24m | BLR-ORR`), and building floor plans.
- **Hierarchy Hierarchy Rules**: Headlines favor tight tracking (`letter-spacing: -0.02em`) to mirror macOS title bars and Apple HIG typography. Never apply uppercase transform to titles; preserve standard title capitalization or sentence casing.

## Layout & Spacing

The layout employs a fixed-pane master-detail structure on desktop, transitioning into a single-column adaptive stack on mobile devices.

- **Desktop (1280px and above)**: Three-pane layout consisting of a fixed utility navigation sidebar (260px), a fluid filter-and-feed column (min 420px, max 540px), and a continuous interactive geospatial canvas filling the remaining viewport.
- **Tablet (768px - 1279px)**: Split-screen orientation with a persistent bottom control bar, folding the primary map into a sliding backdrop or collapsible side sheet.
- **Mobile (< 768px)**: Single-column feed with a docked top search inspector and a persistent bottom navigation sheet.

Margins and interior paddings strictly respect an 8pt architectural rhythm. Component interiors must preserve expansive negative space to emphasize structural clarity and high-end curation.

## Elevation & Depth

Visual separation does not rely on heavy drop shadows. Hierarchy is generated through subtle boundary contrast and soft, ambient illumination:

- **Level 0 (Floor/Canvas)**: Secondary surface `#f5f5f7`, completely flat with zero shadow.
- **Level 1 (Card & Content Blocks)**: Surface `#ffffff`, framed with a 1px border of `rgba(0, 0, 0, 0.08)`. Shadow is ambient and diffused: `0 1px 3px rgba(0, 0, 0, 0.04), 0 4px 12px rgba(0, 0, 0, 0.02)`.
- **Level 2 (Floating Inspect Panels & Popovers)**: Surface `#ffffff` or `rgba(255, 255, 255, 0.85)` with `backdrop-filter: blur(20px) saturate(180%)`. Border is 1px `rgba(0, 0, 0, 0.08)`. Shadow: `0 8px 24px rgba(0, 0, 0, 0.06), 0 2px 6px rgba(0, 0, 0, 0.04)`.
- **Level 3 (Modal Sheets & Key Detail Dialogs)**: Surface `#ffffff`. Hairline border with deep, low-opacity ambient blur: `0 20px 48px rgba(0, 0, 0, 0.09), 0 4px 12px rgba(0, 0, 0, 0.05)`.

## Shapes

The design follows Apple-style rounded rects (`roundedness: 2`, where base controls utilize 8px / 0.5rem radius, cards utilize 16px / 1rem radius, and parent modals utilize 24px / 1.5rem radius). 

Interactive chips, micro-status tags, and quick-filter pills employ a continuous pill shape (`border-radius: 9999px`) to maintain contrast with the structural geometry of property cards and media viewports.

## Components

- **Buttons**:
  - *Primary*: Background `#1b4332`, text `#ffffff`, radius 8px, hover background `#2d6a4f`, active compression effect (`transform: scale(0.98)`). No outline.
  - *Secondary*: Background `#f5f5f7`, text `#1d1d1f`, 1px border `rgba(0, 0, 0, 0.08)`. Hover background `#ebebed`.
  - *Ghost / Action*: Transparent background, `#1d1d1f` text, hover background `rgba(0, 0, 0, 0.04)`.

- **Pill Badges & Chips**:
  - *Active Status*: `#d8f3dc` background, `#1b4332` label, 9999px pill radius, padding `4px 10px`, typography `label-sm`.
  - *Filter Pill*: `#ffffff` background, 1px border `rgba(0, 0, 0, 0.08)`, `#1d1d1f` label. When selected: `#1b4332` background with `#ffffff` label.

- **Property Cards**:
  - Pure `#ffffff` surface, 16px radius, enclosed by a 1px border of `rgba(0, 0, 0, 0.08)`.
  - Aspect-ratio 16:10 image container at the top with 12px inset or clean top clip.
  - Interior padding of `16px`. Price tag displayed using `headline-md` with tabular numerals.

- **Inputs & Search Controls**:
  - Height 40px, background `#ffffff` (or `#f5f5f7` inside toolbars), radius 8px.
  - Border: 1px `rgba(0, 0, 0, 0.08)`. Focus: 1px `#1b4332` with a 2px outer halo of `rgba(27, 67, 50, 0.15)`.
  - Precise 16px vector stroke icons anchored left.

- **Checkboxes & Radios**:
  - 18px dimensions, 4px corner radius for checkboxes, circular for radios.
  - Unchecked: 1px border `rgba(0, 0, 0, 0.20)`. Checked: `#1b4332` fill with crisp white vector checkmark.

- **Commute & Telemetry Widget**:
  - Dedicated micro-component rendering transit routes to major Bengaluru tech clusters (e.g., Manyata, Bagmane, Electronic City).
  - Background `#f5f5f7`, 8px radius, incorporating monospace travel durations and a botanical line indicator.