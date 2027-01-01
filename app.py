
import os
import time
import threading
import re

from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__)

lock = threading.RLock()

messages = []
next_message_id = 1

rooms = {}

MAX_MESSAGES = 1000
PEER_TIMEOUT = 18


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


@app.route("/")
def home():
    return send_from_directory("static", "index.html")


@app.route("/health")
def health():
    return jsonify({"ok": True})


@app.route("/api/messages", methods=["GET"])
def get_messages():
    try:
        after = int(request.args.get("after", 0))
    except ValueError:
        after = 0

    with lock:
        result = [
            m for m in messages
            if m["id"] > after
        ]

    return jsonify({"messages": result})


@app.route("/api/messages", methods=["POST"])
def post_message():
    global next_message_id

    data = request.get_json(silent=True) or {}

    name = str(data.get("name", "کاربر"))[:24].strip()
    message = str(data.get("message", ""))[:2000].strip()

    if not message:
        return jsonify({"error": "empty message"}), 400

    with lock:
        item = {
            "id": next_message_id,
            "name": name or "کاربر",
            "message": message,
            "time": time.strftime("%H:%M")
        }

        next_message_id += 1
        messages.append(item)

        if len(messages) > MAX_MESSAGES:
            del messages[:-MAX_MESSAGES]

    return jsonify(item), 201


# ثبت حضور کاربران، حتی قبل از شروع تماس
@app.route("/api/call/<room>/join", methods=["POST"])
def join_call(room):

    data = request.get_json(silent=True) or {}

    peer_id = str(data.get("peer_id", ""))[:64]
    name = str(data.get("name", "کاربر"))[:24]

    if not peer_id:
        return jsonify({"error": "peer_id required"}), 400

    with lock:

        state = get_room(room)
        now = time.time()

        state["peers"] = {
            pid: peer
            for pid, peer in state["peers"].items()
            if now - peer["last_seen"] < PEER_TIMEOUT
        }

        state["peers"][peer_id] = {
            "name": name,
            "last_seen": now
        }

        peers = [
            {
                "id": pid,
                "name": peer["name"]
            }
            for pid, peer in state["peers"].items()
            if pid != peer_id
        ]

    return jsonify({
        "peers": peers,
        "online": len(peers) + 1
    })


# ارسال سیگنال
@app.route("/api/call/<room>/signal", methods=["POST"])
def send_signal(room):

    data = request.get_json(silent=True) or {}

    sender = str(data.get("from", ""))[:64]
    target = str(data.get("to", ""))[:64]
    signal_type = data.get("type")

    if not sender or not target:
        return jsonify({"error": "invalid peers"}), 400

    if signal_type not in ["offer", "answer", "candidate"]:
        return jsonify({"error": "invalid signal"}), 400

    with lock:

        state = get_room(room)

        signal = {
            "id": state["next_signal"],
            "from": sender,
            "to": target,
            "type": signal_type,
            "data": data.get("data")
        }

        state["next_signal"] += 1
        state["signals"].append(signal)

        if len(state["signals"]) > 1000:
            state["signals"] = state["signals"][-1000:]

    return jsonify({"ok": True})


# دریافت سیگنال‌ها
@app.route("/api/call/<room>/signal", methods=["GET"])
def receive_signal(room):

    peer_id = request.args.get("peer_id", "")

    try:
        after = int(request.args.get("after", 0))
    except ValueError:
        after = 0

    with lock:

        state = get_room(room)

        result = [
            signal
            for signal in state["signals"]
            if signal["to"] == peer_id
            and signal["id"] > after
        ]

    return jsonify({"signals": result})


# خروج از اتاق
@app.route("/api/call/<room>/leave", methods=["POST"])
def leave_call(room):

    data = request.get_json(silent=True) or {}
    peer_id = str(data.get("peer_id", ""))[:64]

    with lock:

        state = get_room(room)

        state["peers"].pop(peer_id, None)

        state["signals"] = [
            signal
            for signal in state["signals"]
            if signal["from"] != peer_id
            and signal["to"] != peer_id
        ]

    return jsonify({"ok": True})


if __name__ == "__main__":

    port = int(os.environ.get("PORT", 8765))

    app.run(
        host="0.0.0.0",
        port=port
    )
