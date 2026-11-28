import json, os, shutil, subprocess, sys, time, urllib.request, urllib.parse, urllib.error, datetime

TOKEN = os.environ["TG_TOKEN"]
MAX_LATE = 180  # minutes after the scheduled time that a post may still go out
now = datetime.datetime.utcnow() + datetime.timedelta(hours=3, minutes=30)  # Tehran
today = now.strftime("%Y-%m-%d")
dow = (now.weekday() + 1) % 7  # Sun=0 ... Sat=6

NOW = "--now" in sys.argv
if NOW:
    cfg = json.loads(os.environ["POST_JSON"])
else:
    cfg = json.load(open("posts.json", encoding="utf-8"))
try:
    sent = json.load(open("sent.json", encoding="utf-8"))
except Exception:
    sent = {}
sent = {k: v for k, v in sent.items() if k.split("|")[1] == today}


def api(method, **fields):
    url = "https://api.telegram.org/bot%s/%s" % (TOKEN, method)
    req = urllib.request.Request(url, urllib.parse.urlencode(fields).encode())
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as e:
        print("error:", method, e.read().decode("utf-8", "ignore")[:300])
    except Exception as e:
        print("error:", method, type(e).__name__)
    return None


def send(p):
    data = {"chat_id": cfg["chat"]}
    a = p.get("audio")
    if a:
        method = a["m"]
        data.update(a["f"])
        if p.get("html"):
            data["caption"] = p["html"]
            data["parse_mode"] = "HTML"
    elif p.get("photo"):
        method = "sendPhoto"
        data["photo"] = p["photo"]
        data["caption"] = p["html"]
        data["parse_mode"] = "HTML"
    else:
        method = "sendMessage"
        data["text"] = p["html"]
        data["parse_mode"] = "HTML"
    if p.get("kb"):
        data["reply_markup"] = json.dumps({"inline_keyboard": p["kb"]}, ensure_ascii=False)
    r = api(method, **data)
    return bool(r and r.get("ok"))


def fetch(a):
    f = a["f"]
    if a["m"] == "sendAudio" and f["audio"].startswith("http"):
        req = urllib.request.Request(f["audio"], headers={"User-Agent": "Mozilla/5.0"})
        return urllib.request.urlopen(req, timeout=120).read(50 * 1024 * 1024)
    if a["m"] == "sendAudio":
        fid = f["audio"]
    else:
        # message link: forward inside the source chat to learn the file_id, then delete the copy
        src = f["from_chat_id"]
        r = api("forwardMessage", chat_id=src, from_chat_id=src, message_id=f["message_id"])
        if not r or not r.get("ok"):
            return None
        msg = r["result"]
        api("deleteMessage", chat_id=src, message_id=msg["message_id"])
        obj = msg.get("audio") or msg.get("voice") or msg.get("document") or msg.get("video")
        if not obj:
            print("the message has no audio file")
            return None
        fid = obj["file_id"]
    r = api("getFile", file_id=fid)
    if not r or not r.get("ok"):
        return None
    url = "https://api.telegram.org/file/bot%s/%s" % (TOKEN, r["result"]["file_path"])
    return urllib.request.urlopen(url, timeout=120).read()


def send_voice(p):
    try:
        raw = fetch(p["audio"])
    except Exception as e:
        print("download error:", type(e).__name__)
        return False
    if not raw:
        print("could not get the audio file")
        return False
    open("in.audio", "wb").write(raw)
    if not shutil.which("ffmpeg"):
        subprocess.run("sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg", shell=True)
    c = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", "in.audio", "-vn", "-c:a", "libopus", "-b:a", "48k", "voice.ogg"])
    if c.returncode != 0:
        print("ffmpeg failed")
        return False
    cmd = ["curl", "-sS", "-X", "POST", "https://api.telegram.org/bot%s/sendVoice" % TOKEN,
           "--form-string", "chat_id=" + cfg["chat"], "-F", "voice=@voice.ogg"]
    if p.get("html"):
        cmd += ["--form-string", "parse_mode=HTML", "--form-string", "caption=" + p["html"]]
    if p.get("kb"):
        cmd += ["--form-string", "reply_markup=" + json.dumps({"inline_keyboard": p["kb"]}, ensure_ascii=False)]
    out = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return bool(json.loads(out.stdout).get("ok"))
    except Exception:
        print("error:", out.stdout[:300], out.stderr[:200])
        return False


if NOW:
    bad = 0
    for p in cfg["posts"]:
        ok = send_voice(p) if (p.get("voice") and p.get("audio")) else send(p)
        print("sent now" if ok else "FAILED")
        bad += 0 if ok else 1
    sys.exit(1 if bad else 0)

for p in cfg["posts"]:
    if dow not in p["days"]:
        continue
    for t in p["times"]:
        h, m = [int(x) for x in t.split(":")]
        sched = now.replace(hour=h, minute=m, second=0, microsecond=0)
        late = (now - sched).total_seconds() / 60
        key = "%s|%s|%s" % (p["id"], today, t)
        if 0 <= late <= MAX_LATE and key not in sent:
            ok = send_voice(p) if (p.get("voice") and p.get("audio")) else send(p)
            if ok:
                sent[key] = 1
                print("sent", key)
                time.sleep(2)

json.dump(sent, open("sent.json", "w", encoding="utf-8"))
  
