"""Cutenessday bot (Queue-Version): postet jeden Tag ein vorbereitetes Bild aus dem Ordner queue/.
Optional: eigene Caption pro Bild als gleichnamige .txt-Datei (z.B. 001.png + 001.txt).
Ohne .txt schreibt Gemini (nur Text) eine Caption; wenn Gemini ausfaellt, kommt eine Standard-Caption."""
import base64, datetime as dt, io, json, os, random, shutil, subprocess, time
from pathlib import Path
import requests
from PIL import Image, ImageFilter
 
ROOT = Path(__file__).parent
MEDIA = ROOT / "media"
QUEUE = ROOT / "queue"
GRAPH = "https://graph.facebook.com/v21.0"
GEMINI_MODELS = [os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), "gemini-3.1-flash-lite",
                 "gemini-3.6-flash", "gemini-flash-latest"]
DRY = os.getenv("DRY_RUN") == "1"
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}
 
# ===================== HIER ANPASSEN =====================
# Wochenplan: weekday (0=Mon) -> "image" oder "reel" (Reel = Bild mit sanftem Zoom, 8 Sek.)
PLAN = {0: "image", 1: "image", 2: "reel", 3: "image", 4: "image", 5: "reel", 6: "image"}
SPECIAL_DAY = 1  # Dienstag = Cutenessday
VOICE = ("warm, playful, wholesome best-friend tone; short sentences; 2-3 emojis max; "
         "never salesy; never negative; simple English")
BASE_TAGS = ["#cutenessday", "#cute", "#adorable"]
EXTRA_TAGS = ["#wholesome", "#happyvibes", "#dailyinspiration", "#positivevibes", "#cutepets", "#babyanimals",
              "#kitten", "#puppy", "#animallovers", "#petsofinstagram", "#feelgood", "#smile", "#littlemoments",
              "#cuteanimals", "#goodvibes"]
FALLBACK_CAPTIONS = [
    "Your daily dose of cute has arrived 🐾\nSmall moments, big happiness.\nWhat made you smile today?",
    "Pause. Breathe. Smile. 💗\nThis is your reminder to enjoy the little things.\nTag someone who needs this today!",
    "Good friends make life sweeter 🧸\nHappiness really is found in the little moments.\nWho is your cuddle buddy?",
    "Sending you a little smile for today ☀️\nBe gentle with yourself, you are doing great.\nHow is your day going?",
]
FALLBACK_SPECIAL = [
    "Happy Cutenessday! 💗🐾\nHere is your weekly dose of pure cuteness.\nWho is your cutest friend?",
    "It's Cutenessday! 🌸\nTime for a big smile and a little cuddle.\nDrop a 💗 if this made you smile!",
]
# =========================================================
 
 
def gemini_json(system, parts):
    body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}}
    key = os.environ["GEMINI_API_KEY"]
    for attempt in range(3):
        for model in GEMINI_MODELS:
            try:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  params={"key": key}, json=body, timeout=90)
            except requests.exceptions.RequestException as e:
                print("model", model, "error:", type(e).__name__)
                continue
            if r.status_code != 200:
                print("model", model, "failed:", r.status_code, r.text[:150])
                continue
            return json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        time.sleep(20)
    raise RuntimeError("Gemini nicht erreichbar")
 
 
def make_tags(extra=None):
    tags = BASE_TAGS + [t if t.startswith("#") else "#" + t for t in (extra or [])]
    pool = [t for t in EXTRA_TAGS if t not in tags]
    random.shuffle(pool)
    return list(dict.fromkeys(tags + pool))[:15]
 
 
def build_caption(item, special, today):
    """1) eigene .txt, 2) Gemini sieht das Bild, 3) Standard-Caption."""
    txt = item.with_suffix(".txt")
    if txt.exists() and txt.read_text(encoding="utf-8").strip():
        cap = txt.read_text(encoding="utf-8").strip()
        if "#" not in cap:
            cap += "\n.\n.\n" + " ".join(make_tags())
        return cap + "\n\n(AI-generated image)"
    try:
        im = Image.open(item).convert("RGB")
        im.thumbnail((896, 896))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        day = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][today.weekday()]
        system = f"""You are the social media editor of the Instagram account @cutenessday (cute baby animals, nature,
positive quotes, feel-good moments). Brand voice: {VOICE}.
You get ONE image. Write the post text for exactly what is visible.
Caption: line 1 a short scroll-stopping hook (max 10 words; if the image shows a quote, use its message), then 1-2 warm
sentences about the scene, last line a simple question inviting comments. Max 280 characters, no hashtags.
{'This is the weekly special: weave in a playful Happy Cutenessday.' if special else f'Today is {day}; a weekday nod is optional.'}
Hashtags: exactly 8, lowercase: 2 broad, 4 niche matching the animal or scene, 2 mood tags.
Return ONLY valid JSON with keys: caption, hashtags (list)."""
        data = gemini_json(system, [{"inline_data": {"mime_type": "image/jpeg",
                                                    "data": base64.b64encode(buf.getvalue()).decode()}},
                                    {"text": "Write the post for this image."}])
        return data["caption"].strip() + "\n.\n.\n" + " ".join(make_tags(data["hashtags"])) + "\n\n(AI-generated image)"
    except Exception as e:
        print("Caption-Fallback wegen:", type(e).__name__, str(e)[:120])
        cap = random.choice(FALLBACK_SPECIAL if special else FALLBACK_CAPTIONS)
        return cap + "\n.\n.\n" + " ".join(make_tags()) + "\n\n(AI-generated image)"
 
 
def next_queue_image():
    files = sorted(p for p in QUEUE.iterdir() if p.suffix.lower() in IMG_EXT) if QUEUE.exists() else []
    return (files[0] if files else None), len(files)
 
 
