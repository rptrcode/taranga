# Workspace Guidelines

## Documentation & Comments
- Whenever you add, remove, or modify code, always update `README.md` in the same change so script behavior, configuration constants, and CLI options stay in sync.
- Keep module docstrings, function docstrings, and block-level comments clear and up to date whenever modifying scripts.
- Write block comments as if a student or future developer will read the code to understand how it works and debug it (explain *why* each non-obvious step exists, what inputs/outputs look like, and any important edge cases).

## Colab Transcription & Translation Scripts
- Never print Kannada transcripts or English translations to the console.
- Log `INFO+` progress, skip reasons, errors, and conversion timings to the log file in Google Drive, and log `DEBUG+INFO` to the console.
- When a file is skipped because its output already exists, log the skip reason without logging conversion timing.
