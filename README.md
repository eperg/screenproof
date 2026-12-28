# ScreenProof

**Run your Maestro tests on Android, iOS and web. Check every screen on the way. Get a PDF with the faults marked in red.**

[![Tests](https://github.com/eperg/screenproof/actions/workflows/test.yml/badge.svg)](https://github.com/eperg/screenproof/actions/workflows/test.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

[Maestro](https://maestro.dev) tells you whether a button could be tapped. It does not tell you that the button's label was cut in half. ScreenProof runs the Maestro flows you already have, looks at each screen they pass through, and reports text that is cut off, overlapping, spilling out of its box or running off the edge.

![A demo tea shop in a browser, with four layout faults marked in red](docs/images/marked.png)

## What you get

- **A PDF report** with test results, each fault on its own screenshot, and a gallery of every screen checked.
- **A written report**, `report.md`, saying how far each persona got and which faults they met.
- **A follow-up report**, `follow-up.pdf`, when you compare a run with an earlier one. It shows what was wrong before, what is wrong now, and pictures of both.
- **A screen map**, `map.html`, showing every step from left to right with one row for each persona. It opens in any browser and works offline.
- **The marked screenshots** as separate files, with the originals kept unmarked.
- **`results.json`** for your own scripts.

![Two pages of a ScreenProof report: the test results, and each fault on its own screenshot](docs/images/report.png)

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

Run ScreenProof from your app's project folder, through Claude Code or in the terminal. It tests the running app, not the source code, so an Android or iOS app must be installed on a running emulator, simulator or device. A web app needs only its site running.

### With Claude Code

Install the plugin, open Claude Code in your project folder (in the terminal, or the Code tab of the desktop app) and ask:

> Start the emulator, install the app, test it with ScreenProof and give me the PDF.

Claude can start the emulator and install your build. If the project has no Maestro flows, it writes some for the main journeys. It then runs them, reviews the screenshots and builds the report. This works wherever Claude Code runs on your own computer:

| Where you ask | Does it work? |
|---|---|
| Claude Code in the terminal | Yes |
| Claude desktop app, Code tab, set to Local | Yes |
| Claude phone app, connected to Claude Code on your computer with Remote Control | Yes, while the computer is on |
| Claude in Chrome extension, a chat on claude.ai, or a cloud session | No. They cannot start a program on your computer |

### In the terminal

Install the command, then start your emulator or simulator with the app installed. ScreenProof does not start it for you.

```bash
cd path/to/your-app
screenproof test .maestro --app-name "My App"
```

`.maestro` is the folder of Maestro flows in your project. Use your own path if they are elsewhere. This route needs flows that already exist.

| Problem | What to do |
|---|---|
| `No matching device is switched on` | Start an emulator or simulator, then run the command again. |
| Java is missing | Install Java 17 or later and set `JAVA_HOME`. |
| Anything else about the set-up | Run `screenproof doctor` to see what is missing. |

Results go to `screenproof-results/<date and time>/` in the folder you ran it from.

### Try the demo

To try it without an app, use the demo shop in this repository, which has faults on purpose:

```bash
git clone https://github.com/eperg/screenproof && cd screenproof
python3 -m http.server 8123 --bind 127.0.0.1 --directory examples/web
```

In a second terminal:

```bash
uv run screenproof test examples/web --app-name "Harbour Tea"
```

One of its two tests fails on purpose, so you can see how a failure is reported.

### Options

| Option | Purpose |
|---|---|
| `-e NAME=VALUE` | Pass a variable to the flows. Repeat for more. |
| `--platform android` or `ios` | Choose the kind of device when both are running. |
| `--device ID` | Choose one device. |
| `--persona ID` | Run the flows as this persona. Repeat for more, or use `all`. |
| `--personas-file FILE` | Use your own personas from a YAML file. |
| `--values FILE` | Compare [values that must agree](docs/values.md), such as a balance shown on two screens. |
| `--out FOLDER` | Choose the results folder. It must be empty. |
| `--fail-on-faults` | Exit with 1 for faults of high or medium severity, not only failed tests. |

Exit codes: `0` passed, `1` a test failed, `2` ScreenProof could not run or had to stop early.

## Comparing with an earlier run

Fix the faults, run the same tests again, and then:

```bash
screenproof report screenproof-results/<new run> --since screenproof-results/<earlier run>
```

This adds `follow-up.pdf` to the new run's folder. It says which faults are still there, which are new, and which were not seen this time. A fault on a screen that the new run did not reach is listed as "Not checked", not as fixed. [What each word means, and how to add your own notes](docs/follow-up.md).

![Two pages of a follow-up report: what was wrong before and now, and pictures side by side](docs/images/follow-up.png)

## Exploring without a flow

```bash
screenproof explore com.example.shop --test-system --app-name "My Shop"
```

For a website, give its address instead:

```bash
screenproof explore http://localhost:3000 --test-system --app-name "My Shop"
```

This opens every screen it can reach in an Android app, on an iPhone simulator or on a website, with no flow and no AI model. It leaves alone buttons that look risky, such as pay, delete or send, and lists them in the report. **It taps real buttons, so use it only with a test system.** [More about exploring](docs/explore.md).

### Looking at a live website

```bash
screenproof explore https://www.example.com --look-only --app-name "My Site"
```

This opens the site's own links and checks each page. It presses no buttons, sends no forms and does not sign in, and it leaves out analytics and adverts. Use it only on a site that is yours or that you may test. [What it can and cannot promise](docs/explore.md#live-websites).


## Personas

A persona runs your flows on a phone or in a browser set up the way a particular person uses it. **No AI model is involved**, so it costs nothing beyond the time to run the flows again.

```bash
screenproof test .maestro --app-name "My App" --persona all
```

| Persona | Text size | Mode | Screen |
|---|---|---|---|
| `alex` | Normal | Light | The phone's own |
| `margaret` | 1.3 times | Light | Small, 360 x 640 dp |
| `sam` | Normal | Dark | The phone's own |
| `joan` | 2 times | Light | The phone's own |
| `layla` | Normal, in Arabic | Light | The phone's own |
| `greta` | Normal, in German | Light | The phone's own |

`all` means the first four. Layla and Greta change the app's language, which most flows are not written for, so ask for them by name. They work best with `explore`. Put `alex` first, so that there is something to compare with.

The reports say who met each fault, for example *"Seen as Joan. Not seen as Alex."* To add your own, write a file and pass it with `--personas-file`:

```yaml
- id: omar
  name: Omar
  about: Uses an older phone with larger text.
  text_size: 1.5        # 0.8 to 2.0
  theme: dark           # light or dark
  screen: [360, 740]    # width and height in dp, Android and web
  language: pt-BR       # Android 13 or later, an iPhone simulator, or web
```

Good to know:

- Each persona runs every flow from the start, so four personas take about four times as long. Flows must be safe to repeat.
- Personas share one phone, one after another. Start flows with `launchApp` and `clearState: true` so that each persona begins at the same place. Otherwise a fault may look like one persona's when it only depends on where the last one finished.
- A persona changes settings only. It does not explore, and it cannot notice a wrong price or confusing wording.
- A flow can fail on a small screen or with large text because the next button is further down. Use `scrollUntilVisible` in flows that you run as personas.
- Settings are put back when the run ends, fails or is stopped with Ctrl+C. They cannot be put back if the phone is disconnected or the program is killed outright. Use an emulator or simulator, not your own phone.
- A simulator's screen cannot be resized, so `screen` is skipped on iOS and the report says so. Physical iPhones are not supported.
- On the web, a persona sets the page's size, the browser's text size, light or dark mode and the language asked for. Chrome drops all of it when the run ends.

## What it checks

| Check | Android | iOS | Web |
|---|:---:|:---:|:---:|
| Test steps pass | Yes | Yes | Yes |
| Text cut short with dots | Yes | Yes | Yes |
| Text running off the screen | Yes | Yes | Yes |
| Text spilling out of its box | Yes | Yes | Yes |
| Items overlapping | Yes | Yes | Yes |
| Text too pale to read | Yes | Yes | Yes |
| [Values that must agree](docs/values.md) | Yes | Yes | Yes |
| Text that ignores the reader's text size (with personas) | Yes | Yes | Yes |
| Keyboard covering the field in use | Yes | Simulator | No |
| Text left untranslated (with personas) | Yes | Simulator | Yes |
| App closing unexpectedly (with `explore`) | Yes | Simulator | No |
| Page that does not load, or is left empty | No | No | Yes |
| Pictures that do not load | No | No | Yes |
| Script errors on the page | No | No | Yes |
| Buttons under 48 x 48 dp | Yes | No | No |
| Buttons with no name for screen readers | Yes | No | No |

Maestro does not say which items can be tapped on iOS and web, so the last two checks are for Android only. The keyboard, language and crash checks read an Android phone with `adb`, and an iPhone simulator with Apple's own tools and Maestro's driver. They do not work on a real iPhone. [How each check works](docs/checks.md) explains the rules and the known false alarms.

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

- [Exploring without a flow](docs/explore.md)
- [Values that must agree](docs/values.md)
- [How each check works](docs/checks.md)
- [Adding your own findings to a report](docs/review.md)
- [Comparing two runs](docs/follow-up.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)
- [Changes](CHANGELOG.md)

## Author

Made by **Eper Gaboni**, [epergaboni.com/screenproof](https://epergaboni.com/screenproof/).

Released under the [MIT Licence](LICENSE). The reports use the DejaVu fonts under [their own licence](src/screenproof/fonts/LICENSE-DejaVu.txt). ScreenProof is an independent project and is not affiliated with Maestro or mobile.dev.
