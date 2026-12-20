"""Understanding and answering without a model: used until a key is set, and whenever the model fails."""

import re

from .catalog import Catalog, Item, taka
from .schemas import Locale, MenuFilters, Understanding

DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
BN_DIGITS = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

_MONEY = r"(?:৳|tk\.?|taka|takar?|bdt|টাকা(?:র|য়|য)?|টাকার)"
_NUMBER = r"(\d[\d,]*)\s*(k\b|hajar|hazar|thousand|হাজার)?"
_RANGE = re.compile(rf"{_NUMBER}\s*(?:-|–|to|theke|থেকে)\s*৳?\s*{_NUMBER}\s*{_MONEY}", re.I)
_PRICE = re.compile(rf"(?:৳\s*{_NUMBER})|(?:{_NUMBER}\s*{_MONEY})", re.I)
_THOUSANDS = re.compile(r"(\d[\d,]*)\s*(k\b|hajar|hazar|thousand|হাজার)", re.I)
_BOUND = re.compile(
    r"(?:under|below|within|less than|max(?:imum)?|budget)\s*(?:of\s*)?৳?\s*(\d[\d,]*)", re.I
)
_PERSONS = re.compile(r"(\d{1,3})\s*(?:jon|jone?r|people|persons?|guests?|জন)", re.I)
_OVER = re.compile(r"\b(over|above|more than|minimum|beshi|upore)\b|বেশি|উপরে|ওপরে", re.I)

# Words people type, Bangla and romanised, for each seeded category.
CATEGORY_WORDS: dict[str, tuple[str, ...]] = {
    "dala": ("dala", "ডালা"),
    "chicken-items": ("chicken", "murgi", "morog", "চিকেন", "মুরগি"),
    "beef-items": ("beef", "goru", "gorur", "বিফ", "গরু"),
    "mutton-items": ("mutton", "khasi", "khashi", "মাটন", "খাসি"),
    "fish-items": ("fish", "mach", "machh", "prawn", "chingri", "মাছ", "চিংড়ি"),
    "rice-biryani-polao": (
        "rice",
        "biryani",
        "biriyani",
        "polao",
        "vat",
        "bhat",
        "ভাত",
        "বিরিয়ানি",
        "পোলাও",
    ),
    "bhorta-bhaji": ("bhorta", "vorta", "bhaji", "vaji", "vegetable", "ভর্তা", "ভাজি", "সবজি"),
    "desserts": ("dessert", "desserts", "sweet", "misti", "mishti", "ডেজার্ট", "মিষ্টি"),
    "drinks": ("drink", "drinks", "borhani", "পানীয়", "বোরহানি"),
}

_INFO: dict[str, tuple[str, ...]] = {
    "delivery": ("delivery", "deliver", "area", "zone", "ডেলিভারি", "পৌঁছ", "এলাকা"),
    "ordering": (
        "order",
        "orders",
        "ordar",
        "checkout",
        "advance",
        "track",
        "payment",
        "bkash",
        "nagad",
        "অর্ডার",
        "বিকাশ",
        "নগদ",
        "পেমেন্ট",
    ),
    "contact": (
        "contact",
        "phone",
        "number",
        "whatsapp",
        "address",
        "location",
        "thikana",
        "jogajog",
        "ঠিকানা",
        "ফোন",
        "নাম্বার",
        "যোগাযোগ",
        "হোয়াটসঅ্যাপ",
    ),
    "about": ("about", "who are you", "apnara ke", "আপনারা কে", "সম্পর্কে"),
    "program-menu": (
        "wedding",
        "program",
        "biye",
        "biyer",
        "aqiqah",
        "akika",
        "event",
        "booking",
        "catering",
        "বিয়ে",
        "প্রোগ্রাম",
        "আকিকা",
        "অনুষ্ঠান",
        "বুকিং",
    ),
    "set-menu": ("set menu", "office", "সেট ম্যানু", "সেট মেনু", "অফিস"),
}
_MENU = (
    "food", "foods", "menu", "item", "items", "dish", "dishes", "available", "khabar", "khabo",
    "khete", "price", "dam", "ki ki ache", "ki ache", "recommend", "popular", "stock", "eat", "lunch", "dinner",
    "খাবার", "খাব", "মেনু", "ম্যানু", "আইটেম", "দাম", "কী কী আছে", "কি কি আছে", "কী আছে", "কি আছে", "জনপ্রিয়",
)  # fmt: skip
_GREETING = re.compile(
    r"^\W*(hi|hello|hey|salam|assalamu ?alaikum|assalamualaikum|thanks?|thank you|dhonnobad|"
    r"হ্যালো|হাই|সালাম|আসসালামু আলাইকুম|ধন্যবাদ)\b",
    re.I,
)

