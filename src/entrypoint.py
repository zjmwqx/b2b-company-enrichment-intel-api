"""Keep the cloud demo startup independent of the Apify SDK import time."""
import asyncio
import json
import os
from http.client import HTTPSConnection
from urllib.parse import quote

from .preview import preview
from .settings import parse


def cloud_demo(conn, store, key, token):
    prefix = "/v2/key-value-stores/" + quote(store, safe="") + "/records/"
    headers = {"Authorization": "Bearer " + token}
    conn.request("GET", prefix + quote(key, safe=""), headers=headers)
    response = conn.getresponse()
    body = response.read()
    if response.status not in (200, 404):
        raise RuntimeError(f"INPUT read returned HTTP {response.status}")
    value = json.loads(body) if response.status == 200 else None
    if not parse(value)[0]:
        return False
    output, report = preview()
    for name, data in (("SUMMARY", report), ("OUTPUT", output)):
        conn.request("PUT", prefix + name, body=json.dumps(data, allow_nan=False).encode(),
                     headers={**headers, "Content-Type": "application/json"})
        response = conn.getresponse()
        response.read()
        if not 200 <= response.status < 300:
            raise RuntimeError(f"{name} write returned HTTP {response.status}")
    return True


def main():
    if os.getenv("APIFY_IS_AT_HOME", "").lower() in ("true", "1"):
        conn = HTTPSConnection("api.apify.com", timeout=10)
        try:
            store = os.getenv("ACTOR_DEFAULT_KEY_VALUE_STORE_ID") or os.environ["APIFY_DEFAULT_KEY_VALUE_STORE_ID"]
            key = os.getenv("ACTOR_INPUT_KEY") or os.getenv("APIFY_INPUT_KEY", "INPUT")
            if cloud_demo(conn, store, key, os.environ["APIFY_TOKEN"]):
                return
        finally:
            conn.close()
    from .actor import run
    asyncio.run(run())


if __name__ == "__main__":
    main()
