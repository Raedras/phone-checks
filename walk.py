#!/usr/bin/env python3
"""walk.py KIT PART OUT DEVICE: opens each screen named in the kit, presses every pressable place on it once, writes rows.tsv and pictures.
A press is a finger's press at the middle of the place. Red: it changes nothing, it only closes a sheet, the app is gone, a dead address,
a field under the keyboard. Prints nothing about what it sees."""
import glob, hashlib, json, os, re, shlex, shutil, struct, subprocess, sys, tempfile, time, traceback, urllib.error, urllib.request
import xml.etree.ElementTree as ET

FIELDS = ("TextField", "SecureTextField", "TextView", "SearchField")
PRESS = FIELDS + ("Button", "Link", "Switch", "Slider", "CheckBox", "RadioButton", "Tab", "Stepper", "SegmentedControl")
RED = ("NOTHING", "ONLY CLOSES", "APP GONE", "APP BROKE", "DEAD ADDRESS", "UNDER KEYBOARD", "CLOCK UNREADABLE", "TYPES NOTHING", "MISSING HERE", "NOT OPENED", "NOT IN LANGUAGE", "NO WORD OFFLINE", "NOT WALKED", "STEP NOT FOUND", "WENT AWAY", "NOT TO THE TOP", "SCREEN BROKE OFF")
HEAD = "nr screen scroll class id label width height x y result new_words words_gone ms before after back note".split()


def nodes(xml, web=False):
    """The page as a flat list, top to bottom; what lies in the keyboard is marked, and so is a foreign page shown inside the app. web = only the page, not the browser around it."""
    out = []

    def go(e, kb, on, foreign=False):
        a, t = e.attrib, e.tag.replace("XCUIElementType", "")
        kb = kb or t == "Keyboard"; on = on or kb or t == "WebView"; foreign = foreign or t == "WebView" and not web
        x, y, w, h = (float(a.get(k) or 0) for k in ("x", "y", "width", "height"))
        name, label = a.get("name") or "", a.get("label") or ""
        if on or not out: out.append(dict(t=t, id=name if name != label else "", label=label, value=a.get("value") or "", en=a.get("enabled") != "false", vis=a.get("visible") != "false",
                        acc=a.get("accessible") == "true", tr=a.get("traits") or "", kb=kb, foreign=foreign, b=(x, y, x + w, y + h)))
        for c in e:
            go(c, kb, on, foreign)
    go(ET.fromstring(xml), False, not web)
    return out


ANDROID = dict(EditText="TextField", Button="Button", ImageButton="Button", Switch="Switch", CheckBox="CheckBox", RadioButton="RadioButton", SeekBar="Slider", TextView="StaticText", ImageView="Image")


def nodes_android(xml, app, w, h, k):
    """The same flat list from an Android page: w, h in points, k = pixels in a point. The phone's own bars are left out."""
    out = [dict(t="Application", id="", label="", value="", en=True, vis=True, acc=False, tr="", kb=False, b=(0, 0, w, h))]

    def said(e):
        return e.get("content-desc") or e.get("text") or " ".join(filter(None, map(said, e)))

    def go(e, foreign=False):
        a = e.attrib; foreign = foreign or a.get("class") == "android.webkit.WebView"; own = a.get("package") or ""; kb = "inputmethod" in own
        if own == "com.android.systemui" or "launcher" in own: return  # a tablet shows its row of apps under ours
        m = re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", a.get("bounds") or "")
        if m:
            c, yes = (a.get("class") or "").rsplit(".", 1)[-1], lambda n: a.get(n) == "true"
            t = "Keyboard" if kb else ANDROID.get(c, "Other")
            label = said(e) if yes("clickable") and t != "TextField" else a.get("content-desc") or (a.get("text") or "" if t != "TextField" else "")
            if t == "TextField" and yes("password"): t = "SecureTextField"
            out.append(dict(t=t, id=(a.get("resource-id") or "").removeprefix(app + ":id/"), label=label, value=(a.get("text") or "") if t in FIELDS else str(int(yes("checked"))) if yes("checkable") else "", en=a.get("enabled") != "false",
                            vis=a.get("displayed") != "false", acc=yes("clickable"), tr=", ".join(n for n, on in (("Button", yes("clickable")), ("Selected", yes("selected"))) if on), kb=kb, foreign=foreign, b=tuple(int(v) / k for v in m.groups())))
        for c in e: go(c, foreign)
    go(ET.fromstring(re.sub(r"&#(?:[0-8]|1[124-9]|2\d|3[01]);", "", xml)))
    return out


def size(ns):
    a = next((n for n in ns if n["t"] in ("Application", "Window") and n["b"][2] > 0), ns[0])
    return a["b"][2], a["b"][3]


def shown(ns):
    w, h = size(ns)
    return [n for n in ns if n["vis"] and not n["kb"] and n["b"][3] > 0 and n["b"][1] < h and n["b"][2] > 0 and n["b"][0] < w]


def clean(s):
    return re.sub(r"\d{1,2}:\d\d", "", s)


def words(ns):
    return {clean(t) for n in shown(ns) if n["t"] not in ("Application", "Window") for t in (n["label"], n["value"]) if t.strip()}


def body(ns):
    """The words above the row of tabs: a page that is still empty has none."""
    h = size(ns)[1] * .87; return {clean(n["label"] or n["value"]) for n in shown(ns) if n["b"][3] < h and (n["label"] or n["value"]).strip()}


def sig(ns):
    return hashlib.md5("|".join(clean(f"{n['t']}{n['id']}{n['label']}{n['value']}{n['en']}{n['tr']}{[round(v) for v in n['b']]}") for n in shown(ns)).encode() + (b"kb" if any(n["kb"] for n in ns) else b"")).hexdigest()


def chosen(n):
    return "Selected" in n["tr"] or (n["t"] in ("RadioButton", "Tab") and n["value"] == "1")


def press_list(ns, known=()):
    w, h = size(ns)
    r = []
    for n in shown(ns):
        l, t, rr, b = n["b"]
        if rr - l < 2 or b - t < 2 or (rr - l >= w * .98 and b - t >= h * .9) or n.get("foreign"):  # what a foreign page holds is not ours to press
            continue
        if n["t"] in PRESS or "Button" in n["tr"] or "Link" in n["tr"] or (n["acc"] and n["id"] and n["id"] in known):
            r.append(n)
    return r


