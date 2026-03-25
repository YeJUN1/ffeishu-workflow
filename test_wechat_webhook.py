import argparse
import base64
import json
import struct
import sys

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from project_config import (
    WECHAT_APPID,
    WECHAT_ENCODING_AES_KEY,
    WECHAT_SAMPLE_EVENT,
    WECHAT_SHOP_TOKEN,
)


DEFAULT_URL = "http://127.0.0.1:8080/wechat-shop/webhook"
DEFAULT_TIMESTAMP = "1774140743"
DEFAULT_NONCE = "1394106557"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a valid WeChat-style encrypted webhook and send it to the local Flask service."
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="Local webhook URL.")
    parser.add_argument(
        "--timestamp",
        default=DEFAULT_TIMESTAMP,
        help="Query parameter timestamp.",
    )
    parser.add_argument(
        "--nonce",
        default=DEFAULT_NONCE,
        help="Query parameter nonce.",
    )
    parser.add_argument(
        "--event-file",
        help="Optional JSON file to override the default sample event.",
    )
    return parser.parse_args()


def calc_sha1(*parts: str) -> str:
    values = sorted(parts)
    joined = "".join(values)
    import hashlib

    return hashlib.sha1(joined.encode("utf-8")).hexdigest()


def pkcs7_pad(data: bytes, block_size: int = 32) -> bytes:
    pad = block_size - (len(data) % block_size)
    return data + bytes([pad]) * pad


def encrypt_message(message: str, appid: str, encoding_aes_key: str) -> str:
    aes_key = base64.b64decode(encoding_aes_key + "=")
    iv = aes_key[:16]
    random16 = b"0123456789abcdef"
    msg = message.encode("utf-8")
    payload = random16 + struct.pack(">I", len(msg)) + msg + appid.encode("utf-8")
    padded = pkcs7_pad(payload)
    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(encrypted).decode("utf-8")


def load_event(event_file: str | None) -> dict:
    if not event_file:
        return WECHAT_SAMPLE_EVENT
    with open(event_file, "r", encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    args = parse_args()
    event = load_event(args.event_file)
    message = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    encrypt = encrypt_message(message, WECHAT_APPID, WECHAT_ENCODING_AES_KEY)
    signature = calc_sha1(WECHAT_SHOP_TOKEN, args.timestamp, args.nonce)
    msg_signature = calc_sha1(
        WECHAT_SHOP_TOKEN,
        args.timestamp,
        args.nonce,
        encrypt,
    )

    params = {
        "timestamp": args.timestamp,
        "nonce": args.nonce,
        "signature": signature,
        "msg_signature": msg_signature,
    }
    body = {"Encrypt": encrypt}

    try:
        response = requests.post(args.url, params=params, json=body, timeout=10)
    except requests.RequestException as exc:
        print(f"Request failed: {exc}", file=sys.stderr)
        return 1

    print(f"HTTP {response.status_code}")
    print(json.dumps(response.json(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
