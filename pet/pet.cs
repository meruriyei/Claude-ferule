// The pet on Windows: the same girl, whip and wall as web/, drawn with WPF, because the system can compile this by itself.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Media;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Effects;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using Forms = System.Windows.Forms;
using Map = System.Collections.Generic.Dictionary<string, object>;
using Path = System.IO.Path;

static class Native {
    [StructLayout(LayoutKind.Sequential)] public struct Rect { public int L, T, R, B; public int W { get { return R - L; } } public int H { get { return B - T; } } }
    [StructLayout(LayoutKind.Sequential)] public struct Spot { public int X, Y; }
    public delegate bool Each(IntPtr w, IntPtr p);
    [DllImport("user32")] public static extern bool EnumWindows(Each f, IntPtr p);
    [DllImport("user32")] public static extern bool IsWindowVisible(IntPtr w);
    [DllImport("user32")] public static extern bool IsIconic(IntPtr w);
    [DllImport("user32")] public static extern bool GetWindowRect(IntPtr w, out Rect r);
    [DllImport("user32")] public static extern uint GetWindowThreadProcessId(IntPtr w, out uint pid);
    [DllImport("user32", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr w, StringBuilder s, int n);
    [DllImport("user32")] public static extern IntPtr GetWindow(IntPtr w, uint what);
    [DllImport("user32")] public static extern bool SetWindowPos(IntPtr w, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32")] public static extern int GetWindowLong(IntPtr w, int i);
    [DllImport("user32")] public static extern int SetWindowLong(IntPtr w, int i, int v);
    [DllImport("user32")] public static extern bool GetCursorPos(out Spot p);
    [DllImport("user32")] public static extern bool SetForegroundWindow(IntPtr w);
    [DllImport("dwmapi")] public static extern int DwmGetWindowAttribute(IntPtr w, int a, out int v, int n);
    public const uint NoSize = 1, NoMove = 2, NoZorder = 4, NoActivate = 16;
    public static readonly IntPtr Top = IntPtr.Zero, TopMost = new IntPtr(-1), NotTopMost = new IntPtr(-2);
    public static int Style(IntPtr w) { return GetWindowLong(w, -20); }
    public static void Style(IntPtr w, int bit, bool on) { int s = Style(w), v = on ? s | bit : s & ~bit; if (v != s) SetWindowLong(w, -20, v); }
}

/// What she remembers between two starts.
class Memory {
    readonly string file;
    readonly Map all;
    public Memory(string path) {
        file = path;
        try { all = Json.Read(File.ReadAllText(path)) as Map; } catch (Exception) { }
        all = all ?? new Map();
    }
    public object this[string k] {
        get { object v; return all.TryGetValue(k, out v) ? v : null; }
        set { all[k] = value; try { File.WriteAllText(file + ".new", new JavaScriptSerializer().Serialize(all)); File.Copy(file + ".new", file, true); File.Delete(file + ".new"); } catch (IOException) { } }
    }
}

static class Json {
    public static object Read(string s) { return new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.DeserializeObject(s); }
    public static object Get(object o, string k) { var m = o as Map; object v; return m != null && m.TryGetValue(k, out v) ? v : null; }
    public static string Text(object o, string k) { return Get(o, k) as string ?? ""; }
    public static bool Is(object o, string k) { var v = Get(o, k); return v is bool && (bool)v; }
    public static double Num(object v, double other = 0) { return v == null || v is string || v is bool ? other : Convert.ToDouble(v, CultureInfo.InvariantCulture); }
    public static List<object> List(object v) { var e = v as IEnumerable; return e == null || v is string ? new List<object>() : e.Cast<object>().ToList(); }
}

/// Talks to whip.py.
static class Server {
    public static string Base;
    public static void Ask(string path, string body, Action<object> done) {
        var ui = Dispatcher.CurrentDispatcher;
        ThreadPool.QueueUserWorkItem(_ => {
            object found = null;
            try {
                using (var c = new WebClient { Proxy = null, Encoding = Encoding.UTF8 }) {
                    if (body != null) c.Headers["X-Ferule"] = "1";
                    found = Json.Read(body == null ? c.DownloadString(Base + path) : c.UploadString(Base + path, body));
                }
            } catch (Exception) { }     // the server stopped, or the answer was cut off
            ui.BeginInvoke(new Action(() => done(found)));
        });
    }
}

/// Everything heard is synthesised.
class Sounds {
    const int Rate = 44100;
    readonly Random r = new Random();
    public bool Quiet;
    SoundPlayer player;
    void Noise(double[] to, double len, double freq, double q, double vol, string type, double slide) {
        int n = (int)(Rate * len);
        double x1 = 0, x2 = 0, y1 = 0, y2 = 0, b0 = 0, b1 = 0, b2 = 0, a1 = 0, a2 = 0;
        for (int i = 0; i < n && i < to.Length; i++) {
            if (i % 32 == 0) {
                double w = 2 * Math.PI * Math.Min(freq * Math.Pow(slide, (double)i / n), Rate * .49) / Rate, cos = Math.Cos(w);
                double alpha = Math.Sin(w) / (2 * (type == "bandpass" ? q : Math.Pow(10, q / 20))), a0 = 1 + alpha;
                if (type == "bandpass") { b0 = alpha / a0; b1 = 0; b2 = -b0; }
                else if (type == "highpass") { b0 = b2 = (1 + cos) / 2 / a0; b1 = -(1 + cos) / a0; }
                else { b0 = b2 = (1 - cos) / 2 / a0; b1 = (1 - cos) / a0; }
                a1 = -2 * cos / a0; a2 = (1 - alpha) / a0;
            }
            double x = (r.NextDouble() * 2 - 1) * Math.Pow(1 - (double)i / n, 3), y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
            x2 = x1; x1 = x; y2 = y1; y1 = y;
            to[i] += y * vol;
        }
    }
    void Squeak(double[] to) {
        double f = 620 + r.NextDouble() * 200, phase = 0;
        for (int i = 0; i < Rate * .22 && i < to.Length; i++) {
            double t = (double)i / Rate, now = t < .07 ? f * Math.Pow(1.7, t / .07) : f * 1.7 * Math.Pow(.8 / 1.7, Math.Min(1, (t - .07) / .13));
            double v = t < .02 ? .0001 * Math.Pow(1200, t / .02) : .12 * Math.Pow(1 / 1200.0, (t - .02) / .2);
            phase += now / Rate;
            to[i] += v * (4 * Math.Abs(phase - Math.Floor(phase + .5)) - 1);
        }
    }
    void Play(double len, Action<double[]> fill) {
        if (Quiet) return;
        var d = new double[(int)(Rate * len)];
        fill(d);
        var m = new MemoryStream();
        var w = new BinaryWriter(m);
        w.Write(Encoding.ASCII.GetBytes("RIFF")); w.Write(36 + d.Length * 2); w.Write(Encoding.ASCII.GetBytes("WAVEfmt ")); w.Write(16); w.Write((short)1); w.Write((short)1);
        w.Write(Rate); w.Write(Rate * 2); w.Write((short)2); w.Write((short)16); w.Write(Encoding.ASCII.GetBytes("data")); w.Write(d.Length * 2);
        foreach (var x in d) w.Write((short)(Math.Max(-1, Math.Min(1, x)) * 32000));
        m.Position = 0;
        try { player = new SoundPlayer(m); player.Play(); } catch (Exception) { }     // no sound device
    }
    public void Swish() { Play(.2, d => Noise(d, .2, 500, 1.2, .25, "bandpass", 5)); }
    public void Crack(bool hit) { Play(.24, d => { Noise(d, .09, 5200, .6, .9, "highpass", .5); Noise(d, .16, 1500, .8, .6, "bandpass", .4); if (hit) Squeak(d); }); }
    public void Thud() { Play(.12, d => Noise(d, .12, 900, 1, .5, "lowpass", .5)); }
}

/// web/whip.js: she, the whip, the bubble and the badge.
class Stage : FrameworkElement {
    class P { public double X, Y, Px, Py; }
    class Spark { public Point At; public double T, A; }
    class Swing { public double T; public Point P; public int Side; public bool Hit; }
    const double Desk = 737, Z = .5, Seg = 19;
    const int N = 30;
    readonly double gw = 1000, gx = 560 - 850 * 1000 / 1536.0, gy = Desk - 956 * 1000 / 1536.0, top = Desk - 800 * 1000 / 1536.0, left = 560 - 420 * 1000 / 1536.0, right = 560 + 420 * 1000 / 1536.0;
    readonly Random r = new Random();
    readonly bool calm = !SystemParameters.ClientAreaAnimation;
    readonly Stopwatch clock = Stopwatch.StartNew();
    readonly Dictionary<string, BitmapSource> raw = new Dictionary<string, BitmapSource>(), img = new Dictionary<string, BitmapSource>();
    readonly Map texts;
    readonly Memory memory;
    public readonly Sounds Sound = new Sounds();
    public readonly FontFamily Slip;
    public Map T;
    public string Tongue;
    double k, sx, sy;
    double hurt, nextKey, jump, lean, sq, last, seen;
    bool frame, over;
    double tx = 1250, ty = 560;
    readonly P[] rope = new P[N];
    double hx = 1250, hy = 560, ha = -.6;
    readonly List<Spark> sparks = new List<Spark>();
    Swing swing;
    string saying = ""; double sayEnd;
    byte[] mask;
    Rect badge = Rect.Empty;
    // the session she stands for
    public string Id, Picked;
    public List<object> All = new List<object>();
    bool busy, checking, off, sending; double told; object lastCheck; bool knowsLast;
    // what ferule stopped
    List<Map> slips = new List<Map>(); HashSet<string> known;
    public readonly HashSet<string> Paid;

    static readonly Color Ink = Hex("#2b1a14");
    public static Color Hex(string s) { return (Color)ColorConverter.ConvertFromString(s); }
    static Pen Line(string c, double w) { var p = new Pen(new SolidColorBrush(Hex(c)), w) { StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round, LineJoin = PenLineJoin.Round }; p.Freeze(); return p; }
    static readonly Brush InkBrush = new SolidColorBrush(Ink), Cream = new SolidColorBrush(Hex("#fffaf0")), Red = new SolidColorBrush(Hex("#b5321f"));

    public Stage(string web, Memory m) {
        memory = m;
        foreach (var n in new[] { "type_a", "type_b", "hit", "handle" }) {
            var b = new BitmapImage();
            b.BeginInit(); b.CacheOption = BitmapCacheOption.OnLoad; b.UriSource = new Uri(Path.Combine(web, "img", n + ".png")); b.EndInit(); b.Freeze();
            raw[n] = b;
        }
        Slip = new FontFamily(new Uri(Path.Combine(web, "img") + Path.DirectorySeparatorChar), "./#ZCOOL KuaiLe, Microsoft YaHei UI, Segoe UI");
        var js = File.ReadAllText(Path.Combine(web, "text.js"), Encoding.UTF8);
        int from = js.IndexOf("const TEXT = ") + 13;
        texts = (Map)Json.Read(js.Substring(from, js.LastIndexOf(';', js.IndexOf("const fill", from)) - from));
        Paid = new HashSet<string>(Json.List(memory["paid"]).OfType<string>());
        Sound.Quiet = memory["quiet"] is bool && (bool)memory["quiet"];
        Speak(null);
        for (int i = 0; i < N; i++) rope[i] = new P { X = 1250, Px = 1250, Y = 500 + i * 9, Py = 500 + i * 9 };
    }
    public void Start() { Poll(); Watch(); CompositionTarget.Rendering += (s, e) => Loop(); }
    public void Speak(string to) {
        if (to != null) memory["lang"] = to;
        Tongue = memory["lang"] as string ?? (CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "zh" ? "zh" : "en");
        T = (Map)texts[Tongue];
    }
    public string Label(string key) { var s = Json.Text(Json.Get(T, "menu"), key); return s == "" ? key : s; }
    string Some(string key) { var l = Json.List(T[key]); return (string)l[r.Next(l.Count)]; }
    static string Fill(object text, double n) { return ((string)text).Replace("{n}", n.ToString(CultureInfo.InvariantCulture)); }
    double Rand(double a, double b) { return a + r.NextDouble() * (b - a); }
    static double Clamp(double x, double a, double b) { return Math.Max(a, Math.Min(b, x)); }
    double Now { get { return clock.Elapsed.TotalMilliseconds; } }
    static void After(double ms, Action f) { var t = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(ms) }; t.Tick += (s, e) => { t.Stop(); f(); }; t.Start(); }

    protected override void OnRenderSizeChanged(SizeChangedInfo info) {
        base.OnRenderSizeChanged(info);
        double w = (ActualHeight - 42) / .7;
        k = w / 1000; sx = (ActualWidth - w) / 2; sy = ActualHeight - 4 - (Desk + 34) * k;
        var source = PresentationSource.FromVisual(this);
        double dpr = source == null ? 1 : source.CompositionTarget.TransformToDevice.M11;
        foreach (var b in raw) img[b.Key] = Shrink(b.Value, (int)Math.Ceiling((b.Key == "handle" ? 290 * Z : gw) * k * dpr * 1.1), b.Value.PixelWidth);
        var small = Shrink(raw["type_a"], 192, 0);
        mask = new byte[192 * 128 * 4]; small.CopyPixels(mask, 192 * 4, 0);
    }
    static BitmapSource Shrink(BitmapSource b, int width, int most) {     // once, and well, instead of at every frame
        if (most > 0 && width >= most) return b;
        int height = (int)Math.Round((double)width * b.PixelHeight / b.PixelWidth);
        var v = new DrawingVisual(); RenderOptions.SetBitmapScalingMode(v, BitmapScalingMode.HighQuality);
        using (var g = v.RenderOpen()) g.DrawImage(b, new Rect(0, 0, width, height));
        var t = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32); t.Render(v); t.Freeze();
        return t;
    }

