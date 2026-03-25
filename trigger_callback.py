import argparse
import json
import sys
from pathlib import Path
from typing import Any

import requests


DEFAULT_CALLBACK_URL = (
    "https://open.feishu.cn/anycross/trigger/callback/"
    "MGU4MmM4MWIwZmJiN2NjNmZiMDIxYjQ5YTllZWRjNTMx"
)
DEFAULT_TIMEOUT_MS = 15_000
DEFAULT_PAYLOAD = {
    "event": "test_trigger",
    "source": "python",
    "message": "hello feishu workflow",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send a JSON trigger request to the Feishu AnyCross callback URL."
    )
    parser.add_argument(
        "--callback-url",
        default=DEFAULT_CALLBACK_URL,
        help="Feishu AnyCross callback URL.",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=DEFAULT_TIMEOUT_MS,
        help="HTTP client timeout in milliseconds. Use a value larger than the"
        " workflow timeout if you want to capture Feishu's timeout response.",
    )
    parser.add_argument(
        "--payload",
        help="Inline JSON payload string. Example: '{\"event\":\"demo\"}'",
    )
    parser.add_argument(
        "--payload-file",
        help="Path to a JSON file used as the request body.",
    )
    return parser.parse_args()


def load_payload(args: argparse.Namespace) -> Any:
    if args.payload and args.payload_file:
        raise ValueError("Use only one of --payload or --payload-file.")

    if args.payload:
        return json.loads(args.payload)

    if args.payload_file:
        return json.loads(Path(args.payload_file).read_text(encoding="utf-8"))

    return DEFAULT_PAYLOAD


def main() -> int:
    args = parse_args()

    try:
        payload = load_payload(args)
    except Exception as exc:
        print(f"Failed to load JSON payload: {exc}", file=sys.stderr)
        return 2

    try:
        response = requests.post(
            args.callback_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=args.timeout_ms / 1000,
        )
    except requests.Timeout:
        print(
            f"Request timed out after {args.timeout_ms}ms.",
            file=sys.stderr,
        )
        return 124
    except requests.RequestException as exc:
        print(f"Request failed: {exc}", file=sys.stderr)
        return 1

    print(f"HTTP {response.status_code}")
    try:
        print(json.dumps(response.json(), ensure_ascii=False, indent=2))
    except ValueError:
        print(response.text)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
