from __future__ import annotations

from pathlib import Path
import json
import sqlite3
import sys
import time
import uuid
import os
import hashlib
import hmac
import secrets
import mimetypes
import smtplib
import ssl
import math
import re
import shutil
import http.client
import urllib.parse
import urllib.request
import urllib.error
from collections import deque, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, Semaphore, Thread
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from email.message import EmailMessage

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from synbai_nexus.engine import DataValidationError, SearchConfig, candidate_specs, evaluate_candidate, evaluate_oos_metrics, list_datasets, load_csv, load_tick_csv, resample_ohlc, run_search, evaluate_final_holdout, _genome_id, strategy_exit_metadata
from synbai_nexus.resource_limits import worker_budget
from synbai_nexus.mql5_export import generate_ea
from synbai_nexus.mql5_import import analyze_mql5_source, MAX_SOURCE_BYTES
from synbai_nexus.pinescript_export import generate_pinescript
from synbai_nexus.pinescript_import import analyze_pinescript_source, MAX_SOURCE_BYTES as MAX_PINE_SOURCE_BYTES
from synbai_nexus.embedded_ui import has_embedded_bundle, read_mt5_link_source, read_static_asset


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("SYNBAI_DATA_DIR", str(ROOT / "external_data"))).resolve()
SAMPLE_DATA_DIR = Path(os.getenv("SYNBAI_SAMPLE_DATA_DIR", str(DATA_DIR))).resolve()
UPLOAD_DIR = DATA_DIR / "imports"
RESULT_DIR = Path(os.getenv("SYNBAI_RESULT_DIR", str(ROOT / "results"))).resolve()
EXPORT_DIR = Path(os.getenv("SYNBAI_EXPORT_DIR", str(ROOT / "exports"))).resolve()
MODEL_DIR = Path(os.getenv("SYNBAI_MODEL_DIR", str(DATA_DIR / "models"))).resolve()
STATIC_DIR = Path(os.getenv("SYNBAI_STATIC_DIR", str(Path(__file__).resolve().parent / "synbai_nexus" / "static"))).resolve()
DB_PATH = Path(os.getenv("SYNBAI_DB_PATH", str(ROOT / "synbai_nexus.sqlite3"))).resolve()
APP_ENV = os.getenv("APP_ENV", "local").lower()
PRODUCTION = APP_ENV == "production"
SESSION_SECRET = os.getenv("SESSION_SECRET")
if PRODUCTION and (not SESSION_SECRET or len(SESSION_SECRET) < 32):
    raise RuntimeError("Production requires SESSION_SECRET with at least 32 characters")
SESSION_SECRET = SESSION_SECRET or "local-development-only-session-secret-not-for-deployment"
VERIFICATION_SECRET = os.getenv("VERIFICATION_SECRET", SESSION_SECRET)
ACCOUNT_HASH_SECRET = os.getenv("ACCOUNT_HASH_SECRET", SESSION_SECRET)
if PRODUCTION and (not os.getenv("VERIFICATION_SECRET") or len(VERIFICATION_SECRET) < 32 or VERIFICATION_SECRET == SESSION_SECRET):
    raise RuntimeError("Production requires a distinct VERIFICATION_SECRET with at least 32 characters")
if PRODUCTION and len(ACCOUNT_HASH_SECRET) < 32:
    raise RuntimeError("Production requires ACCOUNT_HASH_SECRET with at least 32 characters")
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8765").rstrip("/")
API_BASE_URL = os.getenv("API_BASE_URL", PUBLIC_BASE_URL).rstrip("/")
COOKIE_DOMAIN = os.getenv("COOKIE_DOMAIN", "").strip() or None
CORS_ALLOWED_ORIGINS = [origin.strip().rstrip("/") for origin in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if origin.strip()]
DESKTOP_ACCOUNT_API_URL = os.getenv("SYNBAI_ACCOUNT_API_URL", "https://api.fxsynbai.eu").rstrip("/")
ADMIN_EMAILS = {email.strip().casefold() for email in os.getenv("ADMIN_EMAILS", "").split(",") if email.strip()}
SOLANA_MERCHANT_WALLET = os.getenv("SOLANA_MERCHANT_WALLET", "").strip()
SOLANA_RPC_URL = os.getenv("SOLANA_RPC_URL", "").strip()
SOLANA_USDC_MINT = os.getenv("SOLANA_USDC_MINT", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v").strip()
SOLANA_PAYMENT_PRICE_SOURCE = "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd"
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()
LAUNCH_DISCOUNT_PERCENT = int(os.getenv("LAUNCH_DISCOUNT_PERCENT", "10"))
LAUNCH_STARTER_ANNUAL_DISCOUNT_PERCENT = int(os.getenv("LAUNCH_STARTER_ANNUAL_DISCOUNT_PERCENT", "21"))
LAUNCH_PRO_MONTHLY_DISCOUNT_PERCENT = int(os.getenv("LAUNCH_PRO_MONTHLY_DISCOUNT_PERCENT", "10"))
LAUNCH_PRO_ANNUAL_DISCOUNT_PERCENT = int(os.getenv("LAUNCH_PRO_ANNUAL_DISCOUNT_PERCENT", "21"))
PERMANENT_DISCOUNT_PERCENT = 10
WINTER_SALE_END = os.getenv("WINTER_SALE_END", "2027-01-07T00:00:00Z")
SECURE_COOKIE = PUBLIC_BASE_URL.startswith("https://")
for directory in (DATA_DIR, UPLOAD_DIR, RESULT_DIR, EXPORT_DIR, MODEL_DIR):
    directory.mkdir(parents=True, exist_ok=True)


class DatabaseConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30, factory=DatabaseConnection)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def persist_run_result(run_id: str, result: dict, statement: str, parameters: tuple) -> None:
    """Commit a run update only after its replacement artifact is ready."""
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("Run ID must be a 32-character lowercase hexadecimal value")
    target = RESULT_DIR / f"{run_id}.json"
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.flush()
            os.fsync(output.fileno())
        # Keep the transaction open while replacing the artifact. If the
        # replacement fails, the database update rolls back with it.
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(statement, parameters)
            if cursor.rowcount != 1:
                raise HTTPException(409, "The run changed before its result could be saved")
            os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


with db() as conn:
    conn.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, dataset TEXT NOT NULL, status TEXT NOT NULL, result_json TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS final_holdout_evaluations (run_id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, dataset_sha256 TEXT NOT NULL, genome_id TEXT NOT NULL, strategy_json TEXT NOT NULL, config_json TEXT NOT NULL, status TEXT NOT NULL, result_json TEXT, error TEXT, created_at TEXT NOT NULL, completed_at TEXT, UNIQUE(owner_email,dataset_sha256))")
    conn.execute("CREATE TABLE IF NOT EXISTS users (email TEXT PRIMARY KEY, password_hash TEXT, verified_at TEXT, trial_started_at TEXT, plan TEXT NOT NULL DEFAULT 'trial', subscription_status TEXT NOT NULL DEFAULT 'inactive', created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS verifications (email TEXT NOT NULL, code_hash TEXT NOT NULL, expires_at TEXT NOT NULL, PRIMARY KEY(email))")
    conn.execute("CREATE TABLE IF NOT EXISTS newsletter_consents (email TEXT PRIMARY KEY, consented_at TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'registration', withdrawn_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS free_license_email_log (email TEXT PRIMARY KEY, sent_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, csrf_hash TEXT NOT NULL, expires_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS desktop_auth_handoffs (token_hash TEXT PRIMARY KEY, email TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS strategies (id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, name TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS export_log (id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, strategy_id TEXT NOT NULL, artifact_hash TEXT NOT NULL, created_at TEXT NOT NULL, plan TEXT NOT NULL, UNIQUE(owner_email, strategy_id, artifact_hash))")
    conn.execute("CREATE TABLE IF NOT EXISTS desktop_export_claims (claim_key TEXT PRIMARY KEY, owner_email TEXT NOT NULL, artifact_hash TEXT NOT NULL, plan TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS mql5_import_log (id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, strategy_id TEXT NOT NULL, plan TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS mql5_import_log_owner_time_idx ON mql5_import_log(owner_email,created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS desktop_export_claims_owner_time_idx ON desktop_export_claims(owner_email,created_at)")
    conn.execute("CREATE TABLE IF NOT EXISTS subscriptions (provider_subscription_id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, plan TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS billing_events (provider_event_id TEXT PRIMARY KEY, received_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS billing_risk_events (risk_event_id TEXT PRIMARY KEY, owner_email TEXT, event_type TEXT NOT NULL, related_object_id TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS feature_usage (id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, feature TEXT NOT NULL, period_key TEXT NOT NULL, reference_key TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(owner_email,feature,reference_key))")
    conn.execute("CREATE INDEX IF NOT EXISTS feature_usage_period_idx ON feature_usage(owner_email,feature,period_key,status)")
    conn.execute("CREATE TABLE IF NOT EXISTS trial_ip_claims (ip_hash TEXT PRIMARY KEY, owner_email TEXT NOT NULL UNIQUE, claimed_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS crypto_invoices (invoice_id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, plan TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, settled_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS affiliate_profiles (owner_email TEXT PRIMARY KEY, affiliate_code TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS affiliate_referrals (customer_email TEXT PRIMARY KEY, affiliate_email TEXT NOT NULL, affiliate_code TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS affiliate_commissions (id TEXT PRIMARY KEY, affiliate_email TEXT NOT NULL, customer_email TEXT NOT NULL, payment_id TEXT NOT NULL UNIQUE, amount_cents INTEGER NOT NULL, commission_cents INTEGER NOT NULL, currency TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS affiliate_withdrawals (id TEXT PRIMARY KEY, affiliate_email TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL, notification_status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS affiliate_credit_ledger (id TEXT PRIMARY KEY, affiliate_email TEXT NOT NULL, event_type TEXT NOT NULL, commission_cents INTEGER NOT NULL DEFAULT 0, credit_cents INTEGER NOT NULL DEFAULT 0, reference_id TEXT, created_at TEXT NOT NULL, UNIQUE(affiliate_email,event_type,reference_id))")
    conn.execute("CREATE TABLE IF NOT EXISTS affiliate_credit_reservations (id TEXT PRIMARY KEY, affiliate_email TEXT NOT NULL, checkout_session_id TEXT UNIQUE, payment_intent_id TEXT, subscription_id TEXT, invoice_id TEXT, amount_cents INTEGER NOT NULL, restored_cents INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS affiliate_credit_transfers (id TEXT PRIMARY KEY, affiliate_email TEXT NOT NULL, stripe_customer_id TEXT NOT NULL, amount_cents INTEGER NOT NULL, status TEXT NOT NULL, stripe_transaction_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS lifetime_checkouts (checkout_session_id TEXT PRIMARY KEY, owner_email TEXT NOT NULL, plan TEXT NOT NULL, status TEXT NOT NULL, credit_reservation_id TEXT, payment_intent_id TEXT, created_at TEXT NOT NULL)")
    credit_reservation_columns={row[1] for row in conn.execute("PRAGMA table_info(affiliate_credit_reservations)")}
    if "payment_intent_id" not in credit_reservation_columns:
        conn.execute("ALTER TABLE affiliate_credit_reservations ADD COLUMN payment_intent_id TEXT")
    if "subscription_id" not in credit_reservation_columns:
        conn.execute("ALTER TABLE affiliate_credit_reservations ADD COLUMN subscription_id TEXT")
    if "invoice_id" not in credit_reservation_columns:
        conn.execute("ALTER TABLE affiliate_credit_reservations ADD COLUMN invoice_id TEXT")
    if "restored_cents" not in credit_reservation_columns:
        conn.execute("ALTER TABLE affiliate_credit_reservations ADD COLUMN restored_cents INTEGER NOT NULL DEFAULT 0")
    lifetime_checkout_columns={row[1] for row in conn.execute("PRAGMA table_info(lifetime_checkouts)")}
    if "payment_intent_id" not in lifetime_checkout_columns:
        conn.execute("ALTER TABLE lifetime_checkouts ADD COLUMN payment_intent_id TEXT")
    conn.execute("CREATE TABLE IF NOT EXISTS upgrade_checkouts (owner_email TEXT PRIMARY KEY, checkout_session_id TEXT NOT NULL, subscription_id TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL)")
    user_columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
    if "subscription_expires_at" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN subscription_expires_at TEXT")
    if "payment_provider" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN payment_provider TEXT NOT NULL DEFAULT ''")
    if "trial_blocked_at" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN trial_blocked_at TEXT")
    if "billing_interval" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN billing_interval TEXT NOT NULL DEFAULT 'monthly'")
    if "stripe_customer_id" not in user_columns:
        conn.execute("ALTER TABLE users ADD COLUMN stripe_customer_id TEXT")
    subscription_columns = {row[1] for row in conn.execute("PRAGMA table_info(subscriptions)")}
    if "billing_interval" not in subscription_columns:
        conn.execute("ALTER TABLE subscriptions ADD COLUMN billing_interval TEXT NOT NULL DEFAULT 'monthly'")
    invoice_columns = {row[1] for row in conn.execute("PRAGMA table_info(crypto_invoices)")}
    if "billing_interval" not in invoice_columns:
        conn.execute("ALTER TABLE crypto_invoices ADD COLUMN billing_interval TEXT NOT NULL DEFAULT 'monthly'")
    if "affiliate_email" not in invoice_columns:
        conn.execute("ALTER TABLE crypto_invoices ADD COLUMN affiliate_email TEXT")
    if "asset" not in invoice_columns:
        conn.execute("ALTER TABLE crypto_invoices ADD COLUMN asset TEXT NOT NULL DEFAULT 'USDC'")
    if "quoted_amount" not in invoice_columns:
        conn.execute("ALTER TABLE crypto_invoices ADD COLUMN quoted_amount TEXT NOT NULL DEFAULT '0'")
    if "reference" not in invoice_columns:
        conn.execute("ALTER TABLE crypto_invoices ADD COLUMN reference TEXT")
    if "expires_at" not in invoice_columns:
        conn.execute("ALTER TABLE crypto_invoices ADD COLUMN expires_at TEXT")
    if "tx_signature" not in invoice_columns:
        conn.execute("ALTER TABLE crypto_invoices ADD COLUMN tx_signature TEXT")
    conn.execute("CREATE TABLE IF NOT EXISTS plan_audit (id TEXT PRIMARY KEY, provider_event_id TEXT NOT NULL, owner_email TEXT NOT NULL, old_plan TEXT, old_status TEXT, new_plan TEXT NOT NULL, new_status TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS mt5_pairings (pair_hash TEXT PRIMARY KEY, owner_email TEXT NOT NULL, expires_at TEXT NOT NULL, consumed_at TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS mt5_links (token_hash TEXT PRIMARY KEY, owner_email TEXT NOT NULL, account_hash TEXT NOT NULL, broker TEXT, server_name TEXT, is_demo INTEGER, terminal_version TEXT, created_at TEXT NOT NULL, last_seen TEXT, revoked_at TEXT)")
    # VIP: partners/influencers granted permanent Lifetime Pro access by an admin, without a Stripe
    # checkout or a 100%-off coupon. Deliberately separate from ADMIN_EMAILS/is_admin -- a VIP member
    # gets full Pro features but never admin endpoints (billing readiness, affiliate payouts, etc.).
    conn.execute("CREATE TABLE IF NOT EXISTS vip_members (email TEXT PRIMARY KEY, added_by TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS mt5_import_jobs (ticket_hash TEXT PRIMARY KEY, owner_email TEXT NOT NULL, link_token_hash TEXT NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, expires_at TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS mt5_import_chunks (ticket_hash TEXT NOT NULL, chunk_index INTEGER NOT NULL, chunk_hash TEXT NOT NULL, payload_json TEXT NOT NULL, PRIMARY KEY(ticket_hash,chunk_index))")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
    if "owner_email" not in columns:
        conn.execute("ALTER TABLE runs ADD COLUMN owner_email TEXT NOT NULL DEFAULT 'local'")
    interrupted = conn.execute("SELECT id FROM runs WHERE status IN ('queued','running','paused')").fetchall()
    for row in interrupted:
        failure = json.dumps({"run_id": row["id"], "status": "failed", "error": "Worker stopped before the run completed; start a new reproducible run.",
                              "progress": {"phase": "failed", "percent": 0, "message": "Worker stopped before completion"}})
        conn.execute("UPDATE runs SET status='failed',result_json=? WHERE id=?", (failure, row["id"]))

RUN_PROGRESS: dict[str, dict] = {}
RUN_CANCEL: dict[str, Event] = {}
RUN_PAUSE: dict[str, Event] = {}
RUN_OOS_RERANK: dict[str, dict] = {}
RUN_OOS_RERANK_LOCK = Lock()
RUN_SEMAPHORE = Semaphore(1)
CANDIDATE_REPORT_CACHE: dict[tuple, dict] = OrderedDict()
CANDIDATE_CACHE_LOCK = Lock()
CANDIDATE_CACHE_LIMIT = 12
# Live Run event stream: bounded per-run buffers of engine events (candidates, stages).
RUN_EVENTS: dict[str, dict] = {}
RUN_EVENTS_LOCK = Lock()
RUN_EVENTS_MAX = 4000
RUN_EVENTS_KEEP_RUNS = 6


def _run_events_open(run_id: str) -> None:
    with RUN_EVENTS_LOCK:
        RUN_EVENTS[run_id] = {"seq": 0, "items": deque(maxlen=RUN_EVENTS_MAX), "closed": False}
        while len(RUN_EVENTS) > RUN_EVENTS_KEEP_RUNS:
            oldest = next(iter(RUN_EVENTS))
            if oldest == run_id:
                break
            RUN_EVENTS.pop(oldest, None)


def _run_events_push(run_id: str, event: dict, *, close: bool = False) -> None:
    with RUN_EVENTS_LOCK:
        buf = RUN_EVENTS.get(run_id)
        if buf is None:
            return
        buf["seq"] += 1
        buf["items"].append({**event, "seq": buf["seq"], "ts": round(time.time(), 3)})
        if close:
            buf["closed"] = True


def _price_overview(frame, is_fraction: float, points: int = 240) -> dict | None:
    """Down-sampled close series of the loaded market data plus the in-sample / unseen split, for the Live Run chart."""
    try:
        closes = frame["close"].to_numpy(dtype=float)
        if len(closes) < 4:
            return None
        step = max(1, len(closes) // points)
        sample = closes[::step]
        out = {"close": [round(float(v), 4) for v in sample if v == v], "is_split": round(float(is_fraction), 4), "bars": int(len(closes))}
        try:
            out["from"] = str(frame.index[0])[:10]
            out["to"] = str(frame.index[-1])[:10]
        except Exception:
            pass
        return out
    except Exception:
        return None


_HEARTBEAT_STATE: dict[str, tuple[float, float]] = {}


def _system_sample(run_id: str) -> dict:
    """Real, local measurements: process CPU share (of one core), system memory load. Nothing simulated."""
    now = time.time()
    cpu_time = time.process_time()
    last = _HEARTBEAT_STATE.get(run_id)
    _HEARTBEAT_STATE[run_id] = (now, cpu_time)
    cpu_pct = None
    if last and now > last[0]:
        cpu_pct = round(max(0.0, min(100.0, (cpu_time - last[1]) / (now - last[0]) * 100.0)), 1)
    mem_pct = None
    if sys.platform == "win32":
        try:
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong), ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = _MemStatus()
            status.dwLength = ctypes.sizeof(_MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                mem_pct = int(status.dwMemoryLoad)
        except Exception:
            mem_pct = None
    try:
        from synbai_nexus.engine import _worker_count
        workers = max(1, int(_worker_count()))
    except Exception:
        workers = 1
    return {"cpu_pct": cpu_pct, "memory_pct": mem_pct, "workers": workers}

def _run_events_since(run_id: str, since: int) -> tuple[list[dict], bool, bool]:
    with RUN_EVENTS_LOCK:
        buf = RUN_EVENTS.get(run_id)
        if buf is None:
            return [], True, False
        return [e for e in buf["items"] if e["seq"] > since], buf["closed"], True
AUTH_ATTEMPTS: dict[str, list[float]] = {}
AUTH_LOCK = Lock()
DESKTOP_REMOTE_SESSIONS: dict[str, dict] = {}
DESKTOP_REMOTE_LOCK = Lock()

app = FastAPI(title="Synbai Nexus Free Forever", version="0.2.2.3", docs_url=None if PRODUCTION else "/api/docs", redoc_url=None)
if CORS_ALLOWED_ORIGINS:
    app.add_middleware(CORSMiddleware, allow_origins=CORS_ALLOWED_ORIGINS, allow_credentials=True,
                       allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                       allow_headers=["Content-Type", "X-CSRF-Token", "X-MT5-Link-Token"])
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="strict", https_only=SECURE_COOKIE)
class PublicAssetFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        # Public asset URLs must not expose app/account HTML shells, especially
        # the desktop research console bundled beside downloadable assets.
        if Path(path).suffix.lower() in {".html", ".htm"}:
            return Response(status_code=404)
        # Starlette normally passes a relative mount path, but some packaged
        # WebView requests arrive with a leading slash. ZIP member names are
        # always relative, so normalize both forms before embedded lookup.
        normalized_path = path.replace("\\", "/").lstrip("/")
        if normalized_path.casefold().startswith("static/"):
            normalized_path = normalized_path[7:]
        safe_parts = tuple(part for part in normalized_path.split("/") if part)
        if not safe_parts or any(part in (".", "..") for part in safe_parts):
            return Response(status_code=404)
        safe_path = "/".join(safe_parts)
        embedded = read_static_asset(safe_path)
        if embedded is not None:
            media_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
            return Response(content=embedded, media_type=media_type, headers={"Cache-Control": "no-store"})
        # Pass only a relative mount path to Starlette's filesystem fallback.
        # A leading slash makes pathlib treat it as an absolute path on Windows.
        response = await super().get_response(safe_path, scope)
        # The desktop app's embedded WebView2 keeps its own HTTP cache across app restarts and relaunches,
        # independent of the exe being rebuilt; without this, a stale cached .js/.html can silently survive a
        # fresh build and reintroduce an already-fixed bug. Static research assets are tiny, so there is no
        # real cost to always revalidating them.
        response.headers["Cache-Control"] = "no-store"
        return response


app.mount("/static", PublicAssetFiles(directory=STATIC_DIR, check_dir=not has_embedded_bundle()), name="static")


def static_page_response(filename: str):
    embedded = read_static_asset(filename)
    if embedded is not None:
        return HTMLResponse(content=embedded.decode("utf-8"))
    return FileResponse(STATIC_DIR / filename)


class RunRequest(BaseModel):
    dataset: str = Field(min_length=3, max_length=200)
    signal_timeframe: str = Field(default="M15", pattern="^(M1|M5|M15|M30|H1|H4)$")
    is_fraction: float = Field(default=0.70, ge=0.5, le=0.85)
    final_holdout_fraction: float = Field(default=0.15, ge=0.10, le=0.30)
    commission_bps: float = Field(default=0, ge=0, le=1000)
    slippage_points: float = Field(default=0, ge=0, le=100000)
    spread_multiplier: float = Field(default=1, ge=0, le=20)
    point_size: float | None = Field(default=None, gt=0, le=1000)
    mc_iterations: int = Field(default=1000, ge=100, le=100000)
    mc_seed: int = Field(default=73021, ge=0, le=2**32-1)
    mc_extra_slippage_points: float = Field(default=0, ge=0, le=100000)
    wfo_folds: int = Field(default=4, ge=2, le=8)
    min_is_trades: int = Field(default=30, ge=10, le=1000)
    max_is_trades: int = Field(default=0, ge=0, le=100000)
    trailing_stop: bool = False
    no_grid: bool = True
    no_martingale: bool = True
    candidate_space: dict = Field(default_factory=dict)
    genetic_islands: int = Field(default=10, ge=1, le=20)
    genetic_population: int = Field(default=75, ge=75, le=150)
    genetic_crossover_rate: float = Field(default=0.70, ge=0.1, le=0.95)
    genetic_generations: int = Field(default=40, ge=1, le=60)
    exit_mode: str = Field(default="signal_reversal", pattern="^(signal_reversal|fixed_sl_tp)$")
    stop_loss_pips: float = Field(default=10.0, ge=0.1, le=10000.0)
    exit_unit_size: float | None = Field(default=None, gt=0, le=100000.0)
    reward_risk: float = Field(default=2.0, ge=0.1, le=100.0)
    take_profit_points: float | None = Field(default=None, gt=0, le=100000.0)
    swap_points: float = Field(default=0.0, ge=-100000.0, le=100000.0)
    swap_free: bool = False
    weekend_off: bool = False
    session_filter: str = Field(default="all", pattern="^(all|(london|new_york|asia)(,(london|new_york|asia)){0,2})$")
    data_timezone: str = Field(default="UTC", pattern="^(UTC|Europe/London|America/New_York|Asia/Tokyo)$")
    skip_friday: bool = False
    skip_monday_open: bool = False
    friday_flat_hour: int | None = Field(default=None, ge=0, le=23)
    swap_triple_weekday: int = Field(default=4, ge=0, le=6)
    sizing_mode: str = Field(default="notional", pattern="^(risk_percent|fixed_lot|notional)$")
    risk_per_trade_pct: float = Field(default=0.5, gt=0, le=10)
    fixed_lot_size: float = Field(default=0.1, gt=0, le=1000)
    account_balance: float = Field(default=10000.0, gt=0, le=1000000000)
    contract_size_oz: float = Field(default=100.0, gt=0, le=1000000)


class FinalHoldoutRequest(BaseModel):
    rank: int = Field(ge=1, le=100)
    genome_id: str = Field(min_length=1, max_length=64)


class CorrelationRequest(BaseModel):
    run_a: str = Field(min_length=10, max_length=64)
    run_b: str = Field(min_length=10, max_length=64)


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=12, max_length=256)
    affiliate_code: str | None = Field(default=None, max_length=32)
    newsletter_consent: bool = False


class VerifyRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    code: str = Field(min_length=6, max_length=12)


class VipAddRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    note: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class DesktopHandoffExchangeRequest(BaseModel):
    ticket: str = Field(min_length=32, max_length=256)


class StrategyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    payload: dict


class Mql5ImportRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    source: str = Field(min_length=1, max_length=48 * 1024)


class PineScriptImportRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=180)
    source: str = Field(min_length=1, max_length=MAX_PINE_SOURCE_BYTES)


class PineScriptEditRequest(BaseModel):
    source: str = Field(min_length=1, max_length=MAX_PINE_SOURCE_BYTES)


class CheckoutRequest(BaseModel):
    plan: str = Field(pattern="^(starter|pro)$")
    interval: str = Field(default="monthly", pattern="^(monthly|annual)$")
    affiliate_code: str | None = Field(default=None, max_length=32)
    use_application_credit: bool = False


class LifetimeCheckoutRequest(BaseModel):
    plan: str = Field(pattern="^(starter|pro)$")
    use_application_credit: bool = False


class AffiliateWithdrawalRequest(BaseModel):
    amount_cents: int = Field(gt=0, le=10_000_000)
    request_id: str = Field(min_length=16, max_length=64, pattern="^[A-Za-z0-9_-]+$")


class AffiliateCreditConvertRequest(BaseModel):
    amount_cents: int = Field(gt=0, le=10_000_000)
    request_id: str = Field(min_length=16, max_length=64, pattern="^[A-Za-z0-9_-]+$")


class AffiliateRenewalCreditRequest(BaseModel):
    amount_cents: int = Field(gt=0, le=10_000_000)
    request_id: str = Field(min_length=16, max_length=64, pattern="^[A-Za-z0-9_-]+$")


class AffiliateWithdrawalResolutionRequest(BaseModel):
    status: str = Field(pattern="^(paid|rejected)$")


class CryptoCheckoutRequest(BaseModel):
    plan: str = Field(pattern="^(starter|pro)$")
    interval: str = Field(default="monthly", pattern="^(monthly|annual)$")
    asset: str = Field(default="USDC", pattern="^(USDC|SOL)$")
    affiliate_code: str | None = Field(default=None, max_length=32)


class CryptoUpgradeRequest(BaseModel):
    asset: str = Field(default="USDC", pattern="^(USDC|SOL)$")


class AffiliateAttributionRequest(BaseModel):
    affiliate_code: str = Field(min_length=4, max_length=32, pattern="^[A-Za-z0-9_-]+$")


class Mt5PairRequest(BaseModel):
    pair_code: str = Field(min_length=8, max_length=32)
    account_login: str = Field(min_length=1, max_length=64)
    broker: str = Field(default="", max_length=120)
    server_name: str = Field(default="", max_length=120)
    is_demo: bool
    terminal_version: str = Field(default="", max_length=80)


class Mt5HeartbeatRequest(BaseModel):
    account_login: str = Field(min_length=1, max_length=64)
    broker: str = Field(default="", max_length=120)
    server_name: str = Field(default="", max_length=120)
    is_demo: bool
    terminal_version: str = Field(default="", max_length=80)


class ExportRequest(BaseModel):
    strategy_id: str = Field(min_length=10, max_length=64)
    risk_percent: float = Field(ge=0.1, le=2.0)
    stop_loss_points: int = Field(ge=1, le=1_000_000)
    reward_risk: float = Field(ge=0.5, le=10)
    max_spread_points: int = Field(ge=1, le=1_000_000)
    trailing_stop_enabled: bool = True
    trailing_stop_points: int = Field(default=500, ge=1, le=1_000_000)


class PineScriptExportRequest(BaseModel):
    strategy_id: str = Field(min_length=10, max_length=64)


class DesktopExportClaimRequest(BaseModel):
    claim_id: str = Field(min_length=32, max_length=64, pattern="^[A-Fa-f0-9]+$")
    artifact_hash: str = Field(min_length=64, max_length=64, pattern="^[A-Fa-f0-9]{64}$")


class Mt5ImportRequest(BaseModel):
    account_hash: str = Field(min_length=8, max_length=64)
    symbol: str = Field(min_length=1, max_length=32, pattern="^[A-Za-z0-9._-]+$")
    timeframe: str = Field(pattern="^(M1|M5|M15|M30|H1)$")
    start_time: str = Field(min_length=16, max_length=32)
    end_time: str = Field(min_length=16, max_length=32)


class Mt5AutoHistoryRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32, pattern="^[A-Za-z0-9._-]+$")
    timeframe: str = Field(default="M1", pattern="^(M1|M5|M15|M30|H1)$")
    years: int = Field(default=5, ge=1, le=20)


class Mt5ImportChunk(BaseModel):
    ticket: str = Field(min_length=12, max_length=32)
    chunk_index: int = Field(ge=0, le=10000)
    complete: bool = False
    bars: list[dict] = Field(min_length=1, max_length=1000)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().strftime("%Y-%m-%dT%H:%M:%SZ")


