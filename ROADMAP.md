# ODIS Core roadmap

## 0.3.0 · Reviewed requests

Saved plans reference existing notes. Summary and comparison templates run only after explicit local approval. Model responses remain ephemeral.

## 0.3.1 · Integration coverage

The suite uses a loopback stub for HTTP round trips, invalid JSON and oversized replies. A simulated timeout checks audit behavior. Live Ollama verification is still pending.

## 0.4.0 · Research history

Implemented opt-in metadata and separate response retention. JSON export accepts explicit run IDs.

## 0.5.0 · Desktop review

The desktop window handles source selection, request review and history.

## 0.5.1 · Model adapter

The Ollama adapter is isolated from CLI approval and desktop review.

## 0.6.0 · Sequential review

The CLI preflights plans, requires approval for each request and stops on cancellation or error. Each approved success commits independently. No schema change. Run test_transport.LiveOllama with ODIS_TEST_LOCAL_MODEL on a machine with a verified local model before tagging.

## 0.7.0 · Local image review

Offline PNG review shows a thumbnail in Tk and snapshot metadata in the CLI. The normalized image stays in memory. No paths or pixels enter the database, audit or exports.

## 0.8.0 · Local vision

A single question and rebuilt PNG require request-specific approval. The CLI keeps vision outside the notebook. Synthetic loopback checks cover the wire format.

## 0.8.1 · History retention

The clear-responses command previews selected runs and clears only answer text after confirmation. Metadata and IDs survive. Unknown IDs abort the transaction.

## Pending before release · Local model verification

Run both LiveOllama tests with verified local text and vision models. Record the outcome before tagging. The stub tests cannot establish model compatibility.

```sh
ODIS_TEST_LOCAL_MODEL=TEXT_MODEL ODIS_TEST_LOCAL_VISION_MODEL=VISION_MODEL python3 verify_models.py
```

Use already installed offline models. Both cases must run without skips. If either fails, fix the adapter or document the supported model requirements before a release. Do not publish local prompts, responses, paths or machine identifiers.

## 0.8.2 · Strict verification

The release check fails on absent configuration, skipped cases or incomplete replies. Real-model verification remains pending until both models are available offline.

## 0.9.0 · History and export

History supports an exclusive ID cursor. Selected runs can be streamed into a new JSON file with explicit consent for answers.

## 0.9.1 · Desktop history

The desktop history table pages through metadata and exports selected runs. Response inclusion needs separate confirmation for each export.

## 0.9.2 · Desktop retention

History previews the affected IDs and clears saved answers only after confirmation. The existing CLI transaction preserves run metadata.

## 0.9.3 · Adapter completion

Reject incomplete text and vision replies. Validate model names before saving plans or starting a sequence, while keeping legacy previews readable.

## 0.10.0 · Desktop vision review

The desktop computes the CLI request digest from the displayed PNG snapshot, question and model. Inference still requires explicit CLI approval. No database changes.

## 0.10.1 · Verification diagnostics

Report both missing settings and separate text and vision outcomes. Live checks remain pending. The next step is to run verify_models.py on an offline installation and record a successful 2/2 result for the tested commit before tagging.

## 0.11.0 · Vision run history

Successful approved vision requests can opt in to the same local history and export flow. Metadata records the run type, model and UTC time without the question, path, image, image hash or request digest. Saving the plaintext reply remains a separate choice. Existing databases gain a default `plan` run type without rewriting rows. Live model verification is still required before tagging.

## 0.11.1 · History type filters

CLI and desktop history can isolate plan or vision runs while keeping ID cursor pagination stable. Exports continue to use explicit selected IDs across both types.

## 0.12.0 · Verifiable exports

File exports can opt in to a restricted SHA-256 sidecar. Offline verification streams the JSON without opening the notebook or printing its contents. Existing JSON output and database rows are unchanged. A matching sidecar detects later changes but does not authenticate who created the files.

## 0.12.1 · Desktop export verification

Desktop history can request the same sidecar for selected exports. The main window verifies a chosen JSON and adjacent checksum without displaying the file or requiring a notebook record.

## 0.13.0 · Local text adapters

