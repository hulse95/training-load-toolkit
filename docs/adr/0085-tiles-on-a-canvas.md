# 0085 · Tiles on a canvas

**Status:** Accepted (2026-12-24). Builds on [0075](0075-the-dashboard-on-a-phone.md) and [0079](0079-six-pages-a-question-each.md).

## Context
Each page's cards had a fixed order and width. What matters most differs between athletes, and changes with the season. Some
cards came in fixed pairs, so neither could be moved without the other.

## Decision
- **Every card is a tile** (`.mod` in `index.html`) that states its own page, width and the widths it can have. Pairs are
  taken apart. A new tile needs only its markup; `js/layout.js` does the rest.
- **The canvas has 12 columns, and tiles snap to a third, half, two thirds or all of it, in reading order.** Not free
  coordinates: a tile's height changes with the data, its width with the window, and free tiles would overlap or leave
  holes. The document's order is changed, not only the look, so the keyboard and a screen reader follow it.
- **A row with room left is filled by its last tile whose width the athlete hasn't chosen**, so a tile hidden for want of
  data leaves no hole. A chosen width is kept.
- **Moving is a mode, *Edit layout*.** Charts are dragged to zoom and days clicked, so an always-on drag would misfire. In it
  tiles are short blocks and their contents don't answer.
- **A drag shows a line where the tile would land and moves nothing until it is let go.** Dropped at the side of a tile alone
  in its row, they share the row. Dropped on a page's name it goes to that page; held there, the page opens. Escape cancels.
- **Everything a drag does has a button** (WCAG 2.2, 2.5.7): earlier, later, width, page; the arrow keys move a tile too,
  and each move is announced.
- **The page's markup is everyone's default; what an athlete changes is in their data folder**, `dashboard_layout.json`, so
  it is the same in every browser, is in backups and exports, and each data folder has its own. Only the difference is kept:
  without the file, or after *Reset all*, the default applies. `tl serve` writes it as each change is made. It has no preview
  and isn't in the change log, as training doesn't depend on it; the page has *Undo*, *Reset page* and *Reset all*. The
  `dashboard.html` file can't write, so it shows the layout and says to use `tl serve`.
- **The page decides what a layout may hold.** The file is checked for shape only; tiles and widths the page doesn't have are
  left out, and a file that can't be read gives the default, not an error. A tile the saved layout doesn't know, from a newer version, appears after its neighbour on its own page.
- **The activity log and *Data & tools* are fixed** (since 2026-12-25): they are for finding a session and changing data, so there is
  nothing to gain from arranging them, and a tool that has been moved is hard to find. A layout saved before is read without them.
- **On a phone** tiles are one column: order and page can be changed, widths can't.

## Consequences
- The pages of ADR 0079 are where tiles start, no longer where they must be. A page left empty is hidden, except while editing.
- The date range shows on any page with a tile that follows it.
- `dashboard.html` is drawn again when the athlete presses *Done*, or by the next analysis if a refresh is running then.
- Tiles can't be hidden or shown twice. Both would fit this design.
