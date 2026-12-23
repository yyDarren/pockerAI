"""Split the optional leading <think> block from a streamed model answer."""


class ThinkStream:
    OPEN = "<think>"
    CLOSE = "</think>"

    def __init__(self):
        self.thinking = False
        self._started = False
        self._buffer = ""

    def feed(self, text):
        """Return new thinking text and answer text, buffering split tags."""
        if self._started and not self.thinking:
            return "", text
        self._buffer += text
        if not self._started:
            prefix = self._buffer.lstrip()
            if len(prefix) < len(self.OPEN) and self.OPEN.startswith(prefix):
                return "", ""
            self._started = True
            if not prefix.startswith(self.OPEN):
                answer, self._buffer = self._buffer, ""
                return "", answer
            self.thinking = True
            self._buffer = prefix[len(self.OPEN):]

        thinking, closing, answer = self._buffer.partition(self.CLOSE)
        if closing:
            self.thinking = False
            self._buffer = ""
            return thinking, answer

        # Keep only a suffix that could become a closing tag in the next chunk.
        for length in range(min(len(thinking), len(self.CLOSE) - 1), 0, -1):
            if self.CLOSE.startswith(thinking[-length:]):
                self._buffer = thinking[-length:]
                return thinking[:-length], ""
        self._buffer = ""
        return thinking, ""

    def finish(self):
        remaining, self._buffer = self._buffer, ""
        if self.thinking:
            self.thinking = False
            return remaining, ""
        return "", remaining
