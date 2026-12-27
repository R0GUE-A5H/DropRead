"""Run pytest without DNS or outgoing TCP connections in this interpreter."""

import sys


def deny_network(event, args):
    if event == "socket.connect" and args[1][0] in ("127.0.0.1", "::1"):
        return
    if event in {
        "socket.connect",
        "socket.getaddrinfo",
        "socket.gethostbyname",
        "socket.sendto",
    }:
        raise PermissionError("offline test network guard")


if __name__ == "__main__":
    sys.addaudithook(deny_network)
    import pytest

    raise SystemExit(pytest.main(["-p", "no:cacheprovider", "-q", *sys.argv[1:]]))
