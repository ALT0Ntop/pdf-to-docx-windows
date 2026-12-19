using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

internal static class OwnedChildJob
{
    const uint CREATE_SUSPENDED = 4;
    const uint CREATE_NO_WINDOW = 0x08000000;
    const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000;
    const uint WAIT_OBJECT_0 = 0, WAIT_TIMEOUT = 258;
    const int JobObjectBasicAccountingInformation = 1, JobObjectExtendedLimitInformation = 9;

    [StructLayout(LayoutKind.Sequential)] struct Basic
    {
        public long ProcessUserTime, JobUserTime;
        public uint Flags;
        public UIntPtr MinWorkingSet, MaxWorkingSet;
        public uint ActiveProcesses;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }
    [StructLayout(LayoutKind.Sequential)] struct Io
    {
        public ulong ReadOperations, WriteOperations, OtherOperations, ReadBytes, WriteBytes, OtherBytes;
    }
    [StructLayout(LayoutKind.Sequential)] struct Extended
    {
        public Basic Basic;
        public Io Io;
        public UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
    }
    [StructLayout(LayoutKind.Sequential)] struct Accounting
    {
        public long TotalUser, TotalKernel, PeriodUser, PeriodKernel;
        public uint Faults, TotalProcesses, ActiveProcesses, TerminatedProcesses;
    }
    [StructLayout(LayoutKind.Sequential)] struct Startup
    {
        public uint Cb;
        public IntPtr Reserved, Desktop, Title;
        public uint X,Y,XSize,YSize,XChars,YChars,Fill,Flags;
        public ushort Show, Reserved2;
        public IntPtr Buffer, In, Out, Error;
    }
    [StructLayout(LayoutKind.Sequential)] struct ProcessInfo
    {
        public IntPtr Process, Thread;
        public uint ProcessId, ThreadId;
    }

    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern IntPtr CreateJobObject(IntPtr attributes,string name);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool SetInformationJobObject(IntPtr job,int kind,ref Extended info,int length);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool QueryInformationJobObject(IntPtr job,int kind,out Accounting info,int length,IntPtr returned);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern bool CreateProcess(string app,StringBuilder cmd,IntPtr processAttributes,IntPtr threadAttributes,
        bool inherit,uint flags,IntPtr env,string cwd,ref Startup startup,out ProcessInfo process);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool AssignProcessToJobObject(IntPtr job,IntPtr process);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern uint ResumeThread(IntPtr thread);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern uint WaitForSingleObject(IntPtr handle,uint milliseconds);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetExitCodeProcess(IntPtr process,out uint rc);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool TerminateJobObject(IntPtr job,uint rc);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool TerminateProcess(IntPtr process,uint rc);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool CloseHandle(IntPtr handle);

    static Exception Error(string where) { return new IOException(where, new Win32Exception(Marshal.GetLastWin32Error())); }

    // Standard Windows argv escaping; paths can include spaces, Unicode or trailing slashes.
    static string Quote(string value)
    {
        if(value == null || value.IndexOf('\0')>=0) throw new ArgumentException("Invalid child argument");
        var b = new StringBuilder("\"");
        int slashes=0;
        foreach(char c in value) {
            if(c=='\\') { slashes++; continue; }
            b.Append('\\', c=='"' ? 2*slashes+1 : slashes);
            b.Append(c); slashes=0;
        }
        b.Append('\\', 2*slashes);
        return b.Append('"').ToString();
    }
    static string CheckedAbsolute(string path)
    {
        if(String.IsNullOrEmpty(path) || !Path.IsPathRooted(path) || path.Length<3 ||
            path[1]!=':' || (path[2]!='\\' && path[2]!='/'))
            throw new ArgumentException("An absolute local path is required.");
        return Path.GetFullPath(path);
    }

    internal static void Run(string app,string cwd,string[] args,int timeoutMs)
    {
        uint result=RunWithExitCode(app,cwd,args,timeoutMs);
        if(result!=0) throw new IOException("Converter process exit code: "+result);
    }

