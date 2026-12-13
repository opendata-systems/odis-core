# ODIS Core 1.0.0

## Release notes

ODIS combines a SQLite notebook, offline log inspection, heartbeat monitoring and optional local inference. Use the CLI or Tk desktop to review selected inputs, compare watch sessions and export reports with SHA-256 sidecars. Local inference requires a separately installed service and models. The Docker image runs the CLI only.

Upgrading from 0.58.3 requires no new database migration or report conversion. Back up your data with ODIS stopped before upgrading. Use Python 3.11 or newer. Confirm the installed copy with `python3 odis.py --version`.

## Maintainer checklist

1. Confirm the test, Tk and Docker steps in GitHub Actions passed. After merging, use a fresh, clean checkout of the exact tested main commit. Confirm its SHA with `git rev-parse HEAD`.
2. On a machine with offline models installed, replace both example names. The default adapter uses Ollama. For an OpenAI-compatible local server select `openai-local` separately via `ODIS_TEST_LOCAL_ADAPTER` and `ODIS_TEST_LOCAL_VISION_ADAPTER`.

   ```sh
   ODIS_TEST_LOCAL_MODEL=TEXT_MODEL ODIS_TEST_LOCAL_VISION_MODEL=VISION_MODEL \
     python3 check_release.py --prepare v1.0.0
   ```

3. Require 2/2. These smoke checks require nonempty responses to a fixed text prompt and a synthetic image. They do not evaluate model accuracy. The command prints a local tag command only on success. Run that printed command, then run `python3 check_release.py v1.0.0`. Repeat verification for any new commit.
4. Only after release approval, push the verified tag with `git push origin refs/tags/v1.0.0`. This triggers publication. Confirm the release points to the tested commit and review the generated notes.

The annotated tag records the maintainer's declaration for the exact commit. CI checks that declaration and does not independently run offline models or authenticate the statement. Never put model names, prompts, or responses in the tag.
