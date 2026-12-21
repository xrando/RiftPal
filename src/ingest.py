"""Discover and download the current Riftbound rules documents.

The Core Rules / Tournament Rules PDFs get replaced (new URL) whenever the
rules are patched, so we never hardcode a PDF URL -- we scrape the Rules Hub
page for whatever it currently links to.
"""

import json
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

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


def download(url: str) -> bytes:
    """Fetch a PDF even when its URL has not changed."""
    resp = requests.get(url, headers=HEADERS, timeout=60)
    resp.raise_for_status()
    if not resp.content.startswith(b"%PDF-"):
        raise ValueError(f"Downloaded document is not a PDF: {url}")
    return resp.content


def hub_text(html: str) -> str:
    """Extract visible Rules Hub text for versioned source checks."""
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find("main") or soup.body or soup
    return main.get_text("\n", strip=True)


def replace_if_changed(dest: Path, payload: bytes) -> bool:
    """Atomically replace a source only when its bytes have changed."""
    if dest.exists() and dest.read_bytes() == payload:
        return False
    temporary = dest.with_suffix(dest.suffix + ".tmp")
    temporary.write_bytes(payload)
    os.replace(temporary, dest)
    return True


def source_record(url: str, dest: Path, payload: bytes, previous: dict,
                  checked_at: str, changed: bool) -> dict:
    """Record content identity separately from the latest freshness check."""
    return {"url": url, "filename": dest.name,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "fetched_at": checked_at if changed else previous.get("fetched_at", checked_at),
            "checked_at": checked_at}


def main() -> None:
    DATA_RAW.mkdir(parents=True, exist_ok=True)

    print(f"Fetching {RULES_HUB_URL} ...")
    html = fetch_hub_html()

    pdf_links = discover_pdf_links(html)
    manifest_path = DATA_RAW / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    checked_at = datetime.now(timezone.utc).isoformat()

    hub_dest = DATA_RAW / "rules_hub.txt"
    hub_payload = hub_text(html).encode("utf-8")
    hub_changed = replace_if_changed(hub_dest, hub_payload)
    manifest["rules_hub"] = source_record(RULES_HUB_URL, hub_dest, hub_payload,
                                          manifest.get("rules_hub", {}), checked_at, hub_changed)
    print(f"rules_hub: {'updated' if hub_changed else 'unchanged'}")

    for key, url in pdf_links.items():
        url = urljoin(RULES_HUB_URL, url)
        dest = DATA_RAW / f"{key}.pdf"
        previous = manifest.get(key, {})
        payload = download(url)
        changed = replace_if_changed(dest, payload)
        manifest[key] = source_record(url, dest, payload, previous, checked_at, changed)
        print(f"{key}: {'updated' if changed else 'unchanged'} ({url})")

    temporary = manifest_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, manifest_path)
    print(f"Manifest saved to {manifest_path}")


if __name__ == "__main__":
    main()
