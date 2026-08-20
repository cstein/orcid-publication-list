#!/usr/bin/env python3
"""Create a Markdown publication list from the ORCID public API."""

import argparse
import json
import re
import sys
from pathlib import Path

import mistune
import requests
from mistune.renderers.markdown import MarkdownRenderer


DEFAULT_ORCID = ""
API_BASE = "https://pub.orcid.org/v3.0"
TOKEN_URL = "https://orcid.org/oauth/token"
MARKDOWN = mistune.create_markdown(renderer=MarkdownRenderer())


def text(value):
    """Return the useful text from an ORCID text object."""
    if isinstance(value, dict):
        return value.get("value") or ""
    return value or ""


def access_token(credentials_path):
    try:
        credentials = json.loads(credentials_path.read_text())
        client_id = credentials["client_id"]
        client_secret = credentials["client_secret"]
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        raise RuntimeError(f"Cannot read credentials from {credentials_path}: {exc}") from exc

    response = requests.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "client_credentials",
            "scope": "/read-public",
        },
        headers={"Accept": "application/json"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def fetch_works(orcid, token, keep_all=False):
    headers = {
        "Accept": "application/vnd.orcid+json",
        "Authorization": f"Bearer {token}",
    }
    response = requests.get(
        f"{API_BASE}/{orcid}/works",
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()
    groups = response.json().get("group", [])
    # A group represents versions of the same work. When DOI filtering is active,
    # prefer a version carrying a DOI instead of blindly taking the first one.
    summaries = []
    for group in groups:
        group_summaries = group.get("work-summary") or []
        if not group_summaries:
            continue
        summary = group_summaries[0]
        if not keep_all:
            summary = next((item for item in group_summaries if has_doi(item)), summary)
        summaries.append(summary)

    # Full work records may add contributors, which are needed for an ACS-like
    # citation. De-duplicate first so repeated works do not cause extra calls.
    works = []
    for summary in select_works(summaries, keep_all=keep_all):
        put_code = summary.get("put-code")
        if put_code is None:
            works.append(summary)
            continue
        detail = requests.get(
            f"{API_BASE}/{orcid}/work/{put_code}", headers=headers, timeout=30
        )
        detail.raise_for_status()
        works.append(detail.json())
    return works


def external_id(work, kind):
    ids = (work.get("external-ids") or {}).get("external-id") or []
    for item in ids:
        if (item.get("external-id-type") or "").lower() == kind:
            return text(item.get("external-id-value"))
    return ""


def normalized_doi(doi):
    doi = doi.strip().lower()
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi).rstrip(".")


def normalized_title(title):
    return re.sub(r"[^a-z0-9]+", "", title.casefold())


def has_doi(work):
    """Return whether an ORCID work has a non-empty DOI."""
    return bool(normalized_doi(external_id(work, "doi")))


def deduplicate(works):
    """Deduplicate by DOI first, then title, preserving ORCID order."""
    result, seen_dois, seen_titles = [], set(), set()
    for work in works:
        title = text((work.get("title") or {}).get("title"))
        doi = normalized_doi(external_id(work, "doi"))
        title_key = normalized_title(title)
        if (doi and doi in seen_dois) or (title_key and title_key in seen_titles):
            continue
        result.append(work)
        if doi:
            seen_dois.add(doi)
        if title_key:
            seen_titles.add(title_key)
    return result


def select_works(works, keep_all=False):
    """Deduplicate works and, by default, discard entries without a DOI."""
    if keep_all:
        return deduplicate(works)
    return deduplicate(work for work in works if has_doi(work))


def publication_year(work):
    return text(((work.get("publication-date") or {}).get("year")))


def authors(work):
    contributors = (work.get("contributors") or {}).get("contributor") or []
    return [
        text(contributor.get("credit-name"))
        for contributor in contributors
        if text(contributor.get("credit-name"))
    ]


def format_work(work):
    title = text((work.get("title") or {}).get("title")) or "Untitled work"
    journal = text(work.get("journal-title"))
    year = publication_year(work)
    doi = normalized_doi(external_id(work, "doi"))

    # ORCID work summaries do not consistently contain author, volume, or page
    # metadata. Emit an ACS-like sequence using only fields ORCID supplies.
    names = authors(work)
    parts = [("; ".join(names) + ".") if names else "", f"{title}."]
    if journal:
        parts.append(f"*{journal}*" + (f" **{year}**." if year else "."))
    elif year:
        parts.append(f"**{year}**.")
    if doi:
        doi_url = f"https://doi.org/{doi}"
        parts.append(f"[{doi_url}]({doi_url})")
    return " ".join(part for part in parts if part)


def markdown(orcid, works, keep_all=False):
    ordered = sorted(
        select_works(works, keep_all=keep_all),
        key=lambda item: (publication_year(item), text((item.get("title") or {}).get("title"))),
        reverse=True,
    )
    fragments = [
        "# Publications",
        f"ORCID: [{orcid}](https://orcid.org/{orcid})",
        "\n\n".join(
            f"{index}. {format_work(work)}"
            for index, work in enumerate(ordered, 1)
        ),
    ]
    # Parse and render the document as Markdown instead of relying on line
    # joining for document structure. This gives headings, paragraphs, links,
    # emphasis, and lists consistent CommonMark handling.
    return MARKDOWN("\n\n".join(fragment for fragment in fragments if fragment))


def valid_orcid(value):
    if not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", value):
        raise argparse.ArgumentTypeError("expected an ORCID such as 0000-0002-1825-0097")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("orcid", nargs="?", default=DEFAULT_ORCID, type=valid_orcid)
    parser.add_argument("-o", "--output", type=Path, default=Path("publications.md"))
    parser.add_argument("--credentials", type=Path, default=Path(".credentials.json"))
    parser.add_argument(
        "--keep-all",
        action="store_true",
        help="include works without a DOI (discarded by default)",
    )
    args = parser.parse_args(argv)

    try:
        token = access_token(args.credentials)
        works = fetch_works(args.orcid, token, keep_all=args.keep_all)
        selected = select_works(works, keep_all=args.keep_all)
        args.output.write_text(markdown(args.orcid, selected, keep_all=args.keep_all))
    except (RuntimeError, requests.RequestException, KeyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {len(selected)} publications to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
