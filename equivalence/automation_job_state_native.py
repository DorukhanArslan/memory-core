from __future__ import annotations


import hashlib


def _digest(data):
    return hashlib.sha256(data).hexdigest()
