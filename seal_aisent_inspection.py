"""
EPI demo — AISent line-3 cap inspection (synthetic).

Seals insp-2026-09-21-1120.epi. All image data and hashes are FAKE;
only the structure matches a live line. Uses exactly the demo_refund.py
API: record(...) kwargs for goal/notes/tags/metrics, r.log(kind, ...) steps.
"""

from pathlib import Path

from epi_recorder import get_current_session, record

# Real SHA-256 hashes (deterministic, non-repeating) — synthetic image/model digests
FAKE_IMAGE_HASH = "c65425d7c2890466f3df4373698995c2fa5413451bc8425dd44777dcf3c2d62c"
FAKE_MODEL_HASH = "6d12ac7ef0403b08b4a7dd115e039ad2b7613a512bab38eb297fcc02a9218dba"

OUT = Path("epi-recordings") / "insp-2026-09-21-1120.epi"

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
    "anomaly_score": 0.91,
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
            anomaly_score=0.91,
        )
        r.log(
            "agent.decision",
            decision="REJECT",
            reason="Cap misaligned: score 0.91 >= threshold 0.87.",
        )
        r.log(
            "tool.call",
            tool="actuator.eject",
            line="L3",
            result="ejected",
        )
        r.log(
            "tool.response",
            tool="actuator.eject",
            result="ejected",
            status="success",
        )


if __name__ == "__main__":
    main()
    print(f"\n[EPI aisent] Sealed -> {OUT}")
