"""Reads our messages aloud with a Murf Falcon voice. The server asks for the sound, so the key never reaches a customer."""
import os
import re

import httpx

from .replies import T
from .understand import find_lang

URL = "https://in.api.murf.ai/v1/speech/stream"  # Murf's servers in India
VOICE = "Samar"  # speaks all four languages. A man, like the "sakta hoon" in our Hindi and Hinglish
LOCALE = {"en": "en-IN", "hinglish": "hi-LATN", "hi": "hi-IN", "ta": "ta-IN"}


def _address(lang: str) -> re.Pattern:
    """Our "New address: ..." sentence, whatever address is in it."""
    return re.compile(re.sub(r"\\{(\w+)\\}", lambda m: r"\d{6}" if m[1] == "pincode" else ".+", re.escape(T["item_address"][lang])), re.S)


_ADDRESS = {lang: _address(lang) for lang in LOCALE}


def speakable(text: str) -> str:
    """The message without the customer's address. A lone pincode is read digit by digit."""
    for lang, sentence in _ADDRESS.items():
        text = sentence.sub(T["spoken_address"][lang], text)
    return re.sub(r"(?<!\d)\d{6}(?!\d)", lambda m: " ".join(m[0]), text)


def speech(text: str, lang: str) -> bytes:
    """The message as an MP3. Raises httpx.HTTPError if Murf does not help us."""
    r = httpx.post(URL, headers={"api-key": os.environ["MURF_API_KEY"].strip()}, timeout=20, json={
        "text": speakable(text), "voiceId": VOICE, "locale": LOCALE[find_lang(text) or lang], "model": "falcon-2.1", "format": "MP3"})
    r.raise_for_status()
    return r.content
