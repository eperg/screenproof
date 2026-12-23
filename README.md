# ScreenProof

**Run your Maestro tests on Android, iOS and web. Check every screen on the way. Get a PDF with the faults marked in red.**

[![Tests](https://github.com/eperg/screenproof/actions/workflows/test.yml/badge.svg)](https://github.com/eperg/screenproof/actions/workflows/test.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

[Maestro](https://maestro.dev) tells you whether a button could be tapped. It does not tell you that the button's label was cut in half. ScreenProof runs the Maestro flows you already have, looks at each screen they pass through, and reports text that is cut off, overlapping, spilling out of its box or running off the edge.

![A demo shop page with four layout faults marked in red](docs/images/marked.png)

## What you get

- **A PDF report** with test results, each fault on its own screenshot, and a gallery of every screen checked.
- **The marked screenshots** as separate files, with the originals kept unmarked.
- **`results.json`** for your own scripts.

![Pages from a ScreenProof report](docs/images/report.png)

## Requirements

- [Maestro](https://docs.maestro.dev/getting-started/installing-maestro) 2.12 or later, and Java 17 or later
- [uv](https://docs.astral.sh/uv/), or Python 3.10 or later
- An Android emulator or device, or an iOS simulator on a Mac. Web tests need neither.

## Install

### As a Claude Code plugin

```
/plugin marketplace add eperg/screenproof
/plugin install screenproof@screenproof
```

Then ask in plain words: *"Test my app and give me the PDF."* Claude runs the flows, looks at every screenshot, adds faults that need judgement, dismisses false alarms with a reason, and builds the report.

### As a command

```bash
uv tool install git+https://github.com/eperg/screenproof
screenproof doctor
```

The command does not use an AI model and needs no account.

## Use

Start your emulator or simulator with the app installed, then:

```bash
screenproof test .maestro --app-name "My App"
```

Results go to `screenproof-results/<date and time>/`. To try it without an app, use the demo shop in this repository, which has faults on purpose:

```bash
git clone https://github.com/eperg/screenproof && cd screenproof
python3 -m http.server 8123 --bind 127.0.0.1 --directory examples/web
```

In a second terminal:

```bash
uv run screenproof test examples/web --app-name "Harbour Tea"
```

One of its two tests fails on purpose, so you can see how a failure is reported.

| Option | Purpose |
|---|---|
| `-e NAME=VALUE` | Pass a variable to the flows. Repeat for more. |
| `--platform android` or `ios` | Choose the kind of device when both are running. |
| `--device ID` | Choose one device. |
| `--out FOLDER` | Choose the results folder. It must be empty. |
| `--fail-on-faults` | Exit with 1 for faults of high or medium severity, not only failed tests. |

Exit codes: `0` passed, `1` a test failed, `2` ScreenProof could not run or had to stop early.

## What it checks

| Check | Android | iOS | Web |
|---|:---:|:---:|:---:|
| Test steps pass | Yes | Yes | Yes |
| Text cut short with dots | Yes | Yes | Yes |
| Text running off the screen | Yes | Yes | Yes |
| Text spilling out of its box | Yes | Yes | Yes |
| Items overlapping | Yes | Yes | Yes |
| Buttons under 48 x 48 dp | Yes | No | No |
| Buttons with no name for screen readers | Yes | No | No |

Maestro does not say which items can be tapped on iOS and web, so the last two checks are for Android only. [How each check works](docs/checks.md) explains the rules and the known false alarms.

## Limits

- It checks only the screens your flows visit.
- It cannot tell whether a screen makes sense. Use the Claude Code review, or a person, for that.
- A flow that passes a value from one step to another (for example with `evalScript` or `copyTextFrom`), uses hooks, or runs a sub-flow whose name is a variable, runs in one piece. Only its last screen is checked, and the report says so.
- ScreenProof runs flows one step at a time through Maestro's own connection for tools. Timing can differ slightly from `maestro test`.
- Web support in Maestro is in beta. It opens a visible, desktop-sized Chrome window. Leave that window alone while tests run. If a page appears in it that your site did not open, ScreenProof stops before taking a picture of it.
- The PDF font covers Latin, Greek, Cyrillic and several other scripts, but not Chinese, Japanese, Korean or emoji.

## Privacy and safety

- ScreenProof sends nothing to its author. Maestro has its own analytics, which you can turn off with `MAESTRO_CLI_NO_ANALYTICS=1`. With the plugin, Claude reads your screenshots under your own Claude plan.
- Text a flow types and values given with `-e` are replaced with `***` in the report and `results.json`, if they are three characters or longer. **Screenshots and `maestro.log` are not altered**, so anything visible in the app can be read there. Use test accounts.
- Flows tap real buttons. Point your app at a test system, never at live data.

## More

- [How each check works](docs/checks.md)
- [Adding your own findings to a report](docs/review.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)
- [Changes](CHANGELOG.md)

## Author

Made by **Eper Gaboni**, [epergaboni.com](https://epergaboni.com).

Released under the [MIT Licence](LICENSE). The reports use the DejaVu fonts under [their own licence](src/screenproof/fonts/LICENSE-DejaVu.txt). ScreenProof is an independent project and is not affiliated with Maestro or mobile.dev.