Reviewed plans and single-note questions can select Ollama or a fixed-loopback OpenAI-compatible text server. The adapter is stored in plans and run metadata and is bound into new non-Ollama approval digests. Existing plans and databases default to Ollama without changing their digest. Vision remains on the separately verified Ollama path.

## 0.13.1 · Desktop adapter review

The desktop plan form selects and displays the text adapter before saving a review. History shows the adapter for recorded runs. PNG question review explicitly requires Ollama to avoid implying unsupported OpenAI-compatible vision transport.

## 0.14.0 · Authenticated local status API

A long-running standard-library HTTP service binds only to 127.0.0.1. Health is content-free. Authenticated status reports version and notebook row counts without notes, prompts, models or responses. The bearer token comes from the environment, is never stored, and is required before the notebook is created. All mutation methods are rejected.

## 0.14.1 · Read-only history API

Authenticated clients can page through run metadata with the same 1–50 limit, exclusive ID cursor and plan or vision filter as the CLI. Responses and source content are never returned. Query names, values and duplicates are validated before opening the database.

## 0.15.0 · Asset heartbeat state

The local database can register named monitoring targets and timestamp heartbeats. A deterministic CLI view classifies each asset as never seen, online or stale using an explicit 1–86400 second threshold. Monitoring works without a model. No network collector or agent protocol is implied yet.

## 0.15.1 · Read-only asset API

Authenticated loopback clients can read the same asset state with a validated stale threshold. Status includes the asset count. The API still rejects heartbeat writes, leaving state changes in the local CLI until an agent authentication protocol is designed.

## 0.16.0 · Local collector enrollment

An existing asset can rotate a random collector token into a new mode-0600 JSON credential file. SQLite stores only its SHA-256 hash and creation time, with an additive migration for existing databases. The command never prints or audits the token or path and never replaces a destination. No network endpoint consumes this credential yet.

## 0.16.1 · Authenticated loopback heartbeats

A same-host collector can submit an empty heartbeat to its asset-specific endpoint. Its separate bearer token is compared by hash, and a required 32–128 character idempotency key prevents the same event from creating another row. Only hashes are stored. All other API writes remain closed, and the fixed loopback binding, silent access log and additive receipt table preserve local operation and existing databases.

## 0.16.2 · One-shot local collector

A CLI client reads a bounded, private credential file and sends one heartbeat to a selected port on fixed `127.0.0.1`. It generates the idempotency key in memory and prints only the asset ID after validating the bounded response. Invalid files, permissive POSIX modes, symlinks where no-follow is available and unavailable or unexpected APIs fail without printing the credential path, token or key. The client never opens the notebook directly.

## 0.17.0 · Desktop asset dashboard

The existing local Tk interface opens a read-only asset table with an explicit 1–86400 second stale threshold and manual refresh. It shows asset ID, name, latest heartbeat UTC and derived state through the same CLI path, without tokens, receipt keys, background network access, model calls or database changes.

## 0.17.1 · Dashboard state triage

The asset window summarizes online, stale and never-seen counts and filters the current snapshot by those states without querying again. Threshold changes still require explicit refresh, and invalid input leaves the last valid snapshot visible. No state, token or database row is changed.

## 0.18.0 · Verifiable asset snapshots

The CLI writes the current derived asset state and explicit stale threshold to a new mode-0600 JSON file, with an optional adjacent SHA-256 sidecar accepted by the existing offline verifier. The atomic no-overwrite flow exports only IDs, names, latest heartbeat times and states—never collector tokens, token hashes or idempotency receipts—and does not change the database.

## 0.18.1 · Desktop asset snapshot export

The asset window exports the full reviewed snapshot through the same protected CLI path, with an optional SHA-256 sidecar. Export requires the current stale threshold to match the last successful refresh, so a changed threshold cannot silently disagree with the reviewed table. State filters remain display-only and never narrow the exported registry.

## 0.19.0 · Asset heartbeat history

CLI and authenticated loopback clients can page through one asset's heartbeat event metadata with a stable exclusive ID cursor and a 1–50 limit. Results contain only event ID, asset ID and received UTC time—never collector tokens, token hashes or idempotency receipts. Reads do not change the additive database schema or require a model.

## 0.19.1 · Desktop heartbeat timeline

