using System;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Text;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace LaborSupporter
{
static class Program
{
    internal const string Title = "하루 비서";
#if PILOT
    internal static readonly bool IsPilot = true;
#else
    internal static readonly bool IsPilot = false;
#endif
    internal static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 2500000 };
    internal static string Root, Data, Version, Installed, Token, Native, Url;
    internal static Process Server;
    internal static bool Testing, CustomInstall;
    internal static EventWaitHandle OpenSignal, ConnectionsSignal;
    static string runDir, previous;
    internal static string Quote(string s)
    {
        return "\"" + s.Replace("\"", "") + "\"";
    }
    static string ResourceText(string name)
    {
        using (var s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name)) using (
            var r = new StreamReader(s)) return r.ReadToEnd()
            .Trim();
    }
    internal static Process Start(string file, string args, bool shell = false, bool hidden = true)
    {
        var info = new ProcessStartInfo(file, args) { UseShellExecute = shell, CreateNoWindow = hidden };
        if (hidden)
            info.WindowStyle = ProcessWindowStyle.Hidden;
        return Process.Start(info);
    }
    static string RandomToken()
    {
        byte[] bytes = new byte[32];
        using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(bytes);
        return BitConverter.ToString(bytes).Replace("-", "");
    }
    internal static void Report(string msg)
    {
        MessageBox.Show(msg, Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
    }
    internal static Dictionary<string, object> Call(string op, params object[] fields)
    {
        var d = new Dictionary<string, object> { { "op", op } };
        for (int i = 0; i < fields.Length; i += 2)
            d[(string)fields[i]] = fields[i + 1];
        using (var wc = new WebClient())
        {
            wc.Encoding = Encoding.UTF8;
            wc.Proxy = null;
            wc.Headers["Content-Type"] = "application/json";
            wc.Headers["Authorization"] = "Bearer " + Token;
            wc.Headers["X-Native"] = Native;
            return Json.Deserialize<Dictionary<string, object>>(wc.UploadString(Url + "/api", Json.Serialize(d)));
        }
    }
    static void Extract(string dest)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(dest));
        string tmp = dest + ".new-" + Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(tmp);
        try
        {
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("bundle.zip")) using (
                var zip = new ZipArchive(stream, ZipArchiveMode.Read))
            {
                foreach (var ent in zip.Entries)
                {
                    string target = Path.GetFullPath(Path.Combine(tmp, ent.FullName));
                    if (!target.StartsWith(tmp + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException();
                    if (String.IsNullOrEmpty(ent.Name))
                    {
                        Directory.CreateDirectory(target);
                        continue;
                    }
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    ent.ExtractToFile(target);
                }
            }
            File.Copy(Application.ExecutablePath, Path.Combine(tmp, "Supporter.exe"));
            try
            {
                Directory.Move(tmp, dest);
            }
            catch (IOException)
            {
                if (!File.Exists(Path.Combine(dest, "Supporter.exe")))
                    throw;
            }
        }
        finally
        {
            if (Directory.Exists(tmp))
                Directory.Delete(tmp, true);
        }
    }
    static void Register()
    {
        if (Testing || CustomInstall)
            return;
        if (!IsPilot)
            using (var k = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run"))
                k.SetValue("AILaborSupporter", Quote(Installed) + " --background");
        string dir = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        string link = Path.Combine(dir, IsPilot ? "하루 비서 시범판.lnk" : "하루 비서.lnk");
        var type = Type.GetTypeFromProgID("WScript.Shell");
        if (type != null)
        {
            dynamic w = Activator.CreateInstance(type);
            dynamic l = w.CreateShortcut(link);
            l.TargetPath = Installed;
            l.WorkingDirectory = runDir;
            l.Save();
        }
    }
    static void Boot(bool background)
    {
        string ready = Path.Combine(Data, "ready-" + Guid.NewGuid().ToString("N") + ".txt");
        Token = RandomToken();
        Native = RandomToken();
        var info =
            new ProcessStartInfo(Path.Combine(runDir, "runtime", "python.exe"),
                                 "-B -u " + Quote(Path.Combine(runDir, "app", "main.py")) + " --data " + Quote(Data) +
                                     " --ready " + Quote(ready) + (background ? "" : " --no-background")) {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = runDir, RedirectStandardError = true
            };
        info.EnvironmentVariables["SUPPORTER_TOKEN"] = Token;
        info.EnvironmentVariables["SUPPORTER_NATIVE"] = Native;
        info.EnvironmentVariables["SUPPORTER_ROOT"] = Root;
        info.EnvironmentVariables["SUPPORTER_UPDATE_CHANNEL"] = IsPilot ? "pilot" : "release";
        Server = Process.Start(info);
        var errors = new StringBuilder();
        Server.ErrorDataReceived += (sender, e) =>
        {
            if (e.Data != null && errors.Length < 2000)
                errors.AppendLine(e.Data);
        };
        Server.BeginErrorReadLine();
        for (int i = 0; i < 240 && !File.Exists(ready); i++)
        {
            if (Server.HasExited)
                throw new Exception("로컬 서비스 시작 실패. " + errors.ToString());
            Thread.Sleep(50);
        }
        if (!File.Exists(ready))
            throw new TimeoutException("로컬 서비스가 응답하지 않습니다.");
        Url = "http://127.0.0.1:" + Int32.Parse(File.ReadAllText(ready));
        File.Delete(ready);
        Call("state");
    }
    internal static void StopServer()
    {
        if (Server != null)
        {
            try
            {
                if (!Server.HasExited)
                {
                    Server.Kill();
                    Server.WaitForExit(5000);
                }
            }
            catch
            {
            }
            Server.Dispose();
            Server = null;
        }
    }
    static string One(string[] args, string flag)
    {
        int i = Array.IndexOf(args, flag);
        return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
    }
    static string InstanceId(string root)
    {
        using (var hash = SHA256.Create())
            return BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(root))).Replace("-", "").Substring(0, 16);
    }
    static bool ClaimInstance(string id, Stack<Mutex> owned)
    {
        var mutex = new Mutex(false, @"Local\LaborSupporter-" + id);
        try
        {
            if (!mutex.WaitOne(0))
            {
                mutex.Dispose();
                return false;
            }
        }
        catch (AbandonedMutexException) { }
        owned.Push(mutex);
        return true;
    }
    static void ReleaseInstances(Stack<Mutex> owned)
    {
        while (owned.Count > 0)
            using (var mutex = owned.Pop())
                mutex.ReleaseMutex();
    }
    static bool NotifyInstance(string id, bool connections)
    {
        string prefix = connections ? @"Local\LaborSupporterConnections-" : @"Local\LaborSupporterOpen-";
        EventWaitHandle signal;
        if (!EventWaitHandle.TryOpenExisting(prefix + id, out signal))
            return false;
        using (signal)
            return signal.Set();
    }
    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
        string smoke = One(args, "--self-test");
        Testing = smoke != null;
        string custom = Environment.GetEnvironmentVariable("SUPPORTER_ROOT");
        CustomInstall = !String.IsNullOrEmpty(custom);
        string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string releaseRoot = Path.Combine(local, "AI Labor Supporter");
        string pilotRoot = Path.Combine(local, "AI Labor Supporter Pilot");
        if (IsPilot && String.IsNullOrEmpty(custom))
            custom = pilotRoot;
        Root = Path.GetFullPath(smoke ?? custom ?? releaseRoot);
        Data = Path.Combine(Root, "data");
        Directory.CreateDirectory(Data);
        Version = ResourceText("version");
        runDir = Path.Combine(Root, "versions", Version);
        Installed = Path.Combine(runDir, "Supporter.exe");
        string id = InstanceId(Root);
        bool defaultInstall = !Testing && !CustomInstall;
        // Claim both default roots in the same order, including the names used by older releases.
        string[] instances = defaultInstall ? new[] { InstanceId(releaseRoot), InstanceId(pilotRoot) } : new[] { id };
        var owned = new Stack<Mutex>();
        try
        {
            string wait = One(args, "--wait-pid");
            int old;
            if (Int32.TryParse(wait, out old))
                try
                {
                    using (var p = Process.GetProcessById(old)) if (!p.WaitForExit(20000)) throw new TimeoutException(
                        "이전 비서가 종료되지 않았습니다.");
                }
                catch (ArgumentException)
                {
                }
            foreach (string instance in instances)
                if (!ClaimInstance(instance, owned))
                {
                    // Older pilot builds can be open when the existing release upgrades itself.
                    // Complete that restart; the pilot can be closed independently.
                    if (!IsPilot && instance != id && wait != null)
                        break;
                    if (!args.Contains("--background"))
                    {
                        bool connections = args.Contains("--connections");
                        if (!NotifyInstance(id, connections))
                            foreach (string alternate in instances.Where(other => other != id))
                                if (NotifyInstance(alternate, connections))
                                    break;
                    }
                    return 0;
                }
            OpenSignal = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\LaborSupporterOpen-" + id);
            ConnectionsSignal = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\LaborSupporterConnections-" + id);
            string currentFile = Path.Combine(Root, "current.txt");
            previous = File.Exists(currentFile) ? File.ReadAllText(currentFile).Trim() : "";
            System.Version pv;
            if (!Testing && System.Version.TryParse(previous, out pv) && pv > new System.Version(Version))
            {
                string newer = Path.Combine(Root, "versions", previous, "Supporter.exe");
                if (File.Exists(newer))
                {
                    ReleaseInstances(owned);
                    Start(newer, args.Contains("--connections") ? "--connections" : args.Contains("--background") ? "--background" : "");
                    return 0;
                }
            }
            if (!File.Exists(Installed))
                Extract(runDir);
            Boot(!Testing);
            if (Testing)
            {
                var saved = Call("task.save", "title", "설치 검증", "status", "open");
                Call("task.delete", "id", saved["id"]);
                File.WriteAllText(Path.Combine(Root, "smoke-ok.txt"), Version + " / " + Url, Encoding.UTF8);
                return 0;
            }
            bool setup = !File.Exists(Path.Combine(Root, "setup-v1.ok"));
            if (setup)
            {
                using (var form = new SetupForm())
                {
                    if (form.ShowDialog() != DialogResult.OK)
                        return 0;
                }
                File.WriteAllText(Path.Combine(Root, "setup-v1.ok"), "1");
            }
            Register();
            File.WriteAllText(currentFile, Version);
            using (var pet = new Pet(!args.Contains("--background") || setup, args.Contains("--connections"))) Application.Run(pet);
            return 0;
        }
        catch (Exception e)
        {
            StopServer();
            File.WriteAllText(Path.Combine(Data, "startup-error.txt"), e.ToString(), Encoding.UTF8);
            System.Version oldVersion;
            if (!Testing && !String.IsNullOrWhiteSpace(previous) && previous != Version &&
                System.Version.TryParse(previous, out oldVersion))
            {
                string oldPath = Path.Combine(Root, "versions", previous, "Supporter.exe");
                if (File.Exists(oldPath))
                {
                    string backup = Path.Combine(Data, "before-update.sqlite3"),
                           db = Path.Combine(Data, "assistant.sqlite3");
                    if (File.Exists(backup))
                    {
                        foreach (string ext in new[] { "-wal", "-shm" })
                            if (File.Exists(db + ext))
                                File.Delete(db + ext);
                        File.Copy(backup, db, true);
                    }
                    File.WriteAllText(Path.Combine(Data, "failed-release.txt"), "v" + Version);
                    File.WriteAllText(Path.Combine(Root, "current.txt"), previous);
                    Start(oldPath, "--wait-pid " + Process.GetCurrentProcess().Id);
                }
            }
            if (!Testing)
                Report("비서를 시작하지 못했습니다.\n" + e.Message);
            return 1;
        }
        finally
        {
            StopServer();
            if (OpenSignal != null)
                OpenSignal.Dispose();
            if (ConnectionsSignal != null)
                ConnectionsSignal.Dispose();
            ReleaseInstances(owned);
        }
    }
}

