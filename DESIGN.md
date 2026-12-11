# Northstar design system

Proposal v0.3 · 11 December 2026 · written against `XlordCodes/northstar-crm` at `main` (d31ed4c)

Status: proposal only. Nothing in the app has been changed. This document is the thing to approve before any file under `crm_frontend/` moves.

Companion files in `docs/design/`, generated from the same token sheet so they cannot drift from this text:

- `dashboard.png`: the Dashboard screen (sidebar, command search, KPI row, Northstar AI, Recent activity) restyled under this system, 2x render
- `system.png`: colour roles, type scale, spacing, components, empty and loading states, motion
- `tokens.css`: the token sheet both renders were produced from, and the reference the Tailwind tokens in section 12 follow

The two renders were produced from a static harness outside this repo that loads `tokens.css`, so they are pictures of the system, not of the running app. The app itself is the implementation in `crm_frontend/`.

---

## 1. What this is

Northstar today has the right bones and three competing skins. `crm_frontend/src/index.css` defines a Material-3 palette export (`--color-primary: #0058be`, `surface-container-*`, `on-primary-fixed`) and then defines `--color-primary` a second time as `hsl(var(--primary))`, which is `0 0% 9%`, near black. Both are live. The sidebar uses `uppercase tracking-widest` labels, avatars are forced to `grayscale`, KPI cards carry a bespoke `shadow-[0_2px_15px_rgba(0,0,0,0.02)]`, and the AI surfaces use the `Sparkles` icon. None of that is wrong on its own. Together it reads as a template rather than a product.

This document replaces all three with one system: neutral chrome, one typeface at two weights, hairlines instead of shadows, hue reserved for state and data, and a plain way of showing what the AI did.

It takes the *register* of modern AI-native CRM and workspace tools, which is: quiet chrome, dense records, small type, muted ink ramp, chroma only where it means something, and an assistant that shows its sources instead of announcing itself. Lightfield was studied as the clearest example of that register. Their layout, palette, typeface and components are not used.

---

## 2. What we took, and where we deliberately diverged

| Dimension | Register we studied | Northstar decision | Why |
| --- | --- | --- | --- |
| Canvas temperature | Cool near-white `#F9F9F9` | Neutral canvas `#F7F7F7`, white panels, grey sunken step | Cooler and neutral by his call. Layers separate by value step, not by temperature, so the chrome stays out of the way of the photography, invoices and screenshots that sit inside records. |
| Interaction hue | Chrome is achromatic, near-black actions | Achromatic actions plus one muted violet accent `#6B4E9E` for focus, links and selection | A CRM needs a visible focus and link hue. Blue is what everyone reaches for and it collides with the info state. Violet sits far enough from positive, attention, risk and info that it is never read as a status, and at 13px it stays restrained rather than decorative. |
| Density | 15px body, generous rows | 13px UI default, 44px rows (32 compact) | Northstar is tables, pipeline and inbox. The reference is a product tour with room to breathe. Density is the point here. |
| Numerals | Mono face used broadly for figures | Inter with `tabular-nums` for every figure; JetBrains Mono only for machine strings | Money and counts read better in the UI face at 13px. Mono earns its place on IDs, phone numbers, filenames and keys, where character-level confusion costs something. |
| Radius | 6px controls, 12px panels | 6px controls, 10px panels, 4px nested, full for pills | A slightly tighter panel radius keeps a dense grid calm. |
| Elevation | Very soft, wide shadows on raised surfaces | Hairline first; `e2` only for things that float above the page | Shadow on every card turns a data grid into mush, and shadows on white-on-canvas add nothing. |
| Label casing | Sentence case throughout | Sentence case, including nav groups and table headers | Northstar currently ships `OPERATIONS`, `ACCOUNT` and tracked-caps column labels. Tracked caps read slower in dense lists and were a Material habit, not a decision. |
| Avatars | Full colour, small | Full colour, no filter | `grayscale` on people is a bug that survived review. People are the record. |
| Status | Tint plus hairline plus word | Same, and a status is never colour alone | Colour-only status fails for roughly one in twelve men and in every printout. |
| AI affordances | Assistant is present but plain | Mono tag, provenance line, drafts that wait for review | The AI here writes to customers over WhatsApp and email. It must look like a colleague with a paper trail, not a magic wand. |
| Motion | Restrained | One easing family, four durations, no shimmer, no bounce | Restraint is cheap to implement and reads as expensive. |
| Layout | Their composition | Not copied. Northstar keeps its own sidebar, topbar, KPI row, assistant panel and activity feed | The system restyles the product northstar already has. It does not rearrange it. |

