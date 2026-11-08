# AI usage

Each contributor states here how they used AI tools on their part of the repository.

## Joey Sandoval: EIA, Treasury and ECB Sources

I used Claude (Anthropic), through Claude Code, as a coding assistant for the eight Sources
`treasury-rates`, `ecb-fx`, `eia-gasoline`, `eia-crude-prices`, `eia-wpsr`, `eia-steo`,
`eia-electricity-930-daily` and `eia-electricity-epm`. Claude helped clean the raw datasets, draft
the split plans for the Sources sheet, and write the Adapters, `acquire.py` scripts, Source cards,
tests and samples, and the shared EIA helpers in `src/worldreset/adapters/_eia/`. I chose the
sources, decided how each would be split after Xinyue's review, ran the Wayback downloads from my
own machine, and checked the results. The release times behind each `available_at` come from the
providers' own pages, which each card cites, not from the AI. Every Source passes the repository's
contract tests, its own tests on synthetic files, and a mini-world check that its Records are not
visible before their release time. Its parsers were also checked against real files from the
providers.
