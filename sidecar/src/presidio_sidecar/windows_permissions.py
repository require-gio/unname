"""Access rights of files and folders on Windows.

The vault sets them whenever it opens one of its files. ``whoami`` and ``icacls`` can do that
as well, but starting them took almost all of the time that an invented name needs. ``icacls``
also keeps rights that another user was given for this one file.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from functools import cache
from pathlib import Path
from typing import Final

_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
# Without these types, ctypes would cut off addresses after 32 bits.
_advapi32.GetTokenInformation.argtypes = (
    wintypes.HANDLE,
    ctypes.c_int,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
)
_advapi32.GetLengthSid.argtypes = (ctypes.c_void_p,)
_advapi32.InitializeAcl.argtypes = (ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD)
_advapi32.AddAccessAllowedAceEx.argtypes = (
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_void_p,
)
_advapi32.SetNamedSecurityInfoW.argtypes = (
    wintypes.LPCWSTR,
    ctypes.c_int,
    wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
)

#: Windows takes this number for the access token of the calling process.
_OWN_TOKEN: Final = wintypes.HANDLE(-4)
_TOKEN_USER: Final = 1
#: Size of ``TOKEN_USER`` and of the longest user ID that can follow it.
_TOKEN_USER_SIZE: Final = 16 + 68
_ACL_REVISION: Final = 2
#: Size of a list with one entry, without the user ID at its end.
_ACL_SIZE: Final = 8 + 8
_FILE_ALL_ACCESS: Final = 0x1F01FF
#: ``OBJECT_INHERIT_ACE`` and ``CONTAINER_INHERIT_ACE``
_FOR_CONTENTS_TOO: Final = 0x1 | 0x2
_SE_FILE_OBJECT: Final = 1
#: ``DACL_SECURITY_INFORMATION`` and ``PROTECTED_DACL_SECURITY_INFORMATION``. The second one
#: keeps the folder above from adding its own rights.
_REPLACE_RIGHTS: Final = 0x4 | 0x80000000


def allow_only_current_user(path: Path, *, directory: bool) -> None:
    """Take all rights away from everyone else, no matter where they come from.

    What is in a folder, or is created there later, gets the same rights.
    """

    error = _advapi32.SetNamedSecurityInfoW(
        str(path), _SE_FILE_OBJECT, _REPLACE_RIGHTS, None, None, _own_rights(directory), None
    )
    if error:
        raise ctypes.WinError(error)


@cache
def _own_rights(directory: bool) -> ctypes.Array[ctypes.c_char]:
    """An access control list whose only entry allows the current user everything."""

    user = ctypes.create_string_buffer(_TOKEN_USER_SIZE)
    size = wintypes.DWORD()
    _check(
        _advapi32.GetTokenInformation(_OWN_TOKEN, _TOKEN_USER, user, len(user), ctypes.byref(size))
    )
    # The answer begins with the address of the user ID.
    user_id = ctypes.c_void_p.from_buffer(user)
    rights = ctypes.create_string_buffer(_ACL_SIZE + _advapi32.GetLengthSid(user_id))
    _check(_advapi32.InitializeAcl(rights, len(rights), _ACL_REVISION))
    _check(
        _advapi32.AddAccessAllowedAceEx(
            rights,
            _ACL_REVISION,
            _FOR_CONTENTS_TOO if directory else 0,
            _FILE_ALL_ACCESS,
            user_id,
        )
    )
    return rights


def _check(succeeded: int) -> None:
    if not succeeded:
        raise ctypes.WinError(ctypes.get_last_error())
