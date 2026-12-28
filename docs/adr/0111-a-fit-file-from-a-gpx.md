# 0111: A FIT file from a GPX

**Status:** accepted. Builds on [0051](0051-fit-file-tools.md).

## Context
A device that dies loses the ride. The athlete can draw the route again and knows roughly when they started, finished and stopped. A
session added by hand (ADR 0036) holds only time and load, and only here; the source apps don't have it. The FIT tools could write a
GPX from a FIT file, but not the reverse.

## Decision
- `tl fit from-gpx`, in `fittools/from_gpx` (pure). It previews, then writes a new file, like the other FIT tools.
- A GPX with times is a recording: its times and channels are kept. One without is a route and needs `--start`, `--finish` or
  `--moving`, and its stops. `--start` on a recording gives it other times, and leaves its heart rate and power out.
- Between the times given, speed follows the gradient, scaled so that the start, finish and stops hold exactly. Runs and hikes use
  Tobler's hiking function; rides a simple curve. Only the proportions matter.
- Nothing is made up beyond position and speed: no heart rate, power or calories, and the FIT manufacturer is "development", not a
  real device. The result says that it is an estimate.
- `--start` must have its UTC offset. A guess would move the ride by hours, and a lost ride is often one abroad.
- Climbing is counted from heights averaged over 100 m, in steps of 3 m. A planner's heights wander from point to point, which
  otherwise counts as climbing.
- XML is checked by `platform/safe_xml`. The adapters in `sources/` keep their own check, as changing them would convert every
  stored extract again (ADR 0032).

## Consequences
- The file goes to Garmin Connect or Strava first and comes back by a pull, so the source stays the truth. Garmin needs `--full` for
  an old date.
- It is for the terminal and an agent that uses it. The dashboard's FIT page and `tl mcp` don't offer it yet.
