from locust import LoadTestShape

class StepShape(LoadTestShape):
    """ไล่จำนวนผู้ใช้ 10 → 20 → 40 → 80 ขั้นละ 3 นาที แล้วหยุดเอง"""
    steps = [(10, 180), (20, 180), (40, 180), (80, 180)]  # (users, วินาที)

    def tick(self):
        t, end = self.get_run_time(), 0
        for users, dur in self.steps:
            end += dur
            if t < end:
                return users, 10   # (จำนวนผู้ใช้, เพิ่มทีละกี่คนต่อวินาที)
        return None