Not taken from the reference at all: its palette, its typeface (untitledSans is licensed and not ours), its component proportions, its marketing layout, its wordmark, its copy voice.

---

## 3. Principles

1. **Chrome recedes, records lead.** Surfaces, lines and labels are quiet so the customer name, the amount and the message are the loudest things on screen.
2. **Hue is a signal.** Every colour on screen answers one of three questions: what can I act on, what state is this in, what does the data say. If it answers none of them, it is neutral.
3. **One family, two weights.** Inter at 400 and 500. Hierarchy comes from size, tracking and the ink ramp, not from bold.
4. **The hairline before the shadow.** A 1px line does the work of a 40px shadow and costs no attention. Shadows are for things that actually float.
5. **Answers show their work.** Anything the assistant says carries what it read. Anything it writes is a draft until a person sends it.
6. **Dense in the middle, air at the edges.** Tight rows inside panels, generous gutters between them. Density where the work is, calm where the eye rests.

---

## 4. Colour roles

Every token has one job. Nothing in this list is decorative.

### Surface

| Token | Value | Use |
| --- | --- | --- |
| `--canvas` | `#F7F7F7` | App canvas, the area behind panels |
| `--panel` | `#FFFFFF` | Panels, cards, inputs, popovers |
| `--panel-alt` | `#FBFBFB` | Sidebar, secondary rails |
| `--sunken` | `#EFEFEF` | Active nav row, table header, code, quiet chips |
| `--inverse` | `#191A1C` | Toasts, tooltips, primary buttons |

### Ink

| Token | Value | Contrast on panel / canvas | Use |
| --- | --- | --- | --- |
| `--ink` | `#191A1C` | 17.4 / 16.3 | Record names, values, primary text |
| `--ink-2` | `#4A4E55` | 8.4 / 7.8 | Body copy, secondary text, inactive nav |
| `--ink-3` | `#686C73` | 5.3 / 4.9 | Metadata, timestamps, column headers, placeholders |
| `--ink-4` | `#A2A5AC` | 2.5 / 2.3 | Non-text only: quiet icons, disabled glyphs, hairline-adjacent marks |
| `--ink-inverse` | `#FBFAF8` | 16.7 on `--inverse` | Text on inverse surfaces |

Rules: text uses `ink` through `ink-3` only. `ink-4` never carries a word, including a disabled label, which drops to `ink-3` and loses the action instead. `ink-3` is the floor for anything a person must read, and it passes AA on every surface in the ramp, including `--sunken` (4.59) and the canvas (4.92).

### Line

| Token | Value | Use |
| --- | --- | --- |
| `--line` | `#E4E4E4` | Default hairline: table rows, panel borders, dividers |
| `--line-strong` | `#D4D4D4` | Input borders, secondary button border, focus-adjacent emphasis |
| `--line-inverse` | `#33353A` | Dividers on inverse surfaces |

Hairlines are decoration, not information. Never let a 1px line be the only thing that says where a cell begins or what is selected.

### Accent, interaction only

| Token | Value | Contrast | Use |
| --- | --- | --- | --- |
| `--accent` | `#6B4E9E` | 6.5 on panel, 6.1 on canvas, 5.7 on `--sunken` | Links, focus ring, active tab, table row selection, AI tag |
| `--accent-ink` | `#5A3F86` | 7.1 on `--accent-quiet` | Accent text on a tinted chip |
| `--accent-quiet` | `#EFE9F6` | | Selection tint, AI tag background |

