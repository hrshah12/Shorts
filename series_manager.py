import json

class SeriesManager:
    def is_used(self, topic):
        with open("used_topics.json", "r") as f:
            return topic in json.load(f)
    def mark_used(self, topic):
        with open("used_topics.json", "r") as f:
            data = json.load(f)
        data.append(topic)
        with open("used_topics.json", "w") as f:
            json.dump(data, f)
