"""Presentation settings stay on this PC. Importing a project never changes them."""
import json

FIELDS={"title","credit","net","ambient","nits","mode","quality","color","layout","scale","showMarks"}


def preset(store, params):
    with store.open() as con:
        if "values" not in params:
            row=con.execute("SELECT value FROM settings WHERE name='poster_preset'").fetchone()
            return json.loads(row[0]) if row else None
        values=params["values"]
        if (type(values) is not dict or set(values)-FIELDS or
                any(type(v) is not str or len(v)>96 or any(ord(x)<32 for x in v)
                    for v in values.values())):
            raise ValueError("预设包含不支持的字段或数值")
        con.execute("INSERT OR REPLACE INTO settings(name,value) VALUES('poster_preset',?)",
                    (json.dumps(values,ensure_ascii=False),))
        return values
