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

Known false alarms:

- a list row passing under a floating bar or button
- a short message shown on top of the page

iOS also lists items that are scrolled out of sight or covered by a bar. ScreenProof ignores the hidden part, and ignores messages and pop-ups drawn in a layer over the page. A message that hides something important is therefore not reported on iOS.

If one screen has more than six overlaps, whole layers are probably stacked, and none are reported for that screen.

## Button is too small (low, Android)

Android advises at least 48 x 48 dp. The size comes from the device's own pixel density, read with `adb`. Without `adb` it is an estimate. Buttons cut by the edge of the screen or a scrolling area are skipped.

## Button has no name (medium, Android)

Reported when neither the button nor anything inside it has text or a description, so a screen reader has nothing to say.

## Test step failed (high)

The flow stops at the first failed step, as it does in Maestro. The report shows the screen at that moment.