Rules: accent never fills a large surface. No accent-coloured panel headers, no accent gradients, no accent on a chart series unless that series is the one being discussed. Focus rings are `1px --accent` plus a `3px` `rgba(107,78,158,.16)` halo, on every focusable thing, always visible on keyboard focus.

### State

| Token | Value | Tint | Contrast on tint | Meaning |
| --- | --- | --- | --- | --- |
| `--positive` | `#1E6B4C` | `#E6EFE9` | 5.5 | Won, paid, delivered, healthy |
| `--attention` | `#8A5A0B` | `#F7EEDD` | 5.1 | Waiting on someone, quote sent, needs review |
| `--risk` | `#A3261C` | `#F8E8E5` | 6.2 | At risk, failed, overdue, lost |
| `--info` | `#2A4A72` | `#E8EDF4` | 7.7 | Scheduled, in progress, neutral fact |

A state always appears as tint plus hairline plus a word. No bare coloured dot except the system health indicator in the sidebar, which carries its label in the same row.

### Data series

`--data-1 #6B4E9E`, `--data-2 #2A4A72`, `--data-3 #1E6B4C`, `--data-4 #8A6A2F`, `--data-neutral #C9C6BD`.

`--data-1` deliberately shares the accent hue. The eye then links the series under discussion to the thing you can act on, which is the only place this palette repeats a colour. Red stays out of the data ramp entirely so it can only mean risk.

Assign in order, never more than four at once, and keep one hue per entity for the life of a screen. Charts are built from these plus `--data-neutral` for the rest-of-total. No gradients in charts, no rainbow scales, no area fills above 8% opacity. A single-series chart uses `--ink-4` for the line and `--accent` for the final segment or the point under discussion.

Pipeline stages map to `data-2` (New), `data-4` (Contacted), `data-1` (Qualified), `data-3` (Converted), so the stage bar reads left to right from cool to won, and the stage that needs the most attention carries the accent hue.

---

## 5. Type

Family: **Inter** for everything, weights 400 and 500 only. **JetBrains Mono** at 400 for machine strings.

Both are free and already adjacent to the stack northstar ships. Inter is a deliberate keep: it is the face the current app uses, it is well hinted at 11 to 13px, and swapping it would be skin, not language.

| Token | Size / line | Tracking | Weight | Use |
| --- | --- | --- | --- | --- |
| `display` | 30 / 34 | -0.03em | 500 | Page hero, one per screen |
| `title-lg` | 21 / 26 | -0.025em | 500 | Panel group headings, sheet titles |
| `title` | 16 / 22 | -0.02em | 500 | Record names, drawer titles, empty state titles |
| `body-lg` | 15 / 23 | 0 | 400 | Message bodies, long notes, email composition |
| `body` | 13 / 20 | 0 | 400 | Default: table cells, chat answers, form values |
| `label` | 12 / 16 | -0.005em | 500 | Buttons, field labels, column headers, tabs |
| `micro` | 11 / 15 | 0.01em | 500 | Timestamps, owners, captions, nav groups, provenance |
| `mono` | 12 / 16 | 0 | 400 | IDs, phone numbers, filenames, queue keys, keyboard hints |

Rules:

- Negative tracking above 16px only. Below 16px, tracking is zero or +0.01em. This is the whole difference between "designed" and "default".
- No weight above 500 anywhere, including headings and numbers. Bold is the first thing every dashboard reaches for and the fastest way to look generic.
- All figures use `font-variant-numeric: tabular-nums`, including KPI values, money, percentages and dates. Money is written with a currency symbol and a thousands separator, no decimals unless the cents matter.
- Sentence case everywhere. No `text-transform: uppercase` anywhere in the product, including nav group labels, table headers and status pills.
- Body copy max width 72 characters. Table cells truncate with an ellipsis at the column's declared width and never wrap to three lines.
- One name per thing. "Deal", "contact", "lead", "campaign" are not synonyms and are never swapped for rhythm.

