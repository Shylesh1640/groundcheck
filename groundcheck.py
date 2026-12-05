#!/usr/bin/env python3
"""groundcheck: which parts of an AI answer does a reference document support?

Deterministic, stdlib-only. Pipeline:
  1. split the answer into claims (sentences, then compound sentences)
  2. for each claim, find the reference sentence that covers most of its words
  3. compare numbers and negation against that sentence
  4. assign a verdict (see VERDICTS) with the evidence and a reason
  5. optionally list important reference facts the answer never mentions
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field

SUPPORTED = "SUPPORTED"          # reference backs the whole claim
PARTIAL = "PARTIAL"              # some of the claim is backed, some is not
UNSUPPORTED = "UNSUPPORTED"      # reference does not say this
CONTRADICTED = "CONTRADICTED"    # reference says something different
OFF_TOPIC = "OFF_TOPIC"          # nothing in the reference is related
NOT_A_CLAIM = "NOT_A_CLAIM"      # greeting, question, filler
VERDICTS = (SUPPORTED, PARTIAL, UNSUPPORTED, CONTRADICTED, OFF_TOPIC, NOT_A_CLAIM)

# Thresholds: share of the claim's words (and numbers) found in one reference sentence.
SUPPORT_MIN = 0.80
PARTIAL_MIN = 0.50
RELATED_MIN = 0.15      # below this the claim is off topic
CONTRA_MIN = 0.60       # a conflict only counts if the sentences clearly discuss the same thing

STOPWORDS = set("""
a an the and or but if then so of to in on at for by with from as into about within
is are was were be been being am do does did have has had can could may might will would should shall must
i you your we our us they their them he she it its this that these those there here
also just very please go get got make made
""".split())
NEGATIONS = {"not", "no", "never", "cannot", "without", "non", "neither", "nor"}
NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBER_WORDS.update({"twenty": "20", "thirty": "30", "sixty": "60", "ninety": "90",
                     "hundred": "100", "fourteen": "14", "fifteen": "15"})
FILLER = re.compile(
    r"^\s*(hi|hello|hey|thanks|thank you|sorry|apologies|i hope|hope this helps|"
    r"let me know|is there anything|happy to help|glad to help|have a (great|nice))\b", re.I)
OBLIGATION = re.compile(r"\b(must|only|required|require|cannot|not|never|non|no|except|unless)\b", re.I)


# ---------- text helpers ----------

def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _stem(word: str) -> str:
    """Crude stemmer: strip common endings, collapse doubled final letter."""
    for suffix in ("ing", "ed", "es", "s", "ly"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3 and not word.endswith("ss"):
            word = word[: -len(suffix)]
            break
    if len(word) > 3 and word[-1] == word[-2]:
        word = word[:-1]
    return word[:6]


def normalise(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"can't", "cannot", text)
    text = re.sub(r"won't", "will not", text)
    text = re.sub(r"n't\b", " not", text)
    return text


def numbers(text: str) -> set[str]:
    text = normalise(text)
    found = set(re.findall(r"\d+(?:\.\d+)?", text))
    found |= {NUMBER_WORDS[w] for w in re.findall(r"[a-z]+", text) if w in NUMBER_WORDS}
    return found


def words(text: str) -> set[str]:
    """Content words (stemmed), excluding stopwords, negations and number words."""
    out = set()
    for w in re.findall(r"[a-z]+", normalise(text)):
        if w in STOPWORDS or w in NEGATIONS or w in NUMBER_WORDS:
            continue
        out.add(_stem(w))
    return out


def display_words(text: str) -> dict[str, str]:
    """stem -> original word, so reasons say 'always' rather than 'alway'."""
    out = {}
    for w in re.findall(r"[a-z]+", normalise(text)):
        if w not in STOPWORDS and w not in NEGATIONS and w not in NUMBER_WORDS:
            out.setdefault(_stem(w), w)
    return out


def tokens(text: str) -> set[str]:
    return words(text) | numbers(text)


def negation_parity(text: str) -> int:
    return sum(w in NEGATIONS for w in re.findall(r"[a-z]+", normalise(text))) % 2


def split_claims(sentence: str) -> list[str]:
    """Split compound sentences ('X and Y', 'X; Y', 'X, but Y') so each fact is judged alone.
    A piece with fewer than 3 content tokens is merged back ('gift cards and final-sale items')."""
    pieces = [p.strip(" ,") for p in re.split(r";|,?\s+but\s+|,\s*and\s+|\s+and\s+", sentence) if p.strip(" ,")]
    merged: list[str] = []
    for piece in pieces:
        if merged and len(tokens(piece)) < 3:
            merged[-1] += " and " + piece
        elif merged and len(tokens(merged[-1])) < 3:
            merged[-1] += " and " + piece
        else:
            merged.append(piece)
    return merged or [sentence]


# ---------- results ----------

@dataclass
class ClaimResult:
    claim: str
    verdict: str
    score: float = 0.0
    evidence: str | None = None
    reason: str = ""


@dataclass
class Report:
    claims: list[ClaimResult] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def verdicts(self) -> list[str]:
        return [c.verdict for c in self.claims if c.verdict != NOT_A_CLAIM]

    def to_dict(self) -> dict:
        return {"claims": [asdict(c) for c in self.claims], "missing_facts": self.missing}


# ---------- core ----------

def judge_claim(claim: str, ref_sentences: list[str]) -> ClaimResult:
    ctoks = tokens(claim)
    if len(ctoks) < 2 or claim.rstrip().endswith("?") or FILLER.match(claim):
        return ClaimResult(claim, NOT_A_CLAIM, reason="greeting, question or filler")

    best, best_key = None, (-1.0, -1)
    for ref in ref_sentences:
        shared = len(ctoks & tokens(ref))
        key = (shared / len(ctoks), shared)
        if key > best_key:
            best, best_key = ref, key
    score = round(best_key[0], 2)

    if score < RELATED_MIN:
        return ClaimResult(claim, OFF_TOPIC, score, None, "nothing in the reference is about this")

    ref_toks = tokens(best)
    shown = display_words(claim)
    missing = sorted(shown.get(t, t) for t in ctoks - ref_toks)
    claim_nums, ref_nums = numbers(claim), numbers(best)
    wrong_number = bool(claim_nums) and bool(ref_nums) and not claim_nums <= ref_nums
    added_number = bool(claim_nums) and not ref_nums
    flipped = negation_parity(claim) != negation_parity(best)

    if score >= CONTRA_MIN and wrong_number:
        reason = f"number mismatch: answer says {sorted(claim_nums)}, reference says {sorted(ref_nums)}"
        return ClaimResult(claim, CONTRADICTED, score, best, reason)
    if score >= CONTRA_MIN and flipped:
        return ClaimResult(claim, CONTRADICTED, score, best, "negation differs from the reference")
    if score >= SUPPORT_MIN and not added_number:
        return ClaimResult(claim, SUPPORTED, score, best, "all key terms found in one reference sentence")
    if score >= PARTIAL_MIN:
        why = f"not found in reference: {', '.join(missing)}" if missing else "unclear"
        if added_number:
            why += " (adds a number the reference does not give)"
        return ClaimResult(claim, PARTIAL, score, best, why)
    return ClaimResult(claim, UNSUPPORTED, score, best,
                       f"reference does not say this; not found: {', '.join(missing)}")


def find_omissions(ref_sentences: list[str], answer: str, report: Report) -> list[str]:
    """Reference sentences that carry a hard fact (a number or a rule such as 'cannot',
    'only', 'must'), that the answer never addressed, but that are about what the answer discussed."""
    answer_words = words(answer)
    addressed = {c.evidence for c in report.claims
                 if c.evidence and c.verdict in (SUPPORTED, PARTIAL, CONTRADICTED)}
    out = []
    for ref in ref_sentences:
        if ref in addressed or not (numbers(ref) or OBLIGATION.search(normalise(ref))):
            continue
        rwords = words(ref)
        shared = rwords & answer_words
        if len(shared) >= 2 and len(shared) / max(len(rwords), 1) >= 0.25:
            out.append(ref)
    return out


def check(reference: str, answer: str, omissions: bool = True) -> Report:
    ref_sentences = split_sentences(reference)
    report = Report()
    for sentence in split_sentences(answer):
        for claim in split_claims(sentence):
            report.claims.append(judge_claim(claim, ref_sentences))
    if omissions:
        report.missing = find_omissions(ref_sentences, answer, report)
    return report


# ---------- CLI ----------

ICON = {SUPPORTED: "[ok]  ", PARTIAL: "[~~]  ", UNSUPPORTED: "[??]  ",
        CONTRADICTED: "[XX]  ", OFF_TOPIC: "[off] ", NOT_A_CLAIM: "[--]  "}


def render(report: Report) -> str:
    lines = []
    for c in report.claims:
        lines.append(f"{ICON[c.verdict]}{c.verdict:<12} {c.claim}")
        lines.append(f"        why: {c.reason}  (score {c.score})")
        if c.evidence and c.verdict != SUPPORTED:
            lines.append(f"        closest policy line: {c.evidence}")
    for m in report.missing:
        lines.append(f"[gap] MISSING       policy says but answer omits: {m}")
    return "\n".join(lines)


def run_demo(path: str = "examples") -> None:
    ref = open(f"{path}/policy.txt", encoding="utf-8").read()
    cases = json.load(open(f"{path}/cases.json", encoding="utf-8"))
    for case in cases:
        print(f"\n=== {case['name']} ===\nAnswer: {case['answer']}\n")
        print(render(check(ref, case["answer"])))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Check which parts of an answer a reference text supports.")
    p.add_argument("--demo", action="store_true", help="run every example case and print the results")
    p.add_argument("--reference", help="path to the reference/policy text file")
    p.add_argument("--answer", help="the answer text, or a path to a file containing it")
    p.add_argument("--json", action="store_true", help="print JSON instead of a readable report")
    p.add_argument("--no-omissions", action="store_true", help="skip the missing-facts check")
    args = p.parse_args(argv)

    if args.demo:
        run_demo()
        return 0
    if not (args.reference and args.answer):
        p.error("give --reference and --answer, or use --demo")
    reference = open(args.reference, encoding="utf-8").read()
    try:
        answer = open(args.answer, encoding="utf-8").read()
    except OSError:
        answer = args.answer
    report = check(reference, answer, omissions=not args.no_omissions)
    print(json.dumps(report.to_dict(), indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
