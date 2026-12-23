# How each check works

After each step, ScreenProof waits until two readings of the screen agree. It then uses the list of elements that Maestro reports and the screenshot taken between those readings. Screens with the same elements are kept once.

## Text is cut short (medium)

Apps shorten long text with three dots, but still report the full text. ScreenProof looks in the picture for three equal dots at the foot of the last line. If the app's own text does not end in dots, the text has been cut.

Shortening is sometimes intended, for example in a list of article titles. Dismiss those in a review.

## Text runs off the screen (medium)

Reported when a text box passes the left or right edge, or when letters are drawn right up to the right edge. Text inside a sideways-scrolling list is ignored on Android and iOS. The web does not report those lists, so the last card in one may be flagged.

## Text spills out of its box (medium)

Reported when a single line of text carries on past the right side of its own box, with nothing else beside it.

## Items overlap (medium)

Reported when two pieces of text, or two Android buttons, share the same space. Empty space to the right of a label does not count.

On the web, words in the middle of a sentence, such as a bold word or a link that wraps to a new line, are not counted as overlapping or spilling.

Known false alarms:

- a list row passing under a floating bar or button
- a short message shown on top of the page

iOS also lists items that are scrolled out of sight or covered by a bar. ScreenProof ignores the hidden part, and ignores messages and pop-ups drawn in a layer over the page. A message that hides something important is therefore not reported on iOS.

If one screen has more than six overlaps, whole layers are probably stacked, and none are reported for that screen.

## Button is too small (low, Android)

Android advises at least 48 x 48 dp. The size comes from the device's own pixel density, read with `adb`. Without `adb` it is an estimate. Buttons cut by the edge of the screen or a scrolling area are skipped.

## Button has no name (medium, Android)

Reported when neither the button nor anything inside it has text or a description, so a screen reader has nothing to say.

## Text is hard to read (medium)

Compares the colour of the letters with the plain colour behind them. Reported below a contrast of 3 to 1, which is the least the accessibility guidelines (WCAG) allow for large text. Small text should reach 4.5, but smooth edges make thin letters measure paler than they are, so text between 3 and 4.5 is not reported. Text on pictures and on disabled buttons is skipped.

## The keyboard covers the field (high, Android and iPhone simulator)

Reported when the keyboard is open and less than half of the field in use is in view. Maestro leaves out what the keyboard covers, so a hidden field is noticed by its absence.

An iPhone does not say which field is in use. There, it is reported only when a field is covered and no other field is in view.

Known false alarm: an app that opens the keyboard with no field in use.

## Two screens show different values (high)

See [values that must agree](values.md).

## Text ignores the reader's text size (medium, with personas)

Measures the letters for the persona with the smallest text and again for one whose text is at least 1.25 times larger. Reported when three or more pieces of text on a screen, and at least half of those compared, did not grow.

A browser gives the size of its letters, so on the web they are not measured in the picture. Text set in `px` does not grow. Text set in `rem` does.

## Text is not translated (medium, with personas, not on a real iPhone)

Reported when a persona with another language sees text of two or more words that the first persona also saw. Names of people, places and products are false alarms.

## The app closed unexpectedly (high, with explore)

On Android this is read from the phone's own record of crashes. On an iPhone simulator it means the app stopped running.

## The page did not load properly (high, web)

Reported when the server answers with an error, such as 404, or when a button leaves the page empty.

## A picture did not load (medium, web)

Reported for a picture in view that the browser could not load. Background pictures are not checked.

## The page has a script error (medium, web, with explore or personas)

Reported for errors that the page's own scripts did not deal with. The error may come from a step just before the screen shown.

## Test step failed (high)

The flow stops at the first failed step, as it does in Maestro. The report shows the screen at that moment.
