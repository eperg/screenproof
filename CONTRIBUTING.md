# Contributing

Bug reports and pull requests are welcome.

## Reporting a false alarm or a missed fault

Open an issue with the platform, the name of the check, and a cropped screenshot. Remove personal details and anything confidential first.

## Working on the code

```bash
git clone https://github.com/eperg/screenproof && cd screenproof
uv sync
uv run pytest
uv run ruff check .
```

The tests draw their own screens and use a stand-in for Maestro, so they need no device. If you change a check, add one test for the fault it should find and one for a similar screen it should leave alone.

Before a pull request that changes how Maestro is run, also try the demo shop described in the README.
