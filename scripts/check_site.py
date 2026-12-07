#!/usr/bin/env python3
"""Check static pages, metadata, local links and image assets without dependencies."""
from html.parser import HTMLParser
from pathlib import Path
import struct
import re
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://shadrinmethod.com"


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def attrs(self, tag):
        return [attrs for name, attrs in self.tags if name == tag]


def local_file(path):
    target = (ROOT / unquote(path).lstrip("/")).resolve()
    if not target.is_relative_to(ROOT):
        raise ValueError(f"Path escapes site root: {path}")
    return target / "index.html" if target.is_dir() else target


def check():
    errors = []
    verification = ROOT / "google5dd25087dda5ba1d.html"
    if not verification.is_file() or verification.read_text().strip() != "google-site-verification: google5dd25087dda5ba1d.html":
        errors.append("Google site verification file missing or changed")
    files = sorted(file for file in ROOT.rglob("*.html") if file != verification)
    pages = {file: Page(file.read_text()) for file in files}
    links_checked = 0
    for file, page in pages.items():
        relative = file.relative_to(ROOT).as_posix()
        path = "/" + relative.removesuffix("index.html")
        expected_url = ORIGIN + path
        ids = [attrs["id"] for _, attrs in page.tags if "id" in attrs]
        if len(ids) != len(set(ids)):
            errors.append(f"{relative}: duplicate IDs")
        if len(page.attrs("h1")) != 1:
            errors.append(f"{relative}: expected one h1")
        # Heading-system guard: all pages inherit H1/hero typography from shared site.css.
        if any(a.get("style") for a in page.attrs("h1")):
            errors.append(f"{relative}: H1 must not have inline style")
        local_styles = re.findall(r"<style\b[^>]*>(.*?)</style>", file.read_text(), flags=re.I | re.S)
        for local_style in local_styles:
            if re.search(r"(?m)^\s*(?:h1|\.hero|\.page-hero)(?:\s+h1)?\s*\{", local_style):
                errors.append(f"{relative}: page-specific hero/H1 typography forbidden; update assets/site.css instead")

        expected_lang = "ru" if path.startswith("/ru/") else "en"
        if not page.attrs("html") or page.attrs("html")[0].get("lang") != expected_lang:
            errors.append(f"{relative}: missing {expected_lang} language declaration")
        canonical = [a.get("href") for a in page.attrs("link") if a.get("rel") == "canonical"]
        if canonical != [expected_url]:
            errors.append(f"{relative}: canonical must be {expected_url}")
        meta = {a.get("property", a.get("name")): a.get("content", "") for a in page.attrs("meta")}
        for key in ["description", "viewport", "og:title", "og:description", "og:type", "og:site_name", "og:url", "og:image", "og:image:alt"]:
            if not meta.get(key):
                errors.append(f"{relative}: missing {key}")
        if meta.get("og:url") != expected_url:
            errors.append(f"{relative}: og:url differs from canonical")
        if len(page.attrs("title")) != 1:
            errors.append(f"{relative}: expected one title")
        icons = [a for a in page.attrs("link") if a.get("rel") == "icon"]
        if not icons:
            errors.append(f"{relative}: missing favicon")
        nav = [a for a in page.attrs("a") if a.get("aria-current") == "page"]
        expected_nav = ("/ru/resources/" if path.startswith("/ru/resources/") else
                        "/resources/" if path.startswith("/resources/") else
                        "/ru/books/" if path.startswith("/ru/books/") else
                        "/books/" if path.startswith("/books/") else
                        "/ru/contact/" if path.startswith("/ru/contact/thanks/") else
                        "/contact/" if path.startswith("/contact/thanks/") else path)
        if len(nav) != 1 or nav[0].get("href") != expected_nav:
            errors.append(f"{relative}: incorrect current navigation item")
        # Reader-support global navigation and privacy-safe community link.
        faq_menu = "/ru/faq/" if expected_lang == "ru" else "/faq/"
        faq_nav = [a for a in page.attrs("a") if a.get("href") == faq_menu and "navlink" in a.get("class", "").split()]
        if len(faq_nav) != 1:
            errors.append(f"{relative}: expected exactly one FAQ menu link")
        footer_match = re.search(r"<footer\b[^>]*>(.*?)</footer>", file.read_text(), flags=re.I | re.S)
        if not footer_match:
            errors.append(f"{relative}: missing footer")
        else:
            footer_page = Page(footer_match.group(1))
            reddit_anchors = [a for a in footer_page.attrs("a")
                              if a.get("href") == "https://www.reddit.com/r/WhyWeGetStuck/"]
            if len(reddit_anchors) != 1:
                errors.append(f"{relative}: missing one persistent Reddit Community footer link")
        if path in ("/faq/", "/ru/faq/"):
            if len(page.attrs("details")) < 12 or len(page.attrs("summary")) != len(page.attrs("details")):
                errors.append(f"{relative}: expected 12 or more complete FAQ questions")
            expected_h1 = "ЧаВо" if expected_lang == "ru" else "FAQ"
            if f"<h1>{expected_h1}</h1>" not in file.read_text():
                errors.append(f"{relative}: incorrect FAQ title or Russian capitalisation")
            if "https://www.reddit.com/r/WhyWeGetStuck/" not in file.read_text():
                errors.append(f"{relative}: missing reader-support community link")
        # Editorial outbound-link policy: Resources content links only to
        # this site or Amazon book pages. The confirmed author-community link
        # is permitted only in the site's persistent footer.
        # No citations or links to independent external websites.
        if relative.startswith(("resources/", "ru/resources/")):
            footer = re.search(r"<footer\b[^>]*>(.*?)</footer>", file.read_text(), flags=re.I | re.S)
            footer_hrefs = {a.get("href", "") for a in Page(footer.group(1)).attrs("a")} if footer else set()
            for anchor in page.attrs("a"):
                href = anchor.get("href", "")
                parsed = urlsplit(href)
                host = (parsed.hostname or "").lower()
                if href.startswith("//"):
                    errors.append(f"{relative}: protocol-relative external link prohibited: {href}")
                elif parsed.scheme in ("http", "https"):
                    if host in {"shadrinmethod.com", "www.shadrinmethod.com"}:
                        continue
                    if (href == "https://www.reddit.com/r/WhyWeGetStuck/"
                            and href in footer_hrefs):
                        continue
                    if (re.fullmatch(r"(?:[a-z0-9-]+\.)*amazon\.[a-z.]+", host)
                            and re.match(r"^/dp/[a-zA-Z0-9]{10}(?:/|$)", parsed.path)):
                        continue
                    errors.append(f"{relative}: only internal and Amazon book links are allowed: {href}")
                elif parsed.scheme or parsed.netloc:
                    errors.append(f"{relative}: unsupported external link: {href}")

        # Contextual internal link gate for all resource articles.
        # Avoid forcing a link count that encourages repetitive SEO links.
        if re.fullmatch(r"(?:ru/)?resources/[^/]+/[^/]+/index\.html", relative):
            source = file.read_text()
            article = re.search(
                r'<article\b[^>]*class="[^"]*article-prose[^"]*"[^>]*>(.*?)</article>',
                source, flags=re.I | re.S
            )
            if not article:
                errors.append(f"{relative}: missing main article body")
            else:
                contextual = [
                    a.get("href", "") for a in Page(article.group(1)).attrs("a")
                    if a.get("href", "").startswith("/") and not a.get("href", "").startswith("//")
                ]
                if not contextual:
                    errors.append(f"{relative}: include a useful internal link in the article body")

        # Official Amazon Attribution links use maas instead of UTM parameters.
        # UTM-only links remain permitted as a fallback, but they do not provide
        # Amazon purchase attribution.
        for link in page.attrs("a"):
            href = link.get("href", "")
            parsed_link = urlsplit(href)
            host = (parsed_link.hostname or "").lower()
            if host == "amzn.to" or re.fullmatch(r"(?:[a-z0-9-]+\.)*amazon\.[a-z.]+", host):
                tags = parse_qs(parsed_link.query)
                if "maas" in tags or "maas" in parsed_link.query.split("&"):
                    maas = tags.get("maas", [])
                    if (len(maas) != 1
                            or not re.fullmatch(r"maas_adg_[0-9A-Fa-f]{32}_afap_abs", maas[0])
                            or tags.get("tag") != ["maas"]
                            or tags.get("ref_") != ["aa_maas"]):
                        errors.append(f"{relative}: malformed Amazon Attribution link: {href}")
                    continue
                for tag in ("utm_source", "utm_medium", "utm_campaign", "utm_content"):
                    if not tags.get(tag) or not tags[tag][0]:
                        errors.append(f"{relative}: Amazon link missing {tag}: {href}")
                if tags.get("utm_source") and tags["utm_source"][0] != "shadrinmethod.com":
                    errors.append(f"{relative}: Amazon link has unexpected utm_source: {href}")
        references = [a[key] for _, a in page.tags for key in ["href", "src"] if key in a]
        references.append(meta.get("og:image", ""))
        for reference in references:
            if not reference or reference == "#" or "{{" in reference:
                errors.append(f"{relative}: empty or unresolved reference {reference!r}")
                continue
            resolved = urlsplit(urljoin(expected_url, reference))
            if resolved.scheme not in ["http", "https"] or resolved.netloc != urlsplit(ORIGIN).netloc:
                continue
            target = local_file(resolved.path)
            links_checked += 1
            if not target.is_file():
                errors.append(f"{relative}: missing target {reference}")
            elif resolved.fragment:
                parsed = pages.get(target)
                if parsed is None or unquote(resolved.fragment) not in [a.get("id") for _, a in parsed.tags]:
                    errors.append(f"{relative}: missing fragment {reference}")
        if "{{" in file.read_text():
            errors.append(f"{relative}: unresolved template token")
    for path in ["/", "/method/", "/books/", "/author/", "/resources/", "/ru/", "/ru/method/", "/ru/books/", "/ru/author/", "/ru/resources/", "/contact/", "/ru/contact/", "/contact/thanks/", "/ru/contact/thanks/", "/faq/", "/ru/faq/"]:
        if not local_file(path).is_file():
            errors.append(f"Missing required page: {path}")
    image = (ROOT / "assets/social-card.png").read_bytes()
    if image[:8] != b"\x89PNG\r\n\x1a\n" or struct.unpack(">II", image[16:24]) != (1200, 630):
        errors.append("Social image must be a 1200 × 630 PNG")
    if (ROOT / "favicon.ico").read_bytes()[:4] != b"\x00\x00\x01\x00":
        errors.append("Invalid ICO favicon")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"PASS: {len(pages)} pages; {links_checked} local references; metadata, anchors and image assets.")


if __name__ == "__main__":
    check()
