import argparse
import os
import sqlite3
import uuid
from datetime import datetime, timezone

import plaid
from plaid.api import plaid_api
from plaid.model.products import Products
from plaid.model.transfer_authorization_create_request import (
    TransferAuthorizationCreateRequest,
)
from plaid.model.transfer_authorization_user_in_request import (
    TransferAuthorizationUserInRequest,
)
from plaid.model.transfer_create_request import TransferCreateRequest
from plaid.model.transfer_type import TransferType

DB_PATH = os.environ.get("ACCOUNTING_DB_PATH", "accounting.db")

PLAID_ENV_HOSTS = {
    "sandbox": plaid.Environment.Sandbox,
    "production": plaid.Environment.Production,
}


def get_db_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_type TEXT NOT NULL CHECK(entry_type IN ('AR', 'AP')),
            counterparty_name TEXT NOT NULL,
            amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
            paid_cents INTEGER NOT NULL DEFAULT 0 CHECK(paid_cents >= 0),
            status TEXT NOT NULL DEFAULT 'OPEN' CHECK(status IN ('OPEN', 'PARTIAL', 'PAID')),
            access_token TEXT NOT NULL,
            account_id TEXT NOT NULL,
            legal_name TEXT NOT NULL,
            description TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id INTEGER NOT NULL,
            amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
            authorization_id TEXT,
            transfer_id TEXT,
            transfer_status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY(invoice_id) REFERENCES invoices(id)
        )
        """
    )
    conn.commit()


def get_plaid_client() -> plaid_api.PlaidApi:
    client_id = os.environ.get("PLAID_CLIENT_ID")
    secret = os.environ.get("PLAID_SECRET")
    env_name = os.environ.get("PLAID_ENV", "sandbox").lower()

    if not client_id or not secret:
        raise RuntimeError(
            "Missing PLAID_CLIENT_ID or PLAID_SECRET in environment variables."
        )
    if env_name not in PLAID_ENV_HOSTS:
        raise ValueError(
            f"Unsupported PLAID_ENV '{env_name}'. Use 'sandbox' or 'production'."
        )

    configuration = plaid.Configuration(
        host=PLAID_ENV_HOSTS[env_name],
        api_key={
            "clientId": client_id,
            "secret": secret,
        },
    )
    api_client = plaid.ApiClient(configuration)
    return plaid_api.PlaidApi(api_client)


def dollars_to_cents(amount: float) -> int:
    return int(round(amount * 100))


def cents_to_dollars_str(cents: int) -> str:
    return f"{cents / 100:.2f}"


def add_invoice(
    conn: sqlite3.Connection,
    entry_type: str,
    counterparty_name: str,
    amount: float,
    access_token: str,
    account_id: str,
    legal_name: str,
    description: str,
) -> int:
    amount_cents = dollars_to_cents(amount)
    now = datetime.now(timezone.utc).isoformat()
    cursor = conn.execute(
        """
        INSERT INTO invoices (
            entry_type, counterparty_name, amount_cents, paid_cents, status,
            access_token, account_id, legal_name, description, created_at
        )
        VALUES (?, ?, ?, 0, 'OPEN', ?, ?, ?, ?, ?)
        """,
        (
            entry_type.upper(),
            counterparty_name,
            amount_cents,
            access_token,
            account_id,
            legal_name,
            description,
            now,
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


def process_payment(
    conn: sqlite3.Connection,
    client: plaid_api.PlaidApi,
    invoice_id: int,
    pay_amount: float | None = None,
) -> dict:
    row = conn.execute(
        "SELECT * FROM invoices WHERE id = ?", (invoice_id,)
    ).fetchone()
    if row is None:
        raise ValueError(f"Invoice #{invoice_id} not found.")

    remaining_cents = row["amount_cents"] - row["paid_cents"]
    if remaining_cents <= 0 or row["status"] == "PAID":
        raise ValueError(f"Invoice #{invoice_id} is already paid.")

    amount_cents = (
        remaining_cents if pay_amount is None else dollars_to_cents(pay_amount)
    )
    if amount_cents <= 0 or amount_cents > remaining_cents:
        raise ValueError(
            f"Invalid payment amount ${cents_to_dollars_str(amount_cents)}. "
            f"Remaining balance is ${cents_to_dollars_str(remaining_cents)}."
        )

    # AR (money owed to you) -> debit counterparty account; AP (money you owe) -> credit counterparty account
    transfer_type = (
        TransferType("debit") if row["entry_type"] == "AR" else TransferType("credit")
    )
    amount_str = cents_to_dollars_str(amount_cents)

    auth_request = TransferAuthorizationCreateRequest(
        access_token=row["access_token"],
        account_id=row["account_id"],
        type=transfer_type,
        network="ach",
        amount=amount_str,
        ach_class="ppd",
        user=TransferAuthorizationUserInRequest(legal_name=row["legal_name"]),
    )
    auth_response = client.transfer_authorization_create(auth_request)
    authorization = auth_response.to_dict()["authorization"]

    if authorization["decision"] != "approved":
        rationale = authorization.get("decision_rationale") or {}
        raise RuntimeError(
            f"Transfer authorization not approved: {authorization['decision']} "
            f"({rationale.get('code', 'no_code')})"
        )

    idempotency_key = uuid.uuid4().hex[:32]
    create_request = TransferCreateRequest(
        idempotency_key=idempotency_key,
        access_token=row["access_token"],
        account_id=row["account_id"],
        authorization_id=authorization["id"],
        type=transfer_type,
        network="ach",
        amount=amount_str,
        description=row["description"][:10],
        ach_class="ppd",
        user=TransferAuthorizationUserInRequest(legal_name=row["legal_name"]),
    )
    create_response = client.transfer_create(create_request)
    transfer = create_response.to_dict()["transfer"]

    new_paid_cents = row["paid_cents"] + amount_cents
    new_status = "PAID" if new_paid_cents >= row["amount_cents"] else "PARTIAL"
    now = datetime.now(timezone.utc).isoformat()

    conn.execute(
        "UPDATE invoices SET paid_cents = ?, status = ? WHERE id = ?",
        (new_paid_cents, new_status, invoice_id),
    )
    conn.execute(
        """
        INSERT INTO payments (
            invoice_id, amount_cents, authorization_id, transfer_id, transfer_status, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            invoice_id,
            amount_cents,
            authorization["id"],
            transfer["id"],
            transfer["status"],
            now,
        ),
    )
    conn.commit()

    return {
        "invoice_id": invoice_id,
        "entry_type": row["entry_type"],
        "paid_now": amount_str,
        "remaining_balance": cents_to_dollars_str(row["amount_cents"] - new_paid_cents),
        "status": new_status,
        "transfer_id": transfer["id"],
        "transfer_status": transfer["status"],
    }


