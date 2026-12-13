# ODIS Core

**1.0 release preparation** · [Release notes and verification steps](RELEASE-1.0.md). Only a published GitHub Release marks the stable build.

**OpenData Intelligence System** · [Русский](README.ru.md)

Inspect local logs, track heartbeats and review notes offline. You choose which requests go to a local model. Run `python3 odis.py --version` to check your copy.

Since 0.51.3, journald priorities outside 0–7 fall back to message classification. Deeply nested JSON falls back to plain text. Corrupt gzip input stops the report without printing file details.

## Try it

Use Python 3.11+ with the standard library. In a fresh notebook run

```sh
python3 odis.py add "Compare local and hosted inference"
python3 odis.py list
python3 odis.py analyze 1
python3 odis.py audit
python3 -m unittest -v
```

The example has five words. If the notebook already contains notes, use the ID printed by add. For optional inference, start Ollama with a locally installed model and replace MODEL with its name.

```sh
python3 odis.py ask 1 "What should I measure?" --model MODEL --allow-local
```

The CLI sends the question and selected note to the [Ollama generate endpoint](https://docs.ollama.com/api/generate) on 127.0.0.1:11434. It prints the reply without executing it. Verify the model and service are local before sending confidential data. A loopback address alone does not ensure offline processing.

## Architecture

The CLI dispatches to SQLite, a registry of trusted Python functions or a loopback HTTP client. Register a text-to-string function in REGISTRY (defined in `modules/__init__.py`) and run analyze with --module NAME. Modules run with the user's privileges. There is no sandbox.

Notes persist in ~/.odis/memory.sqlite3 in plaintext. Set ODIS_HOME to isolate notebooks. Audit rows contain a UTC timestamp, command and outcome. Arguments can appear in shell history. Use synthetic data in the prototype.

## Container

```sh
docker build -t odis .
docker run --rm -v odis-data:/data odis add "Example"
docker run --rm -v odis-data:/data odis list
```

Use the host CLI for Ollama. The container has its own loopback interface.

## Status

Research prototype. Distributed execution and autonomous tools are future work. Code licensed under [Apache-2.0](LICENSE).

## Local document search

```sh
python3 odis.py import examples/demo.md
python3 odis.py search "local" --limit 5
```

Import stores a snapshot of a UTF-8 Markdown or text file up to 2 MiB. Identical bytes reuse the first note and filename. Changed files create new notes. Search scans the stored lines newest note first and returns literal case-insensitive matches with a note ID, source name and one-based line number. Use that ID with analyze or ask. No model is needed for search.

## 0.4.0 · Review a multi-note request

In a fresh notebook, replace MODEL with your local Ollama model name.

```sh
python3 odis.py add "Pilot A processed 12 files offline."
python3 odis.py add "Pilot B processed 16 files offline."
python3 odis.py plan compare 1 2 --model MODEL
python3 odis.py plans
python3 odis.py preview 1
```

Read the JSON prompt and model. To submit this exact request, replace DIGEST with the full sha256 value from preview and use the plan ID.

```sh
python3 odis.py run 1 --allow-local --approve DIGEST
```

Use summary for 1–8 distinct notes or compare for 2–8. The complete prompt must fit in 32 KiB. Plans retain note IDs, task, model, timestamp and digest. Listing and preview work offline. A changed prompt invalidates the plan. The digest binds the model name and prompt, not the model weights. It can be reused with the same request. By default, responses are printed without saving or executing them. Check citations yourself. The original single-note ask command still uses its own --allow-local flag.

See [the roadmap](ROADMAP.md).

Version 0.3.1 rejects responses larger than 4,000,000 bytes. Transport tests run against a local stub without installing Ollama.

## 0.4.0 · Local run history

Append `--record` to an approved run to store the plan ID, model and UTC time. Add `--save-response` as well to retain the answer in plaintext. Both options default to off. The audit log remains independent.

```sh
python3 odis.py history
python3 odis.py export 1 3
python3 odis.py export 1 --include-response
```

History lists the last 50 runs. Export accepts 1–50 distinct run IDs and prints JSON. Only explicitly requested stored responses are included. They may quote your notes.

## 0.5.0 · Desktop review

Run `python3 desktop.py` on a computer with Tk and a graphical display. Import text, select notes, choose a task and enter a model name. Save plan & preview stores the plan locally. History shows recorded metadata. Use the CLI to approve inference. The desktop window does not call models. Docker remains CLI-only.

In 0.5.1 the Ollama HTTP client moved to modules/ollama.py. The current dispatcher still checks approval before calling a selected fixed-loopback adapter. No remote fallback is configured.

## 0.6.0 · Sequential review

Create a second plan with `python3 odis.py plan summary 1 --model MODEL`. For plans 1 and 2 run

```sh
python3 odis.py sequence 1 2 --allow-local
```

Choose 1–8 distinct plans. The CLI checks every plan offline, then prints one preview at a time to stderr. Read each prompt and paste its full SHA-256 at the prompt. Enter without a digest, EOF or Ctrl+C stops the sequence (exit 130). A mismatch, changed source or model error stops further requests. An already sent request cannot be recalled.

Each successful step prints one JSON line on stdout. Unicode is escaped in this mode. Answers never feed the next plan. History options apply to the entire sequence. Use `--record` for metadata and add `--save-response` for plaintext answers. Completed steps survive cancellation. Resume by listing only the remaining IDs.

To test a verified local installation with a synthetic prompt, run `ODIS_TEST_LOCAL_MODEL=MODEL python3 -m unittest -v test_transport.LiveOllama`. The default suite skips this check.

## 0.7.0 · Offline PNG review

Use `python3 odis.py image-preview sample.png` for a JSON description or **Preview PNG** in the desktop window for a thumbnail. Use non-interlaced 8-bit RGB/RGBA PNG without a palette, animation or color key, up to 2048 pixels per side and 4 MiB before and after rebuilding.

The size and SHA-256 describe the rebuilt PNG after metadata removal and recompression. Colors can differ without a color profile. A thumbnail can miss details and transparent pixels can still contain data. Inspect the original yourself. Preview makes no model request and stores no image, path or digest in the notebook.

## 0.8.0 · One image and a question

Check the original and the thumbnail first. Choose an installed vision model on a verified offline Ollama or OpenAI-compatible server. A loopback address does not guarantee local processing. ODIS rejects model names ending in `:cloud` or `-cloud`, but cannot check server configuration or aliases.

```sh
python3 odis.py vision sample.png "What colors appear?" --model MODEL
python3 odis.py vision sample.png "What colors appear?" --model MODEL --allow-local --approve DIGEST
python3 odis.py vision sample.png "What colors appear?" --model MODEL --adapter openai-local
python3 odis.py vision sample.png "What colors appear?" --model MODEL --adapter openai-local --allow-local --approve DIGEST
```

The preview commands work offline. Check the adapter, model, prompt and image fingerprint. Replace DIGEST with **request_sha256** from the matching preview. It covers the entire request, differs from the image hash and is reusable only for an equivalent request. The approved command rebuilds the snapshot and checks it before sending the question and one base64 PNG to either the local [Ollama generate API](https://docs.ollama.com/api/generate) or the fixed OpenAI-compatible Chat Completions endpoint. The reply is JSON. By default these commands bypass the notebook, including audit and history. Shell history, terminal output and model service logs may persist.

For an optional synthetic red-square smoke test, use `ODIS_TEST_LOCAL_VISION_MODEL=MODEL python3 -m unittest -v test_transport.LiveOllama.test_installed_vision_model`. It checks for a nonempty reply, not model accuracy.

## 0.8.1 · Remove saved answers

Run `python3 odis.py clear-responses 1 3` to see which of the selected **run IDs** have answers. No answer text is printed. After checking the IDs, run `python3 odis.py clear-responses 1 3 --confirm` to replace those answers with SQL NULL. This cannot be undone in ODIS. Metadata, plans and notes stay intact. Export with `--include-response` will show null for cleared answers.

Choose 1–50 distinct existing run IDs. An unknown or repeated ID cancels the whole change. This is logical deletion. It does not erase old exports, backups or residual data on disk.

## 0.8.2 · Verify local models before release

On a verified offline local installation, replace both placeholders with installed model names and run from the source tree. Both adapters default to `ollama` for compatibility.

```sh
ODIS_TEST_LOCAL_MODEL=TEXT_MODEL ODIS_TEST_LOCAL_VISION_MODEL=VISION_MODEL python3 verify_models.py
ODIS_TEST_LOCAL_MODEL=TEXT_MODEL ODIS_TEST_LOCAL_ADAPTER=openai-local \
ODIS_TEST_LOCAL_VISION_MODEL=VISION_MODEL ODIS_TEST_LOCAL_VISION_ADAPTER=openai-local \
  python3 verify_models.py
```

The command checks both adapter/model pairs and their declared capabilities before either request, then uses a synthetic text request and a generated red square. It prints no adapter values, model names, replies or exception details. Exit 0 requires two nonempty replies without skips, 1 means incomplete tests and 2 means missing, invalid or unsupported configuration. This checks transport, not accuracy or backend locality. The adapters reject blank replies, incomplete responses and names ending in `:cloud` or `-cloud` for text and images alike. Check aliases and server settings yourself.

## 0.9.0 · Browse older runs and save JSON

```sh
python3 odis.py history --limit 20
python3 odis.py history --before 81 --limit 20
python3 odis.py export 41 57 --output selected.json
```

Replace 81 with the last run ID on the previous page. Each page shows 1–50 metadata rows, newest first, excluding the cursor. New runs do not shift older pages. Without options, history still shows up to 50 rows.

Export accepts 1–50 distinct existing IDs. Without `--output` it prints JSON as before. Choose a new .json file in an existing local directory that supports hard links. ODIS writes one row at a time in a temporary directory and links the finished file into place without overwriting a destination. Only add `--include-response` if you intend to save plaintext answers. Keep exports outside public repositories and synced folders.

## 0.9.1 · Desktop history

Open **History** in `python3 desktop.py`. Each page shows up to 25 recorded runs with plan ID, model and UTC time. Use **Older** and **Newer** to move between pages. Select rows on one page and choose **Export selection…** to save metadata in a new JSON file. Changing pages clears the selection.

To include stored answers, select the rows first, enable **Include saved answers in plaintext** and confirm the run IDs. This choice resets after a selection change or export attempt. Cancel either dialog to stop. No model is called.

## 0.9.2 · Clearing answers in History

Select runs and choose **Clear answers…**. Check the IDs with saved answers before confirming. Cancel keeps the answers. Clearing keeps metadata and resets the export checkbox. Existing files and backups are unaffected. This is not secure disk erasure.

## 0.9.3 · Ollama completion checks

Text and vision require a nonempty UTF-8 answer and `done: true`. If present, `done_reason` must be `stop`. Truncated replies fail without entering history. New plans and sequence preflight check model names before work begins. Older plans remain available for preview.

## 0.10.0 · Offline vision request review

Choose **Preview PNG**, enter the vision model in **Model**, then select **Review PNG question…** and type a question. The window shows the request and thumbnail together. It uses the displayed snapshot even if the file changes. Use **Preview PNG** again to load edits or **Refresh** to discard the preview.

The desktop sends nothing and adds no vision data to the notebook. To send, check the displayed model and prompt, then use the 0.8.0 CLI example with the same inputs and the displayed `request_sha256`. A different rebuilt image, question or model requires a new review.

## 0.10.1 · Local verification diagnostics

`python3 verify_models.py` lists all missing, invalid or unsupported adapter/model settings before sending either request. With both pairs configured, it reports text and vision separately as passed, failed or skipped. Only 2/2 passes the release check. The summary omits adapter values, model names, prompts, replies and exception details.

## 0.11.0 · Optional vision history

Add `--record` to an approved `vision` command to save only the run type, model and UTC time in the local history. ODIS does not store the question, path, image, image hash or request digest. Add `--save-response` as well only when you intend to retain the plaintext answer. It requires `--record`. Failed and preview-only requests are never recorded. Vision rows use the existing `history`, `export` and `clear-responses` commands and show no plan ID.

## 0.11.1 · Filter run types

Use `python3 odis.py history --kind plan` or `--kind vision` to page through one run type. The exclusive `--before` cursor applies after the filter. The desktop History window has the same all, plan and vision choices. Export still requires explicit run IDs and can include either type.

## 0.12.0 · Verify an exported file

Add `--checksum` to a file export to create a restricted sidecar without changing the JSON format.

```sh
python3 odis.py export 41 57 --output selected.json --checksum
python3 odis.py verify-export selected.json
```

The second command reads `selected.json.sha256`, streams the JSON bytes and reports only whether they match. It does not open or create the notebook. Both destinations must be new. Keep the files together after copying. The checksum detects changes after export but does not prove who created either file. Response inclusion still requires `--include-response`.

## 0.12.1 · Verify exports in the desktop

In History, enable **Write .sha256 sidecar** before exporting selected runs. Use **Verify export…** in the main window to choose the JSON later. The window reports only success or an error and does not display the export. The answer consent checkbox remains separate and resets after selection changes and export attempts.

## 0.13.0 · Local text adapters

Ollama remains the default. For a local OpenAI-compatible text server listening on fixed loopback port 8080, select `openai-local` explicitly.

```sh
python3 odis.py plan summary 1 --model MODEL --adapter openai-local
python3 odis.py preview 1
python3 odis.py run 1 --allow-local --approve DIGEST
python3 odis.py ask 1 "What should I measure?" --model MODEL --adapter openai-local --allow-local
```

The adapter posts one user message to `http://127.0.0.1:8080/v1/chat/completions`, requires one complete nonempty text choice and never retries or redirects. New OpenAI-compatible plans bind the adapter, model and prompt into the approval digest. Plan and run metadata include the adapter. Existing plans and databases default to Ollama and retain their original digest. Vision still uses Ollama only.

Verify that the server and model are local before sending confidential data. A loopback address does not rule out server-side forwarding. ODIS rejects model names ending in `:cloud` or `-cloud`, but cannot inspect aliases or server configuration.

## 0.13.1 · Adapter review in the desktop

The desktop plan form has an **Adapter** selector and includes the choice in the saved preview. History displays each recorded run's adapter. PNG question review requires Ollama and reports an error if `openai-local` is selected. The desktop continues to review requests without sending them.

## 0.14.0 · Authenticated local status API

Generate a temporary bearer token in the current shell and start the service. The value is not written to the notebook.

```sh
ODIS_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export ODIS_API_TOKEN
python3 odis.py serve --port 8765
```

From the same computer, check health or authenticated metadata.

```sh
curl http://127.0.0.1:8765/health
curl -H "Authorization: Bearer $ODIS_API_TOKEN" http://127.0.0.1:8765/v1/status
```

The service binds only to `127.0.0.1`. `/health` returns status and version. `/v1/status` returns counts for notes, plans and runs plus the latest run time. It never returns note text, prompts, model names or responses. POST, PUT, PATCH and DELETE are rejected. Responses disable caching and the built-in access log is silent, so the authorization header is not logged by ODIS.

Use a 32–256 character printable ASCII token supplied through a protected environment. Do not put it in a URL, commit it or reuse it elsewhere. This prototype has no TLS, users, remote access or rate limiting. Keep it on loopback; network exposure requires a separately reviewed authentication and transport design.

## 0.14.1 · Read-only history API

Authenticated clients can request run metadata without stored answers or source content.

```sh
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/history?limit=25&kind=plan"
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/history?limit=25&before=81"
```

The response contains `runs` and `next_before`. Use the latter as the next exclusive cursor; an additional request can return an empty page. Limits are 1–50 and `kind` is `plan` or `vision`. Unknown, blank or repeated query parameters are rejected. Metadata includes run type, adapter, plan ID when present, model and UTC time. It never includes a saved response, note, prompt, image, path or digest.

## 0.15.0 · Local asset heartbeats

Register a monitoring target, record a received heartbeat and inspect current state without using a model.

```sh
python3 odis.py asset-add "accounting-server"
python3 odis.py heartbeat 1
python3 odis.py assets --stale-after 300
```

The JSON list reports `never` before the first heartbeat, `online` while the latest timestamp is within the selected threshold and `stale` afterwards. The threshold must be 1–86400 seconds. Asset names are unique, limited to 128 characters and may not contain control characters. The audit log records command outcomes without names.

This version provides the local state model for the first monitoring scenario. It does not install agents, accept heartbeats over the network, poll servers, send alerts or prove that a machine is healthy. Heartbeats are currently entered through the local CLI and should use synthetic targets during evaluation.

## 0.15.1 · Read-only asset API

The authenticated API exposes the same derived state for a future local dashboard.

```sh
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/assets?stale_after=300"
```

The response contains the validated threshold and asset rows with ID, name, last heartbeat time and state. `/v1/status` now includes the asset count. The API still rejects all writes, including heartbeat submission. A network agent endpoint requires a separate credential, replay-protection and enrollment design.

## 0.16.0 · Local collector enrollment

Create or rotate a credential for an existing asset. The destination must be a new JSON file.

```sh
python3 odis.py agent-enroll 1 --output ./accounting-agent.json
```

The file contains the asset ID and a random bearer token. On POSIX systems it is created with mode `0600`; keep it outside repositories, shared folders and backups that are not approved for secrets. ODIS stores only the token's SHA-256 hash and creation time. Re-enrollment immediately rotates the database hash, so the previous credential becomes obsolete. The command prints only the asset ID, never the token or destination, and does not replace files.

This credential is preparation for a same-host collector. Version 0.16.0 does not accept it through HTTP and the API remains read-only. SHA-256 storage protects the plaintext at rest but does not make a stolen credential safe. Remote agents still require a separately reviewed TLS or mutually authenticated transport and enrollment protocol.

## 0.16.1 · Authenticated loopback heartbeats

A collector running on the same computer can submit an empty heartbeat with its asset credential and a fresh idempotency key:

```sh
TOKEN=$(python3 -c 'import json; print(json.load(open("accounting-agent.json"))["token"])')
KEY=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $KEY" \
  http://127.0.0.1:8765/v1/assets/1/heartbeat
```

The endpoint accepts no body or query string. A new event returns HTTP 202; retrying the same 32–128 character printable ASCII key returns HTTP 200 and the original timestamp without creating another heartbeat. The database stores SHA-256 hashes of the token and key, not their plaintext. The global `ODIS_API_TOKEN` cannot replace an asset credential. Token rotation invalidates the old credential, and all other POST, PUT, PATCH and DELETE requests remain closed.

This is a loopback-only building block, not a remote agent protocol. It has no TLS, certificate identity, revocation list, clock proof, rate limiting or protection after a credential file is stolen. Keep the service on `127.0.0.1`; do not proxy or expose it to a network.

## 0.16.2 · One-shot local collector

Send one heartbeat without placing the credential token in a shell command:

```sh
python3 odis.py agent-heartbeat ./accounting-agent.json --port 8765
```

The client reads at most 4 KiB from a regular credential file, requires no group/other access on POSIX, generates the idempotency key in memory, connects only to `127.0.0.1` and validates a response of at most 4 KiB. It prints only the asset ID on success. It does not open the notebook directly, install a service, schedule itself, retry automatically or send logs. Run it from a trusted same-host supervisor only after starting `odis.py serve`.

## 0.17.0 · Desktop asset dashboard

Open the existing desktop interface and choose **Assets** to inspect the local registry. The read-only window shows asset ID, name, latest heartbeat UTC and the derived `never`, `online` or `stale` state. Choose a 1–86400 second threshold and refresh manually.

The dashboard uses the same local CLI query as `odis.py assets`. It does not display collector tokens or idempotency receipts, contact the API, start a model, poll in the background or modify asset state. Keep asset names appropriate for local operational display.

## 0.17.1 · Dashboard state triage

The asset window shows counts for `online`, `stale` and `never` and can filter its current snapshot to one state. Filtering is local and does not query or mutate the notebook. Changing the stale threshold takes effect only after **Refresh**; invalid input preserves the last valid table.

## 0.18.0 · Verifiable asset snapshots

Export the current derived state to a new protected JSON file, optionally with a SHA-256 sidecar:

```sh
python3 odis.py asset-export --output ./asset-state.json --stale-after 300 --checksum
python3 odis.py verify-export ./asset-state.json
```

The snapshot records the explicit threshold plus asset IDs, names, latest heartbeat UTC and state. It never contains collector tokens, token hashes or idempotency receipts. The JSON and sidecar are created with mode `0600` on POSIX, existing destinations are not replaced, and a sidecar collision rolls back the new JSON. SHA-256 detects later changes but does not authenticate the creator; asset names may still be operationally sensitive.

## 0.18.1 · Desktop asset snapshot export

In the **Assets** window, choose whether to write a `.sha256` sidecar and select **Export full snapshot…**. The current threshold must match the last successful refresh; after changing it, refresh and review the table before exporting. The export always contains the full registry, even when the window is filtered to one state, and uses the same protected, no-overwrite CLI path described above. The main-window **Verify export…** action verifies its sidecar offline.

## 0.19.0 · Asset heartbeat history

Inspect one asset's newest heartbeat events without exposing collector credentials or receipt hashes:

```sh
python3 odis.py asset-heartbeats 1 --limit 25
python3 odis.py asset-heartbeats 1 --before 100 --limit 25
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/assets/1/heartbeats?limit=25&before=100"
```

Both CLI and authenticated loopback API return only event ID, asset ID and received UTC time. `before` is an exclusive event-ID cursor, so paging remains stable when a newer heartbeat arrives. Limits are 1–50, unknown assets and malformed or duplicate query parameters are rejected, and the API remains read-only. Names, tokens, token hashes and idempotency receipts are not returned.

## 0.19.1 · Desktop heartbeat timeline

Select one row in **Assets** and choose **Heartbeat history…** to inspect its event metadata in pages of 25. **Older** and **Newer** issue explicit local CLI reads; the window does not poll in the background. It displays only event ID and received UTC time, and never exposes collector credentials, receipt hashes or model output.

## 0.20.0 · Verifiable heartbeat exports

Export the complete event timeline for one asset to a new protected file:

```sh
python3 odis.py asset-heartbeat-export 1 --output ./asset-1-heartbeats.json --checksum
python3 odis.py verify-export ./asset-1-heartbeats.json
```

The JSON contains the asset ID plus event IDs and received UTC times. It excludes the asset name, collector token, token hash and idempotency receipts. JSON and sidecar use mode `0600` on POSIX, existing destinations are never replaced, and a sidecar conflict rolls back the new JSON. Verification detects later changes but does not authenticate who created the export.

## 0.20.1 · Desktop heartbeat export

In the heartbeat history window, choose whether to create a `.sha256` sidecar and select **Export full timeline…**. The action always exports the selected asset's complete timeline, not only the visible page, through the protected CLI path. Use the main-window **Verify export…** action to check the adjacent sidecar offline.

## 0.21.0 · Heartbeat gap analysis

Find intervals longer than an explicit threshold between sequential events:

```sh
python3 odis.py asset-gaps 1 --longer-than 300 --limit 25
python3 odis.py asset-gaps 1 --longer-than 300 --before 100 --limit 25
```

Each row contains the asset ID, bounding event IDs and UTC times, and the computed gap in seconds. Results are newest-first; `before` is an exclusive cursor on the ending event ID, and limits are 1–50. The query is local, read-only and deterministic. It returns no asset name, collector credentials, receipt hashes or model output, and does not claim that a gap proves an intrusion or outage.

## 0.21.1 · Desktop heartbeat gap review

In the heartbeat history window, set **Gap over (seconds)** and choose **Review gaps…** to open the same metadata-only analysis in pages of 25. **Older** and **Newer** perform explicit local reads; the interface never polls in the background or calls a model. A listed interval is a signal for operator review, not proof of an intrusion or outage.

## 0.22.0 · Verifiable heartbeat gap reports

Export the complete thresholded report for one asset to a new protected file:

```sh
python3 odis.py asset-gap-export 1 --output ./asset-1-gaps.json --longer-than 300 --checksum
python3 odis.py verify-export ./asset-1-gaps.json
```

The JSON records the asset ID, explicit threshold and every matching metadata-only interval. It excludes the asset name, collector token, token hash, idempotency receipts and model output. JSON and sidecar use mode `0600` on POSIX, existing destinations are never replaced, and a sidecar conflict rolls back the new JSON. Verification detects later changes but does not authenticate who created the report.

## 0.22.1 · Desktop heartbeat gap export

In the gap-review window, choose whether to write a `.sha256` sidecar and select **Export full gap report…**. The export always uses the asset and threshold fixed when the window was opened and contains every matching interval, not only the visible page. It follows the same protected CLI path and can be checked with **Verify export…** in the main window.

## 0.23.0 · Read-only heartbeat gap API

Authenticated loopback clients can page through the same analysis without opening the desktop:

```sh
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/assets/1/heartbeat-gaps?longer_than=300&limit=25"
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/assets/1/heartbeat-gaps?longer_than=300&before=100&limit=25"
```

The response fixes the threshold, returns metadata-only intervals and supplies `next_before` from the last ending-event ID. Query names, values and duplicates are validated before the read; limits remain 1–50 and the cursor is exclusive. The endpoint is authenticated, read-only and fixed to the existing loopback server, with no asset names, credentials, receipt hashes or model output.

## 0.24.0 · Heartbeat coverage summary

Review one asset's heartbeat coverage without paging through every event:

```sh
python3 odis.py asset-heartbeat-summary 1 --longer-than 300
```

The local, read-only JSON reports the event count, first and latest event times by event ID, the number of intervals strictly exceeding the explicit threshold, and the longest positive interval. It returns no asset name, credentials, receipt hashes or model output, changes no database rows, and treats the figures as operator context rather than evidence of an incident.

## 0.24.1 · Desktop heartbeat coverage summary

In the heartbeat history window, set **Gap over (seconds)** and choose **Refresh summary**. The interface explicitly loads the same event count, event bounds, thresholded gap count and longest positive interval; changing the threshold requires another click. It does not poll in the background, display the asset name or call a model, and the figures remain operator context rather than an incident verdict.

## 0.25.0 · Verifiable heartbeat summary export

Export one asset's thresholded coverage summary to a new protected file:

```sh
python3 odis.py asset-heartbeat-summary-export 1 \
  --output ./asset-1-summary.json --longer-than 300 --checksum
python3 odis.py verify-export ./asset-1-summary.json
```

The JSON contains the same asset ID, explicit threshold, event count and bounds, gap count and longest positive interval. It excludes the asset name, credentials, receipt hashes and model output. JSON and sidecar use mode `0600` on POSIX, existing destinations are not replaced, and a sidecar collision rolls back the new JSON. Verification detects later changes but does not authenticate who created the summary.

## 0.25.1 · Desktop heartbeat summary export

In the heartbeat history window, choose **Refresh summary** for the current **Gap over (seconds)** value, optionally enable **Write .sha256 sidecar**, then choose **Export summary…**. Export is refused until a summary has been loaded and whenever the threshold has changed since that refresh. The protected CLI path writes the complete current summary, independently of the visible timeline page; it remains a review aid rather than an incident verdict and can be checked offline with **Verify export…**.

## 0.26.0 · Read-only heartbeat summary API

Authenticated local clients can request the same coverage summary without opening the desktop:

```sh
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/assets/1/heartbeat-summary?longer_than=300"
```

The optional threshold defaults to 300 seconds and must be a single integer from 1 through 86400. The endpoint returns the same asset ID, threshold, event count and bounds, gap count and longest positive interval. It is read-only, metadata-only and loopback-only; unknown assets, duplicate or unknown parameters and malformed values are rejected without returning names, credentials, receipt hashes or model output.

## 0.27.0 · Fleet heartbeat-state summary

Count fleet states without exposing the asset registry:

```sh
python3 odis.py asset-summary --stale-after 300
```

The local JSON contains the explicit threshold, total asset count and online, stale and never-seen counts. It applies the same state rules as `assets`, but returns no asset names, heartbeat timestamps, credentials, receipt hashes or model output. The command is read-only, performs no background polling and treats the counts as operator context rather than proof of an incident.

## 0.27.1 · Verifiable fleet summary export

Write the aggregate fleet state to a protected file:

```sh
python3 odis.py asset-summary-export --output ./fleet-summary.json \
  --stale-after 300 --checksum
python3 odis.py verify-export ./fleet-summary.json
```

The JSON contains only the explicit threshold and aggregate asset, online, stale and never-seen counts. It excludes names, heartbeat timestamps, credentials and receipt hashes. JSON and sidecar use mode `0600` on POSIX, existing destinations are never replaced, and a sidecar conflict rolls back the new JSON. Verification detects later changes but does not authenticate the exporter.

## 0.27.2 · Desktop fleet summary export

In the **Assets** window, refresh the table at the intended stale threshold, optionally enable **Write .sha256 sidecar**, then choose **Export summary…**. The action is refused after the threshold changes until another explicit refresh. It exports aggregate counts through the protected CLI path, never includes names or timestamps, and is independent of the current state filter. Use **Verify export…** in the main window to check its sidecar offline.

## 0.28.0 · Read-only fleet summary API

An authenticated loopback client can read the same aggregate fleet state without receiving asset names or heartbeat timestamps:

```sh
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/assets/summary?stale_after=300"
```

The response contains only the explicit threshold and the asset, online, stale and never-seen counts. The endpoint strictly rejects unknown, repeated, blank or out-of-range query values and all writes. It uses the existing fixed loopback listener and does not change the database or call a model.

## 0.29.0 · Machine-readable fleet check

Use the aggregate state in an explicit local supervisor or CI check without parsing asset names:

```sh
python3 odis.py asset-check --stale-after 300
```

The command prints the same name-free JSON summary and exits `0` when every registered asset is online, `2` when at least one asset is stale or has never reported, and `1` for invalid input or a runtime error. An empty registry is successful. ODIS records only `ok` or `attention` in its audit trail; the check does not create a schedule, poll in the background, access the network, change asset or heartbeat rows, or call a model.

## 0.30.0 · Minimal fleet attention queue

After an `asset-check` attention result, identify the affected local IDs without reading the named registry:

```sh
python3 odis.py asset-attention --stale-after 300
```

The JSON contains the explicit threshold and an ID-sorted `attention` array with only `id` and `state` (`stale` or `never`). Online assets, names, heartbeat timestamps, credentials and receipt hashes are excluded. The command is read-only, performs no network request or background polling, and provides triage context rather than proof of an outage or intrusion.

## 0.30.1 · Verifiable fleet attention export

Write the complete minimal attention queue to a protected file:

```sh
python3 odis.py asset-attention-export --output ./asset-attention.json \
  --stale-after 300 --checksum
python3 odis.py verify-export ./asset-attention.json
```

The export retains only the explicit threshold, IDs and `stale` or `never` states. JSON and sidecar use mode `0600` on POSIX, existing destinations are never replaced, and a sidecar conflict removes the newly linked JSON. Offline verification detects later changes but does not authenticate the exporter.

## 0.30.2 · Desktop fleet attention export

In the **Assets** window, refresh at the intended stale threshold, optionally enable **Write .sha256 sidecar**, then choose **Export attention…**. The action is refused after the threshold changes until another explicit refresh. It always exports the complete minimal attention queue through the protected CLI path, regardless of the visible state filter, and can be checked offline with **Verify export…**.

## 0.31.0 · Read-only fleet attention API

An authenticated loopback client can retrieve the minimal queue without opening the named asset registry:

```sh
curl -H "Authorization: Bearer $ODIS_API_TOKEN" \
  "http://127.0.0.1:8765/v1/assets/attention?stale_after=300"
```

The endpoint returns only the explicit threshold plus ID-sorted `id` and `state` fields for stale and never-seen assets. It strictly rejects unknown, repeated, blank or out-of-range parameters and every write method. It uses the existing fixed loopback listener, changes no database rows and calls no model.

## 0.32.0 · Bounded offline log summary

Inspect high-level properties of an untrusted local log without sending or storing its lines:

```sh
python3 odis.py log-summary ./synthetic-server.log
python3 odis.py log-summary ./synthetic-server.log --max-bytes 1048576
```

The JSON contains byte, total-line and non-empty-line counts; normalized `critical`, `error`, `warning`, `info`, `debug` and `unknown` counts; and SHA-256. The first standalone ASCII severity word on each non-empty line is used (`FATAL` maps to critical and `TRACE` to debug). Input is limited to 1 GiB with a separate 1 MiB maximum logical line, must be a regular file and, where supported, cannot be a symlink. Fixed 64 KiB chunks keep memory bounded. The command prints neither paths nor log content, creates no notebook, uses no network or model, and is a coarse inventory—not an intrusion verdict. Start with synthetic or approved logs that do not contain unnecessary personal data.

## 0.32.1 · Verifiable log summary export

Write the content-free summary to a new protected file and optionally create a sidecar:

```sh
python3 odis.py log-summary-export ./synthetic-server.log \
  --output ./log-summary.json --checksum
python3 odis.py verify-export ./log-summary.json
```

The JSON contains only the same counts and source SHA-256. On POSIX, it and the sidecar use mode `0600`; existing destinations are never replaced, and a sidecar conflict removes the newly linked JSON. Neither the source nor destination path is printed or stored, no notebook is created, and offline verification detects later changes but does not authenticate who created the report.

## 0.32.2 · Desktop log summary review

Choose **Log summary…** in the main window and explicitly select a local log. ODIS opens a separate window containing only counts and SHA-256, never the path or log lines. **Export reviewed summary…** uses the protected no-overwrite flow and binds it to the displayed source digest; if the log changes after review, export is refused. A `.sha256` sidecar remains optional, and no background read or model request occurs.

## 0.33.0 · Machine-readable log check

Use the bounded offline classifier in an explicit local supervisor or CI check:

```sh
python3 odis.py log-check ./synthetic-server.log
```

The command prints the same content-free JSON and exits `2` if any non-empty line is classified `critical` or `error`, `0` otherwise, and `1` for invalid input or a runtime error. Warning-only logs return `0`. It creates no notebook or schedule, performs no network request, and never prints the path or lines. This is a coarse lexical attention signal; operators must inspect the original authorized source before drawing a security conclusion.

## 0.34.0 · Content-free log comparison

Compare an approved baseline and current log without emitting either file's lines:

```sh
python3 odis.py log-compare ./baseline.log ./current.log
```

The JSON contains the two SHA-256 values, a `changed` flag, and signed deltas for bytes, total and non-empty lines, and every normalized severity. Each input independently uses the same regular-file, no-follow, 1 GiB file and 1 MiB line protections. Paths and content are not printed or stored, no notebook is created, and negative values are expected when the current log contains fewer matching lines. Deltas are review context, not proof of an attack or outage.

## 0.36.0 · Large streaming log inspection

All log summary, check, comparison and export commands use the same fixed-memory reader: 64 KiB chunks, at most 1 GiB per file and at most 1 MiB per logical line. Severity tokens split across chunks are classified identically to small files, the SHA-256 covers the exact input bytes, and a file that grows beyond the chosen `--max-bytes` limit is rejected. Existing JSON fields and command semantics are unchanged.

## 0.37.0 · Structured JSON Lines severity

For a valid JSON object line, ODIS first checks string fields `level`, `severity`, `log.level`, then nested `log.level`. Recognized syslog-style names such as `emergency`, `alert`, `crit`, `err`, `warning`, `notice`, `informational` and `trace` normalize into the existing five output levels. An explicit recognized field wins over severity words inside the message. Numeric or unsupported values, malformed JSON and ordinary text fall back to the existing first-standalone-word classifier. No parsed field or message is returned or stored.

## 0.37.1 · Stable log snapshot verification

Every offline log operation fingerprints the already opened file before and after its streaming pass. A change in file identity, size or modification time aborts with `Log file changed during read`; no digest, counts, path or partial report is returned. ODIS does not lock, copy or retry an active log automatically. Use a rotated, snapshotted or otherwise stable approved file when the producer is still writing.

## 0.38.0 · RFC syslog PRI severity

A non-JSON line beginning with a valid syslog PRI such as `<11>` is classified by `PRI % 8`: emergency through critical map to `critical`, error to `error`, warning to `warning`, notice/informational to `info`, and debug to `debug`. PRI must be an integer from 0 through 191. A valid PRI takes priority over severity words in the message; an invalid prefix falls back to the existing lexical classifier. Host, application, structured data and message text are never returned or stored.

## 0.39.0 · Content-free HTTP access summary

Count response classes in a local common/combined or JSON Lines access log:

```sh
python3 odis.py access-log-summary ./synthetic-access.log
```

The JSON contains byte, line and non-empty-line counts, exact source SHA-256, and `1xx`–`5xx` plus `unknown` counts. Common/combined lines use the three-digit status immediately after the quoted request. JSON objects accept integer or three-digit string fields `status`, `status_code`, `http.status_code`, or nested `http.response.status_code`; booleans are rejected. The shared stable 1 GiB reader applies all no-follow, line and mutation protections. Client addresses, identities, methods, URLs, user agents and messages are never returned or stored. Status classes are operational context, not proof of malicious traffic.

## 0.39.1 · Verifiable HTTP access summary export

Write status-class counts to a new protected file:

```sh
python3 odis.py access-log-summary-export ./synthetic-access.log \
  --output ./access-summary.json --checksum
python3 odis.py verify-export ./access-summary.json
```

The export contains only the content-free summary. It uses mode `0600` on POSIX, atomic no-overwrite publication and optional sidecar rollback. `--expect-sha256` can bind publication to a previously reviewed source digest and refuses a changed log. Source and destination paths, addresses, identities and request data are never printed or stored.

## 0.39.2 · Desktop HTTP access summary review

After choosing **Log summary…**, select **HTTP status summary…** to inspect the same source in a separate content-free window. Only file metadata, SHA-256 and status-class counts are displayed. **Export reviewed access summary…** uses the protected no-overwrite path and binds the report to the displayed source digest; changing the file blocks export. No address, identity, request, URL or user-agent text is shown.

## 0.40.0 · Machine-readable HTTP access check

Apply explicit response-class limits in a local supervisor or CI check:

```sh
python3 odis.py access-log-check ./synthetic-access.log
python3 odis.py access-log-check ./synthetic-access.log --max-5xx 2 --max-4xx 100
```

The default allows no `5xx` and does not limit `4xx`. The command prints the same content-free summary and exits `2` when a configured count is exceeded, `0` when limits pass, and `1` for invalid input or a runtime error. Limits must be non-negative. No scheduler or notebook is created, and a threshold breach remains an operational review signal rather than proof of malicious activity.

## 0.41.0 · Verifiable HTTP access comparison

Compare an approved baseline and current access log, then optionally export the report:

```sh
python3 odis.py access-log-compare ./baseline-access.log ./current-access.log
python3 odis.py access-log-compare-export ./baseline-access.log ./current-access.log \
  --output ./access-comparison.json --checksum
python3 odis.py verify-export ./access-comparison.json
```

The report contains only both source hashes, `changed`, signed byte and line deltas, and signed deltas for `1xx`–`5xx` plus unknown lines. The export uses mode `0600` on POSIX, atomic no-overwrite publication and optional sidecar rollback. `--expect-baseline-sha256` and `--expect-current-sha256` bind it to both reviewed sources. Client addresses, identities, methods, URLs, user agents, paths and request content are never returned or stored; deltas remain review signals rather than incident conclusions.

## 0.41.1 · Machine-readable HTTP access regression check

Apply explicit allowances to the increase from an approved baseline:

```sh
python3 odis.py access-log-compare-check ./baseline-access.log ./current-access.log
python3 odis.py access-log-compare-check ./baseline-access.log ./current-access.log \
  --max-5xx-increase 2 --max-4xx-increase 100
```

The default permits no increase in `5xx` and does not limit the `4xx` increase. The command prints the content-free comparison and exits `2` when a configured increase is exceeded, `0` when it passes, and `1` for invalid input or a runtime error. Limits must be non-negative. Existing baseline errors do not trigger attention by themselves; the result remains an operational review signal, not proof of an incident.

## 0.41.2 · Desktop HTTP access comparison review

In **HTTP status summary…**, choose **Compare to access baseline…** and explicitly select the approved baseline. A separate window displays only source hashes, metadata deltas and signed response-class deltas. **Export reviewed access comparison…** uses the protected no-overwrite flow, can add a checksum sidecar and binds the report to both displayed digests; changing either source blocks export. No address, identity, request, URL, path, background read or model call is introduced.

## 0.42.0 · Bounded gzip log inspection

Use every existing offline log command directly with a rotated gzip file; no new flag is required:

```sh
python3 odis.py log-summary ./server.log.1.gz
python3 odis.py access-log-check ./access.log.1.gz --max-5xx 2
```

ODIS recognizes gzip from its header rather than its filename. Both compressed source bytes and decoded bytes must fit the existing `--max-bytes` limit, decoded lines retain the 1 MiB limit, and processing remains chunked. `bytes` and SHA-256 describe the exact compressed source; gzip reports also add `compressed: true` and `decoded_bytes`. Malformed or incomplete streams are rejected without paths or partial results. All comparison, threshold, protected export and desktop review paths inherit the same behavior without background work or model calls.

## 0.42.1 · Desktop gzip log review

**Log summary…**, **Compare to baseline…** and **Compare to access baseline…** now list `.gz` and `.gzip` files directly. The existing review windows display only the safe compression metadata, counts, deltas and exact compressed-source digest. Digest-bound export is rejected if the compressed file changes after review; no decompressed content, source path, background read or model call is added.

## 0.43.0 · Journald JSON priority severity

ODIS now classifies JSON Lines produced by `journalctl -o json` from the structured `PRIORITY` field:

```sh
journalctl -o json --since today > ./journal-snapshot.jsonl
python3 odis.py log-summary ./journal-snapshot.jsonl
```

Integer or one-character string priorities 0–7 use the standard syslog mapping: 0–2 critical, 3 error, 4 warning, 5–6 info and 7 debug. A recognized existing `level`, `severity`, `log.level` or nested `log.level` remains first for compatibility. Invalid values and booleans use the previous lexical fallback. ODIS returns only aggregate counts and source metadata, never journal fields, unit names, identities or messages; use an approved stable snapshot rather than a live stream.

## 0.44.0 · Content-free authentication log summary

Count coarse outcomes in an approved stable sshd/PAM text log or journald JSON snapshot:

```sh
python3 odis.py auth-log-summary ./auth.log
python3 odis.py auth-log-summary ./journal-auth.jsonl.gz
```

The JSON contains only source metadata and mutually exclusive `accepted`, `failed`, `invalid_user` and `unknown` counts. Common OpenSSH accepted/failed methods, invalid-user messages, PAM `authentication failure` and sudo incorrect-password-attempt text are recognized; journald JSON reads only its string `MESSAGE` for classification. Stable snapshot, gzip, source-size, decoded-size and line protections are inherited. Usernames, addresses, units, methods and messages are never returned or stored. These lexical counts can miss or misclassify vendor-specific records and are review context, not proof of an attack or successful access.

## 0.44.1 · Verifiable authentication summary export

Write the aggregate authentication counts to a new protected report:

```sh
python3 odis.py auth-log-summary-export ./auth.log \
  --output ./auth-summary.json --checksum
python3 odis.py verify-export ./auth-summary.json
```

The export uses mode `0600` on POSIX, atomic no-overwrite publication and sidecar rollback. `--expect-sha256` binds it to a previously reviewed source digest and rejects a changed plain or gzip log. The file contains no username, address, unit, authentication method, message or source path; offline checksum verification detects later report changes but does not authenticate its author.

## 0.44.2 · Desktop authentication summary review

After choosing **Log summary…**, select **Authentication summary…** to inspect the same plain or gzip source in a separate content-free window. Only source metadata and the four aggregate outcome counts are displayed. **Export reviewed authentication summary…** uses the protected no-overwrite path, can add a checksum sidecar and binds the report to the displayed source digest; changing the file blocks export. No username, address, unit, method, message or path is displayed, and no background read or model call occurs.

## 0.45.0 · Machine-readable authentication check

Apply explicit outcome limits in a local supervisor or CI check:

```sh
python3 odis.py auth-log-check ./auth.log
python3 odis.py auth-log-check ./auth.log \
  --max-failed 10 --max-invalid-user 5 --max-accepted 20
```

The default allows no `failed` or `invalid_user` matches and does not limit `accepted`. The command prints the same content-free summary and exits `2` when a configured count is exceeded, `0` when all configured limits pass, and `1` for invalid input or a runtime error. Limits must be non-negative. Unknown lines never trigger attention. A threshold breach is a lexical operational signal requiring review of the authorized source, not proof of an attack, account compromise or successful access.

## 0.46.0 · Verifiable authentication log comparison

Compare an approved baseline and current auth log, then optionally export the report:

```sh
python3 odis.py auth-log-compare ./baseline-auth.log ./current-auth.log
python3 odis.py auth-log-compare-export ./baseline-auth.log ./current-auth.log \
  --output ./auth-comparison.json --checksum
python3 odis.py verify-export ./auth-comparison.json
```

The report contains only both source hashes, `changed`, signed byte and line deltas, and signed deltas for the four authentication outcomes. The export uses mode `0600` on POSIX, atomic no-overwrite publication and optional sidecar rollback. `--expect-baseline-sha256` and `--expect-current-sha256` bind it to both reviewed sources. Identities, addresses, units, methods, messages and paths are never returned or stored; deltas remain lexical review signals rather than incident conclusions.

## 0.46.1 · Machine-readable authentication regression check

Apply explicit allowances to the increase from an approved auth baseline:

```sh
python3 odis.py auth-log-compare-check ./baseline-auth.log ./current-auth.log
python3 odis.py auth-log-compare-check ./baseline-auth.log ./current-auth.log \
  --max-failed-increase 10 --max-invalid-user-increase 5 \
  --max-accepted-increase 20
```

The default permits no increase in `failed` or `invalid_user` and does not limit the `accepted` increase. The command prints the content-free comparison and exits `2` when a configured increase is exceeded, `0` when all configured allowances pass, and `1` for invalid input or a runtime error. Allowances must be non-negative. Existing baseline matches alone do not trigger attention; this remains a lexical review signal rather than an incident verdict.

## 0.46.2 · Desktop authentication comparison review

In **Authentication summary…**, choose **Compare to authentication baseline…** and explicitly select the approved plain or gzip baseline. A separate window displays only source hashes, metadata deltas and signed outcome deltas. **Export reviewed authentication comparison…** uses the protected no-overwrite flow, can add a checksum sidecar and binds the report to both displayed digests; changing either source blocks export. No identity, address, unit, method, message, path, background read or model call is introduced.

## 0.47.0 · Content-free UFW firewall summary

Count standard UFW actions in an approved stable text log or journald JSON snapshot:

```sh
python3 odis.py firewall-log-summary ./ufw.log
python3 odis.py firewall-log-summary ./journal-kernel.jsonl.gz
```

The JSON contains only source metadata and mutually exclusive `allow`, `block`, `reject`, `audit` and `unknown` counts. ODIS recognizes bracketed UFW markers in ordinary lines or a journald string `MESSAGE`; matching is case-insensitive. Stable snapshot, gzip, source-size, decoded-size and line protections are inherited. Interfaces, source and destination addresses, ports, protocols, packet fields and messages are never returned or stored. Arbitrary iptables/nftables prefixes remain `unknown`; counts are review context, not proof of malicious traffic or firewall effectiveness.

## 0.47.1 · Verifiable firewall summary export

Write the aggregate UFW actions to a new protected report:

```sh
python3 odis.py firewall-log-summary-export ./ufw.log \
  --output ./firewall-summary.json --checksum
python3 odis.py verify-export ./firewall-summary.json
```

The export uses mode `0600` on POSIX, atomic no-overwrite publication and sidecar rollback. `--expect-sha256` binds it to a previously reviewed plain or gzip source digest and rejects a changed log. The file contains no interface, address, port, protocol, packet field, message or source path; offline checksum verification detects later report changes but does not authenticate its author.

## 0.47.2 · Desktop firewall summary review

After choosing **Log summary…**, select **UFW summary…** to inspect the same plain or gzip source in a separate content-free window. Only source metadata and the five aggregate UFW action counts are displayed. **Export reviewed firewall summary…** uses the protected no-overwrite path, can add a checksum sidecar and binds the report to the displayed source digest; changing the file blocks export. No interface, address, port, protocol, packet field, message or path is displayed, and no background read or model call occurs.

## 0.48.0 · Machine-readable UFW action check

Apply one or more explicit UFW action limits in a local supervisor or CI check:

```sh
python3 odis.py firewall-log-check ./ufw.log --max-block 100
python3 odis.py firewall-log-check ./ufw.log \
  --max-block 100 --max-reject 10 --max-unknown 0
```

At least one of `--max-allow`, `--max-block`, `--max-reject`, `--max-audit` or `--max-unknown` is required; ODIS deliberately supplies no universal firewall threshold. The command prints the same content-free summary and exits `2` when a configured count is exceeded, `0` when all configured limits pass, and `1` for missing or negative limits, invalid input or a runtime error. A threshold breach remains an operational signal requiring review, not proof of malicious traffic or firewall failure.

## 0.49.0 · Verifiable UFW log comparison

Compare an approved baseline and current UFW log, then optionally export the report:

```sh
python3 odis.py firewall-log-compare ./baseline-ufw.log ./current-ufw.log
python3 odis.py firewall-log-compare-export ./baseline-ufw.log ./current-ufw.log \
  --output ./firewall-comparison.json --checksum
python3 odis.py verify-export ./firewall-comparison.json
```

The report contains only both source hashes, `changed`, signed byte and line deltas, and signed deltas for the five UFW actions. The export uses mode `0600` on POSIX, atomic no-overwrite publication and optional sidecar rollback. `--expect-baseline-sha256` and `--expect-current-sha256` bind it to both reviewed sources. Interfaces, addresses, ports, protocols, packet fields, messages and paths are never returned or stored; deltas remain operational review signals rather than incident conclusions.

## 0.49.1 · Machine-readable UFW regression check

Apply one or more explicit allowances to the increase from an approved UFW baseline:

```sh
python3 odis.py firewall-log-compare-check ./baseline-ufw.log ./current-ufw.log \
  --max-block-increase 50 --max-reject-increase 10
```

At least one `--max-allow-increase`, `--max-block-increase`, `--max-reject-increase`, `--max-audit-increase` or `--max-unknown-increase` is required. The command prints the content-free comparison and exits `2` when a configured increase is exceeded, `0` when all selected allowances pass, and `1` for missing or negative allowances, invalid input or a runtime error. Existing baseline actions alone do not trigger attention; the result remains an operational signal rather than an incident verdict.

## 0.49.2 · Desktop UFW comparison review

In **UFW summary…**, choose **Compare to UFW baseline…** and explicitly select the approved plain or gzip baseline. A separate window displays only source hashes, metadata deltas and signed action deltas. **Export reviewed firewall comparison…** uses the protected no-overwrite flow, can add a checksum sidecar and binds the report to both displayed digests; changing either source blocks export. No interface, address, port, protocol, packet field, message, path, background read or model call is introduced.

## 0.50.0 · Offline adapter capability registry

Inspect the fixed adapter inventory without opening the notebook or contacting either model service:

```sh
python3 odis.py adapter-list
```

The JSON lists each adapter's text and vision capability and its fixed loopback transport, host, port and path. It contains no installed model names and performs no discovery request. Ollama remains text-and-vision on `127.0.0.1:11434`; version 0.51.0 also enables vision for `openai-local` on `127.0.0.1:8080`. Dispatch checks and the desktop use the same registry, so **Review PNG question…** is enabled only for an adapter that declares vision support. Existing plans, databases and endpoints are unchanged.

## 0.50.1 · Consent-gated local adapter smoke check

After verifying the selected service and model are offline and trusted, send one fixed synthetic text prompt:

```sh
python3 odis.py adapter-check --adapter ollama --model MODEL --allow-local
python3 odis.py adapter-check --adapter openai-local --model MODEL --allow-local
```

Without `--allow-local`, no request is sent. The command validates the adapter and model first, then makes exactly one request through the existing fixed loopback transport. It opens no notebook, records no run and prints neither the model name nor the reply. Success returns only the public adapter name and `text: passed`; failures use one fixed message without exception details. This checks transport and a nonempty completed reply, not model accuracy, privacy, locality of the server's own backend or vision support. There is no retry, discovery or remote fallback.

## 0.50.2 · Capability-gated synthetic vision check

Select vision for an explicitly trusted installed model:

```sh
python3 odis.py adapter-check --adapter ollama --model VISION_MODEL \
  --modality vision --allow-local
```

The shared registry rejects an adapter without vision support before connecting. A vision-capable adapter receives exactly one deterministic metadata-free 64×64 red PNG and the fixed question `Name the dominant color.` The notebook is not opened, and the image, model name and reply are neither printed nor stored. Success returns only the adapter name and `vision: passed`; failure uses the same fixed detail-free message. The result verifies transport and a nonempty completed reply, not visual accuracy or backend locality.

## 0.51.0 · OpenAI-compatible local vision

`openai-local` can send the reviewed metadata-free PNG to the fixed `127.0.0.1:8080/v1/chat/completions` endpoint as an `image_url` data URI. Select it explicitly with `--adapter openai-local`; there is no discovery, retry or remote fallback. The local server may still forward data elsewhere, so verify its configuration and model before consent.

The adapter is included in every new non-Ollama `request_sha256`, so an Ollama approval cannot authorize the OpenAI-compatible transport. Existing default Ollama previews keep their earlier digest format. With `--record`, only the selected adapter, model and run time are added to history unless plaintext response storage is separately requested. The desktop remains review-only and now binds its selected adapter into the displayed request.

## 0.51.1 · Adapter-aware live verification

The strict 2/2 release check accepts separate explicit adapters for its text and vision models through `ODIS_TEST_LOCAL_ADAPTER` and `ODIS_TEST_LOCAL_VISION_ADAPTER`. Each defaults to `ollama`, so existing commands are unchanged. Both adapter/model pairs and capabilities are preflighted before either request; a fixed detail-free report covers the OpenAI-compatible transport without exposing configuration or adding discovery, storage or fallback.

## 0.51.2 · Strict OpenAI-compatible completion checks

The `openai-local` adapter accepts only one nonempty text choice with an explicit `finish_reason` of `stop`. A missing reason, any other reason or a top-level `error` fails without returning partial text or entering history. Ephemeral loopback integration tests exercise both the unchanged text body and the multimodal data-URI body through a real HTTP server; live model verification remains explicitly opt-in.

## 0.34.1 · Verifiable log comparison export

Write the comparison to a new protected file:

```sh
python3 odis.py log-compare-export ./baseline.log ./current.log \
  --output ./log-comparison.json --checksum
python3 odis.py verify-export ./log-comparison.json
```

The JSON contains only the two source hashes, `changed` and signed deltas. It shares the mode-`0600`, atomic no-overwrite and sidecar-rollback protections of log summary exports. Source and destination paths and log lines are never stored or printed; offline verification detects later report changes but does not authenticate the reporter.

## 0.34.2 · Desktop log comparison review

After opening **Log summary…** for the current file, choose **Compare to baseline…** and explicitly select the approved baseline. A separate window shows only hashes and signed deltas. **Export reviewed comparison…** binds the protected report to both displayed source hashes; changing either file after review blocks export. The optional sidecar, no-overwrite behavior and content-free guarantees remain unchanged.

## 0.35.0 · Machine-readable log regression check

Signal only a severe-count increase relative to an approved baseline:

```sh
python3 odis.py log-compare-check ./baseline.log ./current.log
```

The command prints the same content-free comparison and exits `2` when the `critical` or `error` delta is positive, `0` when neither increased, and `1` for invalid input or a runtime error. Existing baseline errors alone do not trigger attention, and decreases remain successful. No scheduler, notebook, network request or model call is created; the result is a lexical regression signal that requires operator review.

## 0.52.0 · Watch one local log

```sh
python3 odis.py log-watch ./server.log
python3 odis.py log-watch ./access.log --kind access --from-start --interval 5 --polls 12
```

Follow one uncompressed regular file in the foreground. Choose `severity` (default), `access`, `auth` or `firewall`. Each JSON line reports counts for that poll only. The first poll is immediate, then polls are 2 seconds apart by default (1–3600). Stop with Ctrl+C or set a positive poll count including the first poll. No scheduler, notebook, model or network is involved.

By default, existing data including a partial last line is skipped. Use `--from-start` to include it. Only newline-terminated lines count. Each poll reads up to 4 MiB of log data, with a 1 MiB line limit. `backlog_bytes` shows unread bytes at the sampled size. A new file identity (`replaced`), shrink or changed 64-byte tail at the cursor (`reset`) restarts at byte zero and drops pending fragments. Fast rotations or same-tail rewrites can escape detection. A missing file at startup or a read error stops the command. During rotation, see the grace period below. The cursor lives only in memory.

## 0.53.0 · Flag counts above a limit

```sh
python3 odis.py log-watch ./server.log --max critical=0 --max error=3
python3 odis.py log-watch ./access.log --kind access --max 5xx=2 --stop-on-alert
```

Choose counter names from the selected summary (for example `failed` for auth or `block` for firewall). Supply each once with up to ten decimal digits. Each poll adds an `exceeded` array listing counters strictly above their limits. Equality passes. Counts reset every poll and apply to the batch read, so a backlog can split events across polls. These signals need operator review. No notification leaves the terminal.

With `--stop-on-alert` the first alert exits 2. Otherwise a finite run exits 2 if any poll exceeded a limit, or 0 if all passed. Errors exit 1 and Ctrl+C exits 130. With no limits the original JSON is unchanged.

## 0.54.0 · Watch a log in the desktop app

Run `python3 desktop.py` and open **Watch log…**. Select a kind and optionally enter limits separated by spaces such as `critical=0 error=3`. Click **Choose file & start…** and select an uncompressed local file. Once the first row appears, new complete lines are counted every two seconds. A highlighted row identifies the counters over limit. The UTC time is the poll time.

The window keeps the latest 100 polls in memory. **Stop** keeps the table visible. Starting again clears the table and starts at the current end. Stopping or closing cancels future polls and discards any in-flight result. The watch saves no rows and makes no model or network requests.

## 0.54.1 · Delayed log rotation

After a successful start, the CLI and desktop tolerate three consecutive polls with the file missing. These polls show `missing` and a null backlog, meaning no data was available. The desktop highlights the gap. A fourth absence stops monitoring. A finite run ending in a gap exits 1.

If the same file returns with its cursor intact, `resumed` continues from that position. A replacement starts at byte zero. Events written only to the old file after rotation may be missed. Access errors still stop the watch immediately.

## 0.55.0 · Export a completed watch session

```sh
python3 odis.py log-watch ./server.log --polls 30 --max error=2 \
  --summary-output ./watch-session.json --checksum
python3 odis.py verify-export ./watch-session.json
```

`--summary-output` requires a finite positive `--polls` value and writes a new mode-`0600` JSON file only after the final successful poll or an explicit `--stop-on-alert` result. The summary contains the kind, `from_start`, completion reason, public limits and aggregate poll, line, event, counter and alert totals. It contains no path, source digest or log content and creates no notebook record. A read failure or Ctrl+C publishes nothing. Existing destination or checksum files are never overwritten.

## 0.55.1 · Export a stopped desktop watch

The watch window aggregates every completed poll, including rows older than the 100 displayed entries. Choose **Stop**, optionally enable **Checksum**, then select **Export session…**. The protected JSON uses `ended: stopped` and the same content-free fields as the CLI report. A new start clears the previous aggregate and disables export until that run is stopped. A read failure or closing the window does not publish a file. The report can be checked through **Verify export…** or `verify-export`.

## 0.55.2 · Include existing lines in the desktop watch

Enable **Include existing** before **Choose file & start…** to process complete lines already in the selected file. The option is locked while the watch runs and its value is recorded as `from_start` in an exported session summary. It remains off by default, so an ordinary start follows only newly completed lines. Per-poll bounds, thresholds and rotation handling are identical in both modes.

## 0.56.0 · Session time bounds

Watch-session exports include `started_utc` and `ended_utc` in `YYYY-MM-DDTHH:MM:SSZ` form. The start is captured when the watch is configured; completion is captured once at the final CLI result or explicit desktop Stop, so repeated exports of the same stopped desktop session retain identical bounds. No intermediate timestamps or device identity are stored. The CLI also rejects an existing destination or requested checksum sidecar before opening the source, while atomic no-overwrite publication remains authoritative if a file appears later.

## 0.56.1 · Monotonic session duration

The same report includes `duration_ms`, measured with the process monotonic clock and frozen at completion. It remains non-negative even if the system UTC clock moves backward, and repeated exports of a stopped desktop session retain the same value. The report does not expose the monotonic clock reading or any intermediate timestamps.

## 0.57.0 · Compare watch sessions offline

```sh
python3 odis.py watch-session-compare ./baseline-session.json ./current-session.json
```

The command reads two watch-session exports of the same kind, each limited to 64 KiB and required to match the known content-free schema exactly. It prints signed deltas for duration, polls, lines, alert polls, rotation events and the selected counters, plus flags for changed start mode or limits. It does not open the notebook or source logs, and rejects unknown JSON fields instead of echoing them.

## 0.57.1 · Check watch-session regressions

```sh
python3 odis.py watch-session-compare-check baseline.json current.json \
  --max-lines-increase 100 --max-alert-polls-increase 0 \
  --max-counter-increase error=2
```

At least one explicit non-negative limit is required. The command prints the same content-free comparison and exits 2 when a selected increase is above its allowance, 0 when all selected deltas pass, and 1 for invalid input or configuration. Existing baseline totals and unselected counters do not trigger attention.

## 0.57.2 · Review watch-session comparisons in the desktop

Run `python3 desktop.py`, choose **Compare sessions…**, then explicitly select the baseline and current JSON exports. A separate read-only window shows the same strict content-free comparison as the CLI. The selected paths are not displayed, original logs and notebook data are not opened for the comparison, and no model or background read is started.

## 0.57.3 · Export a verifiable watch-session comparison

```sh
python3 odis.py watch-session-compare-export baseline.json current.json \
  --output comparison.json --checksum
python3 odis.py verify-export comparison.json
```

The protected mode-`0600` report includes SHA-256 hashes of both exact session-export files and never overwrites an existing destination or requested sidecar. Automation or reviewed workflows can pass `--expect-baseline-sha256` and `--expect-current-sha256`; publication then fails if either selected export changed after review. Paths, original log content and notebook data are not included.

## 0.57.4 · Export the reviewed desktop comparison

The watch-session comparison window can write the displayed report through **Export reviewed comparison…**, optionally with a `.sha256` sidecar. The export is bound to both hashes shown in the window and is refused if either selected session file changed after review. Cancelled or failed exports create no file, and selected paths remain absent from the report and window.

## 0.58.0 · Versioned watch-session formats

New session reports contain `"format": "odis-watch-session-v1"`; comparison reports use `"odis-watch-session-comparison-v1"`. Strict readers reject any other declared value so a future schema cannot be mistaken for the current one. Legacy session exports without `format` remain valid inputs, and the change does not touch the database or original logs.

## 0.58.1 · Require verified watch-session inputs

Add `--require-checksums` to `watch-session-compare`, `watch-session-compare-check` or `watch-session-compare-export` to require valid `FILE.json.sha256` sidecars for both selected session exports. Missing, linked, malformed, changing or mismatched sidecars fail before deltas are returned or output is published. Verification remains bounded and local and prints neither selected paths nor session content.

## 0.58.2 · Choose input verification in the desktop

Before **Compare sessions…** opens file selectors, the desktop asks whether both `.sha256` sidecars must be verified. The comparison window shows either **Input checksums verified** or **Input checksums not required**. A verified review repeats the same checks during export, in addition to binding the displayed file hashes, so later changes to either session or sidecar are refused.

## 0.58.3 · Machine-readable verification status

Every comparison now includes `input_checksums_verified`. It is `true` only when `--require-checksums` successfully verified both stable sidecars, and `false` for an ordinary comparison. Protected exports preserve the value without including selected paths, sidecar text or device metadata.
