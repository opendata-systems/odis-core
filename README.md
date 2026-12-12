# ODIS Core
**OpenData Intelligence System** · 0.2.0-dev · [Русский](README.ru.md)

A small local notebook for exploring how much context an AI assistant needs. Choose a note, inspect it offline, then decide whether a local model may read it.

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

Research prototype. Multimodal input, distributed execution and autonomous tools are future work. Code licensed under [Apache-2.0](LICENSE).

## Local document search

```sh
python3 odis.py import examples/demo.md
python3 odis.py search "local" --limit 5
```

Import stores a snapshot of a UTF-8 Markdown or text file up to 2 MiB. Identical bytes reuse the first note and filename. Changed files create new notes. Search scans the stored lines newest note first and returns literal case-insensitive matches with a note ID, source name and one-based line number. Use that ID with analyze or ask. No model is needed for search.
