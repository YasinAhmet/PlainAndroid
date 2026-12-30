"""How busy the computer is: graphics card, processor, memory. No GTK in here."""
import ctypes as C
import glob


class Nvidia:
    def __init__(self):
        self.lib, self.dev = C.CDLL("libnvidia-ml.so.1"), C.c_void_p()
        if self.lib.nvmlInit_v2() or self.lib.nvmlDeviceGetHandleByIndex_v2(0, C.byref(self.dev)):
            raise OSError("no NVIDIA card")

    def read(self):
        use, temp, mem = (C.c_uint * 2)(), C.c_uint(), (C.c_ulonglong * 3)()
        out = {}
        if not self.lib.nvmlDeviceGetUtilizationRates(self.dev, use):
            out["gpu"] = use[0]
        if not self.lib.nvmlDeviceGetTemperature(self.dev, 0, C.byref(temp)):
            out["temp"] = temp.value
        if not self.lib.nvmlDeviceGetMemoryInfo(self.dev, mem):
            out["vram"] = mem[2], mem[0]
        return out


class Amd:
    def __init__(self):
        found = glob.glob("/sys/class/drm/card*/device/gpu_busy_percent")
        if not found:
            raise OSError("no AMD card")
        self.dir = max((f.rpartition("/")[0] for f in found), key=lambda d: number(d + "/mem_info_vram_total") or 0)

    def read(self):
        out = {"gpu": number(self.dir + "/gpu_busy_percent")}
        temp = [number(f) for f in glob.glob(self.dir + "/hwmon/hwmon*/temp1_input")]
        used, total = (number(f"{self.dir}/mem_info_vram_{k}") for k in ("used", "total"))
        if temp and temp[0]:
            out["temp"] = temp[0] // 1000
        if used and total:
            out["vram"] = used, total
        return {k: v for k, v in out.items() if v is not None}


def number(path):
    try:
        with open(path) as f:
            return int(f.read())
    except (OSError, ValueError):
        return None


class System:
    def __init__(self):
        self.card, self.before = None, {}
        for kind in (Nvidia, Amd):
            try:
                self.card = kind()
                break
            except (OSError, AttributeError):
                pass

    def read(self):
        """gpu, cpu, core (the busiest one): percent; temp: °C; vram, ram: (used, total) bytes. What can't be read is left out."""
        out = self.card.read() if self.card else {}
        now = {}
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu"):
                    name, *v = line.split()
                    v = [int(x) for x in v[:8]]
                    now[name] = sum(v), v[3] + v[4]  # all, idle
        busy = {k: 100 * (1 - (i - self.before[k][1]) / (a - self.before[k][0]))
                for k, (a, i) in now.items() if k in self.before and a > self.before[k][0]}
        self.before = now
        if "cpu" in busy:
            out["cpu"] = busy.pop("cpu")
            out["core"] = max(busy.values(), default=out["cpu"])
        with open("/proc/meminfo") as f:
            m = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":") for line in f)}
        out["ram"] = m["MemTotal"] - m["MemAvailable"], m["MemTotal"]
        return out
