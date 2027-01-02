# 0116 · Alcohol explains the recovery numbers and never scores

**Status:** Accepted (2026-12-31). Builds on [0081](0081-readiness-against-recent-weeks.md), [0087](0087-injury-history.md) and
[0102](0102-no-platform-is-special.md).

## Context
Drinking can lower HRV, raise resting HR and spoil sleep. Readiness judges 7-day averages, so a few such nights can keep it amber
for days afterwards, and nothing says why. Some platforms let the athlete log alcohol; the toolkit reads it from none.

- **Garmin Connect** has a lifestyle log, in its phone app. The Personal API doesn't offer it: `lifestylelogging-service` answers 404
  to a personal key (`dailyLog`, `behaviours` and `behaviours/stats`, tried 2026-12-31), and Garmin's own client doesn't list it.
  An unofficial client reads it with an account sign-in, which the toolkit doesn't do. Whether the browser pull's session can read it
  is not known.
- **A WHOOP export** has the journal's answers in `journal_entries.csv`, which [0016](0016-store-only-the-activities-of-an-export.md)
  leaves out.

## Decision
- **The athlete logs it here,** whatever their platform: `alcohol.csv`, owned by `athlete/alcohol.py`, changed on the *Health* page or
  with `tl alcohol`, previewed and undone like any change. A row per day with alcohol: `date` and `drinks` (optional).
- **No row means no alcohol** (changed 2027-01-02). At first a day without a row was *not logged*, and days without could be entered as
  such. Most days are days without, and entering them is work nobody keeps up. A `no` row written then reads as no row. The price: a day
  forgotten looks like a day without.
- **A row is dated by the day of the drinking.** It bears on the night after, which HRV and sleep date by the next morning, so the 7
  mornings up to today follow the 7 days before today.
- **It never changes a verdict,** the load or the plan. HRV, resting HR and sleep already carry the effect; counting the drinks too
  would count one night twice.
- **It is said beside a signal that is off** (`domain/alcohol.py`): with HRV, resting HR or sleep amber or red, *Today* says on how many
  of those days alcohol was logged, and that it may be part of it, not that it was the cause. With nothing off, it says nothing.
- **As private as the injury list.** No assistant tool reads it, and the line is on the dashboard only, not in `tl status`. The change
  log and the preview of an undo don't say what was logged, and `tl export --tables-only` leaves it out. A backup and a full export have it.

## Not done yet
- **Reading it from a source.** It would be a daily dataset (`schema.DAILY`), with the athlete's own entry here winning. That puts it in
  every run's tables and in the export to share, so those would have to leave it out first. To find out before then: whether the browser
  pull can read Garmin's log, and how a WHOOP export words the question and dates an answer. Of a journal, only the alcohol answer
  would be kept.
- **The athlete's own pattern** (nights after alcohol against nights without) waits until there is data to try it on. It would compare
  one device's readings only, need enough nights with alcohol, count days without only from the first entry on, and leave out trips and illness, which move the same numbers.
- **A general journal** (caffeine, stress, late meals): not until this one proves useful.

## Consequences
- Alcohol logged in Garmin Connect has to be entered here again.
- `dashboard.html` holds the log, like the athlete's other health data: it isn't a file to share.
