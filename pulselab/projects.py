"""Non-destructive, per-session edits and portable, data-only project files.

Only the derived summary and the project row change when an exclusion changes.
The command journal and cursor represent undo/redo independently of the design.
"""
import bisect
import hashlib
import json
import math
import secrets
from functools import lru_cache

from . import presentations
from .adb import check_package
from .analysis import battery_power, bounded, numeric
from .design import _DANGEROUS, _key, _text, encode, require, validate_design
from .insights import measures, profile
from .ios_energy import ALL_RESOURCE_LIMITS, TARGET_LIMITS, transport, valid_bundle_id

MAX_PROJECT = 128 * 1024 * 1024
MAX_HISTORY = 1024
MAX_POINTS = 250000
MAX_MARKS = 10000
MAX_COMMAS = 8000000
MAX_SIM_COLUMNS = 1024
MAX_SIM_CELLS = 8000000
MAX_REPLAY_WORK = 16000000
FORMAT = "PulseLabProject"
VERSION = 2
LEGACY_VERSION = 1
VIEW_FIELDS = ("display_end","has_simulated","simulated_samples","splice_count","simulate_count")
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
    run INTEGER PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 0,
    history TEXT NOT NULL DEFAULT '[]', cursor INTEGER NOT NULL DEFAULT 0,
    design TEXT NOT NULL DEFAULT '{}', imported INTEGER NOT NULL DEFAULT 0
);
""" + presentations.SCHEMA


def _row(con, rid):
    row = con.execute("SELECT * FROM runs WHERE id=?", (rid,)).fetchone()
    require(row, "找不到会话")
    return row


def _project(con, rid):
    row = con.execute("SELECT * FROM projects WHERE run=?", (rid,)).fetchone()
    if not row:
        return dict(revision=0, history=[], cursor=0, design={}, imported=False)
    return dict(revision=row["revision"], history=json.loads(row["history"]),
                cursor=row["cursor"], design=json.loads(row["design"]), imported=bool(row["imported"]))


def _merge(ranges, start, end):
    out = []
    for a,b in sorted(ranges+[(start,end)]):
        if not out or a > out[-1][1]:
            out.append((a,b))
        else:
            out[-1] = out[-1][0], max(out[-1][1], b)
    return out


def _timeline(history, cursor, stamps=None):
    """Union of closed intervals, preserving the original monotonic time axis."""
    require(type(history) is list and len(history)<=MAX_HISTORY, "编辑历史超出限制")
    require(type(cursor) is int and 0<=cursor<=len(history), "撤销位置无效")
    cuts, selected = [], []
    for i, action in enumerate(history):
        if action == {"action":"restore"}:
            require(cuts, "没有可恢复的区间")
            cuts = []
        else:
            require(isinstance(action,dict) and set(action)=={"action","start","end"}
                    and action["action"]=="exclude", "区间操作格式无效")
            a,b = action["start"],action["end"]
            require(bounded(a,0,1e9) and bounded(b,a,1e9), "请输入有效的排除区间")
            next_cuts = _merge(cuts,a,b)
            require(next_cuts != cuts, "区间已排除")
            if stamps is not None:
                require(stamps and a<=stamps[-1] and b>=stamps[0] and b<=stamps[-1],
                        "排除区间超出采集范围")
                # Check every step, including the redo branch of an imported file.
                removed = sum(bisect.bisect_right(stamps,y)-bisect.bisect_left(stamps,x)
                              for x,y in next_cuts)
                require(removed < len(stamps), "至少保留一个采样点")
            cuts = next_cuts
        if i+1==cursor:
            selected = cuts
    return selected


@lru_cache(maxsize=64)
def _saved_cuts(history, cursor):
    # The cache contains only immutable time ranges. No samples, images or names.
    return tuple(_timeline(json.loads(history),cursor))


def _journal(con, rid):
    row = con.execute("SELECT history,cursor FROM projects WHERE run=?", (rid,)).fetchone()
    return (json.loads(row[0]),row[1]) if row else ([],0)


def _active(history, cursor):
    """An undo or a restore can make a v2 file show the original v1 timeline."""
    for command in reversed(history[:cursor]):
        if command["action"]=="restore":
            break
        if "mode" in command:
            return True
    return False


def _history_version(history,cursor):
    """Validate the complete command grammar before replaying imported data."""
    require(type(history) is list and len(history)<=MAX_HISTORY, "编辑历史超出限制")
    require(type(cursor) is int and 0<=cursor<=len(history), "撤销位置无效")
    version = LEGACY_VERSION
    for command in history:
        if command=={"action":"restore"}:
            continue
        require(type(command) is dict and command.get("action")=="exclude","区间操作格式无效")
        keys = {"action","start","end"}
        if "mode" in command:
            require(command["mode"] in ("splice","simulate"), "请指定拼接或模拟补齐")
            version = VERSION
            keys.add("mode")
            if command["mode"]=="simulate":
                keys.add("seed")
                seed = command.get("seed")
                require(type(seed) is int and 1<=seed<=2**31-1, "模拟种子无效")
        require(set(command)==keys, "区间操作含有未知字段或缺少字段")
        a,b = command["start"],command["end"]
        require(bounded(a,0,1e9) and bounded(b,a,1e9), "请输入有效的编辑区间")
    return version


def _replay_budget(points, history):
    """Bound work over the entire v2 journal, including undone commands.

    A small file with a wide outlier can require a dense column for every sample.
    Sample fields and the widest per-core arrays count even if a later edit drops
    them. Raw frame arrays are never synthesized. Splices shallow-copy dictionaries.
    """
    fills = sum(command.get("mode")=="simulate" for command in history)
    joins = sum(command.get("mode")=="splice" for command in history)
    n = len(points)
    # Annotation count is bounded separately. Adding a new mark must never
    # invalidate an already accepted journal or make undo/export unavailable.
    work = n*len(history)
    cells = 0
    if fills:
        require(not any(p.get("ios_sample")==1 for p in points),
                "iOS 整屏采集含独立电池时钟，无法模拟补齐。请选择拼接")
        keys = set()
        widths = {"cpu_cores_pct":0,"cpu_cores_mhz":0,"cpu_limits_mhz":0}
        for point in points:
            keys.update(point)
            for key in widths:
                widths[key] = max(widths[key],len(point.get(key) or ()))
            require(len(keys)+sum(widths.values())<=MAX_SIM_COLUMNS,"模拟所需的指标或逐核列过多")
        cells = n*max(24,len(keys)+sum(widths.values()))
        require(cells<=MAX_SIM_CELLS,"模拟展开后的数据量过大，请缩短采集时长")
        work += cells*fills
    if joins:
        work += joins*max(cells,sum(len(point) for point in points))//8
    require(work<=MAX_REPLAY_WORK,"编辑历史重放工作量过大，请减少拼接或模拟次数")


def _replay(points, marks, history, cursor, interval, *, verify_redo=False):
    version = _history_version(history,cursor)
    if version==LEGACY_VERSION:
        cuts = _timeline(history,cursor,[p["t"] for p in points] if history else None)
        view = dict(points=list(visible(points,cuts,True)) if cuts else points,
                    marks=list(visible(marks,cuts)) if cuts else marks,
                    exclusions=[dict(start=a,end=b) for a,b in cuts],
                    display_end=points[-1]["t"] if points else 0, splice_count=0,
                    simulate_count=0,simulated_samples=0)
    else:
        from . import timeline
        _replay_budget(points,history)
        if verify_redo and cursor<len(history):
            # A file may have a dangerous command hidden beyond the saved undo cursor.
            timeline.replay(points,marks,history,len(history),interval=interval)
        view = timeline.replay(points,marks,history,cursor,interval=interval)
    view["has_simulated"] = bool(view["simulated_samples"])
    return view


def saved_profile(con, rid):
    row = con.execute("SELECT profile FROM config WHERE run=?", (rid,)).fetchone()
    return json.loads(row[0]) if row else {}


def summary(view, interval, settings=None):
    points = view["points"]
    result = measures(points if isinstance(points, list) else list(points), profile(settings), interval)
    result.update({key:view[key] for key in VIEW_FIELDS})
    if view["exclusions"]:
        result["exclusions"] = view["exclusions"]
    return result


def exclusions(con, rid):
    row = con.execute("SELECT history,cursor FROM projects WHERE run=?", (rid,)).fetchone()
    if not row:
        return ()
    if '"mode"' in row[0]:
        stats = json.loads(_row(con,rid)["stats"] or "{}")
        return tuple((item["start"],item["end"]) for item in stats.get("exclusions",[]))
    return _saved_cuts(row[0],row[1])


def visible(items, cuts, samples=False):
    """Stream ordered samples/marks. A cut between adjacent samples also breaks continuity."""
    index = 0
    gap = False
    for item in items:
        t = item["t"]
        while index<len(cuts) and cuts[index][1]<t:
            index += 1
            gap = True
        if index<len(cuts) and cuts[index][0]<=t:
            continue
        if gap and samples:
            item = dict(item, break_before=True)
        gap = False
        yield item


def _stream_points(con, rid, cuts, after=-1):
    # Include one predecessor for incremental reads so previous cuts do not
    # create artificial breaks on every poll.
    rows = con.execute("SELECT seq,point FROM samples WHERE run=? AND seq>=? ORDER BY seq",
                       (rid, max(0,after if cuts else after+1)))
    def unpack():
        for seq,point in rows:
            p = json.loads(point)
            p.setdefault("seq",seq)
            yield p
    return (p for p in visible(unpack(), cuts, True) if p["seq"]>after)


def read_points(con, rid, after=-1, raw=False):
    if raw:
        return list(_stream_points(con,rid,(),after))
    history,cursor = _journal(con,rid)
    if not _active(history,cursor):
        return list(_stream_points(con,rid,exclusions(con,rid),after))
    if after>=0 and not con.execute(
            "SELECT 1 FROM samples WHERE run=? AND seq>? LIMIT 1",(rid,after)).fetchone():
        return []
    points = list(_stream_points(con,rid,()))
    view = _replay(points,[],history,cursor,_row(con,rid)["interval"])
    return [point for point in view["points"] if point["seq"]>after]


def read_view(con, rid, interval=1, *, include_ids=False, marks_only=False):
    """Replay raw measurements and marks in the caller's SQLite read snapshot."""
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    history,cursor = _journal(con,rid) if "projects" in tables else ([],0)
    marks = []
    if "marks" in tables:
        for row in con.execute("SELECT id,t,label FROM marks WHERE run=? ORDER BY t,id",(rid,)):
            mark = dict(t=row[1],label=row[2])
            if include_ids:
                mark["id"] = row[0]
            marks.append(mark)
    if marks_only and not _active(history,cursor):
        cuts = exclusions(con,rid) if history else ()
        return dict(marks=list(visible(marks,cuts)),
                    exclusions=[dict(start=a,end=b) for a,b in cuts])
    return _replay(read_points(con,rid,raw=True),marks,history,cursor,interval)


