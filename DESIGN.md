---
version: 1.0
name: Hisab — Oura × Indian Bahi-Khata
base: oura (https://getdesign.md/oura/design-md)
description: >-
  Synthesizes Oura's warm-paper field-journal calm (khadi cream canvas, white
  elevated cards, thin editorial serif paired with a clean grotesque, pill CTAs,
  and generous vertical breathing room) with Indian print & ledger heritage
  (bahi-khata sindoor red primary CTA, double-rule ledger stitching, haldi-ochre
  warning washes, Indian lakh/crore rupee grouping, and trilingual Anek Odia,
  Devanagari, and Latin typography).

colors:
  primary: "#a6341b"        # Bahi Sindoor — replaces Oura blue as the single decisive CTA color
  primary-hover: "#8e2b15"
  on-primary: "#ffffff"
  stone: "#4a4741"          # Oura warm taupe-brown workhorse neutral
  on-stone: "#ffffff"
  clay: "#6b443d"           # Geru clay — bahi-khata ledger rules & overdue accents
  espresso: "#39221e"
  gold: "#af751b"           # Haldi / turmeric gold — extra charges & math warnings
  ochre: "#bc924c"
  gold-tint: "#f8efd9"      # Warm turmeric wash for "Worth checking" & math alerts
  gold-deep: "#684d07"      # High-contrast ink on turmeric wash
  forest: "#224228"         # Neem / tulsi deep green — verified "Edited by you" & calm countdown
  olive: "#5c6f5d"
  sage-tint: "#e9efe5"
  canvas: "#f7f1e8"         # Unbleached khadi cream — default resting page surface
  canvas-warm: "#efe7da"    # Stub lower band & quiet inset wells
  surface: "#ffffff"        # Elevated cards (bill stub, spoken audio, charges, Voice Lab)
  hairline: "#e1dcd3"       # 1px warm paper divider
  silver: "#cccac7"
  ink: "#1c1b1a"            # Kajal lampblack — primary reading & display ink
  ash: "#6e6b66"            # Accessible secondary caption grey on cream/white
  error: "#c9331d"

typography:
  display-family: '"Newsreader", "Anek Odia", "Anek Devanagari", Georgia, serif'
  sans-family: '"Anek Latin", "Anek Odia", "Anek Devanagari", system-ui, sans-serif'

rounded:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 24px
  xl: 40px
  full: 9999px

spacing:
  xxs: 4px
  xs: 8px
  sm: 12px
  md: 16px
  lg: 24px
  xl: 32px

motion:
  ease-out: "cubic-bezier(0.23, 1, 0.32, 1)"
  ease-in-out: "cubic-bezier(0.77, 0, 0.175, 1)"
  ease-drawer: "cubic-bezier(0.32, 0.72, 0, 1)"
---

## Design Principles

1. **Khadi paper resting state, white elevated slips:** Every screen rests on `--color-canvas` (`#f7f1e8`), never stark white. Pure white (`--color-surface`) is reserved for tactile slips sitting on the table—the bill stub, the Listen Along card, and the charges ledger.
2. **One Bahi Sindoor action per moment:** `--color-primary` (`#a6341b`) replaces Oura's cobalt blue with traditional Indian account-book (*bahi-khata*) sindoor red, used strictly on primary pill CTAs (`Scan a bill`, `Play explanation`, `Save vote`, `Download image`). Secondary controls use `--color-stone` (`#4a4741`) outline pills (`border-radius: 9999px`).
3. **Serif for scale & feeling, trilingual Anek for facts:** **Newsreader** (open-source substitute for Oura's *Editorial New*, optical size enabled, weights `300–500`) renders the masthead, section titles, and the hero Rupee total; **Anek Latin + Anek Odia + Anek Devanagari** carries all Odia (`od-IN`), Hindi (`hi-IN`), and English (`en-IN`) facts, labels, and spoken transcripts.
4. **Haldi & Neem semantic washes, never colour alone:** Warnings (`Worth checking`, math mismatches, `Check on bill`) pair explicit plain-language badges with Oura's turmeric-gold ramp (`--color-gold-tint` + `--color-gold-deep`); user-verified corrections (`Edited by you`) and healthy due-date countdowns use `--color-sage-tint` + `--color-forest`.
5. **Phone-first 1 → 8 hierarchy:**
   1. Language picker, `Scan a bill` pill CTA, and Sarvam privacy notice
   2. Large Rupee amount & printed due date with days-left pill on a double-ruled, perforated *bahi* stub
   3. Listen Along play button with synchronized per-field & transcript highlighting
   4. Math mismatch, `Worth checking`, and `Check on bill` warnings
   5. Charges ledger, units, and billing period with zoomable Evidence Lens
   6. Inline editing for amount and due date
   7. Collapsible blind Voice Lab
   8. Quiet footer tools: Glossary, Bill Comparison, Share Card & Calendar Reminder, Delete Scan
6. **Emil Kowalski interaction discipline:**
   - Explicit property transitions (`transform`, `opacity`, `background-color`, `border-color`) under `250ms` (`320ms` `--ease-drawer` for the mobile bottom sheet)—never `transition: all`, never `ease-in`.
   - Tactile `:active` feedback (`scale(0.97)` on pill buttons, `scale(0.99)` on wide ledger rows).
   - `@media (hover: hover) and (pointer: fine)` gating on all hover states.
   - `@starting-style` staggered section entrances (`scale(0.985)` + `translateY(8px)`, never `scale(0)`) and full `@media (prefers-reduced-motion: reduce)` support.