The asset dashboard opens a manually paged, read-only event timeline for the selected asset through the same CLI metadata path. Pages show only event ID and received UTC time, never query in the background, and preserve the existing stable cursor behavior without changing the database.

## 0.20.0 · Verifiable heartbeat exports

The CLI writes one asset's complete heartbeat event metadata to a new mode-0600 JSON file with an optional SHA-256 sidecar. The no-overwrite export contains only the asset ID and event IDs with received UTC times—never the asset name, collector credentials, token hashes or idempotency receipts—and leaves the database unchanged.

## 0.20.1 · Desktop heartbeat export

The desktop heartbeat window exports the selected asset's complete timeline through the same protected CLI path, with an optional SHA-256 sidecar. Export is deliberately independent of the currently displayed page, uses explicit user action, and remains offline and metadata-only.

## 0.21.0 · Heartbeat gap analysis

The CLI deterministically identifies intervals longer than an explicit 1–86400 second threshold between sequential events for one asset. Metadata-only results page newest-first with a stable exclusive ending-event cursor and a 1–50 limit, without models, background work, database changes, names or credential data.

## 0.21.1 · Desktop heartbeat gap review

The local heartbeat history window opens a manually requested, paged table of intervals exceeding an explicit threshold. It uses the same metadata-only CLI path, performs no background polling or model calls, and presents gaps as review signals rather than proof of an intrusion or outage.

## 0.22.0 · Verifiable heartbeat gap reports

The CLI exports one asset's complete thresholded gap report to a new mode-0600 JSON file with an optional SHA-256 sidecar. The document records the explicit threshold and metadata-only intervals, never names, credentials or receipt hashes, and uses the existing atomic no-overwrite and offline verification flow.

## 0.22.1 · Desktop heartbeat gap export

The local gap-review window exports the complete report for its reviewed asset and fixed threshold through the same protected CLI path, optionally with a SHA-256 sidecar. Export is an explicit action independent of the visible page and does not change the database or invoke a model.

## 0.23.0 · Read-only heartbeat gap API

Authenticated loopback clients can page through the same thresholded heartbeat-gap metadata with strict query validation and a stable exclusive ending-event cursor. The endpoint remains read-only, returns no asset name or credential data, and uses the existing fixed 127.0.0.1 binding without schema changes or model calls.

## 0.24.0 · Heartbeat coverage summary

The CLI summarizes one asset's event count, first and latest event times, number of intervals exceeding an explicit threshold, and longest positive interval. The metadata-only read is deterministic by event ID, leaves the database and schema unchanged, excludes names and credentials, and does not interpret a gap as proof of an incident.

## 0.24.1 · Desktop heartbeat coverage summary

The local heartbeat window loads the same coverage summary only after an explicit refresh and binds it to the currently reviewed gap threshold. It shows counts, event bounds and the longest positive interval without names, credentials, background polling, model calls or database changes.

## 0.25.0 · Verifiable heartbeat summary export

The CLI writes one asset's thresholded coverage summary to a new mode-0600 JSON file with an optional SHA-256 sidecar. The atomic no-overwrite export records only the asset ID, explicit threshold and derived heartbeat metadata, excludes names and credentials, and leaves the database unchanged.

## 0.25.1 · Desktop heartbeat summary export

The local heartbeat window exports the complete coverage summary only after an explicit refresh at the same threshold. The action uses the protected CLI path, optionally writes a SHA-256 sidecar, rejects a changed or unreviewed threshold, and exposes no names, credentials or model output.

## 0.26.0 · Read-only heartbeat summary API

Authenticated loopback clients can read the same thresholded coverage summary through a strictly validated endpoint. The response remains metadata-only, excludes names and credentials, uses the fixed 127.0.0.1 service, and adds no write access, schema changes, background work or model calls.

## 0.27.0 · Fleet heartbeat-state summary

The local CLI counts registered assets in online, stale and never-seen states at an explicit threshold without returning asset names or event details. The deterministic read shares the existing state rules, changes no rows or schema, performs no background work and requires no model.

## 0.27.1 · Verifiable fleet summary export

The CLI writes the name-free fleet heartbeat-state summary to a new mode-0600 JSON file with an optional SHA-256 sidecar. The atomic no-overwrite flow records only the explicit threshold and aggregate counts, rolls back on sidecar conflicts, and changes no database state.