    internal static uint RunWithExitCode(string app,string cwd,string[] args,int timeoutMs)
    {
        if(timeoutMs<1 || timeoutMs>900000) throw new ArgumentOutOfRangeException("timeoutMs");
        app=CheckedAbsolute(app);
        cwd=CheckedAbsolute(cwd);
        if (!File.Exists(app) || !Directory.Exists(cwd)) throw new FileNotFoundException("Converter process not found",app);
        StringBuilder command=new StringBuilder(Quote(app));
        foreach(string value in args) command.Append(' ').Append(Quote(value));
        if(command.Length>=32767) throw new ArgumentException("Child command line too long");
        var job=CreateJobObject(IntPtr.Zero,null);
        if(job==IntPtr.Zero) throw Error("CreateJobObject");
        var child=new ProcessInfo();
        bool assigned=false, done=false;
        try {
            var limit=new Extended(); limit.Basic.Flags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            if(!SetInformationJobObject(job,JobObjectExtendedLimitInformation,ref limit,Marshal.SizeOf(typeof(Extended))))
                throw Error("SetInformationJobObject");
            var startup=new Startup(); startup.Cb=(uint)Marshal.SizeOf(typeof(Startup));
            if(!CreateProcess(app,command,IntPtr.Zero,IntPtr.Zero,false,CREATE_SUSPENDED|CREATE_NO_WINDOW,
                IntPtr.Zero,cwd,ref startup,out child)) throw Error("CreateProcess");
            // No instruction from the worker or any descendant runs if assignment fails.
            if(!AssignProcessToJobObject(job,child.Process)) throw Error("AssignProcessToJobObject");
            assigned=true;
            if(ResumeThread(child.Thread)==uint.MaxValue) throw Error("ResumeThread");
            uint wait=WaitForSingleObject(child.Process,(uint)timeoutMs);
            if(wait==WAIT_TIMEOUT) throw new TimeoutException("Converter process exceeded its deadline");
            if(wait!=WAIT_OBJECT_0) throw Error("WaitForSingleObject");
            uint rc;
            if(!GetExitCodeProcess(child.Process,out rc)) throw Error("GetExitCodeProcess");
            Accounting state;
            if(!QueryInformationJobObject(job,JobObjectBasicAccountingInformation,out state,Marshal.SizeOf(typeof(Accounting)),IntPtr.Zero))
                throw Error("QueryInformationJobObject");
            // The root process wait can signal before job accounting is updated.
            var settle=Stopwatch.StartNew();
            while(state.ActiveProcesses!=0 && settle.ElapsedMilliseconds<250) {
                System.Threading.Thread.Sleep(5);
                if(!QueryInformationJobObject(job,JobObjectBasicAccountingInformation,out state,Marshal.SizeOf(typeof(Accounting)),IntPtr.Zero))
                    throw Error("QueryInformationJobObject");
            }
            if(state.ActiveProcesses!=0) throw new IOException("Converter process leaked a child process: "+state.ActiveProcesses);
            done=true;
            return rc;
        } finally {
            if(!done && assigned) {
                TerminateJobObject(job,125); // Kill the entire owned private process tree, never by process name.
                var watch=Stopwatch.StartNew();
                while(watch.ElapsedMilliseconds<2000) {
                    Accounting state;
                    if(!QueryInformationJobObject(job,JobObjectBasicAccountingInformation,out state,Marshal.SizeOf(typeof(Accounting)),IntPtr.Zero) ||
                        state.ActiveProcesses==0) break;
                    System.Threading.Thread.Sleep(10);
                }
            } else if(!done && child.Process!=IntPtr.Zero) {
                TerminateProcess(child.Process,125); // Assignment failed; only the suspended root exists.
                WaitForSingleObject(child.Process,2000);
            }
            CloseHandle(job); // Kills any assigned process that had not yet terminated.
            if(child.Thread!=IntPtr.Zero) CloseHandle(child.Thread);
            if(child.Process!=IntPtr.Zero) CloseHandle(child.Process);
        }
    }

}
