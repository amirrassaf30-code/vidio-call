
import os
import re
import uuid
import time
import hmac
import hashlib
import sqlite3
import secrets
from pathlib import Path
from functools import wraps

import yaml
from flask import (
    Flask, request, jsonify, session,
    send_from_directory, abort
)
from werkzeug.utils import secure_filename

# ==========================================
# PATHS
# ==========================================

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
UPLOADS = BASE / "uploads"
DATABASE = BASE / "database"

UPLOADS.mkdir(exist_ok=True)
DATABASE.mkdir(exist_ok=True)

# ==========================================
# CONFIGURATION
# ==========================================

config_file = BASE / "config.yaml"

if config_file.exists():
    with open(config_file, encoding="utf-8") as f:
        CONFIG = yaml.safe_load(f) or {}
else:
    CONFIG = {}

MAX_FILE = int(CONFIG.get("max_file_mb", 25)) * 1024 * 1024

DB_PATH = DATABASE / "connect.db"

# ==========================================
# SECRET
# ==========================================

SECRET = os.environ.get("CONNECT_SECRET")

if not SECRET:
    if os.environ.get("RENDER"):
        raise RuntimeError(
            "CONNECT_SECRET is missing. "
            "Set it in Render Environment Variables."
        )

    # Local development only
    secret_file = BASE / ".connect_secret"

    if secret_file.exists():
        SECRET = secret_file.read_text(encoding="utf-8").strip()
    else:
        SECRET = secrets.token_urlsafe(48)
        secret_file.write_text(SECRET, encoding="utf-8")

# ==========================================
# FLASK
# ==========================================

app = Flask(__name__)

app.secret_key = SECRET

app.config["MAX_CONTENT_LENGTH"] = MAX_FILE
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("COOKIE_SECURE", "0") == "1"
    or bool(os.environ.get("RENDER"))
)

app.config["PERMANENT_SESSION_LIFETIME"] = 60 * 60 * 24 * 30

# ==========================================
# DATABASE
# ==========================================