## 0.27.2 · Desktop fleet summary export

The local asset dashboard exports the aggregate name-free summary only when its threshold matches the last explicit refresh. The manual action uses the protected CLI path, optionally creates a SHA-256 sidecar, ignores display filters and exposes no asset names, timestamps or credentials.

## 0.28.0 · Read-only fleet summary API

Authenticated loopback clients can read the same name-free fleet heartbeat-state summary with a strictly validated stale threshold. The endpoint returns only aggregate counts, remains read-only, uses the fixed 127.0.0.1 service and adds no schema changes, background work or model calls.

## 0.29.0 · Machine-readable fleet check

The local CLI emits the same name-free fleet summary and exits with status 2 when any asset is stale or has never reported, 0 when all registered assets are online, and 1 for invalid input or runtime failure. This supports explicit supervisor and CI checks without creating a scheduler, background process, network request, schema change or model call.

## 0.30.0 · Minimal fleet attention queue

The local CLI lists only the IDs and derived states of stale and never-seen assets at an explicit threshold. Online assets, names, heartbeat timestamps and credentials are excluded, enabling least-disclosure operator triage without a model, network request, background polling or database change.

## 0.30.1 · Verifiable fleet attention export

The CLI writes the complete minimal attention queue to a new mode-0600 JSON file with an optional SHA-256 sidecar. Atomic no-overwrite publication includes only the explicit threshold, IDs and stale or never-seen states, rolls back on sidecar conflicts and changes no asset or heartbeat rows.

## 0.30.2 · Desktop fleet attention export

The local asset dashboard exports the complete minimal attention queue only when its threshold matches the last explicit refresh. The manual action uses the protected CLI path, optionally creates a SHA-256 sidecar, ignores display filters and exposes no asset names, heartbeat timestamps or credentials.

## 0.31.0 · Read-only fleet attention API

Authenticated loopback clients can read the same minimal attention queue with a strictly validated stale threshold. The endpoint returns only IDs and stale or never-seen states, remains read-only, uses the fixed 127.0.0.1 service and adds no schema changes, background work or model calls.

## 0.32.0 · Bounded offline log summary

The CLI reads a regular local log of at most 64 MiB and returns only byte, line and normalized severity counts plus SHA-256. It refuses symlinks where the platform provides no-follow open, never prints the path or content, creates no notebook, stores no log data, performs no network request and invokes no model.

## 0.32.1 · Verifiable log summary export

The CLI writes the content-free log summary to a new mode-0600 JSON file with an optional SHA-256 sidecar. Atomic no-overwrite publication contains only counts and the source digest, rolls back on sidecar conflicts, prints no path or log content and creates no notebook record.

## 0.32.2 · Desktop log summary review

The local interface opens a chosen log only after explicit user action and displays the same content-free summary in a separate window. Protected export is bound to the reviewed source SHA-256 and is rejected if the file changes, with optional checksum output and no paths, lines, model calls or background reads.

## 0.33.0 · Machine-readable log check

The offline CLI emits the same content-free bounded log summary and exits with status 2 when at least one line is classified critical or error, 0 otherwise, and 1 for invalid input or runtime failure. It creates no scheduler or notebook and treats lexical severity as an operator signal, never proof of an incident.

## 0.34.0 · Content-free log comparison

The offline CLI compares two bounded regular logs and emits only their SHA-256 values plus byte, line and normalized severity deltas. It refuses unsupported inputs through the same protected reader, prints no paths or lines, creates no notebook and presents changes as review signals rather than incident conclusions.

## 0.34.1 · Verifiable log comparison export

The CLI writes content-free comparison hashes and deltas to a new mode-0600 JSON file with an optional SHA-256 sidecar. The shared atomic no-overwrite flow rolls back on sidecar conflicts, retains no paths or lines and creates no notebook record, network request or model call.

## 0.34.2 · Desktop log comparison review

The local log-summary window explicitly selects a baseline and displays only the content-free comparison. Protected export is bound to both reviewed source hashes and is refused if either log changes, with optional checksum output and no paths, lines, background reads or model calls.

## 0.35.0 · Machine-readable log regression check

