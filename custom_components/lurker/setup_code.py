"""The one thing the owner copies from here into Lurker."""

import base64
import json


def setup_code(url: str, webhook_id: str) -> str:
    """Pack the address and the secret webhook ID. The number is the protocol."""
    raw = json.dumps({"url": url, "id": webhook_id}, separators=(",", ":")).encode()
    return "lurker1_" + base64.urlsafe_b64encode(raw).decode().rstrip("=")
