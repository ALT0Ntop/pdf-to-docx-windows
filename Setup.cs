using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Drawing;
using System.Diagnostics;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Collections.Generic;
using Microsoft.Win32;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]
[assembly: AssemblyVersion("0.3.0.0")]
[assembly: AssemblyProduct("ALTON PDF → DOCX")]
[assembly: AssemblyCompany("ALT0Ntop")]
internal static class Setup {
    const string Name = "ALTON PDF → DOCX";
    const string Verb = @"Software\Classes\SystemFileAssociations\.pdf\shell\ALTON.PdfToDocx";
    const string Apps = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\ALTON.PdfToDocx";
    static readonly string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\ALTON PDF to DOCX");
    static readonly string Shortcut = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs),"ALTON PDF to DOCX.lnk");
    static readonly string Exe = Path.Combine(Root,"ALTON.exe");
    static readonly string Uninst = Path.Combine(Root,"Uninstall.exe");
    static readonly string Command = "\"" + Exe + "\" \"%1\"";

    static Stream Resource(string name) {
        return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
    }
    static string SafePath(string root, string relative) {
        string full = Path.GetFullPath(Path.Combine(root,relative));
        if (!full.StartsWith(root + "\\",StringComparison.OrdinalIgnoreCase) || relative.Contains(":"))
            throw new InvalidDataException("Недопустимый путь.");
        for (var dir=new DirectoryInfo(Path.GetDirectoryName(full)); dir!=null; dir=dir.Parent) {
            if (dir.Exists && (dir.Attributes & FileAttributes.ReparsePoint)!=0)
                throw new IOException("Для установки нужна обычная локальная папка.");
        }
        return full;
    }
    static bool Matches(string key,string name,string expected) {
        using (var k = Registry.CurrentUser.OpenSubKey(key))
            return k!=null && String.Equals(k.GetValue(name) as string,expected,StringComparison.OrdinalIgnoreCase);
    }
    static void Unregister() {
        if (Matches(Verb+@"\command",null,Command))
            Registry.CurrentUser.DeleteSubKeyTree(Verb,false);
        if (Matches(Apps,"InstallLocation",Root))
            Registry.CurrentUser.DeleteSubKeyTree(Apps,false);
        if (File.Exists(Shortcut)) {
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            dynamic link = shell.CreateShortcut(Shortcut);
            if (String.Equals((string)link.TargetPath,Exe,StringComparison.OrdinalIgnoreCase)) File.Delete(Shortcut);
        }
    }