The offline CLI emits the same content-free comparison and exits with status 2 only when critical or error counts increase from the baseline, 0 otherwise, and 1 for invalid input or runtime failure. It creates no scheduler or notebook and treats worsening lexical counts as review signals, not incident proof.

## 0.36.0 · Large streaming log inspection

All offline log summary, check, comparison and export paths now stream fixed 64 KiB chunks for files up to 1 GiB, with a separate 1 MiB maximum logical line. Counts and first-severity classification remain compatible while memory stays bounded, growing files still respect the explicit byte limit and no content, path, notebook data, network request or model call is introduced.

## 0.37.0 · Structured JSON Lines severity

Valid JSON object lines prefer recognized string values from `level`, `severity`, `log.level` or nested `log.level` before lexical scanning. Common syslog-style names normalize into the existing five levels; unsupported values, malformed JSON and ordinary text retain the prior bounded lexical behavior without emitting or storing any field content.

## 0.37.1 · Stable log snapshot verification

The shared offline reader fingerprints the opened file before and after streaming and rejects size, modification-time or identity changes instead of returning a potentially mixed digest and counts. All summary, check, comparison and export paths inherit the content-free failure without adding locks, background retries, paths or partial results.

## 0.38.0 · RFC syslog PRI severity

Lines beginning with a valid RFC syslog priority from 0 through 191 derive severity from `PRI % 8` before lexical scanning. Invalid priorities retain the prior fallback, message words cannot override a valid PRI, and only the existing aggregate levels are returned without parsing or storing host, application or message fields.

## 0.39.0 · Content-free HTTP access summary

The offline CLI counts `1xx` through `5xx` and unknown lines in common or combined HTTP access logs and selected structured JSON status fields. It shares the 1 GiB stable streaming reader, excludes addresses, identities, methods, URLs and messages, creates no notebook and treats response classes as operational context rather than attack evidence.

## 0.39.1 · Verifiable HTTP access summary export

The CLI writes content-free HTTP status-class counts to a new mode-0600 JSON file with an optional SHA-256 sidecar. Atomic no-overwrite publication can bind to the reviewed source digest, rolls back on sidecar conflicts and retains no address, identity, request, path or notebook record.

## 0.39.2 · Desktop HTTP access summary review

The local log-summary window explicitly opens a separate HTTP status-class view for the same reviewed source. Protected export is bound to its displayed digest and is refused if the log changes, with optional checksum output and no address, identity, request, URL, background read or model call.

## 0.40.0 · Machine-readable HTTP access check

The offline CLI emits the same content-free HTTP access summary and exits with status 2 when `5xx` exceeds its explicit non-negative limit or, when selected, `4xx` exceeds a separate limit. Status 0 means both limits pass and 1 means invalid input or runtime failure; no scheduler, notebook, request data or incident verdict is created.

## 0.41.0 · Verifiable HTTP access comparison

The offline CLI compares an approved baseline and current HTTP access log using only source hashes, metadata deltas and signed response-class deltas. A protected mode-0600 no-overwrite export can bind both reviewed digests and add a verifiable sidecar; no address, identity, request, URL, path, notebook data, network request or model call is emitted.

## 0.41.1 · Machine-readable HTTP access regression check

The comparison CLI exits with status 2 when the `5xx` increase exceeds an explicit non-negative allowance or, when selected, the `4xx` increase exceeds its separate allowance. Status 0 means configured increases pass and 1 means invalid input or runtime failure; known baseline errors alone do not trigger attention and no request data, incident verdict, scheduler or notebook is created.

## 0.41.2 · Desktop HTTP access comparison review

The local HTTP access-summary window explicitly selects a baseline and opens the same content-free response-class comparison. Protected export is bound to both displayed source digests and is refused if either access log changes, with optional checksum output and no address, identity, request, URL, path, background read or model call.

## 0.42.0 · Bounded gzip log inspection

All offline severity and HTTP access summary, check, comparison and export paths automatically recognize a gzip stream by its header. The existing limit applies independently to both compressed source and decoded bytes, line and stable-snapshot protections remain active, SHA-256 binds the exact compressed source, and fixed-size reads expose only a compression flag and decoded byte count without paths or content.

## 0.42.1 · Desktop gzip log review

