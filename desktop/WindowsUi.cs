using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace LaborSupporter
{
class SetupForm : Form
{
    readonly Button retry = new Button();
    readonly Label step = new Label();
    readonly Label info = new Label();
    bool configuring;

    public SetupForm()
    {
        Text = "하루 비서 · 첫 설정";
        ClientSize = new Size(495, 202);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Malgun Gothic", 10);
        BackColor = Color.White;
        step.Font = new Font(Font, FontStyle.Bold);
        step.SetBounds(24, 26, 445, 24);
        Controls.Add(step);
        info.SetBounds(24, 62, 445, 88);
        info.Text = "실행 환경을 확인하고 있습니다…";
        Controls.Add(info);
        retry.Text = "다시 확인";
        retry.SetBounds(348, 153, 116, 32);
        retry.Visible = false;
        retry.Click += async (s, e) => await Configure();
        Controls.Add(retry);
        Shown += async (s, e) => await Configure();
        FormClosing += (s, e) => e.Cancel = configuring;
    }

    async Task Configure()
    {
        configuring = true;
        retry.Visible = false;
        try
        {
            step.Text = "1 / 3  브라우저 확인";
            info.Text = "설치된 Edge 또는 Chrome을 찾고 있습니다.";
            if (Desktop.SavedPopupBrowser() == null)
            {
                string browser = Desktop.FindBrowser();
                if (browser == null)
                {
                    info.Text = "Microsoft Edge를 설치하고 있습니다…";
                    browser = await Task.Run(() => Desktop.InstallBrowser());
                }
                Program.Call("settings", "browser", browser);
            }
            step.Text = "2 / 3  AI 실행 환경 확인";
            info.Text = "설치된 Codex CLI를 확인하고 있습니다.";
            if (Desktop.Codex() == null)
            {
                info.Text = "Codex CLI를 설치하고 있습니다. 인터넷 속도에 따라 몇 분 걸릴 수 있습니다.";
                try
                {
                    await Task.Run((Action)Desktop.InstallCodex);
                }
                catch (Exception ex)
                {
                    Program.Report("AI 구성 요소를 설치하지 못했습니다.\n" + ex.Message +
                                   "\n일정과 수신함은 지금 사용할 수 있습니다. AI가 필요할 때 화면 상단의 Codex CLI → 설치 필요를 누르세요.");
                }
            }
            step.Text = "3 / 3  하루 비서 열기";
            info.Text = "오늘 화면을 준비하고 있습니다.";
            configuring = false;
            DialogResult = DialogResult.OK;
        }
        catch (Exception ex)
        {
            info.Text = ex.Message;
            retry.Visible = true;
        }
        finally
        {
            configuring = false;
        }
    }
}
class Pet : Form
{
    NotifyIcon tray = new NotifyIcon();
    readonly Image mascot = Image.FromFile(Path.Combine(Path.GetDirectoryName(Program.Installed), "app", "web", "haru.png"));
    System.Windows.Forms.Timer poll = new System.Windows.Forms.Timer();
    string theme = "codex", popupBrowser = "";
    bool petVisible = true;
    ToolStripMenuItem petToggle = new ToolStripMenuItem("바탕화면 펫 표시");
    Point dragStart, start;
    bool moved, dragging, first, loginActive;
    int tick = 0;
    IntPtr popupHandle = IntPtr.Zero;
    bool wasOpened;
    ToolStripMenuItem shortcuts = new ToolStripMenuItem("내 도구");
    string shortcutState = "";
    string notificationPage = "calendar";
    int hotkeyId;
    string requestedHotkey;
    string activeHotkey;
    [DllImport("user32.dll", SetLastError = true)]
    static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);
    [DllImport("user32.dll")]
    static extern bool UnregisterHotKey(IntPtr window, int id);
    [DllImport("user32.dll")]
    static extern bool SetForegroundWindow(IntPtr w);
    [DllImport("user32.dll")]
    static extern bool ShowWindow(IntPtr w, int cmd);
    [DllImport("user32.dll")]
    static extern bool IsWindow(IntPtr w);
    readonly bool openConnections;
    public Pet(bool open, bool openConnections)
    {
        first = open;
        this.openConnections = openConnections;
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        TopMost = true;
        StartPosition = FormStartPosition.Manual;
        Size = new Size(62, 62);
        BackColor = Color.Magenta;
        TransparencyKey = Color.Magenta;
        DoubleBuffered = true;
        Text = Program.IsPilot ? "하루 비서 시범판 펫" : "하루 비서 펫";
        AccessibleName = Text;
        Cursor = Cursors.Hand;
        var area = Screen.PrimaryScreen.WorkingArea;
        Location = new Point(area.Right - 92, area.Bottom - 104);
        string pos = Path.Combine(Program.Data, "pet-position.txt");
        if (File.Exists(pos))
        {
            string[] xy = File.ReadAllText(pos).Split(',');
            int x, y;
            if (xy.Length == 2 && Int32.TryParse(xy[0], out x) && Int32.TryParse(xy[1], out y) &&
                Screen.AllScreens.Any(sc => sc.WorkingArea.Contains(x + 30, y + 30)))
                Location = new Point(x, y);
        }
        var menu = new ContextMenuStrip();
        menu.Items.Add("비서 열기", null, (s, e) => Popup());
        menu.Items.Add("도구함", null, (s, e) => Popup("tools"));
        menu.Items.Add("설정", null, (s, e) => Popup("settings"));
        petToggle.Checked = true;
        petToggle.Click += (s, e) =>
        {
            try
            {
                Program.Call("settings", "pet_visible", !petVisible);
                ApplyPetVisibility(!petVisible);
            }
            catch { Program.Report("펫 표시 설정을 저장하지 못했습니다. 잠시 후 다시 시도해 주세요."); }
        };
        menu.Items.Add(petToggle);
        shortcuts.Visible = false;
        menu.Items.Add(shortcuts);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("끝내기", null, (s, e) => Close());
        ContextMenuStrip = menu;
        tray.Text = Program.IsPilot ? "하루 비서 시범판" : "하루 비서";
        tray.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath) ?? SystemIcons.Application;
        tray.Visible = true;
        tray.ContextMenuStrip = menu;
        tray.DoubleClick += (s, e) => Popup();
        tray.BalloonTipClicked += (s, e) => Popup(notificationPage);
        MouseDown += (s, e) =>
        {
            if (e.Button != MouseButtons.Left)
                return;
            dragStart = PointToScreen(e.Location);
            start = Location;
            moved = false;
            dragging = true;
        };
        MouseMove += (s, e) =>
        {
            if (!dragging)
                return;
            Point p = PointToScreen(e.Location);
            int dx = p.X - dragStart.X, dy = p.Y - dragStart.Y;
            if (Math.Abs(dx) + Math.Abs(dy) > 4)
                moved = true;
            if (moved)
                Location = new Point(start.X + dx, start.Y + dy);
        };
        MouseUp += (s, e) =>
        {
            if (e.Button != MouseButtons.Left)
                return;
            dragging = false;
            if (!moved)
                Popup();
            else
                File.WriteAllText(pos, Location.X + "," + Location.Y);
        };
        poll.Interval = 1100;
        poll.Tick += (s, e) => Poll();
        Shown += (s, e) =>
        {
            Poll();
            poll.Start();
        };
        FormClosed += (s, e) =>
        {
            poll.Stop();
            tray.Visible = false;
            tray.Dispose();
            mascot.Dispose();
            poll.Dispose();
        };
    }
    protected override void OnHandleDestroyed(EventArgs e)
    {
        if (hotkeyId != 0)
            UnregisterHotKey(Handle, hotkeyId);
        hotkeyId = 0;
        requestedHotkey = null;
        activeHotkey = null;
        base.OnHandleDestroyed(e);
    }
    protected override void WndProc(ref Message message)
    {
        if (message.Msg == 0x0312 && hotkeyId != 0 && message.WParam.ToInt32() == hotkeyId)
        {
            BeginInvoke(new Action(() => Popup()));
            return;
        }
        base.WndProc(ref message);
    }
    void ApplyHotkey(string choice)
    {
        if (choice == requestedHotkey)
            return;
        int previous = hotkeyId;
        bool registered = true;
        if (choice == "off")
            hotkeyId = 0;
        else if (choice != activeHotkey)
        {
            uint modifiers = 0x4002u | (choice.Contains("Alt") ? 1u : 4u);
            uint key = choice.EndsWith("Space") ? (uint)Keys.Space : (uint)Keys.H;
            int next = previous == 71 ? 72 : 71;
            registered = RegisterHotKey(Handle, next, modifiers, key);
            if (registered) hotkeyId = next;
        }
        if (registered)
        {
            if (previous != 0 && previous != hotkeyId) UnregisterHotKey(Handle, previous);
            activeHotkey = choice;
        }
        Program.Call("native.hotkey", "choice", choice, "registered", registered, "has_active", hotkeyId != 0);
        requestedHotkey = choice;
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        var g = e.Graphics;
        g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
        Color color;
        switch (theme)
        {
            case "lounge": color = Color.FromArgb(230, 238, 223); break;
            case "cobalt": color = Color.FromArgb(212, 227, 250); break;
            case "midnight": color = Color.FromArgb(74, 57, 101); break;
            case "desk": color = Color.FromArgb(237, 223, 202); break;
            case "dark": color = Color.FromArgb(52, 55, 62); break;
            default: color = Color.FromArgb(233, 237, 241); break;
        }
        using (var bg = new SolidBrush(color))
            g.FillEllipse(bg, 2, 2, 58, 58);
        g.DrawImage(mascot, 3, 2, 56, 58);
    }
    void Popup(string page = "home")
    {
        string browser = Desktop.SavedPopupBrowser() ?? Desktop.FindBrowser() ?? "edge";
        if (popupBrowser == browser && IsWindow(popupHandle))
        {
            Program.Call("native.navigate", "page", page);
            ShowWindow(popupHandle, 9);
            SetForegroundWindow(popupHandle);
            return;
        }
        if (wasOpened && popupBrowser == browser)
        {
            foreach (var p in Process.GetProcessesByName(browser == "edge" ? "msedge" : "chrome"))
                using (p)
                {
                    try
                    {
                        string title = p.MainWindowTitle;
                        if (title.Contains("AI Labor Supporter") && title.Contains("시범판") == Program.IsPilot &&
                            p.MainWindowHandle != IntPtr.Zero)
                        {
                            popupHandle = p.MainWindowHandle;
                            Program.Call("native.navigate", "page", page);
                            ShowWindow(popupHandle, 9);
                            SetForegroundWindow(popupHandle);
                            return;
                        }
                    }
                    catch
                    {
                    }
                }
        }
        string exe = Desktop.Browser(browser);
        if (exe == null)
        {
            string name = browser == "chrome" ? "Google Chrome" : "Microsoft Edge";
            Program.Report("설치된 " + name + " 브라우저를 찾을 수 없습니다. 설치한 뒤 비서 창을 다시 열어 주세요.");
            return;
        }
        string profile = Path.Combine(Program.Root, "browser", browser);
        using (var proc = Program.Start(exe,
                                        "--user-data-dir=" + Program.Quote(profile) +
                                            " --no-first-run --no-default-browser-check --app=" +
                                            Program.Quote(Program.Url + "/?page=" + page + "#key=" + Program.Token),
                                        false, false))
        {
        }
        wasOpened = true;
        popupBrowser = browser;
        popupHandle = IntPtr.Zero;
    }
    void ApplyPetVisibility(bool visible)
    {
        petVisible = visible;
        petToggle.Checked = visible;
        if (Visible != visible)
        {
            if (visible) Show();
            else Hide();
        }
    }
    void Poll()
    {
        try
        {
            if (Program.ConnectionsSignal.WaitOne(0))
                Popup("inbox");
            else if (Program.OpenSignal.WaitOne(0))
                Popup();
            if (tick++ % 3 != 0)
                return;
            var r = Program.Call("native.poll");
            ApplyPetVisibility(!r.ContainsKey("pet_visible") || (bool)r["pet_visible"]);
            ApplyHotkey((string)r["hotkey"]);
            string next = (string)r["theme"];
            if (next != theme)
            {
                theme = next;
                Invalidate();
            }
            if (first)
            {
                first = false;
                Popup(openConnections ? "inbox" : "home");
            }
            var available = ((IEnumerable)r["shortcuts"]).Cast<Dictionary<string, object>>().ToList();
            string signature = String.Join("|", available.Select(item => item["id"] + "/" + item["digest"]));
            if (signature != shortcutState)
            {
                shortcuts.DropDownItems.Clear();
                foreach (var item in available)
                {
                    string tool = (string)item["id"];
                    shortcuts.DropDownItems.Add((string)item["name"], null, (s, e) => Popup("chat&tool=" + tool));
                }
                shortcuts.Visible = available.Count > 0;
                shortcutState = signature;
            }
            var notes = ((IEnumerable)r["notes"]).Cast<Dictionary<string, object>>().ToList();
            if (notes.Count > 0)
            {
                tray.ShowBalloonTip(7000, "일정 준비 자료",
                                    Convert.ToString(notes[0]["name"]) + " 결과가 채팅에 있습니다.",
                                    ToolTipIcon.Info);
                Program.Call("native.ack", "notes", notes.Select(n => n["id"]).ToArray());
            }
            var alerts = (IEnumerable)r["alerts"];
            var rows = alerts.Cast<Dictionary<string, object>>().ToList();
            if (rows.Count > 0)
            {
                notificationPage = "calendar";
                tray.ShowBalloonTip(8000, "일정 알림 · " + rows.Count + "건",
                                    String.Join("\n", rows.Take(3).Select(x => (string)x["title"])), ToolTipIcon.Info);
                Program.Call("native.ack", "alerts", rows);
            }
            var daily = (Dictionary<string, object>)r["daily"];
            var desk = (Dictionary<string, object>)r["desk_notices"];
            var followups = ((IEnumerable)desk["alerts"]).Cast<Dictionary<string, object>>().ToList();
            var laws = ((IEnumerable)desk["laws"]).Cast<Dictionary<string, object>>().ToList();
            var review = (Dictionary<string, object>)desk["review"];
            if (daily.ContainsKey("day") && rows.Count == 0 && notes.Count == 0)
            {
                notificationPage = "home";
                tray.ShowBalloonTip(9000, "하루 업무 요약", Convert.ToString(daily["text"]), ToolTipIcon.Info);
                Program.Call("native.ack", "daily", daily["day"]);
            }
            else if (rows.Count == 0 && notes.Count == 0 && (followups.Count > 0 || laws.Count > 0 || review.ContainsKey("day")))
            {
                notificationPage = "home";
                string text = followups.Count > 0
                    ? String.Join("\n", followups.Take(3).Select(x => Convert.ToString(x["title"])))
                    : laws.Count > 0
                        ? String.Join("\n", laws.Select(x => Convert.ToString(x["title"])))
                        : Convert.ToString(review["text"]);
                string title = followups.Count > 0 ? "회신 확인 기한" : laws.Count > 0 ? "관심 법령 변경" : "오늘의 확인함";
                tray.ShowBalloonTip(9000, title, text, ToolTipIcon.Info);
                Program.Call("native.desk_ack", "alerts", followups.Select(x => x["id"]).ToArray(),
                             "laws", followups.Count == 0 ? laws.Select(x => x["id"]).ToArray() : new object[0],
                             "day", followups.Count == 0 && laws.Count == 0 ? review["day"] : "");
            }
            var cmd = (Dictionary<string, object>)r["command"];
            if (cmd.ContainsKey("action"))
                HandleCommand(cmd, (string)r["browser"]);
        }
        catch (Exception ex)
        {
            if (Program.Server.HasExited)
            {
                poll.Stop();
                Program.Report("로컬 서비스가 종료되었습니다. 시작 메뉴에서 다시 실행해 주세요.");
                Close();
            }
            else
                Debug.WriteLine(ex.Message);
        }
    }
    async void HandleCommand(Dictionary<string, object> c, string browser)
    {
        try
        {
            string a = (string)c["action"];
            if (a == "research-browser")
            {
                bool opened = false;
                try
                {
                    Desktop.OpenResearch(browser, (string)c["url"]);
                    opened = true;
                }
                catch (Exception ex)
                {
                    Debug.WriteLine(ex.GetType().Name);
                }
                Program.Call("native.research_result", "id", c["id"], "opened", opened);
                return;
            }
            if (a == "popup")
                Popup(c.ContainsKey("page") && (string)c["page"] == "settings" ? "settings" : "home");
            if (a == "choose-folder")
                using (var dlg =
                           new FolderBrowserDialog { Description = "검색할 폴더 선택" }) if (dlg.ShowDialog(this) ==
                                                                                             DialogResult.OK)
                    Program.Call("settings", "search_folder", dlg.SelectedPath);
            if (a == "install-codex")
            {
                await Task.Run((Action)Desktop.InstallCodex);
                Program.Call("native.auth_changed");
                Program.Report("Codex CLI 설치를 확인했습니다.");
            }
            if (a == "codex-login" && !loginActive)
            {
                var exe = Desktop.Codex();
                if (exe == null)
                    throw new Exception("먼저 Codex CLI를 설치해 주세요.");
                loginActive = true;
                try
                {
                    await Task.Run(() =>
                                   { using (var p = Program.Start(exe, "login", true, false)) p.WaitForExit(); });
                }
                finally
                {
                    loginActive = false;
                    Program.Call("native.auth_changed");
                }
            }
            if (a == "backup" || a == "restore")
                Backup.Run(this, a == "restore");
            if (a == "upgrade")
            {
                string file = (string)c["path"];
                Program.Start(file, "--wait-pid " + Process.GetCurrentProcess().Id);
                Close();
            }
        }
        catch (Exception ex)
        {
            Program.Report(ex.Message);
        }
    }
}

