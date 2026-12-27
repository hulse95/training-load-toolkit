# 0108: One table of what plan operations take

**Status:** accepted. Builds on [0028](0028-operations-layer.md) and [0029](0029-assistant-tools.md).

## Context
What a plan operation takes was written out in the command line's options, the list of which action takes which option, the assistant's
tools, the operations' reader and the page. Adding one field meant finding them all, and nothing failed when one was missed.

## Decision
- `ops/plan_fields.py` lists, for each `plan.*` operation, its fields with their types, limits and choices, and the options of
  `tl plan` that give them. It is data only.
- `cli/tl.py` makes its options, and which action takes which, from it. `assist/catalogue.py` makes the input of its tools from it.
- An option and a field are listed apart, as they aren't one to one: `--hours 6-10` gives two fields of a new plan, and `--hours 0.75`
  one of a session.
- Fields only the dashboard sends are in the table, marked as not offered to assistants.
- What can't be made from the table is tested against it: the fields `ops/commands.py` reads, and the choices in the page's scripts,
  which have labels of their own.

## Not done
- **The command line calling `ops/commands.py`.** It would remove a second reading of the same values, but change the wording of its errors.
- **The other operations** (events, thresholds, activities). The same shape would suit them.

## Consequences
Help texts, options and tool definitions are as they were. A field added in one place only fails a test.
