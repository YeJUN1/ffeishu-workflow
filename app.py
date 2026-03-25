import base64
import json
import os
import struct
from hashlib import sha1
from pathlib import Path
from typing import Any

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from flask import Flask, jsonify, request

from project_config import (
    WECHAT_APPID,
    WECHAT_ENCODING_AES_KEY,
    WECHAT_SHOP_TOKEN,
)


DEFAULT_CALLBACK_URL = (
    "https://open.feishu.cn/anycross/trigger/callback/"
    "MGU4MmM4MWIwZmJiN2NjNmZiMDIxYjQ5YTllZWRjNTMx"
)
DEFAULT_TIMEOUT_MS = 15_000
DEFAULT_WECHAT_TOKEN = WECHAT_SHOP_TOKEN
DEFAULT_WECHAT_APPID = WECHAT_APPID
DEFAULT_WECHAT_ENCODING_AES_KEY = WECHAT_ENCODING_AES_KEY
LOCAL_EVENT_DIR = Path("data/events")

app = Flask(__name__)


def get_callback_url() -> str:
    return os.getenv("FEISHU_CALLBACK_URL", DEFAULT_CALLBACK_URL)


def get_timeout_seconds() -> float:
    timeout_ms = int(os.getenv("FEISHU_TIMEOUT_MS", str(DEFAULT_TIMEOUT_MS)))
    return timeout_ms / 1000


def get_wechat_token() -> str:
    return os.getenv("WECHAT_SHOP_TOKEN", DEFAULT_WECHAT_TOKEN)


def get_wechat_appid() -> str:
    return os.getenv("WECHAT_APPID", DEFAULT_WECHAT_APPID)


def get_wechat_encoding_aes_key() -> str:
    return os.getenv("WECHAT_ENCODING_AES_KEY", DEFAULT_WECHAT_ENCODING_AES_KEY)


def calc_sha1(*parts: str) -> str:
    values = sorted(parts)
    joined = "".join(values)
    return sha1(joined.encode("utf-8")).hexdigest()


def decode_encoding_aes_key(encoding_aes_key: str) -> bytes:
    padded = encoding_aes_key + "="
    return base64.b64decode(padded)


def pkcs7_unpad(data: bytes) -> bytes:
    if not data:
        raise ValueError("Empty decrypted payload.")

    pad = data[-1]
    if pad < 1 or pad > 32:
        raise ValueError("Invalid PKCS7 padding.")
    if data[-pad:] != bytes([pad]) * pad:
        raise ValueError("Malformed PKCS7 padding.")
    return data[:-pad]


def decrypt_wechat_message(encrypt: str, encoding_aes_key: str) -> tuple[str, str]:
    aes_key = decode_encoding_aes_key(encoding_aes_key)
    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(aes_key[:16]))
    decryptor = cipher.decryptor()
    decrypted = decryptor.update(base64.b64decode(encrypt)) + decryptor.finalize()
    plain = pkcs7_unpad(decrypted)

    if len(plain) < 20:
        raise ValueError("Decrypted payload is too short.")

    message_length = struct.unpack(">I", plain[16:20])[0]
    message_start = 20
    message_end = message_start + message_length
    if len(plain) < message_end:
        raise ValueError("Invalid message length in decrypted payload.")

    message = plain[message_start:message_end].decode("utf-8")
    appid = plain[message_end:].decode("utf-8")
    return message, appid


def try_parse_json(raw_message: str) -> Any:
    return json.loads(raw_message)


def extract_order_event(message: dict[str, Any]) -> dict[str, Any]:
    event = message.get("Event")
    order_info = message.get("order_info")
    if not isinstance(order_info, dict):
        raise ValueError("Missing order_info in decrypted message.")

    order_id = order_info.get("order_id")
    if not order_id:
        raise ValueError("Missing order_info.order_id in decrypted message.")

    return {
        "event": event,
        "openid": message.get("FromUserName"),
        "to_user_name": message.get("ToUserName"),
        "create_time": message.get("CreateTime"),
        "msg_type": message.get("MsgType"),
        "order_id": order_id,
        "pay_time": order_info.get("pay_time"),
        "settle_time": order_info.get("settle_time"),
        "order_info": order_info,
    }


def persist_local_event(bucket: str, event_data: dict[str, Any]) -> str:
    LOCAL_EVENT_DIR.mkdir(parents=True, exist_ok=True)
    filepath = LOCAL_EVENT_DIR / f"{bucket}.jsonl"
    with filepath.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event_data, ensure_ascii=False) + "\n")
    return str(filepath)


def handle_order_pay(event_data: dict[str, Any]) -> dict[str, Any]:
    filepath = persist_local_event("order_pay", event_data)
    return {"route": "order_pay", "storage": "local_file", "filepath": filepath}


def handle_order_settle(event_data: dict[str, Any]) -> dict[str, Any]:
    filepath = persist_local_event("order_settle", event_data)
    return {
        "route": "order_settle",
        "storage": "local_file",
        "filepath": filepath,
    }


def handle_aftersale(event_data: dict[str, Any]) -> dict[str, Any]:
    filepath = persist_local_event("aftersale", event_data)
    return {"route": "aftersale", "storage": "local_file", "filepath": filepath}


def dispatch_event(event_data: dict[str, Any]) -> dict[str, Any]:
    event = event_data.get("event")
    if event == "channels_ec_order_pay":
        return handle_order_pay(event_data)
    if event == "channels_ec_order_settle":
        return handle_order_settle(event_data)
    if "aftersale" in str(event):
        return handle_aftersale(event_data)
    raise ValueError(f"Unsupported event: {event}")


