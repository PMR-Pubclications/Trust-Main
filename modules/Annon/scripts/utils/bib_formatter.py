from __future__ import annotations

from typing import TYPE_CHECKING, List

if TYPE_CHECKING:
    from models.verification_gate import VerifiedCitation


def format_bibliography(sources: List[VerifiedCitation], style: str = "MLA", subject_filter: str = None) -> str:
    filtered = [
        s for s in sources
        if not subject_filter or s.subject_tag.lower() == subject_filter.lower()
    ]
    filtered.sort(key=lambda s: (s.author_last.lower(), s.author_first.lower(), s.title.lower()))

    lines = []
    style_upper = style.upper()

    for s in filtered:
        if style_upper == "MLA":
            # Standard MLA Works Cited entry + ISBN, page, paragraph locator, and subject tag
            entry = (
                f"{s.author_last}, {s.author_first}. *{s.title}*. "
                f"{s.publisher}, {s.publication_date}, p. {s.page_number}, par. {s.paragraph_number}. "
                f"ISBN {s.isbn}. [Subject: {s.subject_tag}]\n"
                f"    Verified Paragraph (p. {s.page_number}, par. {s.paragraph_number}): \"{s.paragraph_text}\""
            )
        elif style_upper == "APA":
            entry = (
                f"{s.author_last}, {s.author_first[0]}. ({s.publication_date}). *{s.title}* "
                f"(p. {s.page_number}, para. {s.paragraph_number}). {s.publisher}. ISBN: {s.isbn}. "
                f"[Subject: {s.subject_tag}]\n"
                f"    Verified Paragraph: \"{s.paragraph_text}\""
            )
        elif style_upper == "CHICAGO":
            entry = (
                f"{s.author_last}, {s.author_first}. *{s.title}*. "
                f"{s.publisher}, {s.publication_date}, {s.page_number}, para. {s.paragraph_number}. "
                f"ISBN {s.isbn}. [Subject: {s.subject_tag}]\n"
                f"    Verified Paragraph: \"{s.paragraph_text}\""
            )
        elif style_upper == "IEEE":
            entry = (
                f"[{len(lines) + 1}] {s.author_first[:1]}. {s.author_last}, \"{s.title},\" "
                f"{s.publisher}, {s.publication_date}, p. {s.page_number}, para. {s.paragraph_number}. "
                f"ISBN {s.isbn}. [Subject: {s.subject_tag}]\n"
                f"    Verified Paragraph: \"{s.paragraph_text}\""
            )
        elif style_upper == "TURABIAN":
            entry = (
                f"{s.author_last}, {s.author_first}. {s.title}. "
                f"{s.publisher}, {s.publication_date}. {s.page_number}, para. {s.paragraph_number}. "
                f"ISBN {s.isbn}. [Subject: {s.subject_tag}]\n"
                f"    Verified Paragraph: \"{s.paragraph_text}\""
            )
        else:
            raise ValueError(f"Unsupported citation style: {style}")

        lines.append(entry)

    return "\n\n".join(lines)