def print_summary(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT * FROM invoices ORDER BY id ASC").fetchall()
    ar_open = 0
    ap_open = 0

    print("\n=== LEDGER ENTRIES ===")
    for r in rows:
        remaining = r["amount_cents"] - r["paid_cents"]
        if r["entry_type"] == "AR":
            ar_open += remaining
        else:
            ap_open += remaining
        print(
            f"#{r['id']} | {r['entry_type']} | {r['counterparty_name']} | "
            f"Total: ${cents_to_dollars_str(r['amount_cents'])} | "
            f"Paid: ${cents_to_dollars_str(r['paid_cents'])} | "
            f"Due: ${cents_to_dollars_str(remaining)} | Status: {r['status']}"
        )

    print("\n=== TOTALS ===")
    print(f"Total Accounts Receivable (AR) Open: ${cents_to_dollars_str(ar_open)}")
    print(f"Total Accounts Payable (AP) Open:    ${cents_to_dollars_str(ap_open)}")
    print(f"Net Open Position (AR - AP):       ${cents_to_dollars_str(ar_open - ap_open)}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Plaid-backed AR/AP accounting CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    add_cmd = subparsers.add_parser("add", help="Add an AR receivable or AP payable")
    add_cmd.add_argument("--type", choices=["AR", "AP"], required=True)
    add_cmd.add_argument("--counterparty", required=True)
    add_cmd.add_argument("--amount", type=float, required=True)
    add_cmd.add_argument("--access-token", required=True)
    add_cmd.add_argument("--account-id", required=True)
    add_cmd.add_argument("--legal-name", required=True)
    add_cmd.add_argument("--description", default="Invoice")

    pay_cmd = subparsers.add_parser("pay", help="Process payment for an invoice via Plaid")
    pay_cmd.add_argument("--invoice-id", type=int, required=True)
    pay_cmd.add_argument("--amount", type=float, default=None)

    subparsers.add_parser("summary", help="Show AR/AP balances and status")

    args = parser.parse_args()
    conn = get_db_connection()
    init_db(conn)

    if args.command == "add":
        inv_id = add_invoice(
            conn=conn,
            entry_type=args.type,
            counterparty_name=args.counterparty,
            amount=args.amount,
            access_token=args.access_token,
            account_id=args.account_id,
            legal_name=args.legal_name,
            description=args.description,
        )
        print(f"Created {args.type} invoice #{inv_id}.")
    elif args.command == "pay":
        client = get_plaid_client()
        result = process_payment(
            conn=conn,
            client=client,
            invoice_id=args.invoice_id,
            pay_amount=args.amount,
        )
        print("Payment processed:", result)
    elif args.command == "summary":
        print_summary(conn)


if __name__ == "__main__":
    main()
