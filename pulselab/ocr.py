"""Optional, offline Windows and macOS OCR. Images are passed via stdin only."""
import base64
import binascii
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import threading
import unicodedata

from .hardware import _valid_png

_LOCK = threading.BoundedSemaphore(1)
# This script is fixed. No project content, OCR text or file name is passed in a command.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1
} | Select-Object -First 1
function Resolve-WinOperation($AsyncOperation,[Type]$ResultClass) {
    $job = $method.MakeGenericMethod($ResultClass).Invoke($null,@($AsyncOperation))
    $job.GetAwaiter().GetResult()
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) {exit 2}
$stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer = [Windows.Storage.Streams.DataWriter]::new($stream)
$writer.WriteBytes([Convert]::FromBase64String([Console]::In.ReadToEnd()))
$null = Resolve-WinOperation ($writer.StoreAsync()) ([UInt32])
$null = $writer.DetachStream()
$stream.Seek(0)
$decoder = Resolve-WinOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Resolve-WinOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Resolve-WinOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @($result.Lines | ForEach-Object {$_.Text} | Select-Object -First 80)
[Console]::Write((ConvertTo-Json -InputObject $lines -Compress))
"""


def temperatures(lines):
    values=[]
    for line in lines[:80]:
        text=unicodedata.normalize("NFKC",line[:160]).replace("−","-").replace("。",".")
        text=re.sub(r"(?<=\d)\s*[.,]\s*(?=\d)",".",text)
        text=re.sub(r"[-﹣]\s+(?=\d)","-",text)
        if re.search(r"(?:°|\d)\s*F\b|华氏",text,re.I):
            continue
        text=re.sub(r"\d{1,4}(?:\s*[:/\-]\s*\d{1,2}){1,2}\b"," ",text)
        # A faint decimal point on a thermal legend can be OCR'd as a space.
        # Offer a labelled hypothesis only for common thermal labels and a final
        # isolated tenths digit. Preserve the recognizer's text for verification.
        gap = re.search(r"(?<![.\d])(-?\d{2})\s+(\d)\s*(?:°?\s*C)?\s*$",text,re.I)
        if gap and re.search(r"最\s*[高低]|中\s*心|温\s*度|\b(?:max|min|center)\b",text,re.I):
            values.append(dict(value=float(gap[1]+"."+gap[2]),line="小数点待确认 · "+text[:44]))
            continue
        for item in re.finditer(r"(?<![\d.\-])(-?\d{1,3}(?:\.\d{1,2})?)(?![\d.])",text):
            x=float(item[1])
            if -50<=x<=150 and not any(v["value"]==x for v in values):
                values.append(dict(value=x, line=text[:60]))
    return values[:20]


def read_temperatures(data):
    encoded=data.get("png")
    if not isinstance(encoded,str) or len(encoded)>10*1024*1024:
        raise ValueError("请提供本地 PNG 图像")
    try:
        image=base64.b64decode(encoded,validate=True)
    except (binascii.Error,ValueError):
        raise ValueError("图像编码损坏") from None
    if not _valid_png(image) or max(struct.unpack_from(">II",image,16))>2400:
        raise ValueError("图像尺寸或内容无效")
    if not _LOCK.acquire(blocking=False):
        raise ValueError("上一次温度识别尚未完成")
    try:
        if sys.platform == "darwin":
            helper = (Path(sys.executable).parent / "PulseLab-OCR" if getattr(sys, "frozen", False)
                      else Path(__file__).resolve().parents[1] / "build" / "PulseLab-OCR")
            result = subprocess.run([str(helper)], input=image, capture_output=True, timeout=18)
            if result.returncode:
                raise ValueError("Vision 识别失败，请手动填写温度")
            return temperatures(json.loads(result.stdout.decode("utf-8")))
        path=Path(os.getenv("SystemRoot",r"C:\Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
        result=subprocess.run([str(path),"-NoLogo","-NonInteractive","-NoProfile","-Command",_SCRIPT],
                              input=encoded.encode("ascii"),capture_output=True,timeout=18,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode:
            raise ValueError("系统 OCR 不可用，请检查 Windows 语言包或手工录入温度")
        return temperatures(json.loads(result.stdout.decode("utf-8-sig")))
    except (OSError,subprocess.TimeoutExpired,UnicodeError,json.JSONDecodeError):
        raise ValueError("系统 OCR 暂不可用，请手动填写") from None
    finally:
        _LOCK.release()
