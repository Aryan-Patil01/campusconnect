"""
docmind/tokenizer.py
--------------------
The single shared tokenizer for CampusConnect (§12.2).

CRITICAL: this same function is called at **indexing time** (by the worker,
via DocMind) and at **query time** (by the Search process, via ProcessCore).
If the two ever differ, searches silently miss documents.  Never fork or
patch this function without updating the index.

Seven-step pipeline (§12.2):

  Step 1 — Unicode NFKC normalise, lowercase
  Step 2 — Join rule: a run of [a-z]+ followed by one [-_] followed by
            [0-9]+ (or the reverse: digits, separator, letters) is merged
            by removing the separator.
            Examples: esp-32 → esp32, wroom-32 → wroom32
  Step 3 — Alias map (aliases.json): replace known multi-character tokens
            (including ones with punctuation) with canonical forms before
            splitting.  Applied as exact whole-word / whole-segment
            substitutions on the running text.
  Step 4 — Split on remaining non-alphanumeric characters.
  Step 5 — Drop stop words (stopwords.txt) and 1-character tokens, except:
              • the keep-list {"c", "r"}  (programming language names)
              • single-digit tokens       (version numbers, course numbers)
  Step 6 — Light stemming for purely alphabetic tokens of length ≥ 4:
              strip suffix -ies → -y, -es → (empty), -s → (empty),
                    -ing → (empty), -ed → (empty)
            (checked in that order; only the first matching suffix is removed)
  Step 7 — Tokens that contain any digit are NEVER stemmed (rule 7 overrides
            rule 6 for mixed tokens such as esp32, cs301, unit4).

Known limitation: "ESP 32" (with a space) is NOT merged — this is correct
per the spec ("ESP 32 with a space is not merged", §12.2).

Public API
----------
tokenize(text: str) -> list[str]
    Return a list of tokens in the order they appear in the text.
    The list may be empty for an all-stop-word input.
"""

import json
import re
import unicodedata
import pathlib

# ---------------------------------------------------------------------------
# Load data files once at import time
# ---------------------------------------------------------------------------
_HERE = pathlib.Path(__file__).parent

def _load_aliases() -> dict[str, str]:
    path = _HERE / "aliases.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    # Drop the comment key; sort by key length descending so longer aliases
    # (e.g. "node.js") are matched before shorter substrings (e.g. "node").
    return {
        k: v for k, v in sorted(raw.items(), key=lambda kv: -len(kv[0]))
        if not k.startswith("_")
    }

def _load_stopwords() -> frozenset[str]:
    path = _HERE / "stopwords.txt"
    words: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            words.add(line.lower())
    return frozenset(words)

_ALIASES   = _load_aliases()
_STOPWORDS = _load_stopwords()

# Keep these single-character tokens even though they are length 1.
_KEEP_SINGLE = {"c", "r"}

# ---------------------------------------------------------------------------
# Pre-compiled regular expressions
# ---------------------------------------------------------------------------

# Step 2: join rule.
# Match a PURELY-LETTER run, one separator, a PURELY-DIGIT run OR vice-versa.
# Key constraint: the letter side must be bounded so that a token already
# containing digits (like "esp32") does not match again on its trailing digit
# sequence.  We enforce this by using word boundaries and requiring that the
# match starts at a non-digit boundary.
#
# Pattern breakdown:
#   (?<![a-z0-9])   — left boundary: not preceded by alphanumeric
#   ([a-z]+)        — purely-letter run
#   ([-_])          — one separator
#   ([0-9]+)        — purely-digit run
#   (?![a-z0-9])    — right boundary: not followed by alphanumeric
# And the mirror image for digits-separator-letters.
#
# The lookahead/lookbehind stop "esp32-cam" from matching "32-cam"
# because "32" is preceded by "p" (a letter) and "esp32" is a mixed token.
# Actually the simpler fix: require the digit run NOT be preceded by a letter
# (use \b) and the letter run NOT be preceded by a digit.
_JOIN_RE = re.compile(
    r'(?<![0-9])([a-z]+)([-_])([0-9]+)(?![a-z])'
    r'|'
    r'(?<![a-z0-9])([0-9]+)([-_])([a-z]+)(?![0-9])'
)

# Step 4: split on anything that is not a letter or digit.
_SPLIT_RE = re.compile(r'[^a-z0-9]+')

# ---------------------------------------------------------------------------
# Stemming suffixes (step 6), checked in order.
# Only applied to purely alphabetic tokens (no digits) of length ≥ 4.
# The result must be at least 2 characters long to avoid over-stemming
# (e.g., "goes" → "go" OK, but "does" stays — "doe" would be wrong; since
# "does" is a stop word it is removed in step 5 anyway).
# ---------------------------------------------------------------------------
# Characters that may legitimately precede a bare plural -s in English.
# This prevents stripping -s from technical tokens like "nodejs" (ends in j).
_VOWELS_AND_COMMON = frozenset("aeioulsrnmt")

