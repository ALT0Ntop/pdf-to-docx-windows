using System;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using PdfDocxDesktop;

internal static class PdfDocxLauncher
{
    internal static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = args.Length > 0 && args[0] == "--quiet";
        if (!File.Exists(Path.Combine(Root,"INSTALL-READY.txt")) ||
            File.Exists(Path.Combine(Root,"INSTALL-INCOMPLETE.txt")) ||
            !File.Exists(Path.Combine(Root,@"runtime\python.exe")) ||
            !File.Exists(Path.Combine(Root,"digital_preview.py"))) {
            if (!quiet) MessageBox.Show("Установка неполная. Переустановите ALTON.");
            return 2;
        }
        if (!quiet) return DigitalPreviewUi.Run(args);
        if (args.Length < 2) return 2;
        int result = 0;
        for(int i=1;i<args.Length;i++) {
            string src,dst,error;
            if(!DigitalPreviewUi.TryRequest(args[i],out src,out dst,out error)) {
                Console.Error.WriteLine(error); result=2; continue;
            }
            try {
                string line;
                if(!ConvertOne(src,dst,CancellationToken.None,delegate{},out line)) {
                    Console.Error.WriteLine(line); result=1;
                }
            } catch(Exception ex) { Console.Error.WriteLine(ex.Message); result=1; }
        }
        return result;
    }

    static string ReadStatus(string path)
    {
        try {
            using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite)) {
                f.Position=Math.Max(0,f.Length-2048);
                using(var r=new StreamReader(f,Encoding.UTF8)) {
                    string[] lines=r.ReadToEnd().TrimEnd('\r','\n').Split('\n');
                    return lines[lines.Length-1].Trim();
                }
            }
        } catch(IOException) { return ""; }
    }

    internal static bool ConvertOne(string src,string dst,CancellationToken token,Action<string> progress,out string message)
    {
        string id=Guid.NewGuid().ToString("N");
        string stem=Path.Combine(Path.GetTempPath(),"ALTON-"+id);
        string log=stem+".log",stop=stem+".stop", last="";
        DateTime? cancelling=null;
        try {
            uint rc=OwnedChildJob.RunWithExitCode(Path.Combine(Root,@"runtime\python.exe"),Root,
                new[]{"-I","-B","-X","utf8",Path.Combine(Root,"digital_preview.py"),src,"--output",dst,"--job",id},
                delegate {
                    if(token.IsCancellationRequested) {
                        if(!cancelling.HasValue) {
                            cancelling=DateTime.UtcNow;
                            using(File.Open(stop,FileMode.CreateNew,FileAccess.Write)) {}
                        }
                        if((DateTime.UtcNow-cancelling.Value).TotalSeconds>30) throw new OperationCanceledException();
                    }
                    string next=ReadStatus(log);
                    if(next.Length>0 && next!=last) { last=next; progress(last); }
                });
            message=ReadStatus(log);
            if(rc==0 && File.Exists(dst) && new FileInfo(dst).Length>0) return true;
            if(rc==3 || token.IsCancellationRequested) throw new OperationCanceledException();
            message=message.StartsWith("ERROR ")?message.Substring(6):"Конвертация прервалась. Проверьте PDF и свободное место.";
            return false;
        }
        finally {
            foreach(var path in new[]{stop,log}) try { File.Delete(path); } catch(IOException) {} catch(UnauthorizedAccessException) {}
        }
    }
}