---

## 6. Spacing, layout, density

Base unit 4px. Scale: 2, 4, 6, 8, 12, 16, 20, 24, 32, 40, 48, 64. The 2, 6 and 10px steps exist only inside controls; layout gaps use the 4px multiples.

Control heights: `sm 24`, `md 28` (toolbar), `lg 32` (form fields, composer input), `xl 36` (chat composer).

Row heights: `44` comfortable (default), `32` compact. A table picks one and keeps it for the whole table.

Layout:

| Region | Value |
| --- | --- |
| Sidebar width | 232px (currently 256) |
| Topbar height | 52px (currently 64) |
| Page gutter | 18px |
| Gap between panels | 12px |
| Panel padding | 14px to 16px |
| Max content width | 1600px, centred |
| Nav row height | 30px, 6px radius, 9px icon gap |
| Nav group label | `micro`, `--ink-4`, 18px above, 6px below |

Radius: `xs 4` (chips, tags, nested elements), `sm 6` (buttons, inputs, nav rows), `md 10` (panels, cards, popovers), `lg 14` (sheets, modals), `full` (pills, avatars). One radius per nesting level: a 6px control inside a 10px panel inside a 14px sheet.

Elevation:

- `e0` hairline only. Default for every panel and card.
- `e1` `0 1px 2px rgba(25,26,28,.05)`. Panels that sit on the canvas and should feel placed, plus secondary buttons.
- `e2` `0 10px 30px -8px rgba(25,26,28,.16), 0 2px 6px rgba(25,26,28,.05)`. Popovers, sheets, toasts, the command palette. Nothing else.

No coloured shadows. No glow. No inset highlights except the 1px `--line` on a focused input.

---

## 7. Component rules

**Buttons.** Primary is `--inverse` fill with `--ink-inverse` text, one per view region. Secondary is panel fill, `--line-strong` border, `--shadow-e1`. Ghost is text only, for the third choice and for cancel. Destructive is risk text on panel with a risk-tinted border, never a filled red button, and it only becomes a filled button inside a confirmation dialog. Labels are verb phrases in sentence case: "Draft follow-ups", not "Submit". A busy button keeps its label, swaps a 11px ring spinner in on the left, and reserves the label width so nothing jumps.

**Inputs.** 32px tall, 6px radius, `--line-strong` border, `--panel` fill, 13px value text, 13px placeholder in `--ink-3`. Focus adds the accent ring described in section 4 and never removes the border. Invalid adds a risk border, the same risk halo, and one line of 11px `--risk` help text below. Labels sit above the field at `label` size in `--ink-2`, never inside as a floating placeholder. Error text names the fix: "Enter a full email address", not "Invalid input".

**Tables.** Header row at `label` size in `--ink-3`, hairline bottom, sticky on scroll, no background. Rows separated by `--line` hairlines, no vertical rules, no zebra striping. Numbers right-aligned and tabular; text left-aligned. Hover raises the row to `--sunken` at 60% and reveals row actions. Selection is a 2px accent bar on the leading edge plus a `--sunken` row, never a checkbox-only change. Empty tables keep their header so the shape of the screen survives.

**Status pills.** 20px tall, `full` radius, tint fill, 1px border of the same hue at 40%, 11px 500 text in the hue, and a 5px dot in the same colour for scanability. A pill is never a button. Clicking a pill filters; it does not open a menu.

**Tabs.** Text at `label` size, active tab in `--ink` with a 1.5px `--ink` underline sitting on the container hairline, inactive in `--ink-3`. No pill-shaped tab bars, no animated sliding indicator.

**KPI cards.** Label at `micro` in `--ink-3`, value at 25 to 30px with `-0.025em` tracking and tabular figures, delta at `micro` with a triangle glyph and a state colour, optional 20px sparkline using `--data-neutral` plus one `--accent` final segment. Hairline border, `e1` at most. Never a coloured card background, never an icon larger than 14px.

