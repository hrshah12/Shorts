import os, json, datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ANALYTICS_FILE = os.path.join(BASE_DIR, "analytics_log.json")

def log_upload(title, category, duration):
    data = []
    if os.path.exists(ANALYTICS_FILE):
        with open(ANALYTICS_FILE, "r") as f:
            data = json.load(f)

    data.append({
        "title": title,
        "category": category,
        "duration": round(duration, 2),
        "timestamp": datetime.datetime.utcnow().isoformat()
    })

    with open(ANALYTICS_FILE, "w") as f:
        json.dump(data[-500:], f, indent=2)