def pw_hash(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def pw_verify(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        algo, salt, expected = encoded.split("$", 2)
        return algo == "scrypt" and hmac.compare_digest(pw_hash(password, bytes.fromhex(salt)).split("$")[-1], expected)
    except (ValueError, TypeError):
        return False


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def account_id_hash(account_login: str) -> str:
    # Account identifiers are often numeric and low-entropy; use a keyed digest so a DB leak
    # does not permit practical offline enumeration of terminal logins.
    return hmac.new(ACCOUNT_HASH_SECRET.encode("utf-8"), account_login.encode("utf-8"), hashlib.sha256).hexdigest()[:20]


def enforce_rate_limit(key: str, limit: int, window_seconds: int):
    now = time.time()
    with AUTH_LOCK:
        if len(AUTH_ATTEMPTS) >= 10000:
            for old_key, old_events in list(AUTH_ATTEMPTS.items()):
                fresh = [t for t in old_events if now - t < window_seconds]
                if fresh:
                    AUTH_ATTEMPTS[old_key] = fresh
                else:
                    AUTH_ATTEMPTS.pop(old_key, None)
        events = [t for t in AUTH_ATTEMPTS.get(key, []) if now - t < window_seconds]
        if len(events) >= limit:
            raise HTTPException(429, "Too many attempts. Wait and try again.")
        events.append(now)
        AUTH_ATTEMPTS[key] = events


def send_verification(email: str, code: str):
    host = os.getenv("SMTP_HOST")
    if not host:
        if PRODUCTION:
            raise HTTPException(503, "Email verification is unavailable until SMTP is configured")
        return
    msg = EmailMessage()
    msg["Subject"] = "Verify your SYNBAI Nexus account"
    msg["From"] = os.getenv("SMTP_FROM", "no-reply@fxsynbai.eu")
    msg["To"] = email
    msg.set_content(f"Your SYNBAI Nexus verification code is {code}. It expires in 15 minutes.")
    port = int(os.getenv("SMTP_PORT", "587"))
    security = os.getenv("SMTP_SECURITY", "starttls").lower()
    if security == "ssl":
        smtp_connection = smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context())
    else:
        smtp_connection = smtplib.SMTP(host, port, timeout=15)
    with smtp_connection as smtp:
        if security != "ssl":
            smtp.starttls(context=ssl.create_default_context())
        user = os.getenv("SMTP_USER")
        if user:
            smtp.login(user, os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(msg)


def send_free_license(email: str):
    host = os.getenv("SMTP_HOST")
    if not host:
        return
    with db() as conn:
        if conn.execute("SELECT 1 FROM free_license_email_log WHERE email=?", (email,)).fetchone():
            return
    msg = EmailMessage()
    msg["Subject"] = "Your SYNBAI Nexus Free Forever license is active"
    msg["From"] = os.getenv("SMTP_FROM", "no-reply@fxsynbai.eu")
    msg["To"] = email
    msg.set_content("Your email is verified and your SYNBAI Nexus Free Forever license is active. Sign in with this email address in the app to use your account. Newsletter messages are sent only if you separately opted in; you can unsubscribe from any newsletter message.")
    port = int(os.getenv("SMTP_PORT", "587"))
    security = os.getenv("SMTP_SECURITY", "starttls").lower()
    smtp_connection = (smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context())
                       if security == "ssl" else smtplib.SMTP(host, port, timeout=15))
    with smtp_connection as smtp:
        if security != "ssl":
            smtp.starttls(context=ssl.create_default_context())
        user = os.getenv("SMTP_USER")
        if user:
            smtp.login(user, os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(msg)
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO free_license_email_log(email,sent_at) VALUES(?,?)", (email, iso_now()))


def _trial_ip_hash(ip: str) -> str:
    """Retained for compatibility with existing privacy-preserving trial records."""
    secret = os.getenv("TRIAL_IP_HASH_SECRET") or ACCOUNT_HASH_SECRET
    return hmac.new(secret.encode("utf-8"), ip.encode("utf-8"), hashlib.sha256).hexdigest()


def _start_trial(email: str, ip: str | None = None) -> bool:
    now = iso_now()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        user = conn.execute("SELECT trial_started_at,subscription_status,plan,verified_at FROM users WHERE email=?", (email,)).fetchone()
        if not user or not user["verified_at"] or user["trial_started_at"] or (user["subscription_status"] == "active" and user["plan"] in ("starter", "pro")):
            return False
        updated = conn.execute("UPDATE users SET trial_started_at=?,trial_blocked_at=NULL WHERE email=? AND trial_started_at IS NULL", (now, email))
        return updated.rowcount == 1


def _affiliate_email_for_code(conn: sqlite3.Connection, affiliate_code: str | None) -> str | None:
    if not affiliate_code:
        return None
    row = conn.execute("SELECT owner_email FROM affiliate_profiles WHERE affiliate_code=?", (affiliate_code.strip().upper(),)).fetchone()
    return str(row["owner_email"]) if row else None


def _attach_referral(conn: sqlite3.Connection, customer_email: str, affiliate_code: str | None) -> str | None:
    if not affiliate_code:
        existing = conn.execute("SELECT affiliate_email FROM affiliate_referrals WHERE customer_email=?", (customer_email,)).fetchone()
        return str(existing["affiliate_email"]) if existing else None
    affiliate_email = _affiliate_email_for_code(conn, affiliate_code)
    if not affiliate_email or affiliate_email == customer_email:
        return None
    conn.execute("INSERT OR IGNORE INTO affiliate_referrals(customer_email,affiliate_email,affiliate_code,created_at) VALUES(?,?,?,?)",
                 (customer_email, affiliate_email, affiliate_code.strip().upper(), iso_now()))
    row = conn.execute("SELECT affiliate_email FROM affiliate_referrals WHERE customer_email=?", (customer_email,)).fetchone()
    return str(row["affiliate_email"]) if row else None


def _stripe_client():
    secret = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not secret:
        raise HTTPException(503, "Stripe billing is not configured")
    if PRODUCTION and not secret.startswith(("sk_live_", "rk_live_")):
        raise HTTPException(503, "Production billing requires a live-mode Stripe API key")
    try:
        from stripe import StripeClient
    except ImportError as exc:
        raise HTTPException(503, "Install the Stripe Python SDK to enable billing") from exc
    return StripeClient(secret)


def _stripe_value(obj, key: str, default=None):
    """Read fields from both Stripe SDK resources and webhook dictionaries."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _stripe_customer_id(client, email: str) -> str:
    with db() as conn:
        user = conn.execute("SELECT stripe_customer_id FROM users WHERE email=?", (email,)).fetchone()
    if not user:
        raise HTTPException(401, "User not found")
    customer_id = str(user["stripe_customer_id"] or "")
    if customer_id:
        import stripe
        try:
            customer = client.v1.customers.retrieve(customer_id)
            if not _stripe_value(customer, "deleted", False):
                return customer_id
        except stripe.InvalidRequestError as exc:
            # Replace only missing/deleted customers; surface permission and
            # network errors instead of silently creating duplicate customers.
            if getattr(exc, "code", None) not in ("resource_missing", "customer_deleted"):
                raise
    account_key = hashlib.sha256(email.lower().encode("utf-8")).hexdigest()[:32]
    customer = client.v1.customers.create(
        {"email": email, "metadata": {"synbai_account": account_key}},
        {"idempotency_key": "sn-customer-" + account_key},
    )
    customer_id = str(customer.id)
    with db() as conn:
        conn.execute("UPDATE users SET stripe_customer_id=? WHERE email=?", (customer_id, email))
    return customer_id


def _stripe_integration_identifier() -> str:
    suffix = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(8))
    return "synbai-nexus-" + suffix


def _stripe_customer_ref(value) -> str:
    if not isinstance(value, (str, int, float, type(None))):
        return str(_stripe_value(value, "id", "") or "")
    return str(value or "")


def _stripe_related_subscription_id(client, event_type: str, obj) -> str:
    charge_ref = obj.get("charge") if event_type in ("charge.dispute.created", "radar.early_fraud_warning.created") else obj
    charge_id = _stripe_customer_ref(charge_ref)
    if not charge_id:
        return ""
    charge = client.v1.charges.retrieve(charge_id, {"expand": ["invoice.subscription"]})
    invoice = _stripe_value(charge, "invoice")
    if not invoice:
        return ""
    if isinstance(invoice, str):
        invoice = client.v1.invoices.retrieve(str(invoice), {"expand": ["subscription"]})
    return _stripe_customer_ref(_stripe_value(invoice, "subscription"))


def _stripe_permanent_coupon(client, percentage: int, coupon_id: str, name: str):
    import stripe
    try:
        coupon = client.v1.coupons.retrieve(coupon_id)
    except stripe.InvalidRequestError as exc:
        if getattr(exc, "code", None) != "resource_missing":
            raise
        coupon = client.v1.coupons.create({"id": coupon_id, "percent_off": percentage, "duration": "forever", "name": name})
    if (not _stripe_value(coupon, "valid", True)
            or _stripe_value(coupon, "percent_off") != percentage
            or _stripe_value(coupon, "duration") != "forever"):
        raise HTTPException(503, f"Stripe coupon {coupon_id} must be a valid permanent {percentage}% coupon")
    return coupon_id


def _billing_discount_percent(plan: str = "starter", interval: str = "monthly") -> int:
    if iso_now() >= WINTER_SALE_END:
        return PERMANENT_DISCOUNT_PERCENT
    if interval == "annual":
        return LAUNCH_PRO_ANNUAL_DISCOUNT_PERCENT if plan == "pro" else LAUNCH_STARTER_ANNUAL_DISCOUNT_PERCENT
    if plan == "pro":
        return LAUNCH_PRO_MONTHLY_DISCOUNT_PERCENT
    return LAUNCH_DISCOUNT_PERCENT


def _stripe_checkout_discounts(client, plan: str, interval: str, include_affiliate: bool) -> list[dict]:
    percentage = _billing_discount_percent(plan, interval)
    coupon_id = _stripe_permanent_coupon(client, percentage, f"synbai_plan_{percentage}_forever",
                                         f"SYNBAI subscription · {percentage}% permanent price")
    discounts = [{"coupon": coupon_id}]
    if include_affiliate:
        affiliate_coupon = _stripe_permanent_coupon(client, 10, "synbai_referral_10_forever",
                                                    "SYNBAI referral member · 10% recurring")
        discounts.append({"coupon": affiliate_coupon})
    return discounts


@app.get("/api/billing/pricing")
def billing_pricing():
    return {"currency": "EUR", "free_forever": True, "plans": {"free": {"price": 0, "interval": "forever"}},
            "features": ["strategy research", "Monte Carlo", "Pearson", "MQL5 export", "Pine Script export", "trailing stop"]}


def _record_affiliate_commission(conn: sqlite3.Connection, affiliate_email: str | None, customer_email: str,
                                 payment_id: str, amount_cents: int, currency: str = "usd"):
    if not affiliate_email or amount_cents <= 0:
        return
    commission = int(round(amount_cents * 0.20))
    if commission <= 0:
        return
    conn.execute("INSERT OR IGNORE INTO affiliate_commissions(id,affiliate_email,customer_email,payment_id,amount_cents,commission_cents,currency,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                 (uuid.uuid4().hex, affiliate_email, customer_email, payment_id, amount_cents,
                  commission, currency.lower(), "earned", iso_now()))


def _affiliate_reward_balances(conn: sqlite3.Connection, affiliate_email: str) -> dict[str, int]:
    earned = int(conn.execute("SELECT COALESCE(SUM(commission_cents),0) FROM affiliate_commissions WHERE affiliate_email=?", (affiliate_email,)).fetchone()[0])
    reserved_cash = int(conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM affiliate_withdrawals WHERE affiliate_email=? AND status IN ('pending','approved','paid')", (affiliate_email,)).fetchone()[0])
    converted_cash = int(conn.execute("SELECT COALESCE(SUM(commission_cents),0) FROM affiliate_credit_ledger WHERE affiliate_email=? AND event_type='convert'", (affiliate_email,)).fetchone()[0])
    credit = int(conn.execute("SELECT COALESCE(SUM(credit_cents),0) FROM affiliate_credit_ledger WHERE affiliate_email=?", (affiliate_email,)).fetchone()[0])
    active_reservations = int(conn.execute("SELECT COALESCE(SUM(amount_cents),0) FROM affiliate_credit_reservations WHERE affiliate_email=? AND status='reserved' AND created_at>=?", (affiliate_email, (utc_now()-timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ"))).fetchone()[0])
    return {"earned_cents": earned, "available_commission_cents": max(0, earned-reserved_cash-converted_cash),
            "application_credit_cents": max(0, credit), "reserved_application_credit_cents": active_reservations}


def _notify_affiliate_withdrawal(affiliate_email: str, request_id: str, amount_cents: int) -> None:
    host = os.getenv("SMTP_HOST")
    recipients = [x.strip() for x in (os.getenv("AFFILIATE_PAYOUT_EMAIL", "") or ",".join(sorted(ADMIN_EMAILS))).split(",") if x.strip()]
    if not host or not recipients:
        raise HTTPException(503, "Affiliate payout email is not configured on the server")
    msg = EmailMessage()
    msg["Subject"] = f"SYNBAI affiliate withdrawal request {request_id[:12]}"
    msg["From"] = os.getenv("SMTP_FROM", "no-reply@fxsynbai.eu")
    msg["To"] = ", ".join(recipients)
    msg.set_content(f"An affiliate requested a manual credit withdrawal.\n\nRequest ID: {request_id}\nAffiliate: {affiliate_email}\nAmount: ${amount_cents / 100:.2f} USD\n\nVerify successful referred customer payments and refunds in the admin records before processing.")
    port = int(os.getenv("SMTP_PORT", "587"))
    security = os.getenv("SMTP_SECURITY", "starttls").lower()
    smtp_connection = (smtplib.SMTP_SSL(host, port, timeout=15, context=ssl.create_default_context())
                       if security == "ssl" else smtplib.SMTP(host, port, timeout=15))
    with smtp_connection as smtp:
        if security != "ssl":
            smtp.starttls(context=ssl.create_default_context())
        user = os.getenv("SMTP_USER")
        if user:
            smtp.login(user, os.getenv("SMTP_PASSWORD", ""))
        smtp.send_message(msg)


def _application_credit_coupon(client, reservation_id: str, amount_cents: int) -> str:
    coupon_id = "sn_app_credit_" + reservation_id[:24]
    client.v1.coupons.create({"id": coupon_id, "amount_off": amount_cents, "currency": "usd",
                              "duration": "once", "name": "SYNBAI application credit"},
                             {"idempotency_key": "sn-app-credit-" + reservation_id})
    return coupon_id


def _reserve_application_credit(conn: sqlite3.Connection, affiliate_email: str, maximum_cents: int) -> tuple[str, int]:
    conn.execute("BEGIN IMMEDIATE")
    balances = _affiliate_reward_balances(conn, affiliate_email)
    amount = min(maximum_cents, max(0, balances["application_credit_cents"]-balances["reserved_application_credit_cents"]))
    if amount <= 0:
        return "", 0
    reservation_id = uuid.uuid4().hex
    now = iso_now()
    conn.execute("INSERT INTO affiliate_credit_reservations(id,affiliate_email,amount_cents,status,created_at,updated_at) VALUES(?,?,?,'reserved',?,?)",
                 (reservation_id, affiliate_email, amount, now, now))
    return reservation_id, amount


def _consume_application_credit_reservation(conn: sqlite3.Connection, session_id: str, owner_email: str) -> int:
    reservation=conn.execute("SELECT id,amount_cents,status FROM affiliate_credit_reservations WHERE checkout_session_id=? AND affiliate_email=?",(session_id,owner_email)).fetchone()
    if not reservation or reservation["status"]!="reserved":
        return 0
    conn.execute("INSERT OR IGNORE INTO affiliate_credit_ledger(id,affiliate_email,event_type,commission_cents,credit_cents,reference_id,created_at) VALUES(?,?,'redeem',0,?,?,?)",
                 (uuid.uuid4().hex,owner_email,-int(reservation["amount_cents"]),session_id,iso_now()))
    conn.execute("UPDATE affiliate_credit_reservations SET status='consumed',updated_at=? WHERE id=? AND status='reserved'",(iso_now(),reservation["id"]))
    return int(reservation["amount_cents"])


def _record_affiliate_refund(conn: sqlite3.Connection, invoice_id: str | None, refunds, currency: str = "usd") -> int:
    if not invoice_id:
        return 0
    original = conn.execute("SELECT affiliate_email,customer_email FROM affiliate_commissions WHERE payment_id=?", ("stripe:" + invoice_id,)).fetchone()
    if not original:
        return 0
    inserted = 0
    for refund in refunds or []:
        refund_id = str(refund.get("id") or "")
        amount_cents = int(refund.get("amount") or 0)
        if not refund_id or amount_cents <= 0:
            continue
        amount = min(amount_cents, 2**31 - 1)
        commission = int(round(amount * 0.20))
        cursor = conn.execute("INSERT OR IGNORE INTO affiliate_commissions(id,affiliate_email,customer_email,payment_id,amount_cents,commission_cents,currency,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                              (uuid.uuid4().hex, original["affiliate_email"], original["customer_email"],
                               "stripe_refund:" + refund_id, -amount, -commission, currency.lower(), "adjustment", iso_now()))
        inserted += cursor.rowcount
    return inserted


def _record_lifetime_refund(conn: sqlite3.Connection, payment_intent_id: str, refunds, charge_amount: int, currency: str="usd", invoice_id: str="", provider_event_id: str="") -> None:
    life=conn.execute("SELECT checkout_session_id,owner_email,status FROM lifetime_checkouts WHERE payment_intent_id=?",(payment_intent_id,)).fetchone() if payment_intent_id else None
    original=conn.execute("SELECT affiliate_email,customer_email,amount_cents FROM affiliate_commissions WHERE payment_id=?",("stripe:checkout:"+life["checkout_session_id"],)).fetchone() if life else None
    for refund in refunds or []:
        refund_id=str(refund.get("id") or "")
        amount=int(refund.get("amount") or 0)
        if original and refund_id and amount>0:
            conn.execute("INSERT OR IGNORE INTO affiliate_commissions(id,affiliate_email,customer_email,payment_id,amount_cents,commission_cents,currency,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                         (uuid.uuid4().hex,original["affiliate_email"],original["customer_email"],"stripe_refund:"+refund_id,-amount,-int(round(amount*.20)),currency.lower(),"adjustment",iso_now()))
    reservation=conn.execute("SELECT id,affiliate_email,amount_cents,restored_cents,status FROM affiliate_credit_reservations WHERE (?<>'' AND payment_intent_id=?) OR (?<>'' AND invoice_id=?) ORDER BY created_at DESC LIMIT 1",(payment_intent_id,payment_intent_id,invoice_id,invoice_id)).fetchone()
    total_refunded=sum(int(item.get("amount") or 0) for item in (refunds or []))
    if reservation and reservation["status"]=="consumed" and charge_amount>0:
        target=min(int(reservation["amount_cents"]),int(round(int(reservation["amount_cents"])*min(total_refunded,charge_amount)/charge_amount)))
        delta=target-int(reservation["restored_cents"])
        if delta>0:
            last_refund=str((refunds or [{}])[-1].get("id") or uuid.uuid4().hex)
            conn.execute("INSERT OR IGNORE INTO affiliate_credit_ledger(id,affiliate_email,event_type,commission_cents,credit_cents,reference_id,created_at) VALUES(?,?,'restore',0,?,?,?)",
                         (uuid.uuid4().hex,reservation["affiliate_email"],delta,"stripe_refund:"+last_refund,iso_now()))
            conn.execute("UPDATE affiliate_credit_reservations SET restored_cents=?,updated_at=? WHERE id=?",(target,iso_now(),reservation["id"]))
    if life and life["status"]=="paid" and charge_amount>0 and total_refunded>=charge_amount:
        current=conn.execute("SELECT plan,subscription_status,billing_interval FROM users WHERE email=?",(life["owner_email"],)).fetchone()
        if current and current["billing_interval"]=="lifetime":
            conn.execute("UPDATE lifetime_checkouts SET status='refunded' WHERE checkout_session_id=? AND status='paid'",(life["checkout_session_id"],))
            conn.execute("UPDATE users SET plan='trial',subscription_status='inactive',billing_interval='monthly',subscription_expires_at=NULL WHERE email=? AND billing_interval='lifetime'",(life["owner_email"],))
            conn.execute("INSERT OR IGNORE INTO plan_audit(id,provider_event_id,owner_email,old_plan,old_status,new_plan,new_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                         (uuid.uuid4().hex,provider_event_id or "stripe_full_refund:"+life["checkout_session_id"],life["owner_email"],current["plan"],current["subscription_status"],"trial","refunded",iso_now()))


def create_session(email: str, response: Response, request: Request | None = None):
    token = secrets.token_urlsafe(36)
    csrf = secrets.token_urlsafe(24)
    expiry = (utc_now() + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db() as conn:
        conn.execute("INSERT INTO sessions(token_hash,email,csrf_hash,expires_at) VALUES(?,?,?,?)",
                     (token_hash(token), email, token_hash(csrf), expiry))
        user = conn.execute("SELECT verified_at,trial_started_at FROM users WHERE email=?", (email,)).fetchone()
    if user and user["verified_at"]:
        with db() as conn:
            conn.execute("UPDATE users SET plan='free',subscription_status='active' WHERE email=? AND NOT (subscription_status='active' AND plan IN ('starter','pro'))", (email,))
    cookie_options = {"secure": SECURE_COOKIE, "samesite": "strict", "max_age": 30 * 86400, "path": "/"}
    if COOKIE_DOMAIN:
        cookie_options["domain"] = COOKIE_DOMAIN
    response.set_cookie("sn_session", token, httponly=True, **cookie_options)
    response.set_cookie("sn_csrf", csrf, httponly=False, **cookie_options)
    return token, csrf


def _desktop_mode() -> bool:
    return os.getenv("SYNBAI_DESKTOP") == "1"


def _desktop_remote_request(path: str, *, payload: dict | None = None, cookie: str = "", csrf: str = "", method: str | None = None) -> tuple[dict, str]:
    """Talk to the account authority over TLS; the desktop never authenticates against its local DB."""
    parsed = urllib.parse.urlsplit(DESKTOP_ACCOUNT_API_URL)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(503, "The secure SYNBAI account service is not configured")
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json", "User-Agent": "SYNBAI-Nexus-Desktop"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    if csrf:
        headers["X-CSRF-Token"] = csrf
    request = urllib.request.Request(DESKTOP_ACCOUNT_API_URL + path, data=body, headers=headers,
                                     method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            result = json.loads(response.read().decode("utf-8"))
            set_cookies = response.headers.get_all("Set-Cookie") or []
    except urllib.error.HTTPError as exc:
        try:
            result = json.loads(exc.read().decode("utf-8"))
        except Exception:
            result = {}
        detail = result.get("detail") or "Account verification failed"
        raise HTTPException(exc.code, str(detail)) from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise HTTPException(503, "SYNBAI account service is unreachable. Connect to the internet and try again.") from exc
    parsed_cookies = {}
    for value in set_cookies:
        cookie_parser = __import__("http.cookies", fromlist=["SimpleCookie"]).SimpleCookie()
        cookie_parser.load(value)
        for name in ("sn_session", "sn_csrf"):
            if name in cookie_parser:
                parsed_cookies[name] = cookie_parser[name].value
    return result, "; ".join(f"{name}={value}" for name, value in parsed_cookies.items())


def _desktop_proxy_session_request(request: Request, path: str, payload: dict | None = None, method: str | None = None) -> dict:
    """Forward desktop portfolio/account mutations so quotas are enforced by Oracle."""
    session = getattr(request.state, "desktop_session", None)
    if not session:
        raise HTTPException(401, "Sign in again to verify your SYNBAI account online")
    cookie = session["remote_cookie"]
    csrf = ""
    cookie_parser = __import__("http.cookies", fromlist=["SimpleCookie"]).SimpleCookie()
    cookie_parser.load(cookie)
    if "sn_csrf" in cookie_parser:
        csrf = cookie_parser["sn_csrf"].value
    result, _ = _desktop_remote_request(path, payload=payload, cookie=cookie, csrf=csrf, method=method)
    return result


def _sync_desktop_account(email: str, remote: dict, password: str | None = None) -> None:
    """Record the account status Oracle confirmed so the desktop can keep running on it offline.

    This runs once, at the moment of a successful online login or activation. After that,
    _validate_desktop_remote_session reads this same local row on every request instead of
    calling Oracle again: free-trial and subscription access is timed entirely from these
    locally-stored anchors (trial_started_at / subscription_expires_at), and a lifetime plan
    (billing_interval='lifetime') is never re-checked once paid and activated.
    """
    plan = str(remote.get("plan", "expired"))
    status = str(remote.get("status", "expired"))
    billing_interval = str(remote.get("billing_interval") or "monthly")
    now = utc_now()
    trial_days = remote.get("trial_days_remaining")
    trial_started = None
    if status == "trial" and isinstance(trial_days, (int, float)):
        trial_started = (now - timedelta(days=max(0, 15 - int(trial_days)))).strftime("%Y-%m-%dT%H:%M:%SZ")
    subscription_status = "active" if status == "active" and plan in ("starter", "pro") else status
    # Lifetime access never expires locally: no expiry timestamp is stored for it, and
    # entitlement() already treats a NULL subscription_expires_at as never-expiring.
    expires_at = None if billing_interval == "lifetime" else remote.get("access_expires_at")
    password_hash = pw_hash(password) if password else None
    with db() as conn:
        conn.execute("INSERT INTO users(email,verified_at,trial_started_at,plan,subscription_status,subscription_expires_at,billing_interval,password_hash,created_at) "
                     "VALUES(?,?,?,?,?,?,?,?,?) "
                     "ON CONFLICT(email) DO UPDATE SET verified_at=COALESCE(users.verified_at,excluded.verified_at), "
                     "trial_started_at=COALESCE(users.trial_started_at,excluded.trial_started_at), plan=excluded.plan, "
                     "subscription_status=excluded.subscription_status, subscription_expires_at=excluded.subscription_expires_at, "
                     "billing_interval=excluded.billing_interval, "
                     "password_hash=COALESCE(excluded.password_hash, users.password_hash)",
                     (email, iso_now(), trial_started, plan if plan in ("starter", "pro") else "trial", subscription_status,
                      expires_at, billing_interval, password_hash, iso_now()))


def _offline_desktop_entitlement(email: str) -> dict | None:
    """The local equivalent of Oracle's /api/auth/me entitlement, computed from the last
    successful online sync (see _sync_desktop_account). Returns None if this account has
    never been confirmed online on this machine, in which case internet is still required."""
    with db() as conn:
        row = conn.execute("SELECT 1 FROM users WHERE email=? AND trial_started_at IS NOT NULL "
                           "OR (email=? AND subscription_status='active')", (email, email)).fetchone()
    if not row:
        return None
    return entitlement(email)


def _validate_desktop_remote_session(request: Request) -> str:
    token = request.cookies.get("sn_session")
    # Some embedded WebView2 profiles do not retain localhost cookies reliably.
    # The desktop client keeps this short-lived process session token in memory
    # and sends it as a bearer token; hosted browser sessions remain cookie-only.
    if not token and _desktop_mode():
        authorization = request.headers.get("authorization", "")
        scheme, _, bearer = authorization.partition(" ")
        if scheme.casefold() == "bearer" and bearer.strip():
            token = bearer.strip()
    if not token:
        raise HTTPException(401, "Sign in with your SYNBAI account to continue")
    session_key = token_hash(token)
    with DESKTOP_REMOTE_LOCK:
        session = DESKTOP_REMOTE_SESSIONS.get(session_key)
    if not session:
        raise HTTPException(401, "Sign in again to verify your SYNBAI account online")
    if request.method not in ("GET", "HEAD", "OPTIONS") and not request.url.path.startswith("/api/auth/"):
        csrf = request.headers.get("x-csrf-token") or ""
        if not csrf or not hmac.compare_digest(token_hash(csrf), session["csrf_hash"]):
            raise HTTPException(403, "CSRF validation failed")
    # Access is timed locally from here on: no per-request call to Oracle. The one online
    # check already happened at login/activation (_sync_desktop_account persisted the trial
    # start date or the subscription/lifetime status into the local database then); every
    # request after that just reads the clock against that local record, so the app keeps
    # working fully offline and a slow/unreachable server can no longer force a logout.
    email = session["email"]
    local_entitlement = entitlement(email)
    request.state.desktop_account = {"email": email, "role": "admin" if is_admin(email) else "user",
                                     "entitlement": local_entitlement}
    request.state.desktop_session = session
    active_access = local_entitlement.get("status") in ("trial", "active", "free") or is_admin(email)
    if not active_access and request.url.path not in ("/api/auth/me", "/api/auth/desktop-handoff"):
        raise HTTPException(403, "Your SYNBAI free trial or subscription has ended. Renew your plan on fxsynbai.eu to continue.")
    return email


def current_user(request: Request) -> str:
    if _desktop_mode():
        return _validate_desktop_remote_session(request)
    if not PRODUCTION:
        return "local"
    token = request.cookies.get("sn_session")
    if not token:
        raise HTTPException(401, "Sign in is required")
    with db() as conn:
        row = conn.execute("SELECT s.email,s.csrf_hash,s.expires_at,u.verified_at FROM sessions s JOIN users u ON u.email=s.email WHERE s.token_hash=?",
                           (token_hash(token),)).fetchone()
    if not row or not row["verified_at"] or row["expires_at"] < iso_now():
        raise HTTPException(401, "Session expired or account not verified")
    if request.method not in ("GET", "HEAD", "OPTIONS") and not request.url.path.startswith("/api/auth/"):
        csrf = request.headers.get("x-csrf-token") or ""
        if not csrf or not hmac.compare_digest(token_hash(csrf), row["csrf_hash"]):
            raise HTTPException(403, "CSRF validation failed")
    return row["email"]


def is_admin(email: str) -> bool:
    return email.strip().casefold() in ADMIN_EMAILS


def is_vip(email: str) -> bool:
    with db() as conn:
        return conn.execute("SELECT 1 FROM vip_members WHERE email=?", (email.strip().casefold(),)).fetchone() is not None


@app.get("/api/admin/vip")
def admin_list_vip(request: Request):
    """List VIP (partner/influencer) accounts -- permanent Lifetime Pro access, granted without a
    Stripe checkout or a 100%-off coupon. Deliberately separate from the ADMIN_EMAILS/is_admin group:
    a VIP member never gets admin endpoints, only full Pro features."""
    email = current_user(request)
    if not is_admin(email):
        raise HTTPException(403, "Administrator access is required")
    with db() as conn:
        rows = conn.execute("SELECT email,added_by,note,created_at FROM vip_members ORDER BY created_at DESC").fetchall()
    return {"members": [dict(r) for r in rows]}


@app.post("/api/admin/vip")
def admin_add_vip(payload: VipAddRequest, request: Request):
    email = current_user(request)
    if not is_admin(email):
        raise HTTPException(403, "Administrator access is required")
    target = payload.email.strip().casefold()
    if target in ADMIN_EMAILS:
        raise HTTPException(400, "This email is already an admin account; VIP is a separate group and is not needed")
    with db() as conn:
        conn.execute("INSERT INTO vip_members(email,added_by,note,created_at) VALUES(?,?,?,?) ON CONFLICT(email) DO UPDATE SET note=excluded.note",
                     (target, email, payload.note, iso_now()))
    return {"added": target}


@app.delete("/api/admin/vip/{member_email}")
def admin_remove_vip(member_email: str, request: Request):
    email = current_user(request)
    if not is_admin(email):
        raise HTTPException(403, "Administrator access is required")
    with db() as conn:
        cursor = conn.execute("DELETE FROM vip_members WHERE email=?", (member_email.strip().casefold(),))
    if not cursor.rowcount:
        raise HTTPException(404, "That email is not on the VIP list")
    return {"removed": member_email.strip().casefold()}


@app.get("/api/admin/billing/readiness")
def billing_readiness(request: Request):
    """Report launch blockers without returning payment credentials or price IDs."""
    email = current_user(request)
    if not is_admin(email):
        raise HTTPException(403, "Administrator access is required")

    secret = os.getenv("STRIPE_SECRET_KEY", "").strip()
    mode = "live" if secret.startswith(("sk_live_", "rk_live_")) else (
        "test" if secret.startswith(("sk_test_", "rk_test_")) else "missing_or_invalid"
    )
    webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
    specs = {
        "starter_monthly": ("STRIPE_PRICE_STARTER_MONTHLY", 2000, "month", True),
        "pro_monthly": ("STRIPE_PRICE_PRO_MONTHLY", 4000, "month", True),
        "starter_annual": ("STRIPE_PRICE_STARTER_ANNUAL", 24000, "year", True),
        "pro_annual": ("STRIPE_PRICE_PRO_ANNUAL", 48000, "year", True),
        "starter_to_pro_upgrade": ("STRIPE_PRICE_UPGRADE_STARTER_PRO", 1700, None, False),
    }
    lifetime_specs={"starter_lifetime":("STRIPE_PRICE_STARTER_LIFETIME",29900),"pro_lifetime":("STRIPE_PRICE_PRO_LIFETIME",49900)}
    prices = {name: {"configured": bool(os.getenv(env_name, "").strip()), "valid": None}
              for name, (env_name, _, _, _) in specs.items()}
    lifetime_prices={name:{"configured":bool(os.getenv(env_name,"").strip()),"valid":None}
                     for name,(env_name,_) in lifetime_specs.items()}
    blockers = []
    if os.getenv("PAYMENT_PROVIDER", "").strip().lower() != "stripe":
        blockers.append("PAYMENT_PROVIDER must be stripe")
    if mode != "live" if PRODUCTION else mode == "missing_or_invalid":
        blockers.append("A usable live-mode Stripe API key is required in production")
    if not webhook_secret.startswith("whsec_"):
        blockers.append("The Stripe webhook signing secret is missing")
    for name, (_, _, _, _) in specs.items():
        if not prices[name]["configured"]:
            blockers.append(f"Stripe price is missing: {name}")

    if mode == "live" or (mode == "test" and not PRODUCTION):
        try:
            client = _stripe_client()
            for name, (env_name, amount, interval, recurring) in specs.items():
                price_id = os.getenv(env_name, "").strip()
                if not price_id:
                    continue
                price = client.v1.prices.retrieve(price_id)
                price_recurring = _stripe_value(price, "recurring")
                valid = bool(_stripe_value(price, "active") and _stripe_value(price, "currency") == "usd"
                             and _stripe_value(price, "unit_amount") == amount
                             and (bool(price_recurring) == recurring)
                             and (not recurring or _stripe_value(price_recurring, "interval") == interval))
                prices[name]["valid"] = valid
                if not valid:
                    blockers.append(f"Stripe price does not match the expected USD amount/type: {name}")
            for name,(env_name,amount) in lifetime_specs.items():
                price_id=os.getenv(env_name,"").strip()
                if not price_id:
                    continue
                price=client.v1.prices.retrieve(price_id)
                valid=bool(_stripe_value(price, "active") and _stripe_value(price, "currency")=="usd" and _stripe_value(price, "unit_amount")==amount and not _stripe_value(price, "recurring"))
                lifetime_prices[name]["valid"]=valid
        except Exception:
            blockers.append("Stripe API validation failed; check the key permissions and configured price IDs")

    return {
        "provider": os.getenv("PAYMENT_PROVIDER", "").strip().lower() or None,
        "mode": mode,
        "webhook_configured": webhook_secret.startswith("whsec_"),
        "prices": prices,
        "ready_for_live_checkout": mode == "live" and not blockers,
        "lifetime_prices":lifetime_prices,
        "ready_for_lifetime_checkout":os.getenv("PAYMENT_PROVIDER", "").strip().lower()=="stripe" and mode=="live" and webhook_secret.startswith("whsec_") and all(item["valid"] is True for item in lifetime_prices.values()),
        "blockers": blockers,
    }


def user_upload_dir(email: str) -> Path:
    key = hashlib.sha256(email.encode("utf-8")).hexdigest()[:24]
    path = UPLOAD_DIR / key
    path.mkdir(parents=True, exist_ok=True)
    return path


def dataset_path(name: str, email: str) -> Path:
    if Path(name).name != name:
        raise HTTPException(400, "Invalid dataset name")
    shared = DATA_DIR / name
    if shared.is_file():
        return shared
    sample = SAMPLE_DATA_DIR / name
    if sample.is_file():
        return sample
    private = user_upload_dir(email) / name
    return private


def entitlement(email: str) -> dict:
    if email == "local":
        with db() as conn:
            archives = conn.execute("SELECT COUNT(*) FROM strategies WHERE owner_email=?", (email,)).fetchone()[0]
        return {"plan": "local", "status": "local", "exports_per_day": None, "archive_limit": 1000, "archived_strategies": archives, "trial_days_remaining": None,
                "mql5_imports": {"limit": None, "used": 0, "remaining": None, "period": "unlimited"},
                "features": {"monte_carlo": {"limit": None, "used": 0, "remaining": None, "period": "unlimited"},
                             "pearson": {"limit": None, "used": 0, "remaining": None, "period": "unlimited"}}}
    if is_admin(email):
        with db() as conn:
            archives = conn.execute("SELECT COUNT(*) FROM strategies WHERE owner_email=?", (email,)).fetchone()[0]
        return {"plan": "pro", "status": "active", "is_admin": True,
                "billing_interval": "lifetime", "access_type": "lifetime",
                "exports_per_day": None, "exports_used_today": 0, "exports_used_for_plan": 0,
                "exports_remaining_today": None, "exports_reset_at": None,
                "exports_period": "unlimited", "archive_limit": 1000, "archived_strategies": archives,
                "mql5_imports": {"limit": None, "used": 0, "remaining": None, "period": "unlimited"},
                "trial_days_remaining": None, "access_expires_at": None, "access_seconds_remaining": None,
                "features": {name: {"limit": None, "used": 0, "remaining": None, "period": "unlimited"}
                             for name in ("monte_carlo", "pearson")},
                "trial_total_remaining": {"monte_carlo": None, "pearson": None},
                "can_export": True, "can_archive": archives < 1000}
    if is_vip(email):
        # VIP: full Pro features, permanent Lifetime access, granted by an admin via the VIP list --
        # never admin endpoints (is_admin stays False). Kept separate from ADMIN_EMAILS on purpose.
        with db() as conn:
            archives = conn.execute("SELECT COUNT(*) FROM strategies WHERE owner_email=?", (email,)).fetchone()[0]
        return {"plan": "pro", "status": "active", "is_admin": False, "is_vip": True,
                "billing_interval": "lifetime", "access_type": "lifetime",
                "exports_per_day": None, "exports_used_today": 0, "exports_used_for_plan": 0,
                "exports_remaining_today": None, "exports_reset_at": None,
                "exports_period": "unlimited", "archive_limit": 1000, "archived_strategies": archives,
                "mql5_imports": {"limit": None, "used": 0, "remaining": None, "period": "unlimited"},
                "trial_days_remaining": None, "access_expires_at": None, "access_seconds_remaining": None,
                "features": {name: {"limit": None, "used": 0, "remaining": None, "period": "unlimited"}
                             for name in ("monte_carlo", "pearson")},
                "trial_total_remaining": {"monte_carlo": None, "pearson": None},
                "can_export": True, "can_archive": archives < 1000}
    with db() as conn:
        user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at,trial_blocked_at,billing_interval FROM users WHERE email=?", (email,)).fetchone()
        exports_today = conn.execute("SELECT (SELECT COUNT(*) FROM export_log WHERE owner_email=? AND date(created_at)=date('now')) + (SELECT COUNT(*) FROM desktop_export_claims WHERE owner_email=? AND date(created_at)=date('now'))", (email, email)).fetchone()[0]
        exports_month = conn.execute("SELECT (SELECT COUNT(*) FROM export_log WHERE owner_email=? AND date(created_at)>=date(?)) + (SELECT COUNT(*) FROM desktop_export_claims WHERE owner_email=? AND date(created_at)>=date(?))", (email, utc_now().strftime("%Y-%m-01"), email, utc_now().strftime("%Y-%m-01"))).fetchone()[0]
        trial_exports = conn.execute("SELECT (SELECT COUNT(*) FROM export_log WHERE owner_email=? AND plan='trial') + (SELECT COUNT(*) FROM desktop_export_claims WHERE owner_email=? AND plan='trial')", (email, email)).fetchone()[0]
        archives = conn.execute("SELECT COUNT(*) FROM strategies WHERE owner_email=?", (email,)).fetchone()[0]
        month_key = utc_now().strftime("%Y-%m")
        day_key = utc_now().strftime("%Y-%m-%d")
        starter_usage = {feature: conn.execute("SELECT COUNT(*) FROM feature_usage WHERE owner_email=? AND feature=? AND period_key=? AND status IN ('reserved','succeeded')", (email, feature, month_key)).fetchone()[0] for feature in ("monte_carlo", "pearson")}
        daily_usage = {feature: conn.execute("SELECT COUNT(*) FROM feature_usage WHERE owner_email=? AND feature=? AND period_key=? AND status IN ('reserved','succeeded')", (email, feature, day_key)).fetchone()[0] for feature in ("monte_carlo", "pearson")}
        trial_total_usage = {feature: conn.execute("SELECT COUNT(*) FROM feature_usage WHERE owner_email=? AND feature=? AND status IN ('reserved','succeeded')", (email, feature)).fetchone()[0] for feature in ("monte_carlo", "pearson")}
        trial_imports = conn.execute("SELECT COUNT(*) FROM mql5_import_log WHERE owner_email=? AND plan='trial'", (email,)).fetchone()[0]
        month_imports = conn.execute("SELECT COUNT(*) FROM mql5_import_log WHERE owner_email=? AND created_at>=?", (email, month_key + "-01T00:00:00Z")).fetchone()[0]
    if not user:
        raise HTTPException(401, "User not found")
    paid_access_remains = (user["subscription_status"] == "active" and user["plan"] in ("starter", "pro")
                           and (not user["subscription_expires_at"] or user["subscription_expires_at"] > iso_now()))
    if user["verified_at"] and not paid_access_remains:
        return {"plan": "free", "status": "free", "is_admin": False,
                "billing_interval": "free", "access_type": "free",
                "exports_per_day": None, "exports_limit": None,
                "exports_used_today": exports_today, "exports_remaining_today": None,
                "exports_used_for_period": exports_month, "exports_remaining_for_period": None,
                "exports_reset_at": None, "exports_used_for_plan": exports_month, "exports_period": "unlimited",
                "archive_limit": None, "archived_strategies": archives, "trial_days_remaining": None,
                "mql5_imports": {"limit": None, "used": 0, "remaining": None, "period": "unlimited"},
                "external_strategy_imports": {"limit": None, "used": 0, "remaining": None, "period": "unlimited"},
                "access_expires_at": None, "access_seconds_remaining": None,
                "features": {name: {"limit": None, "used": 0, "remaining": None, "period": "unlimited"}
                             for name in ("monte_carlo", "pearson")},
                "trial_total_remaining": {"monte_carlo": None, "pearson": None},
                "can_export": True, "can_archive": True}
    plan = user["plan"]
    paid_active = user["subscription_status"] == "active" and plan in ("starter", "pro")
    if paid_active and user["subscription_expires_at"] and user["subscription_expires_at"] <= iso_now():
        paid_active = False
    access_expires_at = None
    access_seconds_remaining = None
    if paid_active:
        export_cap, archive_cap, status = (30, 50, "active") if plan == "starter" else (None, 1000, "active")
        export_used, export_period = exports_month, "per month" if plan == "starter" else "unlimited"
        days_left = None
        access_expires_at = user["subscription_expires_at"]
        if access_expires_at:
            access_seconds_remaining = max(0, int((datetime.fromisoformat(access_expires_at.replace("Z", "+00:00")) - utc_now()).total_seconds()))
    elif user["trial_started_at"]:
        started = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00"))
        trial_expiry = started + timedelta(days=15)
        access_expires_at = trial_expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
        access_seconds_remaining = max(0, int((trial_expiry - utc_now()).total_seconds()))
        days_left = max(0, math.ceil(access_seconds_remaining / 86400))
        if days_left:
            plan, export_cap, archive_cap, status = "trial", 1, 20, "trial"
            export_used, export_period = trial_exports, "one total during trial"
        else:
            plan, export_cap, archive_cap, status = "expired", 0, 20, "expired"
            export_used, export_period = trial_exports, "trial expired"
    else:
        days_left, export_cap, archive_cap, plan = None, 0, 20, "trial"
        status = "trial_unavailable" if user["trial_blocked_at"] else "not_started"
        export_used, export_period = trial_exports, "one total during trial"
    if status == "trial":
        feature_limits = {
            "monte_carlo": (None, 0, None, "unlimited"),
            "pearson": (1, daily_usage["pearson"], min(1 - daily_usage["pearson"], max(0, 15 - trial_total_usage["pearson"])), "per day · 15 total"),
        }
    elif status == "active" and plan == "starter":
        feature_limits = {
            "monte_carlo": (None, 0, None, "unlimited"),
            "pearson": (30, starter_usage["pearson"], max(0, 30 - starter_usage["pearson"]), "per month"),
        }
    elif status == "active" and plan == "pro":
        feature_limits = {name: (None, 0, None, "unlimited") for name in ("monte_carlo", "pearson")}
    else:
        feature_limits = {name: (0, 0, 0, "upgrade required") for name in ("monte_carlo", "pearson")}
    if status == "active" and plan == "pro":
        mql5_imports = {"limit": None, "used": 0, "remaining": None, "period": "unlimited"}
    elif status == "active" and plan == "starter":
        mql5_imports = {"limit": 30, "used": month_imports, "remaining": max(0, 30 - month_imports), "period": "per month"}
    elif status == "trial":
        mql5_imports = {"limit": 1, "used": trial_imports, "remaining": max(0, 1 - trial_imports), "period": "one total during trial"}
    else:
        mql5_imports = {"limit": 0, "used": trial_imports, "remaining": 0, "period": "upgrade required"}
    exports_remaining_for_period = (None if export_cap is None else
                                    max(0, 1 - trial_exports) if status == "trial" else
                                    max(0, export_cap - export_used))
    exports_remaining_today = (None if export_cap is None else
                               max(0, 1 - trial_exports) if status == "trial" else
                               max(0, export_cap - exports_today) if status == "active" and plan == "starter" else None)
    exports_reset_at = None
    if status == "active" and plan == "starter":
        tomorrow_utc = datetime.combine(utc_now().date() + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        exports_reset_at = tomorrow_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"plan": plan, "status": status, "is_admin": False,
            "billing_interval": user["billing_interval"], "access_type": "lifetime" if paid_active and user["billing_interval"] == "lifetime" else "subscription",
            "exports_per_day": None, "exports_limit": export_cap,
            "exports_used_today": exports_today, "exports_remaining_today": exports_remaining_today,
            "exports_used_for_period": export_used, "exports_remaining_for_period": exports_remaining_for_period,
            "exports_reset_at": exports_reset_at, "exports_used_for_plan": export_used, "exports_period": export_period,
            "archive_limit": archive_cap, "archived_strategies": archives, "trial_days_remaining": days_left,
            "mql5_imports": mql5_imports,
            "external_strategy_imports": mql5_imports,
            "access_expires_at": access_expires_at, "access_seconds_remaining": access_seconds_remaining,
            "features": {name: {"limit": values[0], "used": values[1], "remaining": values[2], "period": values[3]} for name, values in feature_limits.items()},
            "trial_total_remaining": {"monte_carlo": None, "pearson": max(0, 15 - trial_total_usage["pearson"])},
            "can_export": export_cap is None or export_used < export_cap,
            "can_archive": archive_cap is None or archives < archive_cap}


def _reserve_feature_usage(conn: sqlite3.Connection, email: str, feature: str, reference_key: str) -> str | None:
    if email == "local" or is_admin(email) or is_vip(email):
        return None
    now = utc_now()
    user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at FROM users WHERE email=?", (email,)).fetchone()
    if not user:
        raise HTTPException(401, "User not found")
    verified = conn.execute("SELECT verified_at FROM users WHERE email=?", (email,)).fetchone()
    if verified and verified["verified_at"]:
        return None
    if user["subscription_status"] == "active" and user["plan"] in ("starter", "pro"):
        if user["subscription_expires_at"] and user["subscription_expires_at"] <= iso_now():
            raise HTTPException(403, "Plan expired. Renew your subscription to continue.")
        if feature == "monte_carlo" or user["plan"] == "pro":
            return None
        limit, period = 30, now.strftime("%Y-%m")
    elif user["trial_started_at"]:
        started = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00"))
        if now >= started + timedelta(days=15):
            raise HTTPException(403, "The 15-day trial has ended. Choose Starter or Pro to continue.")
        if feature == "monte_carlo":
            return None
        limit, period = 1, now.strftime("%Y-%m-%d")
        total = conn.execute("SELECT COUNT(*) FROM feature_usage WHERE owner_email=? AND feature=? AND status IN ('reserved','succeeded')", (email, feature)).fetchone()[0]
        if total >= 15:
            raise HTTPException(403, f"Trial limit reached: 15 {feature.replace('_', ' ')} tests total. Upgrade to continue.")
    else:
        raise HTTPException(403, "Start the 15-day trial from a verified account or choose a paid plan.")
    prior = conn.execute("SELECT status FROM feature_usage WHERE owner_email=? AND feature=? AND reference_key=?", (email, feature, reference_key)).fetchone()
    if prior and prior["status"] == "succeeded":
        return None
    used = conn.execute("SELECT COUNT(*) FROM feature_usage WHERE owner_email=? AND feature=? AND period_key=? AND status IN ('reserved','succeeded')", (email, feature, period)).fetchone()[0]
    if used >= limit:
        unit = "today" if period.count("-") == 2 else "this month"
        raise HTTPException(403, f"{feature.replace('_', ' ').title()} allowance used for {unit}. Upgrade your plan for more.")
    usage_id = uuid.uuid4().hex
    conn.execute("INSERT INTO feature_usage(id,owner_email,feature,period_key,reference_key,status,created_at) VALUES(?,?,?,?,?,'reserved',?) ON CONFLICT(owner_email,feature,reference_key) DO UPDATE SET period_key=excluded.period_key,status='reserved',created_at=excluded.created_at",
                 (usage_id, email, feature, period, reference_key, iso_now()))
    return usage_id


def _finish_feature_usage(reference_key: str, status: str) -> None:
    with db() as conn:
        conn.execute("UPDATE feature_usage SET status=? WHERE reference_key=? AND status='reserved'", (status, reference_key))


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if PRODUCTION:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
    return response


@app.get("/", response_class=HTMLResponse)
def index():
    return static_page_response("landing.html" if PRODUCTION else "index.html")


@app.get("/app", response_class=HTMLResponse)
def application_shell():
    if PRODUCTION:
        return RedirectResponse(PUBLIC_BASE_URL + "/account/", status_code=301)
    return static_page_response("index.html")


@app.get("/account", response_class=HTMLResponse)
def account_page():
    if PRODUCTION:
        return RedirectResponse(PUBLIC_BASE_URL + "/account/", status_code=301)
    return static_page_response("account.html")


@app.get("/pricing", response_class=HTMLResponse)
def public_pricing():
    return static_page_response("pricing.html")


@app.get("/refund-policy", response_class=HTMLResponse)
def refund_policy():
    return static_page_response("refund-policy.html")


@app.get("/learn/{article}", response_class=HTMLResponse)
def public_learning_article(article: str):
    pages = {
        "strategy-generator": "learn_strategy_generator.html",
        "monte-carlo-validation": "learn_monte_carlo.html",
        "pearson-correlation": "learn_pearson.html",
    }
    filename = pages.get(article)
    if not filename:
        raise HTTPException(404, "Learning article not found")
    return static_page_response(filename)


@app.get("/robots.txt")
def robots_txt():
    body = f"User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /account\nDisallow: /app\nSitemap: {PUBLIC_BASE_URL}/sitemap.xml\n"
    return Response(body, media_type="text/plain; charset=utf-8")


@app.get("/sitemap.xml")
def sitemap_xml():
    urls = ("/", "/pricing", "/refund-policy", "/learn/strategy-generator", "/learn/monte-carlo-validation", "/learn/pearson-correlation")
    entries = "".join(f"<url><loc>{PUBLIC_BASE_URL}{path}</loc></url>" for path in urls)
    body = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
    return Response(body, media_type="application/xml; charset=utf-8")


@app.get("/api/health")
def health():
    return {"status": "ok", "product": "Synbai Nexus Free Forever", "version": app.version,
            "deployment_mode": "hosted" if PRODUCTION else "local"}


# Local inference and model downloads are deliberately unavailable in hosted mode.
# The renderer can only address the loopback Ollama service through this API.
AI_JOB_LOCK = Lock()
AI_DOWNLOAD_JOBS: dict[str, dict] = {}
AI_IMPORT_JOBS: dict[str, dict] = {}
MAX_GGUF_BYTES = 20 * 1024**3


class LocalAiMessage(BaseModel):
    role: str = Field(min_length=1, max_length=16)
    content: str = Field(max_length=50000)


class LocalAiChatRequest(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    messages: list[LocalAiMessage] = Field(min_length=1, max_length=32)


class LocalAiStopRequest(BaseModel):
    model: str = Field(min_length=1, max_length=200)


class GgufDownloadRequest(BaseModel):
    repo_id: str = Field(min_length=3, max_length=200)
    filename: str = Field(min_length=5, max_length=500)


class GgufImportRequest(BaseModel):
    filename: str = Field(min_length=5, max_length=300)
    model_name: str = Field(min_length=1, max_length=100)


def require_local_ai():
    if PRODUCTION:
        raise HTTPException(404, "Local AI endpoints are available only in the desktop/local app")


def ollama_base_url() -> str:
    raw = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").strip().rstrip("/")
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = (parsed.hostname or "").lower()
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise HTTPException(503, "OLLAMA_HOST is invalid") from exc
    if parsed.scheme not in {"http", "https"} or host not in {"127.0.0.1", "localhost", "::1"} or parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment or port not in {80, 443, 11434}:
        raise HTTPException(503, "Ollama must be configured on this device's loopback interface")
    return raw


def find_ollama_installation() -> str | None:
    executable = shutil.which("ollama")
    candidates = [Path(executable)] if executable else []
    if os.name == "nt":
        local_app_data = os.getenv("LOCALAPPDATA")
        program_files = os.getenv("ProgramFiles") or r"C:\Program Files"
        if local_app_data:
            candidates.append(Path(local_app_data) / "Programs" / "Ollama" / "ollama.exe")
        candidates.extend([Path(program_files) / "Ollama" / "ollama.exe", Path(program_files) / "Ollama" / "ollama app.exe"])
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate.resolve())
        except OSError:
            continue
    return None


def ollama_json(path: str, payload: dict | None = None, timeout: int = 30) -> dict:
    base = ollama_base_url()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(base + path, data=data, headers={"Accept": "application/json", **({"Content-Type": "application/json"} if data else {})}, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
            return result if isinstance(result, dict) else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read(1200).decode("utf-8", "replace")
        raise HTTPException(502, f"Ollama returned HTTP {exc.code}: {detail[:400]}") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise HTTPException(503, f"Could not reach local Ollama at {base}: {exc}") from exc


def _hf_model_metadata(repo_id: str) -> tuple[dict, str]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo_id):
        raise ValueError("Invalid Hugging Face repository ID")
    url = "https://huggingface.co/api/models/" + urllib.parse.quote(repo_id, safe="/") + "?blobs=true"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "SYNBAI-Nexus/0.2.2.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode("utf-8")), url
    except urllib.error.HTTPError as exc:
        raise ValueError(f"Hugging Face returned HTTP {exc.code} for this repository") from exc
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read the public Hugging Face model files: {exc}") from exc


def _repo_slug(repo_id: str) -> str:
    return repo_id.replace("/", "--")


def _download_gguf_worker(job_id: str, repo_id: str, filename: str):
    state = AI_DOWNLOAD_JOBS[job_id]
    temp_path: Path | None = None
    try:
        state.update(status="checking", message="Checking public repository metadata…")
        repo, _ = _hf_model_metadata(repo_id)
        if repo.get("private") or repo.get("gated") not in (False, None, "false"):
            raise ValueError("Only public, non-gated GGUF repositories can be downloaded here")
        entry = next((f for f in repo.get("siblings", []) if f.get("rfilename") == filename and filename.lower().endswith(".gguf")), None)
        if not entry:
            raise ValueError("The selected GGUF file is not listed in this public repository")
        size = int(entry.get("size") or entry.get("lfs", {}).get("size") or 0)
        if size > MAX_GGUF_BYTES:
            raise ValueError("This GGUF is above the 20 GB download limit")
        if size and shutil.disk_usage(MODEL_DIR).free < size + min(512 * 1024**2, size // 10):
            raise ValueError("There is not enough free disk space for this GGUF download")
        safe_file = Path(filename)
        if safe_file.is_absolute() or ".." in safe_file.parts or any(part in {"", "."} for part in safe_file.parts):
            raise ValueError("Invalid GGUF filename")
        basename = safe_file.name
        target = (MODEL_DIR / (_repo_slug(repo_id) + "--" + basename)).resolve()
        if MODEL_DIR not in target.parents or target.suffix.lower() != ".gguf":
            raise ValueError("Invalid local model destination")
        file_url = "https://huggingface.co/" + urllib.parse.quote(repo_id, safe="/") + "/resolve/main/" + "/".join(urllib.parse.quote(p, safe="") for p in safe_file.parts) + "?download=true"
        req = urllib.request.Request(file_url, headers={"User-Agent": "SYNBAI-Nexus/0.2.2.0"})
        temp_path = target.with_name(target.name + "." + job_id + ".part")
        state.update(status="downloading", message="Downloading GGUF from Hugging Face…", total_bytes=size, bytes_downloaded=0, saved_as=target.name)
        digest = hashlib.sha256()
        downloaded = 0
        with urllib.request.urlopen(req, timeout=60) as response, temp_path.open("wb") as output:
            response_size = int(response.headers.get("Content-Length") or size or 0)
            if response_size > MAX_GGUF_BYTES:
                raise ValueError("The download exceeds the 20 GB size limit")
            if response_size and shutil.disk_usage(MODEL_DIR).free < response_size + min(512 * 1024**2, response_size // 10):
                raise ValueError("There is not enough free disk space for this GGUF download")
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > MAX_GGUF_BYTES:
                    raise ValueError("The download exceeded the 20 GB size limit")
                output.write(chunk)
                digest.update(chunk)
                state.update(bytes_downloaded=downloaded, total_bytes=response_size or size or 0)
            output.flush()
            os.fsync(output.fileno())
        if size and downloaded != size:
            raise ValueError(f"Downloaded size mismatch: expected {size} bytes, received {downloaded}")
        lfs_metadata = entry.get("lfs") or {}
        expected_oid = lfs_metadata.get("oid") or lfs_metadata.get("sha256", "")
        if expected_oid and digest.hexdigest() != str(expected_oid).removeprefix("sha256:"):
            raise ValueError("Downloaded file SHA-256 did not match the repository metadata")
        os.replace(temp_path, target)
        state.update(status="complete", message="GGUF downloaded and verified", bytes_downloaded=downloaded, total_bytes=downloaded, saved_as=target.name, sha256=digest.hexdigest())
    except Exception as exc:
        if temp_path:
            temp_path.unlink(missing_ok=True)
        state.update(status="failed", message=str(exc))


def _import_gguf_worker(job_id: str, filename: str, model_name: str):
    state = AI_IMPORT_JOBS[job_id]
    try:
        require_local_ai()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}(?::[A-Za-z0-9_.-]{1,32})?", model_name):
            raise ValueError("Use a simple Ollama model name such as synbai-qwen-0.6b")
        source = (MODEL_DIR / filename).resolve()
        if MODEL_DIR not in source.parents or not source.is_file() or source.suffix.lower() != ".gguf" or ".part" in source.name:
            raise ValueError("Choose a completed GGUF downloaded by SYNBAI Nexus")
        size = source.stat().st_size
        digest = hashlib.sha256()
        state.update(status="hashing", message="Preparing the GGUF for Ollama…", total_bytes=size, bytes_sent=0)
        with source.open("rb") as model_file:
            while chunk := model_file.read(4 * 1024 * 1024):
                digest.update(chunk)
        sha = digest.hexdigest()
        base = ollama_base_url()
        parsed = urllib.parse.urlsplit(base)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if parsed.scheme == "https":
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port, timeout=120)
        else:
            conn = http.client.HTTPConnection(host, port, timeout=120)
        path = f"/api/blobs/sha256:{sha}"
        conn.putrequest("POST", path)
        conn.putheader("Content-Type", "application/octet-stream")
        conn.putheader("Content-Length", str(size))
        conn.endheaders()
        sent = 0
        with source.open("rb") as model_file:
            while chunk := model_file.read(4 * 1024 * 1024):
                conn.send(chunk)
                sent += len(chunk)
                state.update(status="uploading", message="Sending the GGUF to the local Ollama service…", bytes_sent=sent)
        blob_response = conn.getresponse()
        detail = blob_response.read(1000).decode("utf-8", "replace")
        conn.close()
        if blob_response.status not in (200, 201):
            raise ValueError(f"Ollama rejected the GGUF blob (HTTP {blob_response.status}): {detail[:300]}")
        state.update(status="installing", message="Creating the model in Ollama…")
        result = ollama_json("/api/create", {"model": model_name, "files": {source.name: "sha256:" + sha}, "stream": False}, timeout=1800)
        state.update(status="complete", message="GGUF imported into Ollama", model_name=model_name, ollama_result=result)
    except Exception as exc:
        state.update(status="failed", message=str(exc))


@app.get("/api/ai/ollama/status")
def local_ollama_status():
    require_local_ai()
    base = ollama_base_url()
    installation = find_ollama_installation()
    try:
        version = ollama_json("/api/version")
        tags = ollama_json("/api/tags")
        return {"installed": bool(installation), "installation_path": installation, "running": True, "connected": True, "endpoint": base, "version": version.get("version", "unknown"), "models": tags.get("models", [])}
    except HTTPException as exc:
        return JSONResponse(status_code=200, content={"installed": bool(installation), "installation_path": installation, "running": False, "connected": False, "endpoint": base, "error": exc.detail, "models": []})


@app.post("/api/ai/ollama/chat")
def local_ollama_chat(payload: LocalAiChatRequest):
    require_local_ai()
    roles = {"system", "user", "assistant"}
    if any(message.role not in roles for message in payload.messages):
        raise HTTPException(422, "Chat history contains an unsupported role")
    if sum(len(message.content) for message in payload.messages) > 100_000:
        raise HTTPException(413, "Chat context exceeds the 100,000 character limit")
    tags = ollama_json("/api/tags")
    installed = {m.get("name") for m in tags.get("models", [])} | {m.get("model") for m in tags.get("models", [])}
    if payload.model not in installed:
        raise HTTPException(422, "Choose a model installed in the local Ollama service")
    base = ollama_base_url()
    body = json.dumps({"model": payload.model, "messages": [m.model_dump() for m in payload.messages], "stream": True}).encode("utf-8")
    request = urllib.request.Request(base + "/api/chat", data=body, headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"}, method="POST")
    try:
        upstream = urllib.request.urlopen(request, timeout=1800)
    except urllib.error.HTTPError as exc:
        detail = exc.read(1200).decode("utf-8", "replace")
        raise HTTPException(502, f"Ollama chat failed (HTTP {exc.code}): {detail[:400]}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise HTTPException(503, f"Could not start Ollama chat: {exc}") from exc

    def stream():
        try:
            while chunk := upstream.read(64 * 1024):
                yield chunk
        finally:
            upstream.close()
    return StreamingResponse(stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/ai/ollama/stop")
def local_ollama_stop(payload: LocalAiStopRequest):
    require_local_ai()
    installed = {m.get("name") or m.get("model") for m in ollama_json("/api/tags").get("models", [])}
    if payload.model not in installed:
        raise HTTPException(422, "Choose a model installed in the local Ollama service")
    loaded = {m.get("name") or m.get("model") for m in ollama_json("/api/ps").get("models", [])}
    if payload.model not in loaded:
        return {"stopped": False, "already_idle": True}
    ollama_json("/api/generate", {"model": payload.model, "prompt": "", "stream": False, "keep_alive": 0}, timeout=120)
    remaining = {m.get("name") or m.get("model") for m in ollama_json("/api/ps").get("models", [])}
    return {"stopped": payload.model not in remaining, "already_idle": payload.model not in remaining}


@app.get("/api/ai/gguf/files")
def local_gguf_files():
    require_local_ai()
    files = [{"filename": path.name, "size": path.stat().st_size} for path in MODEL_DIR.glob("*.gguf") if path.is_file()]
    return {"files": sorted(files, key=lambda item: item["filename"].lower())}


@app.post("/api/ai/gguf/download")
def start_gguf_download(payload: GgufDownloadRequest):
    require_local_ai()
    job_id = uuid.uuid4().hex
    AI_DOWNLOAD_JOBS[job_id] = {"id": job_id, "status": "queued", "message": "Download queued", "bytes_downloaded": 0, "total_bytes": 0}
    Thread(target=_download_gguf_worker, args=(job_id, payload.repo_id, payload.filename), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/ai/gguf/download/{job_id}")
def gguf_download_status(job_id: str):
    require_local_ai()
    state = AI_DOWNLOAD_JOBS.get(job_id)
    if not state:
        raise HTTPException(404, "GGUF download job not found")
    return dict(state)


@app.post("/api/ai/ollama/import-gguf")
def start_gguf_import(payload: GgufImportRequest):
    require_local_ai()
    job_id = uuid.uuid4().hex
    AI_IMPORT_JOBS[job_id] = {"id": job_id, "status": "queued", "message": "Import queued", "bytes_sent": 0, "total_bytes": 0}
    Thread(target=_import_gguf_worker, args=(job_id, payload.filename, payload.model_name), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/ai/ollama/import-gguf/{job_id}")
def gguf_import_status(job_id: str):
    require_local_ai()
    state = AI_IMPORT_JOBS.get(job_id)
    if not state:
        raise HTTPException(404, "GGUF import job not found")
    return dict(state)


@app.get("/api/indicators/catalog")
def indicator_catalog():
    path = ROOT / "output" / "research" / "IndicatorsCatalog.md"
    if not path.is_file():
        raise HTTPException(404, "Indicator registry is unavailable")
    return FileResponse(path, media_type="text/markdown; charset=utf-8", filename="SYNBAI_Nexus_IndicatorsCatalog.md")


@app.post("/api/auth/register")
def register(payload: RegisterRequest, request: Request):
    email = payload.email.strip().lower()
    if _desktop_mode():
        remote, _ = _desktop_remote_request("/api/auth/register", payload=payload.model_dump())
        return remote
    ip = request.client.host if request.client else "unknown"
    enforce_rate_limit("register-ip:" + ip, 20, 3600)
    enforce_rate_limit("register:" + email, 4, 3600)
    if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
        raise HTTPException(422, "Enter a valid email address")
    code = f"{secrets.randbelow(1_000_000):06d}"
    with db() as conn:
        existing = conn.execute("SELECT email FROM users WHERE email=?", (email,)).fetchone()
        if existing:
            return {"message": "If the address is eligible, a verification code has been sent."}
        conn.execute("INSERT INTO users(email,password_hash,created_at) VALUES(?,?,?)", (email, pw_hash(payload.password), iso_now()))
        if payload.newsletter_consent:
            conn.execute("INSERT OR REPLACE INTO newsletter_consents(email,consented_at,source,withdrawn_at) VALUES(?,?,?,NULL)", (email, iso_now(), "registration"))
        _attach_referral(conn, email, payload.affiliate_code)
        conn.execute("INSERT OR REPLACE INTO verifications(email,code_hash,expires_at) VALUES(?,?,?)",
                     (email, hmac.new(VERIFICATION_SECRET.encode(), code.encode(), hashlib.sha256).hexdigest(),
                      (utc_now() + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    try:
        send_verification(email, code)
    except Exception:
        with db() as conn:
            conn.execute("DELETE FROM users WHERE email=? AND verified_at IS NULL", (email,))
            conn.execute("DELETE FROM verifications WHERE email=?", (email,))
        raise
    response = {"message": "Verification code sent."}
    if not PRODUCTION and not os.getenv("SMTP_HOST"):
        response["development_verification_code"] = code
    return response


@app.post("/api/auth/verify")
def verify_email(payload: VerifyRequest, request: Request):
    email = payload.email.strip().lower()
    if _desktop_mode():
        remote, _ = _desktop_remote_request("/api/auth/verify", payload=payload.model_dump())
        return remote
    ip = request.client.host if request.client else "unknown"
    enforce_rate_limit("verify-ip:" + ip, 30, 900)
    enforce_rate_limit("verify:" + email, 5, 900)
    expected = hmac.new(VERIFICATION_SECRET.encode(), payload.code.encode(), hashlib.sha256).hexdigest()
    with db() as conn:
        row = conn.execute("SELECT code_hash,expires_at FROM verifications WHERE email=?", (email,)).fetchone()
        if not row or row["expires_at"] < iso_now() or not hmac.compare_digest(expected, row["code_hash"]):
            raise HTTPException(400, "Verification code is invalid or expired")
        conn.execute("UPDATE users SET verified_at=? WHERE email=?", (iso_now(), email))
        conn.execute("DELETE FROM verifications WHERE email=?", (email,))
    with db() as conn:
        conn.execute("UPDATE users SET plan='free',subscription_status='active' WHERE email=?", (email,))
    try:
        send_free_license(email)
    except Exception:
        pass
    return {"verified": True, "message": "Email verified. Your SYNBAI Nexus Free Forever license is active."}


@app.post("/api/admin/free-license/send-missing-emails")
def send_missing_free_license_emails(request: Request):
    """Idempotently email the free license to verified accounts created before Free Forever."""
    email = current_user(request)
    if not is_admin(email):
        raise HTTPException(403, "Administrator access is required")
    if not os.getenv("SMTP_HOST"):
        raise HTTPException(503, "Transactional email is not configured")
    with db() as conn:
        rows = conn.execute("SELECT u.email FROM users u LEFT JOIN free_license_email_log l ON l.email=u.email "
                            "WHERE u.verified_at IS NOT NULL AND l.email IS NULL ORDER BY u.email").fetchall()
    sent = 0
    failed = 0
    for row in rows:
        try:
            send_free_license(str(row["email"]))
            sent += 1
        except Exception:
            failed += 1
    return {"sent": sent, "failed": failed, "remaining": failed}


@app.post("/api/auth/login")
def login(payload: LoginRequest, request: Request, response: Response):
    email = payload.email.strip().lower()
    if _desktop_mode():
        try:
            remote, remote_cookie = _desktop_remote_request("/api/auth/login", payload=payload.model_dump())
            if "sn_session=" not in remote_cookie:
                raise HTTPException(502, "The account service did not establish a secure session")
            profile, _ = _desktop_remote_request("/api/auth/me", cookie=remote_cookie)
            email = str(profile.get("email", "")).strip().lower()
            remote_entitlement = profile.get("entitlement")
            if not email or not isinstance(remote_entitlement, dict):
                raise HTTPException(502, "The account service returned incomplete account status")
            _sync_desktop_account(email, remote_entitlement, password=payload.password)
            local_token, local_csrf = create_session(email, response, request)
            remote_csrf = next((piece.split("=", 1)[1] for piece in remote_cookie.split("; ") if piece.startswith("sn_csrf=")), "")
            with DESKTOP_REMOTE_LOCK:
                DESKTOP_REMOTE_SESSIONS[token_hash(local_token)] = {
                    "email": email, "remote_cookie": remote_cookie, "remote_csrf": remote_csrf,
                    "csrf_hash": token_hash(local_csrf),
                }
            return {"authenticated": True, "role": profile.get("role", remote.get("role", "user")),
                    "email": email, "entitlement": remote_entitlement,
                    "offline": False,
                    "desktop_session_token": local_token}
        except HTTPException as exc:
            # Oracle is unreachable (network/server issue, not a credentials problem).
            # If this account was already confirmed online on this machine before, sign in
            # locally against the cached entitlement and password hash instead of refusing
            # access outright — this is the "single local check" that keeps the app usable
            # fully offline once a trial/subscription/lifetime plan has been activated once.
            if exc.status_code != 503:
                raise
            with db() as conn:
                row = conn.execute("SELECT password_hash FROM users WHERE email=?", (email,)).fetchone()
            local_entitlement = _offline_desktop_entitlement(email) if row else None
            if not row or not pw_verify(payload.password, row["password_hash"]) or local_entitlement is None:
                raise HTTPException(503, "SYNBAI account service is unreachable and no verified offline session "
                                         "exists yet for this account. Connect to the internet once to activate it.") from exc
            local_token, local_csrf = create_session(email, response, request)
            with DESKTOP_REMOTE_LOCK:
                DESKTOP_REMOTE_SESSIONS[token_hash(local_token)] = {
                    "email": email, "remote_cookie": "", "remote_csrf": "", "csrf_hash": token_hash(local_csrf),
                }
            return {"authenticated": True, "role": "admin" if is_admin(email) else "user",
                    "email": email, "entitlement": local_entitlement, "offline": True,
                    "desktop_session_token": local_token}
    ip = request.client.host if request.client else "unknown"
    enforce_rate_limit("login-ip:" + ip, 60, 900)
    enforce_rate_limit("login:" + email, 10, 900)
    with db() as conn:
        row = conn.execute("SELECT password_hash,verified_at FROM users WHERE email=?", (email,)).fetchone()
    if not row or not pw_verify(payload.password, row["password_hash"]):
        raise HTTPException(401, "Invalid email or password")
    if not row["verified_at"]:
        raise HTTPException(403, "Verify your email before signing in")
    create_session(email, response, request)
    return {"authenticated": True, "role": "admin" if is_admin(email) else "user", "entitlement": entitlement(email)}


@app.post("/api/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get("sn_session")
    if not token and _desktop_mode():
        authorization = request.headers.get("authorization", "")
        scheme, _, bearer = authorization.partition(" ")
        if scheme.casefold() == "bearer" and bearer.strip():
            token = bearer.strip()
    if token:
        if _desktop_mode():
            session_key = token_hash(token)
            with DESKTOP_REMOTE_LOCK:
                remote_session = DESKTOP_REMOTE_SESSIONS.pop(session_key, None)
            if remote_session:
                try:
                    _desktop_remote_request("/api/auth/logout", payload={}, cookie=remote_session["remote_cookie"],
                                            csrf=remote_session.get("remote_csrf", ""))
                except HTTPException:
                    pass
        with db() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))
    response.delete_cookie("sn_session", path="/", domain=COOKIE_DOMAIN)
    response.delete_cookie("sn_csrf", path="/", domain=COOKIE_DOMAIN)
    return {"logged_out": True}


@app.get("/api/auth/me")
def auth_me(request: Request):
    email = current_user(request)
    if _desktop_mode():
        return request.state.desktop_account
    return {"email": email, "role": "admin" if is_admin(email) else "user", "entitlement": entitlement(email)}


@app.post("/api/auth/desktop-handoff")
def create_desktop_auth_handoff(request: Request):
    email = current_user(request)
    if _desktop_mode():
        session = getattr(request.state, "desktop_session", None)
        if not session:
            raise HTTPException(401, "Sign in again to verify your account online")
        remote, _ = _desktop_remote_request(
            "/api/auth/desktop-handoff", cookie=session["remote_cookie"],
            csrf=session.get("remote_csrf", ""), method="POST")
        return remote
    ticket = secrets.token_urlsafe(36)
    expires_at = (utc_now() + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db() as conn:
        conn.execute("DELETE FROM desktop_auth_handoffs WHERE expires_at < ? OR used_at IS NOT NULL", (iso_now(),))
        conn.execute("INSERT INTO desktop_auth_handoffs(token_hash,email,expires_at,used_at) VALUES(?,?,?,NULL)",
                     (token_hash(ticket), email, expires_at))
    return {"handoff_url": PUBLIC_BASE_URL + "/account/?desktop_handoff=" + urllib.parse.quote(ticket)}


@app.post("/api/auth/desktop-exchange")
def exchange_desktop_auth_handoff(payload: DesktopHandoffExchangeRequest, request: Request, response: Response):
    if _desktop_mode():
        raise HTTPException(404, "Desktop handoff exchange is available on the account service")
    ip = request.client.host if request.client else "unknown"
    enforce_rate_limit("desktop-handoff-exchange:" + ip, 20, 900)
    ticket_key = token_hash(payload.ticket)
    with db() as conn:
        row = conn.execute("SELECT email,expires_at,used_at FROM desktop_auth_handoffs WHERE token_hash=?", (ticket_key,)).fetchone()
        if not row or row["used_at"] or row["expires_at"] < iso_now():
            raise HTTPException(401, "This desktop sign-in link has expired or was already used. Open a new link from SYNBAI Nexus.")
        changed = conn.execute("UPDATE desktop_auth_handoffs SET used_at=? WHERE token_hash=? AND used_at IS NULL AND expires_at>=?",
                               (iso_now(), ticket_key, iso_now())).rowcount
        if changed != 1:
            raise HTTPException(401, "This desktop sign-in link has expired or was already used. Open a new link from SYNBAI Nexus.")
        email = str(row["email"])
    create_session(email, response, request)
    return {"authenticated": True, "email": email, "role": "admin" if is_admin(email) else "user",
            "entitlement": entitlement(email)}


@app.post("/api/desktop/exports/reserve")
def reserve_desktop_export(payload: DesktopExportClaimRequest, request: Request):
    """Reserve an export in the account database so desktop quotas survive reinstalls and devices."""
    email = current_user(request)
    claim_key = hashlib.sha256((email + ":" + payload.claim_id.lower()).encode("utf-8")).hexdigest()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT artifact_hash,plan FROM desktop_export_claims WHERE claim_key=? AND owner_email=?",
                                (claim_key, email)).fetchone()
        if existing:
            if existing["artifact_hash"] != payload.artifact_hash.lower():
                raise HTTPException(409, "Export claim identifier was already used for a different artifact")
            return {"reserved": True, "idempotent": True, "plan": existing["plan"]}
        if is_admin(email):
            plan = "pro"
        else:
            user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at FROM users WHERE email=?", (email,)).fetchone()
            if not user:
                raise HTTPException(401, "User not found")
            if user["subscription_status"] == "active" and user["plan"] in ("starter", "pro"):
                if user["subscription_expires_at"] and user["subscription_expires_at"] <= iso_now():
                    raise HTTPException(403, "Plan expired; renew your subscription to export strategies")
                plan = user["plan"]
                if plan == "starter":
                    month_start = utc_now().strftime("%Y-%m-01")
                    used = conn.execute("SELECT (SELECT COUNT(*) FROM export_log WHERE owner_email=? AND date(created_at)>=date(?)) + (SELECT COUNT(*) FROM desktop_export_claims WHERE owner_email=? AND date(created_at)>=date(?))", (email, month_start, email, month_start)).fetchone()[0]
                    if used >= 30:
                        raise HTTPException(403, "Starter's 30 monthly strategy exports have been used. Upgrade to Pro for unlimited exports.")
            elif user["trial_started_at"]:
                trial_end = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00")) + timedelta(days=15)
                if utc_now() >= trial_end:
                    raise HTTPException(403, "Trial expired; an active subscription is required for strategy export")
                used = conn.execute("SELECT (SELECT COUNT(*) FROM export_log WHERE owner_email=? AND plan='trial') + (SELECT COUNT(*) FROM desktop_export_claims WHERE owner_email=? AND plan='trial')", (email, email)).fetchone()[0]
                if used >= 1:
                    raise HTTPException(403, "Your one Trial strategy export has been used. Upgrade your plan to export again.")
                plan = "trial"
            else:
                raise HTTPException(403, "An active trial or subscription is required for strategy export")
        conn.execute("INSERT INTO desktop_export_claims(claim_key,owner_email,artifact_hash,plan,created_at) VALUES(?,?,?,?,?)",
                     (claim_key, email, payload.artifact_hash.lower(), plan, iso_now()))
    return {"reserved": True, "idempotent": False, "plan": plan}


@app.post("/api/affiliates/attribute")
def affiliate_attribute(payload: AffiliateAttributionRequest, request: Request):
    email = current_user(request)
    with db() as conn:
        affiliate_email = _attach_referral(conn, email, payload.affiliate_code)
    return {"attributed": bool(affiliate_email), "discount_percent": 10 if affiliate_email else 0}


@app.post("/api/affiliates/withdrawal")
def affiliate_withdrawal(payload: AffiliateWithdrawalRequest, request: Request):
    email = current_user(request)
    if not os.getenv("SMTP_HOST") or not (os.getenv("AFFILIATE_PAYOUT_EMAIL") or ADMIN_EMAILS):
        raise HTTPException(503, "Affiliate payout email is not configured on the server")
    with db() as conn:
        prior = conn.execute("SELECT id,amount_cents,status,notification_status FROM affiliate_withdrawals WHERE id=? AND affiliate_email=?", (payload.request_id,email)).fetchone()
        if prior and prior["notification_status"] == "sent":
            return {"request_id": prior["id"], "status": prior["status"], "notification_status": "sent", "duplicate": True}
        if not prior:
            conn.execute("BEGIN IMMEDIATE")
            balances = _affiliate_reward_balances(conn, email)
            if payload.amount_cents > balances["available_commission_cents"]:
                raise HTTPException(409, "The withdrawal amount is higher than your available verified commission balance")
            now = iso_now()
            conn.execute("INSERT INTO affiliate_withdrawals(id,affiliate_email,amount_cents,status,notification_status,created_at,updated_at) VALUES(?,?,?,'pending','sending',?,?)",
                         (payload.request_id,email,payload.amount_cents,now,now))
        elif prior["status"] not in ("pending",) or prior["amount_cents"] != payload.amount_cents:
            raise HTTPException(409, "This withdrawal request can no longer be retried")
    try:
        _notify_affiliate_withdrawal(email,payload.request_id,payload.amount_cents)
    except Exception as exc:
        with db() as conn:
            conn.execute("UPDATE affiliate_withdrawals SET notification_status='failed',updated_at=? WHERE id=? AND affiliate_email=?", (iso_now(),payload.request_id,email))
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, "The request is saved, but the admin notification could not be sent. Retry the same request from Affiliates.") from exc
    with db() as conn:
        conn.execute("UPDATE affiliate_withdrawals SET notification_status='sent',updated_at=? WHERE id=? AND affiliate_email=?", (iso_now(),payload.request_id,email))
    return {"request_id":payload.request_id,"status":"pending","notification_status":"sent"}


@app.post("/api/affiliates/application-credit")
def affiliate_convert_application_credit(payload: AffiliateCreditConvertRequest, request: Request):
    email = current_user(request)
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        prior=conn.execute("SELECT commission_cents,credit_cents FROM affiliate_credit_ledger WHERE affiliate_email=? AND event_type='convert' AND reference_id=?",(email,payload.request_id)).fetchone()
        if prior:
            if int(prior["commission_cents"])!=payload.amount_cents:
                raise HTTPException(409,"This conversion request ID was already used with a different amount")
            updated=_affiliate_reward_balances(conn,email)
            return {"request_id":payload.request_id,"converted_commission_cents":payload.amount_cents,
                    "application_credit_added_cents":int(prior["credit_cents"]),
                    "application_credit_cents":updated["application_credit_cents"],
                    "available_commission_cents":updated["available_commission_cents"],"duplicate":True}
        balances = _affiliate_reward_balances(conn,email)
        if payload.amount_cents > balances["available_commission_cents"]:
            raise HTTPException(409,"The conversion amount is higher than your available commission balance")
        conn.execute("INSERT INTO affiliate_credit_ledger(id,affiliate_email,event_type,commission_cents,credit_cents,reference_id,created_at) VALUES(?,?,'convert',?,?,?,?)",
                     (uuid.uuid4().hex,email,payload.amount_cents,payload.amount_cents*2,payload.request_id,iso_now()))
        updated = _affiliate_reward_balances(conn,email)
    return {"request_id":payload.request_id,"converted_commission_cents":payload.amount_cents,"application_credit_added_cents":payload.amount_cents*2,
            "application_credit_cents":updated["application_credit_cents"],"available_commission_cents":updated["available_commission_cents"]}


@app.post("/api/affiliates/application-credit/renewal")
def affiliate_apply_credit_to_renewal(payload: AffiliateRenewalCreditRequest, request: Request):
    email=current_user(request)
    if os.getenv("PAYMENT_PROVIDER","").lower()!="stripe":
        raise HTTPException(503,"Stripe billing is not configured")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing=conn.execute("SELECT status,amount_cents,stripe_transaction_id,stripe_customer_id FROM affiliate_credit_transfers WHERE id=? AND affiliate_email=?",(payload.request_id,email)).fetchone()
        if existing:
            if existing["amount_cents"]!=payload.amount_cents:
                raise HTTPException(409,"This credit transfer request ID was already used with a different amount")
            if existing["status"]=="applied":
                return {"applied_cents":existing["amount_cents"],"stripe_transaction_id":existing["stripe_transaction_id"],"duplicate":True}
            if existing["status"]!="processing":
                raise HTTPException(409,"This credit transfer failed and its Application Credit was restored. Start a new request.")
            # Retry the same Stripe idempotency key after an uncertain network result.
            # Do not restore the balance until the original result is resolved.
            customer_id=str(existing["stripe_customer_id"])
        else:
            account=conn.execute("SELECT stripe_customer_id,billing_interval,subscription_status,plan FROM users WHERE email=?",(email,)).fetchone()
            subscription=conn.execute("SELECT provider_subscription_id FROM subscriptions WHERE owner_email=? AND status IN ('active','trialing','past_due') ORDER BY updated_at DESC LIMIT 1",(email,)).fetchone()
            if not account or not account["stripe_customer_id"] or not subscription or account["billing_interval"]=="lifetime":
                raise HTTPException(409,"Application Credit for renewal requires an active Stripe subscription")
            balances=_affiliate_reward_balances(conn,email)
            available=max(0,balances["application_credit_cents"]-balances["reserved_application_credit_cents"])
            if payload.amount_cents>available:
                raise HTTPException(409,"The requested amount is higher than your available Application Credit")
            now=iso_now()
            conn.execute("INSERT INTO affiliate_credit_transfers(id,affiliate_email,stripe_customer_id,amount_cents,status,created_at,updated_at) VALUES(?,?,?,?,'processing',?,?)",
                         (payload.request_id,email,account["stripe_customer_id"],payload.amount_cents,now,now))
            conn.execute("INSERT INTO affiliate_credit_ledger(id,affiliate_email,event_type,commission_cents,credit_cents,reference_id,created_at) VALUES(?,?,'transfer',0,?,?,?)",
                         (uuid.uuid4().hex,email,-payload.amount_cents,payload.request_id,now))
            customer_id=account["stripe_customer_id"]
    try:
        client=_stripe_client()
        transaction=client.v1.customers.create_balance_transaction(customer_id,{
            "amount":-payload.amount_cents,"currency":"usd",
            "description":"SYNBAI Affiliate Application Credit applied to a future subscription invoice",
            "metadata":{"synbai_affiliate_credit_request":payload.request_id,"account_hash":hashlib.sha256(email.encode()).hexdigest()[:24]},
        },{"idempotency_key":"sn-renewal-credit-"+payload.request_id})
    except Exception as exc:
        raise HTTPException(502,"Stripe has not confirmed the credit yet. Retry this same request; your balance is reserved safely.") from exc
    with db() as conn:
        conn.execute("UPDATE affiliate_credit_transfers SET status='applied',stripe_transaction_id=?,updated_at=? WHERE id=? AND affiliate_email=?",
                     (str(transaction.id),iso_now(),payload.request_id,email))
        balances=_affiliate_reward_balances(conn,email)
    return {"applied_cents":payload.amount_cents,"stripe_transaction_id":str(transaction.id),
            "application_credit_cents":max(0,balances["application_credit_cents"]-balances["reserved_application_credit_cents"])}


@app.get("/api/admin/affiliates/withdrawals")
def admin_affiliate_withdrawals(request: Request):
    email=current_user(request)
    if not is_admin(email):
        raise HTTPException(403,"Administrator access required")
    with db() as conn:
        rows=conn.execute("SELECT id,affiliate_email,amount_cents,status,notification_status,created_at,updated_at FROM affiliate_withdrawals ORDER BY created_at DESC LIMIT 200").fetchall()
    return {"items":[dict(row) for row in rows]}


@app.post("/api/admin/affiliates/withdrawals/{request_id}/resolve")
def admin_resolve_affiliate_withdrawal(request_id: str, payload: AffiliateWithdrawalResolutionRequest, request: Request):
    email=current_user(request)
    if not is_admin(email):
        raise HTTPException(403,"Administrator access required")
    with db() as conn:
        row=conn.execute("SELECT status FROM affiliate_withdrawals WHERE id=?",(request_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Withdrawal request not found")
        if row["status"]!="pending":
            raise HTTPException(409,"Only pending withdrawal requests can be resolved")
        conn.execute("UPDATE affiliate_withdrawals SET status=?,updated_at=? WHERE id=? AND status='pending'",(payload.status,iso_now(),request_id))
    return {"request_id":request_id,"status":payload.status}


@app.get("/api/affiliates/me")
def affiliate_dashboard(request: Request):
    email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT affiliate_code,created_at FROM affiliate_profiles WHERE owner_email=?", (email,)).fetchone()
        if not row:
            while True:
                code = "SN" + secrets.token_hex(5).upper()
                try:
                    conn.execute("INSERT INTO affiliate_profiles(owner_email,affiliate_code,created_at) VALUES(?,?,?)", (email, code, iso_now()))
                    row = {"affiliate_code": code, "created_at": iso_now()}
                    break
                except sqlite3.IntegrityError:
                    continue
        stats = conn.execute("SELECT COUNT(*) AS customers FROM affiliate_referrals WHERE affiliate_email=?", (email,)).fetchone()
        commissions = conn.execute("SELECT COALESCE(SUM(amount_cents),0) AS sales,COALESCE(SUM(commission_cents),0) AS earned,COALESCE(SUM(CASE WHEN status='paid' THEN commission_cents ELSE 0 END),0) AS paid FROM affiliate_commissions WHERE affiliate_email=?", (email,)).fetchone()
        recent = conn.execute("SELECT amount_cents,commission_cents,currency,status,created_at FROM affiliate_commissions WHERE affiliate_email=? ORDER BY created_at DESC LIMIT 20", (email,)).fetchall()
        rewards = _affiliate_reward_balances(conn,email)
        withdrawals = conn.execute("SELECT id,amount_cents,status,notification_status,created_at FROM affiliate_withdrawals WHERE affiliate_email=? ORDER BY created_at DESC LIMIT 20", (email,)).fetchall()
        referrals = conn.execute("""SELECT r.customer_email,r.created_at,
            COALESCE((SELECT CASE WHEN u.billing_interval='lifetime' AND u.subscription_status='active' THEN u.plan||'_lifetime' ELSE u.plan END FROM users u WHERE u.email=r.customer_email),
                     (SELECT s.plan FROM subscriptions s WHERE s.owner_email=r.customer_email ORDER BY s.updated_at DESC LIMIT 1),'trial') AS plan,
            COALESCE((SELECT u.subscription_status FROM users u WHERE u.email=r.customer_email),
                     (SELECT s.status FROM subscriptions s WHERE s.owner_email=r.customer_email ORDER BY s.updated_at DESC LIMIT 1),'not_paid') AS subscription_status,
            COALESCE(c.sales_cents,0) AS sales_cents,COALESCE(c.commission_cents,0) AS commission_cents,
            COALESCE(c.currency,'usd') AS currency
            FROM affiliate_referrals r LEFT JOIN (
              SELECT customer_email,SUM(amount_cents) AS sales_cents,SUM(commission_cents) AS commission_cents,MAX(currency) AS currency
              FROM affiliate_commissions WHERE affiliate_email=? GROUP BY customer_email
            ) c ON c.customer_email=r.customer_email WHERE r.affiliate_email=? ORDER BY r.created_at DESC""", (email,email)).fetchall()
    code = row["affiliate_code"]
    referral_items = []
    for item in referrals:
        customer = str(item["customer_email"])
        local, _, domain = customer.partition("@")
        masked = (local[:2] + "***@" + domain) if domain else "Referred customer"
        referral_items.append({"customer": masked, "referred_at": item["created_at"],
            "plan": item["plan"], "subscription_status": item["subscription_status"],
            "sales_cents": item["sales_cents"], "commission_cents": item["commission_cents"],
            "currency": item["currency"]})
    return {"affiliate_code": code, "referral_url": f"{PUBLIC_BASE_URL}/account/?ref={code}", "discount_percent": 10,
            "commission_percent": 20, "commission_term": "recurring while the referred subscription remains active",
            "referred_customers": stats["customers"], "sales_cents": commissions["sales"],
            "earned_cents": commissions["earned"], "paid_cents": commissions["paid"],
            "pending_cents": rewards["available_commission_cents"],
            "available_commission_cents": rewards["available_commission_cents"],
            "application_credit_cents": max(0,rewards["application_credit_cents"]-rewards["reserved_application_credit_cents"]),
            "withdrawals": [dict(x) for x in withdrawals],
            "commissions": [dict(x) for x in recent], "referrals": referral_items}


@app.get("/api/strategies")
def get_strategies(request: Request):
    owner_email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, "/api/strategies")
    with db() as conn:
        rows = conn.execute("SELECT id,name,payload_json,created_at,updated_at FROM strategies WHERE owner_email=? ORDER BY updated_at DESC", (owner_email,)).fetchall()
    return {"items": [{"id": r["id"], "name": r["name"], "strategy": json.loads(r["payload_json"]),
                       "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in rows],
            "entitlement": entitlement(owner_email)}


def _candidate_snapshot(result: dict, strategy: dict) -> dict:
    original = result.get("selected_strategy")
    bank = result.get("candidate_leaderboard_oos") or result.get("candidate_leaderboard_is_only") or []
    entry = next((row for row in bank if row.get("strategy") == strategy), None)
    if entry is None and original != strategy:
        raise HTTPException(422, "The archived candidate is not a member of its source run")
    snapshot = {"snapshot_schema":2, "selected_strategy":strategy,
       "run_selected_strategy":original, "candidate_genome_id":_genome_id(strategy),
       "selection_config":result.get("selection_config") or {},
       "dataset":result.get("dataset") or {}, "run":result.get("run") or {},
       "is_metrics":(entry or {}).get("is_metrics") if entry else result.get("is_metrics"),
       "oos_metrics":(entry or {}).get("oos_metrics") if entry else result.get("oos_metrics"),
       "monte_carlo":(entry or {}).get("monte_carlo") if entry else result.get("monte_carlo"),
       "wfo":(entry or {}).get("wfo") if entry else result.get("wfo")}
    snapshot["validation_metrics"] = snapshot["oos_metrics"]
    frozen = result.get("final_holdout") or {}
    if frozen.get("status") == "completed" and frozen.get("genome_id") == snapshot["candidate_genome_id"]:
        snapshot["final_holdout"] = frozen
        snapshot["final_holdout_metrics"] = result.get("final_holdout_metrics")
    return snapshot


def _export_source_run(saved: dict, run_id: str, owner: str, strategy: dict) -> dict:
    snapshot = saved.get("source_run_snapshot")
    if isinstance(snapshot, dict):
        if snapshot.get("selected_strategy") != strategy:
            raise HTTPException(422, "This older archive has a different candidate snapshot; archive this candidate again")
        if snapshot.get("candidate_genome_id") not in (None, _genome_id(strategy)):
            raise HTTPException(422, "Archived candidate identity does not match its snapshot")
        return snapshot
    with db() as conn:
        row = conn.execute("SELECT result_json FROM runs WHERE id=? AND owner_email=? AND status='completed'", (run_id,owner)).fetchone()
    if not row:
        raise HTTPException(422, "The strategy's source run is not available to this account")
    return _candidate_snapshot(_attach_final_holdout(json.loads(row["result_json"]), owner), strategy)


@app.post("/api/strategies")
def archive_strategy(payload: StrategyRequest, request: Request):
    owner_email = current_user(request)
    if _desktop_mode():
        # Desktop research runs are stored locally, while the archive is stored in
        # the account service. Preserve the small run snapshot needed by exports;
        # otherwise the remote export endpoint cannot resolve the local run_id.
        proxy_payload = payload.model_dump()
        archive_payload = dict(proxy_payload.get("payload") or {})
        run_id = archive_payload.get("run_id")
        if run_id:
            with db() as conn:
                local_run = conn.execute("SELECT result_json FROM runs WHERE id=? AND owner_email=? AND status='completed'", (run_id, owner_email)).fetchone()
            if not local_run:
                raise HTTPException(422, "The candidate source run is not available locally")
            local_result = _attach_final_holdout(json.loads(local_run["result_json"]), owner_email)
            archive_payload["source_run_snapshot"] = _candidate_snapshot(local_result, archive_payload.get("strategy"))
            proxy_payload["payload"] = archive_payload
        return _desktop_proxy_session_request(request, "/api/strategies", proxy_payload)
    if payload.payload.get("run_id"):
        with db() as conn:
            source = conn.execute("SELECT result_json FROM runs WHERE id=? AND owner_email=? AND status='completed'", (payload.payload["run_id"],owner_email)).fetchone()
        if source:
            payload.payload["source_run_snapshot"] = _candidate_snapshot(_attach_final_holdout(json.loads(source["result_json"]),owner_email),payload.payload.get("strategy"))
        elif not payload.payload.get("source_run_snapshot"):
            raise HTTPException(422,"The candidate source run is not available")
    if payload.payload.get("source_run_snapshot"):
        snap = payload.payload["source_run_snapshot"]
        if not isinstance(snap,dict) or snap.get("selected_strategy") != payload.payload.get("strategy"):
            raise HTTPException(422, "Candidate snapshot must describe the archived strategy")
    serialized = json.dumps(payload.payload, ensure_ascii=False, allow_nan=False)
    if len(serialized.encode("utf-8")) > 64 * 1024:
        raise HTTPException(413, "Strategy record exceeds 64 KB")
    strategy_id = uuid.uuid4().hex
    now = iso_now()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if owner_email != "local":
            user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at FROM users WHERE email=?", (owner_email,)).fetchone()
            if not user:
                raise HTTPException(401, "User not found")
            count = conn.execute("SELECT COUNT(*) FROM strategies WHERE owner_email=?", (owner_email,)).fetchone()[0]
            if user["subscription_status"] == "active" and user["plan"] in ("starter", "pro"):
                if user["subscription_expires_at"] and user["subscription_expires_at"] <= iso_now():
                    raise HTTPException(403, "Plan expired; renew your subscription to archive strategies")
                cap = 50 if user["plan"] == "starter" else 1000
            elif user["trial_started_at"]:
                end = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00")) + timedelta(days=15)
                if utc_now() >= end:
                    raise HTTPException(403, "Trial expired; strategy archive is read-only")
                cap = 20
            else:
                raise HTTPException(403, "A verified login is required to start the trial")
            if cap is not None and count >= cap:
                raise HTTPException(403, f"Strategy archive limit reached ({cap})")
        else:
            count = conn.execute("SELECT COUNT(*) FROM strategies WHERE owner_email=?", (owner_email,)).fetchone()[0]
            if count >= 1000:
                raise HTTPException(403, "Strategy archive limit reached (1000)")
        conn.execute("INSERT INTO strategies(id,owner_email,name,payload_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                     (strategy_id, owner_email, payload.name.strip(), serialized, now, now))
    return {"id": strategy_id, "name": payload.name.strip(), "archived_at": now}


@app.post("/api/strategies/import-mql5")
def import_mql5_strategy(payload: Mql5ImportRequest, request: Request):
    owner_email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, "/api/strategies/import-mql5", payload.model_dump())
    if Path(payload.filename).suffix.casefold() != ".mq5":
        raise HTTPException(422, "Choose an MQL5 Expert Advisor source file with the .mq5 extension.")
    try:
        analysis = analyze_mql5_source(payload.filename, payload.source)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    name = Path(payload.filename).name[:100]
    now = iso_now()
    plan_at_import = "local"
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if owner_email != "local" and not is_admin(owner_email):
            user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at FROM users WHERE email=?", (owner_email,)).fetchone()
            if not user:
                raise HTTPException(401, "User not found")
            plan = user["plan"]
            paid_active = user["subscription_status"] == "active" and plan in ("starter", "pro")
            if paid_active and user["subscription_expires_at"] and user["subscription_expires_at"] <= now:
                paid_active = False
            if paid_active and plan == "pro":
                plan_at_import = "pro"
            elif paid_active and plan == "starter":
                month_start = utc_now().strftime("%Y-%m-01T00:00:00Z")
                used = conn.execute("SELECT COUNT(*) FROM mql5_import_log WHERE owner_email=? AND created_at>=?", (owner_email, month_start)).fetchone()[0]
                if used >= 30:
                    raise HTTPException(403, "Your 30 MQL5 imports for this month have been used.")
                plan_at_import = "starter"
            elif user["trial_started_at"]:
                trial_start = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00"))
                if utc_now() >= trial_start + timedelta(days=15):
                    raise HTTPException(403, "Trial expired; upgrade to import MQL5 strategies.")
                used = conn.execute("SELECT COUNT(*) FROM mql5_import_log WHERE owner_email=? AND plan='trial'", (owner_email,)).fetchone()[0]
                if used >= 1:
                    raise HTTPException(403, "Your single Trial MQL5 import has been used. Upgrade to import more.")
                plan_at_import = "trial"
            else:
                raise HTTPException(403, "An active Trial or subscription is required to import MQL5 strategies.")
        elif owner_email != "local":
            plan_at_import = "pro"

        strategy_id = uuid.uuid4().hex
        strategy_payload = {"type": "external_mql5", "source": payload.source, "analysis": analysis,
                            "research_compatible": False}
        serialized = json.dumps(strategy_payload, ensure_ascii=False, allow_nan=False)
        if len(serialized.encode("utf-8")) > 64 * 1024:
            raise HTTPException(413, "MQL5 source and review record exceed the portfolio size limit.")
        conn.execute("INSERT INTO strategies(id,owner_email,name,payload_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                     (strategy_id, owner_email, name, serialized, now, now))
        conn.execute("INSERT INTO mql5_import_log(id,owner_email,strategy_id,plan,created_at) VALUES(?,?,?,?,?)",
                     (uuid.uuid4().hex, owner_email, strategy_id, plan_at_import, now))

    return {"id": strategy_id, "name": name, "analysis": analysis,
            "entitlement": entitlement(owner_email)}


@app.post("/api/strategies/import-pinescript")
def import_pinescript_strategy(payload: PineScriptImportRequest, request: Request):
    owner_email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, "/api/strategies/import-pinescript", payload.model_dump())
    if Path(payload.filename).suffix.casefold() not in (".pine", ".txt"):
        raise HTTPException(422, "Choose a Pine Script source file with the .pine or .txt extension.")
    try:
        analysis = analyze_pinescript_source(payload.filename, payload.source)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    name = Path(payload.filename).stem[:100] or "Imported Pine Script"
    now = iso_now()
    plan_at_import = "local"
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if owner_email != "local" and not is_admin(owner_email):
            user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at FROM users WHERE email=?", (owner_email,)).fetchone()
            if not user:
                raise HTTPException(401, "User not found")
            plan = user["plan"]
            paid_active = user["subscription_status"] == "active" and plan in ("starter", "pro")
            if paid_active and user["subscription_expires_at"] and user["subscription_expires_at"] <= now:
                paid_active = False
            if paid_active and plan == "pro":
                plan_at_import = "pro"
            elif paid_active and plan == "starter":
                month_start = utc_now().strftime("%Y-%m-01T00:00:00Z")
                used = conn.execute("SELECT COUNT(*) FROM mql5_import_log WHERE owner_email=? AND created_at>=?", (owner_email, month_start)).fetchone()[0]
                if used >= 30:
                    raise HTTPException(403, "Your 30 external strategy imports for this month have been used.")
                plan_at_import = "starter"
            elif user["trial_started_at"]:
                trial_start = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00"))
                if utc_now() >= trial_start + timedelta(days=15):
                    raise HTTPException(403, "Trial expired; upgrade to import external strategies.")
                used = conn.execute("SELECT COUNT(*) FROM mql5_import_log WHERE owner_email=? AND plan='trial'", (owner_email,)).fetchone()[0]
                if used >= 1:
                    raise HTTPException(403, "Your single Trial external strategy import has been used. Upgrade to import more.")
                plan_at_import = "trial"
            else:
                raise HTTPException(403, "An active Trial or subscription is required to import external strategies.")
        elif owner_email != "local":
            plan_at_import = "pro"

        strategy_id = uuid.uuid4().hex
        strategy_payload = {"type": "external_pinescript", "source": payload.source,
                            "analysis": analysis, "research_compatible": False}
        serialized = json.dumps(strategy_payload, ensure_ascii=False, allow_nan=False)
        if len(serialized.encode("utf-8")) > 320 * 1024:
            raise HTTPException(413, "Pine Script source and review record exceed the portfolio size limit.")
        conn.execute("INSERT INTO strategies(id,owner_email,name,payload_json,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                     (strategy_id, owner_email, name, serialized, now, now))
        # Pine and MQL5 imports share the existing external-strategy allowance.
        conn.execute("INSERT INTO mql5_import_log(id,owner_email,strategy_id,plan,created_at) VALUES(?,?,?,?,?)",
                     (uuid.uuid4().hex, owner_email, strategy_id, plan_at_import, now))

    return {"id": strategy_id, "name": name, "analysis": analysis,
            "entitlement": entitlement(owner_email)}


@app.put("/api/strategies/{strategy_id}/pinescript")
def update_pinescript_strategy(strategy_id: str, payload: PineScriptEditRequest, request: Request):
    owner_email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, f"/api/strategies/{strategy_id}/pinescript", payload.model_dump(), method="PUT")
    with db() as conn:
        row = conn.execute("SELECT name,payload_json FROM strategies WHERE id=? AND owner_email=?", (strategy_id, owner_email)).fetchone()
        if not row:
            raise HTTPException(404, "Imported Pine Script was not found in this account's archive.")
        strategy_payload = json.loads(row["payload_json"])
        if strategy_payload.get("type") != "external_pinescript":
            raise HTTPException(422, "Only an imported Pine Script source can be edited here.")
        try:
            analysis = analyze_pinescript_source(row["name"] + ".pine", payload.source)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        strategy_payload["source"] = payload.source
        strategy_payload["analysis"] = analysis
        serialized = json.dumps(strategy_payload, ensure_ascii=False, allow_nan=False)
        if len(serialized.encode("utf-8")) > 320 * 1024:
            raise HTTPException(413, "Pine Script source and review record exceed the portfolio size limit.")
        conn.execute("UPDATE strategies SET payload_json=?,updated_at=? WHERE id=? AND owner_email=?",
                     (serialized, iso_now(), strategy_id, owner_email))
    return {"id": strategy_id, "name": row["name"], "analysis": analysis}


@app.get("/api/strategies/{strategy_id}/pinescript/download")
def download_imported_pinescript(strategy_id: str, request: Request):
    owner_email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, f"/api/strategies/{strategy_id}/pinescript/download", method="GET")
    with db() as conn:
        row = conn.execute("SELECT name,payload_json FROM strategies WHERE id=? AND owner_email=?", (strategy_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Imported Pine Script was not found in this account's archive.")
    strategy_payload = json.loads(row["payload_json"])
    if strategy_payload.get("type") != "external_pinescript":
        raise HTTPException(422, "This archived strategy does not contain editable Pine Script source.")
    filename = re.sub(r"[^A-Za-z0-9_.-]", "_", row["name"]).strip("._")[:80] or "synbai-strategy"
    return Response(content=strategy_payload["source"], media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}.pine"'})


@app.delete("/api/strategies/{strategy_id}")
def delete_strategy(strategy_id: str, request: Request):
    owner_email = current_user(request)
    if _desktop_mode():
        if not re.fullmatch(r"[A-Fa-f0-9]{32}", strategy_id):
            raise HTTPException(404, "Archived strategy not found")
        return _desktop_proxy_session_request(request, f"/api/strategies/{strategy_id}", method="DELETE")
    with db() as conn:
        cursor = conn.execute("DELETE FROM strategies WHERE id=? AND owner_email=?", (strategy_id, owner_email))
    if not cursor.rowcount:
        raise HTTPException(404, "Archived strategy not found")
    return {"deleted": True}


@app.post("/api/exports")
def export_strategy(payload: ExportRequest, request: Request):
    email = current_user(request)
    if _desktop_mode():
        # Desktop runs are local, but archived strategies live in the account
        # service. MQL5 must use the same remote archive as Pine Script.
        return _desktop_proxy_session_request(request, "/api/exports", payload.model_dump())
    with db() as conn:
        row = conn.execute("SELECT name,payload_json FROM strategies WHERE id=? AND owner_email=?", (payload.strategy_id, email)).fetchone()
    if not row:
        raise HTTPException(404, "Archive the strategy before exporting")
    saved = json.loads(row["payload_json"])
    strategy = saved.get("strategy")
    if not isinstance(strategy, dict):
        raise HTTPException(422, "Archived strategy record has no serializable strategy specification")
    run_id = saved.get("run_id")
    if not run_id:
        raise HTTPException(422, "Export requires a completed, saved research run")
    run_result = _export_source_run(saved, run_id, email, strategy)
    try:
        ea = generate_ea(strategy, name=row["name"], strategy_id=payload.strategy_id,
                         risk_percent=payload.risk_percent, stop_loss_points=payload.stop_loss_points,
                         reward_risk=payload.reward_risk, max_spread_points=payload.max_spread_points,
                         trailing_stop_enabled=payload.trailing_stop_enabled,
                         trailing_stop_points=payload.trailing_stop_points,
                         time_filters=run_result.get("selection_config") or {})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    artifact_hash = hashlib.sha256(ea.encode("utf-8")).hexdigest()
    manifest = {
        "product": "SYNBAI Nexus", "manifest_version": 1, "artifact_sha256": artifact_hash,
        "artifact_filename": f"synbai-nexus-{artifact_hash[:12]}.mq5", "compiled": False,
        "live_trading_default": False, "strategy_name": row["name"], "strategy_id": payload.strategy_id,
        "strategy": strategy, "source_run_id": run_id, "dataset": run_result.get("dataset", {}).get("name"),
        "dataset_sha256": run_result.get("dataset", {}).get("sha256"),
        "engine_version": run_result.get("run", {}).get("engine_version"),
        "research_execution_costs": run_result.get("run", {}).get("execution_costs"),
        "export_risk_settings": {"risk_percent_equity": payload.risk_percent,
                                 "stop_loss_points": payload.stop_loss_points,
                                 "reward_risk": payload.reward_risk,
                                 "max_spread_points": payload.max_spread_points,
                                 "trailing_stop_enabled": payload.trailing_stop_enabled,
                                 "trailing_stop_points": payload.trailing_stop_points},
        "validation": {"is_metrics": run_result.get("is_metrics"), "validation_metrics":run_result.get("validation_metrics"),
                       "final_holdout_metrics":run_result.get("final_holdout_metrics"), "final_holdout":run_result.get("final_holdout"), "oos_metrics": run_result.get("oos_metrics"),
                       "monte_carlo": run_result.get("monte_carlo"), "wfo": run_result.get("wfo")},
        "limitations": ["MQL5 source has not been compiled by MetaEditor.",
                        "Python historical returns and EA execution/risk settings have not been parity-validated.",
                        "Historical statistics do not establish future profitability.",
                        "The application/publisher license and commercial distribution terms are not yet configured."],
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode("utf-8")
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    if _desktop_mode():
        desktop_session = getattr(request.state, "desktop_session", None)
        if not desktop_session:
            raise HTTPException(401, "Sign in again to reserve this export with your SYNBAI account")
        claim_id = hashlib.sha256((payload.strategy_id + ":" + artifact_hash).encode("utf-8")).hexdigest()
        _desktop_remote_request("/api/desktop/exports/reserve",
                                payload={"claim_id": claim_id, "artifact_hash": artifact_hash},
                                cookie=desktop_session["remote_cookie"], csrf=desktop_session.get("remote_csrf", ""))
    # Reserve quotas and artifact log atomically; re-downloading the same source hash is idempotent.
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT id,created_at FROM export_log WHERE owner_email=? AND strategy_id=? AND artifact_hash=?",
                                (email, payload.strategy_id, artifact_hash)).fetchone()
        if existing:
            return {"export_id": existing["id"], "download": f"/api/exports/{existing['id']}/download",
                    "manifest_download": f"/api/exports/{existing['id']}/manifest",
                    "artifact_sha256": artifact_hash, "manifest_sha256": manifest_hash,
                    "idempotent": True, "compiled": False, "live_trading_default": False}
        if email != "local":
            user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at FROM users WHERE email=?", (email,)).fetchone()
            if not user:
                raise HTTPException(401, "User not found")
            if user["subscription_status"] == "active" and user["plan"] in ("starter", "pro"):
                if user["subscription_expires_at"] and user["subscription_expires_at"] <= iso_now():
                    raise HTTPException(403, "Plan expired; renew your subscription to export strategies")
                cap = 30 if user["plan"] == "starter" else None
                plan = user["plan"]
            elif user["trial_started_at"]:
                trial_end = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00")) + timedelta(days=15)
                if utc_now() >= trial_end:
                    raise HTTPException(403, "Trial expired; an active subscription is required for MQL5 export")
                cap, plan = 1, "trial"
            else:
                raise HTTPException(403, "A verified login is required to start the 15-day trial")
            if plan == "trial":
                used = conn.execute("SELECT COUNT(*) FROM export_log WHERE owner_email=? AND plan='trial'", (email,)).fetchone()[0]
                quota_message = "Your one Trial strategy export has been used. Upgrade your plan to export again."
            elif plan == "starter":
                used = conn.execute("SELECT COUNT(*) FROM export_log WHERE owner_email=? AND date(created_at)>=date(?)", (email, utc_now().strftime("%Y-%m-01"))).fetchone()[0]
                quota_message = "Starter's 30 monthly strategy exports have been used. Upgrade to Pro for unlimited exports."
            else:
                used, quota_message = 0, ""
            if cap is not None and used >= cap:
                raise HTTPException(403, quota_message)
        else:
            plan = "local"
        export_id = uuid.uuid4().hex
        created = iso_now()
        owner_dir = EXPORT_DIR / hashlib.sha256(email.encode()).hexdigest()[:24]
        owner_dir.mkdir(parents=True, exist_ok=True)
        target = owner_dir / f"{artifact_hash}.mq5"
        if not target.exists():
            target.write_text(ea, encoding="utf-8")
        (owner_dir / f"{artifact_hash}.manifest.json").write_bytes(manifest_bytes)
        conn.execute("INSERT INTO export_log(id,owner_email,strategy_id,artifact_hash,created_at,plan) VALUES(?,?,?,?,?,?)",
                     (export_id, email, payload.strategy_id, artifact_hash, created, plan))
    return {"export_id": export_id, "download": f"/api/exports/{export_id}/download", "artifact_sha256": artifact_hash,
            "manifest_download": f"/api/exports/{export_id}/manifest", "manifest_sha256": manifest_hash,
            "idempotent": False, "compiled": False, "live_trading_default": False,
            "note": "MQL5 source is not MetaEditor-compiled or strategy-validated for live use."}


@app.post("/api/exports/pinescript")
def export_pinescript_strategy(payload: PineScriptExportRequest, request: Request):
    email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, "/api/exports/pinescript", payload.model_dump())
    with db() as conn:
        row = conn.execute("SELECT name,payload_json FROM strategies WHERE id=? AND owner_email=?", (payload.strategy_id, email)).fetchone()
    if not row:
        raise HTTPException(404, "Archive the strategy before exporting")
    saved = json.loads(row["payload_json"])
    strategy = saved.get("strategy")
    if not isinstance(strategy, dict):
        raise HTTPException(422, "Pine export requires an archived SYNBAI research strategy")
    run_id = saved.get("run_id")
    if not run_id:
        raise HTTPException(422, "Pine export requires a completed, saved research run")
    run_result = _export_source_run(saved, run_id, email, strategy)
    try:
        source = generate_pinescript(strategy, name=row["name"], strategy_id=payload.strategy_id, time_filters=run_result.get("selection_config") or {})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    artifact_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
    owner_dir = EXPORT_DIR / hashlib.sha256(email.encode()).hexdigest()[:24]
    target = owner_dir / f"{artifact_hash}.pine"
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT id FROM export_log WHERE owner_email=? AND strategy_id=? AND artifact_hash=?",
                                (email, payload.strategy_id, artifact_hash)).fetchone()
        if existing:
            if not target.exists():
                owner_dir.mkdir(parents=True, exist_ok=True)
                target.write_text(source, encoding="utf-8")
            return {"export_id": existing["id"], "download": f"/api/exports/{existing['id']}/pinescript",
                    "artifact_sha256": artifact_hash, "idempotent": True, "compiled": False,
                    "note": "Add this source to a TradingView chart and compile it in Pine Editor before use or publication."}
        plan = "local"
        if email != "local":
            user = conn.execute("SELECT plan,subscription_status,trial_started_at,subscription_expires_at FROM users WHERE email=?", (email,)).fetchone()
            if not user:
                raise HTTPException(401, "User not found")
            if user["subscription_status"] == "active" and user["plan"] in ("starter", "pro"):
                if user["subscription_expires_at"] and user["subscription_expires_at"] <= iso_now():
                    raise HTTPException(403, "Plan expired; renew your subscription to export strategies")
                cap = 30 if user["plan"] == "starter" else None
                plan = user["plan"]
            elif user["trial_started_at"]:
                trial_end = datetime.fromisoformat(user["trial_started_at"].replace("Z", "+00:00")) + timedelta(days=15)
                if utc_now() >= trial_end:
                    raise HTTPException(403, "Trial expired; an active subscription is required for strategy export")
                cap, plan = 1, "trial"
            else:
                raise HTTPException(403, "A verified login is required to start the 15-day trial")
            if plan == "trial":
                used = conn.execute("SELECT COUNT(*) FROM export_log WHERE owner_email=? AND plan='trial'", (email,)).fetchone()[0]
                quota_message = "Your one Trial strategy export has been used. Upgrade your plan to export again."
            elif plan == "starter":
                used = conn.execute("SELECT COUNT(*) FROM export_log WHERE owner_email=? AND date(created_at)>=date(?)", (email, utc_now().strftime("%Y-%m-01"))).fetchone()[0]
                quota_message = "Starter's 30 monthly strategy exports have been used. Upgrade to Pro for unlimited exports."
            else:
                used, quota_message = 0, ""
            if cap is not None and used >= cap:
                raise HTTPException(403, quota_message)
        owner_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
        export_id = uuid.uuid4().hex
        conn.execute("INSERT INTO export_log(id,owner_email,strategy_id,artifact_hash,created_at,plan) VALUES(?,?,?,?,?,?)",
                     (export_id, email, payload.strategy_id, artifact_hash, iso_now(), plan))
    return {"export_id": export_id, "download": f"/api/exports/{export_id}/pinescript",
            "artifact_sha256": artifact_hash, "idempotent": False, "compiled": False,
            "note": "Add this source to a TradingView chart and compile it in Pine Editor before use or publication."}


@app.get("/api/exports/{export_id}/pinescript")
def download_pinescript_export(export_id: str, request: Request):
    email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, f"/api/exports/{export_id}/pinescript", method="GET")
    with db() as conn:
        row = conn.execute("SELECT artifact_hash,strategy_id FROM export_log WHERE id=? AND owner_email=?", (export_id, email)).fetchone()
    if not row:
        raise HTTPException(404, "Export not found")
    owner_dir = EXPORT_DIR / hashlib.sha256(email.encode()).hexdigest()[:24]
    path = owner_dir / f"{row['artifact_hash']}.pine"
    if not path.is_file():
        raise HTTPException(404, "Pine Script export artifact is missing")
    return FileResponse(path, media_type="text/plain", filename=f"synbai-nexus-{row['strategy_id'][:8]}.pine")


@app.get("/api/exports/{export_id}/download")
def download_export(export_id: str, request: Request):
    email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, f"/api/exports/{export_id}/download", method="GET")
    with db() as conn:
        row = conn.execute("SELECT artifact_hash FROM export_log WHERE id=? AND owner_email=?", (export_id, email)).fetchone()
    if not row:
        raise HTTPException(404, "Export not found")
    owner_dir = EXPORT_DIR / hashlib.sha256(email.encode()).hexdigest()[:24]
    path = owner_dir / f"{row['artifact_hash']}.mq5"
    if not path.is_file():
        raise HTTPException(404, "Export artifact is missing")
    return FileResponse(path, media_type="text/plain", filename=f"synbai-nexus-{row['artifact_hash'][:12]}.mq5")


@app.get("/api/exports/{export_id}/manifest")
def download_export_manifest(export_id: str, request: Request):
    email = current_user(request)
    if _desktop_mode():
        return _desktop_proxy_session_request(request, f"/api/exports/{export_id}/manifest", method="GET")
    with db() as conn:
        row = conn.execute("SELECT artifact_hash FROM export_log WHERE id=? AND owner_email=?", (export_id, email)).fetchone()
    if not row:
        raise HTTPException(404, "Export not found")
    owner_dir = EXPORT_DIR / hashlib.sha256(email.encode()).hexdigest()[:24]
    path = owner_dir / f"{row['artifact_hash']}.manifest.json"
    if not path.is_file():
        raise HTTPException(404, "Export manifest is missing")
    return FileResponse(path, media_type="application/json", filename=f"synbai-nexus-{row['artifact_hash'][:12]}.manifest.json")


def _require_website_billing(manage_existing: bool = False):
    if os.getenv("SYNBAI_DESKTOP") == "1":
        raise HTTPException(403, "Subscriptions must be purchased or managed on fxsynbai.eu using your account email.")
    if not manage_existing:
        raise HTTPException(410, "SYNBAI Nexus is Free Forever. New paid checkouts are closed.")


@app.post("/api/billing/checkout")
def billing_checkout(payload: CheckoutRequest, request: Request):
    _require_website_billing()
    email = current_user(request)
    provider = os.getenv("PAYMENT_PROVIDER", "").lower()
    if not provider:
        raise HTTPException(503, "Billing provider and monthly prices are not configured; checkout is disabled")
    if provider != "stripe":
        raise HTTPException(503, "Configured billing provider adapter is not available")
    secret = os.getenv("STRIPE_SECRET_KEY")
    price_suffix = "ANNUAL" if payload.interval == "annual" else "MONTHLY"
    price_id = os.getenv(f"STRIPE_PRICE_{payload.plan.upper()}_{price_suffix}") or (os.getenv(f"STRIPE_PRICE_{payload.plan.upper()}") if payload.interval == "monthly" else None)
    if not secret or not price_id:
        raise HTTPException(503, "Stripe secret and server-side monthly price IDs are required")
    reservation_id = ""
    try:
        client = _stripe_client()
        price = client.v1.prices.retrieve(price_id)
        expected_amount = {("starter", "monthly"): 2000, ("pro", "monthly"): 4000,
                           ("starter", "annual"): 24000, ("pro", "annual"): 48000}[(payload.plan, payload.interval)]
        recurring = _stripe_value(price, "recurring")
        expected_interval = "year" if payload.interval == "annual" else "month"
        if (not _stripe_value(price, "active") or _stripe_value(price, "currency") != "usd"
                or _stripe_value(price, "unit_amount") != expected_amount or not recurring
                or _stripe_value(recurring, "interval") != expected_interval):
            raise HTTPException(503, f"Stripe {payload.plan.title()} {payload.interval} price must be active USD ${expected_amount / 100:.2f} recurring per {expected_interval}")
        with db() as conn:
            active = conn.execute("SELECT provider_subscription_id,plan FROM subscriptions WHERE owner_email=? AND status IN ('active','trialing','past_due') ORDER BY updated_at DESC LIMIT 1", (email,)).fetchone()
            account_plan = conn.execute("SELECT plan,subscription_status,subscription_expires_at FROM users WHERE email=?", (email,)).fetchone()
        account_active = bool(account_plan and account_plan["subscription_status"] == "active" and account_plan["plan"] in ("starter", "pro") and (not account_plan["subscription_expires_at"] or account_plan["subscription_expires_at"] > iso_now()))
        if active or account_active:
            existing_plan = active["plan"] if active else account_plan["plan"]
            if existing_plan == "starter" and payload.plan == "pro":
                raise HTTPException(409, "Use the $17 Starter-to-Pro upgrade button for the first-month $37 total.")
            raise HTTPException(409, "An existing paid plan is already linked. Use Manage Subscription.")
        with db() as conn:
            affiliate_email = _attach_referral(conn, email, payload.affiliate_code)
        customer_id = _stripe_customer_id(client, email)
        metadata = {"owner_email": email, "plan": payload.plan, "billing_interval": payload.interval}
        subscription_metadata = dict(metadata)
        if affiliate_email:
            metadata["affiliate_email"] = affiliate_email
            subscription_metadata["affiliate_email"] = affiliate_email
        params = {
            "mode": "subscription", "customer": customer_id,
            "line_items": [{"price": price_id, "quantity": 1}],
            "managed_payments": {"enabled": False},
            "automatic_tax": {"enabled": False},
            "success_url": PUBLIC_BASE_URL + "/account/?checkout=success",
            "cancel_url": PUBLIC_BASE_URL + "/account/?checkout=cancel",
            "client_reference_id": email, "metadata": metadata,
            "subscription_data": {"metadata": subscription_metadata},
            "integration_identifier": _stripe_integration_identifier(),
        }
        params["discounts"] = _stripe_checkout_discounts(client, payload.plan, payload.interval, bool(affiliate_email))
        credit_amount = 0
        if payload.use_application_credit:
            base_amount = int(_stripe_value(price, "unit_amount") or 0)
            launch_percent = _billing_discount_percent(payload.plan,payload.interval)
            after_plan_discount = int(Decimal(base_amount*(100-launch_percent)/100).quantize(Decimal("1"),rounding=ROUND_HALF_UP))
            max_credit = int(Decimal(after_plan_discount*(90 if affiliate_email else 100)/100).quantize(Decimal("1"),rounding=ROUND_HALF_UP))
            with db() as conn:
                reservation_id,credit_amount = _reserve_application_credit(conn,email,max_credit)
            if not reservation_id:
                raise HTTPException(409,"There is no available Application Credit to apply to this checkout")
            params["discounts"].append({"coupon":_application_credit_coupon(client,reservation_id,credit_amount)})
            params["metadata"]["application_credit_reservation_id"] = reservation_id
        session = client.v1.checkout.sessions.create(params)
        if reservation_id:
            subscription_id=_stripe_customer_ref(_stripe_value(session, "subscription"))
            with db() as conn:
                conn.execute("UPDATE affiliate_credit_reservations SET checkout_session_id=?,subscription_id=?,updated_at=? WHERE id=? AND status='reserved'", (str(session.id),subscription_id or None,iso_now(),reservation_id))
        return {"checkout_url": session.url, "session_id": session.id}
    except HTTPException:
        if reservation_id:
            with db() as conn:
                conn.execute("UPDATE affiliate_credit_reservations SET status='released',updated_at=? WHERE id=? AND status='reserved' AND checkout_session_id IS NULL", (iso_now(),reservation_id))
        raise
    except ImportError as exc:
        raise HTTPException(503, "Install stripe to enable the configured Stripe adapter") from exc
    except Exception as exc:
        if reservation_id:
            with db() as conn:
                conn.execute("UPDATE affiliate_credit_reservations SET status='released',updated_at=? WHERE id=? AND status='reserved' AND checkout_session_id IS NULL", (iso_now(),reservation_id))
        raise HTTPException(502, f"Billing provider request failed: {exc}") from exc


@app.post("/api/billing/lifetime/checkout")
def billing_lifetime_checkout(payload: LifetimeCheckoutRequest, request: Request):
    _require_website_billing()
    email = current_user(request)
    if is_admin(email):
        raise HTTPException(409, "Your administrator account already includes Pro Lifetime access.")
    if os.getenv("PAYMENT_PROVIDER","").lower() != "stripe":
        raise HTTPException(503,"Stripe billing is not configured")
    price_id = os.getenv(f"STRIPE_PRICE_{payload.plan.upper()}_LIFETIME","").strip()
    if not os.getenv("STRIPE_SECRET_KEY") or not price_id:
        raise HTTPException(503,f"Configure the Stripe {payload.plan.title()} Lifetime Price ID before enabling this checkout")
    reservation_id = ""
    try:
        client = _stripe_client()
        price = client.v1.prices.retrieve(price_id)
        expected_amount = {"starter":29900,"pro":49900}[payload.plan]
        if (not _stripe_value(price, "active") or _stripe_value(price, "currency") != "usd"
                or _stripe_value(price, "unit_amount") != expected_amount or _stripe_value(price, "recurring")):
            raise HTTPException(503,f"Stripe {payload.plan.title()} Lifetime must be active, one-time USD ${expected_amount/100:.2f}")
        with db() as conn:
            active = conn.execute("SELECT provider_subscription_id FROM subscriptions WHERE owner_email=? AND status IN ('active','trialing','past_due') LIMIT 1",(email,)).fetchone()
            account = conn.execute("SELECT plan,subscription_status,subscription_expires_at,billing_interval FROM users WHERE email=?",(email,)).fetchone()
            lifetime_owned = bool(account and account["subscription_status"]=="active" and account["billing_interval"]=="lifetime" and account["plan"] in ("starter","pro"))
            account_active = bool(account and account["subscription_status"]=="active" and account["plan"] in ("starter","pro") and (account["billing_interval"]=="lifetime" or not account["subscription_expires_at"] or account["subscription_expires_at"]>iso_now()))
        if lifetime_owned:
            raise HTTPException(409,"This account already has Lifetime access")
        if active or account_active:
            raise HTTPException(409,"An active paid plan is already linked. Manage or cancel it before purchasing Lifetime.")
        customer_id = _stripe_customer_id(client,email)
        params = {"mode":"payment","customer":customer_id,"line_items":[{"price":price_id,"quantity":1}],
                  "managed_payments":{"enabled":False},
                  "automatic_tax":{"enabled":False},
                  "success_url":PUBLIC_BASE_URL+"/account/?lifetime=success","cancel_url":PUBLIC_BASE_URL+"/pricing/?lifetime=cancel",
                  "client_reference_id":email,"metadata":{"owner_email":email,"lifetime_plan":payload.plan},
                  "integration_identifier":_stripe_integration_identifier()}
        if payload.use_application_credit:
            with db() as conn:
                reservation_id,credit_amount=_reserve_application_credit(conn,email,expected_amount)
            if not reservation_id:
                raise HTTPException(409,"There is no available Application Credit to apply to this Lifetime checkout")
            params["discounts"]=[{"coupon":_application_credit_coupon(client,reservation_id,credit_amount)}]
            params["metadata"]["application_credit_reservation_id"]=reservation_id
        session=client.v1.checkout.sessions.create(params)
        with db() as conn:
            conn.execute("INSERT INTO lifetime_checkouts(checkout_session_id,owner_email,plan,status,credit_reservation_id,created_at) VALUES(?,?,?,'pending',?,?)",
                         (str(session.id),email,payload.plan,reservation_id or None,iso_now()))
            if reservation_id:
                conn.execute("UPDATE affiliate_credit_reservations SET checkout_session_id=?,updated_at=? WHERE id=? AND status='reserved'",(str(session.id),iso_now(),reservation_id))
        return {"checkout_url":session.url,"session_id":session.id,"plan":payload.plan+"_lifetime","amount_usd":expected_amount/100}
    except HTTPException:
        if reservation_id:
            with db() as conn:
                conn.execute("UPDATE affiliate_credit_reservations SET status='released',updated_at=? WHERE id=? AND status='reserved' AND checkout_session_id IS NULL",(iso_now(),reservation_id))
        raise
    except Exception as exc:
        if reservation_id:
            with db() as conn:
                conn.execute("UPDATE affiliate_credit_reservations SET status='released',updated_at=? WHERE id=? AND status='reserved' AND checkout_session_id IS NULL",(iso_now(),reservation_id))
        raise HTTPException(502,f"Lifetime checkout could not be created: {exc}") from exc


@app.post("/api/billing/upgrade")
def billing_upgrade(request: Request):
    _require_website_billing()
    email = current_user(request)
    if os.getenv("PAYMENT_PROVIDER", "").lower() != "stripe":
        raise HTTPException(503, "Stripe billing is not configured")
    secret = os.getenv("STRIPE_SECRET_KEY")
    starter_price = os.getenv("STRIPE_PRICE_STARTER")
    pro_price = os.getenv("STRIPE_PRICE_PRO")
    upgrade_price = os.getenv("STRIPE_PRICE_UPGRADE_STARTER_PRO")
    if not all((secret, starter_price, pro_price, upgrade_price)):
        raise HTTPException(503, "Stripe Starter, Pro, and $17 upgrade price IDs must be configured")
    with db() as conn:
        subscription = conn.execute("SELECT provider_subscription_id,plan,status,billing_interval FROM subscriptions WHERE owner_email=? AND status='active' ORDER BY updated_at DESC LIMIT 1", (email,)).fetchone()
        pending = conn.execute("SELECT checkout_session_id FROM upgrade_checkouts WHERE owner_email=? AND status='pending'", (email,)).fetchone()
    if not subscription or subscription["plan"] != "starter":
        raise HTTPException(403, "The $17 upgrade is available only to active Starter subscribers. Trial users can buy Pro for $40/month.")
    if subscription["billing_interval"] != "monthly":
        raise HTTPException(409, "The $17 upgrade applies to monthly Starter subscriptions. Annual Starter upgrades need a separate annual price calculation.")
    try:
        client = _stripe_client()
        if pending:
            prior = client.v1.checkout.sessions.retrieve(pending["checkout_session_id"])
            if _stripe_value(prior, "status") == "open" and _stripe_value(prior, "url"):
                return {"checkout_url": prior.url, "session_id": prior.id, "upgrade_amount_usd": 17}
            if _stripe_value(prior, "status") == "complete":
                raise HTTPException(409, "The previous upgrade payment is being applied. Refresh your plan status shortly.")
        price = client.v1.prices.retrieve(upgrade_price)
        if (not _stripe_value(price, "active") or _stripe_value(price, "currency") != "usd"
                or _stripe_value(price, "unit_amount") != 1700 or _stripe_value(price, "recurring")):
            raise HTTPException(503, "The Starter-to-Pro upgrade price must be an active, one-time USD $17 price")
        pro = client.v1.prices.retrieve(pro_price)
        if (not _stripe_value(pro, "active") or _stripe_value(pro, "currency") != "usd"
                or _stripe_value(pro, "unit_amount") != 4000 or not _stripe_value(pro, "recurring")
                or _stripe_value(_stripe_value(pro, "recurring"), "interval") != "month"):
            raise HTTPException(503, "Stripe Pro must be configured as USD $40/month")
        starter = client.v1.prices.retrieve(starter_price)
        if (not _stripe_value(starter, "active") or _stripe_value(starter, "currency") != "usd"
                or _stripe_value(starter, "unit_amount") != 2000 or not _stripe_value(starter, "recurring")
                or _stripe_value(_stripe_value(starter, "recurring"), "interval") != "month"):
            raise HTTPException(503, "Stripe Starter must be configured as USD $20/month")
        remote_sub = client.v1.subscriptions.retrieve(subscription["provider_subscription_id"])
        customer = _stripe_value(remote_sub, "customer")
        customer_id = _stripe_customer_ref(customer)
        session = client.v1.checkout.sessions.create({
            "mode": "payment", "customer": customer_id,
            "line_items": [{"price": upgrade_price, "quantity": 1}],
            "managed_payments": {"enabled": False},
            "automatic_tax": {"enabled": False},
            "allow_promotion_codes": True,
            "success_url": PUBLIC_BASE_URL + "/account/?upgrade=success",
            "cancel_url": PUBLIC_BASE_URL + "/account/?upgrade=cancel",
            "client_reference_id": email,
            "metadata": {"owner_email": email, "upgrade": "starter_to_pro", "subscription_id": subscription["provider_subscription_id"]},
            "integration_identifier": _stripe_integration_identifier(),
        })
        with db() as conn:
            conn.execute("INSERT INTO upgrade_checkouts(owner_email,checkout_session_id,subscription_id,status,created_at) VALUES(?,?,?,'pending',?) ON CONFLICT(owner_email) DO UPDATE SET checkout_session_id=excluded.checkout_session_id,subscription_id=excluded.subscription_id,status='pending',created_at=excluded.created_at",
                         (email, session.id, subscription["provider_subscription_id"], iso_now()))
        return {"checkout_url": session.url, "session_id": session.id, "upgrade_amount_usd": 17, "next_monthly_price_usd": 40}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Stripe upgrade checkout failed: {exc}") from exc


_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _base58_encode(value: bytes) -> str:
    number = int.from_bytes(value, "big")
    encoded = ""
    while number:
        number, remainder = divmod(number, 58)
        encoded = _BASE58_ALPHABET[remainder] + encoded
    zeroes = len(value) - len(value.lstrip(b"\x00"))
    return "1" * zeroes + (encoded or ("" if zeroes else "1"))


def _base58_decode(value: str) -> bytes:
    number = 0
    for char in value:
        digit = _BASE58_ALPHABET.find(char)
        if digit < 0:
            raise ValueError("Invalid Solana base58 address")
        number = number * 58 + digit
    raw = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    return b"\x00" * (len(value) - len(value.lstrip("1"))) + raw


def _new_solana_reference() -> str:
    reference = _base58_encode(secrets.token_bytes(32))
    if len(_base58_decode(reference)) != 32:
        raise RuntimeError("Could not create a Solana payment reference")
    return reference


def _solana_rpc(method: str, params: list) -> dict:
    if not SOLANA_RPC_URL.startswith("https://"):
        raise HTTPException(503, "A production HTTPS Solana RPC endpoint is required")
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    request = urllib.request.Request(SOLANA_RPC_URL, data=body,
                                    headers={"Content-Type": "application/json", "Accept": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = json.loads(response.read(1_000_001).decode("utf-8"))
        if payload.get("error") or "result" not in payload:
            raise ValueError(str(payload.get("error") or "Missing Solana RPC result"))
        return payload["result"]
    except Exception as exc:
        raise HTTPException(502, "Solana payment verification is temporarily unavailable") from exc


def _solana_payment_uri(wallet: str, amount: str, asset: str, reference: str, message: str) -> str:
    query = {"amount": amount, "reference": reference, "label": "SYNBAI Nexus", "message": message}
    if asset == "USDC":
        query["spl-token"] = SOLANA_USDC_MINT
    return f"solana:{wallet}?{urllib.parse.urlencode(query)}"


def _crypto_usd_amount(plan: str, interval: str, affiliate_email: str | None) -> int:
    amount = {("starter", "monthly"): 2000, ("pro", "monthly"): 4000,
              ("starter", "annual"): 24000, ("pro", "annual"): 48000}[(plan, interval)]
    amount = int(Decimal(amount * (100 - _billing_discount_percent(plan, interval)) / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return int(Decimal(amount * 0.90).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if affiliate_email else amount


def _create_solana_payment(email: str, plan: str, interval: str, asset: str,
                           amount_cents: int, affiliate_email: str | None) -> dict:
    if asset not in ("USDC", "SOL") or not SOLANA_MERCHANT_WALLET or not SOLANA_RPC_URL:
        raise HTTPException(503, "Solana payments require a merchant wallet and HTTPS RPC endpoint")
    try:
        if len(_base58_decode(SOLANA_MERCHANT_WALLET)) != 32:
            raise ValueError("Merchant address must be a Solana public key")
    except ValueError as exc:
        raise HTTPException(503, "The configured Solana merchant wallet is invalid") from exc
    usd_amount = Decimal(amount_cents) / Decimal(100)
    if asset == "USDC":
        token_amount = usd_amount.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    else:
        try:
            price_headers = {"Accept": "application/json"}
            if COINGECKO_API_KEY:
                price_headers["x-cg-demo-api-key"] = COINGECKO_API_KEY
            req = urllib.request.Request(SOLANA_PAYMENT_PRICE_SOURCE, headers=price_headers)
            with urllib.request.urlopen(req, timeout=8) as response:
                quote = json.loads(response.read(100_001).decode("utf-8"))
            sol_price_usd = Decimal(str(quote["solana"]["usd"]))
            if sol_price_usd <= 0:
                raise ValueError("Invalid SOL/USD quote")
        except Exception as exc:
            raise HTTPException(503, "A current SOL/USD quote is unavailable; choose USDC or try again") from exc
        token_amount = (usd_amount / sol_price_usd).quantize(Decimal("0.000000001"), rounding=ROUND_HALF_UP)
    if token_amount <= 0:
        raise HTTPException(503, "Calculated Solana payment amount is invalid")
    invoice_id, reference = uuid.uuid4().hex, _new_solana_reference()
    expires_at = (utc_now() + timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    amount_text = format(token_amount, "f")
    description = f"SYNBAI Nexus {plan.replace('_', ' ').title()} {interval} · {invoice_id[:8]}"
    payment_uri = _solana_payment_uri(SOLANA_MERCHANT_WALLET, amount_text, asset, reference, description)
    with db() as conn:
        conn.execute("INSERT INTO crypto_invoices(invoice_id,owner_email,plan,amount_cents,status,created_at,billing_interval,affiliate_email,asset,quoted_amount,reference,expires_at) VALUES(?,?,?,?,'new',?,?,?,?,?,?,?)",
                     (invoice_id, email, plan, amount_cents, iso_now(), interval, affiliate_email, asset, amount_text, reference, expires_at))
    return {"checkout_url": payment_uri, "payment_uri": payment_uri, "invoice_id": invoice_id,
            "plan": plan, "interval": interval, "asset": asset, "amount": amount_text,
            "amount_usd": float(usd_amount), "recipient": SOLANA_MERCHANT_WALLET,
            "reference": reference, "expires_at": expires_at,
            "renewal": "manual; access starts after finalized Solana payment"}


@app.post("/api/billing/crypto/checkout")
def crypto_checkout(payload: CryptoCheckoutRequest, request: Request):
    _require_website_billing()
    email = current_user(request)
    with db() as conn:
        user = conn.execute("SELECT plan,subscription_status,subscription_expires_at,payment_provider,billing_interval FROM users WHERE email=?", (email,)).fetchone()
        active = bool(user and user["subscription_status"] == "active" and user["plan"] in ("starter", "pro") and (not user["subscription_expires_at"] or user["subscription_expires_at"] > iso_now()))
        if active and user["plan"] == "pro":
            raise HTTPException(409, "Pro is already active on this account.")
        if active and user["plan"] == "starter" and payload.plan == "starter":
            raise HTTPException(409, "Starter is already active. Renew near expiry or choose the Starter-to-Pro upgrade.")
        if active and user["plan"] == "starter" and payload.plan == "pro":
            raise HTTPException(409, "Use the Starter-to-Pro upgrade option.")
    with db() as conn:
        affiliate_email = _attach_referral(conn, email, payload.affiliate_code)
    amount_cents = _crypto_usd_amount(payload.plan, payload.interval, affiliate_email)
    return _create_solana_payment(email, payload.plan, payload.interval, payload.asset, amount_cents, affiliate_email)


@app.post("/api/billing/crypto/upgrade")
def crypto_upgrade(payload: CryptoUpgradeRequest, request: Request):
    _require_website_billing()
    email = current_user(request)
    with db() as conn:
        user = conn.execute("SELECT plan,subscription_status,subscription_expires_at,payment_provider,billing_interval FROM users WHERE email=?", (email,)).fetchone()
    if not user or user["plan"] != "starter" or user["subscription_status"] != "active" or user["payment_provider"] != "solana" or (user["subscription_expires_at"] and user["subscription_expires_at"] <= iso_now()):
        raise HTTPException(403, "The crypto upgrade is available only to active Solana-paid Starter subscribers.")
    if user["billing_interval"] != "monthly":
        raise HTTPException(409, "Crypto Starter-to-Pro upgrade is available for monthly Starter only.")
    return _create_solana_payment(email, "pro_upgrade", "monthly", payload.asset, 1700, None)


def _validate_solana_payment(payment: sqlite3.Row, signature: str) -> bool:
    transaction = _solana_rpc("getTransaction", [signature, {"encoding": "jsonParsed", "commitment": "finalized", "maxSupportedTransactionVersion": 0}])
    if not transaction or not transaction.get("meta") or transaction["meta"].get("err") is not None:
        return False
    message = ((transaction.get("transaction") or {}).get("message") or {})
    keys = message.get("accountKeys") or []
    public_keys = [str(item.get("pubkey")) if isinstance(item, dict) else str(item) for item in keys]
    if payment["reference"] not in public_keys:
        return False
    if payment["asset"] == "SOL":
        try:
            receiver_index = public_keys.index(SOLANA_MERCHANT_WALLET)
            pre = int(transaction["meta"]["preBalances"][receiver_index])
            post = int(transaction["meta"]["postBalances"][receiver_index])
            expected = int(Decimal(payment["quoted_amount"]) * Decimal(1_000_000_000))
            return post - pre >= expected
        except (ValueError, IndexError, KeyError, TypeError):
            return False
    pre_by_index = {int(item["accountIndex"]): int(item["uiTokenAmount"]["amount"])
                    for item in transaction["meta"].get("preTokenBalances", [])
                    if item.get("mint") == SOLANA_USDC_MINT and item.get("owner") == SOLANA_MERCHANT_WALLET}
    post_by_index = {int(item["accountIndex"]): int(item["uiTokenAmount"]["amount"])
                     for item in transaction["meta"].get("postTokenBalances", [])
                     if item.get("mint") == SOLANA_USDC_MINT and item.get("owner") == SOLANA_MERCHANT_WALLET}
    received = sum(value - pre_by_index.get(index, 0) for index, value in post_by_index.items())
    expected = int(Decimal(payment["quoted_amount"]) * Decimal(1_000_000))
    return received >= expected


@app.get("/api/billing/crypto/status/{invoice_id}")
def solana_payment_status(invoice_id: str, request: Request):
    email = current_user(request)
    with db() as conn:
        payment = conn.execute("SELECT * FROM crypto_invoices WHERE invoice_id=? AND owner_email=?", (invoice_id, email)).fetchone()
    if not payment:
        raise HTTPException(404, "Solana payment order not found")
    if payment["status"] == "settled":
        return {"status": "paid", "asset": payment["asset"], "signature": payment["tx_signature"]}
    if payment["status"] != "new":
        return {"status": payment["status"]}
    signatures = _solana_rpc("getSignaturesForAddress", [payment["reference"], {"limit": 20, "commitment": "finalized"}])
    paid_signature = next((str(row.get("signature")) for row in signatures if row.get("err") is None and row.get("confirmationStatus") == "finalized" and _validate_solana_payment(payment, str(row.get("signature", "")))), None)
    if not paid_signature:
        if payment["expires_at"] and payment["expires_at"] <= iso_now():
            with db() as conn:
                conn.execute("UPDATE crypto_invoices SET status='expired' WHERE invoice_id=? AND status='new'", (invoice_id,))
            return {"status": "expired"}
        return {"status": "pending", "expires_at": payment["expires_at"]}
    now = iso_now()
    with db() as conn:
        already = conn.execute("SELECT status FROM crypto_invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
        if not already or already["status"] != "new":
            return {"status": "paid" if already and already["status"] == "settled" else "pending"}
        user = conn.execute("SELECT plan,subscription_expires_at FROM users WHERE email=?", (email,)).fetchone()
        if payment["plan"] == "pro_upgrade":
            cursor = conn.execute("UPDATE users SET plan='pro',subscription_status='active',payment_provider='solana' WHERE email=? AND plan='starter' AND subscription_status='active' AND payment_provider='solana'", (email,))
            if not cursor.rowcount:
                raise HTTPException(409, "Starter plan is no longer eligible for the upgrade")
        else:
            previous_expiry = user["subscription_expires_at"] if user else None
            start_at = max(now, previous_expiry) if previous_expiry and previous_expiry > now else now
            access_days = 365 if payment["billing_interval"] == "annual" else 30
            expiry = (datetime.fromisoformat(start_at.replace("Z", "+00:00")) + timedelta(days=access_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute("UPDATE users SET plan=?,subscription_status='active',payment_provider='solana',subscription_expires_at=?,billing_interval=? WHERE email=?", (payment["plan"], expiry, payment["billing_interval"], email))
            _record_affiliate_commission(conn, payment["affiliate_email"], email, "solana:" + invoice_id, payment["amount_cents"], "usd")
        conn.execute("UPDATE crypto_invoices SET status='settled',settled_at=?,tx_signature=? WHERE invoice_id=?", (now, paid_signature, invoice_id))
        conn.execute("INSERT OR IGNORE INTO billing_events(provider_event_id,received_at) VALUES(?,?)", ("solana:" + paid_signature, now))
    return {"status": "paid", "asset": payment["asset"], "signature": paid_signature}


@app.post("/api/billing/portal")
def billing_portal(request: Request):
    _require_website_billing(manage_existing=True)
    email = current_user(request)
    with db() as conn:
        user = conn.execute("SELECT payment_provider,stripe_customer_id,billing_interval FROM users WHERE email=?", (email,)).fetchone()
        subscription = conn.execute("SELECT provider_subscription_id FROM subscriptions WHERE owner_email=? AND status IN ('active','trialing','past_due') ORDER BY updated_at DESC LIMIT 1", (email,)).fetchone()
    if user and user["payment_provider"] == "btcpay":
        return {"portal_url": None, "message": "BTCPay subscriptions renew manually. Choose the same plan from Account / Plan to extend access."}
    if user and user["billing_interval"] == "lifetime":
        return {"portal_url": None, "message": "Your Lifetime plan has no recurring subscription to manage."}
    if os.getenv("PAYMENT_PROVIDER", "").lower() != "stripe" or not os.getenv("STRIPE_SECRET_KEY"):
        raise HTTPException(503, "Billing provider is not configured")
    try:
        client = _stripe_client()
        customer_id = str(user["stripe_customer_id"] or "") if user else ""
        if not customer_id and subscription:
            remote_sub = client.v1.subscriptions.retrieve(subscription["provider_subscription_id"])
            customer_id = _stripe_customer_ref(_stripe_value(remote_sub, "customer"))
            if customer_id:
                with db() as conn:
                    conn.execute("UPDATE users SET stripe_customer_id=? WHERE email=?", (customer_id, email))
        if not customer_id:
            raise HTTPException(404, "No billing customer exists for this account")
        portal = client.v1.billing_portal.sessions.create({"customer": customer_id, "return_url": PUBLIC_BASE_URL + "/account/"})
        return {"portal_url": portal.url}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Billing provider request failed: {exc}") from exc


@app.post("/api/admin/billing/cancel-renewals")
def cancel_paid_renewals(request: Request):
    """Stop future Stripe renewals while preserving each paid-through access period."""
    email = current_user(request)
    if not is_admin(email):
        raise HTTPException(403, "Administrator access is required")
    client = _stripe_client()
    with db() as conn:
        rows = conn.execute("SELECT DISTINCT provider_subscription_id FROM subscriptions "
                            "WHERE status IN ('active','trialing','past_due') AND provider_subscription_id<>'' "
                            "ORDER BY provider_subscription_id").fetchall()
    processed = 0
    scheduled = 0
    for row in rows:
        subscription_id = str(row["provider_subscription_id"])
        subscription = client.v1.subscriptions.retrieve(subscription_id)
        if not bool(_stripe_value(subscription, "cancel_at_period_end", False)):
            subscription = client.v1.subscriptions.update(
                subscription_id, {"cancel_at_period_end": True},
                {"idempotency_key": "synbai-free-forever-cancel-" + subscription_id},
            )
        processed += 1
        if bool(_stripe_value(subscription, "cancel_at_period_end", False)):
            scheduled += 1
    return {"processed": processed, "cancel_at_period_end": scheduled,
            "access_preserved_until_period_end": True}


@app.post("/api/billing/webhook/stripe")
async def stripe_webhook(request: Request):
    if os.getenv("PAYMENT_PROVIDER", "").lower() != "stripe":
        raise HTTPException(404, "Stripe webhook is not enabled")
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "Stripe webhook secret is not configured")
    try:
        import stripe
        event = stripe.Webhook.construct_event(await request.body(), request.headers.get("stripe-signature", ""), secret)
    except Exception as exc:
        raise HTTPException(400, "Invalid Stripe signature or payload") from exc
    with db() as conn:
        if conn.execute("SELECT 1 FROM billing_events WHERE provider_event_id=?", (event["id"],)).fetchone():
            return {"received": True, "duplicate": True}
        event_type = event["type"]
        obj = event["data"]["object"]
        if event_type in ("customer.subscription.created", "customer.subscription.updated", "customer.subscription.deleted"):
            metadata = obj.get("metadata") or {}
            sub_id = str(obj.get("id") or "")
            customer_id = _stripe_customer_ref(obj.get("customer"))
            existing = conn.execute("SELECT owner_email,plan,billing_interval FROM subscriptions WHERE provider_subscription_id=?", (sub_id,)).fetchone() if sub_id else None
            account = conn.execute("SELECT email FROM users WHERE stripe_customer_id=?", (customer_id,)).fetchone() if customer_id else None
            # The customer ID is the primary ownership mapping. Metadata is only
            # a fallback for the first subscription event if Stripe delivers it
            # before Checkout's session-completed event has been processed.
            email = str((existing["owner_email"] if existing else None) or (account["email"] if account else None) or metadata.get("owner_email", "")).lower()
            plan = str(metadata.get("plan") or (existing["plan"] if existing else "")).lower()
            price_to_plan = {
                os.getenv("STRIPE_PRICE_STARTER", ""): "starter",
                os.getenv("STRIPE_PRICE_STARTER_MONTHLY", ""): "starter",
                os.getenv("STRIPE_PRICE_STARTER_ANNUAL", ""): "starter",
                os.getenv("STRIPE_PRICE_PRO", ""): "pro",
                os.getenv("STRIPE_PRICE_PRO_MONTHLY", ""): "pro",
                os.getenv("STRIPE_PRICE_PRO_ANNUAL", ""): "pro",
            }
            for item in (obj.get("items") or {}).get("data", []):
                price_ref = item.get("price") or {}
                candidate = price_to_plan.get(str(price_ref.get("id") or ""))
                if candidate:
                    plan = candidate
            billing_interval = str(metadata.get("billing_interval") or (existing["billing_interval"] if existing else "")).lower()
            if billing_interval not in ("monthly", "annual"):
                for item in (obj.get("items") or {}).get("data", []):
                    price_ref = item.get("price") or {}
                    interval = ((price_ref.get("recurring") or {}).get("interval") or "").lower()
                    if interval in ("month", "year"):
                        billing_interval = "annual" if interval == "year" else "monthly"
                        break
            if billing_interval not in ("monthly", "annual"):
                billing_interval = "monthly"
            status = "canceled" if event_type.endswith("deleted") else str(obj.get("status", "unknown"))
            if email and plan in ("starter", "pro") and sub_id:
                old = conn.execute("SELECT plan,subscription_status FROM users WHERE email=?", (email,)).fetchone()
                conn.execute("INSERT INTO subscriptions(provider_subscription_id,owner_email,plan,status,updated_at,billing_interval) VALUES(?,?,?,?,?,?) ON CONFLICT(provider_subscription_id) DO UPDATE SET owner_email=excluded.owner_email,plan=excluded.plan,status=excluded.status,updated_at=excluded.updated_at,billing_interval=excluded.billing_interval",
                             (sub_id, email, plan, status, iso_now(), billing_interval))
                conn.execute("UPDATE users SET plan=?,subscription_status=?,payment_provider='stripe',subscription_expires_at=NULL,billing_interval=?,stripe_customer_id=COALESCE(stripe_customer_id,?) WHERE email=?", (plan, status, billing_interval, customer_id or None, email))
                conn.execute("INSERT INTO plan_audit(id,provider_event_id,owner_email,old_plan,old_status,new_plan,new_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                             (uuid.uuid4().hex, event["id"], email, old["plan"] if old else None, old["subscription_status"] if old else None,
                              plan, status, iso_now()))
        elif event_type in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            metadata = obj.get("metadata") or {}
            checkout_session_id = str(obj.get("id") or "")
            payment_status = str(obj.get("payment_status") or "unpaid")
            if metadata.get("lifetime_plan") and payment_status in ("paid","no_payment_required"):
                life = conn.execute("SELECT owner_email,plan,status,credit_reservation_id FROM lifetime_checkouts WHERE checkout_session_id=?",(checkout_session_id,)).fetchone()
                email = str(metadata.get("owner_email","")).lower()
                if not life or life["owner_email"]!=email or life["plan"]!=metadata["lifetime_plan"]:
                    raise HTTPException(409,"Could not match the paid Lifetime checkout to its account and order")
                customer_id = _stripe_customer_ref(obj.get("customer"))
                account = conn.execute("SELECT email,plan,subscription_status FROM users WHERE email=? AND stripe_customer_id=?",(email,customer_id)).fetchone()
                if not account:
                    raise HTTPException(400,"Lifetime checkout customer does not match the account")
                if life["status"]!="paid":
                    old_plan,old_status=account["plan"],account["subscription_status"]
                    conn.execute("UPDATE users SET plan=?,subscription_status='active',payment_provider='stripe',subscription_expires_at=NULL,billing_interval='lifetime' WHERE email=?",
                                 (life["plan"],email))
                    payment_intent_id=_stripe_customer_ref(obj.get("payment_intent"))
                    conn.execute("UPDATE lifetime_checkouts SET status='paid',payment_intent_id=? WHERE checkout_session_id=?",(payment_intent_id or None,checkout_session_id))
                    _consume_application_credit_reservation(conn,checkout_session_id,email)
                    referral=conn.execute("SELECT affiliate_email FROM affiliate_referrals WHERE customer_email=?",(email,)).fetchone()
                    _record_affiliate_commission(conn,referral["affiliate_email"] if referral else None,email,
                                                 "stripe:checkout:"+checkout_session_id,int(obj.get("amount_total") or 0),str(obj.get("currency") or "usd"))
                    if payment_intent_id:
                        conn.execute("UPDATE affiliate_credit_reservations SET payment_intent_id=?,updated_at=? WHERE checkout_session_id=?",(payment_intent_id,iso_now(),checkout_session_id))
                    conn.execute("INSERT INTO plan_audit(id,provider_event_id,owner_email,old_plan,old_status,new_plan,new_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                                 (uuid.uuid4().hex,event["id"],email,old_plan,old_status,life["plan"],"active",iso_now()))
            if metadata.get("upgrade") == "starter_to_pro" and obj.get("payment_status") == "paid":
                email = str(metadata.get("owner_email", "")).lower()
                sub_id = str(metadata.get("subscription_id", ""))
                order = conn.execute("SELECT subscription_id,status FROM upgrade_checkouts WHERE owner_email=?", (email,)).fetchone()
                current = conn.execute("SELECT plan,status FROM subscriptions WHERE provider_subscription_id=? AND owner_email=?", (sub_id, email)).fetchone()
                if not order or order["subscription_id"] != sub_id or not current or current["plan"] != "starter" or current["status"] != "active":
                    raise HTTPException(409, "The Starter subscription changed before this upgrade was paid")
                client = _stripe_client()
                remote_sub = client.v1.subscriptions.retrieve(sub_id)
                remote_customer = _stripe_value(remote_sub, "customer")
                remote_customer_id = _stripe_customer_ref(remote_customer)
                checkout_customer = obj.get("customer")
                checkout_customer_id = checkout_customer.get("id") if isinstance(checkout_customer, dict) else checkout_customer
                if not checkout_customer_id or str(remote_customer_id) != str(checkout_customer_id):
                    raise HTTPException(400, "Upgrade checkout customer does not match the Starter subscription")
                starter_price = os.getenv("STRIPE_PRICE_STARTER", "")
                pro_price = os.getenv("STRIPE_PRICE_PRO", "")
                items = _stripe_value(_stripe_value(remote_sub, "items", {}), "data", [])
                starter_item = next((item for item in items
                                     if _stripe_value(_stripe_value(item, "price", {}), "id") == starter_price), None)
                if not starter_item or not pro_price:
                    raise HTTPException(409, "Could not verify the Starter item or configured Pro price")
                # Charge $17 through Checkout now; switch the recurring price without an extra proration.
                client.v1.subscriptions.update(sub_id, {
                    "items": [{"id": _stripe_value(starter_item, "id"), "price": pro_price}],
                    "proration_behavior": "none", "metadata": {"owner_email": email, "plan": "pro"},
                })
                old = conn.execute("SELECT plan,subscription_status FROM users WHERE email=?", (email,)).fetchone()
                conn.execute("UPDATE subscriptions SET plan='pro',updated_at=? WHERE provider_subscription_id=?", (iso_now(), sub_id))
                conn.execute("UPDATE users SET plan='pro',subscription_status='active',payment_provider='stripe' WHERE email=?", (email,))
                conn.execute("UPDATE upgrade_checkouts SET status='paid' WHERE owner_email=?", (email,))
                conn.execute("INSERT INTO plan_audit(id,provider_event_id,owner_email,old_plan,old_status,new_plan,new_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                             (uuid.uuid4().hex, event["id"], email, old["plan"] if old else None, old["subscription_status"] if old else None, "pro", "active", iso_now()))
            if not metadata.get("lifetime_plan") and metadata.get("application_credit_reservation_id") and payment_status in ("paid","no_payment_required"):
                _consume_application_credit_reservation(conn,checkout_session_id,str(metadata.get("owner_email","")).lower())
                payment_intent_id=_stripe_customer_ref(obj.get("payment_intent"))
                subscription_id=_stripe_customer_ref(obj.get("subscription"))
                conn.execute("UPDATE affiliate_credit_reservations SET payment_intent_id=?,subscription_id=?,updated_at=? WHERE checkout_session_id=?",(payment_intent_id or None,subscription_id or None,iso_now(),checkout_session_id))
        elif event_type == "checkout.session.async_payment_failed":
            metadata = obj.get("metadata") or {}
            if metadata.get("upgrade") == "starter_to_pro":
                conn.execute("UPDATE upgrade_checkouts SET status='failed' WHERE checkout_session_id=?", (str(obj.get("id") or ""),))
            if metadata.get("lifetime_plan"):
                session_id=str(obj.get("id") or "")
                conn.execute("UPDATE lifetime_checkouts SET status='failed' WHERE checkout_session_id=? AND status='pending'",(session_id,))
                conn.execute("UPDATE affiliate_credit_reservations SET status='released',updated_at=? WHERE checkout_session_id=? AND status='reserved'",(iso_now(),session_id))
            else:
                conn.execute("UPDATE affiliate_credit_reservations SET status='released',updated_at=? WHERE checkout_session_id=? AND status='reserved'",(iso_now(),str(obj.get("id") or "")))
        elif event_type == "checkout.session.expired":
            session_id=str(obj.get("id") or "")
            conn.execute("UPDATE affiliate_credit_reservations SET status='released',updated_at=? WHERE checkout_session_id=? AND status='reserved'",(iso_now(),session_id))
            conn.execute("UPDATE lifetime_checkouts SET status='expired' WHERE checkout_session_id=? AND status='pending'",(session_id,))
        elif event_type == "invoice.payment_failed":
            subscription_ref = obj.get("subscription")
            subscription_id = _stripe_customer_ref(subscription_ref)
            subscribed = conn.execute("SELECT owner_email,plan,billing_interval FROM subscriptions WHERE provider_subscription_id=?", (subscription_id,)).fetchone() if subscription_id else None
            if subscribed:
                conn.execute("UPDATE subscriptions SET status='past_due',updated_at=? WHERE provider_subscription_id=?", (iso_now(), subscription_id))
                old = conn.execute("SELECT plan,subscription_status FROM users WHERE email=?", (subscribed["owner_email"],)).fetchone()
                conn.execute("UPDATE users SET plan=?,subscription_status='past_due',payment_provider='stripe' WHERE email=?", (subscribed["plan"], subscribed["owner_email"]))
                conn.execute("INSERT INTO plan_audit(id,provider_event_id,owner_email,old_plan,old_status,new_plan,new_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                             (uuid.uuid4().hex, event["id"], subscribed["owner_email"], old["plan"] if old else None,
                              old["subscription_status"] if old else None, subscribed["plan"], "past_due", iso_now()))
        elif event_type == "charge.refunded":
            invoice_ref = obj.get("invoice")
            invoice_id = str(invoice_ref.get("id") if isinstance(invoice_ref, dict) else invoice_ref or "")
            refund_data = (obj.get("refunds") or {}).get("data", [])
            _record_affiliate_refund(conn, invoice_id, refund_data, str(obj.get("currency", "usd")))
            _record_lifetime_refund(conn,_stripe_customer_ref(obj.get("payment_intent")),refund_data,int(obj.get("amount") or 0),str(obj.get("currency","usd")),invoice_id,str(event["id"]))
        if event_type in ("charge.dispute.created", "charge.refunded", "radar.early_fraud_warning.created"):
            try:
                client = _stripe_client()
                subscription_id = _stripe_related_subscription_id(client, event_type, obj)
            except Exception:
                subscription_id = ""
            subscribed = conn.execute("SELECT owner_email FROM subscriptions WHERE provider_subscription_id=?", (subscription_id,)).fetchone() if subscription_id else None
            conn.execute("INSERT OR IGNORE INTO billing_risk_events(risk_event_id,owner_email,event_type,related_object_id,created_at) VALUES(?,?,?,?,?)",
                         (event["id"], subscribed["owner_email"] if subscribed else None, event_type,
                          str(obj.get("id") or subscription_id or "unknown"), iso_now()))
        elif event_type in ("invoice.payment_succeeded", "invoice.paid"):
            subscription_ref = obj.get("subscription")
            subscription_id = str(subscription_ref.get("id") if isinstance(subscription_ref, dict) else subscription_ref or "")
            invoice_id = str(obj.get("id") or "")
            if subscription_id and invoice_id:
                # Tie an application-credit reservation to its first paid invoice only.
                # Refunds of later renewals must not restore the initial checkout credit.
                conn.execute("UPDATE affiliate_credit_reservations SET invoice_id=?,updated_at=? WHERE id=(SELECT id FROM affiliate_credit_reservations WHERE subscription_id=? AND invoice_id IS NULL AND status IN ('reserved','consumed') ORDER BY created_at LIMIT 1)",
                             (invoice_id,iso_now(),subscription_id))
            subscribed = conn.execute("SELECT owner_email FROM subscriptions WHERE provider_subscription_id=?", (subscription_id,)).fetchone() if subscription_id else None
            if subscribed:
                referral = conn.execute("SELECT affiliate_email FROM affiliate_referrals WHERE customer_email=?", (subscribed["owner_email"],)).fetchone()
                _record_affiliate_commission(conn, referral["affiliate_email"] if referral else None,
                                             subscribed["owner_email"], "stripe:" + str(obj.get("id", event["id"])),
                                             int(obj.get("amount_paid") or 0), str(obj.get("currency", "usd")))
        conn.execute("INSERT INTO billing_events(provider_event_id,received_at) VALUES(?,?)", (event["id"], iso_now()))
    return {"received": True, "event_type": event_type}


@app.post("/api/mt5/pairing")
def mt5_new_pairing(request: Request):
    owner_email = current_user(request)
    code = secrets.token_urlsafe(12)[:16]
    expiry = (utc_now() + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db() as conn:
        conn.execute("INSERT INTO mt5_pairings(pair_hash,owner_email,expires_at,consumed_at) VALUES(?,?,?,NULL)",
                     (token_hash(code), owner_email, expiry))
    return {"pair_code": code, "expires_at_utc": expiry, "instructions": "Enter this one-time code in SYNBAI MT5 Link EA. Add the HTTPS site origin to MT5 WebRequest allow-list."}


@app.post("/api/mt5/pair")
def mt5_pair(payload: Mt5PairRequest):
    code_hash = token_hash(payload.pair_code.strip())
    link_token = secrets.token_urlsafe(40)
    email = None
    account_hash = account_id_hash(payload.account_login)
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT owner_email,expires_at,consumed_at FROM mt5_pairings WHERE pair_hash=?", (code_hash,)).fetchone()
        if not row or row["consumed_at"] or row["expires_at"] < iso_now():
            raise HTTPException(400, "Pairing code is invalid, expired or already used")
        email = row["owner_email"]
        conn.execute("UPDATE mt5_pairings SET consumed_at=? WHERE pair_hash=? AND consumed_at IS NULL", (iso_now(), code_hash))
        conn.execute("INSERT INTO mt5_links(token_hash,owner_email,account_hash,broker,server_name,is_demo,terminal_version,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?)",
                     (token_hash(link_token), email, account_hash, payload.broker, payload.server_name,
                      int(payload.is_demo), payload.terminal_version, iso_now(), iso_now()))
    return {"linked": True, "link_token": link_token, "account_id_hash": account_hash,
            "privacy": "Only a hash of the account login is retained. No password, balance, equity, positions, orders or trade history is read."}


@app.post("/api/mt5/heartbeat")
def mt5_heartbeat(payload: Mt5HeartbeatRequest, request: Request):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not token:
        raise HTTPException(401, "Link token required")
    account_hash = account_id_hash(payload.account_login)
    with db() as conn:
        cursor = conn.execute("UPDATE mt5_links SET account_hash=?,broker=?,server_name=?,is_demo=?,terminal_version=?,last_seen=? WHERE token_hash=? AND revoked_at IS NULL",
                              (account_hash, payload.broker, payload.server_name, int(payload.is_demo), payload.terminal_version,
                               iso_now(), token_hash(token)))
    if not cursor.rowcount:
        raise HTTPException(401, "Link is revoked or unknown")
    return {"accepted": True, "account_id_hash": account_hash, "received_at_utc": iso_now()}


@app.get("/api/mt5/status")
def mt5_status(request: Request):
    email = current_user(request)
    with db() as conn:
        rows = conn.execute("SELECT account_hash,broker,server_name,is_demo,terminal_version,created_at,last_seen,revoked_at FROM mt5_links WHERE owner_email=? ORDER BY created_at DESC", (email,)).fetchall()
    return {"links": [dict(r) for r in rows]}


@app.delete("/api/mt5/link")
def mt5_revoke(request: Request):
    email = current_user(request)
    with db() as conn:
        conn.execute("UPDATE mt5_links SET revoked_at=? WHERE owner_email=? AND revoked_at IS NULL", (iso_now(), email))
    return {"revoked": True}


def mt5_link_from_request(request: Request):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not token:
        raise HTTPException(401, "MT5 link token required")
    with db() as conn:
        row = conn.execute("SELECT token_hash,owner_email FROM mt5_links WHERE token_hash=? AND revoked_at IS NULL", (token_hash(token),)).fetchone()
    if not row:
        raise HTTPException(401, "MT5 link is revoked or unknown")
    return token_hash(token), row["owner_email"]


@app.post("/api/mt5/import/start")
def mt5_import_start(payload: Mt5ImportRequest, request: Request):
    email = current_user(request)
    try:
        start = datetime.fromisoformat(payload.start_time.replace("Z", "+00:00"))
        end = datetime.fromisoformat(payload.end_time.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(422, "Start and end must be ISO-8601 timestamps") from exc
    if start >= end:
        raise HTTPException(422, "Import start must precede end")
    with db() as conn:
        link = conn.execute("SELECT token_hash FROM mt5_links WHERE owner_email=? AND account_hash=? AND revoked_at IS NULL ORDER BY created_at DESC LIMIT 1",
                            (email, payload.account_hash)).fetchone()
        if not link:
            raise HTTPException(404, "No active linked MT5 account matches that account hash")
        ticket = secrets.token_urlsafe(18)
        ticket_hash = token_hash(ticket)
        expires = (utc_now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute("INSERT INTO mt5_import_jobs(ticket_hash,owner_email,link_token_hash,symbol,timeframe,start_time,end_time,expires_at,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                     (ticket_hash, email, link["token_hash"], payload.symbol, payload.timeframe, start.isoformat(), end.isoformat(), expires, "pending", iso_now()))
    return {"ticket": ticket, "symbol": payload.symbol, "timeframe": payload.timeframe,
            "start_time": start.isoformat(), "end_time": end.isoformat(), "expires_at_utc": expires,
            "format": "OHLC bars + tick_volume/real_volume/spread fields available from CopyRates",
            "timezone": "MT5 broker server time; exact timezone/DST rules are not declared by the terminal API"}


@app.get("/api/mt5/import/config")
def mt5_import_config(ticket: str, request: Request):
    link_hash, email = mt5_link_from_request(request)
    with db() as conn:
        job = conn.execute("SELECT symbol,timeframe,start_time,end_time,expires_at,status FROM mt5_import_jobs WHERE ticket_hash=? AND owner_email=? AND link_token_hash=?",
                           (token_hash(ticket), email, link_hash)).fetchone()
    if not job or job["expires_at"] < iso_now() or job["status"] != "pending":
        raise HTTPException(404, "Import ticket is invalid, expired or already complete")
    return {k: job[k] for k in ("symbol", "timeframe", "start_time", "end_time", "expires_at")}


@app.post("/api/mt5/import/chunk")
def mt5_import_chunk(payload: Mt5ImportChunk, request: Request):
    link_hash, email = mt5_link_from_request(request)
    t_hash = token_hash(payload.ticket)
    with db() as conn:
        job = conn.execute("SELECT * FROM mt5_import_jobs WHERE ticket_hash=? AND owner_email=? AND link_token_hash=?",
                           (t_hash, email, link_hash)).fetchone()
        if not job or job["expires_at"] < iso_now() or job["status"] != "pending":
            raise HTTPException(404, "Import ticket is invalid, expired or already complete")
        normalized = []
        import pandas as pd
        range_start = pd.Timestamp(job["start_time"])
        range_end = pd.Timestamp(job["end_time"])
        for bar in payload.bars:
            try:
                item = {"datetime": str(bar.get("datetime", bar.get("time"))),
                        "open": float(bar["open"]), "high": float(bar["high"]), "low": float(bar["low"]), "close": float(bar["close"]),
                        "tick_volume": int(bar.get("tick_volume", bar.get("volume", 0)) or 0),
                        "real_volume": int(bar.get("real_volume", 0) or 0), "spread": int(bar.get("spread", 0) or 0)}
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise HTTPException(422, "Each bar needs a timestamp and numeric OHLC values") from exc
            prices = (item["open"], item["high"], item["low"], item["close"])
            if (item["datetime"] in ("None", "") or not all(math.isfinite(value) for value in prices)
                    or not item["low"] <= min(item["open"], item["close"]) <= max(item["open"], item["close"]) <= item["high"]
                    or item["tick_volume"] < 0 or item["real_volume"] < 0 or item["spread"] < 0):
                raise HTTPException(422, "Invalid OHLC values in uploaded chunk")
            try:
                bar_time = pd.Timestamp(item["datetime"])
                if range_start.tzinfo is not None and bar_time.tzinfo is None:
                    bar_time = bar_time.tz_localize(range_start.tzinfo)
                elif range_start.tzinfo is None and bar_time.tzinfo is not None:
                    bar_time = bar_time.tz_localize(None)
            except (TypeError, ValueError) as exc:
                raise HTTPException(422, "Invalid timestamp in imported bar") from exc
            if bar_time < range_start or bar_time > range_end:
                raise HTTPException(422, "Imported bar timestamp is outside the requested range")
            normalized.append(item)
        body = json.dumps(normalized, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(body.encode()).hexdigest()
        existing = conn.execute("SELECT chunk_hash FROM mt5_import_chunks WHERE ticket_hash=? AND chunk_index=?", (t_hash, payload.chunk_index)).fetchone()
        if existing:
            if existing["chunk_hash"] != digest:
                raise HTTPException(409, "Chunk index was already received with different content")
        else:
            conn.execute("INSERT INTO mt5_import_chunks(ticket_hash,chunk_index,chunk_hash,payload_json) VALUES(?,?,?,?)",
                         (t_hash, payload.chunk_index, digest, body))
        current_chunks = conn.execute("SELECT payload_json FROM mt5_import_chunks WHERE ticket_hash=?", (t_hash,)).fetchall()
        if sum(len(json.loads(chunk["payload_json"])) for chunk in current_chunks) > 250_000:
            raise HTTPException(413, "Selected MT5 transfer exceeds 250,000 OHLC bars")
        if not payload.complete:
            return {"accepted": True, "chunk_index": payload.chunk_index, "resumed": existing is not None}
        indices = [r[0] for r in conn.execute("SELECT chunk_index FROM mt5_import_chunks WHERE ticket_hash=? ORDER BY chunk_index", (t_hash,)).fetchall()]
        if indices != list(range(max(indices) + 1)):
            raise HTTPException(409, "Chunk sequence has gaps; resend missing chunks before marking complete")
        chunks = conn.execute("SELECT payload_json FROM mt5_import_chunks WHERE ticket_hash=? ORDER BY chunk_index", (t_hash,)).fetchall()
        bars = [bar for chunk in chunks for bar in json.loads(chunk["payload_json"])]
    import pandas as pd
    df = pd.DataFrame(bars).drop_duplicates("datetime", keep="last").sort_values("datetime")
    filename = f"{job['symbol']}_{job['timeframe']}_MT5_{t_hash[:10]}.csv"
    target_dir = user_upload_dir(email)
    target = target_dir / filename
    df.to_csv(target, index=False)
    metadata = {"source": "MT5 CopyRates; user-requested import", "symbol": job["symbol"], "timeframe": job["timeframe"],
                "start_time": job["start_time"], "end_time": job["end_time"], "timezone": "broker server time; timezone/DST unverified",
                "volume_type": "tick_volume and real_volume columns retained as separate fields", "rows": len(df), "ticket": t_hash[:12]}
    target.with_suffix(".metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    with db() as conn:
        conn.execute("UPDATE mt5_import_jobs SET status='complete' WHERE ticket_hash=? AND status='pending'", (t_hash,))
    return {"accepted": True, "complete": True, "dataset": filename, "rows": len(df), "metadata": metadata}


MT5_AUTO_JOBS: dict[str, dict] = {}
MT5_TERMINAL_LOCK = Lock()


def find_mt5_installation() -> str | None:
    """Locate a local MT5 terminal executable, the same way find_ollama_installation() locates Ollama --
    desktop-only auto-detect, never used in hosted mode."""
    configured = os.getenv("SYNBAI_MT5_PATH", "").strip()
    if configured and Path(configured).is_file():
        return str(Path(configured).resolve())
    app_data = os.getenv("APPDATA")
    if app_data:
        for origin in (Path(app_data)/"MetaQuotes"/"Terminal").glob("*/origin.txt"):
            try:
                folder=Path(origin.read_text(encoding="utf-16").strip().strip("\x00"))
                terminal=folder/"terminal64.exe"
                if terminal.is_file():return str(terminal.resolve())
            except (OSError,UnicodeError):pass
    executable = shutil.which("terminal64.exe") or shutil.which("terminal.exe")
    candidates = [Path(executable)] if executable else []
    if os.name == "nt":
        program_files = [os.getenv("ProgramFiles") or r"C:\Program Files", os.getenv("ProgramFiles(x86)") or r"C:\Program Files (x86)"]
        for base in program_files:
            try:
                for entry in Path(base).iterdir():
                    for name in ("terminal64.exe", "terminal.exe"):
                        candidate = entry / name
                        if candidate.is_file():
                            candidates.append(candidate)
            except OSError:
                continue
        app_data = os.getenv("APPDATA")
        if app_data:
            terminals_root = Path(app_data) / "MetaQuotes" / "Terminal"
            try:
                for entry in terminals_root.iterdir():
                    candidate = entry / "terminal64.exe"
                    if candidate.is_file():
                        candidates.append(candidate)
            except OSError:
                pass
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate.resolve())
        except OSError:
            continue
    return None


@app.get("/api/mt5/auto/status")
def mt5_auto_status():
    if not MT5_TERMINAL_LOCK.acquire(blocking=False):
        return {"state":"busy", "message":"History download is using the local terminal."}
    try:
        return _mt5_auto_status_unlocked()
    finally:
        MT5_TERMINAL_LOCK.release()

def _mt5_auto_status_unlocked():
    """Desktop-only: detect and attach to an already-running/installed local MT5 terminal, mirroring the
    Ollama auto-detect flow (install / stopped / ready) instead of the EA+pairing-code dance used for hosted mode."""
    if not (_desktop_mode() or (not PRODUCTION and os.name == "nt")):
        raise HTTPException(404, "MT5 terminal access requires local Windows execution")
    try:
        import MetaTrader5 as mt5
    except ImportError:
        return {"state": "package_missing", "message": "The MetaTrader5 package is not installed in this build."}
    terminal_path = find_mt5_installation()
    if not mt5.initialize(path=terminal_path) if terminal_path else not mt5.initialize():
        error = mt5.last_error()
        return {"state": "not_running" if terminal_path else "not_installed",
                "terminal_path": terminal_path, "error": str(error)}
    try:
        terminal = mt5.terminal_info()
        account = mt5.account_info()
        return {"state": "ready" if account else "running_no_login",
                "terminal_path": terminal_path,
                "terminal": {"name": terminal.name, "company": terminal.company, "build": terminal.build, "connected": terminal.connected} if terminal else None,
                "account": {"login": account.login, "server": account.server, "currency": account.currency, "trade_mode": account.trade_mode} if account else None}
    finally:
        mt5.shutdown()


def _mt5_download_history_worker(job_id: str, symbol: str, timeframe_name: str, years: int, target_dir: Path) -> None:
    with MT5_TERMINAL_LOCK:
        _mt5_download_history_unlocked(job_id,symbol,timeframe_name,years,target_dir)

def _mt5_download_history_unlocked(job_id: str, symbol: str, timeframe_name: str, years: int, target_dir: Path) -> None:
    state = MT5_AUTO_JOBS[job_id]
    try:
        import MetaTrader5 as mt5
        import pandas as pd
        terminal_path = find_mt5_installation()
        ok = mt5.initialize(path=terminal_path) if terminal_path else mt5.initialize()
        if not ok:
            state.update(status="error", message=f"Could not attach to the local MT5 terminal: {mt5.last_error()}")
            return
        try:
            if not mt5.symbol_select(symbol, True):
                state.update(status="error", message=f"Symbol {symbol} is not available in this terminal's Market Watch")
                return
            timeframe = getattr(mt5, f"TIMEFRAME_{timeframe_name}")
            end = datetime.now(timezone.utc)
            start = end.replace(year=end.year-years, day=min(end.day, __import__("calendar").monthrange(end.year-years,end.month)[1]))
            state.update(status="downloading", message=f"Requesting {symbol} {timeframe_name} from the terminal…", rows=0)
            # Pull in ~90-day windows: a single multi-year CopyRatesRange call on M1 can silently truncate
            # against the terminal's own history cache / IPC buffer limits, same reason the manual EA import
            # chunks its uploads instead of sending everything in one shot.
            window = timedelta(days=90)
            frames = []
            cursor = start
            while cursor < end:
                window_end = min(end, cursor + window)
                rates = mt5.copy_rates_range(symbol, timeframe, cursor, window_end)
                if rates is None:
                    raise RuntimeError(f"MT5 history request failed for {cursor.isoformat()}: {mt5.last_error()}")
                if len(rates):
                    frames.append(pd.DataFrame(rates))
                cursor = window_end
                state.update(rows=sum(len(f) for f in frames),
                              message=f"Downloaded through {cursor.date().isoformat()}…")
            if not frames:
                state.update(status="error", message="No bars returned for that symbol/period -- check the terminal has history for it")
                return
            df = pd.concat(frames, ignore_index=True)
            df["datetime"] = pd.to_datetime(df["time"], unit="s", utc=True).dt.tz_localize(None)
            df = df.drop_duplicates("datetime", keep="last").sort_values("datetime")
            out = df.rename(columns={"tick_volume": "tick_volume", "real_volume": "real_volume", "spread": "spread"})[
                ["datetime", "open", "high", "low", "close", "tick_volume", "real_volume", "spread"]]
            filename = f"{symbol}_{timeframe_name}_MT5_{job_id[:10]}.csv"
            target = target_dir / filename
            out.to_csv(target, index=False)
            metadata = {"source": "MT5 CopyRatesRange; local auto-detected terminal", "symbol": symbol, "timeframe": timeframe_name,
                        "start_time": start.isoformat(), "end_time": end.isoformat(), "timezone": "UTC (MetaTrader5 Python API)",
                        "rows": len(out), "requested_months":years*12, "actual_start":str(out["datetime"].iloc[0]), "actual_end":str(out["datetime"].iloc[-1]), "history_warning":"Coverage depends on broker history and terminal Max bars setting; missing history is not fabricated."}
            target.with_suffix(".metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
            state.update(status="complete", message=f"Saved {len(out):,} {timeframe_name} bars", dataset=filename, rows=len(out), metadata=metadata)
        finally:
            mt5.shutdown()
    except Exception as exc:
        state.update(status="error", message=f"MT5 download failed: {exc}")


MT5_HISTORY_YEARS_LIMIT = {"trial": 1, "starter": 2}   # Pro (and local/admin) may request up to the field's own cap (20 years)


@app.post("/api/mt5/auto/history/start")
def mt5_auto_history_start(payload: Mt5AutoHistoryRequest, request: Request):
    if not (_desktop_mode() or (not PRODUCTION and os.name == "nt")):
        raise HTTPException(404, "MT5 terminal access requires local Windows execution")
    email = current_user(request)
    plan = entitlement(email).get("plan", "trial")
    year_cap = MT5_HISTORY_YEARS_LIMIT.get(plan)
    if year_cap is not None and payload.years > year_cap:
        raise HTTPException(403, f"{plan.capitalize()} can download up to {year_cap} year{'s' if year_cap != 1 else ''} of MT5 history. Upgrade to Pro for unlimited history.")
    job_id = uuid.uuid4().hex
    MT5_AUTO_JOBS[job_id] = {"id": job_id, "status": "queued", "message": "Download queued", "rows": 0}
    Thread(target=_mt5_download_history_worker, args=(job_id, payload.symbol, payload.timeframe, payload.years, user_upload_dir(email)), daemon=True).start()
    return {"job_id": job_id}


@app.get("/api/mt5/auto/history/{job_id}")
def mt5_auto_history_status(job_id: str):
    state = MT5_AUTO_JOBS.get(job_id)
    if not state:
        raise HTTPException(404, "Unknown job")
    return state


@app.get("/api/mt5/ea")
def download_mt5_ea():
    embedded = read_mt5_link_source()
    if embedded is not None:
        return Response(content=embedded, media_type="text/plain",
                        headers={"Content-Disposition": 'attachment; filename="SYNBAI_MT5_Link.mq5"'})
    path = STATIC_DIR / "downloads" / "SYNBAI_MT5_Link.mq5"
    if not path.is_file():
        path = ROOT / "mt5" / "SYNBAI_MT5_Link.mq5"
    if not path.is_file():
        raise HTTPException(404, "MT5 Link EA source is unavailable")
    return FileResponse(path, media_type="text/plain", filename=path.name)


@app.get("/api/auth/google/start")
async def google_start(request: Request):
    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise HTTPException(503, "Google OAuth is not configured")
    try:
        from authlib.integrations.starlette_client import OAuth
    except ImportError as exc:
        raise HTTPException(503, "Install authlib to enable Google OAuth") from exc
    oauth = OAuth()
    google = oauth.register(name="google", client_id=client_id, client_secret=client_secret,
                            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
                            client_kwargs={"scope": "openid email profile"})
    callback = os.getenv("GOOGLE_REDIRECT_URI", API_BASE_URL + "/api/auth/google/callback")
    return await google.authorize_redirect(request, callback)


@app.get("/api/auth/google/callback")
async def google_callback(request: Request, response: Response):
    try:
        from authlib.integrations.starlette_client import OAuth
    except ImportError as exc:
        raise HTTPException(503, "Install authlib to enable Google OAuth") from exc
    if not os.getenv("GOOGLE_CLIENT_ID") or not os.getenv("GOOGLE_CLIENT_SECRET"):
        raise HTTPException(503, "Google OAuth is not configured")
    oauth = OAuth()
    google = oauth.register(name="google", client_id=os.getenv("GOOGLE_CLIENT_ID"), client_secret=os.getenv("GOOGLE_CLIENT_SECRET"),
                            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
                            client_kwargs={"scope": "openid email profile"})
    token = await google.authorize_access_token(request)
    userinfo = token.get("userinfo") or await google.userinfo(token=token)
    email = str(userinfo.get("email", "")).lower()
    if not email or userinfo.get("email_verified") not in (True, "true", "True"):
        raise HTTPException(403, "Google must confirm a verified email address")
    with db() as conn:
        conn.execute("INSERT INTO users(email,verified_at,created_at) VALUES(?,?,?) ON CONFLICT(email) DO UPDATE SET verified_at=COALESCE(users.verified_at,excluded.verified_at)",
                     (email, iso_now(), iso_now()))
    redirect = RedirectResponse(PUBLIC_BASE_URL + "/account/", status_code=303)
    create_session(email, redirect, request)
    return redirect


SAMPLE_DATASET_NAME = "XAUUSD_M1_202511170100_202611132259.csv"
# Public HTTPS location of the ~20 MB sample CSV. Set at build/run time; empty disables the first-run popup.
SAMPLE_DATASET_URL = os.getenv("SYNBAI_SAMPLE_DATASET_URL", "").strip()
SAMPLE_DATASET_SHA256 = os.getenv("SYNBAI_SAMPLE_DATASET_SHA256", "").strip().lower()
SAMPLE_DATASET_MAX_BYTES = 60 * 1024 * 1024
_sample_dl: dict = {"state": "idle", "received": 0, "total": 0, "error": ""}
_sample_dl_lock = Lock()


def _sample_dataset_installed() -> bool:
    return (DATA_DIR / SAMPLE_DATASET_NAME).is_file() or (SAMPLE_DATA_DIR / SAMPLE_DATASET_NAME).is_file()


def _download_sample_dataset() -> None:
    target = DATA_DIR / SAMPLE_DATASET_NAME
    part = DATA_DIR / (SAMPLE_DATASET_NAME + ".part")
    try:
        req = urllib.request.Request(SAMPLE_DATASET_URL, headers={"User-Agent": "SYNBAI-Nexus-Desktop"})
        digest = hashlib.sha256()
        received = 0
        with urllib.request.urlopen(req, timeout=30) as resp, part.open("wb") as out:
            with _sample_dl_lock:
                _sample_dl["total"] = int(resp.headers.get("Content-Length") or 0)
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                received += len(chunk)
                if received > SAMPLE_DATASET_MAX_BYTES:
                    raise ValueError("The download is larger than expected.")
                digest.update(chunk)
                out.write(chunk)
                with _sample_dl_lock:
                    _sample_dl["received"] = received
        if received < 1024:
            raise ValueError("The downloaded file is empty.")
        if SAMPLE_DATASET_SHA256 and digest.hexdigest() != SAMPLE_DATASET_SHA256:
            raise ValueError("The downloaded file failed its integrity check.")
        load_csv(part, source_label="sample-download")
        os.replace(part, target)
        with _sample_dl_lock:
            _sample_dl.update(state="done", error="")
    except Exception as exc:
        part.unlink(missing_ok=True)
        with _sample_dl_lock:
            _sample_dl.update(state="error", error=str(exc)[:300] or "Download failed.")


@app.get("/api/sample-dataset/status")
def sample_dataset_status():
    with _sample_dl_lock:
        state = dict(_sample_dl)
    installed = _sample_dataset_installed()
    if installed and state["state"] != "downloading":
        state["state"] = "done"
    return {"name": SAMPLE_DATASET_NAME, "installed": installed, "available": bool(SAMPLE_DATASET_URL.startswith("https://")),
            "approx_mb": 20, **state}


@app.post("/api/sample-dataset/download")
def sample_dataset_download():
    if not SAMPLE_DATASET_URL.startswith("https://"):
        raise HTTPException(503, "The sample dataset download is not configured.")
    if _sample_dataset_installed():
        return {"state": "done"}
    with _sample_dl_lock:
        if _sample_dl["state"] == "downloading":
            return {"state": "downloading"}
        _sample_dl.update(state="downloading", received=0, total=0, error="")
    Thread(target=_download_sample_dataset, daemon=True).start()
    return {"state": "downloading"}


@app.get("/api/datasets")
def datasets(request: Request):
    email = current_user(request)
    shared_items: dict[str, dict] = {}
    for folder in dict.fromkeys((SAMPLE_DATA_DIR, DATA_DIR)):
        for item in list_datasets(folder):
            shared_items[item["name"]] = item
    items = [{**item, "can_delete": False} for item in shared_items.values()]
    items.extend({**item, "can_delete": True} for item in list_datasets(user_upload_dir(email)))
    return {"items": items}


@app.post("/api/datasets/import")
async def import_csv(request: Request, filename: str):
    email = current_user(request)
    safe_name = Path(filename).name
    if not safe_name.lower().endswith(".csv") or safe_name in ("", ".", ".."):
        raise HTTPException(400, "Provide a .csv filename")
    max_bytes = 500 * 1024 * 1024
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(413, "CSV exceeds the 500 MB import limit")
        except ValueError as exc:
            raise HTTPException(400, "Invalid Content-Length header") from exc
    target = user_upload_dir(email) / f"{uuid.uuid4().hex[:10]}_{safe_name}"
    total = 0
    try:
        with target.open("wb") as output:
            async for chunk in request.stream():
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(413, "CSV exceeds the 500 MB import limit")
                output.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if total == 0:
        target.unlink(missing_ok=True)
        raise HTTPException(413, "CSV is empty")
    try:
        try:
            frame, info = load_csv(target, source_label="user-upload")
            kind = "OHLC"
        except DataValidationError:
            frame, info = load_tick_csv(target, source_label="user-upload")
            kind = "ticks"
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(422, str(exc)) from exc
    metadata = {**(info.__dict__ if hasattr(info, "__dict__") else info), "kind": kind}
    return {"dataset": metadata, "stored_as": target.name, "validated_rows": len(frame), "kind": kind}


@app.get("/api/datasets/{name}/preview")
def preview(name: str, request: Request):
    email = current_user(request)
    path = dataset_path(name, email)
    try:
        frame, info = load_csv(path)
        info_dict = {**info.__dict__, "kind": "OHLC"}
    except (DataValidationError, OSError) as exc:
        try:
            frame, info_dict = load_tick_csv(path)
        except (DataValidationError, OSError) as tick_exc:
            raise HTTPException(404, str(tick_exc)) from tick_exc
    first_rows = frame.head(12)
    return {"info": info_dict, "rows": first_rows.astype(object).where(first_rows.notna(), None).to_dict("records")}


@app.get("/api/datasets/{name}/download")
def download_dataset(name: str, request: Request):
    email = current_user(request)
    path = dataset_path(name, email)
    if not path.is_file():
        raise HTTPException(404, "Dataset not found")
    return FileResponse(path, media_type="text/csv", filename=name)


@app.delete("/api/datasets/{name}")
def delete_dataset(name: str, request: Request):
    email = current_user(request)
    if Path(name).name != name:
        raise HTTPException(400, "Invalid dataset name")
    path = user_upload_dir(email) / name
    if not path.is_file():
        raise HTTPException(404, "Only your imported datasets can be deleted")
    path.unlink()
    path.with_suffix(".metadata.json").unlink(missing_ok=True)
    return {"deleted": True, "dataset": name}


def _update_run(run_id: str, *, status: str, payload: dict):
    serialized = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    with db() as conn:
        conn.execute("UPDATE runs SET status=?, result_json=? WHERE id=?", (status, serialized, run_id))


def _is_run_cancelled(run_id: str) -> bool:
    return bool(RUN_CANCEL.get(run_id) and RUN_CANCEL[run_id].is_set())


def shutdown_local_engine() -> int:
    """Cooperatively stop every local run before the desktop shell exits.

    The desktop window is the owner of this in-process server.  Closing it must
    wake paused runs and set every cancellation event, otherwise a Python
    process can remain alive after WebView has gone away.
    """
    run_ids = list(RUN_CANCEL)
    for cancel in list(RUN_CANCEL.values()):
        cancel.set()
    for pause_gate in list(RUN_PAUSE.values()):
        pause_gate.set()
    return len(run_ids)


def _check_pause_and_cancel(run_id: str, progress_state: dict, message: str = "") -> None:
    """Block while the run is paused and raise RunCancelled the instant cancellation is requested.

    Called from BOTH on_progress and on_event so Pause/Abort take effect within one candidate
    evaluation in every phase -- including parent_fill (generation 0, where progress() is barely
    called at all) and modular_gp's M1-replay generations -- instead of only at on_progress's own
    throttled checkpoints (every 5th candidate, and never during parent_fill)."""
    from synbai_nexus.engine import RunCancelled
    if _is_run_cancelled(run_id):
        raise RunCancelled("Run cancelled by user")
    pause_gate = RUN_PAUSE.get(run_id)
    if pause_gate and not pause_gate.is_set():
        note = f"Paused at a safe checkpoint · {message}" if message else "Paused at a safe checkpoint"
        progress_state.update({"status": "paused", "message": note, "updated_at": time.time()})
        with db() as conn:
            conn.execute("UPDATE runs SET status='paused' WHERE id=? AND status='running'", (run_id,))
        _run_events_push(run_id, {"type": "status", "status": "paused", "message": note})
        while not pause_gate.wait(0.25):
            if _is_run_cancelled(run_id):
                raise RunCancelled("Run cancelled by user")
        if _is_run_cancelled(run_id):
            raise RunCancelled("Run cancelled by user")
        with db() as conn:
            conn.execute("UPDATE runs SET status='running' WHERE id=? AND status='paused'", (run_id,))
        progress_state.update({"status": "running", "message": message or progress_state.get("message", ""), "updated_at": time.time()})
        _run_events_push(run_id, {"type": "status", "status": "running"})


def execute_run(run_id: str, request: RunRequest, owner_email: str):
    with RUN_SEMAPHORE:
        if RUN_CANCEL.get(run_id, Event()).is_set():
            payload = {"run_id": run_id, "status": "cancelled", "progress": {"phase": "cancelled", "percent": 0, "message": "Cancelled before worker started"}}
            _update_run(run_id, status="cancelled", payload=payload)
            RUN_PROGRESS.pop(run_id, None)
            RUN_CANCEL.pop(run_id, None)
            RUN_PAUSE.pop(run_id, None)
            return
        _execute_run(run_id, request, owner_email)


def _custom_search_allowed(plan: str, owner_email: str) -> bool:
    return plan in ("pro", "free") or (plan == "local" and owner_email == "local" and not PRODUCTION and not _desktop_mode())


def _execute_run(run_id: str, request: RunRequest, owner_email: str):
    progress_state = RUN_PROGRESS[run_id]
    usage_finalized = False
    try:
        with db() as conn:
            conn.execute("UPDATE runs SET status='running' WHERE id=?", (run_id,))
        path = dataset_path(request.dataset, owner_email)
        execution_frame, source_info = load_csv(path)
        if source_info.timeframe != "M1":
            raise DataValidationError("M1 OHLC data is required for the selected execution model")
        frame = resample_ohlc(execution_frame, request.signal_timeframe)
        info = source_info
        info.timeframe = request.signal_timeframe
        progress_state.update({"phase": "is_search", "percent": 3, "message": "Validated M1 history; building strategy bars and replaying M1 execution", "updated_at": time.time()})
        def on_progress(phase: str, current: int, total: int, message: str, details: dict | None = None):
            _check_pause_and_cancel(run_id, progress_state, message)
            if phase == "population_init":
                percent = 4
            elif phase == "is_search":
                percent = 5 + 45 * current / max(1, total)
            elif phase == "oos_ranking":
                percent = 50 + 25 * current / max(1, total)
            elif phase == "oos":
                percent = 77
            elif phase == "monte_carlo":
                percent = 79
            elif phase == "wfo_anchored":
                percent = 81 + 8 * current / max(1, total)
            elif phase == "wfo_rolling":
                percent = 90 + 9 * current / max(1, total)
            else:
                percent = 78 + 20 * current / max(1, total)
            progress_state.update({"phase": phase, "percent": round(percent, 1), "current": current, "total": total,
                                  "message": message, "updated_at": time.time(), **(details or {})})
        plan = entitlement(owner_email).get("plan", "trial")
        # Standalone local research has no subscription tier. Hosted/desktop accounts retain plan limits.
        customizable = _custom_search_allowed(plan, owner_email)
        genetic_islands = request.genetic_islands if customizable else 10
        genetic_population = request.genetic_population if customizable else (100 if plan == "starter" else 75)
        genetic_crossover_rate = request.genetic_crossover_rate if customizable else 0.70
        genetic_generations = request.genetic_generations if customizable else 40
        candidate_space = dict(request.candidate_space or {})
        if not customizable:
            candidate_space.pop("family_ranges", None)
        cfg = SearchConfig(is_fraction=request.is_fraction, final_holdout_fraction=request.final_holdout_fraction, commission_bps=request.commission_bps, min_is_trades=request.min_is_trades, max_is_trades=request.max_is_trades, no_grid=request.no_grid, trailing_stop=request.trailing_stop, no_martingale=request.no_martingale,
                           slippage_points=request.slippage_points, spread_multiplier=request.spread_multiplier,
                           point_size=request.point_size, mc_iterations=request.mc_iterations, mc_seed=request.mc_seed,
                           mc_extra_slippage_points=request.mc_extra_slippage_points, wfo_folds=request.wfo_folds,
                           candidate_space=candidate_space,
                           genetic_islands=genetic_islands, genetic_population=genetic_population,
                           genetic_crossover_rate=genetic_crossover_rate, genetic_generations=genetic_generations,
                           exit_mode=request.exit_mode, stop_loss_pips=request.stop_loss_pips,
                           exit_unit_size=request.exit_unit_size,
                           reward_risk=request.reward_risk, take_profit_points=request.take_profit_points,
                           swap_points=request.swap_points, swap_free=request.swap_free, weekend_off=request.weekend_off,
                           swap_triple_weekday=request.swap_triple_weekday,
                           session_filter=request.session_filter, data_timezone=request.data_timezone,
                           skip_friday=request.skip_friday, skip_monday_open=request.skip_monday_open,
                           friday_flat_hour=request.friday_flat_hour,
                           sizing_mode=request.sizing_mode, risk_per_trade_pct=request.risk_per_trade_pct,
                           fixed_lot_size=request.fixed_lot_size, account_balance=request.account_balance,
                           contract_size_oz=request.contract_size_oz)
        heartbeat_at = [0.0]
        def on_event(event: dict):
            _run_events_push(run_id, event)
            if time.time() - heartbeat_at[0] >= 2.0:
                heartbeat_at[0] = time.time()
                _run_events_push(run_id, {"type": "heartbeat", **_system_sample(run_id)})
            # Checked here too (not just on_progress): on_event fires for every candidate in every
            # phase, including parent_fill (generation 0) and OOS ranking, where on_progress is
            # throttled to every 5th candidate or not called at all -- without this, Pause/Abort
            # could sit unanswered for the length of an entire island's parent-fill phase.
            _check_pause_and_cancel(run_id, progress_state, event.get("message") or event.get("type") or "")

        _run_events_push(run_id, {"type": "run_start", "stage": "is_search", "dataset": request.dataset,
                                  "signal_timeframe": request.signal_timeframe,
                                  "islands": genetic_islands, "population": genetic_population,
                                  "generations": genetic_generations,
                                  "candidate_space": request.candidate_space,
                                  "min_is_trades": cfg.min_is_trades, "mc_seed": request.mc_seed,
                                  "mc_iterations": request.mc_iterations, "wfo_folds": request.wfo_folds,
                                  "price": _price_overview(frame, request.is_fraction)})
        result = run_search(frame, info, cfg, progress=on_progress, execution_data=execution_frame, on_event=on_event,
                           cancel_check=lambda: _is_run_cancelled(run_id))
        result["run_id"] = run_id
        result["created_at_utc"] = progress_state["created_at_utc"]
        result["status"] = "completed"
        result["progress"] = {"phase": "complete", "percent": 100, "message": "Research pipeline completed"}
        mc = result.get("monte_carlo") or {}
        _finish_feature_usage(run_id, "succeeded" if mc.get("available") else "released")
        usage_finalized = True
        serialized = json.dumps(result, ensure_ascii=False, allow_nan=False)
        persist_run_result(
            run_id, result,
            "UPDATE runs SET status='completed', result_json=? WHERE id=?",
            (serialized, run_id),
        )

        progress_state.update(result["progress"])
        _run_events_push(run_id, {"type": "run_end", "status": "completed",
                                  "candidate_count": (result.get("run") or {}).get("candidate_count"),
                                  "bank_size": (result.get("run") or {}).get("candidate_bank_size")}, close=True)
    except Exception as exc:
        from synbai_nexus.engine import RunCancelled
        if isinstance(exc, RunCancelled):
            error = {"run_id": run_id, "status": "cancelled", "progress": {**progress_state, "phase": "cancelled", "message": "Run cancelled by user"}}
            _update_run(run_id, status="cancelled", payload=error)
            progress_state.update(error["progress"])
            _run_events_push(run_id, {"type": "run_end", "status": "cancelled"}, close=True)
            return
        error = {"run_id": run_id, "status": "failed", "error": str(exc),
                 "progress": {**progress_state, "phase": "failed", "message": str(exc)}}
        _update_run(run_id, status="failed", payload=error)
        progress_state.update(error["progress"])
        _run_events_push(run_id, {"type": "run_end", "status": "failed", "error": str(exc)}, close=True)
    finally:
        if not usage_finalized:
            _finish_feature_usage(run_id, "released")
        RUN_PROGRESS.pop(run_id, None)
        _HEARTBEAT_STATE.pop(run_id, None)
        RUN_CANCEL.pop(run_id, None)
        RUN_PAUSE.pop(run_id, None)


@app.post("/api/runs")
def create_run(request: RunRequest, background_tasks: BackgroundTasks, http_request: Request):
    owner_email = current_user(http_request)
    if not request.candidate_space.get("preset"):
        request.candidate_space = {**request.candidate_space, "preset": "xauusd_auto"}
    try:
        candidate_specs(request.candidate_space)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    path = dataset_path(request.dataset, owner_email)
    if not path.is_file():
        raise HTTPException(404, "Dataset not found")
    try:
        _, info = load_csv(path)
        if info.timeframe != "M1":
            raise HTTPException(422, "Select an M1 OHLC dataset for the chosen instrument; strategy signals can run on M1, M15, or H1")
    except DataValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    run_id = uuid.uuid4().hex
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    initial = {"run_id": run_id, "status": "queued", "progress": {"phase": "queued", "percent": 0, "message": "Waiting for local worker"}}
    RUN_PROGRESS[run_id] = {"phase": "queued", "percent": 0, "message": "Waiting for local worker", "created_at_utc": created_at}
    RUN_CANCEL[run_id] = Event()
    RUN_PAUSE[run_id] = Event()
    RUN_PAUSE[run_id].set()
    _run_events_open(run_id)
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _reserve_feature_usage(conn, owner_email, "monte_carlo", run_id)
        total_active = conn.execute("SELECT COUNT(*) FROM runs WHERE status IN ('queued','running','paused')").fetchone()[0]
        user_active = conn.execute("SELECT COUNT(*) FROM runs WHERE owner_email=? AND status IN ('queued','running','paused')", (owner_email,)).fetchone()[0]
        if total_active >= 5 or user_active >= 2:
            RUN_PROGRESS.pop(run_id, None)
            RUN_CANCEL.pop(run_id, None)
            RUN_PAUSE.pop(run_id, None)
            raise HTTPException(429, "Research queue is full. Wait for an active run to finish.")
        conn.execute("INSERT INTO runs(id, created_at, dataset, status, result_json, owner_email) VALUES(?,?,?,?,?,?)",
                     (run_id, created_at, request.dataset, "queued", json.dumps(initial), owner_email))
    background_tasks.add_task(execute_run, run_id, request, owner_email)
    return initial


@app.get("/api/runs")
def runs(request: Request):
    owner_email = current_user(request)
    with db() as conn:
        rows = conn.execute("SELECT id,created_at,dataset,status,result_json FROM runs WHERE owner_email=? ORDER BY created_at DESC LIMIT 100", (owner_email,)).fetchall()
    items = []
    for row in rows:
        item = {k: row[k] for k in ("id", "created_at", "dataset", "status")}
        try:
            result = json.loads(row["result_json"])
            item["family"] = (result.get("selected_strategy") or {}).get("family")
            item["oos_return"] = (result.get("oos_metrics") or {}).get("net_return_pct")
        except (json.JSONDecodeError, TypeError):
            pass
        items.append(item)
    return {"items": items}


def _rerank_legacy_run_oos(run_id: str, owner_email: str, result: dict):
    state = RUN_OOS_RERANK[run_id]
    try:
        old_bank = result.get("candidate_leaderboard_is_only") or []
        selection_config = result.get("selection_config")
        if not old_bank or not selection_config:
            raise ValueError("This saved run does not contain candidate specifications and settings required to rebuild OOS metrics.")
        execution_frame, info = load_csv(dataset_path(result["dataset"]["name"], owner_email))
        timeframe = result.get("dataset", {}).get("timeframe") or "M15"
        frame = resample_ohlc(execution_frame, timeframe)
        info.timeframe = timeframe
        cfg = SearchConfig(**selection_config)
        reranked = []
        total = len(old_bank)
        for index, entry in enumerate(old_bank, start=1):
            spec = entry.get("strategy")
            if not isinstance(spec, dict):
                continue
            metrics = evaluate_oos_metrics(frame, info, cfg, spec, execution_data=execution_frame)
            reranked.append({"rank": 0, "strategy": spec, "oos_metrics": metrics})
            state.update({"status": "ranking", "phase": "oos_ranking", "current": index,
                          "total": total, "percent": round(100 * index / max(total, 1), 1),
                          "message": f"Recalculating OOS net profit for saved candidate {index}/{total}"})
        if not reranked:
            raise ValueError("No saved candidate could be recalculated.")
        reranked.sort(key=lambda entry: (
            float(entry["oos_metrics"].get("net_return_pct", float("-inf"))),
            float(entry["oos_metrics"].get("max_drawdown_pct", float("-inf"))),
            int(entry["oos_metrics"].get("trades", 0)),
        ), reverse=True)
        for rank, entry in enumerate(reranked, start=1):
            entry["rank"] = rank
        best = reranked[0]
        state.update({"status": "ranking", "phase": "selected_report", "current": 0,
                      "total": 1, "percent": 98, "message": "Building detailed report for the highest OOS net-profit strategy"})
        report = evaluate_candidate(frame, info, cfg, best["strategy"], execution_data=execution_frame)
        result.update(report)
        result["candidate_rank"] = 1
        result["candidate_leaderboard_oos"] = reranked[:100]
        result["candidate_bank_warning"] = (
            "Re-ranked the 100 candidates retained by the earlier run. That run did not save the other evaluated candidates, "
            "so they cannot be recovered; new runs rank all candidates they discover by OOS net profit."
        )
        result["candidate_selection_warning"] = (
            "Candidates are ranked by net profit on this run's OOS period. Since this period was used for selection, "
            "confirm a final strategy on fresh forward data."
        )
        result.setdefault("run", {})["ranking_metric"] = "OOS net profit descending among the saved legacy candidate bank; candidates omitted from the old artifact cannot be recovered"
        result["status"] = "completed"
        serialized = json.dumps(result, ensure_ascii=False, allow_nan=False)
        persist_run_result(
            run_id, result,
            "UPDATE runs SET result_json=? WHERE id=? AND owner_email=? AND status='completed'",
            (serialized, run_id, owner_email),
        )
        for key in [k for k in CANDIDATE_REPORT_CACHE if k[0] == run_id and k[1] == owner_email]:
            CANDIDATE_REPORT_CACHE.pop(key, None)

        state.update({"status": "complete", "phase": "complete", "current": total, "total": total,
                      "percent": 100, "message": "Saved candidate bank ranked by OOS net profit"})
    except Exception as exc:
        state.update({"status": "failed", "phase": "failed", "message": str(exc)})


def _attach_final_holdout(result: dict, owner: str) -> dict:
    out = dict(result)
    if (out.get("selected_strategy") or {}).get("architecture") == "modular_gp":
        out["run"] = dict(out.get("run") or {})
        out["run"]["exit_logic"] = strategy_exit_metadata(out["selected_strategy"])
        out["interpretation"] = out["run"]["exit_logic"]["description"]
    out["final_holdout_metrics"], out["final_holdout_daily_returns"] = None, []
    run_id = result.get("run_id")
    with db() as conn:
        row = conn.execute("SELECT * FROM final_holdout_evaluations WHERE run_id=? AND owner_email=?", (run_id,owner)).fetchone()
    if not row:
        legacy = bool(result.get("final_holdout_metrics"))
        out["final_holdout"] = {"status":"legacy_exposed" if legacy else "not_evaluated", "requires_explicit_freeze":True}
        return out
    matching = row["genome_id"] == _genome_id(result.get("selected_strategy") or {})
    out["final_holdout"] = {"status":row["status"], "genome_id":row["genome_id"],
       "matches_candidate":matching, "created_at":row["created_at"], "completed_at":row["completed_at"],
       "dataset_sha256":row["dataset_sha256"], "error":row["error"], "frozen":True}
    if matching and row["status"] == "completed":
        frozen = json.loads(row["result_json"])
        out["final_holdout_metrics"] = frozen["final_holdout_metrics"]
        out["final_holdout_daily_returns"] = frozen["final_holdout_daily_returns"]
    if row["status"] == "completed":
        out["frozen_finalist"] = json.loads(row["result_json"])
    return out


@app.get("/api/runs/{run_id}/final-holdout")
def get_final_holdout(run_id: str, request: Request):
    owner = current_user(request)
    with db() as conn:
        run = conn.execute("SELECT result_json FROM runs WHERE id=? AND owner_email=?", (run_id,owner)).fetchone()
    if not run:
        raise HTTPException(404,"Run not found")
    with db() as conn:
        frozen = conn.execute("SELECT status,result_json,genome_id,error FROM final_holdout_evaluations WHERE run_id=? AND owner_email=?",(run_id,owner)).fetchone()
    if frozen and frozen["status"] == "completed":
        return {**json.loads(frozen["result_json"]),"status":"completed","idempotent":True}
    result = _attach_final_holdout(json.loads(run["result_json"]),owner)
    return {k:result[k] for k in ("final_holdout","final_holdout_metrics","final_holdout_daily_returns")}



@app.post("/api/runs/{run_id}/final-holdout")
def freeze_final_holdout(run_id: str, payload: FinalHoldoutRequest, request: Request):
    owner = current_user(request)
    # The reservation is committed BEFORE opening data or running a simulator.
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        run = conn.execute("SELECT status,result_json FROM runs WHERE id=? AND owner_email=?", (run_id,owner)).fetchone()
        if not run:
            raise HTTPException(404,"Run not found")
        if run["status"] != "completed":
            raise HTTPException(409,"Finish the research run before freezing a finalist")
        result = json.loads(run["result_json"])
        existing = conn.execute("SELECT * FROM final_holdout_evaluations WHERE run_id=? AND owner_email=?", (run_id,owner)).fetchone()
        if existing:
            if payload.genome_id != existing["genome_id"]:
                raise HTTPException(409,"A different finalist is already frozen; the holdout cannot be reused")
            if existing["status"] == "completed":
                return {**json.loads(existing["result_json"]), "status":"completed", "idempotent":True}
            raise HTTPException(409,"This holdout attempt is already reserved or failed; it cannot be evaluated again")
        if (result.get("run") or {}).get("engine_version") != "0.2.2.1-checkpoint3" or result.get("final_holdout_metrics"):
            raise HTTPException(409,"Legacy history is already exposed or predates the repaired engine; use a new run on fresh data")
        bank = result.get("candidate_leaderboard_oos") or []
        if not 1 <= payload.rank <= len(bank):
            raise HTTPException(404,"Candidate not found")
        candidate = bank[payload.rank-1]
        strategy = candidate["strategy"]
        identity = _genome_id(strategy)
        if identity != payload.genome_id:
            raise HTTPException(409,"Candidate rank changed; refresh the report before freezing")
        if not candidate.get("passed_all_validation_gates") or (result.get("run") or {}).get("minimum_is_trades_met") is False:
            raise HTTPException(409,"Only a candidate passing all development validation gates can be frozen")
        dataset_hash = (result.get("dataset") or {}).get("sha256")
        if not dataset_hash:
            raise HTTPException(409,"Dataset identity is missing")
        seen = conn.execute("SELECT run_id FROM final_holdout_evaluations WHERE owner_email=? AND dataset_sha256=?", (owner,dataset_hash)).fetchone()
        if seen:
            raise HTTPException(409,"This dataset already has a reserved holdout; use new unseen data")
        config = result.get("selection_config") or {}
        conn.execute("INSERT INTO final_holdout_evaluations(run_id,owner_email,dataset_sha256,genome_id,strategy_json,config_json,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (run_id,owner,dataset_hash,identity,json.dumps(strategy,sort_keys=True),json.dumps(config,sort_keys=True),"evaluating",iso_now()))
    try:
        execution, info = load_csv(dataset_path(result["dataset"]["name"],owner))
        if info.sha256 != dataset_hash:
            raise DataValidationError("The dataset bytes changed after discovery; this attempt stays locked")
        timeframe = result["dataset"].get("timeframe") or "M15"
        frame = resample_ohlc(execution,timeframe)
        info.timeframe = timeframe
        evaluation = evaluate_final_holdout(frame,info,SearchConfig(**config),strategy,execution_data=execution)
        evaluation.update(run_id=run_id, dataset_sha256=dataset_hash, completed_at=iso_now())
        encoded = json.dumps(evaluation,ensure_ascii=False,allow_nan=False)
        with db() as conn:
            conn.execute("UPDATE final_holdout_evaluations SET status='completed',result_json=?,completed_at=? WHERE run_id=? AND owner_email=? AND status='evaluating'", (encoded,evaluation["completed_at"],run_id,owner))
    except Exception as exc:
        with db() as conn:
            conn.execute("UPDATE final_holdout_evaluations SET status='failed',error=? WHERE run_id=? AND owner_email=?", (str(exc)[:1000],run_id,owner))
        raise HTTPException(409,"The reserved holdout attempt failed and remains locked: "+str(exc)[:400]) from exc
    return {**evaluation, "status":"completed", "idempotent":False}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str, request: Request, background_tasks: BackgroundTasks):
    owner_email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT status,result_json FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    result = json.loads(row["result_json"])
    if row["status"] in ("queued", "running", "paused"):
        current = RUN_PROGRESS.get(run_id, result.get("progress", {}))
        return {"run_id": run_id, "status": row["status"], "progress": current}
    if row["status"] == "completed" and (result.get("run") or {}).get("engine_version") == "0.2.2.1-checkpoint3" and not result.get("candidate_leaderboard_oos") and result.get("candidate_leaderboard_is_only"):
        with RUN_OOS_RERANK_LOCK:
            state = RUN_OOS_RERANK.get(run_id)
            if state is None:
                state = {"status": "ranking", "phase": "starting", "current": 0,
                         "total": len(result["candidate_leaderboard_is_only"]), "percent": 0,
                         "message": "Preparing OOS metrics for saved candidates"}
                RUN_OOS_RERANK[run_id] = state
                background_tasks.add_task(_rerank_legacy_run_oos, run_id, owner_email, result)
        if state.get("status") == "complete":
            with db() as conn:
                refreshed = conn.execute("SELECT result_json FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
            return JSONResponse(json.loads(refreshed["result_json"]))
        if state.get("status") == "failed":
            return {"run_id": run_id, "status": "ranking_failed", "error": state.get("message")}
        return {"run_id": run_id, "status": "ranking_oos", "progress": dict(state)}
    return JSONResponse(_attach_final_holdout(result, owner_email))


def _build_candidate_report(result: dict, rank: int, owner_email: str) -> dict:
    bank = result.get("candidate_leaderboard_oos") or result.get("candidate_leaderboard_is_only") or []
    if rank < 1 or rank > len(bank) or rank > 100:
        raise HTTPException(404, "Candidate rank is not in this run's top 100")
    selection_config = result.get("selection_config")
    if not selection_config:
        raise HTTPException(409, "This older run does not include the settings needed to recalculate candidate reports")
    try:
        execution_frame, info = load_csv(dataset_path(result["dataset"]["name"], owner_email))
        timeframe = result.get("dataset", {}).get("timeframe") or "M15"
        frame = resample_ohlc(execution_frame, timeframe)
        info.timeframe = timeframe
        cfg = SearchConfig(**selection_config)
        if info.sha256 != result.get("dataset",{}).get("sha256"):
            raise DataValidationError("The source dataset changed; start a new research run")
        report = evaluate_candidate(frame, info, cfg, bank[rank - 1]["strategy"], execution_data=execution_frame,
                                    validation_artifacts=bank[rank - 1])
    except (DataValidationError, OSError, ValueError, KeyError) as exc:
        raise HTTPException(422, f"Could not rebuild the selected candidate report: {exc}") from exc
    out = dict(result)
    out.update(report)
    if report["selected_strategy"].get("architecture") == "modular_gp":
        out["run"] = dict(out.get("run") or {})
        out["run"]["exit_logic"] = strategy_exit_metadata(report["selected_strategy"])
        out["interpretation"] = out["run"]["exit_logic"]["description"]
    out["candidate_rank"] = rank
    out["run"]["original_selected_genome_id"] = _genome_id(result["selected_strategy"])
    out["candidate_selection_warning"] = None if report.get("robustness",{}).get("passed") else "This candidate did not pass all development validation gates. Validation was used for selection; it is not untouched evidence."
    return out


def _prefetch_candidate_reports(run_id: str, owner_email: str) -> None:
    """Kept for compatibility. No eager backtesting, MC/WFO, or holdout evaluations."""
    return None


@app.get("/api/runs/{run_id}/candidates/{rank}")
def get_run_candidate(run_id: str, rank: int, request: Request):
    owner_email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT status,result_json FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    if row["status"] != "completed":
        raise HTTPException(409, "Candidate reports are available after the run completes")
    result = json.loads(row["result_json"])
    if (result.get("run") or {}).get("engine_version") != "0.2.2.1-checkpoint3":
        raise HTTPException(409, "This run predates the corrected engine. Start a new run instead of mixing old and repaired statistics")
    bank = result.get("candidate_leaderboard_oos") or []
    if not 1 <= rank <= len(bank):
        raise HTTPException(404, "Candidate not found")
    key = (run_id, owner_email, result.get("bank_revision",0), _genome_id(bank[rank-1]["strategy"]))
    with CANDIDATE_CACHE_LOCK:
        cached = CANDIDATE_REPORT_CACHE.get(key)
    report = cached if cached is not None else _build_candidate_report(result, rank, owner_email)
    if cached is None:
        with CANDIDATE_CACHE_LOCK:
            CANDIDATE_REPORT_CACHE[key] = report
            while len(CANDIDATE_REPORT_CACHE)>CANDIDATE_CACHE_LIMIT:
                CANDIDATE_REPORT_CACHE.pop(next(iter(CANDIDATE_REPORT_CACHE)))
    return JSONResponse(_attach_final_holdout(report, owner_email))



@app.delete("/api/runs/{run_id}/candidates/{rank}")
def delete_run_candidate(run_id: str, rank: int, request: Request):
    owner_email = current_user(request)
    # Unlike portfolio archiving, a run's candidate databank lives only in this machine's local
    # database/result files; it carries no account quota. Proxying this to the remote account
    # service (like get_run_candidate correctly never does) would always 404, since that service
    # has no copy of a locally-generated run to mutate.
    with db() as conn:
        row = conn.execute("SELECT status,result_json FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    if row["status"] != "completed":
        raise HTTPException(409, "Candidates can only be removed from a completed run")
    result = json.loads(row["result_json"])
    bank_key = "candidate_leaderboard_oos" if result.get("candidate_leaderboard_oos") else "candidate_leaderboard_is_only"
    bank = result.get(bank_key) or []
    if rank < 1 or rank > len(bank):
        raise HTTPException(404, "Candidate not found in this run's databank")
    removed = bank.pop(rank - 1)
    for index, candidate in enumerate(bank, start=1):
        candidate["rank"] = index
    result[bank_key] = bank
    result["bank_revision"] = int(result.get("bank_revision",0))+1
    result.setdefault("run", {})["candidate_bank_size"] = len(bank)
    if bank_key == "candidate_leaderboard_oos":
        result["candidate_selection_warning"] = "Candidates are ranked by OOS results; use fresh forward data to confirm a final strategy."
    serialized = json.dumps(result, ensure_ascii=False, allow_nan=False)
    persist_run_result(
        run_id, result,
        "UPDATE runs SET result_json=? WHERE id=? AND owner_email=? AND status='completed'",
        (serialized, run_id, owner_email),
    )
    # Ranks shift after a removal; stale cached reports under the old numbering must not be served for the new one.
    for key in [k for k in CANDIDATE_REPORT_CACHE if k[0] == run_id and k[1] == owner_email]:
        CANDIDATE_REPORT_CACHE.pop(key, None)

    return {"deleted": True, "removed_rank": rank, "remaining": len(bank),
            "removed_strategy": removed.get("strategy")}


@app.delete("/api/runs/{run_id}")
def delete_saved_run(run_id: str, request: Request):
    """Remove an owned, stopped research run without touching archived strategies."""
    owner_email = current_user(request)
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise HTTPException(404, "Run not found")
    # The same lock protects the launch of a legacy OOS recalculation. Do not
    # delete while a background writer could recreate the report file.
    with RUN_OOS_RERANK_LOCK:
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT status FROM runs WHERE id=? AND owner_email=?",
                               (run_id, owner_email)).fetchone()
            if row is None:
                raise HTTPException(404, "Run not found")
            if row["status"] not in ("completed", "failed", "cancelled"):
                raise HTTPException(409, "Stop the run and wait for it to finish before deleting it")
            if RUN_OOS_RERANK.get(run_id, {}).get("status") == "ranking":
                raise HTTPException(409, "Wait for candidate recalculation to finish before deleting this run")
            report = RESULT_DIR / f"{run_id}.json"
            if report.is_symlink() or report.resolve().parent != RESULT_DIR.resolve():
                raise HTTPException(409, "The run report is outside the results directory")
            try:
                report.unlink(missing_ok=True)
            except OSError as exc:
                raise HTTPException(409, "Could not remove the run report. Close any application using it and retry") from exc
            conn.execute("DELETE FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email))
        RUN_OOS_RERANK.pop(run_id, None)
    RUN_PROGRESS.pop(run_id, None)
    RUN_CANCEL.pop(run_id, None)
    RUN_PAUSE.pop(run_id, None)
    with RUN_EVENTS_LOCK:
        RUN_EVENTS.pop(run_id, None)
    # Feature usage, market data, exports and archived strategy copies are
    # separate records and deliberately survive research-history deletion.
    return {"deleted": True, "run_id": run_id}


@app.get("/api/prop-presets")
def prop_presets():
    from synbai_nexus.engine import DEFAULT_VALIDATION_GATES, PROP_PRESETS
    return {"presets": [{"id": key, "label": value["label"], "rules": value["rules"]} for key, value in PROP_PRESETS.items()],
            "validation_gates": DEFAULT_VALIDATION_GATES,
            "disclaimer": "Rule presets are user-adjustable approximations for simulation; they are not affiliated with any prop firm."}


@app.get("/api/runs/{run_id}/events")
def run_events(run_id: str, request: Request, since: int = 0):
    """Server-Sent Events stream of live engine events for a run in this app session.

    Reconnect with ?since=<last seq> to resume without duplicates. Events are kept
    in memory only; completed runs remain readable through GET /api/runs/{run_id}.
    """
    owner_email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT status FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    since = max(0, int(since))

    def stream():
        cursor = since
        idle = 0.0
        yield "retry: 2000\n\n"
        while True:
            items, closed, known = _run_events_since(run_id, cursor)
            if not known:
                yield f"event: end\ndata: {json.dumps({'status': row['status'], 'reason': 'no live buffer'})}\n\n"
                return
            for item in items:
                cursor = item["seq"]
                yield f"id: {cursor}\nevent: {item.get('type', 'message')}\ndata: {json.dumps(item, ensure_ascii=False, allow_nan=False, default=str)}\n\n"
            if closed and not items:
                yield "event: end\ndata: {}\n\n"
                return
            if items:
                idle = 0.0
            else:
                idle += 0.25
                if idle >= 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
                time.sleep(0.25)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str, request: Request):
    owner_email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT status FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    if row["status"] not in ("queued", "running", "paused"):
        return {"status": row["status"], "cancelled": False}
    if run_id not in RUN_PROGRESS:
        # No live worker is tracking this run (its in-memory RUN_CANCEL/RUN_PAUSE events are gone,
        # e.g. after a server restart) -- setting them would silently do nothing and the Abort
        # button would spin forever. Mark it cancelled directly and close its event stream.
        payload = {"run_id": run_id, "status": "cancelled",
                   "progress": {"phase": "cancelled", "percent": 0, "message": "Cancelled: no active worker for this run (the server may have restarted)"}}
        _update_run(run_id, status="cancelled", payload=payload)
        _run_events_push(run_id, {"type": "run_end", "status": "cancelled"}, close=True)
        return {"status": "cancelled", "cancelled": True}
    if run_id in RUN_CANCEL:
        RUN_CANCEL[run_id].set()
    if run_id in RUN_PAUSE:
        RUN_PAUSE[run_id].set()
    RUN_PROGRESS[run_id].update({"status": "cancelling", "updated_at": time.time()})
    _run_events_push(run_id, {"type": "status", "status": "cancelling"})
    return {"status": "cancelling", "cancelled": True}


@app.post("/api/runs/{run_id}/pause")
def pause_run(run_id: str, request: Request):
    owner_email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT status FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    if row["status"] != "running" or run_id not in RUN_PAUSE:
        raise HTTPException(409, "Only a running job can be paused in this app session")
    RUN_PAUSE[run_id].clear()
    RUN_PROGRESS.get(run_id, {}).update({"status": "pause_requested", "pause_requested": True, "updated_at": time.time()})
    _run_events_push(run_id, {"type": "status", "status": "pause_requested"})
    return {"status": "pause_requested", "paused": True}


@app.post("/api/runs/{run_id}/resume")
def resume_run(run_id: str, request: Request):
    owner_email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT status FROM runs WHERE id=? AND owner_email=?", (run_id, owner_email)).fetchone()
    if not row:
        raise HTTPException(404, "Run not found")
    if row["status"] not in ("running", "paused") or run_id not in RUN_PAUSE:
        raise HTTPException(409, "This run cannot be resumed; only an active or paused job in this app session can continue")
    RUN_PAUSE[run_id].set()
    RUN_PROGRESS.get(run_id, {}).update({"status": "resuming", "pause_requested": False, "message": "Resuming from the paused checkpoint", "updated_at": time.time()})
    _run_events_push(run_id, {"type": "status", "status": "resuming"})
    return {"status": "resuming", "resumed": True}


@app.get("/api/runs/{run_id}/download")
def download_run(run_id: str, request: Request):
    owner_email = current_user(request)
    with db() as conn:
        row = conn.execute("SELECT result_json FROM runs WHERE id=? AND owner_email=?", (run_id,owner_email)).fetchone()
    if not row:
        raise HTTPException(404,"Run not found")
    report = _attach_final_holdout(json.loads(row["result_json"]),owner_email)
    content = json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)
    return Response(content,media_type="application/json",headers={"Content-Disposition":f'attachment; filename="synbai-nexus-run-{run_id}.json"'})



@app.post("/api/correlation")
def correlate(request: CorrelationRequest, http_request: Request):
    owner_email = current_user(http_request)
    with db() as conn:
        rows = conn.execute("SELECT id,result_json FROM runs WHERE id IN (?,?) AND status='completed' AND owner_email=?", (request.run_a, request.run_b, owner_email)).fetchall()
    runs_by_id = {row["id"]: json.loads(row["result_json"]) for row in rows}
    if request.run_a == request.run_b:
        raise HTTPException(422, "Choose two distinct completed runs")
    if request.run_a not in runs_by_id or request.run_b not in runs_by_id:
        raise HTTPException(404, "Both completed runs must exist")
    def daily(r):
        return {item["date"]: float(item["return"]) for item in r.get("oos_daily_returns", [])}
    a, b = daily(runs_by_id[request.run_a]), daily(runs_by_id[request.run_b])
    common = sorted(set(a) & set(b))
    if len(common) < 30:
        return {"available": False, "reason": "At least 30 aligned OOS daily observations are required", "n": len(common), "aligned_dates": common}
    av, bv = [a[d] for d in common], [b[d] for d in common]
    import numpy as np
    if np.std(av) == 0 or np.std(bv) == 0:
        return {"available": False, "reason": "Pearson is undefined for a constant return series", "n": len(common), "aligned_dates": common}
    coefficient = float(np.corrcoef(av, bv)[0, 1])
    reference_key = "pearson:" + hashlib.sha256(":".join(sorted((request.run_a, request.run_b))).encode("utf-8")).hexdigest()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _reserve_feature_usage(conn, owner_email, "pearson", reference_key)
        conn.execute("UPDATE feature_usage SET status='succeeded' WHERE owner_email=? AND feature='pearson' AND reference_key=? AND status='reserved'", (owner_email, reference_key))
    return {"available": True, "method": "Pearson correlation of aligned OOS daily simple returns", "n": len(common),
            "correlation": coefficient, "start": common[0], "end": common[-1],
            "run_a": request.run_a, "run_b": request.run_b,
            "aligned_returns": [{"date": d, "a": a[d], "b": b[d]} for d in common]}


