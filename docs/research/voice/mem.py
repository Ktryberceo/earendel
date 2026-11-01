import re, subprocess, threading, time
def footprint_mb(pid):
    out = subprocess.run(["/usr/bin/footprint", "-p", str(pid)], capture_output=True, text=True).stdout
    m = re.search(r"Footprint:\s*([\d.]+)\s*(KB|MB|GB)", out)
    if not m: return None
    v = float(m.group(1)); return v / 1024 if m.group(2) == "KB" else v * 1024 if m.group(2) == "GB" else v
class Peak:
    def __init__(self, pid, every=0.5):
        self.pid, self.peak, self.last, self.stop = pid, 0.0, 0.0, False
        self.t = threading.Thread(target=self.run, daemon=True); self.every = every
    def run(self):
        while not self.stop:
            v = footprint_mb(self.pid)
            if v: self.peak = max(self.peak, v); self.last = v
            time.sleep(self.every)
    def __enter__(self): self.t.start(); return self
    def __exit__(self, *a): self.stop = True; self.t.join(5)