def get_required_query_param(name: str) -> str | None:
    value = request.args.get(name)
    if value:
        return value
    return None


@app.get("/healthz")
def healthz() -> Any:
    return jsonify({"ok": True})


@app.route("/wechat-shop/webhook", methods=["GET", "POST"])
def wechat_shop_webhook() -> Any:
    token = get_wechat_token()
    if not token:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "missing_token",
                    "message": "Set WECHAT_SHOP_TOKEN before using this endpoint.",
                }
            ),
            500,
        )

    if request.method != "POST":
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "unsupported_method",
                    "message": "Only POST requests are allowed for this step.",
                    "method": request.method,
                }
            ),
            405,
        )

    timestamp = get_required_query_param("timestamp")
    nonce = get_required_query_param("nonce")
    signature = get_required_query_param("signature")
    msg_signature = get_required_query_param("msg_signature")

    missing_query = [
        name
        for name, value in {
            "timestamp": timestamp,
            "nonce": nonce,
            "signature": signature,
            "msg_signature": msg_signature,
        }.items()
        if not value
    ]
    if missing_query:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "missing_query_params",
                    "missing": missing_query,
                }
            ),
            400,
        )

    if not request.is_json:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "unsupported_media_type",
                    "message": "Request body must be JSON.",
                }
            ),
            415,
        )

    payload = request.get_json(silent=True)
    if payload is None:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "invalid_json",
                    "message": "Request body must be valid JSON.",
                }
            ),
            400,
        )

    expected_signature = calc_sha1(token, timestamp, nonce)
    if signature != expected_signature:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "invalid_signature",
                    "expected_signature": expected_signature,
                    "received_signature": signature,
                }
            ),
            401,
        )

    encrypt = payload.get("Encrypt")
    if not isinstance(encrypt, str) or not encrypt:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "missing_encrypt",
                    "message": "Request body must contain a non-empty Encrypt field.",
                }
            ),
            400,
        )

    expected_msg_signature = calc_sha1(token, timestamp, nonce, encrypt)
    if msg_signature != expected_msg_signature:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "invalid_msg_signature",
                    "expected_msg_signature": expected_msg_signature,
                    "received_msg_signature": msg_signature,
                }
            ),
            401,
        )

    encoding_aes_key = get_wechat_encoding_aes_key()
    if not encoding_aes_key:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "missing_encoding_aes_key",
                    "message": "Set WECHAT_ENCODING_AES_KEY before decrypting Encrypt.",
                }
            ),
            500,
        )

    try:
        decrypted_message, decrypted_appid = decrypt_wechat_message(
            encrypt,
            encoding_aes_key,
        )
    except Exception as exc:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "decrypt_failed",
                    "message": str(exc),
                }
            ),
            400,
        )

    try:
        parsed_message = try_parse_json(decrypted_message)
    except Exception as exc:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "json_parse_failed",
                    "message": str(exc),
                    "decrypted_message": decrypted_message,
                }
            ),
            400,
        )

    configured_appid = get_wechat_appid()
    if decrypted_appid != configured_appid:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "invalid_appid",
                    "expected_appid": configured_appid,
                    "received_appid": decrypted_appid,
                }
            ),
            401,
        )

    if not isinstance(parsed_message, dict):
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "invalid_message_type",
                    "message": "Decrypted JSON message must be an object.",
                }
            ),
            400,
        )

    try:
        event_data = extract_order_event(parsed_message)
        processing = dispatch_event(event_data)
    except ValueError as exc:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "unsupported_or_invalid_event",
                    "message": str(exc),
                }
            ),
            422,
        )
    except Exception as exc:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": "event_processing_failed",
                    "message": str(exc),
                }
            ),
            502,
        )

    return jsonify(
        {
            "ok": True,
            "message": (
                "POST method, signatures, decrypt, JSON parse, appid "
                "verification, and order event extraction passed."
            ),
            "processing": processing,
            "config": {
                "appid": configured_appid,
                "encoding_aes_key_set": bool(encoding_aes_key),
            },
            "query": request.args.to_dict(flat=True),
            "body": payload,
            "decrypted": {
                "appid": decrypted_appid,
                "message": parsed_message,
                "raw_message": decrypted_message,
            },
            "event_data": event_data,
        }
    )


@app.post("/trigger")
def trigger() -> Any:
    if not request.is_json:
        return (
            jsonify(
                {
                    "error": "unsupported_media_type",
                    "message": "This trigger only accepts application/json requests.",
                }
            ),
            415,
        )

    payload = request.get_json(silent=True)
    if payload is None:
        return (
            jsonify(
                {
                    "error": "invalid_json",
                    "message": "Request body must be valid JSON.",
                }
            ),
            400,
        )

    try:
        response = requests.post(
            get_callback_url(),
            json=payload,
            timeout=get_timeout_seconds(),
            headers={"Content-Type": "application/json"},
        )
    except requests.Timeout:
        return (
            jsonify(
                {
                    "error": "callback_timeout",
                    "message": "Feishu callback did not respond before the local"
                    " relay timeout.",
                }
            ),
            504,
        )
    except requests.RequestException as exc:
        return (
            jsonify(
                {
                    "error": "callback_request_failed",
                    "message": str(exc),
                }
            ),
            502,
        )

    content_type = response.headers.get("Content-Type", "")
    if "application/json" in content_type.lower():
        body: Any = response.json()
    else:
        body = {"raw": response.text}

    return jsonify(
        {
            "callback_status": response.status_code,
            "callback_body": body,
        }
    ), response.status_code


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "8080"))
    app.run(host=host, port=port)
