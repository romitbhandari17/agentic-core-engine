# Errors the runtime maps to HTTP status codes.
class SecurityError(Exception):
    """A tenant-isolation or authorization rule would be violated."""


class ApprovalError(Exception):
    """The approval is unknown, expired or already decided."""
