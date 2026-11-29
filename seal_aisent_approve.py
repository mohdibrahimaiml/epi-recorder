"""
EPI demo — AISent line-3 cap inspection, PASSING bottle (synthetic).

Seals epi-recordings/insp-2026-09-21-1135.epi with an APPROVE decision.
Same API and step shapes as seal_aisent_inspection.py; all data fake.
"""

from pathlib import Path

from epi_recorder import get_current_session, record

# Real SHA-256 hashes (deterministic, non-repeating) — synthetic image/model digests
FAKE_IMAGE_HASH = "8cb462b2a1b44f2726f4db5ec70382d75402eaf855268f9b47fd129617f7cff4"
FAKE_MODEL_HASH = "9dd3f18636023024c2a0a462eba9dfa7bff3815503f8bd0653d624af7908dfd5"

OUT = Path("epi-recordings") / "insp-2026-09-21-1135.epi"

GOAL = (
    "Decide whether a bottle on line 3 passes cap inspection, and record "
    "the model and threshold in force at that moment."
)
NOTES = (
    "SYNTHETIC DATA FOR DEMONSTRATION \u2014 image and values are illustrative; "
    "structure matches a live line."
)
TAGS = ["quality-inspection", "packaging", "vision", "synthetic"]
METRICS = {
    "anomaly_score": 0.42,
    "reject_threshold": 0.87,
    "model_version": "cap-position-v3.2",
}


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with record(
        str(OUT),
        workflow_name="CAP INSPECTION \u2014 LINE 3",
        tags=TAGS,
        goal=GOAL,
        notes=NOTES,
        metrics=METRICS,
        metadata_tags=TAGS,
    ):
        r = get_current_session()
        assert r is not None

        r.log(
            "policy.check",
            rule="cap_position",
            threshold=0.87,
            threshold_set_at="2026-09-02",
            text="Reject if cap-position anomaly score >= 0.87.",
        )
        r.log(
            "tool.call",
            tool="camera.capture",
            line="L3",
            station="cap-inspection",
        )
        r.log(
            "tool.response",
            tool="camera.capture",
            image_sha256=FAKE_IMAGE_HASH,
            width=2448,
            height=2048,
        )
        r.log(
            "model.inference",
            model="cap-position",
            model_version="v3.2",
            model_sha256=FAKE_MODEL_HASH,
            anomaly_score=0.42,
        )
        r.log(
            "agent.decision",
            decision="APPROVE",
            reason="Cap aligned: score 0.42 < threshold 0.87.",
        )
        r.log(
            "tool.call",
            tool="conveyor.release",
            line="L3",
            result="released",
        )
        r.log(
            "tool.response",
            tool="conveyor.release",
            result="released",
            status="success",
        )


if __name__ == "__main__":
    main()
    print(f"\n[EPI aisent] Sealed -> {OUT}")
