import argparse
import json
import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import plaid
from plaid.api import plaid_api
from plaid.model.transactions_get_request import TransactionsGetRequest
from plaid.model.transactions_get_request_options import TransactionsGetRequestOptions
from plaid.model.transfer_get_request import TransferGetRequest

SUBSCRIPTION_AMOUNT_DOLLARS = 200.00
SUBSCRIPTION_AMOUNT_STR = "200.00"


def build_plaid_client() -> plaid_api.PlaidApi:
    client_id = os.environ.get("PLAID_CLIENT_ID")
    secret = os.environ.get("PLAID_SECRET")
    env_name = os.environ.get("PLAID_ENV", "sandbox").lower()

    if not client_id or not secret:
        raise RuntimeError("Set PLAID_CLIENT_ID and PLAID_SECRET in your environment.")

    host = plaid.Environment.Production if env_name == "production" else plaid.Environment.Sandbox
    config = plaid.Configuration(
        host=host,
        api_key={"clientId": client_id, "secret": secret},
    )
    return plaid_api.PlaidApi(plaid.ApiClient(config))


def scan_accounting_directory(accounting_dir: Path) -> list[dict]:
    """Scan the accounting directory for JSON/text records containing Plaid tokens or payment IDs."""
    if not accounting_dir.exists() or not accounting_dir.is_dir():
        raise FileNotFoundError(f"Accounting directory not found: {accounting_dir}")

    records: list[dict] = []
    for path in accounting_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".json", ".txt", ".log", ".env"}:
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="ignore").strip()
            if not content:
                continue
            if path.suffix.lower() == ".json":
                data = json.loads(content)
                if isinstance(data, dict):
                    data["_source_file"] = str(path)
                    records.append(data)
                elif isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            item["_source_file"] = str(path)
                            records.append(item)
            else:
                records.append({"_source_file": str(path), "_raw": content})
        except Exception:
            continue
    return records


def verify_transfer_paid(client: plaid_api.PlaidApi, transfer_id: str) -> tuple[bool, str]:
    """Verify a Plaid Transfer is settled/posted for $200.00."""
    try:
        resp = client.transfer_get(TransferGetRequest(transfer_id=transfer_id)).to_dict()
        transfer = resp.get("transfer", {})
        status = str(transfer.get("status", "")).lower()
        amount = float(transfer.get("amount", 0.0))
        if abs(amount - SUBSCRIPTION_AMOUNT_DOLLARS) < 0.005 and status in {"posted", "settled"}:
            return True, f"Verified transfer {transfer_id} (${amount:.2f}, status={status})"
        return False, f"Transfer {transfer_id} not settled for ${SUBSCRIPTION_AMOUNT_STR} (amount={amount}, status={status})"
    except Exception as exc:
        return False, f"Transfer lookup failed for {transfer_id}: {exc}"


def verify_account_subscription_charge(
    client: plaid_api.PlaidApi,
    access_token: str,
    account_id: str | None = None,
    lookback_days: int = 366,
) -> tuple[bool, str]:
    """Check recent Plaid transactions for a $200.00 subscription payment."""
    end_date = datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=lookback_days)
    options = TransactionsGetRequestOptions(account_ids=[account_id]) if account_id else None

    try:
        resp = client.transactions_get(
            TransactionsGetRequest(
                access_token=access_token,
                start_date=start_date,
                end_date=end_date,
                options=options,
            )
        ).to_dict()
        for tx in resp.get("transactions", []):
            pending = bool(tx.get("pending", False))
            tx_amount = abs(float(tx.get("amount", 0.0)))
            name = f"{tx.get('name', '')} {tx.get('merchant_name', '')}".lower()
            if (
                not pending
                and abs(tx_amount - SUBSCRIPTION_AMOUNT_DOLLARS) < 0.005
                and ("subscription" in name or "annual" in name or "trust" in name or not name.strip())
            ):
                return True, f"Verified posted $200.00 transaction ({tx.get('transaction_id')}) on {tx.get('date')}"
        return False, f"No posted ${SUBSCRIPTION_AMOUNT_STR} subscription transaction found in last {lookback_days} days"
    except Exception as exc:
        return False, f"Transactions check failed: {exc}"


def verify_accounting_subscription(accounting_dir: Path, client: plaid_api.PlaidApi) -> tuple[bool, list[str]]:
    records = scan_accounting_directory(accounting_dir)
    reasons: list[str] = []

    for rec in records:
        transfer_id = rec.get("transfer_id") or rec.get("plaid_transfer_id")
        if transfer_id:
            ok, msg = verify_transfer_paid(client, str(transfer_id))
            reasons.append(msg)
            if ok:
                return True, reasons

        access_token = rec.get("access_token") or rec.get("plaid_access_token")
        account_id = rec.get("account_id") or rec.get("plaid_account_id")
        if access_token:
            ok, msg = verify_account_subscription_charge(
                client,
                access_token=str(access_token),
                account_id=str(account_id) if account_id else None,
            )
            reasons.append(msg)
            if ok:
                return True, reasons

    if not reasons:
        reasons.append("No Plaid transfer_id or access_token subscription records found in accounting directory")
    return False, reasons


def void_and_delete_shell(shell_path: Path, state_marker: Path, arm_destruct: bool) -> None:
    """Mark shell as VOID and delete it when armed; otherwise log dry-run action."""
    void_payload = {
        "status": "VOID",
        "reason": f"Unverified ${SUBSCRIPTION_AMOUNT_STR} annual subscription payment via Plaid",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "target_shell": str(shell_path),
    }

    if not arm_destruct:
        print("[DRY-RUN] Would write VOID marker:", json.dumps(void_payload))
        print(f"[DRY-RUN] Would delete trust shell target: {shell_path} (pass --arm-destruct to execute)")
        return

    state_marker.parent.mkdir(parents=True, exist_ok=True)
    state_marker.write_text(json.dumps(void_payload, indent=2), encoding="utf-8")

    if not shell_path.exists():
        print(f"Trust shell target already absent: {shell_path}")
        return

    if shell_path.is_dir():
        shutil.rmtree(shell_path)
    else:
        shell_path.unlink()
    print(f"Trust shell marked VOID and deleted: {shell_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify $200 Plaid annual subscription and void/delete shell on failure")
    parser.add_argument("--accounting-dir", required=True, type=Path, help="Path to accounting directory")
    parser.add_argument("--shell-path", required=True, type=Path, help="Path to trust shell file or directory")
    parser.add_argument(
        "--void-marker",
        default=Path("/tmp/trust_shell_void.json"),
        type=Path,
        help="Path to write VOID state record before deletion",
    )
    parser.add_argument(
        "--arm-destruct",
        action="store_true",
        help="Actually write VOID marker and delete --shell-path when payment fails",
    )
    args = parser.parse_args()

    client = build_plaid_client()
    verified, details = verify_accounting_subscription(args.accounting_dir, client)

    for line in details:
        print(" -", line)

    if verified:
        print(f"Subscription active: ${SUBSCRIPTION_AMOUNT_STR} payment verified via Plaid.")
        return

    print(f"Subscription verification failed for ${SUBSCRIPTION_AMOUNT_STR}.")
    void_and_delete_shell(args.shell_path, args.void_marker, arm_destruct=args.arm_destruct)


if __name__ == "__main__":
    main()
