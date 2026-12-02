# Law library

One file per region in `regions/` (`us-federal`, `us-wa`, ...). A region lists **authorities** (official URLs the Librarian
re-fetches), and **rules** that turn those laws into checks on officer events (`python3 librarian.py flags`).
Child regions inherit their `parent`'s rules. Add a region by adding `regions/<code>.json`; `python3 librarian.py maintain` validates it.

- `snapshots/` keeps the last fetched text of each authority, so git history shows exactly what changed in the law.
- `state.json` records hashes, check times and review status. A changed authority marks its rules "needs review" until
  `python3 librarian.py laws --approve <region>`.
- Rules marked `"reviewed": false` are drafts of a legal rule and must be confirmed by counsel before anyone relies on them.
