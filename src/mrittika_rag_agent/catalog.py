"""The live menu and site facts, read from the website's public API and kept for a short while."""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
from langchain_core.documents import Document

from .schemas import Locale, MenuFilters

log = logging.getLogger(__name__)

PAGE_SIZE = 24
MAX_PAGES = 20


@dataclass(frozen=True)
class Variant:
    persons: int
    price: Decimal


@dataclass(frozen=True)
class Item:
    slug: str
    kind: str
    name_bn: str
    name_en: str
    category_slug: str
    category_bn: str
    category_en: str
    price_from: Decimal | None
    stock: str
    popular: bool
    image_url: str | None
    variants: tuple[Variant, ...]
    contents: tuple[str, ...] = ()
    description: str = ""

    def name(self, locale: Locale) -> str:
        return self.name_en if locale == "en" else self.name_bn

    @property
    def available(self) -> bool:
        return self.stock != "OUT_OF_STOCK"

    def price_for(self, persons: int | None) -> Decimal | None:
        """The price to compare with a budget: the size asked for, or the lowest one."""
        if persons is not None and self.variants:
            return next((v.price for v in self.variants if v.persons >= persons), None)
        return self.price_from


@dataclass(frozen=True)
class Category:
    slug: str
    name_bn: str
    name_en: str


@dataclass(frozen=True)
class Catalog:
    items: tuple[Item, ...] = ()
    categories: tuple[Category, ...] = ()
    facts: tuple[Document, ...] = ()
    documents: tuple[Document, ...] = field(default=())

    def filter(self, filters: MenuFilters) -> list[Item]:
        found = []
        for item in self.items:
            if filters.available_only and not item.available:
                continue
            if filters.category and item.category_slug != filters.category:
                continue
            # One person eats a dish; from two up the dalas have a size for it.
            if filters.persons is not None and filters.persons >= 2 and not item.variants:
                continue
            price = item.price_for(filters.persons)
            if price is None and (filters.persons or filters.max_price or filters.min_price):
                continue
            if filters.max_price is not None and price is not None and price > filters.max_price:
                continue
            if filters.min_price is not None and price is not None and price < filters.min_price:
                continue
            found.append(item)
        return found


def taka(value: Decimal) -> str:
    text = f"{value:,.2f}"
    return "৳" + text.removesuffix(".00")


STOCK_TEXT = {
    "IN_STOCK": "available now",
    "PREORDER": "available on pre-order",
    "OUT_OF_STOCK": "not available now",
}


def item_text(item: Item) -> str:
    """One line per dish: what the model reads and what is embedded."""
    parts = [
        f"{item.name_bn} / {item.name_en}",
        f"category: {item.category_bn} / {item.category_en}",
        STOCK_TEXT.get(item.stock, "available now"),
    ]
    if item.variants:
        sizes = ", ".join(f"{v.persons} persons {taka(v.price)}" for v in item.variants)
        parts.append(f"sizes: {sizes}")
    elif item.price_from is not None:
        parts.append(f"price: {taka(item.price_from)}")
    if item.popular:
        parts.append("popular")
    if item.contents:
        parts.append("contains: " + ", ".join(item.contents))
    if item.description:
        parts.append(item.description)
    return " | ".join(parts)


def _both(row: dict[str, Any], key: str) -> str:
    values = [row.get(f"{key}Bn"), row.get(f"{key}En")]
    return " / ".join(dict.fromkeys(str(v) for v in values if v))


def _is_placeholder(text: str) -> bool:
    """The seed's stand-in text for what the owner has not written yet."""
    return "শীঘ্রই যোগ হবে" in text


