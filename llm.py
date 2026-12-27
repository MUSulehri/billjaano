"""The only module that talks to a model, so the provider is easy to swap."""
import os
import time
from pathlib import Path

import httpx2
from dotenv import load_dotenv
from huggingface_hub import InferenceClient, get_session
from huggingface_hub.errors import HfHubHTTPError, InferenceTimeoutError
from huggingface_hub.utils import hf_raise_for_status

ENV_FILE = Path(__file__).parent / ".env"
WAITS = (3, 6, 12)   # seconds between tries when the shared service is busy
BUSY = "The AI service is busy. Please try again in a minute."
EMBEDDER = "BAAI/bge-m3"
RERANKER = "BAAI/bge-reranker-v2-m3"


def _patiently(call):
    """Try again when the shared service is busy, then give up with a plain message."""
    for wait in (*WAITS, None):
        try:
            return call()
        except InferenceTimeoutError as error:
            raise RuntimeError(BUSY) from error   # it has already waited long enough
        except HfHubHTTPError as error:
            if getattr(error.response, "status_code", None) not in (429, 503):
                raise
            if wait is None:
                raise RuntimeError(BUSY) from error
            time.sleep(wait)


def _token() -> str:
    load_dotenv(ENV_FILE)
    if not os.environ.get("HF_TOKEN"):
        raise RuntimeError("Set HF_TOKEN first, in .env or in the host's secrets")
    return os.environ["HF_TOKEN"]


def embed(texts: list[str]):
    """One vector per text. Similar meanings point the same way, also across languages."""
    client = InferenceClient(provider="hf-inference", token=_token(), timeout=30)
    return _patiently(lambda: client.feature_extraction(texts, model=EMBEDDER, normalize=True))


def rerank(question: str, texts: list[str]) -> list[float]:
    """Score how well each text answers the question. Higher is better."""
    # The library has no reranking call, so send question and text as pairs to the same service.
    token = _token()

    def call():
        response = get_session().post(
            f"https://router.huggingface.co/hf-inference/models/{RERANKER}", timeout=10,
            headers={"Authorization": f"Bearer {token}"},
            json={"inputs": [{"text": question, "text_pair": text} for text in texts]})
        hf_raise_for_status(response)
        return response.json()

    for last_try in (False, True):
        try:
            return [row[0]["score"] for row in _patiently(call)]
        except httpx2.TimeoutException as error:
            # It normally answers in a second or two but sometimes hangs, and then a second try usually works.
            if last_try:
                raise RuntimeError(BUSY) from error


def chat(messages, max_tokens=1200) -> str:
    load_dotenv(ENV_FILE)  # real environment variables take priority
    model = os.environ.get("HF_MODEL")
    token = os.environ.get("HF_TOKEN")
    if not model or not token:
        raise RuntimeError("Set HF_TOKEN and HF_MODEL first, in .env or in the host's secrets")
    # The same model reads bills differently at each provider, so use one. "auto" lets Hugging Face choose.
    provider = os.environ.get("HF_PROVIDER") or "parasail"
    client = InferenceClient(model=model, token=token, provider=provider, timeout=90)
    response = _patiently(lambda: client.chat_completion(messages=messages, max_tokens=max_tokens, temperature=0))
    return response.choices[0].message.content or ""
