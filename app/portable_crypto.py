"""AES-256-GCM through Windows CNG for portable private records."""

import ctypes as ct
from ctypes import wintypes as wt
import os


class AuthInfo(ct.Structure):
    _fields_ = [
        ("size", wt.ULONG), ("version", wt.ULONG), ("nonce", ct.c_void_p),
        ("nonce_size", wt.ULONG), ("aad", ct.c_void_p), ("aad_size", wt.ULONG),
        ("tag", ct.c_void_p), ("tag_size", wt.ULONG), ("mac", ct.c_void_p),
        ("mac_size", wt.ULONG), ("processed_aad", wt.ULONG),
        ("processed_data", ct.c_ulonglong), ("flags", wt.ULONG),
    ]


def aes_gcm(key, nonce, data, aad, tag=None):
    """Authenticate the header before exposing any decrypted bytes."""
    if len(key) != 32 or len(nonce) != 12 or (tag is not None and len(tag) != 16):
        raise ValueError("암호화 데이터 형식이 올바르지 않습니다.")
    dll = ct.WinDLL("bcrypt")
    ptr, ulong = ct.c_void_p, wt.ULONG
    signatures = {
        "BCryptOpenAlgorithmProvider": [ct.POINTER(ptr), wt.LPCWSTR, wt.LPCWSTR, ulong],
        "BCryptSetProperty": [ptr, wt.LPCWSTR, ptr, ulong, ulong],
        "BCryptGenerateSymmetricKey": [ptr, ct.POINTER(ptr), ptr, ulong, ptr, ulong, ulong],
        "BCryptEncrypt": [ptr, ptr, ulong, ct.POINTER(AuthInfo), ptr, ulong, ptr, ulong, ct.POINTER(ulong), ulong],
        "BCryptDecrypt": [ptr, ptr, ulong, ct.POINTER(AuthInfo), ptr, ulong, ptr, ulong, ct.POINTER(ulong), ulong],
        "BCryptDestroyKey": [ptr],
        "BCryptCloseAlgorithmProvider": [ptr, ulong],
    }
    for name, types in signatures.items():
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = types, wt.LONG

    def checked(status):
        if status:
            raise ValueError("암호화 데이터를 열 수 없습니다. 복구 키와 파일을 확인해 주세요.")

    provider, handle = ptr(), ptr()
    checked(dll.BCryptOpenAlgorithmProvider(ct.byref(provider), "AES", None, 0))
    try:
        mode = ct.create_unicode_buffer("ChainingModeGCM")
        checked(dll.BCryptSetProperty(provider, "ChainingMode", mode, ct.sizeof(mode), 0))
        raw_key = ct.create_string_buffer(key)
        checked(dll.BCryptGenerateSymmetricKey(provider, ct.byref(handle), None, 0, raw_key, len(key), 0))
        try:
            nonce_buf, aad_buf, src = map(ct.create_string_buffer, (nonce, aad, data))
            tag_buf = ct.create_string_buffer(tag or bytes(16))
            output = ct.create_string_buffer(max(len(data), 1))
            info = AuthInfo(ct.sizeof(AuthInfo), 1, ct.addressof(nonce_buf), len(nonce),
                            ct.addressof(aad_buf), len(aad), ct.addressof(tag_buf), 16)
            result = ulong()
            transform = dll.BCryptDecrypt if tag is not None else dll.BCryptEncrypt
            checked(transform(handle, src, len(data), ct.byref(info), None, 0, output,
                              len(output), ct.byref(result), 0))
            return output.raw[:result.value] + (tag_buf.raw[:16] if tag is None else b"")
        finally:
            dll.BCryptDestroyKey(handle)
            ct.memset(raw_key, 0, ct.sizeof(raw_key))
    finally:
        dll.BCryptCloseAlgorithmProvider(provider, 0)


def seal(key, data, aad):
    nonce = os.urandom(12)
    return nonce + aes_gcm(key, nonce, data, aad)


def unseal(key, data, aad):
    if len(data) < 28:
        raise ValueError("암호화 데이터 형식이 올바르지 않습니다.")
    return aes_gcm(key, data[:12], data[12:-16], aad, data[-16:])
