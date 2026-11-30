"""Rank existing manufacturers by how much their name resembles DigiKey's, so likely ones are listed first.

A similarity score only orders the list the user picks from; it never selects or merges a company. Names are
compared case-folded, with punctuation removed and legal-form words (Inc, Ltd, GmbH, Co...) dropped, then scored by
the larger of a character-sequence ratio and the share of shared words. Identical cores score 1.0.
"""

import re
from difflib import SequenceMatcher

from .inventree_catalog import CompanyRecord

SIMILAR_NAME_SCORE_THRESHOLD = 0.6
LEGAL_FORM_WORDS = frozenset(
    {
        'inc', 'incorporated', 'corp', 'corporation', 'co', 'company', 'ltd', 'limited', 'llc', 'lp', 'plc',
        'gmbh', 'ag', 'kg', 'sa', 'sas', 'srl', 'spa', 'bv', 'nv', 'oy', 'ab', 'as', 'kk', 'pte', 'pty', 'the',
    }
)


def name_core_words(company_name: str) -> tuple[str, ...]:
    words = re.findall(r'[0-9a-z]+', company_name.casefold().replace('&', ' and '))
    core_words = tuple(each for each in words if each not in LEGAL_FORM_WORDS)
    return core_words or tuple(words)


def name_similarity(first_name: str, second_name: str) -> float:
    first_words, second_words = name_core_words(first_name), name_core_words(second_name)
    if not first_words or not second_words:
        return 0.0
    if first_words == second_words or ''.join(first_words) == ''.join(second_words):
        return 1.0
    sequence_ratio = SequenceMatcher(None, ' '.join(first_words), ' '.join(second_words)).ratio()
    shared_word_share = len(set(first_words) & set(second_words)) / min(len(set(first_words)), len(set(second_words)))
    return round(max(sequence_ratio, shared_word_share * 0.95), 3)


def manufacturers_ranked_by_similarity(
    digikey_manufacturer_name: str, manufacturers: tuple[CompanyRecord, ...]
) -> tuple[tuple[CompanyRecord, float], ...]:
    """Most similar first; equal scores keep alphabetical order of the name, then company id."""
    scored = [(each, name_similarity(digikey_manufacturer_name, each.name)) for each in manufacturers]
    scored.sort(key=lambda pair: (-pair[1], pair[0].name.casefold(), pair[0].company_id))
    return tuple(scored)