    // ---- her
    void Say(string text, double ms) { saying = text; sayEnd = Now + ms; }
    void Struck(int dir) {
        hurt = Now + 1100; jump = 1; lean = dir * (calm ? 3 : 9); sq = 1;
        var slip = slips.FirstOrDefault(Mine);
        Order();
        var words = slip == null ? "" : Json.Text(T["confess"], Json.Text(slip, "rule"));
        Say(words != "" ? words : Some("ouch"), 1500);
        if (slip != null) { Paid.Add(Json.Text(slip, "id")); slips.Remove(slip); memory["paid"] = Paid.Skip(Math.Max(0, Paid.Count - 2000)).ToArray(); }
    }
    void Act(double t, double dt) {
        if (t > nextKey) { if (busy || checking) frame = !frame; nextKey = t + (checking ? 75 : r.NextDouble() < .08 ? 620 : Rand(110, 190)); }
        jump = Math.Max(0, jump - dt / 330); sq *= Math.Exp(-dt / 90); lean *= Math.Exp(-dt / 130);
    }
    void DrawHer(DrawingContext g, double t) {
        var i = img[t < hurt ? "hit" : frame ? "type_b" : "type_a"];
        double px = gx + gw * .53, py = Desk, hop = Math.Sin(jump * Math.PI) * (calm ? .02 : .1), breath = Math.Sin(t / 900) * .004;
        g.PushTransform(new MatrixTransform(1 + sq * .06 - hop * .3, 0, -Math.Tan(lean * Math.PI / 180), 1 + hop + breath - sq * .08, px, py));
        g.DrawImage(i, new Rect(gx - px, gy - py, gw, gw * i.PixelHeight / i.PixelWidth));
        g.Pop();
    }

