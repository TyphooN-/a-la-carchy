---
version: alpha
name: A La Carchy
description: A quiet, scan-first privacy utility for Omarchy.
colors:
  primary: "#38BDF8"
  on-primary: "#0F172A"
  surface: "#0F172A"
  on-surface: "#E2E8F0"
  muted: "#94A3B8"
  success: "#86EFAC"
  warning: "#FCD34D"
  danger: "#FCA5A5"
typography:
  title:
    fontFamily: monospace
    fontWeight: 700
  body:
    fontFamily: monospace
    fontWeight: 400
omitted:
  rounded: No drawn borders; use text checkboxes and a focus marker.
  spacing: All spacing uses the terminal cell and line grid.
  components: Semantic text roles rather than background-painted controls.
---

## Overview

Minimal utility: calm, legible, and candid. People arrive to see what Omarchy keeps, remove what they do not use, and understand what a change cannot protect. Start with inspection, never installation or a prompt for elevation.

## Signature Element

The W10Privacy-style checklist keeps `[X]` for staged actions and `[ ]` for actions left alone. The count includes staged actions across categories, not read-only launcher rows. Browsing and staging never run changes; one final preview names the actual package, setting and history effects. Separate vault access, download, and removal so the user never mistakes installing KeePassXC for copying a vault.

## Colors

Use the terminal's own foreground and background by default. The palette names optional reference roles for dark terminals; use no painted backgrounds. If adding color, use standard ANSI alternatives for constrained terminals and plain text under `NO_COLOR` or redirected output. Status never depends on color.

## Typography

Use the user's terminal monospace font. Bold is optional; labels and whitespace carry hierarchy without formatting. Avoid width-dependent icons and mixed glyph columns.

## Layout

One column, with a category strip at the top, the focused checklist in the middle, and key hints at the bottom. Whitespace separates groups. Keep recording and recovery separate from permanent cleanup, and keep package errors local to that category. The checklist scrolls to keep the focused row visible. Narrow terminals clip the checked row's label, not its checkmark; the plain-text preview keeps full labels in scrollback. Use an alternate screen while staging only.

When the terminal is too small to show the checklist, only Quit responds. Resize to resume editing without losing staged choices.

## Elevation & Depth

Flat terminal text; no cards, decorative separators, or shadows.

## Shapes

No drawn containers. Use aligned prefixes and stable short labels.

## Components

Health lines say `OK`, `Absent`, `Review`, or `Unknown`; missing evidence is never a pass. Task rows include the action and any unavailable condition. A preview names the exact effects and side effects. A refusal states the reason and the next safe step. Success means a readback, not merely a child command returning zero.

The Launchers category is a read-only inventory in this release. Show whether each recognized launcher is available, set aside, or in conflict. Do not infer window or browser state from a filename or present a missing list as a clean system. These rows have no checkbox and cannot be staged; Hide/Restore is deferred. Launcher files, icons, browser data and shortcuts are left alone.

Desktop lists the optional Signal startup rule and its owned removal. Neither is preselected. The preview names the affected window classes and personal Lua file; it does not claim to have changed or inspected the running compositor.

## Motion & Interaction

Tab or Left/Right changes category, Up/Down moves focus, and Space toggles actionable rows only. `S` saves all choices, `A` leaves the staging screen for the batch preview, and `Q` quits. Enter alone does not apply. An empty confirmation goes back to editing. Require a fresh typed approval for the entire batch, naming vault readiness and permanent deletion when relevant. Use normal terminal settings for the confirmation and any package-manager prompts. CLI previews remain plain text.

## Do's and Don'ts

- Show `Scan`, `Preview`, and `Apply` as distinct states. Don't bury risks in a second menu.
- Keep status output short by default, with named details. Don't claim anonymity or total privacy.
- Don't open an account, export a vault, upload diagnostics, or run updates during a scan.

## Accessibility Constraints & Accepted Debt

The focus marker and checkmarks work without color. Text in the checklist is ASCII so cells align on common terminals; unsupported launcher names are not guessed. Noninteractive output stays plain and includes the full preview without escape sequences. Screen-reader testing remains separate from the PTY check.

## Research Log

The legacy A La Carchy nested configurator provides the comparison baseline; the local OMH `dev-tool` palette supplied the optional Slate Console reference. No new desktop GUI toolkit or external design service is needed for this terminal workflow.
