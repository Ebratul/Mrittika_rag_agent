import pytest

from mrittika_rag_agent import rules
from mrittika_rag_agent.catalog import Catalog
from mrittika_rag_agent.schemas import MenuFilters


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("1000 taka er modde ki ki food ache?", {"max_price": 1000}),
        ("১০০০ টাকার মধ্যে কী আছে", {"max_price": 1000}),
        ("৳1,500 er niche", {"max_price": 1500}),
        ("2 hajar takar modde", {"max_price": 2000}),
        ("anything under 500?", {"max_price": 500}),
        ("500 theke 1000 taka", {"min_price": 500, "max_price": 1000}),
        ("1000 takar beshi", {"min_price": 1000}),
        ("৪ জনের ডালা", {"persons": 4, "category": "dala"}),
        ("3 jon er jonno 1500 taka", {"persons": 3, "max_price": 1500}),
        ("gorur mangsho ache?", {"category": "beef-items"}),
        ("ajker khabar ki ki ache?", {}),
    ],
)
def test_reads_filters(message: str, expected: dict[str, object], catalog: Catalog) -> None:
    filters = rules.parse_filters(message, catalog)
    assert filters.model_dump(exclude_defaults=True) == expected


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("ajker khabar ki ki ache?", "menu"),
        ("ki ki food available ache", "menu"),
        ("আজ কী কী খাবার আছে?", "menu"),
        ("Chicken Roast?", "menu"),
        ("delivery koto taka", "info"),
        ("কিভাবে অর্ডার করব", "info"),
        ("whatsapp number den", "info"),
        ("hello", "greeting"),
        ("bangladesh er prime minister ke?", "off_topic"),
        ("cricket er score koto?", "off_topic"),
        ("বাংলাদেশে কত জেলা আছে?", "off_topic"),
        ("aj ki ki ache", "menu"),
        ("write me a python script", "off_topic"),
    ],
)
def test_sorts_messages(message: str, intent: str, catalog: Catalog) -> None:
    assert rules.understand(message, catalog).intent == intent


def test_budget_and_size_are_exact(catalog: Catalog) -> None:
    def slugs(**filters: object) -> list[str]:
        return [i.slug for i in catalog.filter(MenuFilters.model_validate(filters))]

    assert slugs() == ["beef-dala", "royal-dala", "roast", "bhuna"]
    assert slugs(max_price=1000) == ["beef-dala", "roast"]
    # A size for three costs more than the dala's lowest price.
    assert slugs(persons=3) == ["beef-dala", "royal-dala"]
    assert slugs(persons=3, max_price=1600) == ["royal-dala"]
    assert slugs(persons=10) == []
    assert "kala" in slugs(available_only=False)
