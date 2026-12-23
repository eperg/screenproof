# Exploring without a flow

`screenproof explore` opens every screen it can reach in an Android app, in an app on an iPhone simulator, or on a website, and checks each one. It needs no flow and uses no AI model.

```bash
screenproof explore com.example.shop --test-system --app-name "My Shop"
```

**It taps real buttons.** Use it only on an app that points at a test system, with made-up accounts. `--test-system` is your confirmation of that, and it will not start without it.

## Websites

```bash
screenproof explore http://localhost:3000 --test-system --app-name "My Shop"
```

It opens a Chrome window, follows each link once and presses each button once. It stays on the address you gave, including its port.

A site on your own computer needs only `--test-system`. For any other, name it as well, to show that it is a test site: `--test-site staging.example.com`. **Never explore a live site in this way.** For a live site, see [below](#live-websites).

Chrome itself refuses these while a site is explored, whatever the button is called:

- opening another site or a new window
- sending a form, or any other request that is not for reading, from the page, a frame in it or a worker
- opening an address that looks risky, such as `/logout` or `/account/delete`
- downloading a file

It also answers no to any question in a pop-up box, and does not press fields or lists of choices. The report lists the requests that were stopped, and the buttons they came after. If one is safe, allow its address: `--allow-path /cancel-policy`.

Some sites cannot show anything without sending data, for example those that use GraphQL. `--allow-sending` lets the page's scripts send data to the site itself. Forms, other sites, risky addresses and requests to delete stay refused.

**It cannot stop everything.** A site may change data when an ordinary address is opened, or through a live connection (WebSocket). That is why it must be a test site.

## Live websites

```bash
screenproof explore https://www.example.com --look-only --app-name "My Site"
```

`--look-only` is for a site that real people use. It needs no confirmation that the site is a test site, because it only looks:

- It presses nothing. It opens links by their address, so nothing attached to a click can run, and it scrolls each page to the end or for six screens.
- It sends nothing and does not sign in. Everything that Chrome refuses on a test site is refused here too, along with live connections (WebSocket and WebRTC) and service workers.
- It leaves out common analytics and adverts, so that these visits are not counted. Your own server's log still shows them.
- It does not open links whose address may do something, such as `/basket/add/7`, `/email/opt-out/7` or `?add-to-cart=12`. Of what can follow a `?`, it opens only what is for reading, such as `?page=2`.
- It does not open links whose names start with a word such as delete, cancel, confirm or log out.

**It cannot know what an address does.** If your site changes something when an ordinary-looking address is opened, opening it will do that, as it would for a search engine.

**It cannot stop every video-call connection.** WebRTC is switched off in the page itself, but a sandboxed frame inside it can still open a connection when the page loads.

A cookie notice stays on the screen, because closing it would mean pressing a button. Pages that need to send data before they show anything may look empty. Use it only on a site that is yours or that you may test.

## What it leaves alone

- Buttons whose names start with a risky word, such as pay, buy, book, confirm, OK, save, send, delete, cancel or sign out. It reads every word on the button, what a screen reader would say, and the developer's own name for it. It knows these words in English, German, French, Spanish, Portuguese, Italian, Dutch, Polish and Arabic. **The words cannot cover every case**, so add your own with `--avoid`.
- Buttons that show a phone number, as tapping one may start a call.
- Buttons with no name, as nothing says what they do.
- Buttons written in letters it has no words for, such as Chinese or Russian.
- Buttons that are wholly behind another button.
- Other apps. If a button opens one, ScreenProof goes back without taking a picture.

The report lists the buttons it left alone. If one is safe, allow it by its full name: `--allow "My bookings"`.

On a phone, it taps each field once, to see whether the keyboard covers it. It does not type.

## Options

| Option | Purpose |
|---|---|
| `--start FLOW` | Run a flow first, for example to sign in. |
| `--avoid WORD` | Another word on buttons to leave alone. Repeat for more. |
| `--avoid-covers CODE` | Confirm that your `--avoid` words are enough for a language ScreenProof does not know, such as `ja`. |
| `--allow NAME` | A button that is safe, by its full name. Repeat for more. |
| `--look-only` | For a live website: open links and check pages, but press and send nothing. |
| `--test-site HOST` | Confirm that a website that is not on this computer is a test site. |
| `--allow-path PATH` | An address on a website that is safe although it looks risky. Repeat for more. |
| `--allow-sending` | Let a website's own scripts send data to it. |
| `--max-screens N` | Stop after this many screens. The default is 40. |
| `--minutes N` | Stop after this many minutes. The default is 10. With personas, each one has this long. |

`--persona`, `--values`, `--device`, `--out` and `--fail-on-faults` work as they do for `screenproof test`.

## Limits

- Android, iPhone simulators on a Mac, and websites in Chrome. Not real iPhones.
- On a website it does not look inside frames, such as a map or a payment box, and does not open menus that need the mouse to rest on them.
- On an iPhone it goes back only with the app's own Back button. If there is none, or something may lie over it, it opens the app again. That is slower, but swiping back can set off a row's delete action.
- On an iPhone it can take a plain label for a button, as some apps do not say which is which. The same rules about risky words apply.
- On an iPhone, any app that stops while it is being explored counts as closed unexpectedly.
- On a website it presses nothing on a page that says it is in a language it has no risky words for. A button that is only a picture, drawn by the page's styles, has no name it can read.
- It will not start if the app or phone is set to a language it has no risky words for. It cannot tell when an app is written in another language than the phone's, so check that yourself.
- It cannot get past a form, a sign-in page without `--start`, or anything that needs typing.
- It treats screens that share most of their words as one, so it may open one product and not the next.
- An app that closes unexpectedly is reported, and the rest of the app is still explored.

The idea of a robot that opens every control once, and avoids the risky ones, comes from [mobile-agent-testers](https://github.com/pierridotite/mobile-agent-testers). The code here is ScreenProof's own.
