# Language package drop box

Drop `<code>.json` (e.g. `es.json`, `pt-BR.json`) or a `.zip` of them here. The Librarian (`python3 librarian.py languages --fix`,
run every few hours by the workflow) validates each pack (valid code, UTF-8 JSON, string values only, no executable content,
safe zip paths), installs it into `locales/` in the standard format and refreshes `manifest.json`.
Rejected packages move to `rejected/` with a `.reason.txt`. Missing translations fall back to English in `um-lang.js`.