TEXT: dict[Locale, dict[str, str]] = {
    "bn": {
        "greeting": "আসসালামু আলাইকুম! মৃত্তিকা ক্যাটারিং-এ স্বাগতম। আজ কী কী খাবার আছে, কত দামের মধ্যে কী পাবেন, "
        "ডেলিভারি বা বুকিং — যা জানতে চান লিখুন।",
        "list": "এখন এই খাবারগুলো অর্ডার করতে পারবেন:",
        "budget": "{max}-এর মধ্যে এগুলো আছে:",
        "more": "…আরও {count}টি আছে, সব দেখুন শপ পেজে।",
        "none": "এই শর্তে এখন কিছু পেলাম না। বাজেট বা জনসংখ্যা একটু বদলে দেখবেন? শপ পেজে পুরো মেনু আছে।",
        "persons": "{n} জন",
        "from": "{price} থেকে",
        "delivery": "আমরা চট্টগ্রামের এই এলাকাগুলোতে পৌঁছে দিই: {zones}। ডেলিভারি চার্জ চেকআউটে যোগ হয় না; অর্ডারের পর "
        "আমরা ফোনে জানিয়ে দিই।",
        "ordering": "শপ থেকে খাবার বেছে ঝুড়িতে নিন, তারপর চেকআউট করুন। অর্ডারের অবস্থা দেখতে পারবেন ট্র্যাক পেজে।",
        "program-menu": "বিয়ে, আকিকা বা যেকোনো অনুষ্ঠানের জন্য আমাদের প্রোগ্রাম ম্যানু:",
        "set-menu": "অফিস ও গ্রুপের জন্য আমাদের সেট ম্যানু:",
        "contact": "আমাদের সাথে কথা বলতে যোগাযোগ পেজ দেখুন, অথবা এখানেই প্রশ্ন লিখুন।",
        "promote": "এই বিষয়ে আমি সাহায্য করতে পারছি না, তবে মজার খাবারের দায়িত্ব আমাদের দিতে পারেন! দুজনের ডালা থেকে "
        "বিয়ের আয়োজন — ঘরোয়া স্বাদের রান্না মৃত্তিকা পৌঁছে দেয় আপনার দরজায়। আজ কী খেতে ইচ্ছে করছে?",
        "try": "যেমন চেখে দেখতে পারেন:",
    },
    "en": {
        "greeting": "Hello, and welcome to Mrittika Catering! Ask me what is available today, what fits your "
        "budget, or about delivery and bookings.",
        "list": "You can order these now:",
        "budget": "Within {max} we have:",
        "more": "…and {count} more on the shop page.",
        "none": "Nothing matches that right now. Could you change the budget or the number of people? The full "
        "menu is on the shop page.",
        "persons": "{n} persons",
        "from": "from {price}",
        "delivery": "We deliver to these areas of Chattogram: {zones}. The delivery charge is not added at "
        "checkout; we tell you by phone after you order.",
        "ordering": "Pick your food in the shop, add it to the cart and check out. You can follow the order on "
        "the track page.",
        "program-menu": "For weddings, aqiqah and other events, our program menus are:",
        "set-menu": "For offices and groups, our set menus are:",
        "contact": "You will find every way to reach us on the contact page, or just ask me here.",
        "promote": "That one is outside my kitchen, but good food is exactly what we do! From a dala for two to a "
        "full wedding menu, Mrittika brings home-style cooking to your door. What are you in the mood "
        "for today?",
        "try": "You could start with:",
    },
}  # fmt: skip

LIST_LIMIT = 12


def _amount(number: str, unit: str | None) -> int:
    value = int(number.replace(",", ""))
    return value * 1000 if unit else value


def _has(text: str, words: tuple[str, ...]) -> bool:
    """Latin words must stand alone; Bangla ones may carry a suffix (গরুর, ডালার)."""
    return any(
        re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", text) if w.isascii() else w in text
        for w in words
    )


