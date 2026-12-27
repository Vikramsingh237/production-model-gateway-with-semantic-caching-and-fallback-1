import re
import unicodedata
from collections import Counter


_WORD_RE = re.compile(r"[a-z']+")
_LATIN_MARKERS = {
    "en": {"the", "is", "are", "what", "how", "with", "and", "please", "for"},
    "es": {"el", "la", "los", "las", "que", "como", "estas", "con", "por", "para", "una"},
    "fr": {"le", "la", "les", "des", "que", "est", "avec", "pour", "une", "dans"},
    "de": {"der", "die", "das", "und", "ist", "mit", "für", "ein", "eine", "wie"},
    "it": {"il", "lo", "gli", "che", "con", "per", "una", "come", "sono", "della"},
    "pt": {"o", "os", "as", "que", "com", "para", "uma", "como", "não", "por"},
}


def detect_language(text: str) -> str:
    """Detect common languages from script and frequent words; return 'und' if uncertain."""
    if not text.strip():
        return "und"

    scripts = Counter(
        unicodedata.name(char, "").split(" ", 1)[0]
        for char in text
        if char.isalpha()
    )
    letters = sum(scripts.values())
    if not letters:
        return "und"

    for script, language in (
        ("HIRAGANA", "ja"),
        ("KATAKANA", "ja"),
        ("HANGUL", "ko"),
        ("ARABIC", "ar"),
        ("HEBREW", "he"),
        ("DEVANAGARI", "hi"),
        ("CYRILLIC", "ru"),
    ):
        if scripts[script] / letters >= 0.2:
            return language
    if scripts["CJK"] / letters >= 0.5:
        return "zh"

    normalized = "".join(
        char
        for char in unicodedata.normalize("NFKD", text.lower())
        if not unicodedata.combining(char)
    )
    words = _WORD_RE.findall(normalized)
    scores = {
        language: sum(word in markers for word in words)
        for language, markers in _LATIN_MARKERS.items()
    }
    best_language, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score and list(scores.values()).count(best_score) == 1:
        return best_language
    return "und"