def mark_time(con, rid, t, revision=None):
    """New marks are entered in display seconds but always stored in original seconds."""
    require(bounded(t,0,1e9), "标记位置无效")
    if revision is not None:
        row = con.execute("SELECT revision FROM projects WHERE run=?",(rid,)).fetchone()
        require(type(revision) is int and revision==(row[0] if row else 0),
                "工程已更新，请刷新后重试")
    history,cursor = _journal(con,rid)
    if _active(history,cursor):
        from . import timeline
        run = _row(con,rid)
        stats = json.loads(run["stats"])
        require(t<=stats["display_end"],"标记位置超出显示范围")
        points = [{"t":p["t"]} for p in _stream_points(con,rid,())]
        t = timeline.raw_time(t,history,cursor,points,interval=run["interval"])
    row = con.execute("SELECT point FROM samples WHERE run=? ORDER BY seq DESC LIMIT 1",(rid,)).fetchone()
    require(row and bounded(t,0,json.loads(row[0])["t"]), "标记位置超出已采集的时间范围")
    return t


def _info(con, rid, run, state, stats=None):
    row = con.execute("SELECT point FROM samples WHERE run=? ORDER BY seq DESC LIMIT 1",
                      (rid,)).fetchone()
    count = con.execute("SELECT count(*) FROM samples WHERE run=?", (rid,)).fetchone()[0]
    history, cursor = state["history"], state["cursor"]
    raw_end = json.loads(row[0])["t"] if row else 0
    if stats is None:
        stats = json.loads(run["stats"] or "{}")
    cuts = stats.get("exclusions",[])
    if "display_end" not in stats and history:
        cuts = [dict(start=a,end=b) for a,b in _timeline(history,cursor)]
    return dict(name=run["name"], revision=state["revision"], imported=state["imported"],
                can_undo=cursor>0, can_redo=cursor<len(history), design=state["design"],
                exclusions=cuts,raw_samples=count,raw_end=raw_end,
                display_end=stats.get("display_end",raw_end),has_simulated=bool(stats.get("simulated_samples")),
                simulated_samples=stats.get("simulated_samples",0),splice_count=stats.get("splice_count",0),
                simulate_count=stats.get("simulate_count",0))


