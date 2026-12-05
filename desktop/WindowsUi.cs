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
    ComboBox browser = new ComboBox();
    CheckBox cli = new CheckBox();
    Button go = new Button();
    Label info = new Label();
    public SetupForm()
    {
        Text = "하루 비서 · 첫 설정";
        ClientSize = new Size(425, 220);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Malgun Gothic", 10);
        BackColor = Color.White;
        var label = new Label { Text = "비서를 열 브라우저", Left = 24, Top = 21, Width = 300 };
        Controls.Add(label);
        browser.SetBounds(24, 49, 370, 26);
        browser.DropDownStyle = ComboBoxStyle.DropDownList;
        browser.Items.AddRange(new object[] { "Microsoft Edge", "Google Chrome" });
        browser.SelectedIndex = Desktop.Browser("edge") != null ? 0 : 1;
        Controls.Add(browser);
        bool has = Desktop.Codex() != null;
        cli.Text = has ? "Codex CLI 설치됨" : "누락된 Codex CLI 설치";
        cli.Checked = !has;
        cli.Enabled = !has;
        cli.SetBounds(24, 90, 360, 25);
        Controls.Add(cli);
        info.SetBounds(24, 121, 370, 42);
        info.Text = "호환되는 프로그램은 그대로 사용합니다.";
        Controls.Add(info);
        go.Text = "비서 시작";
        go.SetBounds(280, 169, 115, 32);
        go.Click += async (s, e) => await Finish();
        Controls.Add(go);
        AcceptButton = go;
    }
    async Task Finish()
    {
        go.Enabled = false;
        browser.Enabled = false;
        try
        {
            string which = browser.SelectedIndex == 0 ? "edge" : "chrome";
            if (Desktop.Browser(which) == null)
            {
                info.Text = "선택한 브라우저를 설치하고 있습니다…";
                string pkg = which == "edge" ? "Microsoft.Edge" : "Google.Chrome";
                await Task.Run(
                    () =>
                    {
                        using (var p = Program.Start(
                                   "winget.exe", "install --id " + pkg +
                                                     " -e --accept-package-agreements --accept-source-agreements"))
                            p.WaitForExit();
                    });
                if (Desktop.Browser(which) == null)
                    throw new Exception("브라우저 설치를 확인하지 못했습니다. 설치된 브라우저를 선택해 주세요.");
            }
            if (cli.Checked)
            {
                info.Text = "Codex CLI를 내려받고 있습니다…";
                await Task.Run((Action)Desktop.InstallCodex);
            }
            Program.Call("settings", "browser", which);
            DialogResult = DialogResult.OK;
            Close();
        }
        catch (Exception ex)
        {
            info.Text = "설치 확인 필요";
            Program.Report(ex.Message + "\nCLI 설치를 해제하면 일정을 먼저 사용할 수 있습니다.");
        }
        finally
        {
            go.Enabled = true;
            browser.Enabled = true;
        }
    }
}
class Pet : Form
{
    NotifyIcon tray = new NotifyIcon();
    System.Windows.Forms.Timer poll = new System.Windows.Forms.Timer();
    string browser = "edge", theme = "codex", popupBrowser = "";
    Point dragStart, start;
    bool moved, dragging, first, loginActive;
    int tick = 0;
    IntPtr popupHandle = IntPtr.Zero;
    bool wasOpened;
    ToolStripMenuItem shortcuts = new ToolStripMenuItem("내 도구");
    string shortcutState = "";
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
        Text = "하루 비서 펫";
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
        shortcuts.Visible = false;
        menu.Items.Add(shortcuts);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("끝내기", null, (s, e) => Close());
        ContextMenuStrip = menu;
        tray.Text = "하루 비서";
        tray.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath) ?? SystemIcons.Application;
        tray.Visible = true;
        tray.ContextMenuStrip = menu;
        tray.DoubleClick += (s, e) => Popup();
        tray.BalloonTipClicked += (s, e) => Popup("calendar");
        MouseDown += (s, e) =>
        {
            if (e.Button != MouseButtons.Left)
                return;
            dragStart = Cursor.Position;
            start = Location;
            moved = false;
            dragging = true;
        };
        MouseMove += (s, e) =>
        {
            if (!dragging)
                return;
            Point p = Cursor.Position;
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
            poll.Dispose();
        };
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        var g = e.Graphics;
        g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        bool dark = theme == "dark";
        using (var bg = new SolidBrush(dark ? Color.FromArgb(47, 52, 65) : Color.FromArgb(232, 236, 247)))
            g.FillEllipse(bg, 2, 2, 56, 56);
        using (var b = new SolidBrush(dark ? Color.FromArgb(216, 222, 242) : Color.FromArgb(40, 42, 48)))
        {
            Point[] pts = { new Point(12, 29), new Point(17, 29), new Point(17, 21), new Point(23, 21),
                            new Point(23, 17), new Point(39, 17), new Point(39, 21), new Point(46, 21),
                            new Point(46, 28), new Point(50, 28), new Point(50, 44), new Point(45, 44),
                            new Point(45, 50), new Point(39, 50), new Point(39, 46), new Point(25, 46),
                            new Point(25, 50), new Point(18, 50), new Point(18, 44), new Point(12, 44) };
            g.FillPolygon(b, pts);
        }
        var eye = dark ? Brushes.Black : Brushes.White;
        g.FillRectangle(eye, 22, 29, 4, 6);
        g.FillRectangle(eye, 36, 29, 4, 6);
        g.FillRectangle(eye, 28, 38, 6, 2);
    }
    void Popup(string page = "home")
    {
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
                        if (p.MainWindowTitle.Contains("AI Labor Supporter") && p.MainWindowHandle != IntPtr.Zero)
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
            Program.Report("선택한 브라우저를 찾을 수 없습니다.");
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
            browser = (string)r["browser"];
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
                tray.ShowBalloonTip(8000, "일정 알림 · " + rows.Count + "건",
                                    String.Join("\n", rows.Take(3).Select(x => (string)x["title"])), ToolTipIcon.Info);
                Program.Call("native.ack", "alerts", rows);
            }
            var cmd = (Dictionary<string, object>)r["command"];
            if (cmd.ContainsKey("action"))
                HandleCommand(cmd);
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
    async void HandleCommand(Dictionary<string, object> c)
    {
        try
        {
            string a = (string)c["action"];
            if (a == "popup")
                Popup();
            if (a == "choose-folder")
                using (var dlg =
                           new FolderBrowserDialog { Description = "검색할 폴더 선택" }) if (dlg.ShowDialog(this) ==
                                                                                             DialogResult.OK)
                    Program.Call("settings", "search_folder", dlg.SelectedPath);
            if (a == "install-codex")
            {
                await Task.Run((Action)Desktop.InstallCodex);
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
        if (restore && MessageBox.Show(owner, "현재 일정, 대화, 도구 설정을 백업 시점으로 복원할까요?", "백업 복원",
                                       MessageBoxButtons.YesNo) != DialogResult.Yes)
            return;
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
                        Program.Call("native.restore", "path", tmp);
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
