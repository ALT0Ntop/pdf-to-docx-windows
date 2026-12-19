using System;
using System.IO;
using System.Text;
using System.Windows.Forms;
using System.Threading.Tasks;
using PdfDocxDesktop;

internal static class PdfDocxLauncher
{
    const int DeadlineMs = 600000;
    static bool quiet;

    [STAThread]
    static int Main(string[] args)
    {
        quiet = args.Length == 2 && args[0] == "--quiet";
        if (!InstallationReady(AppDomain.CurrentDomain.BaseDirectory))
            return Fail("INSTALL_NOT_READY: Установка не завершена. Запустите установщик или проверьте зависимости.", 2);
        if (!quiet && args.Length <= 1)
            return DigitalPreviewUi.Run(args.Length == 0 ? null : args[0],
                (src,dst) => Task.FromResult(FromPicker(src,dst)));
        if (!quiet && args.Length != 1)
            return Fail("Выберите один локальный PDF-файл.", 2);
        try
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string source = LocalFile(args[quiet ? 1 : 0]);
            if (!File.Exists(source) || !String.Equals(Path.GetExtension(source),".pdf",StringComparison.OrdinalIgnoreCase))
                return Fail("Нужен существующий локальный PDF-файл.", 2);
            string cli = Path.Combine(root,"digital_preview.py");
            if (!File.Exists(cli))
                return Fail("Рядом с лаунчером не найден digital_preview.py.", 2);
            string python = ReadPython(root);
            string checkedSource, output, error;
            if (!DigitalPreviewUi.TryRequest(source,out checkedSource,out output,out error)) return Fail(error,2);
            uint code = OwnedChildJob.RunWithExitCode(python,root,
                new[]{"-I","-B","-X","utf8",cli,checkedSource,"--output",output},DeadlineMs);
            if (code != 0)
                return Fail("PDF не преобразован. Чтобы увидеть причину, запустите digital_preview.py для этого файла в терминале.", 1);
            return 0;
        }
        catch (TimeoutException)
        {
            return Fail("Преобразование остановлено по тайм-ауту. Проверьте папку вывода перед повторным запуском.", 124);
        }
        catch (InvalidDataException e) { return Fail(e.Message, 2); }
        catch (ArgumentException) { return Fail("Нужен абсолютный путь к локальному файлу.", 2); }
        catch (IOException) { return Fail("Не удалось прочитать PDF или запустить локальный конвертер.", 1); }
        catch (UnauthorizedAccessException) { return Fail("Нет доступа к PDF или к локальному конвертеру.", 1); }
    }

    static bool InstallationReady(string root)
    {
        try {
            var a=File.GetAttributes(Path.Combine(root,"INSTALL-READY.txt"));
            if((a&(FileAttributes.Directory|FileAttributes.ReparsePoint|FileAttributes.Offline))!=0) return false;
            try {
                File.GetAttributes(Path.Combine(root,"INSTALL-INCOMPLETE.txt"));
                return false;
            } catch(FileNotFoundException) { return true; }
        } catch(IOException) { return false; }
          catch(UnauthorizedAccessException) { return false; }
    }

    static bool FromPicker(string input,string output)
    {
        try {
            string root=AppDomain.CurrentDomain.BaseDirectory;
            string expected, source, error;
            if(!DigitalPreviewUi.TryRequest(input,out source,out expected,out error) ||
               !String.Equals(expected,output,StringComparison.OrdinalIgnoreCase)) return false;
            string cli=Path.Combine(root,"digital_preview.py");
            if(!File.Exists(cli))return false;
            return OwnedChildJob.RunWithExitCode(ReadPython(root),root,
                new[]{"-I","-B","-X","utf8",cli,source,"--output",expected},DeadlineMs)==0;
        } catch(Exception) { return false; }
    }

    static string ReadPython(string root)
    {
        string candidate=Path.Combine(root,@"runtime\python.exe");
        if (!File.Exists(candidate))
            throw new InvalidDataException("Переустановите ALTON. Встроенный Python отсутствует.");
        return candidate;
    }

    static string LocalFile(string value)
    {
        if (String.IsNullOrEmpty(value) || value.Length<4 || !Char.IsLetter(value[0]) ||
            value[1]!=':' || (value[2]!='\\' && value[2]!='/') ||
            value.IndexOfAny(new[]{'\0','\r','\n','"'})>=0 || value.IndexOf(':',2)>=0)
            throw new ArgumentException("Local absolute path required");
        string path=Path.GetFullPath(value);
        var drive=new DriveInfo(Path.GetPathRoot(path));
        if (drive.DriveType!=DriveType.Fixed && drive.DriveType!=DriveType.Removable)
            throw new ArgumentException("Local volume required");
        return path;
    }

    static int Fail(string text,int code)
    {
        if (quiet) Console.Error.WriteLine(text);
        else MessageBox.Show(text,"PDF → DOCX",MessageBoxButtons.OK,MessageBoxIcon.Error);
        return code;
    }
}