def project(store, rid):
    with store.open() as con:
        con.execute("BEGIN")
        return _info(con,rid,_row(con,rid),_project(con,rid))


def edit(store, rid, params):
    action = params.get("action")
    require("mode" not in params or action=="exclude", "该操作不支持区间模式")
    require("seed" not in params, "模拟种子由程序自动生成")
    stats = None
    if action=="design":
        validate_design(params.get("design"))
    with store.open() as con:
        con.execute("BEGIN IMMEDIATE")
        run, state = _row(con,rid), _project(con,rid)
        if "revision" in params:
            require(type(params["revision"]) is int and params["revision"]==state["revision"],
                    "工程已更新，请刷新后重试")
        con.execute("INSERT OR IGNORE INTO projects(run) VALUES(?)",(rid,))
        if action=="design":
            state["design"] = params["design"]
            con.execute("UPDATE projects SET revision=revision+1,design=? WHERE run=?",
                        (encode(state["design"]),rid))
        else:
            require(run["stats"] is not None, "请先停止采集再编辑区间")
            require(not con.execute("SELECT 1 FROM ios_frames WHERE run=?", (rid,)).fetchone(),
                    "请先移除外部逐帧数据再编辑时间轴")
            history, cursor = state["history"], state["cursor"]
            if action in ("exclude","restore"):
                cmd = {"action":action}
                if action=="exclude":
                    cmd.update(start=params.get("start"), end=params.get("end"))
                    if "mode" in params:
                        cmd["mode"] = params["mode"]
                        if cmd["mode"]=="simulate":
                            cmd["seed"] = secrets.randbelow(2**31-1)+1
                history = history[:cursor] + [cmd]
                cursor += 1
            elif action=="undo":
                require(cursor>0, "没有可撤销操作")
                cursor -= 1
            elif action=="redo":
                require(cursor<len(history), "没有可重做操作")
                cursor += 1
            else:
                raise ValueError("未知工程操作")
            if _history_version(history,cursor)==LEGACY_VERSION:
                cuts = _timeline(history,cursor)
                last = con.execute("SELECT point FROM samples WHERE run=? ORDER BY seq DESC LIMIT 1",
                                   (rid,)).fetchone()
                raw_end = json.loads(last[0])["t"] if last else 0
                if action=="exclude":
                    first = con.execute("SELECT point FROM samples WHERE run=? ORDER BY seq LIMIT 1",
                                       (rid,)).fetchone()
                    require(first and json.loads(first[0])["t"]<=cmd["end"]<=raw_end,
                            "排除区间超出采集范围")
                view = dict(points=_stream_points(con,rid,cuts),display_end=raw_end,
                            exclusions=[dict(start=a,end=b) for a,b in cuts],
                            simulated_samples=0,has_simulated=False,splice_count=0,simulate_count=0)
            else:
                # Edits are recorded against the current display but replayed from immutable originals.
                view = _replay(list(_stream_points(con,rid,())),[],history,cursor,run["interval"])
            stats = summary(view,run["interval"],saved_profile(con,rid))
            require(stats["samples"]>0, "至少保留一个采样点")
            state.update(history=history,cursor=cursor)
            con.execute("UPDATE projects SET revision=revision+1,history=?,cursor=? WHERE run=?",
                        (encode(history),cursor,rid))
            con.execute("UPDATE runs SET stats=? WHERE id=?", (encode(stats),rid))
        state["revision"] += 1
        return _info(con,rid,run,state,stats)


