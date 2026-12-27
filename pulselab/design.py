"""Portable report design, image and thermal measurement validation."""
import base64
import binascii
import json
import math
import re
import struct
from functools import lru_cache

from .analysis import bounded, numeric
from .hardware import _valid_png

MAX_DESIGN = 12 * 1024 * 1024


def require(valid, message):
    if not valid:
        raise ValueError(message)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",",":"))


def _pixels(width,height):
    return 0 < width*height <= 32000000 and max(width,height)<=16384


def _jpeg(blob):
    if not blob.startswith(b"\xff\xd8") or not blob.endswith(b"\xff\xd9"):
        return False
    pos, size_ok = 2, False
    while pos+4 < len(blob):
        if blob[pos]!=255:
            return False
        marker = blob[pos+1]
        if marker==255:
            pos += 1
            continue
        size = int.from_bytes(blob[pos+2:pos+4],"big")
        if size<2 or pos+2+size > len(blob)-2:
            return False
        if marker in (192,193,194):
            if size<11 or size_ok:
                return False
            size_ok = _pixels(*struct.unpack_from(">HH",blob,pos+5))
            if not size_ok:
                return False
        if marker==218:
            return size_ok and size>=8 and pos+2+size < len(blob)-2
        pos += 2+size
    return False


def _webp(blob):
    if (not blob.startswith(b"RIFF") or blob[8:12]!=b"WEBP"
            or int.from_bytes(blob[4:8],"little")+8!=len(blob)):
        return False
    pos, image = 12, False
    while pos+8<=len(blob):
        kind,size = struct.unpack_from("<4sI",blob,pos)
        pos += 8
        if pos+size>len(blob) or kind in (b"ANIM",b"ANMF"):
            return False
        if kind==b"VP8X":
            if (size!=10 or blob[pos]&2 or not _pixels(
                    int.from_bytes(blob[pos+4:pos+7],"little")+1,
                    int.from_bytes(blob[pos+7:pos+10],"little")+1)):
                return False
        if kind in (b"VP8L",b"VP8 "):
            if image:
                return False
            if kind==b"VP8L":
                if size<5 or blob[pos]!=47:
                    return False
                bits = int.from_bytes(blob[pos+1:pos+5],"little")
                image = _pixels((bits & 16383)+1, ((bits>>14) & 16383)+1)
            else:
                if size<10 or blob[pos+3:pos+6]!=b"\x9d\x01\x2a":
                    return False
                w,h = struct.unpack_from("<HH",blob,pos+6)
                image = _pixels(w&16383,h&16383)
            if not image:
                return False
        pos += size+(size%2)
    return image and pos==len(blob)


def _image(value):
    require(len(value)<=MAX_DESIGN, "设计和图片合计不得超过 12 MiB")
    prefix,_,body = value.partition(",")
    verify = {"data:image/png;base64":_valid_png, "data:image/jpeg;base64":_jpeg,
              "data:image/webp;base64":_webp}.get(prefix)
    require(verify and body, "只支持内嵌 PNG、JPEG 和 WebP 图片")
    try:
        binary = base64.b64decode(body,validate=True)
    except (ValueError,binascii.Error):
        raise ValueError("图片编码无效") from None
    require(verify(binary), "图片格式或像素尺寸无效")


_UNSAFE = re.compile(r"[\x00-\x1f\x7f]|<\s*/?\s*(?:script|svg|iframe|html|object|img)\b|"
                     r"(?:javascript|vbscript|file|data):|https?://", re.I)
_KEY = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}\Z")
_DANGEROUS = {"__proto__","prototype","constructor","__class__","tostring","valueof"}


@lru_cache(maxsize=1024)
def _key(name):
    require(isinstance(name,str) and _KEY.fullmatch(name) and name.lower() not in _DANGEROUS,
            "工程字段名无效")


def _text(value, limit=1024, allow_empty=True):
    require(isinstance(value,str) and len(value)<=limit and (allow_empty or value.strip())
            and not _UNSAFE.search(value), "工程文本包含不支持的内容或超出长度限制")
    return value



def _coordinates(point, extra=()):
    require(isinstance(point,dict) and set(point)=={"x","y"} | set(extra) and
            bounded(point["x"],0,1) and bounded(point["y"],0,1), "热图点位无效")


