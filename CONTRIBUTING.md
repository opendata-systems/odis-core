# Contributing

Open an issue with one reproducible example and the expected outcome. Use synthetic notes only. For changes to the model interface, describe exactly which data leaves the notebook and what happens when the service is offline.

Create a short-lived branch from main. Add tests and run `python3 -m unittest -v`. Update both README files when CLI behavior changes. Pull requests should describe a single change and include the test result.

Release maintainers should verify a local model, update VERSION to a stable number and tag the tested main commit. The workflow checks tests, the container build, tag parity and license presence before publishing release notes.
