"""CollectFlow Sandbox Database & Deterministic Seeder."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "collectflow.db"


def get_db_path() -> Path:
    env_path = os.environ.get("COLLECTFLOW_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def init_and_seed(db_path: Path | None = None, reset: bool = False) -> Path:
    path = db_path or get_db_path()
    if reset and path.exists():
        path.unlink()

    conn = get_connection(path)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            txn_ref TEXT UNIQUE NOT NULL,
            tenant_id TEXT NOT NULL,
            branch_id TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            amount_inr REAL NOT NULL,
            fee_inr REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL, -- settled | reversed | pending
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS call_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            local_hour INTEGER NOT NULL,
            status TEXT NOT NULL, -- connected | blocked_compliance | no_answer
            block_reason TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS agent_wrapup_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            call_duration_sec INTEGER NOT NULL,
            wrapup_duration_sec INTEGER NOT NULL,
            manual_notes_length INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS whatsapp_deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id TEXT NOT NULL,
            template_name TEXT NOT NULL,
            status TEXT NOT NULL, -- delivered | failed
            failure_reason TEXT,
            created_at TEXT NOT NULL
        );
        """
    )

    existing = cur.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    if existing == 0:
        txns = [
            ("TXN-1001", "finserve_a", "BLR-NORTH", "CUST-101", 50000.0, 250.0, "settled", "2026-12-12T09:15:00"),
            ("TXN-1002", "finserve_a", "BLR-NORTH", "CUST-102", 45000.0, 225.0, "settled", "2026-12-12T10:30:00"),
            ("TXN-1003", "finserve_a", "BLR-NORTH", "CUST-103", 25000.0, 125.0, "reversed", "2026-12-12T11:05:00"),
            ("TXN-1004", "finserve_a", "BLR-NORTH", "CUST-104", 35000.0, 175.0, "settled", "2026-12-12T12:20:00"),
            ("TXN-1005", "finserve_a", "MUM-WEST", "CUST-201", 60000.0, 300.0, "settled", "2026-12-12T13:10:00"),
            ("TXN-1006", "finserve_a", "MUM-WEST", "CUST-202", 20000.0, 100.0, "reversed", "2026-12-12T14:00:00"),
            ("TXN-1007", "finserve_a", "MUM-WEST", "CUST-203", 40000.0, 200.0, "settled", "2026-12-12T15:45:00"),
            ("TXN-1008", "finserve_a", "DEL-CENTRAL", "CUST-301", 30000.0, 150.0, "settled", "2026-12-12T16:20:00"),
            ("TXN-1009", "finserve_a", "DEL-CENTRAL", "CUST-302", 60000.0, 300.0, "settled", "2026-12-12T17:00:00"),
            ("TXN-1010", "finserve_a", "DEL-CENTRAL", "CUST-303", 15000.0, 75.0, "pending", "2026-12-12T17:45:00"),
            ("TXN-2001", "finserve_b", "BLR-NORTH", "CUST-901", 80000.0, 400.0, "settled", "2026-12-12T11:00:00"),
            ("TXN-2002", "finserve_b", "MUM-WEST", "CUST-902", 65000.0, 325.0, "settled", "2026-12-12T15:00:00"),
        ]
        cur.executemany(
            """
            INSERT INTO transactions
            (txn_ref, tenant_id, branch_id, customer_id, amount_inr, fee_inr, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            txns,
        )

        calls = [
            ("CUST-101", "AGT-01", 10, "connected", None, "2026-12-12T10:05:00"),
            ("CUST-102", "AGT-01", 15, "no_answer", None, "2026-12-12T15:12:00"),
            ("CUST-402", "AGT-02", 19, "blocked_compliance", "BLOCKED_COMPLIANCE_DND_WINDOW:POLICY-TRAI-07", "2026-12-12T19:15:00"),
            ("CUST-405", "AGT-03", 20, "blocked_compliance", "BLOCKED_COMPLIANCE_DND_WINDOW:POLICY-TRAI-07", "2026-12-12T20:05:00"),
        ]
        cur.executemany(
            """
            INSERT INTO call_logs (customer_id, agent_id, local_hour, status, block_reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            calls,
        )

        wrapups = [
            ("AGT-01", 180, 115, 420, "2026-12-12T10:10:00"),
            ("AGT-01", 210, 125, 490, "2026-12-12T11:20:00"),
            ("AGT-02", 160, 102, 380, "2026-12-12T12:15:00"),
            ("AGT-02", 190, 110, 410, "2026-12-12T14:40:00"),
            ("AGT-03", 175, 108, 395, "2026-12-12T16:10:00"),
        ]
        cur.executemany(
            """
            INSERT INTO agent_wrapup_stats
            (agent_id, call_duration_sec, wrapup_duration_sec, manual_notes_length, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            wrapups,
        )

        wa = [
            ("CUST-101", "payment_reminder_v2", "delivered", None, "2026-12-12T09:00:00"),
            ("CUST-118", "payment_reminder_v2", "failed", "CUSTOMER_OPTED_OUT", "2026-12-12T10:00:00"),
            ("CUST-125", "payment_reminder_v2", "failed", "TEMPLATE_EXPIRED_24H", "2026-12-12T11:30:00"),
        ]
        cur.executemany(
            """
            INSERT INTO whatsapp_deliveries (customer_id, template_name, status, failure_reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            wa,
        )

    conn.commit()
    conn.close()
    return path
