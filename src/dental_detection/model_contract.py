"""Lightweight shared model identity constants and file hashing."""
import hashlib

CLASS_MAP = {"0": "Caries", "1": "Periapical_Lesion", "2": "Impacted"}


def file_sha256(path):
    checksum = hashlib.sha256()
    with open(path, "rb") as source:
        while chunk := source.read(1024 * 1024):
            checksum.update(chunk)
    return checksum.hexdigest()
