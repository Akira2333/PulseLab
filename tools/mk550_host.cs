// PulseLab's short-lived x86 helper. The vendor DLLs stay in the existing CalWoman install.
// Each invocation enumerates afresh. "list" never opens a probe. "probe" never starts exposure.
using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Globalization;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Runtime.InteropServices;

internal static class Mk550Host {
    const string Dll="mkusb.dll";
    const CallingConvention C=CallingConvention.Cdecl;
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool SetDefaultDllDirectories(uint flags);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] static extern IntPtr LoadLibraryEx(string path,IntPtr file,uint flags);
    [DllImport("kernel32.dll")] static extern uint SetErrorMode(uint mode);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_Init(int mode,int timeout);
    [DllImport(Dll, CallingConvention=C)] static extern void mk_Close();
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_SpDevScan();
    [DllImport(Dll, CallingConvention=C)] static extern int mk_GetDeviceCnt();
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_FindFirst(StringBuilder name);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_FindNext(StringBuilder name);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_FindClose();
    [DllImport(Dll, CallingConvention=C)] static extern int mk_GetOptSnByName(string name,StringBuilder serial);
    [DllImport(Dll, CallingConvention=C)] static extern int mk_OpenSpDev_OptSn(string serial);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_CloseSpDev(int id);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_GetOptSn(int id,StringBuilder serial);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_Info_Get(int id,int key,StringBuilder data);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_Msr_Capture(int id,ushort autoExposure,ushort milliseconds);
    [DllImport(Dll, CallingConvention=C)] static extern byte mk_GetData(int id,int channel,ref float result);

    class Failure : Exception { internal Failure(string code) : base(code) {} }
    static string Alias(string serial) {
        using(var sha=SHA256.Create()) {
            byte[] digest=sha.ComputeHash(Encoding.UTF8.GetBytes("PulseLab:MK550T:"+serial));
            return "mk-"+BitConverter.ToString(digest,0,8).Replace("-","").ToLowerInvariant();
        }
    }
    static Dictionary<string,string> Find() {
        var ports=new Dictionary<string,string>();
        // With this SDK revision a zero scan return can coexist with one valid device.
        // Require a coherent count, a filled enumeration buffer and unique optical IDs.
        int scan=mk_SpDevScan();
        int count=mk_GetDeviceCnt();
        if(count<0 || count>64) throw new Failure("count");
        if(count==0) return ports;
        var name=new StringBuilder(1024);
        try {
            for(int i=0;i<count;i++) {
                name.Clear();
                int found=i==0 ? mk_FindFirst(name) : mk_FindNext(name);
                if(found!=1 || name.Length==0) throw new Failure("scan-"+scan);
                var sn=new StringBuilder(1024);
                int result=mk_GetOptSnByName(name.ToString(),sn);
                var serial=sn.ToString().Trim();
                if(!Regex.IsMatch(serial,@"^[A-Za-z0-9._-]{1,96}$")) throw new Failure("serial-"+result);
                var alias=Alias(serial);
                if(ports.ContainsKey(alias)) throw new Failure("duplicate");
                ports.Add(alias,serial);
            }
        } finally { mk_FindClose(); }
        return ports;
    }
    static void Verify(int id,string expected) {
        var sn=new StringBuilder(1024);
        var model=new StringBuilder(1024);
        int mi=mk_Info_Get(id,4097,model),si=mk_GetOptSn(id,sn);
        if(sn.ToString().Trim()!=expected) throw new Failure("changed-"+si);
        string product=model.ToString().Replace("-","").Replace(" ","").ToUpperInvariant();
        if(!Regex.IsMatch(product,@"^(?:UPRTEK)?MK550T$")) throw new Failure("model-"+mi);
    }
    static float Value(int id,int channel) {
        float value=float.NaN;
        int rc=mk_GetData(id,channel,ref value);
        if(rc!=1 || float.IsNaN(value) || float.IsInfinity(value))
            throw new Failure("channel-"+channel+"-"+rc);
        return value;
    }
    static void Execute(string[] args) {
        var ports=Find();
        if(args[1]=="list") {
            foreach(var key in ports.Keys) Console.WriteLine("PORT\t"+key);
            return;
        }
        string alias=args[2],serial;
        if(!ports.TryGetValue(alias,out serial)) throw new Failure("offline");
        int id=mk_OpenSpDev_OptSn(serial);
        if(id<0) throw new Failure("open");
        try {
            Verify(id,serial);
            if(args[1]=="probe") {
                Console.WriteLine("MODEL\t"+alias+"\tMK550T");
                return;
            }
            int rc=mk_Msr_Capture(id,1,300);
            if(rc!=1) throw new Failure("capture-"+rc);
            float x=Value(id,3), y=Value(id,4), z=Value(id,5);
            Verify(id,serial);
            Console.WriteLine(String.Format(CultureInfo.InvariantCulture,
                "XYZ\t{0}\tMK550T\t{1:R}\t{2:R}\t{3:R}",alias,x,y,z));
        } finally { mk_CloseSpDev(id); }
    }
    static int Main(string[] args) {
        SetErrorMode(0x8003);
        try {
            if(!((args.Length==2 && args[1]=="list") ||
                (args.Length==3 && (args[1]=="read" || args[1]=="probe") && Regex.IsMatch(args[2],@"^mk-[a-f0-9]{16}$"))))
                throw new Failure("arguments");
            if(!SetDefaultDllDirectories(0x800) ||
                LoadLibraryEx(Path.Combine(Path.GetFullPath(args[0]),Dll),IntPtr.Zero,0x900)==IntPtr.Zero)
                throw new Failure("library");
            if(mk_Init(0,300)!=1) throw new Failure("init");
            try { Execute(args); }
            finally { mk_Close(); }
            return 0;
        } catch(Failure err) { Console.Error.WriteLine(err.Message); }
          catch(Exception) { Console.Error.WriteLine("native"); }
        return 1;
    }
}
