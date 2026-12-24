using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyProduct("朝明AI 商家视频开源版")]
[assembly: AssemblyTitle("朝明AI 商家视频开源版")]
internal static class Launcher
{
    const string Product = "朝明AI 商家视频开源版";

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        try
        {
            string action = args.Length == 0 ? "open" : args[0];
            if (args.Length > 1 || (action != "open" && action != "admin" && action != "uninstall"))
                throw new ArgumentException("请从开始菜单打开工作台或客户管理。");
            string folder = AppDomain.CurrentDomain.BaseDirectory;
            if (action == "uninstall")
            {
                ShowRemovalGuide(folder);
                return 0;
            }
            foreach (string file in new[] { "run.py", @"runtime\pythonw.exe" })
                if (!File.Exists(Path.Combine(folder, file)))
                    throw new FileNotFoundException("缺少组件 " + file + "，请重新安装此版本。");

            var start = new ProcessStartInfo(Path.Combine(folder, @"runtime\pythonw.exe"),
                "-X utf8 run.py " + action) {
                WorkingDirectory = folder, UseShellExecute = false, CreateNoWindow = true
            };
            // Do not pass provider keys, proxy credentials, or a developer's Python setup to the app.
            var env = start.EnvironmentVariables;
            env.Clear();
            foreach (string key in new[] { "SystemRoot", "WINDIR", "SystemDrive", "COMSPEC", "TEMP", "TMP",
                "USERPROFILE", "LOCALAPPDATA", "APPDATA", "ProgramData", "ProgramFiles", "ProgramFiles(x86)",
                "HOMEDRIVE", "HOMEPATH", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "PATHEXT" })
            {
                string value = Environment.GetEnvironmentVariable(key);
                if (!String.IsNullOrEmpty(value)) env[key] = value;
            }
            env["PATH"] = String.Join(";", Path.Combine(folder, "tools"), Path.Combine(folder, "runtime"),
                Environment.SystemDirectory, Environment.GetFolderPath(Environment.SpecialFolder.Windows),
                Environment.GetEnvironmentVariable("PATH") ?? "");
            env["PYTHONNOUSERSITE"] = "1";
            env["PYTHONDONTWRITEBYTECODE"] = "1";
            using (Process child = Process.Start(start))
            {
                if (child == null || child.WaitForExit(30000) && child.ExitCode != 0)
                    throw new InvalidOperationException("未能打开工作台。请检查本机端口、默认浏览器和安装文件后重试。");
            }
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, Product, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static void ShowRemovalGuide(string folder)
    {
        DirectoryInfo versions = Directory.GetParent(folder.TrimEnd('\\'));
        if (versions == null || versions.Name != "versions")
            throw new InvalidOperationException("请从开始菜单选择“卸载说明”。");
        string message = "请先保存作品并退出工作台。\n\n"
            + "1. 打开程序目录，等本窗口关闭后，将需要移除的版本文件夹移到回收站。\n"
            + "2. 移除对应的桌面和开始菜单快捷方式。\n\n"
            + "请保留 versions 旁的 data 目录，其中存放作品和设置。"
            + "本操作只打开文件夹，不会自动删除任何文件。\n\n现在打开程序目录吗？";
        if (MessageBox.Show(message, Product + " · 卸载说明", MessageBoxButtons.YesNo,
            MessageBoxIcon.Information) == DialogResult.Yes)
            Process.Start(new ProcessStartInfo(versions.FullName) { UseShellExecute = true });
    }
}
