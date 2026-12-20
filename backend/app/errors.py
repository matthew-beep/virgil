"""Errors whose message is meant for the person, or Claude, who made the request."""


class RequestError(Exception):
    """A request that can't be done as asked. The message says why."""


class NotFound(RequestError):
    """Missing, or another user's: never say which."""
