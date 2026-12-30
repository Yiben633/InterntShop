"""Run test_api.py in a dedicated interpreter with external Python sockets blocked."""

import os
import socket
import sys
import unittest
from contextvars import ContextVar
from ipaddress import ip_address
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "IntentShop-Gemini"
_making_pair = ContextVar("making_pair", default=False)
_socketpair = socket.socketpair


def local_pair(*args, **kwargs):
    # asyncio on Windows needs a pair of connected TCP sockets to wake its loop.
    token = _making_pair.set(True)
    try:
        return _socketpair(*args, **kwargs)
    finally:
        _making_pair.reset(token)


def block_external(event, args):
    # CPython emits socket.connect for both connect and connect_ex.
    if event == "socket.__new__":
        # Block Internet sockets before any implicit name resolution or async I/O.
        if args[1] not in (socket.AF_INET, socket.AF_INET6) or _making_pair.get():
            return
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if isinstance(address, tuple):
            try:
                if ip_address(address[0]).is_loopback:
                    return
            except ValueError:
                pass
    elif event not in ("socket.getaddrinfo", "socket.gethostbyname",
                       "socket.gethostbyaddr", "socket.getnameinfo"):
        return
    raise AssertionError(f"Offline API tests blocked {event}")


def prepare_offline():
    # Set before importing provider, which normally reads the developer's .env.
    os.environ.update(PYTHON_DOTENV_DISABLED="1", INTENTSHOP_AI_MODE="local", GEMINI_API_KEY="")
    for name in ("GEMINI_INTENT_MODEL", "GEMINI_EMBEDDING_MODEL"):
        os.environ.pop(name, None)
    socket.socketpair = local_pair
    sys.addaudithook(block_external)


def main():
    prepare_offline()
    sys.path.insert(0, str(TESTS))
    suite = unittest.defaultTestLoader.discover(
        str(TESTS), pattern="test_api.py", top_level_dir=str(TESTS)
    )
    if suite.countTestCases() == 0:
        print("LỖI · Không tìm thấy test_api.py", file=sys.stderr)
        return 2
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
