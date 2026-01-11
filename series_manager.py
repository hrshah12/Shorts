import json, os

class SeriesManager:
    def __init__(self, file="used_topics.json"):
        self.file = file
        if not os.path.exists(file):
            with open(file, 'w') as f: json.dump([], f)
            
    def is_used(self, topic):
        with open(self.file, 'r') as f:
            return topic in json.load(f)

    def mark_used(self, topic):
        with open(self.file, 'r') as f:
            data = json.load(f)
        data.append(topic)
        with open(self.file, 'w') as f:
            json.dump(data, f)