The local current-log and severity or HTTP baseline selectors explicitly include gzip files. Review windows show only the inherited compression metadata, content-free counts and exact source digest, while protected exports remain bound to the compressed source and are refused after any source change.

## 0.43.0 · Journald JSON priority severity

Valid JSON object lines from `journalctl -o json` accept `PRIORITY` as an integer or one-character string from 0 through 7. It maps through the existing syslog severity classes before lexical message scanning, while a recognized existing named level retains precedence and invalid or boolean priorities preserve the prior fallback without returning any journal field or message.

## 0.44.0 · Content-free authentication log summary

The offline CLI classifies common sshd and PAM text or journald JSON `MESSAGE` lines into mutually exclusive accepted, failed, invalid-user and unknown counts. It inherits stable bounded plain or gzip reading and returns only aggregate counts plus source metadata, never identities, addresses, units, methods or messages; lexical matches remain operator context rather than attack conclusions.

## 0.44.1 · Verifiable authentication summary export

The CLI writes the content-free authentication counts to a new mode-0600 JSON file with optional SHA-256 sidecar verification. Atomic no-overwrite publication can bind to the reviewed source digest, rolls back on sidecar conflicts and retains no identity, address, unit, method, message, path or notebook record.

## 0.44.2 · Desktop authentication summary review

The local log-summary window explicitly opens a separate authentication outcome view for the same reviewed plain or gzip source. Protected export is bound to its displayed source digest and is refused if the log changes, with optional checksum output and no identity, address, unit, method, message, path, background read or model call.

## 0.45.0 · Machine-readable authentication check

The offline CLI emits the same content-free authentication summary and exits with status 2 when failed or invalid-user counts exceed their explicit non-negative limits, or when accepted outcomes exceed an optional separate limit. Defaults allow neither failed nor invalid-user matches and do not limit accepted outcomes; status 0 means all configured limits pass and 1 means invalid input or runtime failure, without an incident verdict, scheduler or notebook.

## 0.46.0 · Verifiable authentication log comparison

The offline CLI compares an approved baseline and current authentication log using only source hashes, metadata deltas and signed outcome deltas. A protected mode-0600 no-overwrite export can bind both reviewed digests and add a verifiable sidecar; no identity, address, unit, method, message, path, notebook data, network request or model call is emitted.

## 0.46.1 · Machine-readable authentication regression check

The comparison CLI exits with status 2 when failed or invalid-user increases exceed their explicit non-negative allowances, or when accepted outcomes exceed an optional separate allowance. Defaults allow neither failed nor invalid-user increases and do not limit accepted increases; known baseline events alone do not trigger attention, and status 1 remains reserved for invalid input or runtime failure.

## 0.46.2 · Desktop authentication comparison review

The local authentication-summary window explicitly selects a plain or gzip baseline and opens the same content-free outcome comparison. Protected export is bound to both displayed source digests and is refused if either log changes, with optional checksum output and no identity, address, unit, method, message, path, background read or model call.

## 0.47.0 · Content-free UFW firewall summary

The offline CLI classifies standard UFW text or journald JSON `MESSAGE` markers into mutually exclusive allow, block, reject, audit and unknown counts. It inherits stable bounded plain or gzip reading and returns only aggregate counts plus source metadata, never interfaces, addresses, ports, protocols, packet fields or messages; arbitrary iptables and nftables prefixes intentionally remain unknown.

## 0.47.1 · Verifiable firewall summary export

The CLI writes content-free UFW action counts to a new mode-0600 JSON file with optional SHA-256 sidecar verification. Atomic no-overwrite publication can bind to the reviewed source digest, rolls back on sidecar conflicts and retains no interface, address, port, protocol, packet field, message, path or notebook record.

## 0.47.2 · Desktop firewall summary review

The local log-summary window explicitly opens a separate UFW action view for the same reviewed plain or gzip source. Protected export is bound to its displayed source digest and is refused if the log changes, with optional checksum output and no interface, address, port, protocol, packet field, message, path, background read or model call.

## 0.48.0 · Machine-readable UFW action check

The offline CLI emits the same content-free firewall summary and exits with status 2 when any explicitly selected UFW action count exceeds its non-negative limit. At least one allow, block, reject, audit or unknown limit is required because firewall traffic has no safe universal threshold; status 0 means all configured limits pass and 1 means missing or invalid limits, invalid input or runtime failure.