static class Desktop
{
    const string CodexEntrypoint = "codex-x86_64-pc-windows-msvc.exe";
    static readonly object CodexInstallLock = new object();

    internal static string FindBrowser()
    {
        return new[] { "edge", "chrome" }.FirstOrDefault(id => Browser(id) != null);
    }

    internal static string SavedPopupBrowser()
    {
        return (string)Program.Call("native.popup_browser")["browser"];
    }

    internal static void OpenResearch(string browser, string address)
    {
        string exe = Browser(browser);
        if (exe == null)
            throw new InvalidOperationException("선택한 브라우저를 찾을 수 없습니다.");
        Uri url;
        if (!Uri.TryCreate(address, UriKind.Absolute, out url) || url.Scheme != Uri.UriSchemeHttps ||
            !String.IsNullOrEmpty(url.UserInfo))
            throw new ArgumentException("공식 HTTPS 주소가 필요합니다.");
        string profile = Path.Combine(Program.Root, "browser", "research-" + browser);
        // Chromium hands subsequent launches with this user-data directory to the existing process.
        using (var process = Program.Start(
                   exe, "--user-data-dir=" + Program.Quote(profile) +
                        " --no-first-run --no-default-browser-check -- " + Program.Quote(url.AbsoluteUri),
                   false, false))
        {
            if (process == null)
                throw new InvalidOperationException("조사용 브라우저를 시작하지 못했습니다.");
        }
    }

