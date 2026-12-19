"""Shared normalization for tags and keyword matching."""

import unicodedata


def words(text: str):
    # Retain combining marks in scripts such as Hindi and Arabic.
    word = []
    for char in unicodedata.normalize("NFC", text.casefold()):
        if char.isalnum() or (word and unicodedata.category(char).startswith("M")):
            word.append(char)
        elif word:
            yield "".join(word)
            word = []
    if word:
        yield "".join(word)
