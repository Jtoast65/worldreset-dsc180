# Data licenses

This repository is for internal use. Any public release of data is decided separately by the
project owners, outside this repository; this file covers internal use only.

WorldReset's code is Apache-2.0 ([LICENSE](LICENSE)); the data keeps its provider's terms. The
table lists, per Source, the provider and its terms, what we may do with the data internally, and
the obligations that bind that use. Internal use means the seven uses of the project's decision
list v1 (2026-10-10), Table B columns s1–s7:

1. keep a copy on the group's servers;
2. serve it to group members' agents through the search and read Tools;
3. let a closed LLM API on a standard account (OpenAI, Anthropic) read it;
4. let a local open-weight model read it;
5. train generators or agents on it, or on trajectories that contain it, and run RSI;
6. share it among students and group members;
7. hosted runs: outside researchers' agents run inside our environment and get back scores only.

Every hosted run keeps four safeguards: a sandbox with no network egress; LLM calls only through
our model endpoints, never the submitter's keys; only scores and probability forecasts returned,
no tool outputs or traces; submission rate limits.

Every Record keeps its provenance (upstream URL, revision where there is one, capture time and
SHA-256). The `license_tag` column is the tag every Record of the Source carries: it names the
license basis. Each Source card's "License and use" section states the terms in more detail, with
the sections they come from and the date they were read; `tests/adapters/test_registry.py` checks
that the card and this table name every tag a Source's Records carry.

| Source | Provider and terms | What we may do internally | Obligations on internal use | `license_tag` |
|---|---|---|---|---|
| `forecast-news` | Hugging Face dataset [shash42/forecast-news](https://huggingface.co/datasets/shash42/forecast-news) (FutureSim's corpus of Common Crawl CC-NEWS captures): public, not gated, declares Apache-2.0. Vectors from [shash42/forecast-news-embeddings](https://huggingface.co/datasets/shash42/forecast-news-embeddings): public, not gated, declares MIT. [Common Crawl terms of use](https://commoncrawl.org/terms-of-use): crawled content may carry its owners' own terms (§2); respect third parties' copyrights in it (§3). | All seven uses: yes (Table B `forecast-news`). | Credit `shash42/forecast-news` at its revision and Common Crawl CC-NEWS; keep the Apache-2.0 notice, and the `NOTICE` that marks the sample's cut day files (§4); credit the embeddings table and its MIT license for vector segments built from its vectors; keep each article's `url` and `publisher`, and do not disguise where it came from (Common Crawl §2(j)): the text remains its publisher's. Common Crawl §9: the user indemnifies Common Crawl against claims arising from AI uses of crawled content, training included. | `shash42-forecast-news:apache-2.0:credit-CC-NEWS-keep-publisher-url` |
| `reddit-submissions` | Reddit user content through the [Arctic Shift](https://github.com/ArthurHeitmann/arctic_shift) archive API, which states no license. Reddit's [User Agreement](https://redditinc.com/policies/user-agreement) §5: users own their content and license it to Reddit; §7: no scraping without Reddit's consent. [Data API Terms](https://redditinc.com/policies/data-api-terms) (§2.4, §3.2, §6) and [Developer Terms](https://redditinc.com/policies/developer-terms) bind users of Reddit's API: its approval is needed; no sharing or licensing the data (Developer Terms §7.2) and no AI/ML training (§4.2) without written approval; content its author deleted or edited is to be deleted or modified (§3.3). Read 2026-10-10. | All seven uses: yes (Table B `reddit-submissions`). | Read only the Arctic Shift archive: never fetch from reddit.com or Reddit's Data API, which would bind us to Reddit's terms; keep no author or engagement fields (score, comment counts, flair, awards, removal and moderation fields); hosted runs keep the four safeguards above, which Table B repeats for this Source. Each page keeps its request URL and capture time, each Record its `permalink_url`. | `reddit-user-content:arctic-shift-archive:no-license-stated` |
| `reddit-comment-bundles` | Reddit user content through the [Arctic Shift](https://github.com/ArthurHeitmann/arctic_shift) archive API, which states no license; Reddit's terms as for `reddit-submissions` (User Agreement §5, §7; Data API Terms; Developer Terms §3.3, §4.2, §7.2; read 2026-10-10). | All seven uses: yes (Table B `reddit-comment-bundles`). | As for `reddit-submissions`: read only the Arctic Shift archive, never reddit.com or Reddit's Data API; keep no author or engagement fields (score, controversiality, flair, awards, removal and moderation fields); hosted runs keep the four safeguards above, which Table B repeats for this Source. Each page keeps its request URL and capture time; each Record names its comments' ids and its thread's `thread_url`. | `reddit-user-content:arctic-shift-archive:no-license-stated` |

| `ucdp-monthly` | UCDP [download terms](https://ucdp.uu.se/downloads/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (read 2026-10-19). | Store, serve, share and derive internally with attribution; no separate AI-training-specific statement verified; clarify uncertain uses with Xinyue. | Credit UCDP and dataset publications, link license, mark changes, no endorsement or added restrictions. Historical notices remain to review; linked full news articles are outside scope. Public full-data release is the owners' decision. | `ucdp:CC-BY-4.0:attribution` |
| `ucdp-quarterly` | UCDP [download terms](https://ucdp.uu.se/downloads/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (read 2026-10-19). | Store, serve, share and derive internally with attribution; no separate AI-training-specific statement verified; clarify uncertain uses with Xinyue. | Credit UCDP and dataset publications, link license, mark changes, no endorsement or added restrictions. Historical notices remain to review; linked full news articles are outside scope. Public full-data release is the owners' decision. | `ucdp:CC-BY-4.0:attribution` |
| `ucdp-annual` | UCDP [download terms](https://ucdp.uu.se/downloads/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (read 2026-10-19). | Store, serve, share and derive internally with attribution; no separate AI-training-specific statement verified; clarify uncertain uses with Xinyue. | Credit UCDP and dataset publications, link license, mark changes, no endorsement or added restrictions. Historical notices remain to review; linked full news articles are outside scope. Public full-data release is the owners' decision. | `ucdp:CC-BY-4.0:attribution` |