STRINGS = {"foreground","sf_layer","sf_note","optical_status","capacity_source","quality_error",
           "current_source","traffic_source","link","error"}
FLAGS = {"is_foreground","sensor_stale","charging","plugged","battery_simulated",
         "current_inverted","sf_suspect","camera_stable","app_mem_cached"}
LISTS = {"warnings","alerts","processor_errors"}
ARRAYS = {"cpu_cores_pct","cpu_cores_mhz","cpu_limits_mhz","frame_intervals_ms"}
COLUMNS = {"name","model","package","unit","interval","started","demo"}
HARDWARE = {"market_name","model","brand","android","api","rom","soc","abi","cores",
            "clusters","gpu","opengl","resolution","density","ram_gb","swap_gb","app_version"}
FORBIDDEN = {"break_before","simulated","splice_before","has_simulated","simulated_samples",
             "splice_count","simulate_count","display_end","__proto__","prototype","constructor",
             "name","model","run","target","demo",
             "serial","serialno","imei","imsi","android_id","ip","uid","html","script","path",
             "file","token","secret","asset","design"}
RESERVED_EXTENSION_KEYS = frozenset(FORBIDDEN | STRINGS | FLAGS | LISTS | ARRAYS | _DANGEROUS)


def _validate_point(p, i, last_time):
    require(type(p) is dict and len(p)<=256 and type(p.get("seq")) is int and p["seq"]==i
            and bounded(p.get("t"),0,1e9) and p["t"]>last_time,"样本序号或时间顺序无效")
    require(type(p.get("is_foreground")) is bool,"缺少前台状态")
    for key,value in p.items():
        _key(key)
        require(key.lower() not in FORBIDDEN,"样本含保留字段")
        if value is None:
            continue
        if key in STRINGS:
            _text(value,2048)
        elif key in FLAGS:
            require(type(value) is bool,"标记字段应为布尔类型")
        elif key in LISTS:
            require(type(value) is list and len(value)<=128, "异常记录类型或长度无效")
            for item in value:
                _text(item,1024)
        elif key in ARRAYS:
            require(type(value) is list and len(value)<=2048,"逐帧或逐核数据无效")
            if key=="frame_intervals_ms":
                require(all(bounded(x,.000001,3600000) for x in value),"帧间隔超出范围")
            else:
                require(all(x is None or bounded(x,0,10000) for x in value),"逐核数据超出范围")
        else:
            # Unregistered extensions are inert scalar values, never code.
            require(bounded(value,-1e15,1e15),"样本数值无效")
    if p.get("power_w") is not None:
        expected = battery_power(p)
        require(expected is not None and abs(expected-p["power_w"])<.001,
                "样本功耗与电流、电压或供电状态不匹配")
    if "ios_sample" in p:
        require(type(p["ios_sample"]) is int and p["ios_sample"]==1 and
                type(p.get("ios_power_epoch")) is int and bounded(p["ios_power_epoch"],0,1e9),
                "iOS 采样标记或供电周期无效")
        require(transport(p) in ("usb", "wifi"), "iOS 连接方式无效")
        require(not p.get("frame_intervals_ms") and all(p.get(k) is None for k in
                ("frame_ms","frame_p95_ms","frame_p99_ms","frame_max_ms","p99_ms","low_1_fps",
                 "sf_frames","sf_elapsed_s","sf_layer","gfx_fps","frames_per_j",
                 "mj_per_frame","jank","big_jank")) and
                (p.get("fps") is None or bounded(p["fps"],0,500)),
                "iOS 整屏统计不含逐帧数据或单位帧能耗")
        for key, maximum in ALL_RESOURCE_LIMITS.items():
            require(p.get(key) is None or bounded(p[key], 0, maximum), "iOS 资源采样超出合理范围")
        if p.get("power_w") is not None:
            require(p.get("plugged") is False and bounded(p.get("ios_battery_updated_s"),1,1e12)
                    and p["power_w"]==battery_power(p),"iOS 放电样本缺少可信来源")