static class Backup
{
    static byte[] Random(int len)
    {
        var b = new byte[len];
        using (var r = RandomNumberGenerator.Create()) r.GetBytes(b);
        return b;
    }
    static byte[] Transform(byte[] data, byte[] key, byte[] iv, bool decrypt)
    {
        using (var aes = Aes.Create())
        {
            aes.Key = key;
            aes.IV = iv;
            using (var t = decrypt ? aes.CreateDecryptor()
                                   : aes.CreateEncryptor()) return t.TransformFinalBlock(data, 0, data.Length);
        }
    }
    static string Password(Form owner, bool restore)
    {
        using (var f = new Form { Text = restore ? "백업 암호 입력" : "백업 암호 설정", ClientSize = new Size(330, 116),
                                  FormBorderStyle = FormBorderStyle.FixedDialog,
                                  StartPosition = FormStartPosition.CenterParent })
        {
            var field = new TextBox { Left = 15, Top = 18, Width = 295, UseSystemPasswordChar = true };
            var ok = new Button { Text = "확인", Left = 220, Top = 60, DialogResult = DialogResult.OK };
            f.Controls.Add(field);
            f.Controls.Add(ok);
            f.AcceptButton = ok;
            if (f.ShowDialog(owner) != DialogResult.OK)
                return null;
            if (field.Text.Length < 8)
                throw new Exception("백업 암호는 8자 이상으로 설정해 주세요.");
            return field.Text;
        }
    }
    internal static void Run(Form owner, bool restore)
    {
        string path;
        using (FileDialog d = restore ? (FileDialog) new OpenFileDialog() : new SaveFileDialog())
        {
            d.Filter = "하루 비서 백업 (*.albackup)|*.albackup";
            d.FileName = restore ? "" : "하루비서-" + DateTime.Today.ToString("yyyy-MM-dd") + ".albackup";
            if (d.ShowDialog(owner) != DialogResult.OK)
                return;
            path = d.FileName;
        }
        string password = Password(owner, restore);
        if (password == null)
            return;
        string tmp = Path.Combine(Program.Data, Guid.NewGuid().ToString("N") + ".sqlite3");
        try
        {
            byte[] salt, iv, body = null, tag = null, packed = null;
            if (restore)
            {
                if (new FileInfo(path).Length > 128000000)
                    throw new Exception("복원 가능한 크기를 초과했습니다.");
                packed = File.ReadAllBytes(path);
                if (packed.Length < 84 || Encoding.ASCII.GetString(packed, 0, 4) != "ALS1")
                    throw new Exception("지원하는 백업 파일이 아닙니다.");
                salt = packed.Skip(4).Take(16).ToArray();
                iv = packed.Skip(20).Take(16).ToArray();
                tag = packed.Skip(packed.Length - 32).ToArray();
                body = packed.Skip(36).Take(packed.Length - 68).ToArray();
            }
            else
            {
                salt = Random(16);
                iv = Random(16);
                Program.Call("native.backup", "path", tmp);
            }
            using (var derive = new Rfc2898DeriveBytes(password, salt, 220000, HashAlgorithmName.SHA256))
            {
                var key = derive.GetBytes(32);
                using (var mac = new HMACSHA256(derive.GetBytes(32)))
                {
                    if (restore)
                    {
                        var expected = mac.ComputeHash(packed, 0, packed.Length - 32);
                        int diff = 0;
                        for (int i = 0; i < tag.Length; i++)
                            diff |= expected[i] ^ tag[i];
                        if (diff != 0)
                            throw new Exception("암호가 다르거나 백업이 손상되었습니다.");
                        File.WriteAllBytes(tmp, Transform(body, key, iv, true));
                        var preview = Program.Call("native.backup_preview", "path", tmp);
                        string summary = String.Format(
                            "일정 {0}건 · 대화 {1}개 · 메모 {2}건\n수신함 자료 {3}건 · 도구 {4}개\n노무자문 {5}건 · 참고 자문 {6}건",
                            preview["tasks"], preview["messages"], preview["memos"], preview["inbox"],
                            preview["tools"], preview["advisory_cases"], preview["advisory_examples"]);
                        summary += "\n메모 사진 " + preview["memo_photos"] + "장";
                        if (Convert.ToInt32(preview["unreadable"]) > 0)
                            summary += "\n\n이 Windows 계정에서 읽을 수 없는 암호화 항목 " + preview["unreadable"] + "건은 건너뜁니다.";
                        summary += "\n\n현재 데이터를 백업 시점으로 복원합니다. 계정 연결과 PC 검색 폴더는 설정에서 확인하세요.";
                        if (MessageBox.Show(owner, summary, "복원할 데이터 확인", MessageBoxButtons.YesNo,
                                            MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                            return;
                        Program.Call("native.restore", "path", tmp);
                        Program.Call("native.navigate", "page", "home");
                    }
                    else
                    {
                        body = Transform(File.ReadAllBytes(tmp), key, iv, false);
                        var frame = Encoding.ASCII.GetBytes("ALS1").Concat(salt).Concat(iv).Concat(body).ToArray();
                        string staging = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
                        try
                        {
                            File.WriteAllBytes(staging, frame.Concat(mac.ComputeHash(frame)).ToArray());
                            if (File.Exists(path))
                                File.Replace(staging, path, null);
                            else
                                File.Move(staging, path);
                        }
                        finally
                        {
                            if (File.Exists(staging))
                                File.Delete(staging);
                        }
                    }
                }
            }
            Program.Report(restore ? "백업을 복원했습니다. 검색 폴더를 확인해 주세요." : "암호화 백업을 저장했습니다.");
        }
        finally
        {
            if (File.Exists(tmp))
                File.Delete(tmp);
        }
    }
}
}
