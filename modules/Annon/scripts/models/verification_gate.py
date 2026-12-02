import re
from dataclasses import dataclass
from typing import List

@dataclass
class VerifiedCitation:
    subject_tag: str
    author_last: str
    author_first: str
    title: str
    publisher: str
    publication_date: str
    isbn: str
    page_number: str
    paragraph_number: int
    paragraph_text: str

def is_valid_isbn(isbn: str) -> bool:
    cleaned = re.sub(r"[^0-9Xx]", "", isbn)
    if len(cleaned) == 10:
        total = sum((10 - i) * (10 if c in "Xx" else int(c)) for i, c in enumerate(cleaned))
        return total % 11 == 0
    if len(cleaned) == 13 and cleaned.isdigit():
        total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(cleaned))
        return total % 10 == 0
    return False

def verify_bottom_up_sources(sources: List[VerifiedCitation], min_sources: int = 15) -> dict:
    valid_sources = []
    rejected = []

    for idx, src in enumerate(sources, start=1):
        errors = []
        if not src.author_last.strip() or not src.title.strip() or not src.publisher.strip():
            errors.append("Missing core bibliographic fields (author/title/publisher)")
        if not src.publication_date.strip():
            errors.append("Missing publication date")
        if not is_valid_isbn(src.isbn):
            errors.append(f"Invalid or missing ISBN: '{src.isbn}'")
        if not str(src.page_number).strip():
            errors.append("Missing page number")
        if not isinstance(src.paragraph_number, int) or src.paragraph_number < 1:
            errors.append("Missing or invalid paragraph number (must be >= 1)")
        if not src.paragraph_text.strip():
            errors.append("Missing exact paragraph text")

        if errors:
            rejected.append({"index": idx, "title": src.title, "errors": errors})
        else:
            valid_sources.append(src)

    # Deduplicate by (ISBN, page_number, paragraph_number)
    unique_keys = {
        (re.sub(r"[^0-9Xx]", "", s.isbn), str(s.page_number).strip(), s.paragraph_number)
        for s in valid_sources
    }

    if len(unique_keys) < min_sources:
        return {
            "accepted": False,
            "reason": f"Bottom-up gate rejected input: {len(unique_keys)}/{min_sources} verified sources with intact ISBN, publication date, page, and paragraph.",
            "valid_count": len(unique_keys),
            "rejected": rejected,
        }

    return {
        "accepted": True,
        "valid_count": len(unique_keys),
        "sources": valid_sources,
        "rejected": rejected,
    }
