"""Black-bracketed fixed-code white windows, independent of performance sessions."""
import json
import re
import threading
import time
from . import display
from .display_curve import summarize_stage

SCHEMA = 'pulselab.apl/1'
PATTERN = 'srgb-white-center-black/1'
MARK = re.compile(r'PULSEWHITE level=(-?\d+) current=(-?\d+) active=([01]) apl=(\d+)')
MODES = ('later','manual','mk550t')
MAX_NIT_DRIFT_PCT = 5


def nit(value):
    if type(value) not in (float,int) or not 0 < value <= 100000 or round(value,5)<=0:
        raise ValueError('中心亮度必须大于 0 且不超过 100000 nit')
    return round(value,5)


def config(d):
    levels = d.get('levels')
    if not isinstance(levels,list) or not levels or len(levels)>10:
        raise ValueError('亮度档位数应为 1 至 10')
    if any(type(v) is not int or not 1<=v<=100 for v in levels) or levels!=sorted(set(levels)):
        raise ValueError('亮度需为 1 至 100 的递增整数')
    apls=d.get('apls')
    if (not isinstance(apls,list) or not 1<=len(apls)<=8 or
        any(type(v) is not int or not 1<=v<=100 for v in apls) or
        sorted(set(apls))!=apls or apls[-1]!=100):
        raise ValueError('白窗 APL 需递增，含 100%，最多 8 档。全黑基准自动加入')
    timing=display.settings(dict(d,levels=[1,100]))
    mode=d.get('meter','later')
    if mode not in MODES:
        raise ValueError('亮度来源无效')
    return dict(timing,levels=levels,apls=apls,pattern=PATTERN,meter=mode)


def plan(cfg):
    return [(level,apl) for level in cfg['levels'] for apl in [0]+cfg['apls']+[0]]


def _meter_nit(value):
    value = nit(value)
    if not .001 <= value <= 5000:
        raise ValueError('MK550T 读数超出仪器量程')
    return value


def stage(points, light=None):
    p=points[0]
    t=dict(level=p['level'],apl=p['apl'],mid=round((p['clock']+points[-1]['clock'])/2,4),
           nits=None,source='none',delta=None,base=None,drift=None,note='',**summarize_stage(points))
    if light and t['apl']:
        source=light.get('source')
        if source == 'mk550t' and ('nits_start' in light or 'nits_end' in light):
            first = _meter_nit(light.get('nits_start'))
            last = _meter_nit(light.get('nits_end'))
            t.update(nits=round((first + last) / 2, 5), source=source, nits_start=first, nits_end=last,
                     nits_drift_pct=round(100 * (last - first) / first, 5))
        elif source in ('manual', 'mk550t'):
            # Earlier archives recorded a single exposure without endpoints.
            read = _meter_nit if source == 'mk550t' else nit
            t.update(nits=read(light.get('nits')), source=source)
        if light.get('meter_error'):
            t['meter_error']=str(light['meter_error'])[:160]
    return t


def calculate(stages, width):
    """Interpolate idle drift in time only for complete, stable brackets."""
    for k in range(0,len(stages),width):
        group=stages[k:k+width]
        a,b=group[0],group[-1]
        for j,t in enumerate(group):
            t.update(delta=None,base=None,drift=None)
            if t['value'] is None:
                t['note']=t['reason']
            elif not t['apl']:
                t['note']='前黑基准' if j==0 else '后黑校验'
            elif t.get('meter_error'):
                t['note']='亮度复测失败，请重测'
            elif abs(t.get('nits_drift_pct', 0)) > MAX_NIT_DRIFT_PCT:
                t['note']='首尾亮度变化超过 5%，请重测'
            elif len(group)<width:
                t['note']='等待后黑校验'
            elif a['value'] is None or b['value'] is None:
                t['note']='黑场未通过，无有效差值'
            else:
                # Stage power is stored to 10 µW. Compare in the same fixed
                # units so an exact boundary remains inclusive at any baseline.
                first, last = (round(row['value'] * 100000) for row in (a, b))
                drift = t['drift'] = (last - first) / 100000
                if abs(last - first) * 100 > max(12000 * 100, 15 * min(first, last)):
                    t['note']='黑场漂移过大，请重测'
                    continue
                f=(t['mid']-a['mid'])/(b['mid']-a['mid'])
                t['base']=round(a['value']+drift*f,5)
                t['delta']=round(t['value']-t['base'],5)
                t['note']='低于基线，检查噪声' if t['delta']<0 else '通过'
    return stages


