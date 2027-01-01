PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS agencies (
  agency_id         TEXT PRIMARY KEY,
  municipality_id   TEXT NOT NULL,
  name              TEXT NOT NULL,
  card_standard     TEXT NOT NULL, -- RFID | CAC
  payment_opt_in    INTEGER NOT NULL DEFAULT 1,
  active            INTEGER NOT NULL DEFAULT 1
);

-- No biometric hashes/templates stored here; biometrics remain local to TrustShell.
CREATE TABLE IF NOT EXISTS agents (
  agent_id          TEXT PRIMARY KEY,
  agency_id         TEXT NOT NULL REFERENCES agencies(agency_id),
  unit_id           TEXT NOT NULL,
  onboarding_epoch  INTEGER NOT NULL DEFAULT 1,
  enrolled_at_unix  INTEGER NOT NULL,
  status            TEXT NOT NULL DEFAULT 'ACTIVE', -- ACTIVE | TERMINATED | REINSTALL_REQUIRED
  revoked_at_unix   INTEGER,
  revoke_reason     TEXT
);

CREATE TABLE IF NOT EXISTS license_payments (
  payment_id        TEXT PRIMARY KEY,
  agency_id         TEXT NOT NULL REFERENCES agencies(agency_id),
  unit_id           TEXT NOT NULL,
  opted_in          INTEGER NOT NULL DEFAULT 1,
  paid_at_unix      INTEGER,
  expires_at_unix   INTEGER,
  amount_usd_cents  INTEGER NOT NULL DEFAULT 5000,
  txid              TEXT,
  vout              INTEGER,
  status            TEXT NOT NULL -- VALID | EXPIRED | OPTED_OUT | UNPAID
);

CREATE TABLE IF NOT EXISTS shift_clock_events (
  event_id          TEXT PRIMARY KEY,
  agent_id          TEXT NOT NULL REFERENCES agents(agent_id),
  unit_id           TEXT NOT NULL,
  onboarding_epoch  INTEGER NOT NULL,
  handshake_digest  TEXT NOT NULL,
  auth_status       TEXT NOT NULL, -- GRANTED | DENIED | MINING_FALLBACK
  clock_running     INTEGER NOT NULL DEFAULT 0,
  cam_state         TEXT NOT NULL, -- ACTIVE | LOW_LIGHT_MALFUNCTION | CAMERA_FAILURE | INTENTIONAL_OFF | DEVICE_OFF
  disciplinary_lvl  TEXT NOT NULL, -- NONE | NULL | TIER_1_TECH_REVIEW | TIER_2_COMPLIANCE_REVIEW | TIER_3_DISCIPLINARY
  hr_notified       INTEGER NOT NULL DEFAULT 0,
  recorded_at_unix  INTEGER NOT NULL
);
