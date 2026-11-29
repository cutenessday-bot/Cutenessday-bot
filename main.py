"""Cutenessday bot: generates one cute post per day and publishes it via the Instagram Graph API."""
import datetime as dt, json, os, random, shutil, subprocess, time, urllib.parse
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
MEDIA = ROOT / "media"
HISTORY = ROOT / "history.json"
GRAPH = "https://graph.facebook.com/v21.0"
GEMINI_MODELS = [os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-flash-latest"]
DRY = os.getenv("DRY_RUN") == "1"

# weekday (0=Mon) -> (format, special)
PLAN = {0: ("image", False), 1: ("image", True), 2: ("reel", False), 3: ("image", False),
        4: ("image", False), 5: ("reel", False), 6: ("image", False)}
SPECIAL_DAY = 1  # Tuesday = "Cutenessday"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
BASE_TAGS = ["#cutenessday", "#cute", "#adorable", "#wholesome"]


def load_history():
    return json.loads(HISTORY.read_text()) if HISTORY.exists() else []


def generate_content(weekday, special, fmt, history):
    day = DAYS[weekday]
    mood = (f"It's {day}. Make it a 'Happy Cutenessday' special post (a playful twist on Tuesday)."
            if special else f"It's {day}; optionally add a light, cute nod to the weekday.")
    prompt = f"""You run an Instagram account called Cutenessday: wholesome, cute pictures of animals
and people (adorable babies as illustrations are fine, no real or famous persons, no brands).
{mood}
Create a new {fmt} post. Avoid these recent subjects: {history[-30:]}.
Return ONLY JSON with keys:
subject (3-6 words), image_prompt (English, a realistic PHOTO description: one clear subject, simple natural setting,
soft natural light, vertical composition, no text in image; mostly realistic animals - almost puppies and kittens and other cute litte animals, cute poses, cute friendly realistic girl with cute kittens or puppies, pics people will love and get happy, for people only simple wholesome scenes with no visible hands),
caption (English, 1-3 cute sentences with 2-3 emojis, end with a short question to boost comments),
hashtags (list of 12 relevant hashtags with #), overlay (max 4 word cute text for the image, empty if not special)."""
    r = None
    for attempt in range(2):
        for model in GEMINI_MODELS:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": os.environ["GEMINI_API_KEY"]},
                    json={"contents": [{"parts": [{"text": prompt}]}],
                          "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0}},
                    timeout=60)
            except requests.exceptions.RequestException as e:
                print("model", model, "error:", type(e).__name__)
                r = None
                continue
            if r.status_code in (403, 404, 429, 500, 503):
                print("model", model, "failed:", r.status_code, r.text[:200])
                r = None
                continue
            r.raise_for_status()
            break
        if r is not None:
            break
        time.sleep(15)
    else:
        raise RuntimeError("no Gemini model worked")
    data = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    if special:
        data["overlay"] = "Happy Cutenessday!"
    tags = list(dict.fromkeys(BASE_TAGS + data["hashtags"]))[:20]
    data["caption_full"] = data["caption"].strip() + "\n.\n.\n" + " ".join(tags) + "\n\n(AI-generated image)"
    return data


def make_image(prompt, w, h, path, overlay=""):
    prompt += ", candid photograph, shot on Canon EOS R5, 85mm lens, f/1.8, soft natural light, sharp focus, realistic fur and skin texture, high detail, not illustration, not cartoon, not 3D render, not CGI"
    url = ("https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
           + f"?width={w}&height={h}&model=flux&nologo=true&seed={random.randint(1, 10**6)}")
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=180)
            r.raise_for_status()
            path.write_bytes(r.content)
            break
        except Exception as e:
            print("image retry", attempt, e)
            time.sleep(10 * (attempt + 1))
    else:
        raise RuntimeError("image generation failed")
    img = Image.open(path).convert("RGB").resize((w, h))
    if overlay:
        d = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", w // 11)
        except OSError:
            font = ImageFont.load_default(size=w // 11)
        box = d.textbbox((0, 0), overlay, font=font)
        x, y = (w - (box[2] - box[0])) // 2, int(h * 0.08)
        d.text((x, y), overlay, font=font, fill="white", stroke_width=6, stroke_fill="#ff6fa5")
    img.save(path, "JPEG", quality=92)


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
    """Commit media to the (public) repo so Instagram can fetch it via raw.githubusercontent.com."""
    git("config", "user.name", "cuteness-bot")
    git("config", "user.email", "bot@users.noreply.github.com")
    git("add", "-A")
    git("commit", "-m", f"post {dt.date.today()}")
    git("push")
    repo = os.environ["GITHUB_REPOSITORY"]
    branch = os.getenv("GITHUB_REF_NAME", "main")
    urls = [f"https://raw.githubusercontent.com/{repo}/{branch}/media/{p.name}" for p in paths]
    for u in urls:  # wait until the file is reachable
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
    r.raise_for_status()
    cid = r.json()["id"]
    for _ in range(60):  # wait for processing
        s = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code", "access_token": token}, timeout=30).json()
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") == "ERROR":
            raise RuntimeError(f"container error: {s}")
        time.sleep(10)
    r = requests.post(f"{GRAPH}/{uid}/media_publish", data={"creation_id": cid, "access_token": token}, timeout=60)
    r.raise_for_status()
    return r.json()["id"]


def main():
    today = dt.date.today()
    fmt, special = PLAN[today.weekday()]
    history = load_history()
    data = generate_content(today.weekday(), special, fmt, history)
    print("Subject:", data["subject"])

    shutil.rmtree(MEDIA, ignore_errors=True)
    MEDIA.mkdir()
    stamp = today.isoformat()
    if fmt == "image":
        out = MEDIA / f"{stamp}.jpg"
        make_image(data["image_prompt"], 1080, 1350, out, data.get("overlay", ""))
    else:
        still = MEDIA / f"{stamp}_src.jpg"
        out = MEDIA / f"{stamp}.mp4"
        make_image(data["image_prompt"], 1080, 1920, still, data.get("overlay", ""))
        make_reel(still, out)
        still.unlink()

    history.append(data["subject"])
    HISTORY.write_text(json.dumps(history[-200:], indent=1))
    if DRY:
        print("DRY RUN:\n", data["caption_full"], "\nfile:", out)
        return
    (url,) = publish_files([out])
    print("Published id:", ig_post(fmt, url, data["caption_full"]))


if __name__ == "__main__":
    main()