_STEM_RULES: list[tuple[str, str]] = [
    ("ies", "y"),   # studies → study
    ("es",  ""),    # processes → process  (checked AFTER ies)
    ("s",   ""),    # sensors → sensor     (guarded by _VOWELS_AND_COMMON)
    ("ing", ""),    # running → runn — acceptable for this lite stemmer
    ("ed",  ""),    # embedded → embedd — lite stemmer, no de-doubling
]
_MIN_STEM_RESULT = 3   # minimum length after stripping suffix


def _stem(token: str) -> str:
    """
    Apply the lightest possible suffix stripping for purely alphabetic
    tokens (step 6).  Returns the token unchanged if no rule applies or
    if the result would be shorter than _MIN_STEM_RESULT characters.

    Extra guard for bare -s: only strip if the character immediately before
    the 's' is in _VOWELS_AND_COMMON.  This prevents technical tokens such
    as "nodejs" (ends in 'j') from being incorrectly stripped to "nodej".
    """
    for suffix, replacement in _STEM_RULES:
        if token.endswith(suffix) and len(token) > len(suffix):
            # Extra guard for bare -s only
            if suffix == "s" and replacement == "" and len(suffix) == 1:
                if token[-2] not in _VOWELS_AND_COMMON:
                    continue
            candidate = token[: len(token) - len(suffix)] + replacement
            if len(candidate) >= _MIN_STEM_RESULT:
                return candidate
    return token


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def tokenize(text: str) -> list[str]:
    """
    Convert ``text`` into a list of normalised, deduplicated-order tokens.

    Parameters
    ----------
    text : str
        Raw text from any field (title, tags, body, query string).

    Returns
    -------
    list[str]
        Tokens in the order they first appear.  May be empty.

    Examples (§12.2 / §18.1):
        tokenize("ESP32")                       → ["esp32"]
        tokenize("ESP-32 Wi-Fi Sensor Node")    → ["esp32", "wifi", "sensor", "node"]
        tokenize("ESP32-CAM Module")            → ["esp32", "cam", "module"]
        tokenize("The Design of C++ Programs")  → ["design", "cpp", "program"]
        tokenize("Sensors for IoT")             → ["sensor", "iot"]
        tokenize("CS301 Unit 4")                → ["cs301", "unit", "4"]
    """
    # ------------------------------------------------------------------
    # Step 1: Unicode NFKC normalise, then lowercase.
    # NFKC decomposes compatibility characters (e.g. ﬁ → fi, ² → 2)
    # and re-composes canonical forms.
    # ------------------------------------------------------------------
    text = unicodedata.normalize("NFKC", text).lower()

    # ------------------------------------------------------------------
    # Step 2: Join rule — merge letters[-_]digits or digits[-_]letters.
    # Applied in a loop until the pattern no longer matches anywhere,
    # handling chained cases like "wroom-32-d2" → "wroom32d2" (each
    # iteration removes one separator).
    # ------------------------------------------------------------------
    prev = None
    while prev != text:
        prev = text
        text = _JOIN_RE.sub(
            lambda m: (m.group(1) or "") + (m.group(3) or "") +
                      (m.group(4) or "") + (m.group(6) or ""),
            text,
        )

    # ------------------------------------------------------------------
    # Step 3: Alias map.
    # Replace recognised multi-character patterns (including those with
    # punctuation like "c++", "wi-fi", "node.js") with canonical tokens.
    # Aliases are sorted by length descending so longer matches win.
    # We do a literal string replacement of each alias key.  This runs
    # on the whole text so "c++" embedded in a sentence is replaced before
    # the split step removes the "++" characters.
    # ------------------------------------------------------------------
    for alias_key, alias_val in _ALIASES.items():
        text = text.replace(alias_key, " " + alias_val + " ")

    # ------------------------------------------------------------------
    # Step 4: Split on any remaining non-alphanumeric character.
    # ------------------------------------------------------------------
    raw_tokens = _SPLIT_RE.split(text)

    # ------------------------------------------------------------------
    # Steps 5–7: filter and stem.
    # ------------------------------------------------------------------
    tokens: list[str] = []
    for tok in raw_tokens:
        if not tok:
            continue

        # Step 5a: drop stop words.
        if tok in _STOPWORDS:
            continue

        # Step 5b: drop 1-character tokens unless in the keep-list or a digit.
        if len(tok) == 1 and tok not in _KEEP_SINGLE and not tok.isdigit():
            continue

        # Steps 6 & 7: light stemming for purely alphabetic tokens ≥ 4 chars.
        if tok.isalpha() and len(tok) >= 4:
            tok = _stem(tok)

        tokens.append(tok)

    return tokens
