# Changes

## 0.2.1 (23 December 2026)

- iOS: items scrolled behind a header or tab bar are no longer reported as overlapping.
- iOS: sideways-scrolling lists, groups and messages over the page no longer cause false alarms.

## 0.2.0 (23 December 2026)

- Personas: `--persona` runs every flow again on a phone set up for a different person, with larger text, dark mode or a smaller screen. No AI model is used, and the phone's settings are put back afterwards.
- Your own personas, from a YAML file given with `--personas-file`.
- Each fault says which personas met it.
- A written report, `report.md`.
- A screen map, `map.html`, with every step side by side for each persona.

## 0.1.0 (23 December 2026)

First release.

- Runs Maestro flows on Android, iOS and web, and checks the screen after each step.
- Finds text that is cut short, overlapping, spilling or off the screen, and small or unnamed Android buttons.
- Marks faults in red and builds a PDF report.
- Adds and dismisses findings from a review file.
- Works as a command and as a Claude Code plugin.
