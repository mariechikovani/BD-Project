"""Text cleaning that never touches the original text.

`clean_text` returns a separate cleaned string plus a log of each transformation
so readers can see exactly what changed. Repairs are conservative: a byte
sequence is only repaired when it decodes as valid UTF-8, and anything left
suspicious is flagged rather than guessed.
"""
import html
import re

# UTF-8 lead byte followed by continuation bytes, as they appear after the bytes
# were wrongly decoded as Latin-1 (e.g. 'â\x80\x99' for a right quote).
MOJIBAKE_SEQ = re.compile(r"[\xc2-\xf4][\x80-\xbf]{1,3}")
C1_CONTROLS = re.compile(r"[\x80-\x9f]")
SUSPICIOUS = re.compile(r"[\x80-\x9f]|�|Ã[\x80-\xbf]|â[\x80-\x9f]")
HTML_TAG = re.compile(r"<[a-zA-Z/][^>]*>")
HTML_ENTITY = re.compile(r"&(?:[a-zA-Z]+|#\d+|#x[0-9a-fA-F]+);")
URL = re.compile(r"https?://\S+")
HANDLE = re.compile(r"(?<!\w)@\w+")


def _repair_mojibake(text: str) -> tuple[str, int, int]:
    """Repair Latin-1-misread UTF-8 sequences. Returns (text, repaired, failed)."""
    repaired = failed = 0

    def fix(match):
        nonlocal repaired, failed
        chunk = match.group(0)
        try:
            out = chunk.encode("latin-1").decode("utf-8")
        except UnicodeError:
            failed += 1
            return chunk
        repaired += 1
        return out

    return MOJIBAKE_SEQ.sub(fix, text), repaired, failed


def clean_text(original: str | None) -> dict:
    """Return cleaned text, applied steps and quality flags."""
    steps, flags = [], {}
    if original is None:
        return dict(text_clean=None, steps=["source_text_missing"],
                    flags=dict(text_missing=True, blank_text=True))
    text = original
    flags["possible_encoding_issue"] = bool(SUSPICIOUS.search(text))

    if MOJIBAKE_SEQ.search(text) and (C1_CONTROLS.search(text) or "Â" in text or "Ã" in text):
        text, n_ok, n_fail = _repair_mojibake(text)
        if n_ok:
            steps.append(f"utf8_latin1_mojibake_repaired:{n_ok}")
        if n_fail:
            steps.append(f"utf8_latin1_mojibake_unrepaired:{n_fail}")
    remaining = bool(SUSPICIOUS.search(text))
    flags["encoding_repair_applied"] = any(s.startswith("utf8_latin1_mojibake_repaired") for s in steps)
    flags["encoding_issue_remaining"] = remaining

    if HTML_TAG.search(text):
        text = re.sub(r"<br\s*/?>|</p>\s*<p[^>]*>", "\n", text, flags=re.I)
        text = HTML_TAG.sub(" ", text)
        steps.append("html_tags_removed")
    if HTML_ENTITY.search(text):
        text = html.unescape(text)
        steps.append("html_entities_decoded")
        if HTML_ENTITY.search(text):
            flags["html_entity_after_decoding"] = True  # e.g. double-escaped source

    if "\xa0" in text:
        text = text.replace("\xa0", " ")
        steps.append("nbsp_to_space")
    stripped = text.strip()
    if stripped != text:
        steps.append("outer_whitespace_trimmed")
    text = stripped

    body = HANDLE.sub(" ", URL.sub(" ", text)).strip()
    flags.update(
        blank_text=text == "",
        url_only=bool(text) and URL.search(text) is not None and body == "",
        handles_or_urls_only=bool(text) and body == "",
    )
    return dict(text_clean=text, steps=steps, flags=flags)


def keyword_surface(text_original: str) -> str:
    """Screening v1's searchable form: tags removed, entities decoded."""
    return html.unescape(re.sub(r"<[^>]*>", " ", text_original))
