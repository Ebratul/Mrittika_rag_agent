from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from mrittika_rag_agent.app import create_app
from mrittika_rag_agent.catalog import Catalog, build_catalog
from mrittika_rag_agent.settings import Settings

TOKEN = "t" * 32

CATEGORIES = {
    "dala": ("ডালা", "Dala"),
    "chicken-items": ("চিকেন আইটেম", "Chicken Items"),
    "beef-items": ("বিফ আইটেম", "Beef Items"),
}


def product(
    slug: str,
    names: tuple[str, str],
    category: str,
    price: str,
    sizes: dict[int, str] | None = None,
    stock: str = "IN_STOCK",
) -> dict[str, Any]:
    bn, en = CATEGORIES[category]
    return {
        "slug": slug,
        "kind": "DALA" if sizes else "SINGLE",
        "nameBn": names[0],
        "nameEn": names[1],
        "priceFrom": price,
        "stockStatus": stock,
        "isHot": False,
        "isFeatured": False,
        "image": {"url": f"http://img.test/{slug}.webp"},
        "category": {"slug": category, "nameBn": bn, "nameEn": en},
        "variants": [{"persons": p, "price": v} for p, v in (sizes or {}).items()],
    }


PRODUCTS = [
    product("beef-dala", ("বিফ ডালা", "Beef Dala"), "dala", "1000.00", {2: "1000.00", 4: "2000.00"}),
    product("royal-dala", ("রয়েল ডালা", "Royal Dala"), "dala", "1500.00", {3: "1500.00"}),
    product("roast", ("চিকেন রোস্ট", "Chicken Roast"), "chicken-items", "120.00"),
    product("bhuna", ("বিফ ভুনা", "Beef Bhuna"), "beef-items", "1200.00"),
    product("kala", ("কালা ভুনা", "Kala Bhuna"), "beef-items", "200.00", stock="OUT_OF_STOCK"),
]

RESPONSES: dict[str, Any] = {
    "categories": [{"slug": s, "nameBn": b, "nameEn": e} for s, (b, e) in CATEGORIES.items()],
    "set-menus": [],
    "program-menus": [],
    "delivery-zones": [{"nameBn": "কোতোয়ালী", "nameEn": "Kotowali"}],
    "site-settings": {"order.minLeadHours": 24, "order.sameDayAllowed": False},
}


@pytest.fixture
def catalog() -> Catalog:
    return build_catalog({"products": PRODUCTS, **RESPONSES})


def website(request: httpx.Request) -> httpx.Response:
    path = request.url.path.removeprefix("/api/v1/")
    if path == "products":
        page = int(request.url.params["page"])
        return httpx.Response(
            200, json={"data": PRODUCTS[(page - 1) * 3 : page * 3], "meta": {"totalPages": 2}}
        )
    if path in RESPONSES:
        return httpx.Response(200, json=RESPONSES[path])
    return httpx.Response(404, json={})


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = Settings(agent_token=TOKEN, backend_api_url="http://site.test/api/v1")
    with TestClient(create_app(settings, httpx.MockTransport(website))) as test_client:
        test_client.headers["Authorization"] = f"Bearer {TOKEN}"
        yield test_client
