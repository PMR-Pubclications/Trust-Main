import sqlite3
import time
import uuid


def evaluate_vest_cam(cam_state: str) -> tuple[bool, bool, str]:
    """Returns (clock_running, hr_flag, disciplinary_level)."""
    state = cam_state.upper()
    if state == "ACTIVE":
        return True, False, "NONE"
    if state == "LOW_LIGHT_MALFUNCTION":
        return False, False, "NULL"
    if state == "CAMERA_FAILURE":
        return False, True, "TIER_1_TECH_REVIEW"
    if state == "DEVICE_OFF":
        return False, True, "TIER_2_COMPLIANCE_REVIEW"
    return False, True, "TIER_3_DISCIPLINARY"


def terminate_agent_require_reinstall(
    db_path: str,
    agent_id: str,
    reason: str = "agent_terminated",
    now_unix: int | None = None,
) -> None:
    now = int(time.time()) if now_unix is None else now_unix
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            UPDATE agents
            SET status = 'REINSTALL_REQUIRED',
                revoked_at_unix = ?,
                revoke_reason = ?
            WHERE agent_id = ?
            """,
            (now, reason, agent_id),
        )
        conn.commit()
    finally:
        conn.close()


def gatekeeper_checkin(
    db_path: str,
    hr_log_path: str,
    agency_id: str,
    agent_id: str,
    unit_id: str,
    onboarding_epoch: int,
    trustshell_biometric_verified: bool,
    handshake_digest: str,
    cam_state: str,
    now_unix: int | None = None,
) -> dict:
    now = int(time.time()) if now_unix is None else now_unix
    clock_running, hr_flag, disciplinary_lvl = evaluate_vest_cam(cam_state)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")

        agent = conn.execute(
            """
            SELECT agency_id, unit_id, onboarding_epoch, status
            FROM agents WHERE agent_id = ?
            """,
            (agent_id,),
        ).fetchone()

        # Biometric matching happens locally on TrustShell; TrustMain enforces
        # single-onboarding epoch & non-revoked unit binding.
        auth_ok = (
            trustshell_biometric_verified
            and agent is not None
            and agent[0] == agency_id
            and agent[1] == unit_id
            and agent[2] == onboarding_epoch
            and agent[3] == "ACTIVE"
        )

        payment = conn.execute(
            """
            SELECT opted_in, expires_at_unix, status
            FROM license_payments
            WHERE agency_id = ? AND unit_id = ?
            ORDER BY expires_at_unix DESC LIMIT 1
            """,
            (agency_id, unit_id),
        ).fetchone()

        payment_ok = (
            payment is not None
            and payment[0] == 1
            and payment[2] == "VALID"
            and (payment[1] is not None and payment[1] >= now)
        )

        if auth_ok and payment_ok:
            auth_status = "GRANTED"
            effective_clock = clock_running
        else:
            auth_status = "MINING_FALLBACK"
            effective_clock = False

        event_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO shift_clock_events (
                event_id, agent_id, unit_id, onboarding_epoch, handshake_digest,
                auth_status, clock_running, cam_state, disciplinary_lvl,
                hr_notified, recorded_at_unix
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                agent_id,
                unit_id,
                onboarding_epoch,
                handshake_digest,
                auth_status,
                1 if effective_clock else 0,
                cam_state.upper(),
                disciplinary_lvl,
                1 if hr_flag else 0,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    if hr_flag:
        with open(hr_log_path, "a", encoding="utf-8") as fh:
            fh.write(
                f'{{"event_id":"{event_id}","agent_id":"{agent_id}","unit_id":"{unit_id}",'
                f'"onboarding_epoch":{onboarding_epoch},"reason":"malformed_signoff",'
                f'"cam_state":"{cam_state.upper()}","disciplinary_level":"{disciplinary_lvl}",'
                f'"ts":{now}}}\n'
            )

    return {
        "event_id": event_id,
        "auth_status": auth_status,
        "clock_running": effective_clock,
        "cam_state": cam_state.upper(),
        "disciplinary_level": disciplinary_lvl,
        "hr_notified": hr_flag,
    }