## 0.49.0 · Verifiable UFW log comparison

The offline CLI compares an approved baseline and current UFW log using only source hashes, metadata deltas and signed action deltas. A protected mode-0600 no-overwrite export can bind both reviewed digests and add a verifiable sidecar; no interface, address, port, protocol, packet field, message, path, notebook data, network request or model call is emitted.

## 0.49.1 · Machine-readable UFW regression check

The comparison CLI exits with status 2 when any explicitly selected UFW action increase exceeds its non-negative allowance. At least one allow, block, reject, audit or unknown increase limit is required because firewall traffic has no safe universal baseline; known baseline actions alone do not trigger attention, status 0 means configured increases pass and 1 means missing or invalid limits, invalid input or runtime failure.

## 0.49.2 · Desktop UFW comparison review

The local firewall-summary window explicitly selects a plain or gzip baseline and opens the same content-free action comparison. Protected export is bound to both displayed source digests and is refused if either log changes, with optional checksum output and no interface, address, port, protocol, packet field, message, path, background read or model call.

## 0.50.0 · Offline adapter capability registry

A single fixed registry describes text and vision support plus the loopback transport of every adapter. The offline CLI lists this public metadata without opening the notebook or probing services, dispatch validation uses the same registry, and the desktop enables PNG question review only when the selected adapter declares vision support; endpoints, database compatibility and approval digests remain unchanged.

## 0.50.1 · Consent-gated local adapter smoke check

The CLI can send one fixed synthetic text prompt to either registered adapter only with explicit `--allow-local`. It validates the adapter and model before connecting, opens no notebook, stores nothing and returns only the adapter name with a passed state; replies, model names and exception details are suppressed on both success and failure, and no retry, discovery or remote fallback is added.

## 0.50.2 · Capability-gated synthetic vision check

The same consent-gated adapter check can select vision. The registry rejects text-only adapters before connecting, while a vision-capable adapter receives one deterministic metadata-free red PNG and fixed question. The image, model and reply are never printed or stored, the notebook remains unopened and the fixed failure path exposes no exception details.

## 0.51.0 · OpenAI-compatible local vision

The fixed-loopback `openai-local` adapter can send the reviewed metadata-free PNG through a Chat Completions `image_url` data URI. The selected adapter is bound into every new non-Ollama vision digest and recorded only as run metadata after explicit successful consent; legacy Ollama digests remain compatible, the desktop remains review-only, and no discovery, retry or remote fallback is added.

## 0.51.1 · Adapter-aware live verification

The strict opt-in 2/2 release check accepts separate explicit registered adapters for text and vision while defaulting both to Ollama for command compatibility. Both adapter/model pairs and declared capabilities are validated before either request, fixed synthetic inputs exercise the selected transports, and the report exposes no adapter value, model, reply or exception detail and adds no discovery, persistence, retry or fallback.

## 0.51.2 · Strict OpenAI-compatible completion contract

The fixed OpenAI-compatible transport accepts exactly one nonempty text choice only when `finish_reason` is explicitly `stop` and no top-level error is present. Missing or partial completion states fail without returning text or recording a run, while ephemeral real-loopback integration tests cover both text and reviewed PNG request bodies without requiring a live model.

## 0.51.3 · Reliable local log input

Invalid numeric journald priorities fall back to message classification. All four summaries handle excessive JSON nesting and malformed Unicode. Corrupt deflate data fails with a fixed message. The compressed digest pass enforces its byte limit even when the source grows.

## 0.52.0 · Foreground log monitoring

The local log-watch CLI streams per-poll counts for severity, HTTP, authentication or UFW. It follows completed new lines by default, bounds reads and handles detected rotation without joining fragments. Live model verification remains pending before tagging.

## 0.53.0 · Local watch thresholds

Repeated --max options flag per-poll counter increases above explicit limits. Finite runs remember earlier alerts and --stop-on-alert can exit immediately with status 2. Local output only.

## 0.54.0 · Desktop log watch

The desktop watches a selected plain log only after explicit start, with optional per-poll limits. A worker handles each bounded read. The window keeps 100 rows in memory and cancels future polls on stop or close.

## 0.54.1 · Delayed log rotation

