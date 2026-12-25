# 0089 · What heat costs, measured from the athlete's own sessions

**Status:** Accepted (2026-12-25). Builds on [0039](0039-indoor-and-outdoor-rides.md) and [0058](0058-ride-temperature.md).

## Context
In the heat the heart beats faster for the same power, so efficiency falls in a hot week and rises in a cool one with fitness
unchanged. Published figures vary widely between people, and with acclimatisation.

## Decision
- **Fitted, never assumed** (`domain/heat.py`). Each outdoor session is compared with those within 45 days of it, which leaves
  fitness out, on two things: degrees above 18 °C, and length, as the long days are often the hot ones. Per sport, as a run's
  temperature comes from the wrist.
- **Used only when it can be told from nothing:** 20 warm sessions, at least 2.5 times its standard error, and no more than 2% a
  degree. Otherwise nothing is adjusted or offered.
- **Both are kept.** `ef.csv` has the efficiency as measured and, in `ef_cool`, with the cost taken out; *Aerobic efficiency*
  switches between them and says the cost and its margin. The measured one stays the default, and the one goals and baselines
  use. Training blocks (0088) compare `ef_cool`, as they fall in different seasons.

## Consequences
- The temperature is the device's: sun and skin warm it, so 18 °C is on that device, and the cost isn't one to compare with others.
- Humidity, wind and acclimatisation aren't known, and TSS, readiness and the plan don't change with temperature.
