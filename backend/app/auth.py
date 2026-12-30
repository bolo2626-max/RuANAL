"""Server-side, revocable sessions for the editorial pilot.

Demo identities exist only behind an explicit RUANAL_DEMO_MODE switch. Production
identities use configured credentials; there is no role supplied by the browser.
Only a token digest is stored. Source content is never written to this database.
"""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
import hashlib
import hmac
from pathlib import Path
import secrets
import sqlite3
import time

from fastapi import HTTPException, Request

from .config import Settings

COOKIE_NAME = "ruanal_session"


@dataclass(frozen=True)
class Actor:
    username: str
    role: str
    session_id: str


class AuthStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.path = Path(settings.auth_database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    session_id TEXT PRIMARY KEY, username TEXT NOT NULL,
                    role TEXT NOT NULL, csrf_token TEXT NOT NULL,
                    expires_at REAL NOT NULL, revoked_at REAL,
                    realm TEXT NOT NULL DEFAULT 'legacy'
                );
                CREATE INDEX IF NOT EXISTS auth_sessions_user ON auth_sessions(username);
                CREATE TABLE IF NOT EXISTS auth_login_attempts (
                    bucket TEXT PRIMARY KEY, since REAL NOT NULL, failures INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS auth_access (
                    username TEXT PRIMARY KEY, disabled_at REAL
                );
                CREATE TABLE IF NOT EXISTS auth_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL,
                    action TEXT NOT NULL, target TEXT NOT NULL, occurred_at REAL NOT NULL
                );
            """)
            # Existing unscoped cookies are intentionally invalidated on upgrade.
            if "realm" not in {row["name"] for row in db.execute("PRAGMA table_info(auth_sessions)")}:
                db.execute("ALTER TABLE auth_sessions ADD COLUMN realm TEXT NOT NULL DEFAULT 'legacy'")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @property
    def realm(self) -> str:
        return "demo" if self.settings.demo_mode else "configured"

    def _credentials(self) -> dict[str, tuple[str, str]]:
        if self.settings.demo_mode:
            return {
                "editor": (self.settings.editor_password or "editor-demo", "editor"),
                "journalist": (self.settings.journalist_password or "journalist-demo", "journalist"),
            }
        if (len(self.settings.editor_password) < 12 or len(self.settings.journalist_password) < 12
                or hmac.compare_digest(self.settings.editor_password.encode(), self.settings.journalist_password.encode())):
            raise HTTPException(503, "Облікові записи ще не налаштовано")
        return {
            "editor": (self.settings.editor_password, "editor"),
            "journalist": (self.settings.journalist_password, "journalist"),
        }

    def login(self, username: str, password: str, client: str) -> tuple[str, Actor, str]:
        configured = self._credentials()
        now = time.time()
        # Bound attack state per client, not per arbitrary attacker-controlled username.
        bucket = self.digest(client)
        with self.connect() as db:
            db.execute("DELETE FROM auth_login_attempts WHERE since < ?", (now - 300,))
            row = db.execute("SELECT failures FROM auth_login_attempts WHERE bucket=?", (bucket,)).fetchone()
            if row and row["failures"] >= 10:
                raise HTTPException(429, "Забагато спроб. Спробуйте пізніше.")
            expected, role = configured.get(username, (secrets.token_urlsafe(32), ""))
            valid = hmac.compare_digest(password.encode(), expected.encode()) and bool(role)
            disabled = db.execute("SELECT 1 FROM auth_access WHERE username=? AND disabled_at IS NOT NULL", (username,)).fetchone()
            valid = valid and not disabled
            if not valid:
                db.execute("INSERT INTO auth_login_attempts(bucket,since,failures) VALUES(?,?,1) "
                           "ON CONFLICT(bucket) DO UPDATE SET failures=failures+1", (bucket, now))
                db.commit()
                raise HTTPException(401, "Неправильне ім’я користувача або пароль")
            db.execute("DELETE FROM auth_login_attempts WHERE bucket=?", (bucket,))
            token = secrets.token_urlsafe(32)
            csrf = secrets.token_urlsafe(32)
            digest = self.digest(token)
            db.execute("INSERT INTO auth_sessions(session_id,username,role,csrf_token,expires_at,revoked_at,realm) "
                       "VALUES(?,?,?,?,?,NULL,?)",
                       (digest, username, role, csrf, now + self.settings.session_seconds, self.realm))
            db.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now,))
        return token, Actor(username, role, digest), csrf

    def session(self, token: str | None):
        if not token or len(token) > 256:
            raise HTTPException(401, "Увійдіть у свій обліковий запис")
        # A previous cookie cannot keep an unconfigured production app accessible.
        self._credentials()
        with self.connect() as db:
            row = db.execute("SELECT s.* FROM auth_sessions s WHERE s.session_id=? AND s.revoked_at IS NULL AND s.expires_at>? "
                             "AND s.realm=? "
                             "AND NOT EXISTS (SELECT 1 FROM auth_access a WHERE a.username=s.username AND a.disabled_at IS NOT NULL)",
                             (self.digest(token), time.time(), self.realm)).fetchone()
        if not row:
            raise HTTPException(401, "Сеанс завершився або доступ закрито")
        return Actor(row["username"], row["role"], row["session_id"]), row["csrf_token"]

    def revoke(self, actor: Actor):
        with self.connect() as db:
            db.execute("UPDATE auth_sessions SET revoked_at=? WHERE session_id=?", (time.time(), actor.session_id))

    def revoke_user(self, username: str, by: str) -> int:
        if username not in ("editor", "journalist"):
            raise HTTPException(404, "Користувача не знайдено")
        with self.connect() as db:
            db.execute("INSERT INTO auth_access(username,disabled_at) VALUES(?,?) "
                       "ON CONFLICT(username) DO UPDATE SET disabled_at=excluded.disabled_at", (username, time.time()))
            result = db.execute("UPDATE auth_sessions SET revoked_at=? WHERE username=? AND revoked_at IS NULL",
                                (time.time(), username))
            db.execute("INSERT INTO auth_audit(actor,action,target,occurred_at) VALUES(?,?,?,?)",
                       (by, "revoke_access", username, time.time()))
            return result.rowcount

    def restore_user(self, username: str, by: str):
        if username not in ("editor", "journalist"):
            raise HTTPException(404, "Користувача не знайдено")
        with self.connect() as db:
            db.execute("UPDATE auth_access SET disabled_at=NULL WHERE username=?", (username,))
            db.execute("INSERT INTO auth_audit(actor,action,target,occurred_at) VALUES(?,?,?,?)",
                       (by, "restore_access", username, time.time()))


def get_actor(request: Request) -> Actor:
    actor = getattr(request.state, "actor", None)
    if actor is None:
        actor, _ = request.app.state.auth.session(request.cookies.get(COOKIE_NAME))
    return actor


def require_editor(request: Request) -> Actor:
    actor = get_actor(request)
    if actor.role != "editor":
        raise HTTPException(403, "Доступно лише редактору")
    return actor
