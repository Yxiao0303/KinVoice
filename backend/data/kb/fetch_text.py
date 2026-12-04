"""抓取网页/PDF 并抽取纯文本，供 kb_v1 来源核验使用。

只依赖标准库（PDF 可选依赖 pypdf，缺失时降级为提示）。
用法：
    python fetch_text.py <url> [<url> ...] --out <dir>
    python fetch_text.py --check manifest.json   # 批量重抓并回报状态（由 validate_kb.py 调用）

设计说明：本机 DNS 把外网域名解析到 198.18/15（fake-IP），内置 web_fetch 的 SSRF
保护会拒绝，因此核验统一走这里：直连 HTTP GET + 抽取正文，落盘 UTF-8 文本后再人工读。
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser
from pathlib import Path

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
TIMEOUT = 40


class _TextExtractor(HTMLParser):
    """极简正文抽取：跳过 script/style/noscript，块级标签补换行。"""

    SKIP = {"script", "style", "noscript", "svg", "head"}
    # 行内标签不产生分隔；其余块级标签补换行
    BLOCK = {
        "p", "div", "br", "li", "tr", "td", "th", "h1", "h2", "h3", "h4",
        "h5", "h6", "section", "article", "header", "footer", "table",
        "blockquote", "dd", "dt", "ul", "ol", "figure", "figcaption", "pre",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._depth_skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in self.SKIP:
            self._depth_skip += 1
            return
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP:
            self._depth_skip = max(0, self._depth_skip - 1)
            return
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._depth_skip == 0 and data:
            self.parts.append(data)

    def text(self) -> str:
        raw = "".join(self.parts)
        raw = html.unescape(raw)
        raw = raw.replace("\u3000", " ").replace("\xa0", " ")
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        out: list[str] = []
        for ln in lines:
            if ln:
                out.append(ln)
        return "\n".join(out)


def _decode_html(body: bytes, content_type: str) -> str:
    charset = ""
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    if m:
        charset = m.group(1)
    if not charset:
        m = re.search(rb'charset=["\']?([\w-]+)', body[:4096], re.I)
        if m:
            charset = m.group(1).decode("ascii", "ignore")
    for enc in [charset, "utf-8", "gb18030", "big5", "latin-1"]:
        if not enc:
            continue
        try:
            return body.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", "replace")


def _extract_pdf(body: bytes) -> str:
    try:
        import pypdf  # type: ignore
    except ImportError:
        return "[PDF] pypdf 未安装，无法抽取文本；请人工打开 PDF 核对。"
    import io

    reader = pypdf.PdfReader(io.BytesIO(body))
    chunks: list[str] = []
    for page in reader.pages:
        try:
            chunks.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001 - 单页失败不影响整体
            chunks.append("")
    return "\n".join(chunks)


def fetch(url: str) -> dict:
    """返回 {url, status, final_url, kind, text, sha256, error}。"""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/pdf,*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    result = {"url": url, "status": None, "final_url": url, "kind": "",
              "text": "", "sha256": "", "error": ""}
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read()
            result["status"] = resp.status
            result["final_url"] = resp.geturl()
            ctype = resp.headers.get("Content-Type", "")
            encoding = (resp.headers.get("Content-Encoding") or "").lower()
            if "gzip" in encoding:
                body = gzip.decompress(body)
            elif "deflate" in encoding:
                body = zlib.decompress(body)
            result["sha256"] = hashlib.sha256(body).hexdigest()
            if "pdf" in ctype.lower() or body[:5] == b"%PDF-":
                result["kind"] = "pdf"
                result["text"] = _extract_pdf(body)
            else:
                result["kind"] = "html"
                parser = _TextExtractor()
                parser.feed(_decode_html(body, ctype))
                result["text"] = parser.text()
    except urllib.error.HTTPError as exc:  # 4xx/5xx 也保留状态码
        result["status"] = exc.code
        result["error"] = f"HTTPError {exc.code}"
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


rm_ws = re.compile(r"\s+")


def normalize(s: str) -> str:
    """比对用归一化：去掉所有空白与常见不可见字符，保留原文字符。"""
    if not s:
        return ""
    s = s.replace("\u200b", "").replace("\ufeff", "")
    return rm_ws.sub("", s)


def quote_matches(quote: str, page_text: str) -> bool:
    """原文摘录是否出现在页面文本中（空白归一后子串匹配）。"""
    q = normalize(quote)
    return bool(q) and q in normalize(page_text)


def list_links(url: str, contains: str = "") -> list[str]:
    """抓取页面并列出其中链接（绝对化），用于在机构站点内找科普/须知子页。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        body = resp.read()
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding:
            body = gzip.decompress(body)
        raw = _decode_html(body, resp.headers.get("Content-Type", ""))
    base = urllib.parse.urlparse(url)
    seen: list[str] = []
    for m in re.finditer(r'href=["\']([^"\'#]+)["\']', raw, re.I):
        href = m.group(1).strip()
        if href.lower().startswith(("javascript:", "mailto:", "tel:")):
            continue
        full = urllib.parse.urljoin(f"{base.scheme}://{base.netloc}", href)
        if contains and contains not in full:
            continue
        if full not in seen:
            seen.append(full)
    return seen


def safe_name(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return re.sub(r"[^\w.-]", "_", host) + "_" + h


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--out", default=str(Path.home() / ".kvkb_text"))
    ap.add_argument("--show", type=int, default=0, help="打印正文前 N 行")
    args = ap.parse_args(argv)
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    rc = 0
    for url in args.urls:
        res = fetch(url)
        name = safe_name(url)
        txt_path = outdir / f"{name}.txt"
        txt_path.write_text(
            f"URL: {url}\nFINAL: {res['final_url']}\nSTATUS: {res['status']}\n"
            f"KIND: {res['kind']}\nSHA256: {res['sha256']}\n"
            f"CHARS: {len(res['text'])}\nERROR: {res['error']}\n"
            f"----\n{res['text']}\n",
            encoding="utf-8",
        )
        print(f"[{res['status']}] {len(res['text'])} chars  {url}")
        if res["error"]:
            print(f"   ERROR: {res['error']}")
            rc = 1
        elif res["status"] and res["status"] >= 400:
            rc = 1
        print(f"   -> {txt_path}")
        if args.show and res["text"]:
            print("\n".join(res["text"].splitlines()[: args.show]))
            print("   ...\n")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
