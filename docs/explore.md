# Exploring without a flow

`screenproof explore` opens every screen it can reach in an Android app, or in an app on an iPhone simulator, and checks each one. It needs no flow and uses no AI model.

```bash
screenproof explore com.example.shop --test-system --app-name "My Shop"
```

**It taps real buttons.** Use it only on an app that points at a test system, with made-up accounts. `--test-system` is your confirmation of that, and it will not start without it.

## What it leaves alone

- Buttons whose names start with a risky word, such as pay, buy, book, confirm, OK, save, send, delete, cancel or sign out. It reads every word on the button, what a screen reader would say, and the developer's own name for it. It knows these words in English, German, French, Spanish, Portuguese, Italian, Dutch, Polish and Arabic. **The words cannot cover every case**, so add your own with `--avoid`.
- Buttons that show a phone number, as tapping one may start a call.
- Buttons with no name, as nothing says what they do.
- Buttons written in letters it has no words for, such as Chinese or Russian.
- Buttons that are wholly behind another button.
- Other apps. If a button opens one, ScreenProof goes back without taking a picture.

The report lists the buttons it left alone. If one is safe, allow it by its full name: `--allow "My bookings"`.

It taps each field once, to see whether the keyboard covers it. It does not type.

## Options

| Option | Purpose |
|---|---|
| `--start FLOW` | Run a flow first, for example to sign in. |
| `--avoid WORD` | Another word on buttons to leave alone. Repeat for more. |
| `--avoid-covers CODE` | Confirm that your `--avoid` words are enough for a language ScreenProof does not know, such as `ja`. |
| `--allow NAME` | A button that is safe, by its full name. Repeat for more. |
| `--max-screens N` | Stop after this many screens. The default is 40. |
| `--minutes N` | Stop after this many minutes. The default is 10. With personas, each one has this long. |

`--persona`, `--values`, `--device`, `--out` and `--fail-on-faults` work as they do for `screenproof test`.

## Limits

- Android, and iPhone simulators on a Mac. Not real iPhones, and not web.
- On an iPhone it goes back only with the app's own Back button. If there is none, or something may lie over it, it opens the app again. That is slower, but swiping back can set off a row's delete action.
- On an iPhone it can take a plain label for a button, as some apps do not say which is which. The same rules about risky words apply.
- On an iPhone, any app that stops while it is being explored counts as closed unexpectedly.
- It will not start if the app or phone is set to a language it has no risky words for. It cannot tell when an app is written in another language than the phone's, so check that yourself.
- It cannot get past a form, a sign-in page without `--start`, or anything that needs typing.
- It treats screens that share most of their words as one, so it may open one product and not the next.
- An app that closes unexpectedly is reported, and the rest of the app is still explored.

The idea of a robot that opens every control once, and avoids the risky ones, comes from [mobile-agent-testers](https://github.com/pierridotite/mobile-agent-testers). The code here is ScreenProof's own.