def _validate(file):
    fields = {"format","version","run","profile","hardware","marks","samples","history","cursor","design"}
    require(type(file) is dict and set(file) in (fields, fields | {"ios_frames"}),
            "工程字段不完整或含未知字段")
    history_version = _history_version(file["history"],file["cursor"])
    require(file["format"]==FORMAT and type(file["version"]) is int and
            file["version"]==(3 if "ios_frames" in file else history_version),
            "不支持该工程文件版本")
    meta = file["run"]
    require(type(meta) is dict and set(meta)==COLUMNS, "会话信息字段无效")
    _text(meta["name"],80,False)
    _text(meta["model"],255,False)
    _text(meta["unit"],255,False)
    # Validate the target once the sample source has been verified below.
    require(type(meta["demo"]) is int and meta["demo"] in (0,1)
            and type(meta["interval"]) in (int,float) and meta["interval"] in (1,2,3,5)
            and bounded(meta["started"],0,32503680000),"会话时间、采样周期或来源标记不正确")
    require(type(file["profile"]) is dict, "采集配置格式无效")
    profile(file["profile"])
    hw = file["hardware"]
    require(type(hw) is dict and set(hw)<=HARDWARE,"硬件档案含未知字段")
    for k,v in hw.items():
        if v is None:
            continue
        if k in ("api","cores","ram_gb","swap_gb","density"):
            require(bounded(v,0,1e6),"硬件参数无效")
        else:
            _text(v,256)
    validate_design(file["design"])
    points = file["samples"]
    require(type(points) is list and len(points)<=MAX_POINTS,"样本数量超过限制")
    times = []
    for i,p in enumerate(points):
        _validate_point(p,i,times[-1] if times else -1)
        require(p.get("ios_sample")==points[0].get("ios_sample"),"不可混用 iOS 整屏和其他来源")
        if p.get("ios_sample") == 1:
            require(p.get("link") == points[0].get("link"), "同一 iOS 会话不可混用连接方式")
            if not meta["package"]:
                require(all(p.get(k) is None for k in TARGET_LIMITS), "iOS 应用资源读数缺少目标标识")
        times.append(p["t"])
    if meta["package"] != "":
        ios = (points[0].get("ios_sample") == 1 if points
               else meta["unit"].startswith("ios-"))
        if ios:
            require(valid_bundle_id(meta["package"]), "iOS 应用标识无效")
        else:
            check_package(meta["package"])
        require(meta["package"].lower() not in _DANGEROUS, "应用包名包含保留字段")
    marks = file["marks"]
    require(type(marks) is list and len(marks)<=MAX_MARKS,"标记数量超过限制")
    for mark in marks:
        require(type(mark) is dict and set(mark)=={"t","label"} and times
                and bounded(mark["t"],0,times[-1]), "场景标记时间无效")
        _text(mark["label"],80,False)
    view = _replay(points,marks,file["history"],file["cursor"],meta["interval"],verify_redo=True)
    if "ios_frames" in file:
        require(not meta["demo"] and points and points[0].get("ios_sample")==1 and
                not view["exclusions"] and not view["splice_count"] and not view["has_simulated"],
                "外部逐帧数据只能与原始 iOS 实测时间轴关联")
        presentations.validate(file["ios_frames"],points[-1]["t"])
    return view


