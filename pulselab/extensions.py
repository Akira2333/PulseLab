"""Explicit registry for trusted, per-run processors with optional chart metadata."""
import copy
import re

from .analysis import bounded, numeric
from .projects import RESERVED_EXTENSION_KEYS


class FrameEfficiency:
    metrics = {"frames_per_j": ("能效", "帧/J", 2), "mj_per_frame": ("每帧能耗","mJ",2)}

    def update(self, sample):
        fps, power = sample.get("fps"), sample.get("power_w")
        good = sample.get("is_foreground") and numeric(fps) and numeric(power) and power > 0
        return {"frames_per_j": round(fps/power,3) if good else None,
                "mj_per_frame": round(1000*power/fps,3) if good and fps>0 else None}


PROCESSORS = [FrameEfficiency]
RESERVED = RESERVED_EXTENSION_KEYS | {
    "seq","t","power_w","current_ma","voltage_mv","capacity_mah","battery_status","fps"}


def valid_key(name):
    return isinstance(name,str) and re.fullmatch("[a-z][a-z0-9_]{0,63}",name) and name not in RESERVED


def definitions():
    fields = {}
    for cls in PROCESSORS:
        try:
            for key, (name,unit,precision) in getattr(cls,"metrics",{}).items():
                if (valid_key(key) and isinstance(name,str) and isinstance(unit,str)
                        and type(precision) is int and 0<=precision<=6):
                    fields.setdefault(key,(name,unit,precision))
        except Exception:
            continue
    return fields


def initialize():
    instances, errors = [], []
    for cls in PROCESSORS:
        try:
            instances.append(cls())
        except Exception as exc:
            errors.append(cls.__name__+": "+str(exc)[:200])
    return instances, errors


def extend(processors, point):
    for processor in processors:
        try:
            additions = processor.update(copy.deepcopy(point))
            for name, value in additions.items():
                if not valid_key(name) or name in point or not (value is None or bounded(value,-1e15,1e15)):
                    raise ValueError("重复字段、保留字段或无效数值")
            point.update(additions)
        except Exception as exc:
            point.setdefault("processor_errors", []).append(type(processor).__name__+": "+str(exc)[:200])
