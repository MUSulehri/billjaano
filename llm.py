"""The only module that talks to a model, so the provider is easy to swap."""
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import InferenceClient
from huggingface_hub.errors import HfHubHTTPError

ENV_FILE = Path(__file__).parent / ".env"
WAITS = (3, 6, 12)   # seconds between tries when the shared service is busy
BUSY = "The AI service is busy. Please try again in a minute."


def chat(messages, max_tokens=1200) -> str:
    load_dotenv(ENV_FILE)  # real environment variables take priority
    model = os.environ.get("HF_MODEL")
    token = os.environ.get("HF_TOKEN")
    if not model or not token:
        raise RuntimeError("Set HF_TOKEN and HF_MODEL first, in .env or in the host's secrets")
    # The same model reads bills differently at each provider, so use one. "auto" lets Hugging Face choose.
    provider = os.environ.get("HF_PROVIDER") or "parasail"
    client = InferenceClient(model=model, token=token, provider=provider, timeout=90)
    for wait in (*WAITS, None):
        try:
            response = client.chat_completion(messages=messages, max_tokens=max_tokens, temperature=0)
            return response.choices[0].message.content or ""
        except HfHubHTTPError as error:
            if getattr(error.response, "status_code", None) not in (429, 503):
                raise
            if wait is None:
                raise RuntimeError(BUSY) from error
            time.sleep(wait)
