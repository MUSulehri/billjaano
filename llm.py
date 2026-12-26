"""The only module that talks to a model, so the provider is easy to swap."""
import os
from pathlib import Path

from dotenv import load_dotenv
from huggingface_hub import InferenceClient

ENV_FILE = Path(__file__).parent / ".env"


def chat(messages, max_tokens=1200) -> str:
    load_dotenv(ENV_FILE)  # real environment variables take priority
    model = os.environ.get("HF_MODEL")
    token = os.environ.get("HF_TOKEN")
    if not model or not token:
        raise RuntimeError("Set HF_TOKEN and HF_MODEL in the .env file first")
    # The same model reads bills differently at each provider, so use one. "auto" lets Hugging Face choose.
    provider = os.environ.get("HF_PROVIDER") or "parasail"
    client = InferenceClient(model=model, token=token, provider=provider, timeout=90)
    response = client.chat_completion(messages=messages, max_tokens=max_tokens, temperature=0)
    return response.choices[0].message.content or ""
