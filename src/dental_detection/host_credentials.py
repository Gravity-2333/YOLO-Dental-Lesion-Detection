"""Windows current-user DPAPI and hidden input; never accepts keys in argv."""
import base64
import ctypes
from ctypes import wintypes
import getpass
import os
import sys
import warnings

from .host_control_files import HostControlError

MAX_KEY_BYTES = 8192


def validate_key(value):
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value.encode("utf-8")) > MAX_KEY_BYTES or any(ord(char) < 32 for char in value)):
        raise HostControlError("Invalid AI credential")
    return value


def prompt_key():
    if not sys.stdin.isatty():
        raise HostControlError("AI credential requires an interactive terminal; use an environment reference for unattended startup")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return validate_key(getpass.getpass("AI Key（隐藏输入，不回显）: "))
    except (getpass.GetPassWarning, EOFError) as exc:
        raise HostControlError("Hidden AI credential input unavailable") from exc


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _crypt(data, *, protect, purpose=b"dental-host-ai-credential-v1"):
    if os.name != "nt":
        raise HostControlError("Saved AI credentials require Windows DPAPI")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    blob_pointer = ctypes.POINTER(Blob)
    # Description/prompt/reserved are NULL; UI is forbidden. Do not enable the
    # LOCAL_MACHINE flag, which would grant other Windows users decryption.
    function = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    function.argtypes = [blob_pointer, ctypes.c_void_p, blob_pointer, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, blob_pointer]
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    source_buffer = ctypes.create_string_buffer(data)
    entropy_buffer = ctypes.create_string_buffer(purpose)
    source = Blob(len(data), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    entropy = Blob(len(entropy_buffer) - 1, ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = Blob()
    try:
        if not function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(output)):
            raise HostControlError("AI credential protection unavailable")
        if output.size > 32768:
            raise HostControlError("Invalid protected AI credential size")
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(source_buffer, 0, len(source_buffer))
        if output.data:
            ctypes.memset(output.data, 0, output.size)
            kernel.LocalFree(output.data)


def protect_key(value):
    return base64.b64encode(_crypt(validate_key(value).encode("utf-8"), protect=True)).decode("ascii")


def unprotect_key(value):
    try:
        if not isinstance(value, str) or not 1 <= len(value) <= 44000:
            raise ValueError()
        encrypted = base64.b64decode(value, validate=True)
        return validate_key(_crypt(encrypted, protect=False).decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise HostControlError("Saved AI credential unavailable") from exc
