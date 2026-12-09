"""Lazy OpenAI client: the backend starts without OPENAI_API_KEY.
Only the Kolesa analysis needs it; the Krisha flow does not call the LLM."""


class _LazyClient:
    _client = None

    def __getattr__(self, name):
        if _LazyClient._client is None:
            from openai import OpenAI
            _LazyClient._client = OpenAI()  # reads OPENAI_API_KEY from env
        return getattr(_LazyClient._client, name)


client = _LazyClient()
