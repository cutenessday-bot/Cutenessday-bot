"""Cutenessday bot: generates one cute post per day and publishes it via the Instagram Graph API."""
import base64, datetime as dt, io, json, os, random, shutil, subprocess, time, urllib.parse
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).parent
MEDIA = ROOT / "media"
HISTORY = ROOT / "history.json"
QUEUE = ROOT / "queue"   # hier liegen die in ChatGPT erstellten Bilder
GRAPH = "https://graph.facebook.com/v21.0"
GEMINI_MODELS = [os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-flash-latest"]
DRY = os.getenv("DRY_RUN") == "1"

# ===================== HIER ANPASSEN =====================
# Visueller Stil: wird an JEDEN Bildprompt angehaengt (damit alle Posts gleich aussehen)
STYLE = ("candid photograph, shot on Canon EOS R5, 85mm lens, f/1.8, warm golden-hour backlight with soft rim light "
         "on the fur, dreamy bokeh background with pink and golden light spots, honey tones with soft pink accents, "
         "cozy chunky pastel pink knit textures, intimate cheek-to-cheek close-up, sharp focus on the eyes, "
         "natural skin with freckles, realistic fur, high detail, vertical composition, no text, "
         "not illustration, not cartoon, not 3D render, not CGI")

# Die Frau darf jedes Mal anders aussehen: eine zufaellige Beschreibung pro Post
WOMEN = ["a woman in her late twenties with messy dark-brown curly hair in an updo and freckles",
         "a woman in her thirties with short dark curly hair, freckles and a big laugh",
         "a young woman with straight black hair and gentle eyes",
         "a woman in her forties with shoulder-length blonde hair and a warm smile",
         "a young woman with red wavy hair and lots of freckles",
         "a woman in her thirties with a dark brown braid and a cheerful smile",
         "an older woman with silver hair in a loose bun and kind eyes",
         "a young woman with an afro hairstyle and a bright smile",
         "a woman in her twenties with a blonde bob haircut and rosy cheeks"]
OUTFITS = ["a chunky pastel pink knit sweater", "an oversized rose-pink knit cardigan",
           "a soft blush-pink hoodie", "a cream knit sweater with a pink scarf",
           "a light pink wool jumper", "a dusty-rose chunky knit blanket wrapped around her shoulders"]

# Tonalitaet der Captions
VOICE = ("warm, playful, wholesome best-friend tone; short sentences; 2-3 emojis max; "
         "never salesy; never negative; simple English")

# Wochenplan: weekday (0=Mon) -> (format, category)  category: cat | dog | woman | duo
PLAN = {0: ("image", "cat"), 1: ("image", "duo"), 2: ("reel", "baby"), 3: ("image", "woman"),
        4: ("image", "nature"), 5: ("reel", "dog"), 6: ("image", "kid")}
SPECIAL_DAY = 1  # Dienstag = "Happy Cutenessday"-Post mit Text im Bild
# =========================================================

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
BASE_TAGS = ["#cutenessday", "#cute", "#adorable"]
CATS = ["orange tabby kitten", "fluffy white Ragdoll kitten", "grey British Shorthair kitten",
        "black kitten with green eyes", "calico kitten", "tuxedo kitten", "Maine Coon kitten",
        "Siamese kitten", "Scottish Fold kitten", "ginger tabby kitten", "fluffy Persian kitten",
        "Bengal kitten", "two kittens cuddling", "cream Norwegian Forest kitten"]
DOGS = ["golden retriever puppy", "corgi puppy", "pug puppy", "beagle puppy",
        "husky puppy with blue eyes", "French bulldog puppy", "labrador puppy", "dachshund puppy",
        "pomeranian puppy", "cavapoo puppy", "samoyed puppy", "border collie puppy",
        "shiba inu puppy", "poodle puppy", "bernese mountain dog puppy", "tiny Yorkshire terrier puppy"]
SETTINGS = ["cozy living room with window light", "soft blanket on a bed", "wicker basket with a knit blanket",
            "kitchen floor in morning light", "reading nook next to a bookshelf", "sunny garden with flowers",
            "park with autumn leaves", "meadow with wildflowers", "cafe terrace", "blooming meadow at golden hour", "snowy garden",
            "rainy window sill", "wooden porch"]
ACTIVITIES = ["sleeping peacefully", "yawning", "tilting its head curiously", "playing with a toy",
              "peeking out from under a blanket", "looking straight into the camera with big eyes",
              "stretching", "wearing a tiny knit scarf", "sniffing a flower", "cuddling a plush toy",
              "licking its nose", "sitting in a cardboard box"]


BABY_ANIMALS = ["fluffy baby bunny with soft ears", "yellow duckling", "baby fawn lying in a flower meadow",
                "tiny robin chick in a nest", "baby lamb with a wool curl", "baby hedgehog in autumn leaves",
                "fluffy chick in a pastel flower basket", "baby fox kit in tall grass", "baby goat in a meadow"]
NATURE_SCENES = ["sunrise over misty mountains above a blooming pink wildflower meadow",
                 "pink cherry blossom branch in soft morning light",
                 "a steaming mug of hot cocoa on a wooden table by a window, golden sunrise over mountains behind",
                 "field of daisies and tulips at golden hour", "lavender field at sunset with pink clouds",
                 "calm lake at dawn with pink and golden sky", "cozy forest path with warm sunbeams",
                 "garden with blooming roses and morning dew", "snow-dusted meadow at sunrise with warm light"]
KID_SCENES = ["a toddler girl in a pastel knit sweater hugging a golden retriever puppy",
              "a toddler hugging a big teddy bear in a flower meadow, seen from the side",
              "a little child laughing while a kitten sits on the lap, wearing a cozy hat",
              "a toddler in a pink cardigan giving a sleepy puppy a gentle kiss on the head"]
QUOTE_RATE = {"nature": 1.0, "baby": 0.6, "cat": 0.5, "dog": 0.5, "duo": 0.5, "woman": 0.3, "kid": 0.7}
NATURE_STYLE = ("breathtaking landscape photograph, golden-hour light, warm pink and golden sky, soft morning haze, "
                "pastel color grading, high detail, no people, no text, not illustration, not painting, not CGI")


def season(today):
    m = today.month
    return ("winter" if m in (12, 1, 2) else "spring" if m in (3, 4, 5)
            else "summer" if m in (6, 7, 8) else "autumn")


def load_history():
    return json.loads(HISTORY.read_text()) if HISTORY.exists() else []


def pick_brief(category):
    """Zufaellige, aber kontrollierte Vorgaben -> jeder Post sieht anders aus."""
    setting, act = random.choice(SETTINGS), random.choice(ACTIVITIES)
    if category == "baby":
        return f"Subject: {random.choice(BABY_ANIMALS)}. Setting: a flower meadow or soft natural place. Action: {act}."
    if category == "nature":
        return f"Subject: {random.choice(NATURE_SCENES)}. No people, no animals."
    if category == "kid":
        return (f"Subject: {random.choice(KID_SCENES)}. Wholesome, innocent, fully clothed, "
                f"soft golden light. Setting: {setting}.")
    if category == "cat":
        return f"Subject: {random.choice(CATS)}. Setting: {setting}. Action: {act}."
    if category == "dog":
        return f"Subject: {random.choice(DOGS)}. Setting: {setting}. Action: {act}."
    if category == "duo":
        return (f"Subject: {random.choice(CATS)} and {random.choice(DOGS)} together, best friends. "
                f"Setting: {setting}. Action: {act}.")
    animal = random.choice(["a golden retriever puppy and a sleepy silver tabby kitten"] * 3 + CATS + DOGS)
    return (f"Subject: [WOMAN] with {animal}. Setting: {setting}. Action: cheek gently pressed against the "
            f"animal(s), hugging them close (her hands hidden behind the animals), warm smile or looking at them lovingly.")


def build_system_prompt():
    return f"""You are the social media editor of the Instagram account @cutenessday, a feel-good account with
adorable baby animals (kittens, puppies, bunnies, ducklings), peaceful nature scenes, short positive quotes,
and (sometimes) a woman or a child cuddling a baby animal.
Every post should radiate a happy, cozy, feel-good day. Visual brand: golden-hour light, honey and soft pink tones,
dreamy bokeh, chunky pink knits, intimate close-ups; the brand colour is pink.
Brand voice: {VOICE}.
Goal: save-worthy, shareable, comment-worthy posts. Quality over quantity.

IMAGE PROMPT RULES (field image_prompt):
- English, 40-70 words, describes ONE clear scene: subject (with breed, fur colour and pattern, eye colour),
  expression, pose, setting, light, colours, camera angle.
- Describe it as a real PHOTOGRAPH. Do NOT write style words like 'illustration', 'painting', 'cartoon',
  'anime' or 'digital art'. Do NOT mention camera model or style; the pipeline adds the visual style itself.
- Colour mood: soft pink, peach, cream and golden light; blurry warm bokeh background; faces close together.
- Follow the brief exactly (subject, setting, action). If the brief contains [WOMAN], keep the token [WOMAN]
  exactly as written; never describe her face or hair yourself. Never show hands holding things, keep hands hidden.
- No text, logos, brands or famous people in the image. A child appears only if the brief says so: wholesome,
  fully clothed, gentle and innocent, hugging a pet or teddy bear.

CAPTION RULES (field caption):
- Line 1: a short scroll-stopping hook (max 10 words). Then 1-2 warm, funny or sweet sentences about this
  exact scene. Last line: a simple question that invites a comment (e.g. 'Who is your day-one cuddle buddy?').
- If the post is a weekday special, weave the weekday in naturally. Max 280 characters, no hashtags in caption.

HASHTAG RULES (field hashtags): exactly 10 hashtags, lowercase, no spaces: 3 broad (e.g. #cutepets), 4 niche
matching the subject (breed or animal, e.g. #corgipuppy), 3 mood tags (e.g. #wholesomecontent, #dailyinspiration).

QUOTE RULES (field quote): only if the user message asks for a quote, otherwise an empty string. An ORIGINAL, uplifting
sentence of max 12 words that fits the scene (e.g. about small moments, kindness, rest, happiness). Never a famous quote.

Return ONLY valid JSON with keys: subject (3-6 words), image_prompt, caption, hashtags (list), quote, alt_text (one sentence).

Example caption: "Someone is NOT getting out of this blanket today 🧸\nThis tiny tabby has decided that Monday is cancelled.\nWhat would you cancel this week? 🐱"
"""


def generate_content(today, fmt, category, special, history):
    day = DAYS[today.weekday()]
    weekday_note = (f"This is the weekly special 'Happy Cutenessday' post (it is {day}); mention Cutenessday playfully."
                    if special else f"Today is {day}; the weekday nod is optional.")
    brief = pick_brief(category)
    want_quote = (not special) and random.random() < QUOTE_RATE.get(category, 0.5)
    quote_note = ("Write a quote (field quote). Composition: keep the main subject in the upper two thirds and leave "
                  "the lower third calm and softly blurred, because the quote is placed there." if want_quote
                  else "No quote: set quote to an empty string.")
    user = f"""Create one new Instagram {fmt} post.
{quote_note}
Season: {season(today)} (only use outdoor settings that fit the season).
{weekday_note}
BRIEF: {brief}
Do NOT repeat these recent subjects: {history[-30:]}"""
    body = {"systemInstruction": {"parts": [{"text": build_system_prompt()}]},
            "contents": [{"parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}}
    r = None
    for attempt in range(4):
        for model in GEMINI_MODELS:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=120)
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
        time.sleep(30)
    else:
        raise RuntimeError("no Gemini model worked")
    data = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])

    prompt = data["image_prompt"].strip()
    if category == "woman":
        who = f"{random.choice(WOMEN)}, wearing {random.choice(OUTFITS)}"
        prompt = prompt.replace("[WOMAN]", who) if "[WOMAN]" in prompt else f"{who}, {prompt}"
    data["final_prompt"] = f"{prompt}. {NATURE_STYLE if category == 'nature' else STYLE}"
    data["quote"] = (data.get("quote") or "").strip() if want_quote else ""
    data["overlay"] = "Happy Cutenessday!" if special else ""
    tags = [t if t.startswith("#") else "#" + t for t in data["hashtags"]]
    tags = list(dict.fromkeys(BASE_TAGS + tags))[:15]
    data["caption_full"] = data["caption"].strip() + "\n.\n.\n" + " ".join(tags) + "\n\n(AI-generated image)"
    return data


def script_font(size):
    """Schreibschrift (Pacifico) laden, sonst Fallback auf DejaVu Bold."""
    p = ROOT / "Pacifico-Regular.ttf"
    if not p.exists() and not getattr(script_font, "tried", False):
        script_font.tried = True
        try:
            r = requests.get("https://raw.githubusercontent.com/google/fonts/main/ofl/pacifico/Pacifico-Regular.ttf", timeout=30)
            r.raise_for_status()
            p.write_bytes(r.content)
        except Exception as e:
            print("font download failed:", e)
    for path in (p, Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")):
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def heart(d, cx, cy, r, fill):
    d.ellipse((cx - r, cy - r, cx, cy), fill=fill)
    d.ellipse((cx, cy - r, cx + r, cy), fill=fill)
    d.polygon([(cx - r, cy - r * 0.3), (cx + r, cy - r * 0.3), (cx, cy + r * 1.1)], fill=fill)


def brand_banner(img, text):
    """Rosa Banderole mit Schreibschrift wie im Profilbild."""
    w, h = img.size
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    top, bottom = int(h * 0.80), int(h * 0.93)
    d.rounded_rectangle((int(w * 0.07), top, int(w * 0.93), bottom), radius=int(h * 0.03), fill=(255, 228, 233, 238))
    size = int(w * 0.095)
    while True:
        font = script_font(size)
        box = d.textbbox((0, 0), text, font=font)
        if box[2] - box[0] <= w * 0.78 or size < 20:
            break
        size -= 4
    tw, th = box[2] - box[0], box[3] - box[1]
    x, y = (w - tw) // 2 - box[0], top + ((bottom - top) - th) // 2 - box[1] - int(h * 0.008)
    d.text((x, y), text, font=font, fill=(150, 20, 55, 255))
    heart(d, w // 2, bottom - int(h * 0.018), int(w * 0.018), (214, 40, 90, 255))
    return Image.alpha_composite(base, layer).convert("RGB")


def quote_banner(img, text):
    """Zitat in Schreibschrift auf rosa Banderole im unteren Bildbereich."""
    w, h = img.size
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    max_w = w * 0.78

    def wrap(font):
        lines, cur = [], ""
        for word in text.split():
            test = (cur + " " + word).strip()
            if d.textlength(test, font=font) <= max_w or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
        return lines

    size = int(w * 0.066)
    while True:
        font = script_font(size)
        lines = wrap(font)
        widest = max(d.textlength(ln, font=font) for ln in lines)
        if (len(lines) <= 3 and widest <= max_w * 1.02) or size < 24:
            break
        size -= 3
    line_h = int(size * 1.4)
    pad = int(h * 0.025)
    box_h = line_h * len(lines) + 2 * pad
    bottom = int(h * 0.955)
    top = bottom - box_h
    d.rounded_rectangle((int(w * 0.06), top, int(w * 0.94), bottom), radius=int(h * 0.03), fill=(255, 228, 233, 228))
    y = top + pad
    for ln in lines:
        tw = d.textlength(ln, font=font)
        d.text(((w - tw) / 2, y), ln, font=font, fill=(150, 20, 55, 255))
        y += line_h
    heart(d, int(w * 0.89), bottom - int(h * 0.02), int(w * 0.014), (214, 40, 90, 255))
    return Image.alpha_composite(base, layer).convert("RGB")


def make_image(prompt, w, h, path, overlay="", quote=""):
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
        img = brand_banner(img, overlay)
    elif quote:
        img = quote_banner(img, quote)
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
    if r.status_code != 200:
        print("create container failed:", r.status_code, r.text[:600], "| url:", url)
        r.raise_for_status()
    cid = r.json()["id"]
    for _ in range(60):  # wait for processing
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


def next_queue_image():
    if not QUEUE.exists():
        return None, 0
    files = sorted(p for p in QUEUE.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
    return (files[0] if files else None), len(files)


def prepare_queue_image(src, fmt, out):
    """Bild aus dem Vorrat auf Instagram-Format bringen (Feed 4:5 bzw. Reel 9:16)."""
    img = Image.open(src).convert("RGB")
    w, h = img.size
    if fmt == "image":
        ratio = w / h
        if ratio < 0.8:       # zu hoch -> auf 4:5 zuschneiden
            new_h = int(w / 0.8)
            top = int((h - new_h) * 0.4)
            img = img.crop((0, top, w, top + new_h))
        elif ratio > 1.91:    # zu breit
            new_w = int(h * 1.91)
            left = (w - new_w) // 2
            img = img.crop((left, 0, left + new_w, h))
        scale = 1080 / img.width
        img = img.resize((1080, int(img.height * scale)), Image.LANCZOS)
    else:                      # Reel: unscharfer Hintergrund + Bild mittig
        bg = img.copy()
        bg_scale = max(1080 / bg.width, 1920 / bg.height)
        bg = bg.resize((int(bg.width * bg_scale), int(bg.height * bg_scale)), Image.LANCZOS)
        left, top = (bg.width - 1080) // 2, (bg.height - 1920) // 2
        bg = bg.crop((left, top, left + 1080, top + 1920)).filter(ImageFilter.GaussianBlur(40))
        fg_scale = 1080 / img.width
        fg = img.resize((1080, int(img.height * fg_scale)), Image.LANCZOS)
        if fg.height > 1920:
            fg = fg.crop((0, (fg.height - 1920) // 2, 1080, (fg.height - 1920) // 2 + 1920))
        bg.paste(fg, (0, (1920 - fg.height) // 2))
        img = bg
    img.save(out, "JPEG", quality=92)


def describe_image(path, special, today):
    """Gemini sieht das Bild an und schreibt Caption + Hashtags passend dazu."""
    im = Image.open(path).convert("RGB")
    im.thumbnail((896, 896))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode()
    day = DAYS[today.weekday()]
    system = f"""You are the social media editor of the Instagram account @cutenessday (cute baby animals, nature,
positive quotes, feel-good moments). Brand voice: {VOICE}.
You get ONE image. Write the post text for exactly what is visible.
Caption: line 1 a short scroll-stopping hook (max 10 words; if the image contains a quote you may use its message),
then 1-2 warm sentences about the scene, last line a simple question inviting comments. Max 280 characters, no hashtags.
{'This is the weekly special: weave in a playful Happy Cutenessday.' if special else f'Today is {day}; a weekday nod is optional.'}
Hashtags: exactly 10, lowercase: 3 broad, 4 niche matching animal or scene, 3 mood tags.
Return ONLY valid JSON with keys: subject (3-6 words), caption, hashtags (list), alt_text (one sentence)."""
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"parts": [{"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                                    {"text": "Write the post for this image."}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9}}
    r = None
    for attempt in range(4):
        for model in GEMINI_MODELS:
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=120)
            except requests.exceptions.RequestException as e:
                print("model", model, "error:", type(e).__name__)
                r = None
                continue
            if r.status_code in (400, 403, 404, 429, 500, 503):
                print("model", model, "failed:", r.status_code, r.text[:200])
                r = None
                continue
            r.raise_for_status()
            break
        if r is not None:
            break
        time.sleep(30)
    else:
        raise RuntimeError("no Gemini model worked")
    data = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
    tags = [t if t.startswith("#") else "#" + t for t in data["hashtags"]]
    tags = list(dict.fromkeys(BASE_TAGS + tags))[:15]
    data["caption_full"] = data["caption"].strip() + "\n.\n.\n" + " ".join(tags) + "\n\n(AI-generated image)"
    return data


def cleanup_queue(item):
    """Gepostetes Bild aus dem Vorrat entfernen und committen."""
    item.unlink()
    git("add", "-A")
    git("commit", "-m", f"queue: used {item.name}")
    git("push")


def main():
    today = dt.date.today()
    fmt, category = PLAN[today.weekday()]
    special = today.weekday() == SPECIAL_DAY
    history = load_history()
    item, left = next_queue_image()
    print("Bilder im Vorrat:", left)
    if 0 < left <= 3:
        print("WARNUNG: Vorrat fast leer, bitte neue Bilder in den Ordner queue hochladen")

    shutil.rmtree(MEDIA, ignore_errors=True)
    MEDIA.mkdir()
    stamp = today.isoformat()
    if item is not None:
        data = describe_image(item, special, today)
        print("Subject:", data["subject"], "| Bild:", item.name)
        out_img = MEDIA / (f"{stamp}.jpg" if fmt == "image" else f"{stamp}_src.jpg")
        prepare_queue_image(item, fmt, out_img)
    else:
        print("Vorrat leer: Bild wird automatisch erzeugt")
        data = generate_content(today, fmt, category, special, history)
        print("Subject:", data["subject"], "| Quote:", data["quote"])
        print("Image prompt:", data["final_prompt"])
        out_img = MEDIA / (f"{stamp}.jpg" if fmt == "image" else f"{stamp}_src.jpg")
        make_image(data["final_prompt"], 1080, 1350 if fmt == "image" else 1920, out_img,
                   data["overlay"], data["quote"])
    if fmt == "image":
        out = out_img
    else:
        out = MEDIA / f"{stamp}.mp4"
        make_reel(out_img, out)
        out_img.unlink()

    history.append(data["subject"])
    if data.get("quote"):
        history.append("quote: " + data["quote"])
    HISTORY.write_text(json.dumps(history[-200:], indent=1))
    if DRY:
        print("DRY RUN:\n", data["caption_full"], "\nfile:", out)
        return
    (url,) = publish_files([out])
    print("Published id:", ig_post(fmt, url, data["caption_full"]))
    if item is not None:
        cleanup_queue(item)


if __name__ == "__main__":
    main()
