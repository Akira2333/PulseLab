"""Run from the source root with python -m examples.frame_budget."""

from pulselab.analysis import numeric
from pulselab.extensions import extend


class FrameBudget:
    """Approximate interval from sample FPS. This is not a per-frame trace."""

    metrics = {"budget_delta_ms": ("相对 60 FPS 的间隔差", "ms", 2)}

    def update(self, sample):
        fps = sample.get("fps")
        value = None
        if sample.get("is_foreground") and numeric(fps) and 0.01 <= fps <= 1000:
            value = round(1000 / fps - 1000 / 60, 3)
        return {"budget_delta_ms": value}


if __name__ == "__main__":
    processors = [FrameBudget()]
    for fps, foreground in ((60, True), (30, True), (120, True), (None, True), (60, False)):
        point = {"fps": fps, "is_foreground": foreground}
        extend(processors, point)
        print(point)
