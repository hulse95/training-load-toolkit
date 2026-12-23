# 0076 · Your own calendar: read whole, and only what you choose matters

**Status:** Accepted (2026-12-23). Builds on [0064](0064-your-time-days-you-cant-train.md), [0017](0017-strava-api-connector.md) and
[0071](0071-undo-any-change.md).

## Context
Dinners, trips and night flights are in the athlete's Google Calendar already, and were typed again into *Your time* or
`events.csv`. Most of a calendar has nothing to do with training (reminders, bins, birthdays), and no rule tells which
is which. Events also move, are renamed and are cancelled after they were looked at.

## Decision
- **Everything is read, nothing counts until chosen.** A refresh brings the events of the calendars picked, for the next
  six months. Each is chosen by hand: *can't train* or *limited* (marks its days in your time), *trip* (a row in
  `events.csv`, with limits), *just show it*, or *ignore*. The likeliest are listed first; that is all the guessing there is.
- **Every event has a key that stays its own** (`domain/calendar_events.py`): `cal-` and a hash of its iCalendar UID,
  the same in every calendar that holds it, and for one date of a series `/` and the date the series gave it, which
  Google keeps when that date is moved. The series that "this and following" splits off has the same key as the first.
  So a new time or title is the same event, not a new one. The key never uses the time, the title or the calendar.
- **A choice remembers the times it was made on** (`when`). When a later fetch differs, the event is *changed* (or
  *gone*), and *Move with it*, *Take it out* or *Leave as it is* is offered. A refresh never moves a mark by itself.
- **A series is one choice**, and one of its dates can be chosen by itself. New dates coming into view far ahead are not
  news; one within four weeks that the choice doesn't cover is.
- **`calendar.choose` is one change** like any other: previewed, plans rebuilt through `availability.set`, events through
  `events.add/edit/remove`, all written or none, undone as one. A day the athlete marked, or a trip whose dates they
  changed, is left alone and said.
- **Two files, one owner** (`athlete/personal_calendar.py`). `calendar_events.json` is the last fetch, replaced whole:
  not in backups, exports or undo. `calendar_choices.csv` is the athlete's own: in all three.
- **Private by default.** Google is asked only for IDs, times, title, free or busy, kind and the athlete's own answer:
  never guests, description or place. The full list is shown by `tl calendar` and under `tl serve`; `dashboard.html`,
  the change log and the assistant's tools hold only chosen events. An ignored event is kept as its key alone.
- **The connection is the athlete's own Google app in Personal mode**, a Desktop client with two read-only permissions,
  PKCE and the loopback redirect. Only its maker can use it, so there is no review, no warning page and no weekly expiry.
  Credentials are in the keychain.

## Consequences
- Not yet tried with a real Google account when this was accepted: tested against a stand-in only.
- Setting up takes a few minutes in Google's console, once. Google's pages don't say outright that Personal mode allows
  calendar permissions; the calendar's private iCal address is the fallback, and would need only another `pull`.
- A full read each time instead of Google's sync token: a few requests, and no state that can go stale.
- A key is a hash, so a choice can't be tied back to an event by hand; the title is beside it.
- Another calendar service needs a connector that returns the same events; the rest is not Google's.
