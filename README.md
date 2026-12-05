# groundcheck

A small checker that answers one question: **which parts of an AI answer does the reference document actually support?**

Built for the "confident wrong answer" problem: a support bot answers from a policy document and sometimes adds things the policy never says. No dependencies, no API calls, Python 3.9+.

## Run it

```bash
python groundcheck.py --demo                    # runs all 7 example cases and prints verdicts
python -m unittest -v                           # runs the tests

# your own text (--answer accepts a file path or the text itself)
python groundcheck.py --reference examples/policy.txt --answer "Items can be returned within 60 days."
python groundcheck.py --reference examples/policy.txt --answer answer.txt --json
```

Or from Python:

```python
from groundcheck import check
report = check(policy_text, answer_text)
for c in report.claims:
    print(c.verdict, c.claim, c.reason)
print(report.missing)   # required facts the answer left out
```

## Web UI and deploy

```bash
pip install -r requirements.txt
python app.py                  # http://localhost:8000
```

`app.py` is a small Flask app: it serves `static/index.html` and exposes `POST /api/check` (`{"reference": "...", "answer": "..."}`), `GET /api/examples` and `GET /healthz`. In the UI the answer is shown with each claim marked in place; click a mark to jump to its verdict.

**Deploy on Render** (free plan): push this repo to GitHub, then in the Render dashboard choose *New -> Blueprint*, select the repo, and apply. `render.yaml` sets the build (`pip install -r requirements.txt`), the start command (`gunicorn app:app`) and the `/healthz` health check. The first request after the free plan idles can take about 30 seconds.

## What it returns

Each claim in the answer gets one verdict, a score, the closest policy sentence, and a plain-English reason:

| Verdict | Meaning |
|---|---|
| `SUPPORTED` | Every key term and number is found in one policy sentence |
| `PARTIAL` | Part of the claim is backed, part is not (e.g. an extra word like "always", or a number the policy never gives) |
| `UNSUPPORTED` | The policy is related but does not say this |
| `CONTRADICTED` | Same subject as a policy sentence, but a number or a negation disagrees |
| `OFF_TOPIC` | Nothing in the policy relates to it |
| `NOT_A_CLAIM` | Greeting, question or filler; ignored |

Plus `missing_facts`: policy sentences holding a hard fact (a number, or a rule like *cannot / only / must*) that the answer never addressed even though it discussed the same topic.

## How it works

1. **Split** the answer into sentences, then split compound sentences on `and` / `but` / `;` so "30 days *and* free shipping" is judged as two claims. Pieces with fewer than 3 content tokens are merged back so "gift cards and final-sale items" stays whole.
2. **Tokenise** each claim: lowercase, drop stopwords, crude stemming, number words become digits (`thirty` -> `30`).
3. **Match** the claim to the policy sentence that covers the largest share of its tokens.
4. **Decide**: high coverage plus a number mismatch or flipped negation is `CONTRADICTED`; coverage >= 0.8 is `SUPPORTED`; 0.5-0.8 is `PARTIAL`; 0.15-0.5 is `UNSUPPORTED`; below 0.15 is `OFF_TOPIC`. A number in the claim that the matched sentence does not contain blocks a full `SUPPORTED`, because invented specifics are the typical hallucination.

Thresholds are constants at the top of `groundcheck.py`. I chose them by hand and checked them against the 7 cases, which is a small sample.

## Example cases (`examples/cases.json`)

| # | Case | Result |
|---|---|---|
| 1 | Accurate answer | all `SUPPORTED` |
| 2 | Invented "90-day price match" and "free gift wrapping" | all `UNSUPPORTED` |
| 3 | "30 days ... and return shipping is *always* free" | `SUPPORTED` + `PARTIAL` (policy: free only for defective items) |
| 4 | "within 60 days" (policy: 30) | `CONTRADICTED` |
| 5 | "Gift cards can be returned" | `CONTRADICTED` |
| 6 | Headquarters in Denver | `OFF_TOPIC` |
| 7 | Correct but omits the gift-card exclusion | `SUPPORTED` + flagged missing fact |

## Where it gets things wrong

I tried to break it, and these are real failures, not hypothetical ones:

- **Paraphrase reads as unsupported.** "You get your money back about a week after we get the package" is true, but shares almost no words with the policy, so it scores `UNSUPPORTED`. This is the biggest weakness: the checker measures word overlap, not meaning.
- **Paraphrase can also hide a false claim.** "Customers may send back anything they bought, whenever they like" is false, yet it lands on `OFF_TOPIC` (score 0.14) instead of being flagged as contradicting the 30-day rule.
- **Claims built from two policy sentences.** "We offer free return shipping on all orders" is contradicted by two sentences taken together (free for defective items; customer pays otherwise), but the checker only looks at one sentence at a time and reports `PARTIAL`.
- **Facts it cannot see.** "Support is available on weekends" gets `PARTIAL`, but the policy says Monday to Friday, so this should be a contradiction. The checker has no idea that "weekends" and "Monday to Friday" exclude each other.
- **Shallow negation.** It only compares whether the number of negation words is odd or even, so "not unused" or double negatives will confuse it.
- **Sentence splitting** is a regex; abbreviations like "e.g." will cut a sentence in the wrong place.
- **Missing-fact check is noisy.** It fires whenever a rule-bearing policy sentence shares topic words with the answer. A real system would know the customer's question.

## One thing I'd change

Replace word overlap with an entailment check: either a small natural-language-inference model, or an LLM judge that is required to quote the supporting sentence and is itself checked against a labelled set. I'd keep the number and negation rules, since they are cheap and precise, and use the model only for the paraphrase cases above. I'd also build a labelled set of ~50 answers first, so thresholds are tuned and measured rather than eyeballed.

## Files

- `groundcheck.py`: the checker and CLI
- `app.py`, `static/index.html`: web API and frontend
- `render.yaml`, `requirements.txt`: Render deploy config
- `test_groundcheck.py`: tests (examples + edge cases)
- `examples/policy.txt`, `examples/cases.json`: the reference document and the cases, written by me
