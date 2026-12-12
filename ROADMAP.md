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

## Next · 0.7.0 · Local image review

Start with an offline preview of one explicitly selected image. Show format, size, dimensions and SHA-256 before any inference. Keep bytes in memory only. Never store paths or pixels in the database, audit or exports. Require fresh approval bound to the image bytes, model and prompt before adding local vision inference.
