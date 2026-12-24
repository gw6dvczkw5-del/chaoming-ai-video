using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Windows.Forms;

[assembly: AssemblyProduct("朝明AI 商家视频开源版")]
[assembly: AssemblyTitle("朝明AI 商家视频开源版 安装程序")]
internal static class Installer
{
    internal const string Product = "朝明AI 商家视频开源版";
    const string TestPrefix = "/testdir=";
    const long MaxSize = 4L * 1024 * 1024 * 1024;
    static readonly Regex Device = new Regex(
        @"^(CON|NUL|AUX|PRN|CLOCK\$|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³]) *(?:\.|$)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    static readonly string[] Components = {
        "Launcher.exe", "run.py", @"app\open_runtime.py", @"app\server.py", @"app\static\creator.html", @"runtime\pythonw.exe"
    };

    [STAThread]
    static int Main(string[] args)
    {
        // Test mode never enters Windows Forms, creates shell links or starts any process.
        if (args.Length != 0)
        {
            if (args.Length != 1 || !args[0].StartsWith(TestPrefix, StringComparison.OrdinalIgnoreCase))
                return 2;
            try
            {
                string root = LocalDirectory(Environment.GetEnvironmentVariable("VIDEO_STUDIO_DATA"));
                string target = LocalDirectory(args[0].Substring(TestPrefix.Length));
                if (!Directory.Exists(root) || !target.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase))
                    return 2;
                CheckParents(target);
                Extract(target, delegate(int value) {});
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.GetType().Name + ": " + ex.Message);
                return 1;
            }
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        try
        {
            string local = LocalDirectory(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData));
            Application.Run(new SetupForm(Path.Combine(local, @"ChaomingAI\VideoOpen")));
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, Product, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static string LocalDirectory(string input)
    {
        if (String.IsNullOrWhiteSpace(input) || !Regex.IsMatch(input, @"^[a-zA-Z]:[\\/]"))
            throw new ArgumentException("请指定本机的绝对目录。");
        string value = input.Replace('/', '\\').TrimEnd('\\');
        if (value.Length <= 3 || !String.Equals(Path.GetFullPath(value), value, StringComparison.OrdinalIgnoreCase)
            || new DriveInfo(value.Substring(0, 3)).DriveType != DriveType.Fixed)
            throw new ArgumentException("目录必须位于本机固定磁盘上。");
        foreach (string part in value.Substring(3).Split('\\')) ValidatePart(part);
        return value;
    }

    static void ValidatePart(string part)
    {
        if (part.Length == 0 || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0
            || part.EndsWith(".", StringComparison.Ordinal) || part.EndsWith(" ", StringComparison.Ordinal)
            || Device.IsMatch(part))
            throw new InvalidDataException("安装路径含有无效文件名。");
    }

    static void CheckParents(string folder)
    {
        for (DirectoryInfo node = new DirectoryInfo(folder); node != null; node = node.Parent)
        {
            try
            {
                FileAttributes mode = File.GetAttributes(node.FullName);
                if ((mode & FileAttributes.ReparsePoint) != 0 || (mode & FileAttributes.Directory) == 0)
                    throw new IOException("安装路径包含联接、链接或同名文件。");
            }
            catch (FileNotFoundException) {}
            catch (DirectoryNotFoundException) {}
        }
    }

    static void EnsureFolder(string folder)
    {
        CheckParents(folder);
        Directory.CreateDirectory(folder);
        CheckParents(folder);
    }