def parse_item(row: dict[str, Any], detail: dict[str, Any] | None = None) -> Item:
    category = row["category"]
    detail = detail or {}
    return Item(
        slug=row["slug"],
        kind=row["kind"],
        name_bn=row["nameBn"],
        name_en=row["nameEn"] or row["nameBn"],
        category_slug=category["slug"],
        category_bn=category["nameBn"],
        category_en=category["nameEn"] or category["nameBn"],
        price_from=Decimal(row["priceFrom"]) if row["priceFrom"] else None,
        stock=row["stockStatus"],
        popular=bool(row["isHot"] or row["isFeatured"]),
        image_url=(row["image"] or {}).get("url"),
        variants=tuple(
            sorted(
                (Variant(v["persons"], Decimal(v["price"])) for v in row["variants"]),
                key=lambda v: v.persons,
            )
        ),
        contents=tuple(
            _both(c, "name")
            for c in detail.get("components", [])
            if not _is_placeholder(c["nameBn"])
        ),
        description=_both(detail, "description"),
    )


def _fact(key: str, text: str, bn: str = "", en: str = "") -> Document:
    """`text` is for search and the model; `bn` and `en` are ready answers for customers."""
    return Document(page_content=text, metadata={"type": "fact", "key": key, "bn": bn, "en": en})


def _dishes(menu: dict[str, Any]) -> str:
    names = ", ".join(_both(i, "name") for i in menu["items"] if not _is_placeholder(i["nameBn"]))
    return f" Dishes: {names}." if names else ""


def build_facts(raw: dict[str, Any]) -> list[Document]:
    facts: list[Document] = []
    for menu in raw.get("set-menus") or []:
        price, least = taka(Decimal(menu["pricePerPerson"])), menu["minQty"]
        name_en = menu["nameEn"] or menu["nameBn"]
        facts.append(
            _fact(
                f"set-menu:{menu['slug']}",
                f"Set menu {_both(menu, 'name')}: {price} per person, minimum {least} persons."
                f"{_dishes(menu)} Page: /set-menu",
                bn=f"{menu['nameBn']} — জনপ্রতি {price}, কমপক্ষে {least} জন",
                en=f"{name_en} — {price} per person, at least {least} persons",
            )
        )
    for menu in raw.get("program-menus") or []:
        price, least = taka(Decimal(menu["perHeadPrice"])), menu["minGuests"]
        name_en = menu["nameEn"] or menu["nameBn"]
        facts.append(
            _fact(
                f"program-menu:{menu['tier']}",
                f"Program menu (weddings, aqiqah, events) {_both(menu, 'name')}: {price} per "
                f"guest, from {least} guests.{_dishes(menu)} Booking page: /program-menu",
                bn=f"{menu['nameBn']} — জনপ্রতি {price}, কমপক্ষে {least} জন অতিথি",
                en=f"{name_en} — {price} per guest, from {least} guests",
            )
        )
    if zones := raw.get("delivery-zones"):
        facts.append(
            _fact(
                "delivery",
                "Delivery areas in Chattogram: " + "; ".join(_both(z, "name") for z in zones) + ". "
                "The delivery charge is not added at checkout; we confirm it by phone before the "
                "order is final.",
                bn=", ".join(z["nameBn"] for z in zones),
                en=", ".join(z["nameEn"] or z["nameBn"] for z in zones),
            )
        )
    settings = raw.get("site-settings") or {}
    if "order.minLeadHours" in settings:
        hours = settings["order.minLeadHours"]
        same_day = "possible" if settings.get("order.sameDayAllowed") else "not possible"
        facts.append(
            _fact(
                "ordering",
                f"How to order: choose food at /shop, add it to the cart and check out at "
                f"/checkout. Order at least {hours} hours ahead; same-day delivery is {same_day}. "
                "Track an order at /track.",
                bn=f"অন্তত {hours} ঘণ্টা আগে অর্ডার করুন।",
                en=f"Please order at least {hours} hours ahead.",
            )
        )
    if profile := raw.get("business-profile"):
        phones = ", ".join(profile["phones"])
        whatsapp, email = profile["whatsapp"], profile["email"]
        address_en = profile["addressEn"] or profile["addressBn"]
        facts.append(
            _fact(
                "contact",
                " ".join(
                    part
                    for part in (
                        f"{_both(profile, 'name')}. Address: {_both(profile, 'address')}.",
                        f"Phone: {phones}." if phones else "",
                        f"WhatsApp: {whatsapp}." if whatsapp else "",
                        f"Email: {email}." if email else "",
                        "Contact page: /contact",
                    )
                    if part
                ),
                bn=_lines(
                    ("ঠিকানা", profile["addressBn"]),
                    ("ফোন", phones),
                    ("হোয়াটসঅ্যাপ", whatsapp),
                    ("ইমেইল", email),
                ),
                en=_lines(
                    ("Address", address_en),
                    ("Phone", phones),
                    ("WhatsApp", whatsapp),
                    ("Email", email),
                ),
            )
        )
    for slug in ("about", "policy", "terms"):
        page = raw.get(f"pages/{slug}")
        if page and not _is_placeholder(page["bodyBn"]):
            facts.append(_fact(slug, f"{_both(page, 'title')}: {_both(page, 'body')}"[:3000]))
    return facts


