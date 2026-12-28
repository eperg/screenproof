# Changes

## 0.7.1

- Text cut short in a bold or heavy font is now found. Before, its dots could be taken for something else.
- The demo shop has a new design, with the same faults on purpose, and the README has new pictures.

## 0.7.0

- `screenproof report NEW --since EARLIER` also writes `follow-up.pdf`, a short report of what changed between two runs: the tests, each fault before and now, and pictures side by side.
- A fault counts as "not seen" only if the new run reached the same screen, at the same size and with the same settings. Only a reviewer can call it fixed.
- A review can also hold `also_checked`, `next_steps` and `follow_up`, and its `summary` can be a list of points.

## 0.6.0

- `screenproof explore ADDRESS --look-only` checks a live website. It opens links by their address, presses nothing, sends nothing, and leaves out analytics and adverts.
- Safety fix for exploring websites: a sandboxed frame could send a request before the fence was in place. Requests are now also judged for the whole browser. This affects 0.5.0 and 0.5.1.
- On the web, a bold word or a wrapped link in a sentence is no longer reported as spilling or overlapping.
- If an address leads to another site, such as one with www, the message says which.
- `--allow-path` now also applies to links.

## 0.5.1

- In the screen map, the larger view of a picture now shows the red marks and lists the faults. Before, only the small picture had them.

## 0.5.0

- `screenproof explore` works on websites. Chrome refuses other sites, new windows, forms, downloads and any request that could change something. A site that is not on this computer must be named with `--test-site`.
- Personas work on the web: screen size, text size, dark mode and language.
- New checks on the web: pages that do not load or are left empty, pictures that do not load, and script errors.
- Web pictures come from Chrome, so they show the page at the persona's size.
- `examples/site` has a demo website with faults on purpose.

## 0.4.0

- `screenproof explore` works on iPhone simulators. It asks Maestro's own driver which items are buttons, on this computer only.
- The keyboard, language and crash checks work on iPhone simulators.
- The explorer leaves phone numbers alone.
- Scroll bars on iPhone are no longer checked as text.
- `examples/ios` has a demo app with faults on purpose, like the one in `examples/android`.

## 0.3.1

- On iPhone, text beside an icon is no longer reported as ignoring the phone's text size when it did grow.
- On iPhone, the clock, signal and battery are no longer checked as part of the app.

## 0.3.0

- `screenproof explore` opens every screen it can reach in an Android app, without a flow or an AI model. It leaves risky buttons alone and reports crashes.
- `--values` compares values that must agree, such as a balance shown on two screens.
- New checks: text too pale to read, the keyboard covering a field, text that ignores the phone's text size, and text left untranslated.
- Personas can have a language. Two are built in: `layla` (Arabic) and `greta` (German).
- `screenproof changed` lists the screens that are new or different since the last reviewed run, so that a review need not repeat itself.
- A screen is no longer kept twice because the clock moved on.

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
