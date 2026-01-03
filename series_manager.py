import os, json, re, random

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

USED_TOPICS_FILE = os.path.join(BASE_DIR, "used_topics.json")
COOLDOWN_FILE = os.path.join(BASE_DIR, "category_cooldowns.json")

BANNED_TOPICS = {
    "antikythera",
    "antikythera mechanism"
}

CATEGORY_COOLDOWNS = {
    "history": 3,
    "engineering": 2,
    "human_body": 2,
    "deep_ocean": 2,
    "wars": 3
}

def _load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r") as f:
        return json.load(f)

def _save(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)

def normalize_topic(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", "", text)
    text = re.sub(r"\b(the|what|why|how|does|did|is|are)\b", "", text)
    return re.sub(r"\s+", " ", text).strip()

def is_banned(topic: str) -> bool:
    t = normalize_topic(topic)
    return any(b in t for b in BANNED_TOPICS)

def register_topic(topic: str):
    used = _load(USED_TOPICS_FILE, [])
    used.append(normalize_topic(topic))
    _save(USED_TOPICS_FILE, used[-200:])

def is_repeated(topic: str) -> bool:
    used = _load(USED_TOPICS_FILE, [])
    return normalize_topic(topic) in used

def pick_category():
    cooldowns = _load(COOLDOWN_FILE, {k: 0 for k in CATEGORY_COOLDOWNS})
    available = [k for k, v in cooldowns.items() if v == 0]
    if not available:
        available = list(cooldowns.keys())

    chosen = random.choice(available)

    for k in cooldowns:
        cooldowns[k] = max(0, cooldowns[k] - 1)
    cooldowns[chosen] = CATEGORY_COOLDOWNS[chosen]

    _save(COOLDOWN_FILE, cooldowns)
    return chosen