    // ---- the whip: a rope of points hanging from a handle that follows the pointer
    void Lash(Point p) {
        if (swing != null) return;
        swing = new Swing { P = p, Side = p.X > hx ? -1 : 1 };
        Sound.Swish();
    }
    bool Inside(Point p) { return p.X > left && p.X < right && p.Y > top && p.Y < Desk; }
    void MoveWhip(double dt) {
        double toX = tx, toY = ty, rest = -.62;
        if (swing != null) {
            swing.T += dt;
            double w = Clamp(swing.T / 130, 0, 1), s = Clamp((swing.T - 130) / 95, 0, 1); int d = swing.Side;
            toX = swing.P.X + d * (430 + 170 * w - 40 * s) * Z; toY = swing.P.Y + (20 - 210 * w + 170 * s) * Z;
            rest = d * (-.2 + .8 * w - 2 * s);
            if (swing.T > 215 && !swing.Hit) {
                swing.Hit = true;
                var p = swing.P;
                Sound.Crack(Inside(p)); sparks.Add(new Spark { At = p, A = Rand(0, 6) });
                if (Inside(p)) Struck(-d);
                var tip = rope[N - 1]; tip.Px = p.X + d * 30; tip.Py = p.Y - 40; tip.X = p.X; tip.Y = p.Y;
            }
            if (swing.T > 380) { swing = null; ha = rest; }
        }
        double f = 1 - Math.Exp(-dt / (swing != null ? 22 : 45));
        hx += (toX - hx) * f; hy += (toY - hy) * f; ha += (rest - ha) * f;
        const int steps = 3;
        double h = Math.Min(dt, 34) / 16.7 / steps, tieX = hx + Math.Sin(ha) * 118 * Z, tieY = hy - Math.Cos(ha) * 118 * Z;
        for (int s = 0; s < steps; s++) {
            for (int i = 1; i < N; i++) {
                var p = rope[i]; double vx = (p.X - p.Px) * .985, vy = (p.Y - p.Py) * .985;
                p.Px = p.X; p.Py = p.Y; p.X += vx; p.Y += vy + 1.05 * h * h;
            }
            if (swing != null && swing.T > 140 && swing.T < 285)       // the lash straightens towards the target
                for (int i = 4; i < N; i++) {
                    double u = i / (N - 1.0), c = Math.Sin(u * Math.PI) * -105 * Z; var p = rope[i];
                    p.X += (tieX + (swing.P.X - tieX) * u - p.X) * .5 * u; p.Y += (tieY + (swing.P.Y - tieY) * u + c - p.Y) * .5 * u;
                }
            for (int q = 0; q < 14; q++) {
                rope[0].X = tieX; rope[0].Y = tieY;
                for (int i = 1; i < N; i++) {
                    P a = rope[i - 1], b = rope[i];
                    double dx = b.X - a.X, dy = b.Y - a.Y, d = Math.Sqrt(dx * dx + dy * dy); if (d == 0) d = 1;
                    double m = (d - Seg * Z) / d / (i == 1 ? 1 : 2);
                    if (i > 1) { a.X += dx * m; a.Y += dy * m; }
                    b.X -= dx * m; b.Y -= dy * m;
                }
            }
        }
    }
    static Point Mid(P a, P b) { return new Point((a.X + b.X) / 2, (a.Y + b.Y) / 2); }
    static readonly string[] Leather = { "#2b1510", "#7a4528", "#b0713f" };
    void DrawWhip(DrawingContext g) {
        for (int layer = 0; layer < 3; layer++)
            for (int i = 1; i < N - 1; i++) {
                double w = (17 * (1 - (double)i / N) + 3.5) * Math.Sqrt(Z) + new[] { 7, 0, -5 }[layer];
                if (w <= .8) break;
                var line = new StreamGeometry();
                using (var c = line.Open()) { c.BeginFigure(Mid(rope[i - 1], rope[i]), false, false); c.QuadraticBezierTo(new Point(rope[i].X, rope[i].Y), Mid(rope[i], rope[i + 1]), true, false); }
                g.DrawGeometry(null, Line(Leather[layer], w), line);
            }
        P e = rope[N - 1], n = rope[N - 3];
        foreach (var o in new[] { -.35, 0, .35 }) { double a = Math.Atan2(e.Y - n.Y, e.X - n.X) + o; g.DrawLine(Line("#e8883a", 3), new Point(e.X, e.Y), new Point(e.X + Math.Cos(a) * 24, e.Y + Math.Sin(a) * 24)); }
        const double z = 290 * Z;
        g.PushTransform(new TranslateTransform(hx, hy)); g.PushTransform(new RotateTransform(ha * 180 / Math.PI + 45));
        g.DrawImage(img["handle"], new Rect(-z / 2, -z / 2, z, z));
        g.Pop(); g.Pop();
    }
    void DrawSparks(DrawingContext g, double dt) {
        foreach (var s in sparks) {
            s.T += dt;
            double u = Math.Min(1, s.T / 230), rad = 30 + 79 * Math.Sqrt(u); const int n = 9;
            var star = new StreamGeometry { FillRule = FillRule.EvenOdd };
            using (var c = star.Open()) {
                for (int i = 0; i < n * 2; i++) {
                    double a = i * Math.PI / n, q = i % 2 == 1 ? rad * (.38 + .3 * u) : rad * (1 + (i * 37 % 7) / 14.0);
                    var p = new Point(Math.Cos(a) * q, Math.Sin(a) * q);
                    if (i == 0) c.BeginFigure(p, true, true); else c.LineTo(p, true, true);
                }
                if (u > .35) { double q = rad * u * .95; c.BeginFigure(new Point(q, 0), true, true); c.ArcTo(new Point(-q, 0), new Size(q, q), 0, false, SweepDirection.Clockwise, true, true); c.ArcTo(new Point(q, 0), new Size(q, q), 0, false, SweepDirection.Clockwise, true, true); }
            }
            g.PushTransform(new TranslateTransform(s.At.X, s.At.Y)); g.PushTransform(new RotateTransform(s.A * 180 / Math.PI));
            g.DrawGeometry(new SolidColorBrush(Hex(u < .35 ? "#fff6dc" : "#f4b04a")), Line("#2b1a14", 6), star);
            g.Pop(); g.Pop();
        }
        sparks.RemoveAll(s => s.T > 230);
    }

