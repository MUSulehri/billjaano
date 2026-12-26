"""The only module that talks to a model, so the provider is easy to swap."""
import os

from huggingface_hub import InferenceClient


def chat(messages, max_tokens=1200) -> str:
    model = os.environ.get("HF_MODEL")
    token = os.environ.get("HF_TOKEN")
    if not model or not token:
        raise RuntimeError("Set the HF_TOKEN and HF_MODEL environment variables first")
    client = InferenceClient(model=model, token=token, timeout=90)
    response = client.chat_completion(messages=messages, max_tokens=max_tokens, temperature=0)
    return response.choices[0].message.content or ""
