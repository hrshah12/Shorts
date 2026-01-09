import json, os

class SeriesManager:
    def __init__(self, file="series_manager.json"):
        self.file = file
        self.data = self._load()

    def _load(self):
        if os.path.exists(self.file):
            with open(self.file, 'r') as f: return json.load(f)
        return {"active_series": None, "series_log": {}}

    def get_current_part(self, series_name):
        return self.data["series_log"].get(series_name, 0) + 1

    def increment(self, series_name):
        self.data["series_log"][series_name] = self.get_current_part(series_name)
        with open(self.file, 'w') as f: json.dump(self.data, f, indent=2)

    def get_active_info(self):
        name = self.data.get("active_series")
        if not name: return None, 1
        return name, self.get_current_part(name)