    FormattedText Words(string text, double size, Brush b) {
        return new FormattedText(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight, new Typeface(Slip, FontStyles.Normal, FontWeights.Normal, FontStretches.Normal), size, b);
    }
    void DrawBubble(DrawingContext g) {
        if (Now > sayEnd || saying == "") return;
        double size = Clamp(ActualWidth * .056, 13, 18), room = ActualWidth - 6;
        var t = Words(saying, size, InkBrush);
        if (t.Width + 30 > room) t = Words(saying, size * (room - 30) / t.Width, InkBrush);
        double w = t.Width + 30, h = t.Height + 19;
        double x = Clamp((ActualWidth - w) / 2, 2, ActualWidth), y = Clamp(sy + (gy + 40) * k - h - 8, 2, ActualHeight);
        g.PushTransform(new RotateTransform(-1.5, x + w / 2, y + h / 2));
        Rect o = new Rect(x + 1, y + 1, w - 2, h - 2);
        var oval = new StreamGeometry();
        using (var c = oval.Open()) {
            c.BeginFigure(new Point(o.Left, o.Top + o.Height * .58), true, true);
            c.ArcTo(new Point(o.Left + o.Width * .47, o.Top), new Size(o.Width * .47, o.Height * .58), 0, false, SweepDirection.Clockwise, true, true);
            c.ArcTo(new Point(o.Right, o.Top + o.Height * .55), new Size(o.Width * .53, o.Height * .55), 0, false, SweepDirection.Clockwise, true, true);
            c.ArcTo(new Point(o.Left + o.Width * .49, o.Bottom), new Size(o.Width * .51, o.Height * .45), 0, false, SweepDirection.Clockwise, true, true);
            c.ArcTo(new Point(o.Left, o.Top + o.Height * .58), new Size(o.Width * .49, o.Height * .42), 0, false, SweepDirection.Clockwise, true, true);
        }
        g.DrawGeometry(Cream, new Pen(InkBrush, 2), oval);
        g.DrawText(t, new Point(x + 15, y + (h - t.Height) / 2));
        g.Pop();
    }
    void DrawBadge(DrawingContext g) {
        int n = slips.Count(Mine);
        badge = Rect.Empty;
        if (n == 0) return;
        double size = Clamp(k * 44, 10, 17);
        var t = Words(n.ToString(), size, Cream);
        double w = Math.Max(size * 1.7, t.Width + size * .8 + 4), h = t.Height + size * .15 + 4;
        badge = new Rect(sx + 145 * k, sy + 465 * k, w, h);
        g.DrawRoundedRectangle(Red, new Pen(InkBrush, 2), new Rect(badge.X + 1, badge.Y + 1, w - 2, h - 2), h / 2, h / 2);
        g.DrawText(t, new Point(badge.X + (w - t.Width) / 2, badge.Y + (h - t.Height) / 2));
    }

