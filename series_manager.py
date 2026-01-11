import json, os

class SeriesManager:
    def __init__(self):
        self.used_file = "used_topics.json"
        self.series_file = "series_manager.json"
        
        for f in [self.used_file, self.series_file]:
            if not os.path.exists(f):
                with open(f, 'w') as file: json.dump([] if "used" in f else {"episode": 1}, file)

    def is_used(self, topic):
        with open(self.used_file, 'r') as f:
            return topic in json.load(f)

    def mark_used(self, topic):
        with open(self.used_file, 'r') as f:
            data = json.load(f)
        data.append(topic)
        with open(self.used_file, 'w') as f:
            json.dump(data, f)
        
        # Increment Episode
        with open(self.series_file, 'r') as f:
            s_data = json.load(f)
        s_data["episode"] = s_data.get("episode", 0) + 1
        with open(self.series_file, 'w') as f:
            json.dump(s_data, f)
