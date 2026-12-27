# 0106: The dashboard opens on today

**Status:** accepted

## Context
`tl serve` drew the newest analysis, whatever its day. Opened the next morning, it showed yesterday's date, readiness and
sessions until someone pressed *Refresh*.

## Decision
- When the page is asked for and the newest analysis is of an earlier day, `tl serve` analyses today, then sends the page. This
  is done on each request, not only at the start, as the server may have run overnight.
- It fetches nothing. Opening a page shouldn't contact Garmin or anyone else; *Refresh* does that when asked.
- If a change or refresh is running, or the analysis fails, the page is shown as it is (a failure is logged).
- A page left open overnight, or one shown as it was, offers a button. It doesn't reload by itself, as that could lose what is being
  typed.

## Consequences
The first opening of the day takes a few seconds longer. Readiness is worked out without last night's sleep and HRV until
*Refresh* brings them in. The saved `dashboard.html` can't analyse, so it still shows the day it was made.