**Kanban cards.** Panel fill, hairline, 10px radius, 12px padding, record name at `title` size, amount at `body` tabular in `--ink-2`, owner avatar 20px. Drag state lifts to `e2` and rotates nothing. Column header carries the stage name, a count in `--ink-3`, and the stage colour as a 2px rule above the column, not a filled header.

**Sheets and drawers.** `lg` radius on the outer edge only, `e2`, `--panel` fill, 240ms in on the standard curve, scrim `rgba(25,26,28,.28)` with no blur. Header is a `title` line plus a close button; the footer holds the primary action on the right and nothing else.

**Command palette.** Centred, 560px wide, `lg` radius, `e2`, 40px input at `body-lg`, results in 32px rows with a 6px icon gap, keyboard hint in `mono` 11px at the right of the active row. Opened with `⌘K`, closes on escape, never traps focus.

**Assistant panel.** Header: the model's plain name at 13px 600, a `mono` 9px tag (`ASSISTANT`), and the sources it can read, in `micro` `--ink-3`. Answers are text, not bubbles: a `micro` speaker label above each turn, `body` text, tables inside answers at 12px. A provenance line closes each answer in `micro` `--ink-3`: what was read, how long it took. Actions under an answer: one primary, one secondary, then the review state on the right. Suggested prompts are 24px chips, maximum three, imperative. The panel keeps a thread, so a follow-up refers to the answer before it: the server holds the last few turns and what they resolved, the panel holds only an opaque conversation id, and a `micro` line under an answer says what it continued with and what it did not reuse. `New conversation` in the header clears the thread. The panel opens from any page on `Ctrl/Cmd + J`, and a record screen hands it what it is showing, so a question about "them" means that customer; the `micro` line under the answer says what it used. A row that names a record links to that record's page, and only where the app has a page the reader can reach.

**Toasts.** Inverse surface, `sm` radius, `e2`, 12px text, one text action in `--accent-quiet`, close glyph in `#7E8288`. Bottom left, 4s, one at a time. Never a toast for something the user just watched happen.

**Avatars.** Full colour, 24px in tables, 26px in the sidebar, initials on `--sunken` when no image exists. No grayscale filter. Groups overlap by 6px and end with a `+N` chip.

**Counters.** Nav counts are `micro` in `--ink-3`, right-aligned, no pill, no colour. A count only becomes a pill when it means "needs you" (unread, failed), and then it is `--attention` on `--attention-quiet`.

---

## 8. The AI register

This is what separates an AI-native CRM from a CRM with a chat box, and it is mostly copy and disclosure, not visual effects.

- **Name the assistant plainly.** "Northstar AI" in the panel header, once. Not in every sentence, not in every empty state.
- **Tag machine output.** A `mono` 9px chip reading `ASSISTANT`, `DRAFT` or `SUGGESTED` sits next to the speaker label. It is the only place a tag chip appears.
- **Show provenance.** Every answer ends with what it read and how long it took, in `micro`: "Read 63 deals and 412 messages · answered in 2.1s". If it read nothing, say that instead.
- **Drafts, never sends.** Anything that writes to a customer is labelled `Needs review` and the button says "Draft 3 follow-ups". Auto-send does not exist in this interface.
- **State uncertainty in the sentence.** "Two contacts have no email on file, so I left them out" beats a tooltip and beats a hedge.
- **No magic.** No sparkle icons, no purple gradient, no glow, no "✨". The current `Sparkles` icon in `InboxPage` is replaced by the `ASSISTANT` tag and a plain verb.
- **Working verbs, in order.** `Reading`, `Checking`, `Drafting`, `Waiting for your review`. Never "Thinking..." as a placeholder for a spinner.
- **Stream the text, not a typewriter.** Tokens appear as they arrive with a 2px block caret. The provenance line appears last, when the answer is complete.
- **Failure is specific and quiet.** "I could not reach your message history, so nothing was drafted. Try again." plus one retry. Never a bare "Something went wrong" and never a stack trace.
- **Suggested prompts are limited.** Three chips, imperative, drawn from what the account actually does: "Summarise pipeline", "Draft a WhatsApp reply", "Flag at-risk deals".

