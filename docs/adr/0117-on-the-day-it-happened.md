# 0117 · An activity belongs to the day it happened

**Status:** Accepted (2027-01-02). Amends [0026](0026-plan-adaptation.md), [0046](0046-advice-against-history.md) and
[0074](0074-how-closely-a-session-was-kept-to.md) (what an activity can be matched to).

## Context
A planned session with nothing done on its day was matched to an activity a day either side. So a ski on one day ticked off the
next day's session, even one still to do or put in the plan after that ski, and the calendar scored a day by what was done on another.
It was a guess, shown as a fact.

## Decision
- **Same sport, same day, or no match.** What was done on another day is listed on that day as unplanned, and the session is
  missed (or, today, still to do). A correction in `plan_matches.csv` can't reach across days either.
- **A week that has clearly left the plan says so,** instead of being explained away: sessions missed and unplanned activities worth
  25% or more of the week's planned TSS. The plan calendar offers *Adapt* (the coming days) and *Rebuild* (from this week, from
  the fitness now), previewed as always, until the plan is changed on or after the last such day. The 25% is a judgement.
- **Recalibrating still looks a day either side,** and only there (`matching.stand_in`): a key session isn't moved if as much (85% of its
  time and TSS) was done in its sport the day before or after, today's becomes endurance if that was
  yesterday, and its progression counts it as done. Only what was beyond its own day's plan counts for this: unplanned, or well
  over a session that wasn't key. Otherwise a hard session done a day early would be planned a second time. The reason
  names the activity and its day.

## Consequences
- More sessions show as missed and more activities as unplanned, in past weeks too. Fitness, load and scores don't change.
- More counts as unplanned load, which with low form or readiness that isn't green eases the next key session.
- A session past midnight counts on the day it began.