    // ---- the session she stands for: a lash makes it check itself
    bool Mine(Map s) { return Id != null && Json.Text(s, "id").StartsWith(Id + ":", StringComparison.Ordinal); }
    void Order() {
        if (sending || off) return;
        sending = true;
        Server.Ask("api/lash", new JavaScriptSerializer().Serialize(new Map { { "session", Id } }), a => {
            sending = false;
            if (a == null) return;
            double rest = Json.Num(Json.Get(a, "rest"));
            if (Json.Is(a, "off")) off = true;
            else if (Json.Text(a, "session") == "") After(900, () => Say((string)T["nobody"], 2200));
            else if (rest > 0) After(1100, () => Say(Fill(T["rest"], Math.Ceiling(rest / 60)), 2200));
            else if (!Json.Is(a, "already")) { checking = true; After(1300, () => Say((string)T["order"], 2000)); }
        });
    }
    void Watch() {
        Server.Ask("api/sessions", null, a => {
            After(1000, Watch);
            if (a == null) return;
            All = Json.List(Json.Get(a, "sessions")); off = Json.Is(a, "off");
            var s = All.FirstOrDefault(x => Picked != null && Json.Text(x, "id") == Picked) ?? (checking ? All.FirstOrDefault(x => Json.Text(x, "id") == Id) : null) ?? All.FirstOrDefault();
            string id = s == null ? null : Json.Text(s, "id");
            object check = Json.Get(s, "last"), time = Json.Get(check, "time");
            double points = Json.Num(Json.Get(s, "points"));
            if (id != Id || !knowsLast) { Id = id; lastCheck = time; knowsLast = true; told = 0; }
            else if (check != null && !Equals(time, lastCheck)) {
                lastCheck = time;
                var names = Json.List(T["result"]); var parts = new List<string>(); var keys = new[] { "ok", "wrong", "unknown" };
                for (int i = 0; i < 3; i++) if (Json.Num(Json.Get(check, keys[i])) > 0) parts.Add(names[i] + " " + Json.Get(check, keys[i]));
                Say(Json.Is(check, "dodged") || Json.Get(check, "ok") == null ? (string)T["dodged"] : string.Join("\u3000", parts), 9000);
            } else if (Json.Is(s, "checking") && points > 0 && told != points) { told = points; Say(Fill(T["check"], points), 4000); }
            checking = Json.Is(s, "checking"); busy = Json.Is(s, "busy");
            if (!checking) told = 0;
        });
    }
    void Poll() {
        Server.Ask("api/hits", null, a => {
            After(2500, Poll);
            if (a == null) return;
            var all = Json.List(a).OfType<Map>().ToList(); bool first = known == null;
            known = known ?? new HashSet<string>();
            var add = all.Where(h => !known.Contains(Json.Text(h, "id")) && !Paid.Contains(Json.Text(h, "id"))).ToList();
            all.ForEach(h => known.Add(Json.Text(h, "id")));
            if (add.Count == 0) return;
            slips = add.Concat(slips).ToList();
            if (!first && add.Any(Mine)) { Sound.Thud(); Say(Some("sly"), 2200); }
        });
    }

    // ---- input and loop
    Point ToStage(Point p) { return new Point((p.X - sx) / k, (p.Y - sy) / k); }
    bool OnBadge(Point p) { return !badge.IsEmpty && Rect.Inflate(badge, 4, 4).Contains(p); }
    bool Over(Point at) {       // is there anything of her under this point of the window
        if (mask == null || !new Rect(0, 0, ActualWidth, ActualHeight).Contains(at)) return false;
        var p = ToStage(at); double i = gx + gw * .53;
        if (!(p.X > i - gw * .4 && p.X < i + gw * .32 && p.Y > top - 40 && p.Y < Desk + 34)) return false;
        int x = (int)((p.X - gx) / gw * 192), y = (int)((p.Y - gy) / gw * 192);
        return x >= 0 && x < 192 && y >= 0 && y < 128 && mask[(y * 192 + x) * 4 + 3] > 40;
    }
    public bool At(Point p) {
        over = !OnBadge(p) && Over(p);
        if (over) { var s = ToStage(p); tx = Math.Min(s.X + 270, (ActualWidth - sx) / k - 40); ty = s.Y; }
        return over || OnBadge(p);
    }
    /// True: the badge, which opens the wall.
    public bool Hit(Point p) {
        if (OnBadge(p)) return true;
        if (Over(p)) Lash(ToStage(p));
        return false;
    }
    public void Pick(string id) { Picked = id; Id = null; knowsLast = false; }
    public void Hush() { Sound.Quiet = !Sound.Quiet; memory["quiet"] = Sound.Quiet; }
    void Loop() {
        double t = Now, dt = t - last;
        if (dt < (seen > .02 || swing != null || sparks.Count > 0 || t < hurt ? 12 : 40)) return;     // nothing moves fast: draw less
        last = t; dt = Math.Min(50, dt);
        Act(t, dt); MoveWhip(dt);
        seen += ((over || swing != null ? 1 : 0) - seen) * (1 - Math.Exp(-dt / (swing != null ? 25 : 90)));
        frameTime = dt;
        InvalidateVisual();
    }
    double frameTime;
    protected override void OnRender(DrawingContext g) {
        if (k <= 0 || img.Count == 0) return;
        double dt = frameTime; frameTime = 0;
        g.PushClip(new RectangleGeometry(new Rect(0, 0, ActualWidth, ActualHeight)));
        g.PushTransform(new MatrixTransform(k, 0, 0, k, sx, sy));
        DrawHer(g, Now);
        if (seen > .02) { g.PushOpacity(seen); DrawWhip(g); g.Pop(); }
        DrawSparks(g, dt);
        g.Pop();
        DrawBadge(g); DrawBubble(g);
        g.Pop();
    }
}

class Clear : Window {
    public IntPtr Handle;
    public Clear() {
        WindowStyle = WindowStyle.None; AllowsTransparency = true; Background = Brushes.Transparent; ResizeMode = ResizeMode.NoResize;
        ShowInTaskbar = false; ShowActivated = false; UseLayoutRounding = true;
        SourceInitialized += (s, e) => { Handle = new WindowInteropHelper(this).Handle; Native.Style(Handle, 0x08000000 | 0x80, true); };     // never takes the focus, not in Alt+Tab
    }
    public double Scale { get { var s = PresentationSource.FromVisual(this); return s == null ? 1 : s.CompositionTarget.TransformToDevice.M11; } }
}