def review(d):
    if (d.get('schema')!=SCHEMA or d.get('active') is not False or d.get('pattern')!=PATTERN
            or not isinstance(d.get('model'),str) or not 1<=len(d['model'].strip())<=128
            or type(d.get('started')) not in (int,float) or not 0<d['started']<1e11):
        raise ValueError('仅支持已停止的 APL 归档')
    cfg=config(d)
    alias=d.get('alias','')
    if not isinstance(alias,str) or len(alias)>48 or any(not v.isprintable() for v in alias):
        raise ValueError('报告别名应在 48 个可打印字符以内')
    meter_id=d.get('meter_id')
    if meter_id is not None and (not isinstance(meter_id,str) or not re.fullmatch(r'mk-[a-f0-9]{16}',meter_id)):
        raise ValueError('仪器标识无效')
    expected=plan(cfg)
    raw=d.get('samples')
    prior=d.get('stages')
    count=cfg['count']
    if (not isinstance(raw,list) or not 0<len(raw)<=len(expected)*count or
            not isinstance(prior,list) or len(prior)>len(expected)):
        raise ValueError('档案中没有有效样本')
    stages,clean=[],[]
    last=0
    for i in range(0,len(raw),count):
        seq=i//count
        level,apl=expected[seq]
        block=raw[i:i+count]
        if any(not isinstance(p,dict) or p.get('level')!=level or p.get('apl')!=apl
               or type(p.get('apl')) is not int or type(p.get('level')) is not int for p in block):
            raise ValueError('测试图案和采样顺序不符')
        rows=[display.validate_point(p,level,cfg["warm"]) for p in block]
        for p,q in zip(block,rows):
            stamp=p.get('clock')
            if type(stamp) not in (float,int) or not last<stamp<=20000 or abs(
                    (stamp-p['t'])-(block[0]['clock']-block[0]['t']))>.02:
                raise ValueError('原始单调时钟不连续或错误')
            last=stamp
            q.update(level=level,apl=apl,clock=stamp)
        clean.extend(rows)
        if len(rows)==count:
            light=prior[seq] if seq<len(prior) else None
            if light and (not isinstance(light,dict) or light.get('level')!=level or light.get('apl')!=apl):
                raise ValueError('亮度测点与图案不符')
            if light and light.get('source')=='mk550t' and (not meter_id or cfg['meter']!='mk550t'):
                raise ValueError('自动读数缺少配对的光谱仪来源')
            stages.append(stage(rows,light))
    return dict(schema=SCHEMA,active=False,started=d['started'],model=d['model'],alias=alias.strip(),samples=clean,meter_id=meter_id,
                phase='已重算' if len(stages)==len(expected) else '未完成 · 仅重算完整档位',
                stages=calculate(stages,len(cfg['apls'])+2),**cfg)