#if REMOVE
    static int Remove() {
        if (!String.Equals(Application.ExecutablePath,Uninst,StringComparison.OrdinalIgnoreCase))
            throw new IOException("Для переносной копии достаточно удалить файлы программы.");
        if (MessageBox.Show("Удалить ALTON и его пункт меню Проводника? Ваши PDF и DOCX останутся на месте.",Name,
            MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
        var dirs = new HashSet<string>();
        var paths = new List<string>();
        using(var reader = new StreamReader(Resource("files"))) {
            string rel;
            while((rel=reader.ReadLine())!=null) {
                string p=SafePath(Root,rel);
                paths.Add(p);
                for (string d=Path.GetDirectoryName(p);d!=Root;d=Path.GetDirectoryName(d)) dirs.Add(d);
                if (File.Exists(p)) using(File.Open(p,FileMode.Open,FileAccess.Read,FileShare.Delete)) {}
            }
        }
        foreach(string p in paths) File.Delete(p);
        Unregister();
        var ordered = new List<string>(dirs);
        ordered.Sort((a,b)=>b.Length.CompareTo(a.Length));
        foreach(string d in ordered) if(Directory.Exists(d) && Directory.GetFileSystemEntries(d).Length==0) Directory.Delete(d);
        try {
            File.Move(Uninst,Path.Combine(Path.GetTempPath(),"ALTON-"+Guid.NewGuid().ToString("N")+".tmp"));
            if (Directory.GetFileSystemEntries(Root).Length==0) Directory.Delete(Root);
        } catch(IOException) {
            MessageBox.Show("Программа удалена. После закрытия окна можно удалить оставшийся Uninstall.exe.",Name);
        }
        return 0;
    }
#else
    static void Register(bool menu) {
        using(var k=Registry.CurrentUser.CreateSubKey(Apps)) {
            k.SetValue("InstallLocation",Root);
            k.SetValue("DisplayName",Name);
            k.SetValue("DisplayVersion","0.3.0");
            k.SetValue("Publisher","ALT0Ntop");
            k.SetValue("UninstallString","\""+Uninst+"\"");
            k.SetValue("DisplayIcon",Exe);
            k.SetValue("NoModify",1);
            k.SetValue("NoRepair",1);
        }
        if(menu) using(var k=Registry.CurrentUser.CreateSubKey(Verb)) {
            using(var cmd=k.CreateSubKey("command")) cmd.SetValue("",Command);
            k.SetValue("MUIVerb","Преобразовать в Word (ALTON)");
            k.SetValue("Icon",Exe);
            k.SetValue("MultiSelectModel","Single");
        }
        Directory.CreateDirectory(Path.GetDirectoryName(Shortcut));
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link=shell.CreateShortcut(Shortcut);
        link.TargetPath=Exe;
        link.WorkingDirectory=Root;
        link.Save();
    }
    static void Extract(string target) {
        string dest=Path.GetFullPath(target).TrimEnd('\\');
        if (Directory.Exists(dest) || File.Exists(dest))
            throw new IOException("Папка уже существует. Выберите новое имя или удалите прежнюю версию через «Установленные приложения».");
        string tmp=Path.Combine(Path.GetDirectoryName(dest),".a-"+Guid.NewGuid().ToString("N").Substring(0,16));
        Directory.CreateDirectory(tmp);
        var created=new List<string>();
        try {
            using(var data=Resource("payload"))
            using(var zip=new ZipArchive(data,ZipArchiveMode.Read)) {
                foreach(var e in zip.Entries) {
                    if (e.FullName=="[Content_Types].xml" || e.FullName=="AppxBlockMap.xml" ||
                        e.FullName=="AppxManifest.xml" || e.FullName=="AppxSignature.p7x" ||
                        e.FullName.StartsWith("AppxMetadata",StringComparison.OrdinalIgnoreCase)) continue;
                    var path=SafePath(tmp,e.FullName);
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    using(var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write)) {
                        created.Add(path);
                        using(var input=e.Open()) input.CopyTo(file);
                        if(file.Length!=e.Length) throw new InvalidDataException("Неполная распаковка.");
                    }
                }
            }
            string remove=Path.Combine(tmp,"Uninstall.exe");
            using(var input=Resource("uninstall"))
            using(var destFile=new FileStream(remove,FileMode.CreateNew,FileAccess.Write)) {
                created.Add(remove); input.CopyTo(destFile);
            }
            var check=new ProcessStartInfo(Path.Combine(tmp,@"runtime\python.exe"),"-I -B -X utf8 digital_preview.py --check");
            check.WorkingDirectory=tmp;
            check.UseShellExecute=false;
            check.CreateNoWindow=true;
            using(var proc=Process.Start(check)) {
                if(!proc.WaitForExit(90000)) { proc.Kill(); throw new TimeoutException("Проверка заняла больше 90 секунд."); }
                if(proc.ExitCode!=0) throw new IOException("Не удалось запустить встроенный Python.");
            }
            Directory.Move(tmp,dest);
        } catch {
            foreach(var p in created) try { File.Delete(p); } catch(IOException) {}
            throw;
        }
    }
    static bool IsWin11() {
        int build;
        return int.TryParse(Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion",
            "CurrentBuildNumber","") as string,out build) && build>=22000;
    }

    static void ExportPackage(string path) {
        if(!path.EndsWith(".msix",StringComparison.OrdinalIgnoreCase)) throw new ArgumentException("Ожидается имя .msix.");
        using(var input=Resource("payload"))
        using(var output=File.Open(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            input.CopyTo(output);
    }

    static void RegisterModern() {
        // The user explicitly opts in before the system elevation dialog.
        // No changes to certificate stores, execution policy or Explorer settings.
        string path=Path.Combine(Path.GetTempPath(),"ALTON-"+Guid.NewGuid().ToString("N")+".msix");
        ExportPackage(path);
        try {
            using(var locked=File.Open(path,FileMode.Open,FileAccess.Read,FileShare.Read))
            using(var embedded=Resource("payload"))
            using(var hash=System.Security.Cryptography.SHA256.Create()) {
                string expected=BitConverter.ToString(hash.ComputeHash(embedded)).Replace("-","");
                if(BitConverter.ToString(hash.ComputeHash(locked)).Replace("-","")!=expected)
                    throw new InvalidDataException("Проверка MSIX не пройдена.");
                // Use a literal path, never a path taken from a PDF or a shell verb.
                string literal="'"+path.Replace("'","''")+"'";
                string command="$ErrorActionPreference='Stop'; $p="+literal+
                    "; if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne '"+expected+"') {exit 2}; "+
                    "Add-AppxPackage -Path ([System.Management.Automation.WildcardPattern]::Escape($p)) -AllowUnsigned -ErrorAction Stop; "+
                    "if (-not (Get-AppxPackage -Name 'ALT0Ntop.PdfDocx.Preview')) {exit 3}; exit 0";
                string ps=Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe");
                var start=new ProcessStartInfo(ps,"-NoProfile -NonInteractive -Command \""+command+"\"") {
                    Verb="runas",UseShellExecute=true,WorkingDirectory=Environment.SystemDirectory
                };
                using(var child=Process.Start(start)) {
                    child.WaitForExit();
                    if(child.ExitCode!=0)
                        throw new IOException("Windows не зарегистрировала MSIX. Код "+child.ExitCode+
                            ". Используйте обычную установку или проверьте журнал AppXDeploymentServer. Не отключайте защиту.");
                }
            }
        } finally {
            try { File.Delete(path); } catch(IOException) {} catch(UnauthorizedAccessException) {}
        }
    }

    static void ShowSetup() {
        bool win11=IsWin11();
        using(var f=new Form {Text="Установка ALTON", StartPosition=FormStartPosition.CenterScreen,
            Font=new Font("Segoe UI",10), BackColor=Color.White, ForeColor=Color.FromArgb(25,41,67),
            ClientSize=new Size(590,370), MaximizeBox=false,FormBorderStyle=FormBorderStyle.FixedDialog,AutoScaleMode=AutoScaleMode.Font}) {
            var title=new Label{Text=Name, Font=new Font("Segoe UI",19,FontStyle.Bold),Left=22,Top=16,AutoSize=true};
            var info=new Label{Text="Версия 0.3.0   •   Windows x64   •   Python включён   •   Без интернета",Left=25,Top=68,Width=550,Height=32};
            var mode=new ComboBox{Left=25,Top=110,Width=535,DropDownStyle=ComboBoxStyle.DropDownList};
            mode.Items.Add("Обычная установка — классическое меню PDF");
            mode.Items.Add("Обычная установка — без пункта меню");
            if(win11) mode.Items.Add("Windows 11 — первое меню PDF (тестовый MSIX)");
            var desc=new Label{Left=25,Top=158,Width=535,Height=112};
            mode.SelectedIndexChanged+=delegate {
                desc.Text=mode.SelectedIndex==2?
                    "Команда «Преобразовать в Word (ALTON)» появится в первом меню PDF. Неподписанный MSIX требует подтверждения администратора и может затронуть других пользователей ПК. Удаление — через параметры Windows.":
                    "Для текущего пользователя, без прав администратора.\r\n"+Root+
                    (mode.SelectedIndex==0?"\r\n\r\nВ Windows 11 команда находится в разделе «Показать дополнительные параметры».":"");
            };
            mode.SelectedIndex=win11?2:0;
            var progress=new ProgressBar{Left=25,Top=278,Width=535,Height=5,Style=ProgressBarStyle.Marquee,Visible=false};
            var btn=new Button{Text="Установить",BackColor=Color.FromArgb(23,84,188),ForeColor=Color.White,FlatStyle=FlatStyle.Flat,Left=389,Top=302,Width=172,Height=42};
            var note=new Label{Text="Исходный код и лицензия AGPL-3.0\r\nвключены в комплект.",Left=24,Top=300,Width=354,Height=60};
            bool busy=false,done=false;
            f.FormClosing+=(sender,e)=>{e.Cancel=busy;};
            btn.Click+=async (sender,e)=>{
                bool modern=mode.SelectedIndex==2,menu=mode.SelectedIndex==0;
                if(done) { if(!modern) Process.Start(Exe); f.Close(); return; }
                if(modern && MessageBox.Show(f,
                    "Установить тестовый пакет ALTON для первого меню Windows 11?\r\n\r\nWindows PowerShell выполнит Add-AppxPackage -AllowUnsigned с правами администратора. У пакета нет цифровой подписи. Используйте этот вариант только для тестирования на своём ПК. Если не хотите давать права, выберите обычную установку.",
                    "ALTON — установка MSIX",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
                busy=true; btn.Enabled=mode.Enabled=false; progress.Visible=true; btn.Text="Установка…";
                try {
                    if(modern) {
                        await Task.Run((Action)RegisterModern);
                        done=true; note.Text="Готово. Запустите ALTON из меню «Пуск».";
                        desc.Text="Щёлкните правой кнопкой по PDF. Если команда ещё не видна, выйдите из учётной записи Windows и войдите снова.";
                        btn.Text="Закрыть";
                        return;
                    }
                    if(File.Exists(Shortcut) || Registry.CurrentUser.OpenSubKey(Apps)!=null || (menu && Registry.CurrentUser.OpenSubKey(Verb)!=null))
                        throw new IOException("Найдена предыдущая установка ALTON. Сначала удалите её через параметры Windows.");
                    await Task.Run(()=>Extract(Root));
                    try { Register(menu); }
                    catch(Exception ex) {
                        try { Unregister(); } catch(Exception) {}
                        MessageBox.Show("Файлы установлены, но создать ярлык или меню не удалось. Для удаления запустите Uninstall.exe в папке программы.\r\n"+ex.Message,Name);
                    }
                    done=true; note.Text="Готово. Можно открыть программу."; btn.Text="Запустить";
                } catch(System.ComponentModel.Win32Exception ex) {
                    MessageBox.Show(ex.NativeErrorCode==1223?"Установка отменена.":ex.Message,Name);
                    btn.Text="Установить";
                } catch(Exception ex) { MessageBox.Show(ex.Message,Name,MessageBoxButtons.OK,MessageBoxIcon.Error); btn.Text="Установить"; }
                finally { busy=false; btn.Enabled=true; mode.Enabled=!done; progress.Visible=false; }
            };
            f.Controls.AddRange(new Control[]{title,info,mode,desc,progress,btn,note});
            f.AcceptButton=btn;
            Application.Run(f);
        }
    }
#endif
    [STAThread] static int Main(string[] args) {
        try {
            Application.EnableVisualStyles();
#if REMOVE
            return Remove();
#else
            if(args.Length==2 && args[0]=="--export-msix") { ExportPackage(args[1]); return 0; }
            if(args.Length==2 && args[0]=="--extract") { Extract(args[1]); return 0; }
            if(args.Length!=0) return 2;
            ShowSetup();
            return 0;
#endif
        } catch(Exception ex) {
            if(args.Length==0) MessageBox.Show(ex.Message,Name,MessageBoxButtons.OK,MessageBoxIcon.Error);
            else Console.Error.WriteLine(ex);
            return 1;
        }
    }
}