def plain(i):
    """An id without its changing part (a number, a list's own key)."""
    return re.sub(r"[\d-]{3,}", "#", re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{22}", "#", i))


def key(p):
    return p["t"], plain(p["id"]), re.sub(r"\d+", "#", p["label"])[: 60 if p["id"] else 150]


def digits(s): return re.sub(r"\d+", "#", s)


class Kinds:
    """which kind of control a row is: forty goods with a name of one pattern are one kind"""
    def __init__(self, t):
        r = lambda rows: [(n, re.compile(p), k) for n, p, k in rows]
        self.exact, self.free, self.word, self.wordy, self.seen = t["exact"], r(t["free"]), t["word"], r(t["wordy"]), {}

    def __call__(self, cls, tid, label, _width=""):
        k = (cls, tid, label if not tid else "")
        if k not in self.seen: self.seen[k] = self.find(*k)
        return self.seen[k]

    def find(self, cls, tid, label):
        if tid: return self.exact.get(tid) or next((p for _, r, p in self.free if r.match(tid)), None) or digits(tid)
        label = label.strip()
        if label in self.word: return "word:" + self.word[label]
        w = next((k for _, r, k in self.wordy if r.match(label)), None)
        return "word:" + w if w else f"~{cls} with data" if re.search(r"\d|€|·", label) or len(label) > 24 else "~" + label


def shape(p):
    l, t, r, b = p["b"]
    return p["t"], re.sub(r"\d+", "#", p["id"]), round((r - l) / 6), round((b - t) / 6)


def judge(p, before, after, trail, alive, app, own, pixels, conf):
    """What one press did. trail = the words of each state that was passed on the way to this one (the page under an open sheet)."""
    if not alive:
        return "APP GONE"
    if app != own:
        return "OTHER APP " + app
    w0, w1 = words(before), words(after)
    if conf["broke"] in w1 - w0:
        return "APP BROKE"
    if re.search(conf["not_found"], " / ".join(w1)) and not re.search(conf["not_found"], " / ".join(w0)):
        return "DEAD ADDRESS"
    if sig(before) == sig(after):
        return "OFF" if not p["en"] else "ALREADY ON" if chosen(p) else "PICTURE ONLY" if pixels > .004 else "NOTHING"
    stays = p["id"] and any(n["id"] == p["id"] and n["b"] == p["b"] for n in shown(after))  # a switch pressed back: a sheet that closes takes its places with it
    if any(w1 == t for t in trail) and not stays and not re.search(conf["close"], p["label"]):
        return "ALREADY ON" if chosen(p) else "ONLY CLOSES"
    add, gone = w1 - w0, w0 - w1
    if p["t"] in FIELDS:
        kb = [n["b"][1] for n in after if n["t"] == "Keyboard"]
        f = next((n for n in after if n["t"] in FIELDS and n["id"] == p["id"] and (n["id"] or n["label"] == p["label"])), None)
        if kb and f and f["b"][3] - min(kb) > (f["b"][3] - f["b"][1]) / 4:  # an eye saw 12 of 13 whole that only touched it
            return "UNDER KEYBOARD"
    if len(gone) > .6 * max(1, len(w0)) and len(w0) > 5:
        return "NEW PAGE"
    return "ADDED" if add and not gone else "MARK ONLY" if not add and not gone else "CHANGED"


def leads(p, after):
    """The page a press came to carries the name of its button at the top, with or without the count beside it: "fresh 24" leads to "Milk, fresh"; a whole paragraph leads by its last words ("... days before. How we calculate"), a row by its name before the comma ("Price alerts, 0 alerts")."""
    n = re.sub(r"[\s:,]*\d+$", "", p["label"]).rsplit(". ", 1)[-1]; first = p["label"].split(", ")[0]; return any(q["b"][1] < 140 and (q["label"] in (p["label"], first) or len(n) > 3 and n in q["label"]) for q in shown(after))


def another(before, after, top):
    """Another page and no sheet, though the row of tabs and the clock stay the same: its heading is new, that of the page it came from is not there, and most of the words are gone. top = the words of that page when it was opened."""
    b0 = body(before); heads = {clean(n["label"]) for n in shown(after) if "Header" in n["tr"] and n["b"][1] < size(after)[1] * .4}
    return bool(heads) and not heads & (top | words(before)) and len(b0 - body(after)) > .6 * len(b0)


def sample(bmp):
    """A few thousand points of a picture without the two ends (clock, home line): enough to see a change or the ground's light."""
    off, = struct.unpack("<I", bmp[10:14]); n = struct.unpack("<H", bmp[28:30])[0] // 8; body = len(bmp) - off
    return [tuple(bmp[i:i + 3]) for i in range(off + body // 16 // n * n, off + body * 15 // 16, 331 * n)]


def clock(bmp):
    """How far the lightest and the darkest point about the clock (top left, beside the camera) lie apart: a white clock on a light page has nearly nothing."""
    off, = struct.unpack("<I", bmp[10:14]); n = struct.unpack("<H", bmp[28:30])[0] // 8; w, h = struct.unpack("<ii", bmp[18:26]); line = (w * n + 3) // 4 * 4; tall = abs(h)
    s = [sum(bmp[i:i + 3]) // 3 for y in range(tall // 100, tall * 45 // 1000) for r in [off + (tall - 1 - y if h > 0 else y) * line] for i in range(r + w * 3 // 100 * n, r + w * 30 // 100 * n, 2 * n)]
    return max(s) - min(s) if s else 255


def differ(a, b):
    return sum(max(abs(x - y) for x, y in zip(p, q)) > 24 for p, q in zip(a, b)) / max(1, min(len(a), len(b)))


def window(w, h, wide, tall):
    """Where a page of w x h points lies on the glass (its picture is wide x tall): an app made for the iPhone stands enlarged in the middle of an iPad, and the driver's tap counts from the glass. (scale, left, top); on a phone (1, 0, 0)."""
    dots = 3 if round(wide / w, 1) == 3 else 2; k = min(wide / w, tall / h) / dots
    return k, (wide / dots - w * k) / 2, (tall / dots - h * k) / 2


COST = {}  # how often each thing was asked of the phone, and the seconds it took


def spent(what, since): c = COST.setdefault(what, [0, 0]); c[0] += 1; c[1] += time.time() - since


class Phone:
    SETTINGS = {"snapshotMaxDepth": 100, "waitForIdleTimeout": 1, "animationCoolOffTimeout": 0, "keyboardAutocorrection": 0, "keyboardPrediction": 0, "respectSystemAlerts": True}

    def __init__(self, udid, app, out, web=False):
        self.web, self.read = web, {}; self.u, self.app, self.out, self.s, self.last = udid, app, out, "", []; self.page = self.glass = None
        self.session()

    def call(self, how, path, body=None, t=90):
        t0 = time.time()
        try: return self.ask(how, path, body, t)
        finally:
            what = re.sub(r"^/session/[^/]+|\?format=xml", "", path); spent(what, t0)
            if time.time() - t0 >= 2: open(f"{self.out}/slow.txt", "a").write(f"{time.strftime('%H:%M:%S', time.localtime(t0))} {time.time() - t0:.1f} s {what}\n")  # the app stands still while it answers: a hang it reports at that time is ours

    def ask(self, how, path, body=None, t=90):
        for go in (1, 0):
            try:
                r = urllib.request.Request("http://127.0.0.1:8100" + path, json.dumps(body).encode() if body is not None else None, {"content-type": "application/json"}, method=how)
                return json.load(urllib.request.urlopen(r, timeout=t)).get("value")
            except urllib.error.HTTPError as e:
                try:
                    return {"error": (json.load(e).get("value") or {}).get("error", "?")}
                except ValueError:
                    return {"error": str(e.code)}
            except OSError:
                if not go:
                    raise
                old, _ = self.s, self.session(); path = path.replace(old, self.s) if old else path

    def session(self):
        end = time.time() + 900  # the driver is started again by go.sh when it falls over
        while time.time() < end:
            try:
                v = json.load(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8100/session", b'{"capabilities":{"alwaysMatch":{}}}', {"content-type": "application/json"}), timeout=60))
                self.s = v.get("sessionId") or v["value"]["sessionId"]
                break
            except (OSError, KeyError, ValueError):
                time.sleep(3)
        else:
            raise SystemExit("driver")
        self.call("POST", f"/session/{self.s}/appium/settings", {"settings": self.SETTINGS})

    def sim(self, *a):
        t0 = time.time(); r = subprocess.run(["xcrun", "simctl", *a], capture_output=True, text=True, timeout=120).stdout; spent(a[0], t0); return r

    def tree(self, less=""):
        for _ in range(4):
            v = self.call("GET", f"/session/{self.s}/source?format=xml{less}")
            if isinstance(v, str) and "<XCUI" in v:
                try:
                    x = nodes(v, self.web); self.page = size(x); return x
                except ET.ParseError:
                    pass
            time.sleep(1)
        raise SystemExit("tree")

    def glance(self):
        """The page without the two answers that cost WebDriverAgent three of the 4.5 seconds a reading takes: who is visible and who is accessible."""
        return [dict(n, vis=True) for n in self.tree("&excluded_attributes=visible,accessible")]

    def full(self, x):
        """The whole reading of the page that glance() saw as x; a page known by the same glance is not read again."""
        s = sig(x)
        if s not in self.read:
            y = self.tree()
            if sig([dict(n, vis=True) for n in y]) != s: return None  # it moved between the two
            self.read[s] = y
        return self.read[s]

    def on(self, x, y):
        if not self.glass: self.shot("glass")
        if not self.glass or not self.page or not all(self.page): return x, y
        k, left, top = window(*self.page, *self.glass); return (x, y) if .98 < k < 1.02 else (round(left + x * k, 1), round(top + y * k, 1))
    def tap(self, x, y): x, y = self.on(x, y); self.call("POST", f"/session/{self.s}/wda/tap", {"x": x, "y": y})
    def drag(self, x, y, x2, y2, wait=0.05): (x, y), (x2, y2) = self.on(x, y), self.on(x2, y2); self.call("POST", f"/session/{self.s}/wda/dragfromtoforduration", {"fromX": x, "fromY": y, "toX": x2, "toY": y2, "duration": wait})
    def keys(self, t):
        for c in t: self.call("POST", f"/session/{self.s}/wda/keys", {"value": [c]})  # a whole word at once loses letters on a slow Mac
    def hide(self): self.call("POST", f"/session/{self.s}/wda/keyboard/dismiss", {})
    away = ""  # another app that a press opened
    def stop(self): self.shut(); self.sim("terminate", self.u, self.app)
    def shut(self):  # on an iPad it stays in a window of its own, and its words are read for ours
        if self.away: self.sim("terminate", self.u, self.away); self.away = ""
    def link(self, to): self.sim("openurl", self.u, to)
    def alive(self): return f"UIKitApplication:{self.app}" in self.sim("spawn", self.u, "launchctl", "list")
    def yes(self): self.call("POST", f"/session/{self.s}/alert/accept", {})
    def fresh(self):
        """As on the day it was installed: everything the app has kept is gone."""
        d = self.home = self.sim("get_app_container", self.u, self.app, "data").strip()
        for f in glob.glob(glob.escape(d) + "/Documents/*") + glob.glob(glob.escape(d) + "/Library/*") if "/Containers/Data/" in d else []:
            shutil.rmtree(f, ignore_errors=True) if os.path.isdir(f) else os.path.exists(f) and os.remove(f)
        if self.asked: self.sim("privacy", self.u, "reset", "all", self.app); self.asked = False  # the phone forgets its answer to camera, place, voice, photo: the next page is asked again
    def keep(self):
        """What the app has kept is laid aside. shortcut: not the keychain, so after signing out Walk.first signs in again."""
        d = self.sim("get_app_container", self.u, self.app, "data").strip()
        if "/Containers/Data/" not in d: return False
        self.kept = tempfile.mkdtemp()
        for f in ("Documents", "Library"): shutil.copytree(f"{d}/{f}", f"{self.kept}/{f}", symlinks=True)
        return True
    def restore(self):
        self.fresh()
        for f in ("Documents", "Library"): shutil.copytree(f"{self.kept}/{f}", f"{self.home}/{f}", symlinks=True, dirs_exist_ok=True)
    def message(self, text, middle, y):
        """A message as the server would send it, to the closed app; the banner on the home screen is photographed and pressed."""
        self.stop(); f = f"{self.out}/message-sent.txt"; open(f, "w", encoding="utf-8").write(text); self.sim("push", self.u, self.app, f)
        for go in range(10):  # a slow computer lays the banner down later, and it stands for five seconds only
            if go == 5: self.sim("push", self.u, self.app, f)
            time.sleep(.5); self.shot("message-banner")
            if any(json.loads(text)["aps"]["alert"]["body"] in w for w in words(self.glance())): break
        self.tap(middle, y)
    def wake(self): self.shut(); self.sim("launch", self.u, self.app)  # from another app back to ours, as it was left
    def front(self):
        a = (self.call("GET", f"/session/{self.s}/wda/activeAppInfo") or {}).get("bundleId") or "?"
        if a not in (self.app, "?", "com.apple.springboard"): self.away = a
        return a
    def audit(self): return self.call("POST", f"/session/{self.s}/wda/performAccessibilityAudit", {"auditTypes": ["XCUIAccessibilityAuditTypeAll"]}, 180)

    def over(self): return False  # a sheet lies in the same page here

    asked = False

    def question(self, name=""):
        """The phone's own question over the app (camera, place, messages): its words, and its picture under this name; it is answered with no."""
        v = self.call("GET", f"/session/{self.s}/alert/text")
        if not isinstance(v, str) or not v:
            return ""
        if name: self.shot(name)
        b = self.call("GET", f"/session/{self.s}/wda/alert/buttons"); no = next((x for x in b if re.match("Don.t|Ne", x)), "") if isinstance(b, list) else ""  # of three buttons the first is "once", not "no"
        self.call("POST", f"/session/{self.s}/alert/dismiss", dict(name=no) if no else {}); self.asked = True; time.sleep(.8)
        return v

    def shot(self, name):
        tmp = os.path.join(self.out, "x.bmp")
        self.sim("io", self.u, "screenshot", "--type=bmp", tmp)
        try:
            raw = open(tmp, "rb").read(); self.glass = tuple(map(abs, struct.unpack("<ii", raw[18:26]))); self.last, self.clock = sample(raw), clock(raw)
        except (OSError, struct.error):
            self.last = []
            return ""
        if name == "now": self.now = raw; return name
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "70", *(["-Z", "1000"] if re.search(r"-a\d+$", name) else []), tmp, "--out", os.path.join(self.out, name + ".jpg")], capture_output=True, timeout=60)
        return name


    def quick(self, name):
        """The picture taken as "now" under a name of its own."""
        tmp = os.path.join(self.out, "x.bmp"); open(tmp, "wb").write(self.now); subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "70", "-Z", "1000", tmp, "--out", os.path.join(self.out, name + ".jpg")], capture_output=True, timeout=60)


class Droid(Phone):
    """The same phone for the walk, spoken to by adb and the open Android driver."""
    SETTINGS = {"enableMultiWindows": True, "waitForIdleTimeout": 300, "ignoreUnimportantViews": False}

    def __init__(self, udid, app, out, web=False):
        self.u = udid
        got = lambda what, pat: re.findall(pat, self.sh("wm " + what))[-1]  # the last line is the one that holds
        self.w, self.h = map(int, got("size", r"(\d+)x(\d+)")); self.k = int(got("density", r": (\d+)")) / 160
        super().__init__(udid, app, out, web)

    def adb(self, *a, text=True): return subprocess.run(["adb", "-s", self.u, *a], capture_output=True, text=text, timeout=120).stdout
    def sh(self, line): return self.adb("shell", line)

    def tree(self):
        for _ in range(4):
            v = self.call("GET", f"/session/{self.s}/source")
            if isinstance(v, str) and "<hierarchy" in v:
                try:
                    return nodes_android(v, self.app, self.w / self.k, self.h / self.k, self.k)
                except ET.ParseError:
                    pass
            time.sleep(1)
        raise SystemExit("tree")

    def glance(self): return self.tree()
    def full(self, x): return x

    def quick(self, name): os.path.exists(f"{self.out}/now.jpg") and os.replace(f"{self.out}/now.jpg", f"{self.out}/{name}.jpg")
    def px(self, *v): return " ".join(str(round(x * self.k)) for x in v)
    def tap(self, x, y): self.sh("input tap " + self.px(x, y))
    def drag(self, x, y, x2, y2, wait=0.05): self.sh("input keyevent BACK" if x == 1 else f"input draganddrop {self.px(x, y, x2, y2)} 700" if wait > .5 else f"input swipe {self.px(x, y, x2, y2)} 700")
    def keys(self, t): self.sh("input keyevent ENTER" if t == "\n" else "input text " + shlex.quote(t.replace(" ", "%s")))
    def hide(self): self.sh("input keyevent ESCAPE")
    def stop(self): self.sh("am force-stop " + self.app)
    def fresh(self): self.sh("pm clear " + self.app)
    def keep(self): return "kept" in self.sh(f"rm -rf /data/local/tmp/kept; cp -a /data/data/{self.app} /data/local/tmp/kept && echo kept")
    def restore(self): self.sh(f"find /data/data/{self.app} -mindepth 1 -delete; cp -a /data/local/tmp/kept/. /data/data/{self.app}/")
    def wake(self): self.sh("input keyevent BACK")
    def link(self, to): self.sh(f"am start -a android.intent.action.VIEW -d {shlex.quote(to)} {self.app}")
    def alive(self): return bool(self.sh("pidof " + self.app).strip())
    def audit(self): return []
    def over(self): return len(set(re.findall(r"Window #\d+ Window\{(\w+) u0 " + re.escape(self.app) + "/", self.sh("dumpsys window windows")))) > 1

    def front(self):
        m = re.search(r"ResumedActivity.*? u0 ([\w.]+)/", self.sh("dumpsys activity activities"))
        return m[1] if m else "?"

    def question(self, name=""):
        x = self.tree(); no = next((n for n in x if n["id"].endswith("permission_deny_button")), None)
        if not no:
            return ""
        if name: self.shot(name)
        self.tap((no["b"][0] + no["b"][2]) / 2, (no["b"][1] + no["b"][3]) / 2); time.sleep(.8)
        return " ".join(n["label"] for n in x if n["id"].endswith("permission_message")) or "?"

    def shot(self, name):
        raw = self.adb("exec-out", "screencap", text=False)
        w, h = struct.unpack("<II", raw[:8]) if len(raw) > 16 else (0, 0); body = raw[len(raw) - w * h * 4:]  # the head is 12 or 16 bytes long
        if not w or len(body) != w * h * 4:
            self.last = []
            return ""
        raw = b"BM" + bytes(8) + struct.pack("<I", 54) + bytes(4) + struct.pack("<ii", w, -h) + bytes(2) + struct.pack("<H", 32) + bytes(24) + body; self.last, self.clock = sample(raw), clock(raw)
        n = 2 if w > 1000 and re.search(r"-a\d+$", name) else 1; ppm = bytearray()
        for y in range(0, h - h % n, n):
            row = body[y * w * 4:(y + 1) * w * 4]; line = bytearray(3 * ((w + n - 1) // n))
            for c in range(3): line[c::3] = row[c::4 * n]
            ppm += line
        with open(os.path.join(self.out, name + ".jpg"), "wb") as f:
            subprocess.run(["cjpeg", "-quality", "70"], input=b"P6 %d %d 255\n" % ((w + n - 1) // n, h // n) + ppm, stdout=f, timeout=60)
        return name


class Walk:
    def __init__(self, phone, conf, job, out, pause=time.sleep):
        self.p, self.c, self.j, self.o, self.zz = phone, conf, job, out, pause
        self.nr, self.red, self.trail, self.known, self.asked, self.poor, self.kept, self.opened, self.spent, self.wide = 0, 0, [], set(), 0, False, False, 0, 0, 10 ** 6
        self.end = min(time.time() + 60 * job.get("minutes", 300), float(os.environ.get("WALK_END") or "inf"))
        self.rows, self.log_ = open(f"{out}/rows.tsv", "a"), open(f"{out}/walk.txt", "a")
        self.rows.write("\t".join(HEAD) + "\n")
        k = conf.get("kinds") if job.get("skip") else None; self.kind, self.old, self.had = (Kinds(k["names"]), k["done"], {}) if k else (None, {}, {})

    def log(self, t): self.log_.write(time.strftime("%H:%M:%S ") + t + "\n"); self.log_.flush()

    def stand(self):
        """What the stand-in was asked since the last look; an answer it did not have makes a page that says nothing about the app."""
        try: t = open(f"{self.o}/stand.txt", errors="replace").read().split("\n")[:-1]
        except OSError: return []  # a made phone has none
        new, self.asked = t[self.asked:], len(t); return new

    def sent(self):
        """Did the app send something since the last look? The lines stay new for lacks()."""
        old = self.asked; new = self.stand(); self.asked = old; return any("\tPOST\t/api/" in l for l in new)

    def tell(self, word):
        """To the stand-in, which keeps the lists this phone sent: they are kept, go back or go away together with what the app itself has kept."""
        with open(f"{self.o}/phone.txt", "a") as f: f.write(word + "\n")

    def lacks(self, press=False):  # an answer made up for something a phone sends says nothing about the press that sent it
        return any(("\tNOT RECORDED" in l or press and "\tMADE UP" in l) and "\t/api/" in l for l in self.stand())

    def begin(self):
        """The app's first start: the page that shows only then is left, and the app must ask the stand-in, else every page is only its error page."""
        x = self.open(dict(link=self.c["home_link"])); p = self.find(x, self.c["once"])
        for _ in range(5):  # a slow computer shows it later
            if p: break
            x = self.settle(6, 3); p = self.find(x, self.c["once"])
        if p: self.p.tap(*self.middle(p)); x = self.settle()
        self.front_page = words(x)
        for _ in range(30):
            if sum("\tTLS\t" not in l for l in open(f"{self.o}/stand.txt", errors="replace")) > 1: return True  # the first line is go.sh's own
            self.zz(2)
        self.p.shot("deaf"); return False

    def row(self, screen, scroll, p, result, poor=None, **k):
        if poor is None: poor = self.lacks() or self.poor
        if poor and not result.startswith(("APP GONE", "APP BROKE")): k["note"] = " ".join(filter(None, ["saw", result, k.get("note")])); result = "NOT RECORDED"  # neither red nor green; but no answer at all may end the app
        self.nr += 1; self.red += result.startswith(RED)
        l, t, r, b = p["b"] if p else (0, 0, 0, 0)
        v = dict(nr=self.nr, screen=screen, scroll=scroll, id=p["id"] if p else "", label=(p["label"] or p["value"])[:200] if p else "", width=round(r - l), height=round(b - t), x=round(l), y=round(t), result=result, **k)
        v["class"] = p["t"] if p else "Screen"
        self.rows.write("\t".join(re.sub(r"\s+", " ", str(v.get(h, ""))) for h in HEAD) + "\n"); self.rows.flush()

    def settle(self, limit=8, first=.8, was=None, least=0):
        """The page once it stands still: read twice alike. was = the page before a way back or an opening ("" = none): a page of this screen that is known, and is not that one, is taken at the first reading. Never after a press that is judged: there the page before it is a known one too."""
        t0 = time.time(); self.zz(first); x = self.p.glance(); self.wide = size(x)[0]; s = sig(x); end = time.time() + limit
        while time.time() < end:
            if was is not None and (y := self.p.read.get(s)) and sig(y) != was: return y
            self.zz(.4); y = self.p.glance(); t = sig(y)
            if t == s and time.time() - t0 >= least and (y := self.p.full(y)): return y
            s = t
        return self.p.tree()

    def find(self, x, st):
        ps = press_list(x, self.known)
        if isinstance(st, list):
            return next((p for p in ps if key(p) == tuple(st)), None)
        if st.startswith("web:"):  # one place of the foreign page, by its words: the first pattern that is there
            return next((p for w in st[4:].split("||") for p in shown(x) if p.get("foreign") and p["label"] and re.search(w, p["label"]) and 0 < self.middle(p)[1] < size(x)[1]), None)
        for w in st.split("||"):
            if w == "#EDIT":
                p = next((p for p in ps if p["t"] in FIELDS), None)
            elif w.startswith("#"):
                p = next((p for p in shown(x) if p["id"] == w[1:]), None)
            else:
                p = next((p for p in ps if p["label"].startswith(w)), None) or next((p for p in shown(x) if w in p["label"]), None)
            if p:
                return p

    def middle(self, p):  # of the part that stands on the screen: a row that rolls sideways hides half a place
        return (max(p["b"][0], 0) + min(p["b"][2], self.wide)) / 2, (p["b"][1] + p["b"][3]) / 2

    def down(self, x):
        if any(n["kb"] for n in x): self.p.hide(); x = self.settle(3, .5)  # a finger that slides over the keyboard writes words
        w, h = size(x); was = sig(x)
        a, b = (.55, .38) if any(n["kb"] for n in x) else (.72, .30)  # a field of several lines keeps its keyboard: the long way starts on the keys and rolls past a field
        self.p.drag(w / 2, h * a, w / 2, h * b); y = self.settle(4, .6)
        if sig(y) == was:  # a panel stands over the lower half
            self.p.drag(w / 3, h * .55, w / 3, h * .22); y = self.settle(4, .6)
        return y

    def step(self, st, x):
        if isinstance(st, str) and st.startswith("type:"): self.p.keys(st[5:])
        elif st == "key:Enter": self.p.keys("\n")
        elif st == "down": return self.down(x)
        elif st == "wait": self.zz(3)
        elif isinstance(st, str) and st.startswith("go:"): self.p.link(self.c["scheme"] + st[3:]); return self.settle(12, 1, "", 2.5)  # a second address in the running app
        elif st == "yes": self.p.yes()
        elif isinstance(st, str) and st.startswith("message:"): self.p.message(st[8:], size(x)[0] / 2, 45 if size(x)[1] < 700 else 80); self.zz(3)
        else:
            maybe = isinstance(st, str) and st.startswith("maybe:"); st = st[6:] if maybe else st  # a question that not every page asks
            p = self.find(x, st)
            for n in range(3 if maybe else 11):
                if p: break
                x = self.down(x) if n > 2 else self.settle(4, 2); p = self.find(x, st)  # first wait: a page that still loads would be scrolled past
            if not p and maybe: self.log(f"not asked: {st[:60]}"); return x
            if not p:
                self.lost = str(st); return x
            keys = [n["b"][1] for n in x if n["kb"]]
            if keys and min(keys) < self.middle(p)[1] < size(x)[1]: self.p.hide(); x = self.settle(3, .5); p = self.find(x, st) or p  # it lies under the keyboard: a finger would type
            bar = min((n["b"][1] for n in shown(x) if n["id"].startswith("tab-") and n["b"][1] > size(x)[1] * .8), default=None)
            if bar and not p["id"].startswith("tab-") and self.middle(p)[1] > bar - 8: x = self.down(x); p = self.find(x, st) or p  # it lies under the row of tabs: a finger would change the page
            self.p.tap(*self.middle(p)); return self.settle(6, .8, sig(x))
        return self.settle(6, .8)

    def state(self, s):
        """The answers of this screen's state (states.json, copied into the plan): the stand-in reads them from state.txt while this screen is walked, and the next screen replaces them; a screen without a state writes none."""
        with open(f"{self.o}/state.txt", "w") as f: f.write("".join(a + "\n" for a in s.get("answers", [])))

    def open(self, s, scrolls=0, more=True):
        t0 = time.time(); self.lost = ""; self.p.stop(); self.stand(); self.poor = False; self.state(s)
        if s.get("fresh"): self.p.fresh(); self.tell("fresh")
        elif self.kept and not self.j.get("plant"): self.p.restore(); self.tell("back")  # a town, a list or a language that an earlier press left behind would hide places of this page
        self.p.link(self.c["scheme"] + s["link"].split(self.c["scheme"])[-1]); x = self.settle(s.get("wait", 12), 1 if self.p.read else 2.5, "", 2.5)
        if self.p.question(): x = self.settle(6, 1)
        for _ in range(8):  # a slow computer: the app is not in front yet, or its page is still empty
            if self.p.front() == self.c["app"] and body(x) and len(words(x)) > 2: break
            x = self.settle(6, 3)
        self.trail = []
        for st in s.get("steps", []):
            self.trail.append(words(x)); x = self.step(st, x)
            if self.lost: break  # the steps after it would press on another page
        if self.lost and more: return self.open(s, scrolls, False)  # an answer that came late gives a sheet its other drawing: once more from the start
        if s.get("steps") and self.p.question(): x = self.settle(6, 1)  # the camera asks when a step opens it
        if s.get("nokb") and any(n["kb"] for n in x): self.p.hide(); x = self.settle(3, .5)
        for _ in range(0 if self.lost or not s.get("then") else 10):  # a slow computer: the page they lead to comes after the one before it stood still
            if re.search(s["then"], " / ".join(words(x))): break
            x = self.settle(4, 2)
        for _ in range(scrolls): x = self.down(x)
        self.poor = self.lacks(); self.opened += 1; self.spent += time.time() - t0; return x

    def passport(self, name, s, x, scroll, moved, kind):
        """What the picture shows, so that two pictures can be laid beside each other."""
        w, h = size(x)
        head = next((n["label"] for n in shown(x) if "Header" in n["tr"]), "")
        town = next((n["label"] for n in shown(x) if re.search(self.c["town"], n["label"])), "")
        json.dump(dict(address=s["link"], steps=s.get("steps", []), title=head, language=self.j["lang"], town=town, signed_in=self.j["who"] == "member", look=self.j["look"], goods=re.findall(r"(?:product|price-history)[/_]([\w-]+)", s["link"]),
                       build=self.c["version"], device=self.j["device"], width=w, screen_height=h, scroll=scroll, moved=round(moved), page_height=round(max([n["b"][3] for n in x if not n["kb"]] + [h]) + moved),
                       picture=kind, cropped=False, words=sorted(words(x)), time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), open(f"{self.o}/{name}.json", "w"), ensure_ascii=False)

    def was_chosen(self, p, x):
        """The page after another choice of the same row and then this one, when that shows that p had been chosen before; the app does not always say it."""
        spot = lambda q: (q["t"], q["b"][3] - q["b"][1], q["b"][1]); alike = [q for q in press_list(x, self.known) if spot(q) == spot(p) and q["b"] != p["b"] and q["en"] and p["t"] not in FIELDS]
        for o in sorted(alike, key=lambda q: abs(q["b"][0] - p["b"][0]))[:1]:
            self.p.tap(*self.middle(o)); y = self.settle(4, .8); self.p.shot("now"); look = self.p.last
            there = next((q for q in press_list(y, self.known) if key(q) == key(p) and spot(q) == spot(p)), None)
            if not there or self.p.front() != self.c["app"] or sig(y) == sig(x) or len(words(y) - words(x)) > 3 and not words(x) - words(y): continue  # a sheet came: pressing beside it would only close it
            self.p.tap(*self.middle(there)); z = self.settle(4, .8); self.p.shot("now")
            if sig(z) == sig(x) or words(z) == words(x) and (sig(z) != sig(y) or differ(look, self.p.last) > .004): return z

    def screen(self, s):
        """One screen: pictures of all of it, every place once, and every place of a sheet that one of them opens."""
        self.known = {i for i, _ in self.c["android"].get(s["name"].split("+")[0], []) if i}  # a sheet is found again by the places of the page it belongs to
        n, todo_sheets = s["name"], []; self.p.read = {}; done = set(map(tuple, self.c.get("done", {}).get(n.split("+")[0], []))) if self.j.get("skip") else ()  # pressed on this phone in an earlier run, and nothing under it is left
        x = self.open(s); own = self.c["app"]
        if self.p.front() != own and self.p.question(): x = self.settle(6, 1)  # the camera asked later than the steps ended
        pic = self.p.shot(f"{n}-p0"); self.passport(f"{n}-p0", s, x, 0, 0, "first screen")
        if self.lost: self.row(n, 0, None, "STEP NOT FOUND", note=self.lost, before=pic); return []
        text = " / ".join(sorted(words(x)))
        if s.get("own_page") and self.p.front() != own and re.search(s.get("then", ""), text): self.row(n, 0, None, "OTHER APP " + self.p.front(), before=pic, note="the chain's own page, as it should"); return []
        nothing = bool(s.get("nothing")) and (s["nothing"] != "ios" or self.j.get("platform") != "android") and not (self.j["look"] == "offline" and re.search(self.c["offline"], text))
        if nothing and not re.search(self.c["not_found"], text): x = self.settle(6, 1); text = " / ".join(sorted(words(x)))  # the page that says so draws after the frame
        if self.c["broke"] in words(x): self.row(n, 0, None, "APP BROKE", before=pic, note=text[:200]); return []
        if self.p.front() != own or len(words(x)) < 3 or not body(x) or bool(re.search(self.c["not_found"], text)) != nothing:
            self.row(n, 0, None, "NOT OPENED", before=pic, note=text[:200]); return []
        if not re.search(s.get("then", ""), text): self.row(n, 0, None, "NOT OPENED", before=pic, note="another page: " + text[:200]); return []
        if s.get("then"): self.row(n, 0, None, "NEW PAGE", before=pic, note="the steps lead to the page they name")
        if self.j["look"] == "dark" and self.p.last and sum(map(sum, self.p.last)) / 3 / len(self.p.last) > 110: self.row(n, 0, None, "NOT DARK", before=pic)
        if self.j["look"] == "dark" and self.p.clock < 90 and n in self.c["main"]: self.row(n, 0, None, "CLOCK UNREADABLE", before=pic, note=str(self.p.clock))
        if self.j["look"] == "offline" and n in self.c["main"] and not (self.j["who"] == "guest" and n in ("account", "alerts")) and not re.search(self.c["offline"], text): self.row(n, 0, None, "NO WORD OFFLINE", before=pic, note=text[:200])
        if s.get("steps") is None or not s.get("found"):
            a = self.p.audit()  # Apple's own test of the page: contrast, cut text, names, sizes
            json.dump(a, open(f"{self.o}/{n}-apple.json", "w"), ensure_ascii=False)
        seen, shapes, page, moved = dict.fromkeys(map(tuple, s.get("seen", []))), {}, 0, 0
        frame = {key(p) for p in press_list(x) if p["id"].startswith(("tab-", "rail-"))} if not s.get("tabs") else set()
        before, top = pic, words(x)
        while True:
            base, w0, look0 = sig(x), words(x), self.p.last
            w, h = size(x); bar = min([p["b"][1] for p in x if p["id"].startswith("tab-") and p["b"][1] > h / 2] or [h - 110 if self.j.get("web") else h])
            todo, full = [], page < s.get("press_pages", self.j.get("press_pages", 99))
            for p in press_list(x, self.known):
                k, q, c = key(p), shape(p), self.middle(p)[1]
                if not full or k in seen or k in frame or not 0 < c < h - 2 or (c > bar and not p["id"].startswith("tab-")): continue
                if k in done: seen[k] = 1; self.row(n, page, p, "PRESSED BEFORE"); continue
                if self.kind and (kind := self.kind(p["t"], p["id"], p["label"] or p["value"]))[0] != "~":
                    had = self.had.setdefault(n.split("+")[0], set(self.old.get(n.split("+")[0], [])))  # its kind was pressed here, in an earlier run or in this walk
                    if kind in had: seen[k] = 1; self.row(n, page, p, "PRESSED BEFORE"); continue
                else: kind = ""
                if not kind and shapes.get(q, 0) >= s.get("same", 3) and p["t"] not in FIELDS and (p["id"] or q[2] > 40): seen[k] = 1; self.row(n, page, p, "SAME KIND"); continue
                seen[k] = 1; shapes[q] = shapes.get(q, 0) + 1; todo.append(k); kind and had.add(kind)
            for k in todo:
                if time.time() > self.end: self.row(n, page, None, "NOT WALKED", note="time is up"); return []
                here = lambda: next((o for o in press_list(x, self.known) if key(o) == k and 0 < self.middle(o)[1] < h - 2), None)
                p = here()
                if not p: x = self.open(s, page); base, w0 = sig(x), words(x); p = here(); look0 = []
                if not p:  # a list that loads while it is scrolled stands elsewhere now: the whole page is looked through
                    x = self.open(s)
                    for _ in range(page + 3):
                        if p := here(): break
                        x = self.down(x)
                    base, w0 = sig(x), words(x)
                if not p: self.row(n, page, dict(t=k[0], id=k[1], label=k[2], value="", b=(0, 0, 0, 0)), "WENT AWAY", before=before); continue
                if not look0: self.p.shot("now"); look0 = self.p.last
                for again in (0, 1):
                    if again:  # the page was still rolling, or its place lay under a bar at the top or at the foot: once more, in the open
                        if self.middle(p)[1] < 120: self.p.drag(w / 2, h * .4, w / 2, h * .6)
                        elif self.middle(p)[1] > h * .6 and not p["id"].startswith("tab-"): self.p.drag(w / 2, h * .6, w / 2, h * .4)
                        x = self.settle(4, 1); q = here(); base, w0 = sig(x), words(x)
                        if not q: break
                        p = q; self.p.shot("now"); look0 = self.p.last
                    at = self.middle(p); at = (p["b"][0] + 20, at[1]) if again and p["t"] == "StaticText" else at  # a link at the left of a line as wide as the page
                    t0 = time.time(); self.p.tap(*at); self.zz(.7); self.p.shot("now"); quick = differ(look0, self.p.last) if look0 else 0; y = self.settle(6, .1); ms = int(1000 * (time.time() - t0)); asked = self.p.question(f"{n}-q{self.nr + 1:04d}")
                    after = self.p.shot(f"{n}-a{self.nr + 1:04d}"); px = differ(look0, self.p.last) if look0 else 0
                    app = self.p.front(); app = own if asked else app
                    r = judge(p, x, y, self.trail, app == own or self.p.alive(), app, own, px, self.c)
                    if r == "NOTHING" and asked: r = "ASKED"
                    if r in ("NOTHING", "ONLY CLOSES") and (s["link"] == self.c["home_link"] or len(words(x) & self.front_page) > .6 * len(self.front_page)) and re.search(self.c["to_home"], p["id"] or p["label"]): r = "ALREADY ON"  # the way home, pressed at home
                    if r == "NOTHING" and p["id"].startswith("header-") and sum(q["label"] == p["label"] for q in shown(x)) > 1: r = "ALREADY ON"  # the page it leads to, by its title
                    if r == "NOTHING" and re.search(self.c["sends"], p["id"] or p["label"]) and any(q["t"] in FIELDS for q in shown(x)): r = "FIELD IS EMPTY"
                    if r == "NOTHING" and re.search(self.c["again"], p["label"]) and self.sent(): r = "SENT AGAIN"  # and it failed again, as this state makes it
                    if r == "NOTHING" and self.j["who"] == "member" and re.search(self.c["signs_in"], p["label"]): r = "ALREADY ON"  # signed in is what it asks for
                    if r == "ONLY CLOSES" and re.search(self.c["closes"], f"{p['id']} {p['label']}"): r = "CLOSES, AS IT SHOULD"
                    if r == "ONLY CLOSES" and leads(p, y): r = "NEW PAGE"  # not a sheet: a row that leads to the page it names, and the walk came from there
                    if r == "NOTHING" and p["value"] == "1" and re.search(self.c["all"], p["label"]): r = "ALREADY ON"  # "all" goes off only when one is chosen
                    if r == "NOTHING" and re.search(self.c["map"], p["label"]): r = "MAP"  # its own finger moves are not a press
                    if r in ("NOTHING", "ONLY CLOSES") and (self.j["look"] == "offline" or s.get("dead")) and (re.search(self.c["again"], p["label"]) or re.search(self.c["offline"], " / ".join(words(x))) and re.search(self.c["offline"], " / ".join(words(y)))): r = "STILL OFFLINE"  # asked again, or another page, and there is still no network
                    if r == "NOTHING" and quick > .004:  # a message that lives 2.5 seconds is gone before a slow computer has read the page: an eye looks at the quick picture
                        r = "SEEN SHORTLY"
                        self.p.quick(after)
                    if r == "NOTHING": self.zz(2); y = self.p.tree(); r = "LATE" if sig(y) != base else r
                    if r != "NOTHING": break
                if r == "NOTHING" and (z := self.was_chosen(p, x)): r, y = "ALREADY ON", z
                note = " ".join(filter(None, [asked, "the first press did nothing" if again and r != "NOTHING" else ""]))
                if p["t"] in FIELDS and r in ("ADDED", "CHANGED", "NEW PAGE", "MARK ONLY", "PICTURE ONLY") and any(q["kb"] for q in y):
                    for l in "ma": self.p.keys(l); self.zz(.7)  # as a hand does: two letters at once lose the second one on a slow computer
                    old = [q["value"] for q in x if q["t"] in FIELDS]; typed = lambda: any("ma" in v.lower() or "12" in v and v not in old for v in got)
                    for go in range(4):  # a slow computer shows the letters one after the other
                        z = self.settle(3, .5); got = [q["value"] for q in z if q["t"] in FIELDS]
                        if typed() or self.c["broke"] in words(z): break
                        for l in "12" if go == 1 else "": self.p.keys(l); self.zz(.7)  # a field for a code takes digits only
                    if self.c["broke"] in words(z): r = "APP BROKE"; self.p.shot(after)
                    elif not typed() and p["t"] != "SecureTextField": r, note = "TYPES NOTHING", " | ".join(got)[:120]; self.p.shot(after)
                w1, poor = words(y), self.lacks(True) or self.poor  # before a new opening looks at its own answers only
                if r == "CHANGED" and p["t"] not in FIELDS and another(x, y, top): r = "NEW PAGE"
                if r == "NEW PAGE" and self.p.over(): r = "ADDED"  # a sheet in a window of its own hides the words under it
                if r not in RED and not r.startswith("OTHER"):
                    fresh = [key(q) for q in press_list(y) if key(q) not in seen and key(q) not in frame]
                    if fresh and r in ("ADDED", "CHANGED") and p["t"] not in FIELDS and not s.get("found"):
                        todo_sheets.append(dict(name=f"{n}+{self.nr + 1}", link=s["link"], steps=s.get("steps", []) + ["down"] * page + [list(k)], same=s.get("same", 3), pages=4, found=1, fresh=s.get("fresh"), answers=s.get("answers", []), nothing=s.get("nothing") and bool(re.search(self.c["not_found"], " / ".join(w1))), seen=[list(v) for v in seen], shape=sorted({(q[0], q[1]) for q in fresh})))
                back = ""
                if r not in ("NOTHING", "OFF", "ALREADY ON"):
                    if app == own or self.p.alive():  # opening again costs ten times as much, so the page's own way back is tried first
                        same = lambda z, how: how if sig(z) == base else "same words" if words(z) == w0 else ""
                        if app == own and self.j["device"] == "pad" and self.j.get("platform") != "android": z = y  # there the app is a window, and a finger drawn from its edge makes it small: only by its button or by opening again
                        elif app == own: self.p.drag(1, h / 2, w * .9, h / 2); z = self.settle(3, .5, sig(y)); back = same(z, "back ok")
                        else: self.p.wake(); z = self.settle(4, 1); back = same(z, "woken")
                        out = [q for q in press_list(z) if q["en"] and re.search(self.c["leave"], q["label"])] if app == own and not back else []
                        if out: self.p.tap(*self.middle(min(out, key=lambda q: bool(re.match("Natrag|Back", q["label"]))))); z = self.settle(4, .5, sig(z)); back = "by its button" if same(z, "back ok") else ""
                        if back: x = z; base = sig(x)
                    if not back: back = "opened again"; x = self.open(s, page); base = sig(x); w0 = words(x)
                    look0 = []
                if re.search(self.c["signs_out"], p["label"]) and self.j["who"] == "member" and self.j["look"] != "offline": self.first(again=True); x = self.open(s, page); base, w0, look0 = sig(x), words(x), []
                small = min(p["b"][2] - p["b"][0], p["b"][3] - p["b"][1]) < 43.5
                self.row(n, page, p, r, poor, new_words=" / ".join(sorted(w1 - w0))[:300], words_gone=" / ".join(sorted(w0 - w1))[:120], ms=ms, before=before, after=after, back=back, note=" ".join(filter(None, [note, "smaller than 44" if small else ""])))
            page += 1
            if any(q.get("foreign") for q in x): break  # a foreign page is not rolled through
            if page >= s.get("pages", 6): self.row(n, page, None, "MORE BELOW, NOT WALKED"); break
            ys = {(q["id"], q["label"]): q["b"][1] for q in x if q["label"]}
            y = self.down(x)
            if sig(y) == sig(x): break
            step = sorted(ys[k] - q["b"][1] for q in y for k in [(q["id"], q["label"])] if k in ys and ys[k] != q["b"][1])
            moved += step[len(step) // 2] if step else 0
            x = y; before = self.p.shot(f"{n}-p{page}"); self.passport(f"{n}-p{page}", s, x, page, moved, "part of the whole page")
        if page and not s.get("found") and self.j.get("platform") != "android" and self.j["device"] != "pad":  # a press on the clock goes to the top of the page; on an iPad the window's own dots stand there
            self.p.tap(w / 2, 6); y = self.settle(4, 1)
            was = words(y)
            if len(was & top) < .6 * len(top): self.p.drag(w / 2, h * .35, w / 2, h * .7); y = self.settle(4, .6)  # a link may open the page further down: at the real top a pull moves nothing
            if words(y) != was: self.row(n, page, None, "NOT TO THE TOP", before=before, after=self.p.shot(f"{n}-top"))
        if self.j.get("compare"):  # what the other phone has here and this one has not
            ids, labels = {k[1] for k in seen}, {k[2] for k in seen}
            for i, l in self.c["android"].get(n, []):
                if not (plain(i) in ids if i else re.sub(r"\d+", "#", l)[:150] in labels):
                    self.row(n, 0, dict(t="", id=i, label=l, value="", b=(0, 0, 0, 0)), "MISSING HERE", before=pic)
        self.log(f"END {n} places {len(seen)}, so far opened {self.opened} times in {self.spent:.0f} s; " + ", ".join(f"{k} {n} x {t / n:.2f}" for k, (n, t) in sorted(COST.items(), key=lambda x: -x[1][1])[:9]))
        return todo_sheets

    def fell(self, name, e):
        """The driver or this script fell: the screen is told, the next one is walked."""
        self.log(traceback.format_exc()); self.row(name, 0, None, "SCREEN BROKE OFF", note=repr(e)[:200]); return []

    def first(self, again=False):
        """Signing in and something on the list, by the app's own pages; then the state is laid aside, and every page opens from it."""
        known = self.known
        for st in self.j.get("first", []):
            if again and st.get("once"): continue
            self.known = set()
            try:
                for _ in range(3):  # a slow phone lets the address or the code fall beside its field; a member's part is not walked signed out
                    x = self.open(st)
                    if not (st.get("gone") and (self.lost or self.find(x, st["gone"]))): break
                else: self.log("NOT SIGNED IN"); self.known = known; return again
            except Exception as e: self.fell("first", e); continue
            finally: self.kept = False  # the next step goes on from this one
            if self.lost or not re.search(st["then"], " / ".join(words(x))): self.row("first", 0, None, "NOT OPENED", note=f"{st['link']} {self.lost}", before=self.p.shot("first"))
        self.p.stop(); self.known = known
        try: self.kept = self.p.keep(); self.tell("keep")
        except OSError as e: self.log(repr(e)[:300])
        self.log("kept" if self.kept else "NOT KEPT")
        return True

    def run(self, plan):
        shapes = set()
        if not self.begin(): return None
        if not self.first(): return None
        if self.j["look"] == "offline": open(f"{self.o}/offline", "w").close()  # go.sh takes the network away
        if self.j["look"] == "offline": self.zz(4)
        rest = [dict(s) for s in plan]; falls = 0
        while rest:
            s = rest.pop(0)
            if time.time() > self.end or falls > 3: self.row(s["name"], 0, None, "NOT WALKED", note="time is up" if falls < 4 else "the walk broke off four times"); continue
            for k in ("same", "pages"): s[k] = min(s.get(k, 9), self.j.get(k, 99))
            try: found = self.screen(s)
            except Exception as e: falls += 1; found = self.fell(s["name"], e)
            for f in found:
                q = json.dumps(f.pop("shape"))
                if q not in shapes: shapes.add(q); rest.insert(0, f)
        self.log(f"ALL ENDED rows {self.nr} red {self.red}")
        return self.red


def pics(kit, part, out, udid):  # a job with "pics": entry.py of the kit walks both builds in both languages, one group of paths
    return subprocess.call([sys.executable, "-I", f"{kit}/pics/entry.py", kit, str(part), out, udid])


def main(kit, part, out, udid):
    conf, jobs = json.load(open(f"{kit}/conf.json")), json.load(open(f"{kit}/jobs.json"))
    job = jobs[int(part) - 1]
    if job.get("pics"): return pics(kit, part, out, udid)  # the picture walk of the kit's pics folder (add.py put it there)
    plan = [s for s in json.load(open(f"{kit}/plan.json")) if s["name"] in job["screens"]]
    for k in ("version", "offline"): conf[k] = conf[k][job.get("platform", "iphone")]
    if job.get("web"):  # the same pages in the phone's own browser
        plan = [dict(s, link=s["link"].replace(conf["scheme"], "https://")) for s in plan]; conf.update(app="com.apple.mobilesafari", home_link=conf["home_link"].replace(conf["scheme"], "https://"), scheme="https://", android={})
    red = Walk((Droid if job.get("platform") == "android" else Phone)(udid, conf["app"], out, bool(job.get("web"))), conf, job, out).run(plan)
    if red is None: return 4
    json.dump(dict(part=int(part), of=len(jobs), job=job, version=conf["version"], recorded=conf.get("recorded"), red=red), open(f"{out}/END.json", "w"))
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