---

## 9. Motion

Two curves, four durations, no exceptions.

| Token | Value | Use |
| --- | --- | --- |
| `--dur-1` | 90ms | Hover, press, colour and background changes |
| `--dur-2` | 160ms | Enter and exit of small surfaces: popover, tooltip, pill, chip |
| `--dur-3` | 240ms | Panels, sheets, drawers, expanding rows |
| `--dur-4` | 400ms | Route change and other page-level moves, used sparingly |
| `--ease-out` | `cubic-bezier(.2, 0, 0, 1)` | Everything entering or settling |
| `--ease-in` | `cubic-bezier(.4, 0, 1, 1)` | Everything leaving |

Rules:

- Animate `opacity` and `transform` only. Width, height, top and left are not animated except for accordions, which animate `grid-template-rows`.
- Travel is 4px for popovers, 8px maximum for sheets. Scale enters from `0.98`, never `0.9`.
- Nothing bounces, nothing overshoots, nothing rotates on hover, no parallax.
- No shimmer gradients. Skeletons pulse opacity between 1 and 0.55 over 1.4s with a 60ms stagger per row.
- Streaming caret: a 2px block that blinks at 1s in `steps(2)`, and disappears the moment the answer completes.
- Hover states never move an element more than 1px, and rows do not lift.
- `prefers-reduced-motion: reduce` drops every duration to 1ms and keeps opacity fades at 120ms, so state changes stay visible without travel.

---

## 10. Empty and loading states

### Empty

Anatomy, in this order, always:

1. A sentence naming the place: "No deals in Negotiation yet".
2. One line of what would put something there: "Deals land here when a quote goes out."
3. One action, secondary style, sentence-case verb: "Add a deal". Never two.
4. Optional scale, in `mono` `--ink-3`: "0 of 63 deals".

Rules: no illustrations, no icon larger than 20px, no exclamation marks, no "Oops", no blame. Left-aligned text at a 340px max width, vertically centred in the region, with the panel header and column structure still visible so the screen keeps its shape. If a filter caused the emptiness, say so and offer to clear it ("Nothing matches 'kestrel labs'" plus "Search messages").

Copy for the places northstar actually has:

| Where | Title | Body | Action |
| --- | --- | --- | --- |
| Pipeline, stage | No deals in Negotiation yet | Deals land here when a quote goes out. | Add a deal |
| Inbox, no conversations | No conversations yet | Messages from WhatsApp and email appear here once a contact replies. | Open a contact |
| Contacts, search | Nothing matches "kestrel" | Check the spelling, or search messages instead of contacts. | Search messages |
| Inventory, zero stock | No stock on hand | Items show a count once a purchase is recorded. | Record a purchase |
| Campaigns, none sent | No campaigns sent yet | A campaign sends to a saved segment of contacts. | Create a campaign |
| Recent activity, quiet | Nothing has happened today | Changes to contacts, deals and invoices land here. | View older activity |
| Assistant, no data | I found no qualified deals that have gone quiet | Every qualified deal had a touch in the last 6 days. | Ask something else |

### Loading

Three tiers, chosen by expected duration, not by what is convenient to build:

| Duration | Treatment |
| --- | --- |
| Under 100ms | Nothing. Do not flash a skeleton for a local read. |
| 100ms to 1s | Skeleton matching the final geometry exactly: one block per line of text, 9px tall, 3px radius, `#EBEBEB` fill, real column widths. |
| Over 1s | The same skeleton plus a `micro` label after 2s: "Loading deals". For assistant work, the working verb: "Northstar is reading 63 deals". |

Rules:

