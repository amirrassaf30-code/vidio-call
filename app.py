
import os
import re
import time
import uuid
import threading
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory, abort
from werkzeug.utils import secure_filename

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
UPLOADS = BASE / "uploads"
UPLOADS.mkdir(exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024

lock = threading.RLock()
messages = []
rooms = {}
files = {}
next_message_id = 1

MAX_MESSAGES = 2000
MAX_SIGNALS = 1500
PEER_TIMEOUT = 20


def clean_room(value):
    value = re.sub(r"[^a-zA-Z0-9_-]", "", str(value))
    return value[:32] or "main"


def get_room(name):
    name = clean_room(name)
    if name not in rooms:
        rooms[name] = {
            "peers": {},
            "signals": [],
            "next_signal": 1
        }
    return rooms[name]


def clean_name(value):
    return "".join(
        c for c in str(value or "Guest").strip()
        if c.isprintable()
    )[:24] or "Guest"


def add_message(data):
    global next_message_id

    item = {
        "id": next_message_id,
        "time": time.strftime("%H:%M"),
        **data
    }

    next_message_id += 1
    messages.append(item)

    if len(messages) > MAX_MESSAGES:
        del messages[:-MAX_MESSAGES]

    return item


def ice_servers():
    result = [
        {"urls": "stun:stun.l.google.com:19302"},
        {"urls": "stun:stun1.l.google.com:19302"}
    ]

    urls = os.environ.get("TURN_URLS", "").strip()
    username = os.environ.get("TURN_USERNAME", "").strip()
    credential = os.environ.get("TURN_CREDENTIAL", "").strip()

    if urls and username and credential:
        result.append({
            "urls": [u.strip() for u in urls.split(",") if u.strip()],
            "username": username,
            "credential": credential
        })

    return result


def remove_inactive(state):
    now = time.time()
    state["peers"] = {
        pid: peer
        for pid, peer in state["peers"].items()
        if now - peer["last_seen"] < PEER_TIMEOUT
    }


@app.get("/")
def home():
    return send_from_directory(STATIC, "index.html")


@app.get("/health")
def health():
    return jsonify({"ok": True})


@app.get("/api/config")
def config():
    return jsonify({"iceServers": ice_servers()})


@app.get("/api/messages")
def get_messages():
    room = clean_room(request.args.get("room", "main"))

    try:
        after = max(0, int(request.args.get("after", 0)))
    except ValueError:
        after = 0

    with lock:
        result = [
            m for m in messages
            if m["room"] == room and m["id"] > after
        ]

    return jsonify({"messages": result})


@app.post("/api/messages")
def post_message():
    data = request.get_json(silent=True) or {}

    room = clean_room(data.get("room", "main"))
    name = clean_name(data.get("name"))
    message = str(data.get("message", "")).strip()
    sender = str(data.get("sender", ""))[:64]

    if not message:
        return jsonify({"error": "Message is empty"}), 400

    if len(message) > 10000:
        return jsonify({"error": "Message is too long"}), 400

    with lock:
        item = add_message({
            "type": "text",
            "room": room,
            "name": name,
            "sender": sender,
            "message": message
        })

    return jsonify(item), 201


@app.post("/api/files")
def upload_file():
    uploaded = request.files.get("file")

    if not uploaded or not uploaded.filename:
        return jsonify({"error": "No file selected"}), 400

    original = uploaded.filename.replace("\\", "/").split("/")[-1]
    original = original[:180]

    if not original:
        return jsonify({"error": "Invalid filename"}), 400

    room = clean_room(request.form.get("room", "main"))
    name = clean_name(request.form.get("name"))
    sender = str(request.form.get("sender", ""))[:64]

    file_id = uuid.uuid4().hex
    extension = re.sub(
        r"[^a-zA-Z0-9.]",
        "",
        Path(secure_filename(original)).suffix
    )[:12]

    storage_name = file_id + extension
    path = UPLOADS / storage_name

    try:
        uploaded.save(path)
        size = path.stat().st_size

        if not size:
            path.unlink(missing_ok=True)
            return jsonify({"error": "The file is empty"}), 400

        if size > 25 * 1024 * 1024:
            path.unlink(missing_ok=True)
            return jsonify({"error": "Maximum file size is 25 MB"}), 413

        with lock:
            files[file_id] = {
                "storage_name": storage_name,
                "filename": original
            }

            item = add_message({
                "type": "file",
                "room": room,
                "name": name,
                "sender": sender,
                "file_id": file_id,
                "filename": original,
                "size": size
            })

        return jsonify(item), 201

    except Exception:
        path.unlink(missing_ok=True)
        app.logger.exception("Upload failed")
        return jsonify({"error": "File upload failed"}), 500


@app.get("/api/files/<file_id>")
def download_file(file_id):
    with lock:
        info = files.get(file_id)

    if not info:
        abort(404)

    path = UPLOADS / info["storage_name"]

    if not path.is_file():
        abort(404)

    response = send_from_directory(
        UPLOADS,
        info["storage_name"],
        as_attachment=True,
        download_name=info["filename"],
        mimetype="application/octet-stream"
    )

    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.post("/api/call/<room_name>/join")
def join_call(room_name):
    data = request.get_json(silent=True) or {}

    peer_id = str(data.get("peer_id", ""))[:64]
    name = clean_name(data.get("name"))

    if not peer_id:
        return jsonify({"error": "Invalid peer"}), 400

    with lock:
        state = get_room(room_name)
        remove_inactive(state)

        state["peers"][peer_id] = {
            "name": name,
            "last_seen": time.time()
        }

        peers = [
            {"id": pid, "name": peer["name"]}
            for pid, peer in state["peers"].items()
            if pid != peer_id
        ]

        count = len(state["peers"])

    return jsonify({
        "peers": peers,
        "online": count
    })


@app.post("/api/call/<room_name>/signal")
def send_signal(room_name):
    data = request.get_json(silent=True) or {}

    sender = str(data.get("from", ""))[:64]
    target = str(data.get("to", ""))[:64]
    signal_type = data.get("type")

    if not sender or not target:
        return jsonify({"error": "Invalid peer IDs"}), 400

    if signal_type not in ("offer", "answer", "candidate"):
        return jsonify({"error": "Invalid signal type"}), 400

    if data.get("data") is None:
        return jsonify({"error": "Missing signal data"}), 400

    with lock:
        state = get_room(room_name)
        remove_inactive(state)

        if sender not in state["peers"] or target not in state["peers"]:
            return jsonify({"error": "Peer is not in the room"}), 409

        signal = {
            "id": state["next_signal"],
            "from": sender,
            "to": target,
            "type": signal_type,
            "data": data["data"]
        }

        state["next_signal"] += 1
        state["signals"].append(signal)

        if len(state["signals"]) > MAX_SIGNALS:
            state["signals"] = state["signals"][-MAX_SIGNALS:]

    return jsonify({"ok": True}), 201


@app.get("/api/call/<room_name>/signal")
def receive_signal(room_name):
    peer_id = request.args.get("peer_id", "")[:64]

    try:
        after = max(0, int(request.args.get("after", 0)))
    except ValueError:
        after = 0

    with lock:
        state = get_room(room_name)

        result = [
            signal for signal in state["signals"]
            if signal["to"] == peer_id and signal["id"] > after
        ]

    return jsonify({"signals": result})


@app.post("/api/call/<room_name>/leave")
def leave_call(room_name):
    data = request.get_json(silent=True) or {}
    peer_id = str(data.get("peer_id", ""))[:64]

    with lock:
        state = get_room(room_name)
        state["peers"].pop(peer_id, None)

        state["signals"] = [
            signal for signal in state["signals"]
            if signal["from"] != peer_id and signal["to"] != peer_id
        ]

    return jsonify({"ok": True})


@app.errorhandler(413)
def too_large(error):
    return jsonify({"error": "Maximum file size is 25 MB"}), 413


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    app.run(host="0.0.0.0", port=port, threaded=True)
