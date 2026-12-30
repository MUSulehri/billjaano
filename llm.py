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
EMBEDDER, RERANKER = "BAAI/bge-m3", "BAAI/bge-reranker-v2-m3"    # used only to search the background rules
WAITS = (3, 6, 12)   # seconds between tries when the shared service is busy


class ModelError(RuntimeError):
    """A model problem, with a message that can be shown to staff."""


def chat(messages: list[dict], max_tokens: int = 1200) -> str:
    load_dotenv(ENV_FILE)   # real environment variables take priority
    model, token = os.environ.get("HF_MODEL"), os.environ.get("HF_TOKEN")
    if not model or not token:
        raise ModelError("The API key or model name is missing. Set HF_TOKEN and HF_MODEL in the .env file.")
    # The same model reads bills differently at each provider, so one is fixed.
    client = InferenceClient(model=model, token=token, provider=os.environ.get("HF_PROVIDER") or "parasail",
                             timeout=180)
    for wait in (*WAITS, None):
        try:
            response = client.chat_completion(messages=messages, max_tokens=max_tokens, temperature=0)
            return response.choices[0].message.content or ""
        except InferenceTimeoutError as error:
            raise ModelError("The AI service took too long to answer. Please try again.") from error
        except HfHubHTTPError as error:
            status = getattr(error.response, "status_code", None)
            if status in (401, 403):
                raise ModelError("The AI service rejected the API key. Check HF_TOKEN.") from error
            if status not in (429, 500, 502, 503, 504) or wait is None:
                raise ModelError(f"The AI service returned an error (status {status}). Please try again.") from error
            time.sleep(wait)
    raise ModelError("The AI service did not answer.")


def _search_service(call):
    """The rule search has simpler fallbacks, so it does not wait long for a busy service."""
    for last_try in (False, True):
        try:
            return call()
        except (HfHubHTTPError, InferenceTimeoutError, httpx2.HTTPError) as error:
            if last_try:
                raise ModelError("The rule search service is not available.") from error
            time.sleep(1)


def _token() -> str:
    load_dotenv(ENV_FILE)
    if not os.environ.get("HF_TOKEN"):
        raise ModelError("The API key is missing. Set HF_TOKEN in the .env file.")
    return os.environ["HF_TOKEN"]


def embed(text: str) -> list[float]:
    """A vector for the text. Similar meanings point the same way, also across languages."""
    client = InferenceClient(provider="hf-inference", token=_token(), timeout=15)
    return _search_service(lambda: client.feature_extraction([text], model=EMBEDDER, normalize=True))[0]


def rerank(question: str, texts: list[str]) -> list[float]:
    """How well each text answers the question. Higher is better."""
    headers = {"Authorization": f"Bearer {_token()}"}

    def call():
        # The library has no reranking call, so the pairs are sent to the same service directly.
        response = get_session().post(f"https://router.huggingface.co/hf-inference/models/{RERANKER}", timeout=10,
                                      headers=headers,
                                      json={"inputs": [{"text": question, "text_pair": text} for text in texts]})
        hf_raise_for_status(response)
        return [row[0]["score"] for row in response.json()]

    return _search_service(call)