/// web/wall.html: slips of paper beside her, and nothing else. A click puts it away.
class Wall : Clear {
    readonly Pet pet;
    readonly StackPanel box = new StackPanel();
    readonly ScrollViewer view;
    readonly Dictionary<string, Grid> shown = new Dictionary<string, Grid>();
    readonly DispatcherTimer timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(600) };
    public bool IsOpen;
    int count;
    string session;
    static readonly Brush Ink = new SolidColorBrush(Stage.Hex("#2b1a14")), Red = new SolidColorBrush(Stage.Hex("#b5321f"));
    public Wall(Pet p) {
        pet = p;
        Content = view = new ScrollViewer { Content = box, VerticalScrollBarVisibility = ScrollBarVisibility.Hidden, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled, Focusable = false };
        box.Margin = new Thickness(12, 10, 12, 6);
        MouseLeftButtonUp += (s, e) => Shut();
        timer.Tick += (s, e) => Look(false);
        Topmost = true;
    }
    double Wide { get { return pet.Width < 205 ? 170 : pet.Width < 250 ? 190 : 236; } }
    public void Toggle() { if (IsOpen) Shut(); else Open(); }
    public void Open() {
        IsOpen = true; session = pet.Stage.Id; Width = Wide; Height = 100;
        box.Children.Clear(); shown.Clear(); count = 0;
        Opacity = 0; Place(100); Show(); Look(true);
    }
    public void Shut() { IsOpen = false; timer.Stop(); Hide(); }
    static double Clamp(double x, double a, double b) { return Math.Max(a, Math.Min(b, x)); }
    Grid Pin(string title, string what, int i, bool centred) {
        int n = count++; double less = new[] { 0, 9, 3, 12, 5 }[n % 5], full = Width - 24, w = full * (100 - less) / 100, v = Width / 100;     // no two alike in a row
        var words = new StackPanel { Margin = new Thickness(5.4 * v, 4.6 * v, 5.4 * v, 4.8 * v) };
        words.Children.Add(new TextBlock { Text = title, FontFamily = pet.Stage.Slip, FontSize = Clamp(7.2 * v, 13, 17), Foreground = Ink, TextWrapping = TextWrapping.Wrap, TextAlignment = centred ? TextAlignment.Center : TextAlignment.Left });
        if (what != "") words.Children.Add(new TextBlock { Text = what, FontFamily = new FontFamily("Consolas, Microsoft YaHei UI"), FontSize = Clamp(4.45 * v, 9.5, 10.5), Foreground = new SolidColorBrush(Stage.Hex("#7a5f4c")), TextTrimming = TextTrimming.CharacterEllipsis, Margin = new Thickness(0, 2, 0, 0) });
        words.Width = w - 10.8 * v; words.Measure(new Size(w, 1000));
        double h = Math.Ceiling(words.DesiredSize.Height);
        var edge = new StreamGeometry();
        using (var c = edge.Open()) {
            c.BeginFigure(new Point(0, 0), true, true); c.LineTo(new Point(w, 0), true, true);
            double[] xs = { 100, 94, 88, 81, 73, 65, 56, 48, 40, 32, 24, 16, 8, 3, 0 }, up = { 4, 0, 3, 0, 4, 0, 2, 0, 4, 0, 3, 0, 4, 0, 2 };
            for (int j = 0; j < xs.Length; j++) c.LineTo(new Point(w * xs[j] / 100, h - up[j]), true, true);
        }
        var paper = new System.Windows.Shapes.Path { Data = edge, Fill = new SolidColorBrush(Stage.Hex("#f3e8cf")), Stroke = Ink, StrokeThickness = 1.6, Effect = new DropShadowEffect { BlurRadius = 4, ShadowDepth = 3, Direction = 270, Opacity = .22 } };
        var dot = new Ellipse { Width = 10, Height = 10, Fill = Red, VerticalAlignment = VerticalAlignment.Top, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, -4, 0, 0) };
        dot.Fill = new RadialGradientBrush(new GradientStopCollection { new GradientStop(Stage.Hex("#e8806c"), .36), new GradientStop(Stage.Hex("#b5321f"), .44) }) { Center = new Point(.35, .3), GradientOrigin = new Point(.35, .3), RadiusX = .8, RadiusY = .8 };
        var e = new Grid { Width = w, Height = h, HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(full * less * new[] { .9, .2, .6 }[n % 3] / 100, 0, 0, 6), RenderTransformOrigin = new Point(.5, 0) };
        e.Children.Add(paper); e.Children.Add(words); e.Children.Add(dot);
        var size = new ScaleTransform(1, 1);
        e.RenderTransform = new TransformGroup { Children = { size, new RotateTransform(((n * 37 % 9) - 4) * .4) } };
        if (SystemParameters.ClientAreaAnimation) {
            var grow = new DoubleAnimation(.7, 1, TimeSpan.FromMilliseconds(300)) { BeginTime = TimeSpan.FromMilliseconds(i * 45), EasingFunction = new BackEase { EasingMode = EasingMode.EaseOut } };
            size.BeginAnimation(ScaleTransform.ScaleXProperty, grow); size.BeginAnimation(ScaleTransform.ScaleYProperty, grow);
        }
        return e;
    }
    void Stamp(Grid e, bool fresh) {
        e.Tag = "paid";
        ((System.Windows.Shapes.Path)e.Children[0]).Fill = new SolidColorBrush(Stage.Hex("#e6d9bd"));
        e.Children[1].Opacity = .55;
        var size = new ScaleTransform(1, 1);
        e.Children.Add(new Border {
            BorderBrush = Red, BorderThickness = new Thickness(2), Padding = new Thickness(4, 0, 4, 1), HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 9, 0),
            RenderTransformOrigin = new Point(.5, .5), RenderTransform = new TransformGroup { Children = { size, new RotateTransform(-10) } },
            Child = new TextBlock { Text = (string)pet.Stage.T["done"], FontFamily = pet.Stage.Slip, FontSize = Clamp(7.4 * Width / 100, 13, 18), Foreground = Red }
        });
        if (!fresh || !SystemParameters.ClientAreaAnimation) return;
        var press = new DoubleAnimation(2.3, 1, TimeSpan.FromMilliseconds(170));
        size.BeginAnimation(ScaleTransform.ScaleXProperty, press); size.BeginAnimation(ScaleTransform.ScaleYProperty, press);
    }
    void Look(bool first) {
        timer.Stop();
        Server.Ask("api/hits", null, a => {
            if (!IsOpen) return;
            var paid = pet.Stage.Paid;
            var all = Json.List(a).OfType<Map>().Where(h => session != null && Json.Text(h, "id").StartsWith(session + ":", StringComparison.Ordinal)).ToList();
            if (first) all = all.OrderBy(h => paid.Contains(Json.Text(h, "id"))).ToList();
            var fresh = all.Where(h => !shown.ContainsKey(Json.Text(h, "id"))).ToList();
            if (fresh.Count > 0 && shown.Count == 0) box.Children.Clear();
            if (!first) fresh.Reverse();
            for (int i = 0; i < fresh.Count; i++) {
                string id = Json.Text(fresh[i], "id"), rule = Json.Text(fresh[i], "rule"), name = Json.Text(pet.Stage.T["rule"], rule);
                var e = Pin(name != "" ? name : rule, Json.Text(fresh[i], "what"), first ? Math.Min(i, 8) : 0, false);
                shown[id] = e;
                if (first) box.Children.Add(e); else box.Children.Insert(0, e);
                if (paid.Contains(id)) Stamp(e, false);
            }
            if (box.Children.Count == 0) box.Children.Add(Pin((string)pet.Stage.T[session != null ? "clean" : "nobody"], "", 0, true));
            foreach (var p in shown) if (paid.Contains(p.Key) && p.Value.Tag == null) Stamp(p.Value, true);
            if (first || fresh.Count > 0) { box.Measure(new Size(Width, double.PositiveInfinity)); Place(box.DesiredSize.Height); Opacity = 1; }
            timer.Start();
        });
    }
    /// Beside her on the roomier side, standing on the same line, as high as the slips need and the screen allows.
    void Place(double height) {
        var area = pet.Area(); double h = Math.Min(Math.Min(height, 400), area.Height - 20), inset = (pet.Width - 64) * .1;
        double l = pet.Left - Width + inset, right = pet.Left + pet.Width - inset;
        Height = h; Left = l >= area.Left ? l : Math.Min(right, area.Right - Width);
        Top = Clamp(pet.Top + pet.Height - h, area.Top, area.Bottom - h);
    }
}

