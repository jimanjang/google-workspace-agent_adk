from googleapiclient.errors import HttpError


# ----------------------------------------------------------------------
# Define retry conditions (retry only on 429 and 5xx errors)
# ----------------------------------------------------------------------
def is_retryable_http_error(exception):
    """Check if an HttpError contains a retryable status code (429 or 5xx)."""
    if isinstance(exception, HttpError):
        # Retry on 429 (Too Many Requests) and 5xx (Server Errors)
        return exception.resp.status in [429] or 500 <= exception.resp.status < 600
    return False
