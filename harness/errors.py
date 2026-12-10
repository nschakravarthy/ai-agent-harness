# src/harness/errors.py
"""What went wrong, in terms the caller can act on.

The point of a taxonomy is not tidier names. It is that three different
callers need three different decisions out of the same failure:

    the retry wrapper   is it worth trying again?
    the HTTP layer      what does the user see?
    the operator        is this my fault, theirs, or the model's?

`except Exception` answers none of those, which is why the route I wrote in
step 10c turned a 529 overload and a context-length rejection into the same
502. One of those should have been retried silently; the other will fail
identically forever.

No provider knowledge lives here. Translating an SDK exception into one of
these is the adapter's job — see anthropic.classify.
"""
from __future__ import annotations


class HarnessError(Exception):
    """Base for everything this harness raises deliberately.

    `retryable` is a property of the *kind* of failure, not of a policy.
    Whether to actually retry, how often and how long to wait is the
    policy's decision; this only says whether trying again could possibly
    help.
    """

    retryable: bool = False


# ── worth trying again ───────────────────────────────────────────────────

class ProviderOverloaded(HarnessError):
    """The provider is busy. 429 or 529. The canonical retry case."""

    retryable = True


class ProviderUnavailable(HarnessError):
    """A 5xx, a dropped connection, a DNS failure. Transient by nature."""

    retryable = True


class ProviderTimeout(HarnessError):
    """No response in time. Retryable, but watch the total budget."""

    retryable = True


# ── not worth trying again ───────────────────────────────────────────────

class ProviderAuthFailed(HarnessError):
    """401 or 403. A missing or wrong key fails the same way forever."""


class ContextTooLong(HarnessError):
    """The request exceeded the model's window.

    Retrying sends the identical oversized request and fails identically.
    The fix is compaction, which is why this is the error that makes
    Chapter 8 non-optional rather than an optimisation.
    """


class ProviderRefused(HarnessError):
    """A 400 that is not about length: a malformed request, a bad tool
    schema, an unmatched tool_use id. A bug in our translation, usually."""


class StreamTruncated(HarnessError):
    """The stream ended mid-tool-call, so the arguments will not parse.

    Not retryable at the stream level because text may already have
    reached the user. The caller decides whether to start the turn again.
    """


class ToolArgumentsInvalid(HarnessError):
    """The model produced arguments that are not a JSON object."""


class IterationCapReached(HarnessError):
    """MAX_ITERATIONS turns and still no final answer.

    Not retryable: the same conversation will loop the same way. A real
    cost budget replaces this, and then the error carries what was spent.
    """