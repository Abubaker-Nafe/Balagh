class JobError(Exception):
    def __init__(
        self, reason: str, *, retryable: bool = True, retry_after: int = 0
    ) -> None:
        super().__init__(reason)
        self.retryable = retryable
        self.retry_after = retry_after
