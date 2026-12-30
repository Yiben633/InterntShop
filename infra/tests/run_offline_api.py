"""Run the demo API tests with all non-loopback network access blocked."""

from ipaddress import ip_address
from pathlib import Path
import socket
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "IntentShop-Gemini"


def is_loopback(host):
    if host is None or str(host).lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


_connect = socket.socket.connect
_connect_ex = socket.socket.connect_ex
_create_connection = socket.create_connection
_getaddrinfo = socket.getaddrinfo


def guarded_connect(self, address):
    if isinstance(address, tuple) and is_loopback(address[0]):
        return _connect(self, address)
    raise AssertionError("External socket connection blocked during offline API tests")


def guarded_connect_ex(self, address):
    if isinstance(address, tuple) and is_loopback(address[0]):
        return _connect_ex(self, address)
    raise AssertionError("External socket connection blocked during offline API tests")


def guarded_create_connection(address, *args, **kwargs):
    if isinstance(address, tuple) and is_loopback(address[0]):
        return _create_connection(address, *args, **kwargs)
    raise AssertionError("External socket connection blocked during offline API tests")


def guarded_getaddrinfo(host, *args, **kwargs):
    if is_loopback(host):
        return _getaddrinfo(host, *args, **kwargs)
    raise AssertionError("External DNS lookup blocked during offline API tests")


def main():
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
    socket.create_connection = guarded_create_connection
    socket.getaddrinfo = guarded_getaddrinfo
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
