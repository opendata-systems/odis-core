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

## Next · 0.8.1 · History retention

Allow a user who opted into saving answers to remove selected response bodies without losing run metadata or reusing IDs. Require confirmation, reject unknown IDs atomically and test selective exports afterwards.

## Before release · Hardware verification pending

Run both LiveOllama tests with verified local text and vision models. Record the outcome before tagging. The stub tests cannot establish model compatibility.