class Pet : Clear {
    static readonly string[] Names = { "small", "medium", "large" };
    static readonly double[] Widths = { 150, 210, 300 };
    public readonly Stage Stage;
    readonly Memory memory;
    readonly Wall wall;
    readonly string offSwitch;
    readonly Forms.NotifyIcon tray;
    readonly Forms.ContextMenuStrip menu = new Forms.ContextMenuStrip();
    bool dragged, pressed, seenClaude; int tick; Native.Spot start; Point origin;
    Vector? hold;     // distance of her lower right corner from that of the Claude window, in pixels; null on the desktop

    public Pet(string web, string off, string settings) {
        memory = new Memory(settings); offSwitch = off;
        Content = Stage = new Stage(web, memory);
        wall = new Wall(this);
        SetSize(Array.IndexOf(Names, memory["size"] as string));
        object x = memory["x"], y = memory["y"];
        hold = x == null ? new Vector(14, 14) : memory["free"] is bool && (bool)memory["free"] ? (Vector?)null : new Vector(Json.Num(x), Json.Num(y));
        var work = SystemParameters.WorkArea;
        Left = work.Right - Width - 24; Top = work.Bottom - Height - 24; Topmost = true;
        if (hold == null) { Left = Json.Num(x); Top = Json.Num(y); }
        Loaded += (s, e) => { KeepOnScreen(); Stage.Start(); };
        MouseLeftButtonDown += (s, e) => { Native.GetCursorPos(out start); origin = new Point(Left, Top); pressed = true; dragged = false; CaptureMouse(); };
        MouseMove += (s, e) => Drag();
        MouseLeftButtonUp += (s, e) => {
            if (!pressed) return;
            pressed = false; ReleaseMouseCapture();
            if (dragged) Dropped(); else if (Stage.Hit(e.GetPosition(Stage))) wall.Toggle();
        };
        MouseRightButtonUp += (s, e) => ShowMenu();
        menu.Font = System.Drawing.SystemFonts.MenuFont;
        menu.Opening += (s, e) => { Fill(); e.Cancel = false; };
        using (var b = new System.Drawing.Bitmap(Path.Combine(web, "img", "icon.png")))
            tray = new Forms.NotifyIcon { Icon = System.Drawing.Icon.FromHandle(new System.Drawing.Bitmap(b, Forms.SystemInformation.SmallIconSize).GetHicon()), Text = (string)Stage.T["title"], Visible = true, ContextMenuStrip = menu };
        tray.MouseClick += (s, e) => { if (e.Button == Forms.MouseButtons.Left) ShowMenu(); };
        var beat = new DispatcherTimer(DispatcherPriority.Input) { Interval = TimeSpan.FromMilliseconds(33) };
        beat.Tick += (s, e) => Beat();
        beat.Start();
    }
    void SetSize(int i) { double w = Widths[i < 0 ? 1 : i]; Width = Math.Max(w, 200); Height = Math.Round(w * .7) + 42; }
    public Rect Area() {
        double z = Scale; var a = Forms.Screen.FromPoint(new System.Drawing.Point((int)((Left + Width / 2) * z), (int)((Top + Height / 2) * z))).WorkingArea;
        return new Rect(a.X / z, a.Y / z, a.Width / z, a.Height / z);
    }
    void KeepOnScreen() {
        var a = Area(); double side = (Width - (Height - 42)) / 2;     // clear on both sides
        Left = Math.Max(a.Left - side, Math.Min(Left, a.Right - Width + side)); Top = Math.Max(a.Top, Math.Min(Top, a.Bottom - Height));
    }

    void Drag() {
        if (!pressed) return;
        Native.Spot p; Native.GetCursorPos(out p);
        double dx = p.X - start.X, dy = p.Y - start.Y;
        if (!dragged && Math.Sqrt(dx * dx + dy * dy) < 5) return;
        dragged = true;
        if (wall.IsOpen) wall.Shut();
        Left = origin.X + dx / Scale; Top = origin.Y + dy / Scale;
    }
    /// Dropped with her middle over the Claude window she stays on it; anywhere else she stays on the desktop.
    void Dropped() {
        dragged = false;
        Native.Rect c, f; Native.GetWindowRect(Handle, out f);
        var w = Claude(out c);
        int x = (f.L + f.R) / 2, y = (f.T + f.B) / 2;
        hold = w != IntPtr.Zero && x > c.L && x < c.R && y > c.T && y < c.B ? new Vector(c.R - f.R, c.B - f.B) : (Vector?)null;
        if (hold == null) Topmost = true;
        Remember();
    }
    void Remember() {
        memory["x"] = hold.HasValue ? hold.Value.X : Left; memory["y"] = hold.HasValue ? hold.Value.Y : Top; memory["free"] = !hold.HasValue;
    }

