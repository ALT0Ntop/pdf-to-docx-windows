using System;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace PdfDocxDesktop
{
    internal static class DigitalPreviewUi
    {
        // Host owns strict CLI invocation, timeout and atomic no-overwrite.
        // This form starts no subprocesses; nothing remains open after it closes.
        internal static int Run(string initialPdf, Func<string, string, Task<bool>> convert)
        {
            if (convert == null || Thread.CurrentThread.GetApartmentState() != ApartmentState.STA)
                return 2;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new ConverterWindow(initialPdf, convert))
                Application.Run(window);
            return 0;
        }

        internal static bool TryRequest(string path, out string source, out string output, out string error)
        {
            source = output = null;
            error = "Выберите локальный файл PDF.";
            try
            {
                if (String.IsNullOrWhiteSpace(path) || !Path.IsPathRooted(path) ||
                    path.Length < 4 || path[1] != ':' || (path[2] != '\\' && path[2] != '/') ||
                    path.IndexOf(':', 2) >= 0)
                    return false;
                string canonical = Path.GetFullPath(path);
                if (!String.Equals(Path.GetExtension(canonical), ".pdf", StringComparison.OrdinalIgnoreCase))
                    return false;
                string driveRoot = Path.GetPathRoot(canonical);
                DriveType drive = new DriveInfo(driveRoot).DriveType;
                if (drive != DriveType.Fixed && drive != DriveType.Removable)
                    return false;
                var parent = new DirectoryInfo(Path.GetDirectoryName(canonical));
                for (var dir = parent; dir != null; dir = dir.Parent)
                {
                    if ((dir.Attributes & (FileAttributes.ReparsePoint | FileAttributes.Offline)) != 0)
                    {
                        error = "Скопируйте PDF в обычную локальную папку и выберите копию.";
                        return false;
                    }
                }
                if (!File.Exists(canonical) ||
                    (File.GetAttributes(canonical) & (FileAttributes.Offline | FileAttributes.ReparsePoint)) != 0)
                    return false;
                string adjacent = Path.ChangeExtension(canonical, ".docx");
                for (int n = 2; File.Exists(adjacent) || Directory.Exists(adjacent); n++)
                {
                    if (n > 9999) return false;
                    adjacent = Path.Combine(parent.FullName, Path.GetFileNameWithoutExtension(canonical) + " (" + n + ").docx");
                }
                source = canonical;
                output = adjacent;
                error = null;
                return true;
            }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
            catch (ArgumentException) { return false; }
            catch (NotSupportedException) { return false; }
        }

        private sealed class ConverterWindow : Form
        {
            private readonly TextBox input;
            private readonly TextBox output;
            private readonly Label status;
            private readonly Button browse;
            private readonly Button convert;
            private readonly Func<string, string, Task<bool>> worker;
            private bool busy;

            internal ConverterWindow(string initialPdf, Func<string, string, Task<bool>> worker)
            {
                this.worker = worker;
                Text = "ALTON   •   PDF → DOCX";
                BackColor = Color.White;
                ForeColor = Color.FromArgb(25,41,67);
                AllowDrop = true;
                DragEnter += delegate(object o, DragEventArgs e) {
                    if (!busy && e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect = DragDropEffects.Copy;
                };
                DragDrop += delegate(object o, DragEventArgs e) {
                    var items = e.Data.GetData(DataFormats.FileDrop) as string[];
                    if (!busy && items != null && items.Length == 1) Pick(items[0]);
                };
                StartPosition = FormStartPosition.CenterScreen;
                AutoScaleMode = AutoScaleMode.Font;
                Font = new Font("Segoe UI", 10F);
                MinimumSize = new Size(550, 340);
                ClientSize = new Size(610, 313);

                var grid = new TableLayoutPanel {
                    ColumnCount = 2, RowCount = 6, Dock = DockStyle.Fill,
                    Padding = new Padding(18)
                };
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100F));
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
                for (int i = 0; i < 5; i++)
                    grid.RowStyles.Add(new RowStyle(SizeType.AutoSize));
                grid.RowStyles.Add(new RowStyle(SizeType.Percent, 100F));

                Label heading = new Label { Text = "PDF  →  Word", AutoSize = true,
                    Font = new Font("Segoe UI", 18F, FontStyle.Bold), Margin = new Padding(2, 0, 0, 8) };
                grid.Controls.Add(heading, 0, 0);
                grid.SetColumnSpan(heading, 2);

                Label help = new Label { Text = "Выберите PDF или перетащите его в окно. Для работы нужен выделяемый текст.",
                    AutoSize = true, Dock = DockStyle.Fill, Margin = new Padding(2, 0, 0, 12) };
                grid.Controls.Add(help, 0, 1);
                grid.SetColumnSpan(help, 2);

                input = new TextBox { ReadOnly = true, Dock = DockStyle.Fill, TabIndex = 0,
                    AccessibleName = "Выбранный PDF", Margin = new Padding(2, 5, 6, 8) };
                grid.Controls.Add(input, 0, 2);
                browse = new Button { Text = "Выбрать PDF…", AutoSize = true, TabIndex = 1 };
                browse.Click += delegate { ChoosePdf(); };
                grid.Controls.Add(browse, 1, 2);

                Label outputLabel = new Label { Text = "Куда сохранится DOCX", AutoSize = true,
                    Margin = new Padding(2, 1, 0, 0) };
                grid.Controls.Add(outputLabel, 0, 3);
                output = new TextBox { ReadOnly = true, Dock = DockStyle.Fill, TabIndex = 2,
                    AccessibleName = "Путь выходного DOCX", Margin = new Padding(2, 5, 6, 8) };
                grid.Controls.Add(output, 0, 4);
                convert = new Button { Text = "Конвертировать", AutoSize = true, TabIndex = 3, Enabled = false };
                convert.FlatStyle = FlatStyle.Flat;
                convert.BackColor = Color.FromArgb(23,84,188);
                convert.ForeColor = Color.White;
                convert.Padding = new Padding(6,2,6,2);
                convert.Click += ConvertClick;
                grid.Controls.Add(convert, 1, 4);

                status = new Label { Text = "Выберите PDF.", Dock = DockStyle.Fill,
                    AccessibleName = "Состояние конвертации", Margin = new Padding(2, 7, 0, 0) };
                grid.Controls.Add(status, 0, 5);
                grid.SetColumnSpan(status, 2);
                Controls.Add(grid);
                AcceptButton = convert;
                FormClosing += delegate(object sender, FormClosingEventArgs e) {
                    if (busy) {
                        e.Cancel = true;
                        status.Text = "Конвертация ещё идёт. Дождитесь окончания.";
                    }
                };
                if (!String.IsNullOrWhiteSpace(initialPdf))
                    Shown += delegate {
                        Pick(initialPdf);
                        if (convert.Enabled) convert.PerformClick();
                    };
            }

            private void ChoosePdf()
            {
                if (busy) return;
                using (var dialog = new OpenFileDialog {
                    Title = "Выберите PDF", Filter = "Документы PDF (*.pdf)|*.pdf",
                    Multiselect = false, CheckFileExists = true, CheckPathExists = true,
                    AddExtension = false, RestoreDirectory = true,
                    InitialDirectory = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments)
                })
                    if (dialog.ShowDialog(this) == DialogResult.OK)
                        Pick(dialog.FileName);
            }

            private void Pick(string path)
            {
                string a, b, error;
                convert.Text = "Конвертировать";
                input.Text = path;
                if (!TryRequest(path, out a, out b, out error))
                {
                    output.Clear(); convert.Enabled = false; status.Text = error; return;
                }
                input.Text = a; output.Text = b; convert.Enabled = true;
                status.Text = "DOCX будет сохранён рядом с PDF.";
            }

            private async void ConvertClick(object sender, EventArgs e)
            {
                if (busy) return;
                if (convert.Text == "Показать в папке" && File.Exists(output.Text)) {
                    try {
                        System.Diagnostics.Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"), "/select,\"" + output.Text + "\"");
                    } catch (Exception) { status.Text = "Откройте папку PDF в Проводнике."; }
                    return;
                }
                string a, b, error;
                if (!TryRequest(input.Text, out a, out b, out error))
                {
                    convert.Enabled = false; status.Text = error; return;
                }
                output.Text = b; busy = true; browse.Enabled = convert.Enabled = false;
                status.Text = "Конвертация…";
                bool success = false;
                try
                {
                    success = await Task.Run(() => worker(a, b));
                    success = success && File.Exists(b) && new FileInfo(b).Length > 0;
                }
                catch (Exception)
                {
                    success = false;
                }
                finally
                {
                    busy = false; browse.Enabled = true; convert.Enabled = true;
                }
                if (success) {
                    convert.Text = "Показать в папке";
                    System.Media.SystemSounds.Asterisk.Play();
                }
                status.Text = success ? "Готово. DOCX сохранён рядом с PDF." :
                    "Проверьте доступ к папке и PDF. Нужен текстовый файл до 76 страниц и 64 МиБ без форм и повёрнутых страниц.";
            }
        }
    }
}