def _rectangle(region):
    _coordinates(region,("w","h"))
    for axis,key in (("x","w"),("y","h")):
        length = region[key]
        require(numeric(length) and 0 < length and region[axis]+length<=1.000001, "热图选区无效")


def _inside(region, point):
    return (region is None or
            (region["x"] <= point["x"] <= region["x"]+region["w"] and
             region["y"] <= point["y"] <= region["y"]+region["h"]))


def _close(a,b):
    return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-7)


def _grid_axis(selected, extent, slots):
    """Per-axis grid cell and squared distance, matching thermal.js aggregate()."""
    result = [None]*len(selected)
    i = 0
    for index,inside in enumerate(selected):
        if inside:
            slot = math.floor((i+.5)*slots/extent)
            delta = i+.5-(slot+.5)*extent/slots
            result[index] = (slot,delta*delta)
            i += 1
    return result


def _matrix(side):
    """Check all little-endian float32 cells, then reproduce ROI aggregates."""
    matrix = side.get("matrix")
    require(type(matrix) is dict and set(matrix)=={"width","height","data"}, "热矩阵字段无效")
    w,h,data = matrix["width"],matrix["height"],matrix["data"]
    require(type(w) is int and type(h) is int and 2<=w<=1024 and 2<=h<=1024 and w*h<=327680,
            "热矩阵宽高应在 2 到 1024 之间，且不超过 327680 个单元")
    require(type(data) is str and len(data)==4*((4*w*h+2)//3), "热矩阵长度无效")
    try:
        blob = base64.b64decode(data,validate=True)
    except (ValueError,binascii.Error):
        raise ValueError("热矩阵编码无效") from None
    require(len(blob)==4*w*h, "热矩阵数据与尺寸不符")
    region = side["roi"]
    xs,ys = [(x+.5)/w for x in range(w)], [(y+.5)/h for y in range(h)]
    cols = [region["x"]<=x<=region["x"]+region["w"] for x in xs]
    rows = [region["y"]<=y<=region["y"]+region["h"] for y in ys]
    analysis = side["analysis"]
    width,height = sum(cols),sum(rows)
    require(analysis["total"]==width*height, "热矩阵选区与总单元数不符")
    nx,ny = min(width,7 if width>=height else 5), min(height,5 if width>=height else 7)
    gx,gy = _grid_axis(cols,width,nx), _grid_axis(rows,height,ny)
    grid = [None]*(nx*ny)
    count, total, peak, index = 0, 0., -math.inf, 0
    for i,(temp,) in enumerate(struct.iter_unpack("<f",blob)):
        if math.isnan(temp):
            continue
        require(-273.15<=temp<=1200, "热矩阵有超范围温度")
        if rows[i//w] and cols[i%w]:
            total += temp
            count += 1
            if temp>peak:
                peak,index = temp,i
            cx,dx = gx[i%w]
            cy,dy = gy[i//w]
            slot = cx+cy*nx
            if grid[slot] is None or dx+dy<grid[slot][0]:
                grid[slot] = dx+dy,temp
    require(count==analysis["valid"] and _close(peak,side["max"]) and
            _close(total/count,side["avg"]), "热矩阵有效数量、最高温或平均温度不符")
    require(_close(side["hotspot"]["x"],xs[index%w]) and _close(side["hotspot"]["y"],ys[index//w]),
            "热矩阵最高点与原始数据不符")
    selected = [cell[1] for cell in grid if cell]
    require(analysis["gridCount"]==len(selected) and
            _close(sum(selected)/len(selected),analysis["gridAvg"]), "测温网格与热矩阵不符")


def _calibration(side):
    calibration = side.get("calibration")
    require(type(calibration) is dict and set(calibration)-{"masks"}=={"hot","cold","hotTemp","coldTemp"},
            "温标校准字段无效")
    hot,cold = calibration["hot"],calibration["cold"]
    _coordinates(hot)
    _coordinates(cold)
    hi,lo = calibration["hotTemp"],calibration["coldTemp"]
    require(hot!=cold and bounded(hi,-273.15,1200) and bounded(lo,-273.15,1200) and hi>lo,
            "温标校准位置或读数无效")
    masks = calibration.get("masks",[])
    require(type(masks) is list and len(masks)<=8, "最多支持 8 个热图屏蔽区域")
    for mask in masks:
        _rectangle(mask)
        require(not _inside(mask,side["hotspot"]), "最高点位于热图屏蔽区域内")
    require(lo-1e-7<=side["avg"] and side["max"]<=hi+1e-7 and
            lo-1e-7<=side["analysis"]["gridAvg"], "热图分析值超出温标区间")


def _automatic(side, mode):
    require(side.get("image") and side.get("roi") and side.get("hotspot")
            and side.get("max") is not None and side.get("avg") is not None
            and side.get("estimated") is (mode=="scale"), "自动热分析缺少图片、选区或读数")
    require(not side.get("points") and side.get("manualMax") is None and side.get("manualAvg") is None,
            "自动热分析不能混用手动测温点和手填读数")
    info = side.get("analysis")
    require(type(info) is dict and set(info)=={
        "valid","total","coverage","gridCount","gridAvg","warning"}, "热分析统计字段无效")
    valid,total,grid = info["valid"],info["total"],info["gridCount"]
    require(type(valid) is int and type(total) is int and 1<=valid<=total<=32000000 and
            bounded(info["coverage"],0,100) and _close(info["coverage"],100*valid/total),
            "热分析有效单元数或覆盖率无效")
    require(type(grid) is int and 1<=grid<=min(35,valid) and
            bounded(info["gridAvg"],-273.15,side["max"]+1e-7), "网格测温数量或平均温度无效")
    _text(info["warning"],200)
    if mode=="matrix":
        require(side.get("calibration") is None, "热矩阵不可混用温标校准")
        _matrix(side)
    else:
        require(side.get("matrix") is None, "温标校准不可混用热矩阵")
        _calibration(side)


def _thermal(side):
    if side is None:
        return
    require(isinstance(side,dict) and set(side)<={
        "image","max","avg","hotspot","method","estimated","roi","points","manualMax","manualAvg",
        "mode","matrix","calibration","analysis"
    },"热分析字段无效")
    if side.get("image"):
        require(type(side["image"]) is str, "热图应为内嵌图片")
        _image(side["image"])
    else:
        require(side.get("image") in (None,""), "热图字段无效")
    if "method" in side:
        _text(side["method"],128)
    require(type(side.get("estimated",False)) is bool,"热分析估算标记错误")
    for k in ("max","avg","manualMax","manualAvg"):
        require(side.get(k) is None or bounded(side[k],-273.15,1200), "温度读数无效")
    region = side.get("roi")
    if region is not None:
        _rectangle(region)
    if side.get("hotspot") is not None:
        _coordinates(side["hotspot"])
        require(_inside(region,side["hotspot"]), "最高点在热图选区外")
    points = side.get("points",[])
    require(isinstance(points,list) and len(points)<=64,"热图最多支持 64 个点")
    for point in points:
        _coordinates(point,("temp",))
        require(bounded(point["temp"],-273.15,1200),"测温点读数无效")
    for field in ("max","avg"):
        manual = side.get("manual"+field.title())
        if manual is not None and side.get(field) is not None:
            require(manual==side[field], "手填温度与显示值不一致")
    peak = side.get("max") if side.get("max") is not None else side.get("manualMax")
    mean = side.get("avg") if side.get("avg") is not None else side.get("manualAvg")
    if peak is not None:
        require(mean is None or mean<=peak+1e-8, "最高温度不能低于平均温度")
        require(all(p["temp"]<=peak for p in points if _inside(region,p)), "最高温度低于选区内测温点")
    mode = side.get("mode","manual")
    require(mode in ("manual","scale","matrix"), "热分析模式无效")
    if mode=="manual":
        require(all(side.get(k) is None for k in ("matrix","calibration","analysis")),
                "手动模式不可混用自动热分析数据")
        active = [p["temp"] for p in points if _inside(region,p)]
        if active and "manualAvg" in side and side["manualAvg"] is None and mean is not None:
            require(_close(mean,sum(active)/len(active)), "采样点平均温度不符")
        if active and "manualMax" in side and side["manualMax"] is None and peak is not None:
            require(_close(peak,max(active)), "采样点最高温度不符")
    else:
        _automatic(side,mode)


def validate_design(design):
    require(type(design) is dict and len(design)<=96,"设计应为对象")
    for key,value in design.items():
        _key(key)
        if key in ("front","back"):
            _thermal(value)
        elif key in ("icon","device") and value:
            require(isinstance(value,str),"图片应为内嵌数据")
            _image(value)
        else:
            _text(value,2048)
    require(len(encode(design).encode())<=MAX_DESIGN,"设计和图片合计不得超过 12 MiB")