def _digest(file):
    # A checksum detects truncation or accidental changes. Trust never follows from it.
    return hashlib.sha256(encode(file).encode("utf-8")).hexdigest()


def export_project(store, rid):
    with store.open() as con:
        con.execute("BEGIN")
        return export_snapshot(con, rid)


def export_snapshot(con, rid):
    run,state = _row(con,rid), _project(con,rid)
    require(run["stats"] is not None,"请先完成采集再导出工程")
    config = con.execute("SELECT profile, hardware FROM config WHERE run=?", (rid,)).fetchone()
    marks = [dict(row) for row in con.execute(
        "SELECT t,label FROM marks WHERE run=? ORDER BY t,id", (rid,))]
    version = _history_version(state["history"],state["cursor"])
    file = dict(format=FORMAT,version=version,run={k:run[k] for k in sorted(COLUMNS)},
                profile=json.loads(config[0]) if config else {},
                hardware=json.loads(config[1]) if config else {},
                marks=marks,samples=read_points(con,rid,raw=True),
                history=state["history"],cursor=state["cursor"],design=state["design"])
    attachment = presentations.load(con,rid)
    if attachment is not None:
        file.update(version=3,ios_frames=attachment)
    _validate(file)
    # Reuse the exact UTF-8 bytes for hashing and transport, including key order.
    encoded = encode(file).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest().encode("ascii")
    body = b"".join((memoryview(encoded)[:-1],b',"sha256":"',digest,b'"}'))
    _validate_budget(body)
    return body