def _lines(*pairs: tuple[str, str | None]) -> str:
    return "\n".join(f"• {label}: {value}" for label, value in pairs if value)


def build_catalog(raw: dict[str, Any]) -> Catalog:
    details = raw.get("details") or {}
    items = tuple(parse_item(row, details.get(row["slug"])) for row in raw["products"])
    facts = tuple(build_facts(raw))
    dishes = tuple(
        Document(page_content=item_text(i), metadata={"type": "item", "slug": i.slug})
        for i in items
    )
    categories = tuple(
        Category(c["slug"], c["nameBn"], c["nameEn"] or c["nameBn"])
        for c in raw.get("categories") or []
    )
    return Catalog(items=items, categories=categories, facts=facts, documents=dishes + facts)


class CatalogUnavailable(RuntimeError):
    """The website's API did not answer and there is no earlier copy."""


class CatalogSource:
    """One copy of the menu for every request, read again after `ttl` seconds."""

    OPTIONAL = (
        "categories",
        "set-menus",
        "program-menus",
        "delivery-zones",
        "site-settings",
        "business-profile",
        "pages/about",
        "pages/policy",
        "pages/terms",
    )

    def __init__(self, client: httpx.AsyncClient, ttl: float) -> None:
        self._client = client
        self._ttl = ttl
        self._lock = asyncio.Lock()
        self._catalog: Catalog | None = None
        self._expires = 0.0

    async def get(self) -> Catalog:
        if self._catalog and time.monotonic() < self._expires:
            return self._catalog
        async with self._lock:
            if self._catalog and time.monotonic() < self._expires:
                return self._catalog
            try:
                self._catalog = build_catalog(await self._load())
                self._expires = time.monotonic() + self._ttl
            except (httpx.HTTPError, KeyError, ValueError) as error:
                if self._catalog is None:
                    raise CatalogUnavailable("the menu could not be read") from error
                log.warning("Menu refresh failed, using the last copy: %s", type(error).__name__)
                self._expires = time.monotonic() + min(self._ttl, 15)
            return self._catalog

    async def _json(self, path: str, **params: Any) -> Any:
        response = await self._client.get(path, params=params)
        response.raise_for_status()
        return response.json()

    async def _optional(self, path: str) -> Any:
        try:
            return await self._json(path)
        except (httpx.HTTPError, ValueError):
            log.warning("Could not read /%s", path)
            return None

    async def _load(self) -> dict[str, Any]:
        products: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 1):
            body = await self._json("products", page=page, pageSize=PAGE_SIZE)
            products += body["data"]
            if page >= body["meta"]["totalPages"]:
                break
        others = await asyncio.gather(*(self._optional(path) for path in self.OPTIONAL))
        # Only a dala has contents worth a second request.
        dalas = [p["slug"] for p in products if p["kind"] == "DALA"]
        details = await asyncio.gather(*(self._optional(f"products/{slug}") for slug in dalas))
        return {
            "products": products,
            "details": dict(zip(dalas, details, strict=True)),
            **dict(zip(self.OPTIONAL, others, strict=True)),
        }
