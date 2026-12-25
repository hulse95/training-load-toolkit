# 0095 · The training zones are set by a method you choose, or by your own limits

**Status:** Accepted (2026-12-25). Builds on [0072](0072-time-in-zones-and-the-sample-store.md) and
[0093](0093-threshold-preview.md).

## Context
Zones had one set of limits per channel: Coggan's for power, a table for pace, and Friel's cycling table for every heart rate,
running included. Coaches, watches and labs use others, and TrainingPeaks lets each sport have its own.

## Decision
- **A choice per sport and channel** in `config.json → zones`: cycling by power or heart rate, running by pace or heart rate, other
  sports by heart rate. It is a method (`domain/zone_methods.py`) or the athlete's own limits. Nothing there: the zones as before.
- **Methods as published.** Friel's running heart rate and pace zones and Coggan's heart rate zones are from the tables on
  trainingpeaks.com (*Joe Friel's quick guide to setting zones*, *Power training levels*); the percentages of maximum heart rate
  are Garmin's. Karvonen's formula gives a heart rate from a share of the reserve, not zones: sources differ on where to cut it, so
  the method's name says which shares it uses (60, 70, 80 and 90%).
- **Six zones stay.** Plans are written in six (each zone is a purpose), and the page, files and assistant read six. A method moves
  the limits between them. Friel's 5a and 5b are zone 5 and 5c is zone 6; a method with five leaves zone 6 empty.
- **Limits are kept as shares of the threshold,** own ones too, so they move with it. A maximum heart rate is asked for, never
  worked out from age.
- **They hold for all time, not from a date.** Zones are a way of reading a session, and comparing months needs one way. The
  thresholds under them stay dated.
- **The preview has both sets side by side** and the time in each over the last 90 days. Applying it also rewrites the targets of
  planned sessions from today, where their text is what the old zones gave; words someone wrote are left.
- **No TSS changes.** It comes from thresholds, and a planned zone keeps its planned load.

## Consequences
- With the standard zones, every output is as it was.
- Own limits far from the standard make a planned zone's load less exact, as its load is the usual one for that zone.
- A lab's zones can be entered as own limits.