def _pairs(pairs):
    result = {}
    for k,v in pairs:
        _key(k)
        require(k not in result, "工程 JSON 含重复字段")
        result[k] = v
    return result


def _number(raw):
    require(len(raw)<=32,"工程数值超长")
    n = float(raw) if "." in raw or "e" in raw.lower() else int(raw)
    require(math.isfinite(n),"工程含非法数值")
    return n


def _validate_budget(body):
    require(type(body) is bytes and 0<len(body)<=MAX_PROJECT,"工程文件为空或超过 128 MiB")
    # Bound container count and total elements before allocating Python objects.
    require(body.count(b",")<=MAX_COMMAS and body.count(b"{")<=300000 and body.count(b"[")<=1500000,
            "工程数据结构过大")


def _parse(body):
    _validate_budget(body)
    try:
        file = json.loads(body.decode("utf-8"), object_pairs_hook=_pairs, parse_float=_number,
                          parse_int=_number, parse_constant=_number)
        require(type(file) is dict, "请选择 .pulselab 工程文件")
        digest = file.pop("sha256",None)
        require(type(digest) is str and digest==_digest(file), "工程完整性校验失败")
        view = _validate(file)
    except (json.JSONDecodeError, UnicodeError, RecursionError, OverflowError, TypeError) as exc:
        raise ValueError("工程内容无法解析，文件可能损坏") from exc
    return file,view


def import_project(store, body):
    """Validate everything, then create a new finished session in one transaction."""
    file,view = _parse(body)
    run,points = file["run"],file["samples"]
    stats = summary(view,run["interval"],file["profile"])
    presentations.overlay(stats, file.get("ios_frames"), profile(file["profile"]))
    with store.open() as con:
        con.execute("BEGIN IMMEDIATE")
        rid = con.execute("INSERT INTO runs VALUES(NULL,?,?,?,?,?,?,?,?)",
                          (run["name"],run["model"],run["unit"],run["package"],run["started"],
                           run["interval"],run["demo"],encode(stats))).lastrowid
        if "ios_frames" in file:
            con.execute("INSERT INTO ios_frames VALUES (?,?)", (rid,encode(file["ios_frames"])))
        con.execute("INSERT INTO config VALUES(?,?,?)",(rid,encode(file["profile"]),encode(file["hardware"])))
        con.execute("INSERT INTO projects(run,history,cursor,design,imported) VALUES(?,?,?,?,1)",
                    (rid,encode(file["history"]),file["cursor"],encode(file["design"])))
        con.executemany("INSERT INTO marks(run,t,label) VALUES(?,?,?)",
                        ((rid,m["t"],m["label"]) for m in file["marks"]))
        con.executemany("INSERT INTO samples VALUES(?,?,?)",((rid,p["seq"],encode(p)) for p in points))
    return rid
