# 0105 · Start from any platform: imports on the dashboard, and tl setup

**Status:** Accepted (2026-12-26). Follows [0102](0102-no-platform-is-special.md) and [0104](0104-wait-only-for-those-who-use-it.md).

## Context
The first hour was written for Garmin: edit a JSON file of thirteen sections, then pull through the browser. Someone with their
history elsewhere had to know about the inbox or `tl ingest`, and nothing on the dashboard could bring a file in. Two common
exports had no reader: Garmin's own account export, and TrainingPeaks' Workout Summary.

## Decision
- **`tl setup`** asks where the data is, says how to get it from there, brings it in, and only then asks for settings, each with
  a suggestion from the person's own sessions: the goal is their highest fitness of the last two years, the baseline their
  hardest 12 weeks, and a threshold is suggested only where no source gives one, with where it comes from. It never replaces a
  `config.json`. For an agent it shows what it would write, and `--apply` writes it.
- **Import files** on the dashboard (`tl serve`) sends each file as raw bytes to a private folder on the data's own disk, as an
  export can be gigabytes, and then reads them in the background job a refresh uses: one at a time, no change meanwhile. The file
  goes to this computer's `tl serve` only, with the page's token.
- **Garmin's export** isn't documented by Garmin. The layout and units are those other open importers found in real exports.
  So it fills in and never replaces: what Garmin Connect itself gave wins, whichever came first (`meta.fills_only`), a first pull
  after it still asks for all history, and an export whose typical speed makes no sense in those units is refused whole.
- **TrainingPeaks' CSV** gives the day of a workout and no time. Such a session is marked `day_only`. It is matched to one other
  sources have by day, sport and length (70% alike; 97% when the sports differ), the closest first and each once, and always gives
  way to the one with a time. A ride one source has whole and the other in parts is matched when the lengths add up (90%). It overlaps nothing, as noon isn't when it was. Its TSS counts only with power, since
  TrainingPeaks also gives a TSS from heart rate or pace and doesn't say which (ADR 0052).
- **The CSV has no ids** either. A workout's is made from its day, sport, length and distance, and a newer export replaces every
  day it covers (`meta.activity_days`), so a workout deleted or edited at TrainingPeaks doesn't stay beside its new self.
- Comments, descriptions, plans, places and profiles in either export aren't stored.

## Consequences
- Two sessions of one sport and like length on one day, of which another source has only one, are told apart by count, not by
  which is which.
- A workout whose length or distance was edited at TrainingPeaks comes back as a new one: a correction made here to the old is lost.
- TrainingPeaks' *Feeling* is read as its API gives it, 1 strong to 9 weak; the export's own direction isn't documented.
- Neither format has been tried on a real export here yet. The recordings inside Garmin's export aren't read: a key, or the
  files themselves, give those.