- Never a full-page spinner, never a centred spinner inside a table, never an animated logo.
- A skeleton keeps the layout's real proportions, so nothing jumps when data lands. A skeleton that is a different shape from the result is worse than a blank panel.
- In-place actions use the busy button from section 7, not a spinner elsewhere on the screen.
- Optimistic writes show the result immediately at 60% opacity, then settle to full when the server confirms. On failure, revert the row and raise one toast that names what did not save.
- The assistant streams text as it arrives. The provenance line and the action row appear only when the answer is complete, so the answer never grows a footer it later removes.
- Errors are not loading states. A failed panel keeps its header, shows the failure in `body` `--ink-2`, and offers one retry. The rest of the screen keeps working.

---

## 11. Accessibility

- Every text token in section 4 meets WCAG AA at its intended size on every surface in the ramp. `ink-3` is the floor for text (4.59 on `--sunken`, 4.92 on the canvas). `ink-4` is non-text only.
- Focus is always visible: 1px `--accent` ring plus a 3px halo, on every interactive element, never removed. `:focus-visible` only, so pointer clicks do not leave rings behind.
- Hit targets are at least 28px in dense surfaces and 36px on touch. Icon buttons get a 28px box even when the glyph is 15px.
- No information is carried by colour alone: state pills carry words, chart series carry legends, selected rows carry a bar plus a fill.
- Motion honours `prefers-reduced-motion`. Streaming text still streams, because it is content, not decoration.
- Tables are real tables with `scope` on headers. The assistant panel announces new answers politely, and the working verb is an `aria-live="polite"` status, not an alert.
- Keyboard: `⌘K` opens the palette, escape closes any overlay, arrow keys move within tables and menus, and the sidebar is a list of links in document order.

---

## 12. Implementation notes for northstar

The token sheet the previews are rendered from is `preview/tokens.css`. The Tailwind v4 equivalent, to replace the current `@theme` block in `crm_frontend/src/index.css`:

```css
@theme {
  /* surface */
  --color-canvas: #f7f7f7;
  --color-panel: #ffffff;
  --color-panel-alt: #fbfbfb;
  --color-sunken: #efefef;
  --color-inverse: #191a1c;

  /* line */
  --color-line: #e4e4e4;
  --color-line-strong: #d4d4d4;
  --color-line-inverse: #33353a;

  /* ink */
  --color-ink: #191a1c;
  --color-ink-2: #4a4e55;
  --color-ink-3: #686c73;
  --color-ink-4: #a2a5ac;
  --color-ink-inverse: #fbfaf8;

  /* accent */
  --color-accent: #6b4e9e;
  --color-accent-ink: #5a3f86;
  --color-accent-quiet: #efe9f6;

  /* state */
  --color-positive: #1e6b4c;
  --color-positive-quiet: #e6efe9;
  --color-attention: #8a5a0b;
  --color-attention-quiet: #f7eedd;
  --color-risk: #a3261c;
  --color-risk-quiet: #f8e8e5;
  --color-info: #2a4a72;
  --color-info-quiet: #e8edf4;

  /* data */
  --color-data-1: #6b4e9e;
  --color-data-2: #2a4a72;
  --color-data-3: #1e6b4c;
  --color-data-4: #8a6a2f;
  --color-data-neutral: #c9c6bd;

  /* type: one line to swap the family */
  --font-sans: "Inter", ui-sans-serif, system-ui, sans-serif;
  --font-mono: "JetBrains Mono", ui-monospace, monospace;

  /* radius */
  --radius-xs: 4px;
  --radius-sm: 6px;
  --radius-md: 10px;
  --radius-lg: 14px;

  /* elevation */
  --shadow-e1: 0 1px 2px rgba(25, 26, 28, 0.05);
  --shadow-e2: 0 10px 30px -8px rgba(25, 26, 28, 0.16), 0 2px 6px rgba(25, 26, 28, 0.05);
}
```

What has to go, in order:

