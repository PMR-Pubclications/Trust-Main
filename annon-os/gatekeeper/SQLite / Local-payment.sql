CREATE TABLE payment_handshakes (
  handshake_id      TEXT PRIMARY KEY,
  unit_id           TEXT NOT NULL,
  user_id           TEXT NOT NULL,
  credential_ref    TEXT NOT NULL,
  handshake_sig     TEXT NOT NULL,
  address           TEXT NOT NULL,
  derivation_path   TEXT NOT NULL,
  created_at_unix   INTEGER NOT NULL,
  expires_at_unix   INTEGER NOT NULL
);

CREATE TABLE btc_receipt_bindings (
  txid              TEXT NOT NULL,
  vout              INTEGER NOT NULL,
  address           TEXT NOT NULL,
  amount_sats       INTEGER NOT NULL,
  confirmations     INTEGER NOT NULL DEFAULT 0,
  status            TEXT NOT NULL, -- PENDING | CONFIRMED | UNPAIRED_REVIEW
  handshake_id      TEXT REFERENCES payment_handshakes(handshake_id),
  bound_at_unix     INTEGER NOT NULL,
  PRIMARY KEY (txid, vout)
);

ALTER TABLE payment_handshakes ADD COLUMN target_usd_cents INTEGER NOT NULL DEFAULT 5000;
ALTER TABLE payment_handshakes ADD COLUMN quoted_sats INTEGER;
ALTER TABLE payment_handshakes ADD COLUMN credential_epoch INTEGER NOT NULL DEFAULT 1;
ALTER TABLE payment_handshakes ADD COLUMN next_due_at_unix INTEGER;
ALTER TABLE payment_handshakes ADD COLUMN state TEXT NOT NULL DEFAULT 'DORMANT'; -- DORMANT | ARMED | SETTLED | GRACE_OVERDUE

CREATE TABLE IF NOT EXISTS descriptor_cursors (
  desc_hash  TEXT PRIMARY KEY,
  next_index INTEGER NOT NULL DEFAULT 0
);
