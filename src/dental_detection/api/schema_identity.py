"""Canonical LF bytes shared by the runtime handshake and exported contract."""
import json


def schema_bytes(schema):
    return (json.dumps(schema, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