    internal static string InstallBrowser()
    {
        var installed = FindBrowser();
        if (installed != null)
            return installed;
        try
        {
            using (var p = Program.Start(
                       "winget.exe", "install --id Microsoft.Edge --exact --source winget --silent --no-upgrade " +
                                     "--accept-package-agreements --accept-source-agreements --disable-interactivity"))
            {
                p.WaitForExit();
            }
        }
        catch (System.ComponentModel.Win32Exception)
        {
            throw new Exception("Windows에서 WinGet을 실행할 수 없습니다. Edge 또는 Chrome을 설치한 뒤 ‘다시 확인’을 누르세요.");
        }
        installed = FindBrowser();
        if (installed == null)
            throw new Exception("Edge 설치를 확인하지 못했습니다. 인터넷과 설치 권한을 확인하거나 Edge 또는 Chrome을 설치한 뒤 ‘다시 확인’을 누르세요.");
        return installed;
    }

    internal static string Browser(string id)
    {
        string part =
            id == "chrome" ? @"Google\Chrome\Application\chrome.exe" : @"Microsoft\Edge\Application\msedge.exe";
        foreach (string root in new[] { Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                                        Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                                        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) })
        {
            string p = Path.Combine(root, part);
            if (File.Exists(p))
                return p;
        }
        return null;
    }
    internal static string Codex()
    {
        string packaged = Path.Combine(Program.Root, "bin", "codex", CodexEntrypoint);
        if (File.Exists(packaged))
            return packaged;

        var bins =
            new List<string> { Path.Combine(Program.Root, "bin"),
                               Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                            @"Programs\OpenAI\Codex\bin") };
        bins.AddRange((Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'));
        foreach (string dir in bins)
        {
            try
            {
                string f = Path.Combine(dir, "codex.exe");
                if (File.Exists(f))
                    return f;
            }
            catch
            {
            }
        }
        return null;
    }
    internal static void InstallCodex()
    {
        lock (CodexInstallLock)
        {
            if (Codex() == null)
                DownloadCodex();
        }
    }

    static void DownloadCodex()
    {
        const string file = CodexEntrypoint + ".zip";
        string bin = Path.Combine(Program.Root, "bin");
        Directory.CreateDirectory(bin);
        string tmp = Path.Combine(bin, Guid.NewGuid().ToString("N") + ".zip");
        try
        {
            using (var web = new WebClient())
            {
                web.Headers["User-Agent"] = "AI-Labor-Supporter";
                var meta = Program.Json.Deserialize<Dictionary<string, object>>(
                    web.DownloadString("https://api.github.com/repos/openai/codex/releases/latest"));
                var assets = (IEnumerable)meta["assets"];
                Dictionary<string, object> match = null;
                foreach (Dictionary<string, object> a in assets)
                    if ((string)a["name"] == file)
                    {
                        match = a;
                        break;
                    }
                if (match == null || !Convert.ToString(match["digest"]).StartsWith("sha256:"))
                    throw new Exception("배포 검증 정보를 찾을 수 없습니다.");
                web.DownloadFile((string)match["browser_download_url"], tmp);
                using (var sha = SHA256.Create()) using (var stream = File.OpenRead(tmp))
                {
                    string dig = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
                    if ("sha256:" + dig != (string)match["digest"])
                        throw new Exception("CLI 다운로드 검증 실패");
                }
                InstallCodexPackage(tmp, bin);
            }
        }
        finally
        {
            if (File.Exists(tmp))
                File.Delete(tmp);
        }
    }

    static void InstallCodexPackage(string archive, string bin)
    {
        string staging = Path.Combine(bin, ".codex-" + Guid.NewGuid().ToString("N"));
        try
        {
            // Keep the official package layout so the CLI can locate its Windows helpers.
            ZipFile.ExtractToDirectory(archive, staging);
            if (!File.Exists(Path.Combine(staging, CodexEntrypoint)))
                throw new Exception("공식 Codex CLI 압축 파일에서 실행 파일을 찾지 못했습니다.");
            Directory.Move(staging, Path.Combine(bin, "codex"));
        }
        finally
        {
            if (Directory.Exists(staging))
                Directory.Delete(staging, true);
        }
    }
}
}
