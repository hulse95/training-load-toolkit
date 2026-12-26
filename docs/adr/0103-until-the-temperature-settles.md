# 0103 · A temperature counts once it has settled

**Status:** Accepted (2026-12-26). Amends [0058](0058-ride-temperature.md).

## Context
A bike computer, watch or shoe sensor starts at the temperature of the room it was in. ADR 0058 left out the first 10 minutes
of a session at least 20 long, and nothing of a shorter one. Measured on recordings that began well above their later
temperature, about a quarter of the excess was still there at 10 minutes; a small sensor can be done sooner, and a device that
was outside already has nothing to leave out.

## Decision
- **What it settles at** is the median of the 20 minutes after the first 30 (or after half of a session under an hour).
- **Readings count from the first minute that averages within 1 °C of that.** At most 30 minutes, or half, is left out.
- **A session under 20 minutes has no temperature:** too short to tell, and none is better than the room's.
- It holds for a cold start in hot weather too. The samples themselves are kept as recorded.

## Tested
On recordings that began at the outdoor temperature, with a made-up indoor start added so the answer was known: as accurate as
leaving out a fixed 20 minutes (typical error a quarter of a degree), a too-high maximum about as rare, and no error where there was no
indoor start. The sample was small, and the added start faded along a smooth curve, which a real one may not.

## Rejected
- **A fixed 20 minutes:** as accurate, but throws away good readings, most of all from short sessions.
- **Fitting a cooling curve and taking it off:** the lowest typical error but larger bad ones, and the values would be calculated,
  not measured.

## Consequences
- Weather that really changes in the first half hour can be cut as well.
- Sessions under 20 minutes no longer count as time in the heat (ADR 0090).
- `tl data rebuild` applies it to sessions already held.
