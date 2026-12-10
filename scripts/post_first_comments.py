"""Post scheduled first comments on Facebook Reels once their publish time passes."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MANIFEST_PATH = Path(__file__).resolve().parent.parent / "scheduled_comments.json"


def parse_utc(iso_str: str) -> datetime:
    return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).astimezone(timezone.utc)


def post_via_meta_token(fb_video_id: str, message: str, token: str) -> str:
    url = f"https://graph.facebook.com/v21.0/{fb_video_id}/comments"
    payload = urllib.parse.urlencode({"message": message, "access_token": token}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data.get("id", "ok"))


def post_via_composio(fb_video_id: str, page_id: str, account_id: str, message: str, api_key: str) -> str:
    url = "https://backend.composio.dev/api/v3/tools/execute/FACEBOOK_CREATE_COMMENT"
    body = json.dumps(
        {
            "connected_account_id": account_id,
            "arguments": {
                "object_id": fb_video_id,
                "page_id": page_id,
                "message": message,
            },
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("successful", True) and data.get("error"):
        raise RuntimeError(f"Composio error: {data}")
    return str(
        data.get("data", {}).get("id")
        or data.get("data", {}).get("response_data", {}).get("id")
        or "ok"
    )


def main() -> int:
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    page_id = data["page_id"]
    account_id = data.get("composio_account_id", "facebook_behind-ady")
    meta_token = os.environ.get("META_PAGE_ACCESS_TOKEN", "").strip()
    composio_key = os.environ.get("COMPOSIO_API_KEY", "").strip()

    due = [
        item
        for item in data.get("items", [])
        if not item.get("commented") and now >= parse_utc(item["comment_after_utc"])
    ]
    if not due:
        print(f"No comments due at {now.isoformat()}.")
        return 0

    if not meta_token and not composio_key:
        print(
            "ERROR: Neither META_PAGE_ACCESS_TOKEN nor COMPOSIO_API_KEY secret is set.",
            file=sys.stderr,
        )
        return 1

    changed = False
    for item in due:
        rid = item["reel_id"]
        vid = item["fb_video_id"]
        msg = item.get("message") or data["default_message"]
        try:
            if meta_token:
                cid = post_via_meta_token(vid, msg, meta_token)
            else:
                cid = post_via_composio(vid, page_id, account_id, msg, composio_key)
            item["commented"] = True
            item["comment_id"] = cid
            item["commented_at_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
            changed = True
            print(f"[OK] {rid} ({vid}) -> comment {cid}")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            print(f"[ERR] {rid} ({vid}) HTTP {exc.code}: {err_body}", file=sys.stderr)
        except Exception as exc:
            print(f"[ERR] {rid} ({vid}): {exc}", file=sys.stderr)

    if changed:
        MANIFEST_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
