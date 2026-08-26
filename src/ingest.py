"""Discover and download the current Riftbound rules documents.

The Core Rules / Tournament Rules PDFs get replaced (new URL) whenever the
rules are patched, so we never hardcode a PDF URL -- we scrape the Rules Hub
page for whatever it currently links to.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

RULES_HUB_URL = "https://playriftbound.com/en-us/rules-hub/"
DATA_RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RiftPalIngest/1.0"}

# key -> text (lowercased) that must appear in the nearest preceding heading
WANTED_DOCS = {
    "core_rules": "core rules",
    "tournament_rules": "tournament rules",
}


def fetch_hub_html() -> str:
    resp = requests.get(RULES_HUB_URL, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


def discover_pdf_links(html: str) -> dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if not href.lower().split("?")[0].endswith(".pdf"):
            continue
        heading = a.find_previous(["h1", "h2", "h3", "h4"])
        label = heading.get_text(strip=True).lower() if heading else ""
        for key, needle in WANTED_DOCS.items():
            if needle in label and key not in found:
                found[key] = href

    missing = set(WANTED_DOCS) - set(found)
    if missing:
        raise RuntimeError(
            f"Could not find PDF link(s) on the Rules Hub for: {sorted(missing)}. "
            "The page structure may have changed -- inspect it manually."
        )
    return found


def download(url: str, dest: Path) -> None:
    resp = requests.get(url, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    dest.write_bytes(resp.content)


def save_hub_text(html: str, dest: Path) -> None:
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup.body or soup
    text = main.get_text("\n", strip=True)
    dest.write_text(text, encoding="utf-8")


def main() -> None:
    DATA_RAW.mkdir(parents=True, exist_ok=True)

    print(f"Fetching {RULES_HUB_URL} ...")
    html = fetch_hub_html()

    save_hub_text(html, DATA_RAW / "rules_hub.txt")
    print("Saved data/raw/rules_hub.txt")

    pdf_links = discover_pdf_links(html)

    manifest_path = DATA_RAW / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}

    for key, url in pdf_links.items():
        dest = DATA_RAW / f"{key}.pdf"
        previous = manifest.get(key, {})
        if previous.get("url") == url and dest.exists():
            print(f"{key}: unchanged ({url}), skipping download")
            continue
        print(f"{key}: downloading {url}")
        download(url, dest)
        manifest[key] = {
            "url": url,
            "filename": dest.name,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }

    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Manifest saved to {manifest_path}")


if __name__ == "__main__":
    main()
