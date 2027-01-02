"""Windows DPAPI current-user protection for Agent device material."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from typing import Protocol


class DataProtectionError(RuntimeError):
    pass


class DataProtector(Protocol):
    def protect(self, plaintext: bytes) -> bytes: ...
    def unprotect(self, ciphertext: bytes) -> bytes: ...


class WindowsDPAPIProtector:
    """Protect bytes for the current Windows user (not the whole machine)."""

    _ENTROPY = b"TradingTruthLayer.WindowsAgent.DeviceIdentity.v1"
    _CRYPTPROTECT_UI_FORBIDDEN = 0x01

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    def __init__(self, *, entropy: bytes | None = None) -> None:
        if os.name != "nt":
            raise DataProtectionError("Windows DPAPI is available only on Windows.")
        if entropy is not None and (not isinstance(entropy, bytes) or not entropy or len(entropy) > 256):
            raise DataProtectionError("Windows DPAPI optional entropy is invalid.")
        self._entropy = self._ENTROPY if entropy is None else entropy
        self._crypt32 = ctypes.WinDLL("Crypt32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("Kernel32", use_last_error=True)
        self._crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(self._DataBlob), wintypes.LPCWSTR,
            ctypes.POINTER(self._DataBlob), ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, ctypes.POINTER(self._DataBlob),
        ]
        self._crypt32.CryptProtectData.restype = wintypes.BOOL
        self._crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(self._DataBlob), ctypes.POINTER(wintypes.LPWSTR),
            ctypes.POINTER(self._DataBlob), ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, ctypes.POINTER(self._DataBlob),
        ]
        self._crypt32.CryptUnprotectData.restype = wintypes.BOOL
        self._kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        self._kernel32.LocalFree.restype = ctypes.c_void_p

    @classmethod
    def _blob(cls, value: bytes):
        buffer = ctypes.create_string_buffer(value)
        blob = cls._DataBlob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
        return buffer, blob

    def _run(self, value: bytes, *, decrypt: bool) -> bytes:
        if not isinstance(value, bytes) or not value:
            raise DataProtectionError("DPAPI input must be a non-empty byte string.")
        _source_buffer, source = self._blob(value)
        _entropy_buffer, entropy = self._blob(self._entropy)
        output = self._DataBlob()
        description = wintypes.LPWSTR()
        flags = self._CRYPTPROTECT_UI_FORBIDDEN

        if decrypt:
            success = self._crypt32.CryptUnprotectData(
                ctypes.byref(source), ctypes.byref(description),
                ctypes.byref(entropy), None, None, flags, ctypes.byref(output),
            )
        else:
            success = self._crypt32.CryptProtectData(
                ctypes.byref(source), "Trading Truth Layer Windows Agent",
                ctypes.byref(entropy), None, None, flags, ctypes.byref(output),
            )

        if not success:
            error_code = ctypes.get_last_error()
            raise DataProtectionError(f"DPAPI operation failed (winerror={error_code}).")
        try:
            return ctypes.string_at(output.pbData, output.cbData)
        finally:
            if output.pbData:
                self._kernel32.LocalFree(ctypes.cast(output.pbData, ctypes.c_void_p))
            if description:
                self._kernel32.LocalFree(ctypes.cast(description, ctypes.c_void_p))

    def protect(self, plaintext: bytes) -> bytes:
        return self._run(plaintext, decrypt=False)

    def unprotect(self, ciphertext: bytes) -> bytes:
        return self._run(ciphertext, decrypt=True)
