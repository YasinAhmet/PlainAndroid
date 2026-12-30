"""All network access: downloads that continue where they stopped, forms, and small kept-alive requests for map tiles."""
import http.client
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "PlainMaps/1.0 (personal offline map; Linux)"
_local = threading.local()


class HttpError(OSError):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


def request(url, data=None, headers=None, timeout=60):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, {"User-Agent": UA, **(headers or {})}), timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise HttpError(e.code) from None
    except urllib.error.URLError as e:
        raise OSError(str(e.reason)) from None
    except http.client.HTTPException as e:
        raise OSError(str(e) or type(e).__name__) from None


def form(url, **fields):
    return request(url, urllib.parse.urlencode(fields).encode()).decode("utf-8", "replace")


def get(url, timeout=20):
    """A small file over this thread's open connection to the host: most of a tile's time is the handshake."""
    u = urllib.parse.urlsplit(url)
    pool = _local.__dict__.setdefault("pool", {})
    for fresh in (False, True):
        c = pool.pop(u.netloc, None)
        if fresh or not c:
            if c:
                c.close()
            fresh, c = True, http.client.HTTPSConnection(u.netloc, timeout=timeout)
        try:
            c.request("GET", u.path + (f"?{u.query}" if u.query else ""), headers={"User-Agent": UA})
            r = c.getresponse()
            body = r.read()
        except (OSError, http.client.HTTPException) as e:
            c.close()
            if fresh:
                raise OSError(str(e) or type(e).__name__) from None
            continue  # the server had closed the idle connection
        if r.will_close:
            c.close()
        else:
            pool[u.netloc] = c
        if r.status in (301, 302, 307, 308):
            return request(url, timeout=timeout)
        if r.status != 200:
            raise HttpError(r.status)
        return body


def download(url, dest, progress=lambda done, total: None):
    """[url] into the file [dest]. What an interrupted download left (dest.part) is continued."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() and time.time() - part.stat().st_mtime < 86_400 else 0
    head = {"User-Agent": UA, **({"Range": f"bytes={have}-"} if have else {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=60) as r:
            if have and r.status != 206:
                have = 0
            n = r.headers.get("Content-Length")
            total, done, last = have + int(n) if n else 0, have, 0
            with open(part, "ab" if have else "wb") as f:
                while b := r.read(1 << 17):
                    f.write(b)
                    done += len(b)
                    if done - last > 1 << 20:
                        last = done
                        progress(done, total)
            if total and done != total:
                raise OSError(f"download cut short ({done} of {total} bytes)")
    except urllib.error.HTTPError as e:
        if e.code == 416:  # the file changed on the server: start over
            part.unlink(missing_ok=True)
        raise HttpError(e.code) from None
    except urllib.error.URLError as e:
        raise OSError(str(e.reason)) from None
    except http.client.HTTPException as e:
        raise OSError(str(e) or type(e).__name__) from None
    os.replace(part, dest)