1. The Material-3 block in `index.css` (`--color-inverse-surface`, `--color-on-primary-fixed`, `--color-surface-tint` and the rest). It shadows the shadcn variables and produces two different `--color-primary` values in one file. The original palette it was copied from is kept for reference in `docs/design/layout-reference.html`, which is a record only: not built, not served, not imported.
2. The shadcn HSL variables that duplicate the new names, and `--primary: 0 0% 9%`, once `--color-ink` owns that job.
3. `text-[10px] uppercase tracking-widest` on the sidebar group labels, replaced by the `micro` group label.
4. `grayscale` on the sidebar avatar.
5. The bespoke shadows (`shadow-[0_2px_15px_rgba(0,0,0,0.02)]`, `shadow-[0_8px_30px_rgba(0,0,0,0.04)]`) in `KPIRow`, replaced by `e1`.
6. `Sparkles` in `InboxPage`, replaced by the `ASSISTANT` tag.

New primitives worth adding under `components/ui/`: `status-pill.tsx`, `kpi-card.tsx`, `empty-state.tsx`, `skeleton.tsx`, `ai-tag.tsx`, `provenance-line.tsx`, `data-bar.tsx`. Everything else keeps its shadcn structure and only loses hardcoded colours.

Order of work when this is approved: tokens first (one file, whole app recolours), then the shell (sidebar 232, topbar 52, nav rows), then tables and pipeline, then the assistant panel, then empty and loading states across every route.

---

## 13. Decisions, locked and open

Locked on 11 December:

- **Accent: violet `#6B4E9E`.** Restrained chroma for focus, links, selection and the AI tag, with `--accent-quiet #EFE9F6` for tints and `--accent-ink #5A3F86` for text on a tint. Contrast re-measured, not carried over: 6.54 on panel, 6.11 on the canvas, 5.69 on sunken, 7.09 for `--accent-ink` on `--accent-quiet`. Red leaves the palette entirely except as `--risk`, so it can only ever mean risk.
- **Row density: 44px comfortable**, 32px compact available per table but not the default.
- **Dark mode: deferred.** Out of scope. When it comes, invert the surface ramp, keep the ink roles, lift accent and state hues one step to hold contrast on dark, and re-check the hairlines (a `#E4E4E4` line on dark becomes a white line at 10% to 14% opacity, never a lighter grey).
- **Typeface: Inter stays, as a single token.** `--font-sans` is the only place the family is named. `--font-mono` is the second.
- **Canvas: neutral `#F7F7F7`.** Cooler and neutral by his call, and the ramp around it moved with it: `--panel-alt #FBFBFB`, `--sunken #EFEFEF`, `--line #E4E4E4`, `--line-strong #D4D4D4`. Contrast was re-measured on the new canvas, not carried over: `ink` 16.26, `ink-2` 7.80, `ink-3` 4.92, `accent` 6.11, `risk` 6.87. The canvas is one token, `--canvas`, and it stays his to change; if it moves again, those four surface steps, the `--line` hairline and the `ink-3` floor get re-checked against it.

If the typeface ever changes, these are the things that were tuned for Inter and would need re-checking, not just re-fonted:

1. The tracking values. `-0.03em` at 30px and `-0.02em` at 16px are Inter's optical corrections, not universal. A face with a larger x-height needs less negative tracking; a narrower one needs more.
2. The 11px `micro` step. Inter holds at 11px with `+0.01em`. Many grotesques turn to mush below 12px, in which case `micro` moves to 12px and the metadata line height to 16px.
3. Tabular figures. Every number in the product assumes `font-variant-numeric: tabular-nums`. If the replacement lacks it, KPI values and table columns stop aligning and the fix is per-column width, not font.
4. Weights 400 and 500 only. A family without a true 500 will render 600 for the label role, which is bolder than this system allows.
5. The 13px default and 20px line height. That ratio is Inter's; a face with a taller x-height needs 21 or 22px of leading at the same size.
6. The mono pairing. `--font-mono` was chosen against Inter's numerals; swap both or re-check the pairing on ID strings next to body text.
7. Re-render `preview/dashboard.html` and `preview/system.html`, because they read the same token file. If the pictures still look right, the swap is done.

Still open, and cheap to settle later:

- Whether `--data-4` ochre should become a fifth neutral for accounts that only ever show three series.
- Whether the compact 32px row density should ship as a user setting or stay a per-table decision.
