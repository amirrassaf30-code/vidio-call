
import os
import re
import time
import threading

from pathlib import Path
from flask import (
    Flask,
    jsonify,
    request,
    send_from_directory
)

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)

lock = threading.RLock()

messages = []
next_message_id = 1

rooms = {}

MAX_MESSAGES = 1000
MAX_SIGNALS = 1000
PEER_TIMEOUT = 20


def clean_room(value):
    value = re.sub(
        r"[^a-zA-Z0-9_-]",
        "",
        str(value)
    )

    return value[:32] or "main"


def get_room(room_name):

    room_name = clean_room(room_name)

    if room_name not in rooms:

        rooms[room_name] = {
            "peers": {},
            "signals": [],
            "next_signal": 1
        }

    return rooms[room_name]


def remove_inactive_peers(state):

    now = time.time()

    state["peers"] = {
        peer_id: peer
        for peer_id, peer in state["peers"].items()
        if now - peer["last_seen"] < PEER_TIMEOUT
    }


# MAIN PAGE

@app.route("/")
def home():

    return send_from_directory(
        BASE_DIR / "static",
        "index.html"
    )


# HEALTH CHECK

@app.route("/health")
def health():

    return jsonify({
        "ok": True,
        "service": "Online Mobile Chat"
    })


# GET CHAT MESSAGES

@app.route("/api/messages", methods=["GET"])
def get_messages():

    try:

        after = max(
            0,
            int(request.args.get("after", 0))
        )

    except ValueError:

        after = 0

    with lock:

        result = [
            message
            for message in messages
            if message["id"] > after
        ]

    return jsonify({
        "messages": result
    })


# SEND CHAT MESSAGE

@app.route("/api/messages", methods=["POST"])
def post_message():

    global next_message_id

    data = request.get_json(silent=True) or {}

    name = str(
        data.get("name", "کاربر")
    ).strip()[:24]

    message = str(
        data.get("message", "")
    ).strip()[:2000]

    if not message:

        return jsonify({
            "error": "Message cannot be empty"
        }), 400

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


# USER PRESENCE

@app.route(
    "/api/call/<room_name>/join",
    methods=["POST"]
)
def join_call(room_name):

    data = request.get_json(silent=True) or {}

    peer_id = str(
        data.get("peer_id", "")
    )[:64]

    name = str(
        data.get("name", "کاربر")
    ).strip()[:24]

    if not peer_id:

        return jsonify({
            "error": "peer_id required"
        }), 400

    with lock:

        state = get_room(room_name)

        remove_inactive_peers(state)

        state["peers"][peer_id] = {
            "name": name or "کاربر",
            "last_seen": time.time()
        }

        peers = [
            {
                "id": other_id,
                "name": peer["name"]
            }

            for other_id, peer
            in state["peers"].items()

            if other_id != peer_id
        ]

        online = len(state["peers"])

    return jsonify({
        "peers": peers,
        "online": online
    })


# SEND WEBRTC SIGNAL

@app.route(
    "/api/call/<room_name>/signal",
    methods=["POST"]
)
def send_signal(room_name):

    data = request.get_json(silent=True) or {}

    sender = str(
        data.get("from", "")
    )[:64]

    target = str(
        data.get("to", "")
    )[:64]

    signal_type = data.get("type")

    if not sender or not target:

        return jsonify({
            "error": "Invalid peer IDs"
        }), 400

    if signal_type not in (
        "offer",
        "answer",
        "candidate"
    ):

        return jsonify({
            "error": "Invalid signal type"
        }), 400

    if data.get("data") is None:

        return jsonify({
            "error": "Signal data is missing"
        }), 400

    with lock:

        state = get_room(room_name)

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

    return jsonify({
        "ok": True,
        "signal_id": signal["id"]
    })


# RECEIVE WEBRTC SIGNALS

@app.route(
    "/api/call/<room_name>/signal",
    methods=["GET"]
)
def receive_signal(room_name):

    peer_id = request.args.get(
        "peer_id",
        ""
    )[:64]

    try:

        after = max(
            0,
            int(request.args.get("after", 0))
        )

    except ValueError:

        after = 0

    with lock:

        state = get_room(room_name)

        result = [
            signal

            for signal in state["signals"]

            if signal["to"] == peer_id
            and signal["id"] > after
        ]

    return jsonify({
        "signals": result
    })


# LEAVE ROOM

@app.route(
    "/api/call/<room_name>/leave",
    methods=["POST"]
)
def leave_call(room_name):

    data = request.get_json(silent=True) or {}

    peer_id = str(
        data.get("peer_id", "")
    )[:64]

    with lock:

        state = get_room(room_name)

        state["peers"].pop(
            peer_id,
            None
        )

        state["signals"] = [
            signal

            for signal in state["signals"]

            if signal["from"] != peer_id
            and signal["to"] != peer_id
        ]

    return jsonify({
        "ok": True
    })


# START SERVER

if __name__ == "__main__":

    port = int(
        os.environ.get("PORT", 8765)
    )

    print("Online Mobile Chat Server")
    print(f"Port: {port}")

    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True
    )
