# Values that must agree

A price or a balance can look perfect on two screens and still be different. Say which values belong together, and ScreenProof compares them.

```yaml
- name: Credit
  after: ["Available credit", "Credit you can use"]
- name: Start date
  after: "Starts on"
  pattern: '\d{1,2} \w+ \d{4}'
```

```bash
screenproof test .maestro --values values.yaml
```

| Field | Meaning |
|---|---|
| `name` | What the value is called in the report. |
| `after` | The words just before it, as each screen puts them. |
| `pattern` | A regular expression for the value. Without it, the first number or price is used. |
| `within` | `test` compares screens of the same test. `run` compares every test. The default is `test`. |

The value may be in the same piece of text as the label, or in one of the next three. The first screen that differs from the first value seen is reported.

A balance that rightly changes during a test, such as credit after a booking, is reported too. Leave such a value out, or dismiss the finding in a review. Personas are never compared with each other.

If a value was never found, or was on only one screen, the report says so.
