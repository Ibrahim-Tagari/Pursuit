"""Autofill: read a job page's public details (title, company, deadline) from a pasted link."""
import ipaddress, json, socket
from html.parser import HTMLParser
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_BYTES = 1_500_000
ATS = ("lever.co", "greenhouse.io", "ashbyhq.com", "workable.com", "smartrecruiters.com")


def _check(url):
    """Refuse anything that isn't a public web address (blocks requests to your own network)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Enter a full link starting with http:// or https://")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise ValueError("Couldn't find that website.")
    for info in infos:
        if not ipaddress.ip_address(info[4][0]).is_global:
            raise ValueError("That address isn't allowed.")


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)  # every redirect is re-checked
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self.meta, self.ld, self._mode, self._buf = "", {}, [], None, []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._mode, self._buf = "title", []
        elif tag == "meta":
            k = a.get("property") or a.get("name")
            if k and a.get("content"):
                self.meta[k] = a["content"]
        elif tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._mode, self._buf = "ld", []

    def handle_data(self, data):
        if self._mode:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if self._mode == "title" and tag == "title":
            self.title, self._mode = "".join(self._buf).strip(), None
        elif self._mode == "ld" and tag == "script":
            self.ld.append("".join(self._buf))
            self._mode = None


def _job_posting(blocks):
    for raw in blocks:
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            n = stack.pop()
            if isinstance(n, dict):
                t = n.get("@type")
                if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                    return n
                stack.extend(n.get("@graph", []))
    return None


def autofill(url):
    """Returns {"title","org","deadline","link"}; raises ValueError with a readable message."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    _check(url)
    opener = build_opener(_SafeRedirect)
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (ApplicationTracker)", "Accept": "text/html"})
    try:
        with opener.open(req, timeout=10) as r:
            raw = r.read(MAX_BYTES)
            charset = r.headers.get_content_charset() or "utf-8"
            final = r.geturl()
    except ValueError:
        raise
    except Exception:
        raise ValueError("Couldn't open that page. Fill the details in by hand.")
    page = _Page()
    page.feed(raw.decode(charset, errors="replace"))
    out = {"title": "", "org": "", "deadline": "", "link": final}
    jp = _job_posting(page.ld)
    if jp:
        out["title"] = str(jp.get("title") or "").strip()
        org = jp.get("hiringOrganization")
        out["org"] = str(org.get("name") if isinstance(org, dict) else org or "").strip()
        vt = str(jp.get("validThrough") or "")[:10]
        out["deadline"] = vt if len(vt) == 10 else ""
    out["title"] = out["title"] or page.meta.get("og:title", "") or page.title
    host, seg = urlparse(final).hostname or "", [s for s in urlparse(final).path.split("/") if s]
    if not out["org"]:
        out["org"] = page.meta.get("og:site_name", "")
        if (not out["org"] or any(a in host for a in ATS)) and any(a in host for a in ATS) and seg:
            out["org"] = seg[0].replace("-", " ").replace("_", " ")
    if not out["title"] and not out["org"]:
        raise ValueError("That page didn't expose any details (many sites load them with JavaScript). Fill them in by hand.")
    return out