Both interfaces surface up to three consecutive missing polls during rotation. The same source can resume at its cursor. New files start at zero. Initial absence, persistent gaps and access errors fail explicitly.

## 0.55.0 · Verifiable log-watch session export

A finite foreground watch can explicitly write one protected content-free session summary with an optional SHA-256 sidecar. It aggregates poll, line, event, counter and alert totals plus public limits and completion reason, while retaining no path, source digest, log content, notebook record or model data. Alert termination can export the completed prefix; interruption and read failure publish nothing.

## 0.55.1 · Desktop watch-session export

The local watch window aggregates every accepted poll independently of its 100-row display and enables protected session export only after explicit Stop. An optional checksum uses the shared verifier; restarting clears the prior aggregate, while read failure, close and in-flight results never publish automatically. No path, log line, source digest, notebook data or model request enters the report.

## 0.55.2 · Desktop existing-line consent

The watch window can explicitly include complete lines already present when Start is selected. The choice is locked for the active run, bound into the session summary and restored for the next review; the default continues to follow only new data. Existing read bounds, rotation behavior, content-free display and local-only operation remain unchanged.

## 0.56.0 · Watch-session UTC bounds

CLI and desktop session exports include second-resolution UTC start and completion times captured once in memory and frozen at explicit completion. CLI export destinations and requested sidecars are preflighted before the source is opened, while atomic publication still protects against races. No source path, log content, device identity or background clock history is retained.

## 0.56.1 · Monotonic watch duration

CLI and desktop session exports include a non-negative millisecond duration measured from a monotonic process clock and frozen with the completion reason. Wall-clock changes cannot make the duration negative or alter repeated exports; no intermediate samples, boot-relative value or device identity is published.

## 0.57.0 · Offline watch-session comparison

The CLI compares two bounded, stable and strictly validated content-free watch-session exports of the same kind. It returns only configuration-change flags and signed deltas for duration, polls, lines, alerts, events and counters, without opening the notebook or original logs and without accepting unknown fields that could carry private content.

## 0.57.1 · Machine-readable watch-session regression check

The comparison check exits with status 2 when line, alert-poll or explicitly selected counter increases exceed non-negative allowances, 0 when every selected delta passes and 1 for missing limits, mismatched counters or invalid input. Baseline totals alone never trigger attention, and the command retains no scheduler, notebook or source-log access.

## 0.57.2 · Desktop watch-session comparison review

The local desktop explicitly selects baseline and current watch-session exports and opens the same strictly validated content-free comparison in a read-only window. It displays no selected paths, opens neither original logs nor the notebook for comparison, and never starts a model or background read.

## 0.57.3 · Verifiable watch-session comparison export

The CLI writes a protected mode-0600 no-overwrite comparison with optional SHA-256 sidecar verification. The report includes hashes of both exact session-export files and can require both reviewed hashes before atomic publication, while retaining no selected path, original log content, notebook record or model data.

## 0.57.4 · Desktop comparison export

The read-only desktop comparison window can explicitly publish the displayed report with an optional checksum. Export is bound to both displayed input hashes and fails if either selected session file changes, while cancellation and validation failure create no output and no path or original log data enters the report.

## 0.58.0 · Versioned watch-session formats

New session and comparison exports carry distinct fixed v1 format identifiers so strict offline readers can reject unsupported future or untrusted schemas without guessing. Existing session exports without a format field remain readable and comparable; no database, path, source-log content or model behavior changes.

## 0.58.1 · Verified watch-session inputs

All three comparison commands can explicitly require valid `.sha256` sidecars for both selected session exports. Verification uses the same stable bounded read, rejects missing, linked, malformed, changing or mismatched sidecars before returning deltas or publishing output, and never emits a path or session content.

## 0.58.2 · Desktop input verification choice

Before selecting session files, the desktop explicitly asks whether both checksum sidecars are required. The read-only comparison window states the chosen verification status, and a verified review repeats sidecar verification during bound export so changed session or checksum files cannot be silently published.

## 0.58.3 · Machine-readable input verification status

Every watch-session comparison reports whether both input sidecars were successfully required and verified. The boolean is false for ordinary comparisons and true only after both stable checksum checks pass; protected exports preserve it without adding paths, sidecar contents or device metadata.