def parse_filters(message: str, catalog: Catalog) -> MenuFilters:
    text = message.lower().translate(DIGITS)
    filters = MenuFilters()
    if match := _PERSONS.search(text):
        filters.persons = int(match[1]) or None
        text = text.replace(match[0], " ")
    if match := _RANGE.search(text):
        unit = match[2] or (match[4] if int(match[1].replace(",", "")) < 100 else None)
        filters.min_price = _amount(match[1], unit)
        filters.max_price = _amount(match[3], match[4])
    else:
        amount: int | None = None
        if match := _PRICE.search(text):
            number, unit = (match[1], match[2]) if match[1] else (match[3], match[4])
            amount = _amount(number, unit)
        elif match := _THOUSANDS.search(text):
            amount = _amount(match[1], match[2])
        elif match := _BOUND.search(text):
            amount = _amount(match[1], None)
        if amount is not None:
            if _OVER.search(text):
                filters.min_price = amount
            else:
                filters.max_price = amount
    known = {c.slug for c in catalog.categories} or set(CATEGORY_WORDS)
    for slug, words in CATEGORY_WORDS.items():
        if slug in known and _has(text, words):
            filters.category = slug
            break
    return filters


def named_items(message: str, catalog: Catalog) -> list[Item]:
    """Dishes whose full name appears in the message."""
    text = message.lower()
    return [i for i in catalog.items if i.name_bn in text or i.name_en.lower() in text]


def _topic(text: str) -> str | None:
    return next((topic for topic, words in _INFO.items() if _has(text, words)), None)


def understand(message: str, catalog: Catalog) -> Understanding:
    text = message.lower().translate(DIGITS)
    filters = parse_filters(message, catalog)
    narrowed = any((filters.max_price, filters.min_price, filters.persons, filters.category))
    if _topic(text) and not filters.max_price:
        intent = "info"
    elif narrowed or named_items(message, catalog) or _has(text, _MENU):
        intent = "menu"
    elif _GREETING.match(text):
        intent = "greeting"
    else:
        intent = "off_topic"
    return Understanding.model_validate(
        {"intent": intent, "search_query": message, "filters": filters}
    )


def describe(item: Item, filters: MenuFilters, locale: Locale) -> str:
    words = TEXT[locale]
    price = item.price_for(filters.persons)
    if price is None:
        return item.name(locale)
    if item.variants and filters.persons:
        size = next(v.persons for v in item.variants if v.persons >= filters.persons)
        return f"{item.name(locale)} ({words['persons'].format(n=size)}) — {taka(price)}"
    if item.variants:
        return f"{item.name(locale)} — {words['from'].format(price=taka(price))}"
    return f"{item.name(locale)} — {taka(price)}"


def _menu_answer(items: list[Item], filters: MenuFilters, locale: Locale) -> str:
    words = TEXT[locale]
    if not items:
        return words["none"]
    title = words["list"]
    if filters.max_price is not None:
        title = words["budget"].format(max=f"৳{filters.max_price:,}")
    lines = [f"• {describe(i, filters, locale)}" for i in items[:LIST_LIMIT]]
    if len(items) > LIST_LIMIT:
        lines.append(words["more"].format(count=len(items) - LIST_LIMIT))
    return "\n".join([title, *lines])


def _info_answer(message: str, catalog: Catalog, locale: Locale) -> str:
    words = TEXT[locale]
    topic = _topic(message.lower().translate(DIGITS)) or "contact"
    ready = {d.metadata["key"]: d.metadata[locale] for d in catalog.facts}
    if topic == "about":
        return words["greeting"]
    if topic == "delivery" and "delivery" in ready:
        return words["delivery"].format(zones=ready["delivery"])
    if topic in ("program-menu", "set-menu"):
        lines = [f"• {text}" for key, text in ready.items() if key.startswith(topic + ":")]
        return "\n".join([words[topic], *lines]) if lines else words["contact"]
    if topic == "ordering":
        return " ".join(filter(None, [words["ordering"], ready.get("ordering")]))
    return "\n".join(filter(None, [ready.get("contact"), words["contact"]]))


def answer(
    message: str, understanding: Understanding, items: list[Item], catalog: Catalog, locale: Locale
) -> str:
    text = _answer(message, understanding, items, catalog, locale)
    contact = next(
        (d.metadata[locale] for d in catalog.facts if d.metadata["key"] == "contact"), ""
    )
    # The site writes Bangla digits too. Contact details keep theirs, to be copied and dialled.
    if locale == "en" or (contact and contact in text):
        return text
    return text.translate(BN_DIGITS)


def _answer(
    message: str, understanding: Understanding, items: list[Item], catalog: Catalog, locale: Locale
) -> str:
    words = TEXT[locale]
    if understanding.intent == "menu":
        return _menu_answer(items, understanding.filters, locale)
    if understanding.intent == "info":
        return _info_answer(message, catalog, locale)
    if understanding.intent == "greeting":
        return words["greeting"]
    if not items:
        return words["promote"]
    picks = [f"• {describe(i, MenuFilters(), locale)}" for i in items[:3]]
    return "\n".join([words["promote"], "", words["try"], *picks])
