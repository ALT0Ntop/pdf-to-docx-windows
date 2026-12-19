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
        internal static int Run(string[] initial)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using(var window=new ConverterWindow(initial)) Application.Run(window);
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

        sealed class ConverterWindow : Form
        {
            readonly ListView files=new ListView { View=View.Details,FullRowSelect=true,HideSelection=false,MultiSelect=false,ShowItemToolTips=true,Dock=DockStyle.Fill };
            readonly Label status=new Label { Text="Добавьте PDF или перетащите их сюда.",AutoEllipsis=true,Dock=DockStyle.Fill,TextAlign=ContentAlignment.MiddleLeft };
            readonly ProgressBar bar=new ProgressBar { Maximum=1000,Dock=DockStyle.Fill };
            readonly Button add=new Button { Text="Добавить PDF…",AutoSize=true };
            readonly Button clear=new Button { Text="Очистить",AutoSize=true };
            readonly Button go=new Button { Text="Конвертировать",AutoSize=true,Enabled=false };
            readonly Button reveal=new Button { Text="Показать в папке",AutoSize=true,Enabled=false };
            CancellationTokenSource active;
            sealed class Item { public string Source,Output; public bool Done; }

            internal ConverterWindow(string[] initial)
            {
                Text="ALTON   •   PDF → Word";
                Font=new Font("Segoe UI",10F); BackColor=Color.White; ForeColor=Color.FromArgb(25,41,67);
                StartPosition=FormStartPosition.CenterScreen;
                AutoScaleMode=AutoScaleMode.Font; ClientSize=new Size(780,450); MinimumSize=new Size(690,420);
                var grid=new TableLayoutPanel{ Dock=DockStyle.Fill,ColumnCount=1,RowCount=6,Padding=new Padding(20) };
                grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
                foreach(int h in new[]{44,38,0,20,40,52})
                    grid.RowStyles.Add(h==0?new RowStyle(SizeType.Percent,100):new RowStyle(SizeType.Absolute,h));
                grid.Controls.Add(new Label{Text="PDF  →  Word",Font=new Font("Segoe UI",18F,FontStyle.Bold),AutoSize=true},0,0);
                grid.Controls.Add(new Label{Text="DOCX сохраняются рядом с оригиналами. Двойной щелчок по строке покажет подробности.",Dock=DockStyle.Fill},0,1);
                files.Columns.Add("Документ",300); files.Columns.Add("Результат",370);
                files.Resize+=delegate { files.Columns[0].Width=files.ClientSize.Width*42/100; files.Columns[1].Width=Math.Max(120,files.ClientSize.Width-files.Columns[0].Width-26); };
                files.SelectedIndexChanged+=delegate { RefreshReveal(); };
                files.DoubleClick+=delegate { if(files.SelectedItems.Count==1) MessageBox.Show(this,files.SelectedItems[0].ToolTipText,"ALTON"); };
                grid.Controls.Add(files,0,2); grid.Controls.Add(bar,0,3); grid.Controls.Add(status,0,4);
                var buttons=new FlowLayoutPanel{Dock=DockStyle.Fill,WrapContents=false,Padding=new Padding(0,6,0,0)};
                go.FlatStyle=FlatStyle.Flat; go.BackColor=Color.FromArgb(23,84,188); go.ForeColor=Color.White;
                foreach(var b in new[]{add,clear,reveal,go}) { b.Padding=new Padding(5,2,5,2); buttons.Controls.Add(b); }
                grid.Controls.Add(buttons,0,5); Controls.Add(grid);
                add.Click+=delegate { using(var dlg=new OpenFileDialog{Title="Добавить PDF",Filter="Документы PDF|*.pdf",Multiselect=true,RestoreDirectory=true})
                    if(dlg.ShowDialog(this)==DialogResult.OK) AddFiles(dlg.FileNames); };
                clear.Click+=delegate { files.Items.Clear(); bar.Value=0; go.Enabled=false; status.Text="Добавьте PDF."; RefreshReveal(); };
                go.Click+=delegate { if(active!=null) Stop(); else StartBatch(); };
                reveal.Click+=delegate {
                    if(files.SelectedItems.Count!=1) return;
                    string path=((Item)files.SelectedItems[0].Tag).Output;
                    if(!File.Exists(path)) { status.Text="Файл перемещён или удалён."; return; }
                    try { System.Diagnostics.Process.Start(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe"),"/select,\""+path+"\""); }
                    catch(Exception) { status.Text=path; }
                };
                AllowDrop=true;
                DragEnter+=delegate(object o,DragEventArgs e) { if(active==null && e.Data.GetDataPresent(DataFormats.FileDrop)) e.Effect=DragDropEffects.Copy; };
                DragDrop+=delegate(object o,DragEventArgs e) { if(active==null) AddFiles(e.Data.GetData(DataFormats.FileDrop) as string[]); };
                FormClosing+=delegate(object o,FormClosingEventArgs e) {
                    if(active!=null && e.CloseReason==CloseReason.UserClosing) { e.Cancel=true; Stop(); }
                };
                Shown+=delegate { if(initial.Length>0) { AddFiles(initial); if(go.Enabled) StartBatch(); } };
            }

            void RefreshReveal() {
                reveal.Enabled=files.SelectedItems.Count==1 && ((Item)files.SelectedItems[0].Tag).Done;
            }
            void Stop() {
                active.Cancel(); go.Enabled=false; status.Text="Останавливаем конвертацию…";
            }
            void AddFiles(string[] paths) {
                if(paths==null) return;
                int skipped=0;
                foreach(string path in paths) {
                    if(!String.Equals(Path.GetExtension(path),".pdf",StringComparison.OrdinalIgnoreCase) || files.Items.ContainsKey(path)) { skipped++; continue; }
                    var row=new ListViewItem(Path.GetFileName(path)){Name=path,Tag=new Item{Source=path},ToolTipText=path};
                    row.SubItems.Add("В очереди"); files.Items.Add(row);
                }
                status.Text="В списке "+files.Items.Count+(skipped>0?"   •   Пропущено "+skipped:"");
                go.Enabled=files.Items.Count>0;
            }
            void ProgressLine(string line,string label) {
                string[] fields=line.Split(' ');
                int page,count;
                if(fields.Length==3 && fields[0]=="PAGE" && int.TryParse(fields[1],out page) && int.TryParse(fields[2],out count) && count>0) {
                    bar.Value=(int)Math.Min(1000L,1000L*page/count);
                    status.Text=label+"Страниц обработано "+page+" из "+count;
                } else if(line=="VERIFY") status.Text=label+"Проверяем DOCX…";
                else if(line=="COPY") status.Text=label+"Читаем PDF…";
            }
            async void StartBatch() {
                active=new CancellationTokenSource();
                var token=active.Token;
                add.Enabled=clear.Enabled=false; go.Text="Остановить";
                int ok=0,bad=0,visual=0;
                try {
                    foreach(ListViewItem row in files.Items) {
                        if(token.IsCancellationRequested) break;
                        var item=(Item)row.Tag;
                        if(item.Done) continue;
                        string src,dst,why;
                        string label="Файл "+(row.Index+1)+" из "+files.Items.Count+"   •   ";
                        row.Selected=true; row.EnsureVisible(); row.SubItems[1].Text="Обработка…";
                        bar.Value=0; status.Text=label+"Подготовка…";
                        try {
                            if(!TryRequest(item.Source,out src,out dst,out why)) throw new IOException(why);
                            string detail="";
                            IProgress<string> progress=new Progress<string>(line=>{
                                if(active!=null && !token.IsCancellationRequested && !item.Done) ProgressLine(line,label);
                            });
                            bool success=await Task.Run(()=>PdfDocxLauncher.ConvertOne(src,dst,token,progress.Report,out detail));
                            if(!success) throw new IOException(detail);
                            item.Output=dst; item.Done=true; ok++; bar.Value=1000;
                            row.SubItems[1].Text="Готово   •   "+Path.GetFileName(dst);
                            row.ToolTipText=dst;
                            if(detail.StartsWith("DONE ") && !detail.StartsWith("DONE 0")) {
                                string[] parts=detail.Split(new[]{' '},3);
                                visual++;
                                row.SubItems[1].Text="Готово   •   Страниц картинкой — "+parts[1];
                                row.ToolTipText+="\r\nСтраницы без редактирования (первые 12) — "+(parts.Length>2?parts[2]:"");
                            }
                            RefreshReveal();
                        } catch(OperationCanceledException) { row.SubItems[1].Text="Остановлено"; break; }
                        catch(Exception ex) { bad++; row.SubItems[1].Text=ex.Message; row.ToolTipText=item.Source+"\r\n"+ex.Message; }
                    }
                    status.Text=(token.IsCancellationRequested?"Остановлено. ":"")+"Готово "+ok+"   •   Ошибок "+bad+"   •   Файлов со страницами-картинками "+visual;
                    if(ok>0) System.Media.SystemSounds.Asterisk.Play();
                } finally {
                    active.Dispose(); active=null; add.Enabled=clear.Enabled=true;
                    go.Text="Конвертировать"; go.Enabled=false;
                    foreach(ListViewItem row in files.Items) if(!((Item)row.Tag).Done) go.Enabled=true;
                }
            }
        }
    }
}
