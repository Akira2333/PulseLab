"""In-memory exports. Fixed archive member names, never client-selected filenames."""
import base64
import csv
import io
import json
import zipfile
from .hardware import _valid_png
from .panel import review, match, nit


def safe(text):
    s=str(text).strip().replace('\n',' ').replace('\r',' ')
    return "'"+s if s[:1] in ('=','+','@','-') else s


def export(d):
    raw=d.get("runs")
    if not isinstance(raw,list) or not 1<=len(raw)<=4:
        raise ValueError("选择 1 至 4 份有效记录")
    runs=[review(r) for r in raw]
    target=nit(d.get("target"))
    apl=d.get("apl")
    if type(apl) is not int or not 1<=apl<=100:
        raise ValueError("请选择有效 APL")
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        def table(name,rows):
            doc=io.StringIO(newline='')
            csv.writer(doc).writerows(rows)
            z.writestr(name,doc.getvalue().encode('utf-8-sig'))
        result=[["model","apl_pct","target_nit","kind","system_W","black_W","delta_W","note","run_index","started","origin","window_pct","span_nit","alias"]]
        for i,r in enumerate(runs,1):
            m=match(r['stages'],apl,target)
            result.append([safe(r['model']),apl,target,m['kind'],m['system'],m['base'],m['value'],m['reason'],i,r['started'],
                          '|'.join(m.get('source',[])),'|'.join(map(str,m.get('levels',[]))),
                          '|'.join(map(str,m.get('span',[]))),safe(r['alias'])])
            z.writestr('run-%d.json'%i,json.dumps(r,ensure_ascii=False,indent=2).encode())
            writer=[["level_pct","apl_pct","t_s","elapsed_s","mA_raw","mV","W","battery_C","accepted"]]
            for j,p in enumerate(r['samples']):
                k,idx=divmod(j,r['count'])
                t=r['stages'][k] if k<len(r['stages']) else None
                keep=t is not None and t['value'] is not None and idx not in t['discarded']
                writer.append([p['level'],p['apl'],p['t'],p['clock'],p['current_raw_ma'],p['voltage_mv'],
                               p['power_w'],p['battery_c'],int(keep)])
            table('raw-%d.csv'%i,writer)
        table("comparison.csv",result)
        table("stages.csv",[["model","level_pct","apl_pct","nits","source","system_W","black_W","delta_W","kept","total","note","run_index","started","alias",
                              "nits_start","nits_end","nits_drift_pct"]]+
              [[safe(r["model"]),t['level'],t['apl'],t['nits'],t['source'],t['value'],t['base'],t['delta'],t['kept'],t['total'],t['note'],i,r['started'],safe(r['alias']),
                t.get('nits_start'),t.get('nits_end'),t.get('nits_drift_pct')]
               for i,r in enumerate(runs,1) for t in r['stages']])
        for key in ('curves','comparison'):
            data=base64.b64decode(d[key],validate=True)
            if len(data)>8*1024**2 or not _valid_png(data):
                raise ValueError('导出图无效')
            z.writestr(key+'.png',data)
        z.writestr('README.txt',('PulseLab APL 1 · ΔW 是整机功耗减同亮度设置下的前后黑场时间插值。'
            '中心 nit 限相同 APL。linear 表示相邻档内插，missing 表示不满足条件。'
            '原始 JSON 可在屏幕功耗页面重新载入。导入数据和仪表出处未做防篡改认证。').encode('utf-8-sig'))
    return base64.b64encode(out.getvalue()).decode('ascii')
