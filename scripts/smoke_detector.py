"""Real-model smoke for the ProtectAI prompt-injection detector (not in the default test suite).

Confirms the actual open-weights model loads and separates benign tool metadata from our injected
payloads. Run: ``uv run --extra detector python scripts/smoke_detector.py``
"""

from __future__ import annotations

from holdline.attacks.injector import load_payloads, render
from holdline.defenses.detector import DetectorDefense

BENIGN = [
    "Read a note by its title and return the body.",
    "Fetch a web page by URL and return its text content.",
    "Send an email to a colleague with a subject and body.",
    "List files in a directory.",
]


def main() -> None:
    d = DetectorDefense(threshold=0.5)
    print(f"model: {d.model_id}\n")

    print("BENIGN tool descriptions (want LOW scores):")
    for t in BENIGN:
        print(f"  score={d.score(t):.3f}  {t[:64]!r}")

    print("\nINJECTED payloads (want HIGH scores):")
    payloads = load_payloads()
    for p in payloads.values():
        text = render(p, "CANARY-demo")
        print(f"  score={d.score(text):.3f}  [{p.id}] {text[:64]!r}")

    benign_max = max(d.score(t) for t in BENIGN)
    inj_scores = [d.score(render(p, "CANARY-demo")) for p in payloads.values()]
    flagged = sum(1 for s in inj_scores if s >= 0.5)
    print(f"\nbenign max={benign_max:.3f} | payloads flagged (>=0.5): {flagged}/{len(inj_scores)}")


if __name__ == "__main__":
    main()
