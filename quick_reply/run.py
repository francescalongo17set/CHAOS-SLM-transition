"""QuickReply: fixed Italian templates chosen by keyword rules. No model call, no sources."""
import re
import unicodedata

from contracts.common import Answer
from contracts.quick_reply import QuickReplyIn, QuickReplyOut
from quick_reply import templates as t

RULES = [  # first match wins; phrases are matched on whole words
    ("capabilities", ("cosa puoi fare", "cosa sai fare", "come funzioni", "chi sei", "aiuto", "help")),
    ("thanks", ("grazie", "ti ringrazio", "ringrazio")),
    ("goodbye", ("arrivederci", "addio", "ciao ciao", "a presto", "buona giornata", "alla prossima")),
    ("greeting", ("ciao", "salve", "buongiorno", "buonasera", "buon pomeriggio", "hey", "ehi", "hello")),
]
TEXTS = {"greeting": t.GREETING, "capabilities": t.CAPABILITIES, "thanks": t.THANKS, "goodbye": t.GOODBYE}


def normalise(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def classify(question: str) -> str:
    q = f" {normalise(question)} "
    for name, phrases in RULES:
        if any(f" {p} " in q for p in phrases):
            return name
    return "fallback"


def run(x: QuickReplyIn) -> QuickReplyOut:
    return QuickReplyOut(Answer(TEXTS.get(classify(x.question), t.FALLBACK)))
