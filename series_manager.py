import json, os

class SeriesManager:
    def __init__(self):
        self.used_file = "used_topics.json"
        self.series_file = "series_manager.json"
        
        if not os.path.exists(self.used_file):
            with open(self.used_file, 'w') as file: json.dump([], file)
        if not os.path.exists(self.series_file):
            with open(self.series_file, 'w') as file: json.dump({"episode": 1}, file)

    def is_used(self, topic):
        try:
            with open(self.used_file, 'r') as f:
                data = json.load(f)
                return topic.lower() in [t.lower() for t in data]
        except:
            return False

    def mark_used(self, topic):
        try:
            with open(self.used_file, 'r') as f:
                data = json.load(f)
        except:
            data = []
        data.append(topic)
        with open(self.used_file, 'w') as f:
            json.dump(data, f)
        
        # Increment Episode
        try:
            with open(self.series_file, 'r') as f:
                s_data = json.load(f)
        except:
            s_data = {"episode": 0}

        s_data["episode"] = s_data.get("episode", 0) + 1
        with open(self.series_file, 'w') as f:
            json.dump(s_data, f)

    def get_episode(self):
        try:
            with open(self.series_file, 'r') as f:
                return json.load(f).get("episode", 1)
        except:
            return 1
