# Contributing

Open an issue with one reproducible example and the expected outcome. Use synthetic notes only. For changes to the model interface, describe exactly which data leaves the notebook and what happens when the service is offline.

Create a short-lived branch from main. Add tests and run `python3 -m unittest -v`. Update both README files when CLI behavior changes. Pull requests should describe a single change and include the test result.

Release maintainers must follow the [1.0 release checklist](RELEASE-1.0.md). The publication job checks the annotated tag against the tested commit. Both offline model checks are required.
