# Comparing two runs

```bash
screenproof report screenproof-results/<new run> --since screenproof-results/<earlier run>
```

This builds the usual reports again and adds two files to the new run's folder:

- `follow-up.pdf`, a short report of what changed
- `follow-up.json`, the same rows for a reviewer or a script

The earlier folder is only read. If it has a `review.json`, faults dismissed there are left out and faults added there are included. If the new run has a review, pass it with `--review` as well.

## What each word means

| Now | Meaning |
|---|---|
| Still there | The same fault is in the new run. |
| New | The new run has it and the earlier one did not. |
| Not seen | The new run reached the same screens and the check did not find it. |
| Not checked | The new run did not reach every one of the same screens, or could not make the same check. |
| Needs a look | A check cannot tell. A reviewer found it, its words are no longer on the screen, or the check left something out. |
| Fixed | A reviewer says so. ScreenProof never says it by itself. |
| False alarm | It is still reported, and the new review dismissed it. |

A screen is the same if the same step of the same test led to it, at the same size and with the same persona settings. Screens opened by `explore` are matched by their words instead, as it can take another way each time. If you change the steps of a flow, the screens after the change may not match.

One clean run does not prove that a fault which comes and goes is fixed. Run the tests more than once for those.

Faults of low severity are only counted. A failed test is in the table of tests, not among the faults.

## Adding your own notes

Add these to the new run's `review.json`. All of them are optional.

```json
{
  "reviewer": "Your name",
  "summary": ["Both tests pass.", "One fault is left."],
  "also_checked": ["The refund button on a real iPhone"],
  "not_tested": ["Paying with a real card"],
  "next_steps": ["Release the new version"],
  "follow_up": {
    "tests": [
      { "test": "Ask for a refund", "tested": "The refund button", "note": "It is there now" }
    ],
    "issues": [
      { "id": "f002", "status": "fixed", "now": "The full name wraps to two lines" },
      {
        "title": "The total was hidden on the car screen",
        "status": "fixed",
        "before": "Half hidden",
        "now": "Shown in full",
        "pictures": { "before": "s003", "now": { "screen": "s004", "box": [80, 410, 620, 480] } }
      }
    ]
  }
}
```

- `id` is the fault's id **in the earlier run**, as in `follow-up.json`. New faults are changed with `add` and `dismiss` instead.
- `status` is `fixed`, `still` or `not-checked`. `fixed` needs `now`, to say how you know. It is refused for a fault that the new run still reports.
- An issue with no `id` is a row of your own. It needs `title`, `status`, `before` and `now`.
- `pictures` chooses the screens to show, by their ids in each run. Use it where a changed flow means that ScreenProof could not match them.
- For one persona's row in the table of tests, add `"persona": "joan"`.