def db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():

    with db() as con:

        con.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id TEXT PRIMARY KEY,
            code_hash TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS members (
            conversation_id TEXT NOT NULL,
            account_id TEXT NOT NULL,

            PRIMARY KEY (conversation_id, account_id),

            FOREIGN KEY (conversation_id)
                REFERENCES conversations(id)
                ON DELETE CASCADE,

            FOREIGN KEY (account_id)
                REFERENCES accounts(id)
                ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            conversation_id TEXT NOT NULL,
            sender_id TEXT NOT NULL,

            type TEXT NOT NULL,
            body TEXT,

            file_id TEXT,
            filename TEXT,
            file_size INTEGER,

            created_at INTEGER NOT NULL,

            FOREIGN KEY (conversation_id)
                REFERENCES conversations(id)
                ON DELETE CASCADE,

            FOREIGN KEY (sender_id)
                REFERENCES accounts(id)
                ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_messages_conversation
        ON messages(conversation_id, id);

        CREATE TABLE IF NOT EXISTS login_attempts (
            ip TEXT PRIMARY KEY,
            count INTEGER NOT NULL,
            first_attempt INTEGER NOT NULL
        );
        """)


# ==========================================
# HELPERS
# ==========================================

def code_digest(code):

    return hmac.new(
        SECRET.encode(),
        code.encode(),
        hashlib.sha256
    ).hexdigest()


def clean_name(value):

    value = str(value or "").strip()

    value = "".join(
        c for c in value
        if c.isprintable()
    )

    return value[:24] or "Guest"


def valid_code(code):

    return bool(
        re.fullmatch(r"[0-9]{10}", str(code or ""))
    )


def current_user():

    account_id = session.get("account_id")

    if not account_id:
        return None

    with db() as con:

        return con.execute(
            """
            SELECT id, name, created_at
            FROM accounts
            WHERE id=?
            """,
            (account_id,)
        ).fetchone()


def login_required(fn):

    @wraps(fn)
    def wrapper(*args, **kwargs):

        if not current_user():
            return jsonify({
                "error": "Please login first."
            }), 401

        return fn(*args, **kwargs)

    return wrapper


def rate_limited():

    ip = request.remote_addr or "unknown"
    now = int(time.time())

    with db() as con:

        row = con.execute(
            """
            SELECT count, first_attempt
            FROM login_attempts
            WHERE ip=?
            """,
            (ip,)
        ).fetchone()

        if row and now - row["first_attempt"] < 600:

            if row["count"] >= 10:
                return True

            con.execute(
                """
                UPDATE login_attempts
                SET count=count+1
                WHERE ip=?
                """,
                (ip,)
            )

        else:

            con.execute(
                """
                INSERT INTO login_attempts(
                    ip, count, first_attempt
                )
                VALUES(?,?,?)

                ON CONFLICT(ip) DO UPDATE SET
                    count=excluded.count,
                    first_attempt=excluded.first_attempt
                """,
                (ip, 1, now)
            )

    return False


def is_member(con, conversation_id, account_id):

    return con.execute(
        """
        SELECT 1
        FROM members
        WHERE conversation_id=?
        AND account_id=?
        """,
        (conversation_id, account_id)
    ).fetchone() is not None


# ==========================================
# HOME
# ==========================================

@app.get("/")
def home():

    return send_from_directory(
        STATIC,
        "index.html"
    )


@app.get("/health")
def health():

    return jsonify({
        "ok": True,
        "service": "Local WiFi Chat"
    })


# ==========================================
# REGISTER
# ==========================================

@app.post("/api/register")
def register():

    data = request.get_json(silent=True) or {}

    code = str(data.get("code", ""))
    name = clean_name(data.get("name"))

    if not valid_code(code):

        return jsonify({
            "error": "Code must contain exactly 10 digits."
        }), 400

    if rate_limited():

        return jsonify({
            "error": "Too many attempts. Try later."
        }), 429

    account_id = uuid.uuid4().hex
    digest = code_digest(code)

    try:

        with db() as con:

            con.execute(
                """
                INSERT INTO accounts(
                    id, code_hash, name, created_at
                )
                VALUES(?,?,?,?)
                """,
                (
                    account_id,
                    digest,
                    name,
                    int(time.time())
                )
            )

    except sqlite3.IntegrityError:

        return jsonify({
            "error": "This code is already registered."
        }), 409

    session.clear()
    session.permanent = True
    session["account_id"] = account_id

    return jsonify({
        "ok": True,
        "user": {
            "id": account_id,
            "name": name
        }
    }), 201


# ==========================================
# LOGIN
# ==========================================

@app.post("/api/login")
def login():

    data = request.get_json(silent=True) or {}

    code = str(data.get("code", ""))

    if not valid_code(code):

        return jsonify({
            "error": "Invalid code."
        }), 400

    if rate_limited():

        return jsonify({
            "error": "Too many attempts. Try later."
        }), 429

    with db() as con:

        user = con.execute(
            """
            SELECT id, name
            FROM accounts
            WHERE code_hash=?
            """,
            (code_digest(code),)
        ).fetchone()

    if not user:

        return jsonify({
            "error": "Account not found."
        }), 401

    session.clear()
    session.permanent = True
    session["account_id"] = user["id"]

    return jsonify({
        "ok": True,
        "user": {
            "id": user["id"],
            "name": user["name"]
        }
    })


# ==========================================
# LOGOUT
# ==========================================

@app.post("/api/logout")
@login_required
def logout():

    session.clear()

    return jsonify({
        "ok": True
    })


# ==========================================
# CURRENT USER
# ==========================================

@app.get("/api/me")
def me():

    user = current_user()

    if not user:

        return jsonify({
            "logged_in": False
        })

    return jsonify({
        "logged_in": True,
        "user": {
            "id": user["id"],
            "name": user["name"]
        }
    })


# ==========================================
# CREATE PRIVATE CONVERSATION
# ==========================================

@app.post("/api/conversations")
@login_required
def create_conversation():

    data = request.get_json(silent=True) or {}

    code = str(data.get("code", ""))

    if not valid_code(code):

        return jsonify({
            "error": "Invalid 10-digit code."
        }), 400

    me = current_user()

    with db() as con:

        target = con.execute(
            """
            SELECT id, name
            FROM accounts
            WHERE code_hash=?
            """,
            (code_digest(code),)
        ).fetchone()

        if not target:

            return jsonify({
                "error": "User not found."
            }), 404

        if target["id"] == me["id"]:

            return jsonify({
                "error": "You cannot chat with yourself."
            }), 400

        existing = con.execute(
            """
            SELECT c.id
            FROM conversations c

            JOIN members m1
                ON m1.conversation_id=c.id

            JOIN members m2
                ON m2.conversation_id=c.id

            WHERE m1.account_id=?
            AND m2.account_id=?

            LIMIT 1
            """,
            (me["id"], target["id"])
        ).fetchone()

        if existing:

            return jsonify({
                "ok": True,
                "id": existing["id"],
                "name": target["name"]
            })

        conversation_id = uuid.uuid4().hex

        con.execute(
            """
            INSERT INTO conversations(id, created_at)
            VALUES(?,?)
            """,
            (
                conversation_id,
                int(time.time())
            )
        )

        con.executemany(
            """
            INSERT INTO members(
                conversation_id, account_id
            )
            VALUES(?,?)
            """,
            [
                (conversation_id, me["id"]),
                (conversation_id, target["id"])
            ]
        )

    return jsonify({
        "ok": True,
        "id": conversation_id,
        "name": target["name"]
    }), 201


# ==========================================
# LIST CONVERSATIONS
# ==========================================

@app.get("/api/conversations")
@login_required
def conversations():

    me = current_user()

    with db() as con:

        rows = con.execute(
            """
            SELECT
                c.id,
                a.name,

                (
                    SELECT body
                    FROM messages
                    WHERE conversation_id=c.id
                    ORDER BY id DESC
                    LIMIT 1
                ) AS last_message,

                (
                    SELECT type
                    FROM messages
                    WHERE conversation_id=c.id
                    ORDER BY id DESC
                    LIMIT 1
                ) AS last_type,

                (
                    SELECT created_at
                    FROM messages
                    WHERE conversation_id=c.id
                    ORDER BY id DESC
                    LIMIT 1
                ) AS last_time

            FROM conversations c

            JOIN members mine
                ON mine.conversation_id=c.id
                AND mine.account_id=?

            JOIN members other
                ON other.conversation_id=c.id
                AND other.account_id<>?

            JOIN accounts a
                ON a.id=other.account_id

            ORDER BY COALESCE(
                last_time, c.created_at
            ) DESC
            """,
            (me["id"], me["id"])
        ).fetchall()

    return jsonify({
        "conversations": [
            dict(row) for row in rows
        ]
    })


# ==========================================
# GET MESSAGES
# ==========================================

@app.get("/api/messages/<conversation_id>")
@login_required
def get_messages(conversation_id):

    me = current_user()

    try:
        after = max(
            0,
            int(request.args.get("after", 0))
        )
    except ValueError:
        after = 0

    with db() as con:

        if not is_member(
            con,
            conversation_id,
            me["id"]
        ):
            abort(404)

        rows = con.execute(
            """
            SELECT
                m.id,
                m.sender_id,
                m.type,
                m.body,
                m.file_id,
                m.filename,
                m.file_size,
                m.created_at,
                a.name AS sender_name

            FROM messages m

            JOIN accounts a
                ON a.id=m.sender_id

            WHERE m.conversation_id=?
            AND m.id>?

            ORDER BY m.id ASC
            LIMIT 200
            """,
            (conversation_id, after)
        ).fetchall()

    return jsonify({
        "messages": [
            {
                "id": r["id"],
                "sender_id": r["sender_id"],
                "sender_name": r["sender_name"],
                "type": r["type"],
                "body": r["body"],
                "file_id": r["file_id"],
                "filename": r["filename"],
                "file_size": r["file_size"],
                "time": time.strftime(
                    "%H:%M",
                    time.localtime(r["created_at"])
                )
            }
            for r in rows
        ]
    })


# ==========================================
# SEND MESSAGE
# ==========================================

@app.post("/api/messages/<conversation_id>")
@login_required
def post_message(conversation_id):

    me = current_user()

    data = request.get_json(silent=True) or {}

    body = str(
        data.get("message", "")
    ).strip()

    if not body or len(body) > 10000:

        return jsonify({
            "error": "Invalid message."
        }), 400

    with db() as con:

        if not is_member(
            con,
            conversation_id,
            me["id"]
        ):
            abort(404)

        cur = con.execute(
            """
            INSERT INTO messages(
                conversation_id,
                sender_id,
                type,
                body,
                created_at
            )
            VALUES(?,?,?,?,?)
            """,
            (
                conversation_id,
                me["id"],
                "text",
                body,
                int(time.time())
            )
        )

        message_id = cur.lastrowid

    return jsonify({
        "ok": True,
        "id": message_id
    }), 201


# ==========================================
# UPLOAD FILE
# ==========================================

@app.post("/api/files/<conversation_id>")
@login_required
def upload_file(conversation_id):

    me = current_user()

    uploaded = request.files.get("file")

    if not uploaded or not uploaded.filename:

        return jsonify({
            "error": "No file selected."
        }), 400

    filename = secure_filename(
        uploaded.filename
    )[:150]

    if not filename:

        return jsonify({
            "error": "Invalid filename."
        }), 400

    with db() as con:

        if not is_member(
            con,
            conversation_id,
            me["id"]
        ):
            abort(404)

    file_id = uuid.uuid4().hex

    path = UPLOADS / file_id

    try:

        uploaded.save(path)

        size = path.stat().st_size

        if size <= 0 or size > MAX_FILE:

            path.unlink(missing_ok=True)

            return jsonify({
                "error": "Invalid file size."
            }), 400

        with db() as con:

            cur = con.execute(
                """
                INSERT INTO messages(
                    conversation_id,
                    sender_id,
                    type,
                    file_id,
                    filename,
                    file_size,
                    created_at
                )
                VALUES(?,?,?,?,?,?,?)
                """,
                (
                    conversation_id,
                    me["id"],
                    "file",
                    file_id,
                    filename,
                    size,
                    int(time.time())
                )
            )

            message_id = cur.lastrowid

    except Exception:

        path.unlink(missing_ok=True)

        app.logger.exception(
            "File upload failed"
        )

        return jsonify({
            "error": "Upload failed."
        }), 500

    return jsonify({
        "ok": True,
        "id": message_id
    }), 201


# ==========================================
# DOWNLOAD FILE
# ==========================================

@app.get("/api/files/<file_id>")
@login_required
def download_file(file_id):

    me = current_user()

    with db() as con:

        row = con.execute(
            """
            SELECT m.filename

            FROM messages m

            JOIN members mem
                ON mem.conversation_id=m.conversation_id

            WHERE m.file_id=?
            AND mem.account_id=?
            """,
            (file_id, me["id"])
        ).fetchone()

    if not row:
        abort(404)

    path = UPLOADS / file_id

    if not path.is_file():
        abort(404)

    response = send_from_directory(
        UPLOADS,
        file_id,
        as_attachment=True,
        download_name=row["filename"],
        mimetype="application/octet-stream"
    )

    response.headers["X-Content-Type-Options"] = "nosniff"

    return response


# ==========================================
# ERRORS
# ==========================================

@app.errorhandler(404)
def not_found(error):

    return jsonify({
        "error": "Not found."
    }), 404


@app.errorhandler(413)
def too_large(error):

    return jsonify({
        "error": "File is too large."
    }), 413


@app.errorhandler(500)
def server_error(error):

    app.logger.exception("Internal server error")

    return jsonify({
        "error": "Internal server error."
    }), 500


# ==========================================
# START
# ==========================================

init_db()


if __name__ == "__main__":

    port = int(
        os.environ.get("PORT", "8765")
    )

    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True
    )
