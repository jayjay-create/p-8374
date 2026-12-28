<!-- devloop: 0.242.0 508737215 -->
# Coding rules

The rules of this project beyond what a tool enforces.

- A test of stored values shown in a form uses values that differ from what the
  empty form already holds, otherwise it cannot tell whether they were filled.
- Editing an entry keeps every tick the user has made.
- What the page shows ahead of saving is computed from the stored entry by the
  same path that saving takes.
- A default the user did not set is stored as unset, so that it follows a later
  change of what it depends on.
- A failure at the iCloud copy never stops saving or reminding.
- A file in iCloud Drive is overwritten only where the program wrote its current
  content; otherwise it is kept under another name.
- A command that installs or starts the program reports success only once the
  program answers.
- Behaviour that exists only in the Swift helper is asserted in its test on the
  Mac, since GitHub cannot run it.
