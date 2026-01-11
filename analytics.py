import json, datetime

class Analytics:
    def log_video(self, topic, cat):
        log = {
            "date": str(datetime.datetime.now()),
            "topic": topic,
            "category": cat,
            "status": "Generated"
        }
        try:
            with open("analytics.json", "r+") as f:
                data = json.load(f)
                data.append(log)
                f.seek(0); json.dump(data, f)
        except:
            with open("analytics.json", "w") as f: json.dump([log], f)