def prepare_image(src, fmt, out):
    """Bild auf Instagram-Format bringen (Feed 4:5 bzw. Reel 9:16 mit unscharfem Hintergrund)."""
    img = Image.open(src).convert("RGB")
    w, h = img.size
    if fmt == "image":
        ratio = w / h
        if ratio < 0.8:
            new_h = int(w / 0.8)
            top = int((h - new_h) * 0.4)
            img = img.crop((0, top, w, top + new_h))
        elif ratio > 1.91:
            new_w = int(h * 1.91)
            left = (w - new_w) // 2
            img = img.crop((left, 0, left + new_w, h))
        img = img.resize((1080, int(img.height * 1080 / img.width)), Image.LANCZOS)
    else:
        bg = img.copy()
        sc = max(1080 / bg.width, 1920 / bg.height)
        bg = bg.resize((int(bg.width * sc), int(bg.height * sc)), Image.LANCZOS)
        left, top = (bg.width - 1080) // 2, (bg.height - 1920) // 2
        bg = bg.crop((left, top, left + 1080, top + 1920)).filter(ImageFilter.GaussianBlur(40))
        fg = img.resize((1080, int(img.height * 1080 / img.width)), Image.LANCZOS)
        if fg.height > 1920:
            t = (fg.height - 1920) // 2
            fg = fg.crop((0, t, 1080, t + 1920))
        bg.paste(fg, (0, (1920 - fg.height) // 2))
        img = bg
    img.save(out, "JPEG", quality=92)
 
 
def make_reel(img_path, out_path):
    music = sorted((ROOT / "assets" / "music").glob("*.mp3"))
    cmd = ["ffmpeg", "-y", "-i", str(img_path)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(random.choice(music))]
    cmd += ["-vf", "zoompan=z='min(zoom+0.0007,1.2)':d=240:s=1080x1920:fps=30,format=yuv420p",
            "-t", "8", "-c:v", "libx264", "-r", "30"]
    cmd += ["-c:a", "aac", "-shortest"] if music else ["-an"]
    subprocess.run(cmd + [str(out_path)], check=True, capture_output=True)
 
 
def git(*args):
    subprocess.run(["git", *args], check=True, cwd=ROOT)
 
 
def publish_files(paths):
    """Medien ins (oeffentliche) Repo committen, damit Instagram sie per raw.githubusercontent.com laden kann."""
    git("config", "user.name", "cuteness-bot")
    git("config", "user.email", "bot@users.noreply.github.com")
    git("add", "-A")
    git("commit", "-m", f"post {dt.date.today()}")
    git("push")
    repo = os.environ["GITHUB_REPOSITORY"]
    branch = os.getenv("GITHUB_REF_NAME", "main")
    urls = [f"https://raw.githubusercontent.com/{repo}/{branch}/media/{p.name}" for p in paths]
    for u in urls:
        for _ in range(20):
            if requests.head(u, timeout=20).status_code == 200:
                break
            time.sleep(5)
    return urls
 
 
def ig_post(fmt, url, caption):
    uid, token = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
    params = {"caption": caption, "access_token": token}
    params.update({"image_url": url} if fmt == "image" else
                  {"media_type": "REELS", "video_url": url, "share_to_feed": "true"})
    r = requests.post(f"{GRAPH}/{uid}/media", data=params, timeout=60)
    if r.status_code != 200:
        print("create container failed:", r.status_code, r.text[:600], "| url:", url)
        r.raise_for_status()
    cid = r.json()["id"]
    for _ in range(60):
        s = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code", "access_token": token}, timeout=30).json()
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") == "ERROR":
            raise RuntimeError(f"container error: {s}")
        time.sleep(10)
    for attempt in range(8):
        r = requests.post(f"{GRAPH}/{uid}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=60)
        if r.status_code == 200:
            return r.json()["id"]
        print("publish attempt", attempt, r.status_code, r.text[:400])
        time.sleep(20)
    raise RuntimeError("publish failed")
 
 
def cleanup_queue(item):
    """Gepostetes Bild (und seine .txt) aus dem Vorrat entfernen."""
    for f in (item, item.with_suffix(".txt")):
        if f.exists():
            f.unlink()
    git("add", "-A")
    git("commit", "-m", f"queue: used {item.name}")
    git("push")
 
 
def main():
    today = dt.date.today()
    fmt = PLAN[today.weekday()]
    special = today.weekday() == SPECIAL_DAY
    item, left = next_queue_image()
    print("Bilder im Vorrat:", left)
    if item is None:
        raise SystemExit("FEHLER: Vorrat leer. Bitte neue Bilder in den Ordner queue hochladen.")
    if left <= 5:
        print("WARNUNG: Vorrat fast leer, bitte bald neue Bilder in den Ordner queue hochladen.")
 
    caption = build_caption(item, special, today)
    shutil.rmtree(MEDIA, ignore_errors=True)
    MEDIA.mkdir()
    stamp = today.isoformat()
    still = MEDIA / (f"{stamp}.jpg" if fmt == "image" else f"{stamp}_src.jpg")
    prepare_image(item, fmt, still)
    if fmt == "image":
        out = still
    else:
        out = MEDIA / f"{stamp}.mp4"
        make_reel(still, out)
        still.unlink()
    print("Bild:", item.name, "| Format:", fmt)
    if DRY:
        print("DRY RUN:\n" + caption + "\nfile:", out)
        return
    (url,) = publish_files([out])
    print("Published id:", ig_post(fmt, url, caption))
    cleanup_queue(item)
 
 
if __name__ == "__main__":
    main()
 
