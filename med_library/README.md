# Medication library (maintained by The Librarian)

`interactions.json` holds interaction rules, drug classes and brand aliases. Everything is a **draft until a clinician or pharmacist reviews it**.

- `python3 librarian.py meds` refreshes each drug's FDA label (openFDA) and records a hash of its interaction text. A changed label marks that drug's rules *needs review* and keeps a snapshot in `snapshots/`.
- `python3 librarian.py meds --approve [drug]` records a human review.
- `python3 librarian.py meds check <drug> --patient patient.json` returns separate EMS and patient messages. It exits 1 when a blocking conflict exists.
- Unknown drugs are reported as unchecked and are never treated as safe.
- Flags support clinical judgment and local protocol. They do not replace them.
