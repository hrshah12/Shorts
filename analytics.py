import json, os

class Analytics:
    def __init__(self, file="analytics.json"):
        self.file = file
        self.data = self._load()

    def _load(self):
        if os.path.exists(self.file):
            with open(self.file, 'r') as f: return json.load(f)
        return {"history": []}

    def log(self, title, topic):
        self.data["history"].append({"title": title, "topic": topic})
        with open(self.file, "w") as f: json.dump(self.data, f, indent=2)