    static string Destination(string basePath, string name)
    {
        string relative = name.Replace('/', '\\');
        if (relative.EndsWith("\\", StringComparison.Ordinal))
            relative = relative.Substring(0, relative.Length - 1);
        foreach (string segment in relative.Split('\\')) ValidatePart(segment);
        string file = Path.GetFullPath(Path.Combine(basePath, relative));
        if (!file.StartsWith(basePath + "\\", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装文件的目标路径越界。");
        return file;
    }

    internal static string Extract(string root, Action<int> report)
    {
        string versions = Path.Combine(root, "versions");
        string id = Build.Version + "-" + Guid.NewGuid().ToString("N").Substring(0, 10);
        string staging = Path.Combine(versions, ".tmp-" + id);
        string release = Path.Combine(versions, id);
        using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        {
            if (payload == null) throw new InvalidDataException("安装包不完整，请重新获取。");
            using (var sha = SHA256.Create())
            {
                string actual = BitConverter.ToString(sha.ComputeHash(payload)).Replace("-", "");
                if (actual != Build.Digest) throw new InvalidDataException("安装包校验失败，请重新获取。");
            }
            payload.Position = 0;
            report(8);
            using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
            {
                long total = 0;
                var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                if (archive.Entries.Count > 60000) throw new InvalidDataException("安装包内文件过多。");
                foreach (var entry in archive.Entries)
                {
                    string path = Destination(staging, entry.FullName);
                    if (!paths.Add(path) || entry.Length < 0 || entry.Length > MaxSize - total)
                        throw new InvalidDataException("检测到重名文件或异常文件大小。");
                    total += entry.Length;
                }
                foreach (string name in Components)
                    if (!paths.Contains(Path.Combine(staging, name)))
                        throw new InvalidDataException("安装包缺少 " + name);
                CheckParents(versions);
                if (new DriveInfo(Path.GetPathRoot(root)).AvailableFreeSpace < total + 33554432L)
                    throw new IOException("磁盘可用空间不足，请至少留出 " + (total / 1048576 + 33) + " MB。");
                if (Directory.Exists(staging) || Directory.Exists(release))
                    throw new IOException("版本目录已存在，请重试。");
                EnsureFolder(staging);
                byte[] buf = new byte[131072];
                long written = 0;
                int previous = 8;
                foreach (var entry in archive.Entries)
                {
                    string path = Destination(staging, entry.FullName);
                    if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
                    {
                        if (entry.Length != 0) throw new InvalidDataException("安装包目录格式错误。");
                        EnsureFolder(path);
                        continue;
                    }
                    EnsureFolder(Path.GetDirectoryName(path));
                    // Only create regular new files. Never restore links or file permissions from ZIP metadata.
                    using (var source = entry.Open())
                    using (var target = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    {
                        int count;
                        long left = entry.Length;
                        while ((count = source.Read(buf, 0, buf.Length)) > 0)
                        {
                            if (count > left) throw new InvalidDataException("文件解压长度超过预期。");
                            target.Write(buf, 0, count);
                            left -= count;
                            written += count;
                            int percent = (int)(8 + 88 * written / Math.Max(1L, total));
                            if (percent > previous) report(previous = percent);
                        }
                        if (left != 0) throw new InvalidDataException("文件解压不完整。");
                    }
                }
                foreach (string name in Components)
                    if (new FileInfo(Path.Combine(staging, name)).Length == 0)
                        throw new InvalidDataException("安装组件为空 " + name);
            }
        }
        CheckParents(staging);
        Directory.Move(staging, release);
        report(99);
        return release;
    }
}

internal sealed class SetupForm : Form
{
    readonly string root;
    readonly ProgressBar progress = new ProgressBar();
    readonly CheckBox desktop = new CheckBox(), admin = new CheckBox(), launch = new CheckBox();
    readonly Button install = new Button(), cancel = new Button();
    readonly Label status = new Label();
    readonly BackgroundWorker worker = new BackgroundWorker { WorkerReportsProgress = true };
    readonly Color accent = Color.FromArgb(30, 82, 182);

    internal SetupForm(string folder)
    {
        root = folder;
        Text = Installer.Product + "  ·  安装";
        Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Microsoft YaHei UI", 10);
        ForeColor = Color.FromArgb(34, 45, 65);
        BackColor = Color.White;
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        ClientSize = new Size(584, 439);
        var hero = new Panel { BackColor = Color.FromArgb(19, 41, 81) };
        hero.SetBounds(0, 0, 584, 105);
        Controls.Add(hero);
        hero.Controls.Add(new Label { Text = Installer.Product, ForeColor = Color.White,
            Font = new Font(Font.FontFamily, 18, FontStyle.Bold), AutoSize = true, Location = new Point(24, 17) });
        hero.Controls.Add(new Label { Text = "Windows 64 位     /     版本 " + Build.Version + "     /     仅当前用户",
            ForeColor = Color.FromArgb(195, 216, 251), AutoSize = true, Location = new Point(28, 65) });
        Controls.Add(new Label { Text = "安装位置", Font = new Font(Font, FontStyle.Bold),
            AutoSize = true, Location = new Point(26, 122) });
        Controls.Add(new TextBox { ReadOnly = true, Text = root, BackColor = BackColor, BorderStyle = BorderStyle.None,
            Location = new Point(29, 150), Width = 526, TabStop = false });
        Controls.Add(new Label { Text = "升级会保留旧版本和作品。请先退出正在运行的开源版。", AutoSize = true,
            Location = new Point(26, 177), ForeColor = Color.FromArgb(74, 89, 116) });
        AddOption(desktop, "在桌面创建工作台快捷方式", 212, true);
        AddOption(admin, "在桌面创建客户管理快捷方式", 243, false);
        AddOption(launch, "安装完成后打开工作台", 274, true);
        progress.SetBounds(29, 315, 525, 8);
        status.SetBounds(26, 333, 530, 30);
        status.Text = "程序入口也会添加到开始菜单，不随系统自动启动。";
        install.Text = "一键安装";
        install.SetBounds(402, 375, 152, 42);
        install.BackColor = accent;
        install.ForeColor = Color.White;
        install.FlatStyle = FlatStyle.Flat;
        install.FlatAppearance.BorderSize = 0;
        install.Cursor = Cursors.Hand;
        cancel.SetBounds(289, 375, 100, 42);
        cancel.Text = "取消";
        cancel.DialogResult = DialogResult.Cancel;
        Controls.AddRange(new Control[] { progress, status, install, cancel });
        AcceptButton = install;
        CancelButton = cancel;
        install.Click += delegate {
            desktop.Enabled = admin.Enabled = launch.Enabled = install.Enabled = cancel.Enabled = false;
            status.Text = "正在校验安装包完整性…";
            install.Text = "正在安装";
            worker.RunWorkerAsync();
        };
        FormClosing += delegate(object sender, FormClosingEventArgs e) { if (worker.IsBusy) e.Cancel = true; };
        worker.DoWork += delegate(object sender, DoWorkEventArgs e) {
            e.Result = Installer.Extract(root, worker.ReportProgress);
        };
        worker.ProgressChanged += delegate(object sender, ProgressChangedEventArgs e) {
            progress.Value = e.ProgressPercentage;
            status.Text = "正在安装程序文件…   " + progress.Value + "%";
        };
        worker.RunWorkerCompleted += Finish;
    }

    void AddOption(CheckBox option, string text, int top, bool selected)
    {
        option.Text = text;
        option.Checked = selected;
        option.AutoSize = true;
        option.Location = new Point(30, top);
        Controls.Add(option);
    }

    void Finish(object sender, RunWorkerCompletedEventArgs e)
    {
        if (e.Error != null)
        {
            progress.Value = 0;
            status.Text = "未完成安装，旧版本和作品已保留。";
            install.Text = "重试";
            desktop.Enabled = admin.Enabled = launch.Enabled = install.Enabled = cancel.Enabled = true;
            MessageBox.Show(this, e.Error.Message, "安装遇到问题", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }
        string exe = Path.Combine((string)e.Result, "Launcher.exe");
        var notices = new List<string>();
        string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        string desk = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        string menu = String.IsNullOrEmpty(programs) ? "" : Path.Combine(programs, Installer.Product);
        Link(menu, exe, "", notices);
        Link(menu, exe, "admin", notices);
        Link(menu, exe, "uninstall", notices);
        if (desktop.Checked) Link(desk, exe, "", notices);
        if (admin.Checked) Link(desk, exe, "admin", notices);
        progress.Value = 100;
        status.Text = install.Text = "安装完成";
        if (launch.Checked)
        {
            try { Process.Start(new ProcessStartInfo(exe) { WorkingDirectory = (string)e.Result, UseShellExecute = false }); }
            catch { notices.Add("无法自动打开工作台。"); }
        }
        if (notices.Count > 0 || !launch.Checked)
        {
            string message = notices.Count == 0 ? "可从开始菜单打开开源版。" :
                String.Join("\n", notices.ToArray()) + "\n\n请双击以下程序启动工作台。\n" + exe;
            MessageBox.Show(this, message, "安装完成", MessageBoxButtons.OK,
                notices.Count == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
        }
        Close();
    }

    void Link(string folder, string exe, string action, List<string> notices)
    {
        string label = Installer.Product + (action == "admin" ? " · 客户管理" : action == "uninstall" ? " · 卸载说明" : "");
        try
        {
            if (String.IsNullOrEmpty(folder)) throw new IOException();
            Directory.CreateDirectory(folder);
            string path = Path.Combine(folder, label + ".lnk");
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
            dynamic link = shell.CreateShortcut(path);
            if (File.Exists(path))
            {
                string prefix = Path.Combine(root, "versions") + "\\";
                if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0
                    || !((string)link.TargetPath).StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
                    || !String.Equals(Path.GetFileName((string)link.TargetPath), "Launcher.exe", StringComparison.OrdinalIgnoreCase)
                    || (string)link.Arguments != action)
                    throw new IOException();
            }
            link.TargetPath = exe;
            link.WorkingDirectory = Path.GetDirectoryName(exe);
            link.Arguments = action;
            link.Description = label;
            link.IconLocation = exe + ",0";
            link.Save();
        }
        catch { notices.Add("未创建快捷方式 “" + label + "”。"); }
    }
}
