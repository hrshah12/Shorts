import json, datetime

class Analytics:
    def log_video(self, topic, cat):
        log = {"date": str(datetime.date.today()), "topic": topic, "cat": cat}
        with open("analytics.json", "r") as f:
            data = json.load(f)
        data.append(log)
        with open("analytics.json", "w") as f:
            json.dump(data, f)
