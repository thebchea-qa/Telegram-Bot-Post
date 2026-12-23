"""Protect bot tokens using the current Windows account's DPAPI keys."""

import ctypes as ct


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def protect(data: bytes, *, decrypt: bool = False) -> bytes:
    buf = ct.create_string_buffer(data)
    source = Blob(len(data), ct.addressof(buf))
    target = Blob()
    api = ct.WinDLL("crypt32", use_last_error=True)
    operation = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not operation(ct.byref(source), None, None, None, None, 1, ct.byref(target)):
        raise ct.WinError(ct.get_last_error())
    try:
        return ct.string_at(target.data, target.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(target.data))
