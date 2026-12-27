"""Full-turn JARVIS grammar. Never add history or inferred terms to a search."""
import re
from dataclasses import dataclass

SITES = {"youtube": "YouTube", "brave": "Brave Search", "google": "Google",
         "github": "GitHub", "chatgpt": "ChatGPT", "gpt": "ChatGPT",
         "whatsapp": "WhatsApp Web", "wikipedia": "Wikipedia"}
APPS = {"calculator": "Calculator", "files": "File Manager"}
_TARGETS = {**{key: key for key in SITES}, "brave search": "brave",
            "whatsapp web": "whatsapp", "chat gpt": "chatgpt"}
_PREFIX = re.compile(r"^(?:hey\s+omega[,!]?\s+)?(?:please\s+)?"
                     r"(?:(?:can|could|would) you (?:please )?)?", re.I)
_SEARCH = re.compile(r"(?:open (youtube|brave(?: search)?) and search for (.+)|"
                     r"search (youtube|brave(?: search)?) for (.+)|"
                     r"search for (.+) on (youtube|brave(?: search)?)[.!?]?)", re.I)


@dataclass(frozen=True)
class Command:
    name: str
    args: dict


def match_command(task: str) -> Command | None:
    text = _PREFIX.sub("", task.strip())
    if not task.strip().isprintable():
        return None
    search = _SEARCH.fullmatch(text)
    if search:
        a, b, c, d, e, f = search.groups()
        query = (b or d or e).strip()
        if not query or len(query) > 500 or re.search(
            r"[;]|\b(?:then|(?:and|or) (?:open|launch|search|run|send|delete|play|download)|"
            r"my (?:notes|history|password|files|messages)|previous (?:message|conversation))\b",
            query, re.I
        ):
            return None
        return Command("open_url", {"target": _TARGETS[(a or c or f).lower()], "query": query})
    text = re.sub(r"[?.!]$", "", text.lower())
    if text in {"tell me a joke", "tell a joke"}:
        return Command("tell_joke", {})
    opening = re.fullmatch(r"(?:open|launch) (?:the )?(.+)", text)
    if opening:
        target = opening[1]
        if target in _TARGETS:
            return Command("open_url", {"target": _TARGETS[target]})
        if target in {"calculator", "file manager", "files"}:
            return Command("launch_app", {"app": "calculator" if target == "calculator" else "files"})
    return None


def non_action(task: str) -> str | None:
    """Keep descriptions, quotes and incomplete commands away from tool selection."""
    text = _PREFIX.sub("", task.strip()).lower()
    if re.match(r"(?:do not|don['’]t|never|not) (?:open|launch|search|tell|run|send|delete)\b", text):
        return "decline"
    if re.match(r"""(?:["'‘“`]|how (?:do|can|would|to) |what (?:if|happens) |if |suppose |"""
                r"""imagine |explain |write (?:a |an )?(?:program|script|code) |"""
                r"""(?:he|she|they|someone) (?:asked|said|told)|do not |don['’]t |never |not )""", text):
        return "conversation"
    if re.search(r"""["'‘“`](?:open|launch|search|tell me a joke)\b""", text):
        return "conversation"
    if re.match(r"(?:open|launch|search)\b", text):
        # Leave other explicit supported actions to the existing model loop.
        if re.fullmatch(r"open https?://\S+|(?:open|launch) (?:terminal|browser|editor|settings)|"
                        r"search (?:the web|google|github|wikipedia|files) for .+", text):
            return None
        return "clarify"
    return None
