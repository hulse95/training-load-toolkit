# 0090 · Time in the heat, a guide to adaptation, and an event's expected temperature

**Status:** Accepted (2026-12-25). Builds on [0089](0089-heat-and-efficiency.md).

## Context
0089 says what heat costs an athlete. Before a hot event they also want to know whether they are getting used to it. Garmin
estimates that on some devices, but the Personal API doesn't offer it (the training-status and acclimatisation paths answer
404). An athlete's own rides can't show their rate of adapting: heart rate and power are too coarse, and few warm rides follow
a week of others.

## Decision
- **Time in the heat is counted:** outdoor rides and runs averaging 25 °C or more at the device. No other sports, as a watch on
  a still wrist reads the wrist.
- **The adaptation is a guide, and says so.** An hour makes a heat day, which closes a fifth of what is left (near full in ten
  days, as the consensus on training in the heat has it); a day without loses 2.5% (Daanen, Racinais and Périard,
  Sports Medicine 2018). The page gives it in words and a line from none to full, "most people", never as the athlete's score.
- **An event can have `expected_temp_c`.** The page says what it costs by the athlete's own figure for that sport, and, from 25 °C,
  the day to start training in the heat, or how adapted recent days would leave most people.
- **Nothing is planned from it.** Heat sessions change training, and wait for a hot event to be judged against.

## Consequences
- Sessions without a temperature aren't counted; the page says how many of the last 14 days' there were.
- Indoor heat, saunas and hot baths aren't counted.
- The expected temperature is the air's and the measured cost the device's, which sun warms: on a bright day it costs a little more.
