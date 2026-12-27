# 0110: Forms that write the codes for you

**Status:** accepted. Builds on [0014](0014-events-csv.md) and [0028](0028-operations-layer.md).

## Context
Some of the dashboard's forms asked for the codes the files and commands use: `only:run max_h:1` for a trip, `single_leg_rdl` for an
exercise. Linking activities to a race, and a trip's time zone, needed the terminal.

## Decision
- The files, commands and operations keep their codes. The form has a control for each part and writes the code from them.
- `only:` and `no:` stay two choices, because the plan treats them differently: with *only*, other sessions become shorter ones of that
  sport; with *no*, they are left out. For an injury that difference matters.
- Limits are written again only if one of their controls is used, and a part without a control is kept as it was.
- An event's activities are set as a whole (`events.activities`): one preview, one write, one undo. None ticked means the analysis
  matches them itself, as before.
- Limits and a time zone are shown and sent only for the types that can have them.

## Consequences
A new kind of limit also needs a control in `event_fields.js`; until it has one, the form keeps it but can't set it.
