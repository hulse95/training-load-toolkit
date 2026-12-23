# 0075 · The dashboard on a phone: the same page, laid out again below 700 px

**Status:** Accepted (2026-12-22).

## Context
On a phone the page was the desktop one squeezed: a header three rows high, a calendar with seven 45 px columns of
overlapping text, tables to scroll sideways, controls too small for a finger, and hover for what matters.

## Decision
- **One page, not two.** The same file has both layouts. The phone's is `page/phone.css`, all of it inside one
  `@media screen and (max-width: 700px)`, and `page/js/phone.js`, which asks the same width (`PHONE`). A test holds the two
  together. A wider window, and print, get what they had.
- **By width, not by device.** No reading of the browser's name: a narrow window on a computer gets the phone's layout too.
- **Pages at the bottom** (Today, Plan, Health, Log, More), the page's sections as chips under a one-row header, and the date
  range and theme behind one button. *Today* is the Training page with a card for the day's sessions, which only a phone has.
- **The calendar's week is a strip of days with one day under it;** its month shows a bar for each session. A swipe goes on
  or back a day (or month), but not from the screen's edge, where it means back. Sessions move from their ⋯ menu, not by
  dragging.
- **Rows as cards** in the lists a phone reads (`as-cards`): each cell carries its column's name. Tables of numbers still
  scroll sideways.
- **Pop-ups, menus and forms come up from the bottom.** Targets are 44 px where there is room; fields are 16 px, below which
  an iPhone zooms in.
- **Touch goes by the pointer, not the width:** on any touchscreen a tap on a chart shows its values until a tap elsewhere or
  a scroll. A mouse behaves as before.

## Consequences
- Nothing changes in how the page is made or served. `tl serve` still answers this computer only; reaching it from a phone,
  and an icon or offline use there, would be decisions of their own.
- A new card or control needs a look at phone width as well as on a desktop.
