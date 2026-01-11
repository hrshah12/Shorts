import json, datetime, os

class Analytics:
    def __init__(self, file="analytics.json"):
        self.file = file
        if not os.path.exists(self.file):
            with open(self.file, 'w') as f: json.dump([], f)

    def log_video(self, topic, cat):
        log = {
            "date": str(datetime.datetime.now()),
            "topic": topic,
            "category": cat,
            "status": "Success"
        }
        with open(self.file, "r") as f:
            data = json.load(f)
        data.append(log)
        with open(self.file, "w") as f:
            json.dump(data, f, indent=4)
