# Adding your own findings to a report

The checks measure position and pixels. A review adds what only a reader would notice, and removes false alarms. The Claude Code plugin does this for you. You can also do it by hand.

1. Run your tests.
2. Open `results.json` for the ids of findings (`f001`) and screens (`s001`).
3. Write a `review.json`:

```json
{
  "reviewer": "Your name",
  "summary": "Booking works. The refund wording needs attention.",
  "not_tested": ["Paying with a real card"],
  "dismiss": [
    { "id": "f003", "reason": "The row is passing under the search bar." }
  ],
  "add": [
    {
      "screen": "s004",
      "box": [80, 410, 620, 480],
      "severity": "high",
      "title": "Wrong date",
      "detail": "The booking is for 6 May but this says 5 May."
    }
  ]
}
```

4. Build the PDF again:

```bash
screenproof report screenproof-results/<date and time> --review review.json
```

`box` is `[left, top, right, bottom]` in pixels of the picture in `screens/`. Leave it out if the fault is the whole screen. `severity` is `high`, `medium` or `low`.

Dismissed findings stay in the PDF with their reasons. A failed test cannot be dismissed. `results.json` is never changed by a review.