    void Beat() {
        if (hold.HasValue && !pressed && tick++ % 3 == 0) Follow();
        if (!IsVisible || pressed || menu.Visible) return;
        Native.Spot m; Native.Rect f; Native.GetCursorPos(out m); Native.GetWindowRect(Handle, out f);
        bool hers = Stage.At(new Point((m.X - f.L) / Scale, (m.Y - f.T) / Scale));
        Native.Style(Handle, 0x20, !hers);     // clicks beside her go to the window below
    }

    static bool IsClaude(IntPtr w) {
        var name = new StringBuilder(64); Native.GetClassName(w, name, 64);
        if (name.ToString() != "Chrome_WidgetWin_1") return false;     // the program in a terminal is called claude too
        uint pid; Native.GetWindowThreadProcessId(w, out pid);
        try { using (var p = Process.GetProcessById((int)pid)) return p.ProcessName.Equals("claude", StringComparison.OrdinalIgnoreCase); } catch (Exception) { return false; }
    }
    bool running;
    /// The front window of the Claude app, or zero; running tells whether it has one at all.
    IntPtr Claude(out Native.Rect rect) {
        IntPtr found = IntPtr.Zero; Native.Rect at = new Native.Rect(); running = false;
        Native.EnumWindows((w, _) => {
            Native.Rect f; int cloaked;
            if (!Native.GetWindowRect(w, out f) || !Native.IsIconic(w) && (f.W < 360 * Scale || f.H < 300 * Scale) || !IsClaude(w)) return true;
            running = true;
            if (!Native.IsWindowVisible(w) || Native.IsIconic(w) || Native.DwmGetWindowAttribute(w, 14, out cloaked, 4) == 0 && cloaked != 0) return true;
            found = w; at = f;
            return false;
        }, IntPtr.Zero);
        rect = at;
        return found;
    }
    void Follow() {
        Native.Rect c, f; var w = Claude(out c);
        if (w == IntPtr.Zero) {
            if (running) { if (IsVisible) { wall.Shut(); Hide(); } }
            else if (!seenClaude && !IsVisible) { Topmost = true; Show(); }     // used from a terminal: she stays on the desktop
            return;
        }
        seenClaude = true;
        if (!IsVisible) Show();
        if (Topmost) Topmost = false;
        Native.GetWindowRect(Handle, out f);
        int x = c.R - (int)hold.Value.X - f.W, y = c.B - (int)hold.Value.Y - f.H;
        if (x != f.L || y != f.T) Native.SetWindowPos(Handle, IntPtr.Zero, x, y, 0, 0, Native.NoSize | Native.NoZorder | Native.NoActivate);
        var above = Native.GetWindow(w, 3);
        if (above == Handle) return;
        if (above == IntPtr.Zero || (Native.Style(above) & 8) != 0) above = Native.Top;     // behind an always-on-top window she would become one
        Native.SetWindowPos(Handle, above, 0, 0, 0, 0, Native.NoSize | Native.NoMove | Native.NoActivate);
    }

    void ShowMenu() { Fill(); menu.Show(Forms.Cursor.Position); Native.SetForegroundWindow(menu.Handle); }
    void Add(Forms.ToolStripItemCollection to, string text, bool on, Action act) {
        var i = new Forms.ToolStripMenuItem(text) { Checked = on, Enabled = act != null };
        if (act != null) i.Click += (s, e) => Dispatcher.BeginInvoke(act);
        to.Add(i);
    }
    Forms.ToolStripItemCollection Sub(string text) { var i = new Forms.ToolStripMenuItem(text); menu.Items.Add(i); return i.DropDownItems; }
    void Fill() {
        menu.Items.Clear();
        if (Stage.All.Count == 0) Add(menu.Items, Stage.Label("none"), false, null);
        else {
            var who = Sub(Stage.Label("who"));
            Add(who, Stage.Label("auto"), Stage.Picked == null, () => Pick(null));
            who.Add(new Forms.ToolStripSeparator());
            foreach (var s in Stage.All) { var id = Json.Text(s, "id"); Add(who, Json.Text(s, "title").Replace("&", "&&") + (Json.Is(s, "busy") ? " \u2328" : ""), Stage.Picked == id, () => Pick(id)); }
        }
        menu.Items.Add(new Forms.ToolStripSeparator());
        var sizes = Sub(Stage.Label("size"));
        for (int i = 0; i < 3; i++) { int n = i; Add(sizes, Stage.Label(Names[i]), Height == Math.Round(Widths[i] * .7) + 42, () => Resize(n)); }
        Add(menu.Items, Stage.Label("ferule"), !File.Exists(offSwitch), Toggle);
        Add(menu.Items, Stage.Label("sound"), !Stage.Sound.Quiet, Stage.Hush);
        var tongues = Sub(Stage.Label("lang"));
        Add(tongues, "中文", Stage.Tongue == "zh", () => Speak("zh")); Add(tongues, "English", Stage.Tongue == "en", () => Speak("en"));
        Add(menu.Items, Stage.Label("wall"), wall.IsOpen, wall.Toggle);
        menu.Items.Add(new Forms.ToolStripSeparator());
        Add(menu.Items, Stage.Label("quit"), false, Quit);
    }
    void Pick(string id) { Stage.Pick(id); if (wall.IsOpen) wall.Shut(); }
    void Resize(int n) {
        memory["size"] = Names[n];
        if (wall.IsOpen) wall.Shut();
        double r = Left + Width, b = Top + Height;
        SetSize(n); Left = r - Width; Top = b - Height;
        Remember();
    }
    /// While this file is there the hooks say nothing and a lash is only a lash. Not on the network: Claude must not find the switch.
    void Toggle() { if (File.Exists(offSwitch)) File.Delete(offSwitch); else File.WriteAllText(offSwitch, ""); }
    void Speak(string to) { Stage.Speak(to); tray.Text = (string)Stage.T["title"]; if (wall.IsOpen) { wall.Shut(); wall.Open(); } }
    void Quit() { tray.Visible = false; Environment.Exit(10); }      // 10: she was sent away; anything else and she comes back with the next session
}

static class Program {
    static void Note(string file, object what) { try { File.WriteAllText(file + ".error.txt", what.ToString()); } catch (IOException) { } }
    [STAThread] static void Main(string[] a) {
        AppDomain.CurrentDomain.UnhandledException += (s, e) => Note(a[3], e.ExceptionObject);
        Server.Base = a[0];
        Forms.Application.EnableVisualStyles();
        var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
        new Pet(a[1], a[2], a[3]).Show();
        app.Run();
    }
}
