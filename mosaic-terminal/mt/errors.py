"""Errors shared by the local server and market data clients."""


class MTError(Exception):
    """User-facing error; cli prints message and exits 1. Network errors also carry host, HTTP status and a
    short reason (`rate limited`, `timeout`, `DNS failure` ...) plus a one-line hint, so feeds can show why they failed."""

    def __init__(self, msg="", host=None, status=None, reason=None, hint=None):
        super().__init__(msg)
        self.host, self.status, self.reason, self.hint = host, status, reason, hint
