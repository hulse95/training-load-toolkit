# 0079 · Six pages, a question each

**Status:** Accepted (2026-12-23). Builds on [0061](0061-a-plan-builder-and-a-plan-page.md) and [0075](0075-the-dashboard-on-a-phone.md).

## Context
Pages had been added as features were. *Training* held nine sections for two questions, what to do today and whether
training works. The plan was shown on two pages, and its week twice on one. Upcoming races were in the log of the past, the
what-if was away from the plan, and finding a problem in the data was on another page than fixing it.

## Decision
- **Each page answers one question, and each section is on one page:** *Today* (what do I do now?), *Plan* (what is
  ahead?), *Progress* (is it working?), *Health* (how is my body coping?), *Activity log* (what did I do?), *Data & tools*
  (is it right, and how do I change it?).
- **Two repeats are meant.** *Today* summarises what other pages show in full. *Tools* lists every form, though most also
  have a button beside what they change.
- **Races stay together, on Plan**, past ones too: split, a race would change page the day after it was run.
- **The day's sessions are on *Today* at any width**, so a phone and a wide window have the same pages. The phone's bar
  has all six; a menu with one page in it would only add a tap.
- **Old links are mapped** to where their page or section went.

## Consequences
- A new section goes to the page whose question it answers. One that answers two is probably two sections.
- *This week* is gone: the plan calendar's week says the same and more.
