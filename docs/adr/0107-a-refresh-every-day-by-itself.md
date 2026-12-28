# 0107: A refresh every day by itself

**Status:** accepted. Windows and Linux since [0112](0112-the-same-on-mac-windows-and-linux.md).

## Context
A pull with an API key needs nobody there ([0032](0032-seams-for-other-hosts.md)), but someone still had to start it each day. Opening
the dashboard analyses the new day and fetches nothing ([0106](0106-the-dashboard-opens-on-today.md)), so readiness lacked last night's
sleep and HRV until *Refresh* was pressed.

## Decision
- `tl schedule on` has macOS run `tl schedule run` once a day, as a launchd agent of the athlete's own account. It is off until they
  turn it on, and shown before it is written. A Mac asleep at that time runs it when it wakes.
- It runs the refresh the dashboard's button does: whatever needs nobody there, never a browser pull, and nothing opened on screen.
- What failed for want of a network is tried twice more, two minutes apart, as a Mac that has just woken may not be online. A refused
  key or a rate limit isn't tried again.
- It is silent when it works. A failure, and a key about to expire (every three days), are told in a macOS notification, which holds
  no training data. `tl status` warns of a failed run, and of none for two days while it is on.
- `tl schedule test` runs it through launchd at once. macOS keeps background programs out of Desktop, Documents and Downloads until
  they are allowed, and only a run started by launchd shows whether they are.
- The outcome is kept in `.tl-schedule.json` in the data folder. The log is in `~/Library/Logs`, as a run that can't read the data
  folder can't write there either. It holds each run's outcome, not the activities.

## Not done
- **cron.** `tl schedule run` works from it, but `tl` doesn't set it up.
- **A daemon of our own.** launchd already handles sleep, restarts and logging in.

## Consequences
One job for each account on the computer: turning it on for another data folder replaces it, after saying so. Moving the toolkit or
Python means turning it on again.