class PanelSweep(display.Sweep):
    """Can still operate the v1 white-only workflow for old automation clients."""
    def start(self,serial,model,options):
        if 'apls' not in options:
            return super().start(serial,model,options)
        cfg=config(options)
        with self.lock:
            if self.serial:
                raise ValueError('请先结束当前屏幕测试')
            self.serial=serial
            self.cancel.clear()
            self.light_ready=threading.Event()
            self.light=None
            self.info=dict(schema=SCHEMA,active=True,model=model,started=time.time(),
                           phase='核对供电',stages=[],samples=[],**cfg)
            self.thread=threading.Thread(target=self.loop,daemon=True)
            self.thread.start()
        return True

    def submit(self,d):
        with self.lock:
            if (not self.info.get('waiting') or d.get('step')!=self.info['step']
                    or d.get('started')!=self.info['started'] or self.light_ready.is_set()):
                raise ValueError('图案已经切换，请核对档位')
            self.light=None if d.get('skip') is True else dict(nits=nit(d.get('nits')),source='manual')
            self.light_ready.set()
        return True

    def show(self,level,apl):
        msg=self.adb.shell(self.serial,'am start -W -n %s --ei level %d --ei apl %d'%
                           (self.component,level,apl),timeout=7)
        if any(x in msg for x in ('Exception','Error','Permission Denial','does not exist')):
            raise ValueError('手机不能开启测试图案，请更新配套 APK')

    def point(self,level,apl):
        text=self.adb.shell(self.serial,self.read_command,timeout=5)
        matches=MARK.findall(text)
        if len(matches)!=1 or int(matches[0][3])!=apl:
            raise ValueError('图案不符、已退出或手机端版本过旧')
        return dict(display.reading(text,level),level=level,apl=apl)

    def illuminate(self,device,level,apl,start):
        if not apl or self.info['meter']=='later':
            return None
        self.point(level,apl)
        if device:
            self.update(phase='MK550T 自动曝光')
            y=_meter_nit(device.measure())
            self.point(level,apl)
            return dict(nits=y,source='mk550t')
        self.light=None
        self.light_ready.clear()
        self.update(phase='输入中心白窗实测 nit',waiting=True)
        try:
            expiry=start+max(35,72-self.info['count'])
            while not self.cancel.is_set() and not self.light_ready.wait(.25):
                if time.monotonic()>expiry:
                    raise ValueError('亮度输入等待超时，已退出测试')
            return self.light
        finally:
            self.update(waiting=False)

    def _finish_stage(self, points, light):
        completed = stage(points, light)
        with self.lock:
            self.info['stages'].append(completed)
            self.info['nits'] = completed['nits']
            calculate(self.info['stages'], len(self.info['apls']) + 2)

    def loop(self):
        info=self.info
        if info['schema']!=SCHEMA:
            return super().loop()
        device=None
        opened=False
        origin=time.monotonic()
        try:
            display.battery(self.adb.shell(self.serial,'dumpsys battery'))
            if info['meter']=='mk550t':
                from .meter import Meter
                device=Meter()
                self.update(phase='连接 MK550T')
                status=device.status()
                if not status['available']:
                    raise ValueError(status['message'])
                self.update(meter_id=status.get('serial'))
            for seq,(level,apl) in enumerate(plan(info)):
                if self.cancel.is_set():break
                self.update(phase='图案预热',level=level,apl=apl,step=seq+1,index=0,watts=None,nits=None)
                opened=True
                self.show(level,apl)
                start=time.monotonic()
                if self.cancel.wait(info['warm']):break
                light=self.illuminate(device,level,apl,start)
                if self.cancel.is_set():break
                self.update(nits=light['nits'] if light else None)
                points=[]
                for i in range(info['count']):
                    if self.cancel.is_set():break
                    tick=time.monotonic()
                    if tick-start>80:raise ValueError('单图案超时，请缩短预热或采样时长')
                    p=self.point(level,apl)
                    now=time.monotonic()
                    p.update(t=round(now-start,3),clock=round(now-origin,3))
                    points.append(p)
                    with self.lock:
                        info['samples'].append(p)
                        self.update(index=i+1,watts=p['power_w'],phase='采集中')
                    if i>=3 and not any(q['power_w'] for q in points):
                        raise ValueError('缺少有效电池电流或电压')
                    if i+1<info['count']:
                        self.cancel.wait(max(.02,tick+1-time.monotonic()))
                if len(points)!=info['count']:break
                if device and apl:
                    if self.cancel.is_set():
                        break
                    try:
                        tail = self.illuminate(device, level, apl, start)
                        light.update(nits_start=light['nits'], nits_end=tail['nits'])
                    except Exception as exc:
                        # Preserve the first reading and raw power even on disconnect.
                        light['meter_error'] = str(exc)[:160] or '光谱仪复测失败'
                        self._finish_stage(points, light)
                        raise
                self._finish_stage(points, light)
            self.update(phase='已停止' if self.cancel.is_set() else '测试结束')
        except Exception as exc:
            self.update(phase='测试中断',error=str(exc)[:240])
        finally:
            if opened:
                try:self.set_level(-1)
                except Exception:self.update(recovery='无法确认窗口关闭，请轻点屏幕退出')
            if device:
                try:device.close()
                except Exception:pass
            with self.lock:
                info.update(active=False,waiting=False,finished=time.time())
                if info['samples']:
                    try:
                        folder=self.home/'display'
                        folder.mkdir(exist_ok=True)
                        path=folder/('apl-%d.json'%int(info['started']*1000))
                        path.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf8')
                        info['archive']=str(path)
                    except OSError:self.update(archive_error='归档失败，请手动导出')
                self.serial=None

def match(stages,apl,target):
    """Interpolate watts only between adjacent, measured, monotonic white-window points."""
    def missing(why):
        return dict(value=None,system=None,base=None,kind='missing',reason=why,levels=[])
    if type(apl) is not int or not 1<=apl<=100:
        return missing('请选择有效的白窗 APL')
    try: target=nit(target)
    except ValueError:return missing('请输入实测亮度范围内的目标 nit')
    rows=[s for s in stages if s['apl']==apl]
    if not rows:return missing('没有该 APL 的测点')
    def usable(t):
        return all(type(t.get(k)) in (int,float) and 0<=t[k]<1e6 for k in ('value','delta','base','nits')) and t['nits']>0
    known=[s['nits'] for s in rows if s.get('nits') is not None]
    if not known:return missing('请先录入实测 nit')
    if any(b<=a for a,b in zip(known,known[1:])):
        return missing('实测亮度重复或倒序，请复核')
    def output(a,b,k,kind):
        def interp(key):
            return round((1-k)*a[key]+k*b[key],5)
        return dict(value=interp('delta'),system=interp('value'),base=interp('base'),
                    kind=kind,reason='实测点' if kind=='exact' else '相邻两档线性内插',
                    levels=[a['level']] if kind=='exact' else [a['level'],b['level']],
                    span=[a['nits'],b['nits']],source=sorted({t.get('source','manual') for t in (a,b)}))
    for t in rows:
        if t.get('nits')==target:
            return output(t,t,0,'exact') if usable(t) else missing('此档未通过差分校验')
    if not known[0]<target<known[-1]:
        return missing('超出实测范围，不外推')
    for a,b in zip(rows,rows[1:]):
        if usable(a) and usable(b) and a['nits']<target<b['nits']:
            return output(a,b,(target-a['nits'])/(b['nits']-a['nits']),'linear')
    return missing('相邻档位缺测或未通过，禁止跨档估算')


def comparison(d):
    raw=d.get('runs')
    if not isinstance(raw,list) or not 1<=len(raw)<=4:
        raise ValueError('请选择 1 至 4 份 APL 测试记录')
    return [match(review(r)['stages'],d.get('apl'),d.get('target')) for r in raw]
