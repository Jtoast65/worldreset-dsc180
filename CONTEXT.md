# WorldReset

WorldReset is a chronological-replay environment for forecasting agents. It serves what was publicly knowable at a simulated time from heterogeneous historical sources, and scores forecasts against realized outcomes. It is environment infrastructure only: agents and their harnesses live outside it.

Use these terms in code, tests, issues and reviews, and avoid the listed synonyms. Change a definition through a pull request.

## Language

### Time

**As-of time**:
The simulated time at which a query is evaluated. A fixed-date query supplies it; an Episode's Clock controls it for stateful interaction.
_Avoid_: cutoff, forecast_date, T, now

**Evaluation As-of time**:
The later time a trusted evaluator uses to decide whether a Resolution is visible for scoring a finalized Forecast. It is independent of the Forecast's Episode Clock and does not move that Clock.

**Available-at** (`available_at`):
The As-of time from which a Record is visible: the best-evidenced estimate of when its information first became public (precise replay, 2026-10-06). Use an exact public instant when the Source or its release mechanism provides one (a timestamp, acceptance, scheduled release time, market close); when only the day (or month, quarter) is known, the last moment of that period in the Source's local zone; a capture of the exact payload (ours, or a public archive's copy with the same digest) only as the last resort, or when it is earlier than the day-end estimate. Replay is exact to the day: an error inside the day is accepted, an early reveal across a day boundary is not. It is independent of when WorldReset ingested the Record.
_Avoid_: visible_after_ts, published_at (when used as the gate), cutoff_date, date_publish

**Availability precision**:
The granularity of evidence supporting a Record's Available-at, not the precision of its stored UTC timestamp.

**Observed-at**:
The time the phenomenon a Record describes occurred or refers to, such as a CPI reference month or a storm position time. Never gates visibility.
_Avoid_: valid_time, event time, timestamp

**Vintage**:
The version of a value as it stood at a given Available-at. A later content revision is a new Record with its own evidence-backed Available-at, never an overwrite; this is distinct from an internal corpus version.
_Avoid_: revision (as the noun for the version), snapshot

**Visibility**:
The rule `Record.available_at <= effective As-of time` for either a fixed-date query or an Episode. The environment's core invariant.

**Leakage**:
Any reveal of information whose Available-at is after the As-of time, including indirect reveals through rankings, counts, snippets, identifiers, or entity lists.

### Content

**Source**:
One product from one provider with its own availability rule, for example "BLS CPI original releases". A provider such as "BLS" is not a Source.
_Avoid_: dataset, feed, provider, platform

**Archetype**:
A family of Sources that share a data form and therefore the same Tools, for example "vintaged numeric release" or "dated document stream".
_Avoid_: category, source type, data form, modality (modality means text, image, number: the medium, not the structure)

**Adapter**:
The code and declarations that turn one Source into Records: acquire, parse, and emit.
_Avoid_: collector, scraper, connector, integration

**Record**:
The smallest unit the environment can reveal. Carries an Available-at, a Source, and its native payload.
_Avoid_: document, row, item, chunk (unless it is literally a text chunk of a Record)

**Payload shape**:
How one Source's Record payloads read as text: the shared handler that reads them (HTML, wikitext, plain text, a headed section, or values only) and the payload fields it reads (the body, the public URL, the document's own title, a native table). Each Source declares one; nothing is guessed from which keys a payload has, and every field the shape does not read as text is shown as a value.
_Avoid_: document shape, schema, data form (an Archetype's)

**Raw capture**:
The unmodified bytes obtained from a Source, kept for provenance and re-parsing.
_Avoid_: raw, cache

**Adapter-run Manifest**:
The declaration of what one Adapter run produced: the adapter version and selection; counts (Records expected and emitted, duplicate copies, raw-only rows, gaps by reason); the coverage window (the first and last Available-at of its Records); its gaps; the checksum of every Raw capture it read; the license tags of its Records; the complete-coverage frontier; and the discovery cursor. The complete-coverage frontier is the Available-at instant up to which the run holds every Record of its selection's time window, stated only when the selection is one contiguous window and never later than the run's earliest Raw capture; the discovery cursor is the Source-specific position where the next discovery resumes. It describes Source acquisition and emission, not which corpus is published for reads.

**Environment Manifest**:
The immutable internal declaration of one published Environment version: its included Sources and their Source versions (each a set of month segments, one Lance dataset per month), plus qualified index identities when present. It is distinct from each Adapter-run Manifest and from a single Lance dataset version.

**Published head**:
The atomically replaceable pointer to the Environment Manifest selected by default Record reads. A physical latest Lance dataset version can contain unpublished work and does not select the Published head.

**Environment version**:
The internal identity of a published corpus described by an Environment Manifest, usable for strict reproduction when explicitly selected. It is not a Record's Vintage or the time its content became public.
_Avoid_: release, build, snapshot

### Interaction

**Episode**:
One agent's bounded, stateful interaction with the environment under one Clock and one Budget, including Forecast state. A fixed-date query does not require one.
_Avoid_: session, run, trajectory (a trajectory is the agent-side log of an Episode)

**Clock**:
The controller of an Episode's As-of time. A fixed Clock never moves; an advancing Clock moves forward in steps and never backward.

**Fixed-date Episode** / **Advancing Episode**:
An Episode under a fixed Clock / under an advancing Clock.

**Tool**:
One agent-callable operation whose results are filtered server-side by the effective As-of time of a fixed-date query or an Episode.
_Avoid_: action, endpoint, function

**Retriever**:
The component that ranks a search's eligible Records (visible at the As-of time and passing every filter) for a query. It never decides visibility and must not let Records after the As-of time change any result. Each Source names one; Sources naming the same Retriever are ranked together.
_Avoid_: search engine, ranker, index (an index is data a Retriever reads)

**Embedder**:
The component that turns texts into vectors for a dense Retriever: a query at search time, the chunks of Records when their vectors are built. Vectors of different models are never compared.
_Avoid_: encoder, embedding model (the model is what an Embedder runs)

**Harness**:
The agent-side program that drives interaction through Tools, with or without an Episode. Outside WorldReset.

**Budget**:
One Episode's total limit on environment data Tool calls, shared across its Questions and Clock steps. Advancing a Clock does not replenish it; Forecast/skip and scoring are separate from this query limit.

**Receipt**:
A verifiable statement identifying the published corpus and policy that produced a response. Trusted callers may receive full corpus identity; an agent-visible projection must preserve the As-of visibility boundary.
_Avoid_: checksum (an implementation of a Receipt), audit log (the server-side record, not the returned statement)

### Tasks

**Question**:
A forecast target with an opening time, one or more Prediction times, and a resolution rule.
_Avoid_: task, prompt, item, market

**Prediction time**:
An As-of time at which a Forecast on a Question is due. A Question may have several.
_Avoid_: cutoff, forecast_date, horizon (a horizon is the distance from a Prediction time to the Resolution)

**Forecast**:
A probabilistic statement submitted for a Question at a Prediction time.
_Avoid_: answer, prediction, guess

**Resolution**:
The realized outcome of a Question. A Resolution is itself a Record with an Available-at.
_Avoid_: answer, ground truth, label, settlement (settlement is when a platform closed the Question, not when the outcome became knowable)

**Score**:
A proper-scoring-rule loss comparing a finalized Forecast with a Resolution visible at an Evaluation As-of time. A skipped or unresolved checkpoint has no Score.
