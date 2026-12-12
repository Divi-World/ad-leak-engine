"""Frontend-facing API routes for Ad-Leak-Engine [SEED: 2399]."""
import os
import json
import uuid
import re
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter
from ..tasks import run_scan_pipeline_task
from pydantic import BaseModel
from typing import Optional

from ...ingest.hybrid_router import HybridRouter
from ...leak_scan.l1_creative import L1CreativeScanner
from ...leak_scan.l2_tracking import L2TrackingScanner
from ...leak_scan.l3_scanner import L3SiteScanner
from ...platform_fingerprint.detector import PlatformDetector
from ...fix_forge.forge import FixForge
from ...outreach.bundle import OutreachBuilder, _redact_url
from ...persistence.db import init_db
from ...persistence.repository import AdRepository
from ...shared.schemas import Page
from ...shared.exceptions import PlatformAmbiguousError
from ...shared.logging import get_logger
from ...shared.email_tiering import select_best_email
from ...shared.email_discovery import discover_emails_aggressively

from ...shared.intent import classify_intent_from_page

router = APIRouter()
logger = get_logger()


# ============================================================
# [SEED: 2399] DYNAMIC NICHE ONTOLOGY ENGINE (Enterprise Grade v2)
# Expanded for Institutional, High-Spend Verticals, and GovTech.
# ============================================================

# --- GLOBAL EXPANSION MAP (Upgraded) ---
# Used by Niche Mode Semantic Filter. Covers Consumer + Institutional + High-Value Verticals.
_EXPANSION_MAP = {
    # =========================================================
    # --- Existing Consumer / Commercial ---
    # =========================================================
    "skincare": [
        "skin", "skin care", "beauty", "dermatology", "serum", "moisturizer",
        "facial", "cleanser", "cosmetic", "cosmetics", "anti-aging", "esthetics",
        "aesthetics", "glow", "acne", "sunscreen", "retinol", "spf"
    ],
    "health": [
        "wellness", "supplement", "supplements", "fitness", "nutrition", "medical",
        "holistic", "vitamin", "vitamins", "organic", "alternative medicine",
        "protein", "keto", "weight loss", "mental health", "telehealth", "dental",
        "physician", "surgeon", "doctor", "clinic", "hospital", "pharmacy",
        "dietary supplement", "weight loss program"
    ],
    "fitness": [
        "gym", "workout", "training", "weight loss", "crossfit", "yoga", "pilates",
        "exercise", "personal trainer", "bodybuilding", "health", "nutrition",
        "home gym", "running", "cycling", "martial arts", "fitness studio",
        "boutique fitness", "spin class", "barre", "boxing gym", "climbing gym"
    ],
    "marketing": [
        "seo", "agency", "digital marketing", "consulting", "b2b", "lead generation",
        "ppc", "branding", "smm", "growth hacking", "social media", "content marketing",
        "email marketing", "copywriting", "advertising", "pr", "public relations",
        "affiliate marketing", "influencer marketing", "analytics", "adtech", "martech"
    ],
    "ecommerce": [
        "shop", "store", "buy", "boutique", "retail", "fashion", "apparel",
        "dropshipping", "shopify", "d2c", "direct to consumer", "wholesale",
        "ecom", "online store", "marketplace", "subscription box", "print on demand",
        "cpg", "fmcg", "consumer packaged goods", "household goods"
    ],
    "real estate": [
        "realty", "property", "mls", "mortgage", "homes", "realtor", "housing",
        "property management", "homes for sale", "rentals", "airbnb", "vrbo",
        "real estate investing", "flip", "commercial real estate", "land", "condo",
        "home equity", "home purchase loan", "refinancing"
    ],
    "woodworking": [
        "carpentry", "timber", "lumber", "craftsman", "custom furniture", "woodcraft",
        "joinery", "cabinet making", "woodturning", "furniture making"
    ],
    "studio": [
        "photography", "portrait", "creative", "design", "agency", "videography",
        "recording studio", "dance studio", "art studio", "production studio"
    ],

    # =========================================================
    # --- Consumer Verticals (expanded from Map 2) ---
    # =========================================================
    "home": [
        "home decor", "home improvement", "furniture", "interior design", "homeware",
        "home goods", "furnishings", "home accessories", "kitchenware", "bedding",
        "landscaping", "plumbing", "hvac", "roofing", "contractor", "remodeling",
        "decor", "cleaning", "pest control", "electrical", "painting", "flooring",
        "windows", "garage door", "solar", "pool", "mattress", "sofa", "couch",
        "dining table", "office chair", "home appliance", "laundry", "home security",
        "water filter", "patio", "garden furniture"
    ],
    "fashion": [
        "clothing", "apparel", "boutique", "streetwear", "luxury fashion", "accessories",
        "shoes", "handbags", "jewelry", "watches", "sunglasses", "sneakers", "footwear",
        "menswear", "womenswear", "kids fashion", "swimwear", "activewear", "denim",
        "luxury", "designer", "couture", "bespoke", "athleisure", "formal wear",
        "business attire", "outerwear", "sleepwear", "plus size clothing", "uniforms"
    ],
    "beauty": [
        "makeup", "cosmetics", "lipstick", "foundation", "beauty salon", "nail salon",
        "hair salon", "beauty supply", "fragrance", "perfume", "salon", "spa",
        "hair extensions", "lashes", "microblading", "botox", "fillers", "medspa",
        "tanning", "barber", "waxing", "eyebrows", "medical spa", "dermatology clinic",
        "anti-aging", "hair care", "nail care", "oral care", "shaving"
    ],
    "pets": [
        "pet supplies", "pet food", "dog training", "veterinary", "pet grooming",
        "pet insurance", "cat litter", "dog toys", "pet adoption", "vet", "pet sitting",
        "dog walking", "kennel", "cattery", "animal rescue", "pet trainer",
        "aquarium", "reptile", "pet pharmacy", "pet health care", "pet travel accessories"
    ],
    "gaming": [
        "video games", "esports", "gaming pc", "console", "game server", "mobile game",
        "gaming chair", "streaming", "gaming mouse", "gaming keyboard", "vr", "metaverse",
        "game development", "twitch", "gaming monitor", "gaming headset", "game platform",
        "rpg", "puzzle game", "hyper-casual game"
    ],
    "crypto": [
        "bitcoin", "ethereum", "blockchain", "web3", "crypto exchange", "nft", "defi",
        "wallet", "altcoin", "mining", "staking", "smart contract", "token", "dao",
        "crypto trading", "cold storage", "cryptocurrency"
    ],
    "gambling": [
        "casino", "sportsbook", "betting", "poker", "lottery", "online casino", "slots",
        "blackjack", "roulette", "fantasy sports", "horse racing", "bingo",
        "online gambling", "scratchcards"
    ],
    "dating": [
        "dating app", "singles", "matchmaking", "hookup", "relationship", "dating site",
        "speed dating", "dating coach", "over 50 dating", "christian dating"
    ],
    "wedding": [
        "wedding planning", "bridal", "wedding dress", "wedding venue",
        "wedding photographer", "engagement ring", "wedding invitation",
        "wedding catering", "wedding dj", "honeymoon", "wedding cake", "wedding florist",
        "wedding decorations", "wedding rings", "bridal gown"
    ],
    "baby": [
        "baby products", "stroller", "diapers", "maternity", "parenting", "toddler",
        "nursery", "baby food", "baby monitor", "baby formula", "baby clothes",
        "car seat", "breastfeeding", "baby shower", "baby wipes", "baby bedding",
        "baby shoes", "children's toys"
    ],
    "sports": [
        "sports equipment", "athletic wear", "team sports", "sports betting",
        "sports nutrition", "sports memorabilia", "sports apparel", "golf", "tennis",
        "soccer", "basketball", "baseball", "football", "hockey", "surfing", "skiing",
        "sports instruction", "sports camp", "sports fan gear", "extreme sports",
        "climbing", "scuba diving", "snowboarding", "marathon", "triathlon"
    ],
    "food": [
        "food delivery", "meal kit", "grocery", "snack", "snacks", "coffee", "tea",
        "supplement drink", "wine", "spirits", "bakery", "restaurant", "cafe",
        "catering", "meal prep", "beverage", "brewery", "winery", "vegan", "organic food",
        "pizza", "sushi", "bbq", "dessert", "non-alcoholic beverage", "craft beer",
        "specialty food", "gourmet food"
    ],
    "electronics": [
        "smartphone", "laptop", "headphones", "smartwatch", "tv", "camera",
        "drone", "gadget", "tablet", "speaker", "earbuds", "monitor", "printer",
        "router", "charger", "smart home", "wearable", "computer", "pc parts",
        "consumer electronics", "audio equipment", "gps navigation", "car audio"
    ],
    "nonprofit": [
        "charity", "donation", "fundraising", "ngo", "foundation", "volunteer",
        "social cause", "crowdfunding", "philanthropy", "grant writing", "nonprofit marketing",
        "public welfare", "community service"
    ],

    # =========================================================
    # --- Institutional & High-Value Verticals ---
    # =========================================================
    "hospital": [
        "hospital marketing", "patient acquisition", "health system advertising", "telehealth",
        "urgent care", "specialty clinic", "medical group", "hospital recruitment",
        "healthcare marketing", "patient experience", "hospital it", "physician",
        "surgeon", "doctor", "medical practice", "specialist", "health system"
    ],
    "clinic": [
        "dental clinic", "dermatology clinic", "fertility clinic", "physical therapy",
        "chiropractic", "veterinary clinic", "med spa", "urgent care clinic",
        "behavioral health", "pain management", "orthopedic clinic", "eye clinic",
        "dentist", "orthodontist", "dental", "oral surgery", "teeth whitening",
        "invisalign", "physician", "surgeon", "doctor", "medical practice"
    ],
    "school": [
        "school enrollment", "charter school marketing", "private school admissions",
        "K12 recruitment", "after school program", "school choice", "tutoring",
        "school marketing", "school software", "school safety", "edtech k12",
        "primary school", "secondary school", "elementary school", "middle school",
        "high school", "preschool", "daycare", "early childhood education",
        "special education", "montessori"
    ],
    "university": [
        "university admissions", "higher ed marketing", "online degree", "college enrollment",
        "graduate program", "continuing education", "student recruitment", "campus tour",
        "study abroad", "mba", "phd", "community college", "college", "higher education",
        "overseas education", "adult education", "professional certification"
    ],
    "government": [
        "public health campaign", "government recruitment", "municipal services",
        "public transit", "social services", "civic engagement", "government procurement",
        "govtech", "public safety", "defense", "e-government", "public sector",
        "government agency"
    ],
    "recruitment": [
        "employer branding", "job advertising", "talent acquisition", "staffing agency",
        "healthcare recruiting", "education recruiting", "recruiting software", "ats",
        "executive search", "temp agency", "hr tech", "employment agency",
        "career consulting", "resume writing", "internship"
    ],

    # =========================================================
    # --- Other High-Spend Verticals ---
    # =========================================================
    "finance": [
        "bank", "insurance", "fintech", "accounting", "tax prep", "wealth management",
        "lending", "bookkeeping", "financial advisor", "loans", "credit repair", "forex",
        "investing", "stocks", "trading", "retirement", "cpa", "payroll", "crypto finance",
        "banking", "credit card", "debit card", "savings account", "personal loan",
        "student loan", "business loan", "financial planning", "money transfer",
        "credit report", "mortgage refinance", "auto loan"
    ],
    "legal": [
        "law firm", "attorney", "personal injury", "immigration lawyer", "family law",
        "estate planning", "criminal defense", "divorce lawyer", "bankruptcy",
        "business law", "dui", "workers compensation", "patent", "legal software",
        "legal services", "corporate law", "real estate attorney", "tax attorney"
    ],
    "automotive": [
        "car dealership", "auto repair", "car rental", "ev charging", "auto insurance",
        "car", "detailing", "tires", "motorcycle", "rv", "boat", "marine", "powersports",
        "car wash", "auto parts", "used cars", "leasing", "trucking",
        "vehicle", "motorcycle dealer", "boat dealer", "rv dealer", "auto auction",
        "vehicle history report", "roadside assistance", "car audio", "auto body shop"
    ],
    "travel": [
        "hotel", "resort", "airline", "travel agency", "vacation rental", "tour operator",
        "cruise", "booking", "flights", "car rental travel", "travel insurance",
        "destination wedding", "safari", "backpacking", "all inclusive",
        "travel booking", "luxury travel", "business travel", "last minute travel",
        "travel package", "attractions", "tourist information"
    ],
    "restaurant": [
        "restaurant", "cafe", "catering", "food delivery", "bakery", "bar",
        "bistro", "fast food", "fine dining", "food truck", "pub", "coffee shop",
        "restaurant pos", "restaurant marketing", "bar and restaurant", "dining"
    ],
    "home_services": [
        "plumbing", "roofing", "hvac", "landscaping", "cleaning service", "pest control",
        "electrician", "handyman", "garage door", "flooring", "painting service",
        "window replacement", "gutter", "chimney", "locksmith", "mold removal",
        "pool service", "pool cleaning", "pool repair", "pool installation",
        "tree trimming", "fence installation", "deck building", "appliance repair",
        "septic tank", "well drilling", "irrigation", "solar installation",
        "residential cleaning", "home maintenance"
    ],
    "education_k12": [
        "tutoring", "test prep", "homeschool", "summer camp", "language school",
        "sat prep", "act prep", "private tutor", "stem education", "coding for kids",
        "montessori", "special education", "primary education", "secondary education",
        "k-12", "elementary school", "middle school", "high school", "preschool",
        "early childhood", "daycare", "after school program"
    ],

    # =========================================================
    # --- NEW: Technology / B2B SaaS (from Map 2 + expanded) ---
    # =========================================================
    "tech": [
        "saas", "software", "startup", "ai", "artificial intelligence", "cloud",
        "cybersecurity", "fintech", "web3", "crypto", "machine learning", "data analytics",
        "devops", "api", "automation", "no code", "low code", "it services", "managed it",
        "erp", "crm", "hr software", "martech", "adtech", "biotech", "quantum",
        "enterprise software", "network security", "cloud storage", "web hosting",
        "domain registration", "web design", "helpdesk", "collaboration tool",
        "network equipment", "virtualization"
    ],

    # =========================================================
    # --- NEW: Auto (alias merged above; kept for backward compat)
    # =========================================================
    "auto": [
        "car dealership", "auto repair", "detailing", "tires", "motorcycle", "rv",
        "boat", "marine", "powersports", "car wash", "used cars", "auto parts",
        "ev charging", "auto insurance", "vehicle auction", "auto body",
        "car rental", "motorcycle dealer", "boat dealer", "rv dealer"
    ],

    # =========================================================
    # --- NEW: Education (generic; K12/university split above) ---
    # =========================================================
    "education": [
        "tutoring", "online course", "coaching", "bootcamp", "language learning",
        "test prep", "certification", "edtech", "homeschool", "online degree",
        "mooc", "learning management system", "lms", "study abroad", "upskilling",
        "vocational training", "professional development", "adult education",
        "distance learning", "early childhood education", "special education"
    ],

    # =========================================================
    # --- NEW: Pet (singular alias; merged with "pets" above) ---
    # =========================================================
    "pet": [
        "dog grooming", "vet", "pet sitting", "dog walking", "pet food", "pet supplies",
        "kennel", "cattery", "animal rescue", "pet trainer", "pet insurance",
        "pet adoption", "veterinary", "pet health care", "pet grooming supplies"
    ],

    # =========================================================
    # --- NEW: Personal Care (merged from duplicate personal/personal care)
    # =========================================================
    "personal care": [
        "skincare", "beauty", "cosmetics", "hair care", "body care", "oral care",
        "wellness", "organic", "natural", "bath", "grooming", "hygiene", "moisturizer",
        "shampoo", "soap", "lotion", "cream", "serum", "facial", "cleanser",
        "deodorant", "toothpaste", "razor", "sunscreen", "conditioner", "body wash",
        "anti-aging", "nail care", "shaving", "feminine hygiene"
    ],

    # =========================================================
    # --- NEW: Media / Entertainment / Publishing (gap fill) ---
    # =========================================================
    "media": [
        "entertainment", "streaming", "film", "music", "podcast", "publishing",
        "news", "magazine", "radio", "television", "production", "content creator",
        "youtube", "tiktok", "advertising media", "ott", "cinema",
        "live entertainment", "theater", "concert", "performing arts", "variety show"
    ],

    # =========================================================
    # --- NEW: Energy / Utilities (gap fill) ---
    # =========================================================
    "energy": [
        "solar", "renewable energy", "electricity", "oil and gas", "wind energy",
        "battery", "ev charging", "utility", "power plant", "energy efficiency",
        "nuclear", "hydrogen", "grid", "clean energy", "energy conservation",
        "utility payment", "power strip"
    ],

    # =========================================================
    # --- NEW: Logistics / Supply Chain (gap fill) ---
    # =========================================================
    "logistics": [
        "shipping", "freight", "warehousing", "supply chain", "trucking",
        "last mile delivery", "fulfillment", "3pl", "courier", "cargo",
        "fleet management", "customs", "cold chain", "logistics service",
        "transportation", "moving service"
    ],

    # =========================================================
    # --- NEW: Manufacturing / Industrial (gap fill) ---
    # =========================================================
    "manufacturing": [
        "industrial", "factory", "machinery", "cnc", "3d printing", "robotics",
        "automation industrial", "metal fabrication", "plastics", "packaging",
        "quality control", "lean manufacturing", "oem", "supplier",
        "chemical material", "hardware manufacturing", "electrical equipment"
    ],

    # =========================================================
    # --- NEW: Agriculture (gap fill) ---
    # =========================================================
    "agriculture": [
        "farming", "agtech", "crops", "livestock", "dairy", "agriculture equipment",
        "irrigation", "fertilizer", "seeds", "greenhouse", "organic farming",
        "precision agriculture", "harvest", "forestry", "fishing", "animal husbandry"
    ],

    # =========================================================
    # --- NEW: Insurance (standalone high-spend vertical) ---
    # =========================================================
    "insurance": [
        "auto insurance", "home insurance", "life insurance", "health insurance",
        "renters insurance", "pet insurance", "business insurance", "travel insurance",
        "disability insurance", "umbrella policy", "insurance broker", "claims",
        "insurance quote", "liability insurance", "commercial insurance"
    ],

    # =========================================================
    # --- NEW: Construction / Trades (gap fill) ---
    # =========================================================
    "construction": [
        "general contractor", "construction company", "building", "renovation",
        "commercial construction", "residential construction", "civil engineering",
        "architecture", "surveying", "concrete", "steel", "heavy equipment",
        "construction material", "lighting", "demolition", "excavation"
    ],

    # =========================================================
    # --- NEW: Professional Services (gap fill) ---
    # =========================================================
    "professional services": [
        "consulting", "accounting firm", "law firm", "it consulting", "management consulting",
        "hr consulting", "marketing agency", "design agency", "engineering services",
        "architecture firm", "bookkeeping", "business coaching", "corporate event planning",
        "office supplies", "payroll service", "staffing service", "security service"
    ],

    # =========================================================
    # --- NEW: Retail (general, distinct from ecommerce) ---
    # =========================================================
    "retail": [
        "retail store", "shopping mall", "department store", "supermarket",
        "convenience store", "specialty retail", "retail pos", "inventory",
        "point of sale", "brick and mortar", "franchise", "big box retailer",
        "general merchandise", "wholesale", "liquidation", "used goods",
        "rental service", "shopping center"
    ],

    # =========================================================
    # --- NEW: Environment / Sustainability (gap fill) ---
    # =========================================================
    "environment": [
        "sustainability", "recycling", "waste management", "water treatment",
        "clean energy", "climate", "carbon offset", "esg", "environmental services",
        "conservation", "environmental protection", "green solution"
    ],

    # =========================================================
    # --- NEW: Telecom (gap fill) ---
    # =========================================================
    "telecom": [
        "mobile carrier", "internet provider", "isp", "broadband", "5g", "voip",
        "phone plans", "fiber", "satellite internet", "telecom equipment",
        "cable service", "teleconferencing", "telephone", "network product"
    ],

    # =========================================================
    # --- NEW: Luxury (platform-native vertical) ---
    # =========================================================
    "luxury": [
        "luxury", "designer", "premium", "high-end", "couture", "bespoke",
        "luxury fashion", "luxury travel", "luxury vehicle", "precious jewelry",
        "fine watch", "designer handbag", "premium spirits", "luxury resort"
    ],

    # =========================================================
    # --- NEW: CPG / FMCG (platform-native vertical) ---
    # =========================================================
    "cpg": [
        "consumer packaged goods", "cpg", "fmcg", "household goods", "packaged food",
        "personal care product", "cleaning supply", "paper product", "beverage",
        "snack food", "dairy product", "frozen food", "canned food"
    ],

    # =========================================================
    # --- NEW: Dental (high-spend healthcare sub-vertical) ---
    # =========================================================
    "dental": [
        "dentist", "orthodontist", "dental clinic", "oral surgery", "teeth whitening",
        "invisalign", "dental implant", "dental hygiene", "endodontist",
        "periodontist", "pediatric dentist", "dental practice"
    ],

    # =========================================================
    # --- NEW: Physician / Medical Practice (high-spend healthcare) ---
    # =========================================================
    "physician": [
        "physician", "surgeon", "doctor", "medical practice", "specialist",
        "primary care", "cardiology", "dermatology", "orthopedics", "neurology",
        "pediatrics", "internal medicine", "family medicine", "telehealth provider"
    ],

    # =========================================================
    # --- NEW: Furniture (high-spend home sub-vertical) ---
    # =========================================================
    "furniture": [
        "sofa", "couch", "bed frame", "mattress", "dining table", "office chair",
        "furniture store", "living room furniture", "bedroom furniture",
        "outdoor furniture", "patio furniture", "custom furniture", "home furniture",
        "office furniture", "kitchen cabinet"
    ],

    # =========================================================
    # --- NEW: Events / Tickets (platform-native vertical) ---
    # =========================================================
    "events": [
        "venue", "concert", "festival", "conference", "escape room", "amusement park",
        "event planning", "event ticket", "concert ticket", "sports ticket",
        "theater ticket", "performing arts", "live entertainment", "attraction",
        "museum", "zoo", "nightclub", "party supply", "wedding venue"
    ],

    # =========================================================
    # --- NEW: Aviation (platform-native business vertical) ---
    # =========================================================
    "aviation": [
        "private jet", "aircraft charter", "flight school", "aviation",
        "helicopter", "aircraft maintenance", "airline", "air travel",
        "pilot training", "avionics", "airport service"
    ],

    # =========================================================
    # --- NEW: Pool / Spa Service (home services sub-vertical) ---
    # =========================================================
    "pool": [
        "pool cleaning", "pool repair", "pool installation", "pool service",
        "hot tub", "spa service", "swimming pool", "pool maintenance",
        "pool chemical", "pool equipment"
    ]
}

# [SEED: 2399] GLOBAL BIG BRAND BLACKLIST
# Defined at Module Level to prevent UnboundLocalError in Branch 2.
# These entities are excluded due to dedicated in-house agencies (Zero ROI for SMB audit).
BIG_BRAND_BLACKLIST = [
    "amazon", "alibaba", "walmart", "target.", "ebay.", "etsy.com",
    "tiktok", "facebook.com", "instagram.com", "youtube.com",
    "ulta.com", "sephora.com", "macys.com", "nordstrom.com", "wayfair.com",
    "homedepot.com", "lowes.com", "olive young", "neutrogena", "reitmans",
    "nike.com", "adidas.com", "puma.com", "underarmour.com", "lululemon.com",
    "apple.com", "samsung.com", "microsoft.com", "bestbuy.com", "costco.com",
    "mcdonalds.com", "starbucks.com", "subway.com", "burgerking.com", "wendys.com",
    "chick-fil-a.com", "tacobell.com", "kfc.com", "dominos.com",
    "loreal.com", "esteelauder.com", "clinique.com", "maybelline.com", "covergirl.com",
    "revlon.com", "glossier.com", "drunkelephant.com", "fentybeauty.com",
    "shein.", "temu.", "aliexpress.", "asos.", "zara.", "h&m.com", "uniqlo.",
    "gap.", "oldnavy.", "victoriassecret.",
    "kohls.com", "jcpenney.com", "ikea.com", "staples.com", "officedepot.com",
    "chewy.com", "petsmart.com", "petco.com", "autozone.com", "cvs.com",
    "walgreens.com", "chase.com", "bankofamerica.com", "wellsfargo.com", "citibank.com",
    "capitalone.com", "verizon.com", "att.com", "t-mobile.com",
    "netflix.com", "hulu.com", "disney.com", "hbo.com", "espn.com", "statefarm.com",
    "geico.com", "progressive.com", "allstate.com", "libertymutual.com",
    "shopee", "lazada", "mercadolibre", "rakuten", "allegro", "ozon",
    "play.google.com", "apps.apple.com", "itunes.apple.com", "microsoft.com/store",
    "steampowered.com", "epicgames.com", "roblox.com", "appstore", "google.com/store",
    "sainsburys", "argos", "tu", "tuclothing", "boots",
]

NICHE_TAXONOMY = {
    "ecommerce_skincare": [
        "real estate",
        "mortgage",
        "auto insurance",
        "home insurance",
        "job hiring",
        "recruitment agency",
        "software b2b",
        "crm",
        "erp",
        "construction",
        "plumbing",
        "hvac",
        "roofing",
        "wedding photography",
        "boudoir photography",
        "camera store",
        "printer ink",
    ],
    "fashion_apparel": [
        "beach resort",
        "hotel",
        "guest house",
        "vacation rental",
        "travel agency",
        "tour operator",
        "real estate",
        "mortgage",
        "auto insurance",
        "software b2b",
        "crm",
        "erp",
        "construction",
        "plumbing",
        "hvac",
        "medical device",
        "pharmacy",
        "insurance quote",
    ],
    "fitness_gym": [
        "real estate",
        "mortgage",
        "auto insurance",
        "software b2b",
        "crm",
        "erp",
        "construction",
        "plumbing",
        "hvac",
        "medical device",
        "pharmacy",
        "insurance quote",
    ],
    "health_wellness": [
        "real estate",
        "mortgage",
        "auto insurance",
        "software b2b",
        "crm",
        "erp",
        "construction",
        "plumbing",
        "hvac",
        "medical device manufacturer",
        "hospital procurement",
    ],
    "real_estate": [
        "skincare",
        "supplement",
        "gym membership",
        "auto repair",
        "software b2b",
        "crm",
        "erp",
    ],
    "saas_b2b": [
        "local plumbing",
        "roofing",
        "hvac",
        "restaurant menu",
        "retail clothing",
    ],
    "local_service": [
        "software b2b",
        "crm",
        "erp",
        "national ecommerce",
        "marketplace",
    ],
    "default": [
        "marketplace",
        "dropship aggregator",
        "generic directory",
        "lead reseller",
    ],
}


def is_big_brand_domain(url_or_name: str) -> bool:
    """
    [SEED: 2399] SMART BRAND DETECTOR
    Extracts the Second-Level Domain (SLD) and checks against a robust brand list.
    Handles .com, .ae, .co.uk, .de, .fr, etc. automatically.
    """
    try:
        from urllib.parse import urlparse
        # If it's a URL, parse hostname. If it's a name, treat as hostname.
        if url_or_name.startswith(('http://', 'https://')):
            parsed = urlparse(url_or_name)
            hostname = parsed.hostname
        else:
            hostname = url_or_name
            
        if not hostname:
            return False
            
        # Normalize: strip www. and convert to lowercase
        clean_host = hostname.replace('www.', '').lower()

        BIG_BRAND_ALIASES = {
            "tu clothing": "sainsburys",
            "tuclothing": "sainsburys",
            "argos": "sainsburys",
            "sainsburys argos": "sainsburys",
            "sports direct": "frasers",
            "frasers group": "frasers",
        }

        name_norm = str(url_or_name).lower()

        for alias, root in BIG_BRAND_ALIASES.items():
            if alias in name_norm:
                return True
        
        # Define Root Brands (No TLD)
        ROOT_BRANDS = {
            "amazon", "alibaba", "walmart", "target", "ebay", "etsy",
            "tiktok", "facebook", "instagram", "youtube", "meta", "whatsapp",
            "apple", "samsung", "microsoft", "google", "netflix",
            "ulta", "sephora", "macy", "nordstrom", "wayfair",
            "homedepot", "lowes", "costco", "kohls", "jcpenney",
            "ikea", "staples", "officedepot", "bestbuy",
            "neutrogena", "loreal", "esteelauder", "clinique",
            "maybelline", "covergirl", "revlon", "glossier",
            "drunkelephant", "fentybeauty", "shein", "temu",
            "aliexpress", "asos", "zara", "hm", "uniqlo",
            "gap", "oldnavy", "victoriassecret",
            "nike", "adidas", "puma", "underarmour", "lululemon",
            "next", "emp", "primark", "boohoo", "prettylittlething",
            "mcdonalds", "starbucks", "subway", "burgerking", "wendys",
            "chickfila", "tacobell", "kfc", "dominos",
            "cvs", "walgreens", "chewy", "petsmart", "petco",
            "autozone", "statefarm", "geico", "progressive", "allstate",
            "libertymutual", "verizon", "att", "tmobile",
            "shopee", "lazada", "mercadolibre", "rakuten", "allegro", "ozon",
            "steam", "epicgames", "roblox",
            "booking", "expedia", "airbnb", "uber", "lyft",
            "spotify", "soundcloud", "discord", "slack", "zoom",
            "salesforce", "oracle", "ibm", "hp", "dell", "lenovo",
            "sainsburys", "argos", "tuclothing", "boots", "tesco", "asda", "morrisons",
            "johnlewis", "waitrose", "superdry", "reiss",
            "allsaints", "riverisland", "monsoon", "newlook", "dorothyperkins", "schuh", 
            "flatshop", "peacocks", "bonprix", "esprit", "topshop", "topman", "burton",
            "massimodutti",  
            "skechers",
            "sportsdirect",
            "birkenstock",
            "italianmoda",
        }
        
        # Extract SLD: Get the part immediately before the TLD
        # e.g., "nike.ae" -> ["nike", "ae"] -> SLD = "nike"
        # e.g., "next.co.uk" -> ["next", "co", "uk"] -> SLD = "next"
        parts = clean_host.split('.')
        sld = ""
        if len(parts) >= 2:
            # Handle complex TLDs like co.uk, com.au
            if parts[-2] in ['co', 'com', 'org', 'net', 'gov', 'edu'] and len(parts) > 2:
                sld = parts[-3]
            else:
                sld = parts[-2]
                
        if sld:
            return sld in ROOT_BRANDS
        # [SEED: 2399][P5] Name-only input: exact brand root only (bounded).
        return clean_host in ROOT_BRANDS
        
    except Exception:
        return False



def resolve_dynamic_exclusions(html: str) -> list:
    try:
        import re as _re_ont
        og_desc = _re_ont.search(r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)["\']', html, _re_ont.IGNORECASE)
        keywords = _re_ont.search(r'<meta[^>]+name=["\']keywords["\'][^>]+content=["\']([^"\']+)["\']', html, _re_ont.IGNORECASE)
        text_sig = f"{og_desc.group(1) if og_desc else ''} {keywords.group(1) if keywords else ''}".lower()

        if any(w in text_sig for w in ['skin', 'beauty', 'serum', 'tallow', 'cosmetic', 'nubian']):
            return NICHE_TAXONOMY["ecommerce_skincare"]
        elif any(w in text_sig for w in ['home', 'realty', 'property', 'mls', 'mortgage']):
            return NICHE_TAXONOMY["real_estate"]
        elif any(w in text_sig for w in ['saas', 'software', 'api', 'b2b', 'platform']):
            return NICHE_TAXONOMY["saas_b2b"]
        elif any(w in text_sig for w in ['fashion', 'clothing', 'apparel', 'boutique', 'streetwear']):
            return NICHE_TAXONOMY["fashion_apparel"]
        elif any(w in text_sig for w in ['gym', 'fitness', 'workout', 'trainer', 'crossfit', 'yoga', 'pilates']):
            return NICHE_TAXONOMY["fitness_gym"]
        elif any(w in text_sig for w in ['health', 'wellness', 'clinic', 'medical', 'supplement', 'nutrition']):
            return NICHE_TAXONOMY["health_wellness"]
        return NICHE_TAXONOMY["default"]
    except Exception:
        return NICHE_TAXONOMY["default"]

def is_semantic_excluded(text: str, html_context: str = "") -> bool:
    if not text: return False
    exclusions = resolve_dynamic_exclusions(html_context)
    text_lower = text.lower()
    return any(keyword in text_lower for keyword in exclusions)

def _write_status(job_id: str, payload: dict):
    with open(f"output/{job_id}/status.json", "w", encoding="utf-8") as _f:
        json.dump(payload, _f)


def _fail_job(job_id: str, exc: Exception, stage: str = "pipeline") -> None:
    """[SEED: 2399] Bulletproof failure telemetry. Never fail silently."""
    import traceback
    from datetime import datetime, timezone

    payload = {
        "status": "error",
        "job_id": job_id,
        "message": str(exc),
        "exception_type": type(exc).__name__,
        "stage": stage,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "traceback": traceback.format_exc(),
    }
    _write_status(job_id, payload)

class ScanRequest(BaseModel):
    keyword: str = ""
    country: str = "US"
    limit: int = 1
    direct_url: Optional[str] = None
    page_id: Optional[str] = None


def _elite_fetch(url: str, timeout: int = 5) -> str | None:
    """
    [SEED: 2399] INDUSTRIAL GRADE FETCHER
    Uses curl_cffi with Chrome TLS spoofing and random User-Agent rotation.
    Bypasses basic WAFs instantly. No Playwright overhead.
    """
    try:
        from curl_cffi import requests as cffi_requests
        import random

        # Rotate UA strings slightly to mimic diverse traffic
        uas = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ]

        resp = cffi_requests.get(
            url,
            impersonate="chrome120",
            headers={"User-Agent": random.choice(uas)},
            timeout=timeout,
            allow_redirects=True
        )

        if resp.status_code == 200:
            # Basic WAF Check: If challenge page detected, return None to trigger fallback/retry logic elsewhere
            if "cloudflare" in resp.text[:500].lower() or "captcha" in resp.text[:500].lower():
                return None
            return resp.text
        else:
            return None

    except Exception:
        return None

def run_scan_pipeline(job_id: str, keyword: str, country: str, limit: int, direct_url: str | None = None, page_id: str | None = None):
    """
    [SEED: 2399] UNIFIED INDUSTRIAL PIPELINE
    Merges Direct Mode speed with Niche Mode rigor.
    Fixes SIGALRM crash, implements Smart Big-Brand Guard, eliminates dead code.
    """

    # --- SHARED INITIALIZATION ---
    init_db()
    repo = AdRepository()
    source = HybridRouter()

    l1, l2, l3 = L1CreativeScanner(), L2TrackingScanner(), L3SiteScanner()
    detector, forge = PlatformDetector(), FixForge()
    builder = OutreachBuilder(output_dir=f"output/{job_id}")

    results = []
    processed = 0

    try:
        # ========================================================================
        # BRANCH 1: ELITE DIRECT MODE (High Speed, Strict Guards)
        # Triggered when direct_url or page_id is present.
        # ========================================================================
        if direct_url or page_id:
            _write_status(job_id, {"status": "running", "progress": 10, "stage": "Elite Direct Audit Initiated"})

            target_pid = page_id or f"direct-{uuid.uuid4().hex[:8]}"
            target_name = "Direct Target"
            target_landing = direct_url or ""

            # --- ROBUST URL NORMALIZATION & EXTRACTION ---
            if page_id and not direct_url:
                 target_name = f"Page_{page_id}"
            elif direct_url:
                 from urllib.parse import urlparse
                 
                 # 1. Clean Input
                 raw_input = direct_url.strip()
                 if not raw_input:
                     _fail_job(job_id, Exception("Empty URL provided"), stage="input_validation")
                     raise Exception("Empty URL provided")

                 # 2. Force Protocol
                 if not raw_input.startswith(('http://', 'https://')):
                     raw_input = 'https://' + raw_input
                 
                 # 3. Assign Normalized Landing URL
                 target_landing = raw_input

                 # 4. Extract Domain for Name
                 try:
                     parsed = urlparse(target_landing)
                     hostname = parsed.hostname
                     if hostname:
                         # Strip www. for cleaner display
                         target_name = hostname.replace('www.', '')
                     else:
                         # Fallback if parsing fails completely
                         target_name = target_landing.replace('https://', '').replace('http://', '')[:50]
                 except Exception:
                     target_name = target_landing[:50]

            # --- BIG BRAND GUARD (SMART) ---
            if target_landing:
                if is_big_brand_domain(target_landing):
                    msg = (
                        f"[RESOURCE OPTIMIZATION] '{target_name}' is a large enterprise with in-house marketing. "
                        "Scan aborted to save compute. Pivot to mid-market competitors."
                    )
                    # [SEED:2399] DIRECT-MODE POLICY: the caller supplied this URL
                    # explicitly. Big-brand filtering protects NICHE discovery from
                    # wasted compute (BRANCH 2 keeps its own guard); it must not
                    # refuse an explicitly requested direct audit. Record and proceed.
                    logger.info(f"[DIRECT_POLICY] '{target_name}' matches the big-brand "
                                "list; proceeding because the URL was supplied explicitly.")
                    _write_status(job_id, {"status": "running", "progress": 12,
                                           "stage": f"Direct audit of {target_name} (enterprise domain, caller-requested)"})

            if not target_landing:
                 _fail_job(job_id, Exception("No valid landing URL provided for Direct Mode"), stage="input_validation")
                 raise Exception("No valid landing URL provided for Direct Mode")

            # --- DNS-FIRST EXISTENCE VALIDATION WITH RETRY ---
            url_valid = False
            last_error = None
            
            try:
                from urllib.parse import urlparse
                import socket
                import time

                parsed_target = urlparse(target_landing)
                hostname = parsed_target.hostname
                
                if not hostname:
                    raise ValueError("Invalid URL structure: No hostname found")

                # Attempt DNS Resolution up to 3 times with short delays
                for attempt in range(3):
                    try:
                        socket.getaddrinfo(hostname, None, family=0, type=0, proto=0, flags=0)
                        url_valid = True
                        break
                    except socket.gaierror as e:
                        last_error = e
                        if attempt < 2:
                            time.sleep(0.5) # Brief wait before retry
                        continue
                    except Exception as e:
                        last_error = e
                        break # Non-DNS error, stop retrying

            except Exception as e:
                last_error = e
                url_valid = False

            if not url_valid:
                err_msg = f"Target '{target_name}' could not be resolved. Error: {last_error}"
                logger.warning(err_msg)
                _fail_job(job_id, Exception(err_msg), stage="validation")
                raise Exception(err_msg) 

            # [SEED: 2399] RESILIENT CONTENT GATE (UPGRADED FOR LATENCY)
            # [SEED: 2399] SUPER-HYBRID CONTENT GATE (NETWORK-RESILIENT + WAF-AWARE)
            # Combines industrial-grade timeout/retry logic with intelligent WAF tolerance.
            try:
                from curl_cffi import requests as cffi_requests
                import re as _re_gate
                import time as _time_gate

                max_retries = 2
                resp_probe = None
                waf_detected = False

                for attempt in range(max_retries):
                    try:
                        # INDUSTRIAL GRADE: Granular timeouts prevent hanging
                        resp_probe = cffi_requests.get(
                            target_landing,
                            impersonate="chrome120",
                            timeout=(10, 15), # (connect_timeout, read_timeout)
                            allow_redirects=True
                        )
                        
                        # SUCCESS ON FIRST TRY IF STATUS < 400 OR IF IT'S A KNOWN WAF BLOCK
                        if resp_probe.status_code < 400:
                            break 
                        elif resp_probe.status_code in [403, 405, 429, 503]:
                            # WAF/BOT PROTECTION DETECTED. Do NOT retry immediately. 
                            # Break loop to let TelemetryCollector handle the bypass.
                            logger.warning(f"[GATE] WAF Block Detected (HTTP {resp_probe.status_code}) on {target_name}. Delegating to Stealth Collector.")
                            waf_detected = True
                            break
                        else:
                            # Other 4xx/5xx errors might be transient or permanent. Retry once.
                            if attempt < max_retries - 1:
                                _time_gate.sleep(1)
                                continue
                            else:
                                raise Exception(f"HTTP {resp_probe.status_code} - Server Error after retries.")
                                
                    except cffi_requests.exceptions.Timeout:
                        if attempt < max_retries - 1:
                            _time_gate.sleep(1) # Brief backoff
                            continue
                        else:
                            raise Exception("Connection Timed Out (Slow Server)")
                    except cffi_requests.exceptions.ConnectionError:
                        # Connection refused/reset usually means dead site, fail fast
                        raise Exception("Network Unreachable (DNS/Refused)")
                    except Exception as net_err:
                        # Other network glitches, retry once
                        if attempt < max_retries - 1:
                            _time_gate.sleep(1)
                            continue
                        else:
                            raise

                if resp_probe is None:
                     raise Exception("Failed to establish connection after retries.")

                # --- VALIDATION LOGIC ---
                
                # 1. If WAF was detected, we SKIP the parking/content checks below.
                # We trust the TelemetryCollector to get past the wall.
                if not waf_detected:
                    
                    # 2. Parking Lot / Placeholder Detection (Only if we got real HTML)
                    body_text = resp_probe.text
                    body_preview = body_text[:2000].lower()

                    junk_markers = [
                        "domain is parked",
                        "this domain is reserved",
                        "under construction",
                        "coming soon",
                        "godaddy.com/domainsearch/find",
                        "sedoparking.com",
                        "buy-this-domain.com",
                        "hostinger.com",
                        "bluehost.com",
                        "register your domain",
                        "purchase this domain",
                        "expired domain",
                        "for sale"
                    ]

                    if any(marker in body_preview for marker in junk_markers):
                        raise Exception("Domain appears to be parked, expired, or for sale.")

                    # 3. Minimum Content Length Check (Reject tiny/empty pages)
                    if len(body_text) < 500:
                        raise Exception("Page content too sparse to audit (<500 chars).")

                    # 4. Title/Meta Check for Generic Placeholders
                    title_match = _re_gate.search(r'<title>(.*?)</title>', body_text, _re_gate.IGNORECASE | _re_gate.DOTALL)
                    if title_match:
                        title_val = title_match.group(1).strip().lower()
                        generic_titles = ["home", "index", "welcome", "untitled document", "new page"]
                        if title_val in generic_titles:
                             # Allow if body is substantial, but warn
                             pass
                
                # If we reach here, either:
                # A) Site is healthy (200 OK) -> Proceed to Scan
                # B) Site is WAF Blocked (403/503) -> Proceed to Scan (TelemetryCollector will bypass)
                
                logger.info(f"[GATE] Passed for {target_name}. Status: {'WAF_BLOCKED_DELEGATED' if waf_detected else 'HEALTHY'}")

            except Exception as e:
                err_msg = f"Target '{target_name}' failed Content Gate: {str(e)}"
                logger.warning(err_msg)
                _fail_job(job_id, Exception(err_msg), stage="content_gate")
                raise Exception(err_msg)

            # [SEED: 2399] Direct mode has no observed ad account. A synthetic
            # RawAd previously drove L1 creative detectors, fabricating
            # no_ab_variation / no_video_creative / missing_cta /
            # retargeting_gap_not_observed from media_type="IMAGE" and an empty
            # body. L1CreativeScanner.scan already returns [] on an empty ad
            # list, so we pass no ads and report only measured telemetry.
            by_page = {target_pid: []}
            ads = []

            # --- PROCESSING LOOP ---
            for page_id_iter, page_ads in by_page.items():
                if processed >= limit: break

                page_name = page_ads[0].page_name if page_ads else target_name
                landing = next((a.landing_url for a in page_ads if a.landing_url), None) or target_landing

                page = Page(id=page_id_iter, name=page_name, url=landing, ads=page_ads, first_seen=datetime.now(timezone.utc))
                _write_status(job_id, {"status": "running", "progress": 35, "stage": f"Auditing {page_name}: L1 Creative Scan"})

                leaks = list(l1.scan(page))
                platform, conf, platform_evidence = "custom", 0.3, []
                html = None
                _resp_headers = {}
                discovered_emails = []

                # Fast Fetch HTML
                if landing and landing.startswith(("http://", "https://")):
                    try:
                        from curl_cffi import requests as cffi_requests
                        resp = cffi_requests.get(landing, impersonate="chrome120", timeout=5)
                        if resp.status_code == 200:
                            html = resp.text
                            try:
                                _resp_headers = dict(resp.headers or {})
                            except Exception:
                                _resp_headers = {}
                            from urllib.parse import urlparse
                            domain_lower = urlparse(landing).netloc.lower()

                            # Quick Fingerprint
                            if any(m in domain_lower for m in ["shopify", "myshopify"]):
                                platform, conf = "shopify", 0.95
                            elif any(m in domain_lower for m in ["woocommerce", "wp-content"]):
                                platform, conf = "woocommerce", 0.90
                            else:
                                if "Shopify.theme" in html: platform, conf = "shopify", 0.95

                            # Extract Emails
                            import re as _re
                            raw_emails = _re.findall(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}', html)
                            discovered_emails = list(set([e for e in raw_emails if not e.endswith(('.png','.jpg','.js','.css'))]))[:3]

                    except Exception as e:
                        logger.debug(f"Fetch failed for {landing}: {e}")

                _write_status(job_id, {"status": "running", "progress": 58, "stage": f"Auditing {page_name}: Platform {platform}"})

                # [SEED: 2399] DYNAMIC TELEMETRY COLLECTION (PARITY WITH NICHE MODE)
                # We must capture real network/browser data for L2/L3 scanners to work effectively.

                os.makedirs("output/_evidence", exist_ok=True)
                snapshot_path = f"output/_evidence/{page_id_iter}.json"
                evidence_mode = "live"
                use_snapshot = False

                # 1. Check for Cached Evidence (Optimization)
                if os.path.exists(snapshot_path):
                    import time as _time
                    if _time.time() - os.path.getmtime(snapshot_path) < 86400:  # 24h cache
                        try:
                            with open(snapshot_path, "r", encoding="utf-8") as sf:
                                page.raw = json.load(sf)
                            # Reject poisoned snapshots (Cloudflare challenge, empty, WAF block)
                            _snap_html = (page.raw.get("html") or "").lower() if isinstance(page.raw, dict) else ""
                            _snap_poisoned = (
                                not _snap_html
                                or len(_snap_html) < 500
                                or "just a moment" in _snap_html
                                or "challenges.cloudflare.com" in _snap_html
                                or "cdn-cgi/challenge-platform" in _snap_html
                                or "datadome" in _snap_html
                            )
                            if _snap_poisoned:
                                logger.warning(f"Discarding poisoned snapshot for {target_name} (WAF/empty)")
                                try:
                                    os.remove(snapshot_path)
                                except Exception:
                                    pass
                            else:
                                use_snapshot = True
                                evidence_mode = "snapshot"
                                logger.info(f"Using cached telemetry for {target_name}")
                        except Exception:
                            pass

                # 2. Collect Live Telemetry if No Cache
                if not use_snapshot and landing and landing.startswith(("http://", "https://")):
                    try:
                        from ...leak_scan.telemetry_collector import TelemetryCollector

                        _write_status(job_id, {"status": "running", "progress": 65, "stage": f"Auditing {page_name}: Capturing Dynamic Telemetry..."})

                        collector = TelemetryCollector()
                        live_raw = collector.collect(landing)

                        # Merge with any static HTML we already fetched (optional, but good for context)
                        if html:
                            live_raw["html"] = html

                        page.raw = live_raw

                        # Fallback Platform Detection via Network Traffic if HTML Fetch Failed
                        if platform == "custom" and conf < 0.5:
                            _nlog_check = live_raw.get("network_log", {})
                            _reqs_check = _nlog_check.get("requests", [])
                            if any("cdn.shopify.com" in r.get("url", "") for r in _reqs_check if isinstance(r, dict)):
                                platform = "shopify"
                                conf = 0.85 # Slightly lower than 0.95 as we lack Pixel confirmation
                                logger.info("Fallback Platform Detection: Shopify detected via Network CDN traffic.")

                        # [SEED: 2399] CROSS-SIGNAL PLATFORM UPGRADE (PIXEL + THEME EVIDENCE)
                        try:
                            _nlog = live_raw.get("network_log", {})
                            _detected_pixel_id = _nlog.get("detected_pixel_id")
                            
                            # NEW: Check Network Requests for Shopify CDN signatures even if HTML fetch failed
                            _reqs = _nlog.get("requests", [])
                            _has_shopify_cdn_signal = any("cdn.shopify.com" in r.get("url", "") for r in _reqs if isinstance(r, dict))

                            if _detected_pixel_id:
                                # Check if we have Shopify signals in the raw HTML OR Network Requests
                                _html_for_upgrade = live_raw.get("html", "") or html or ""
                                _has_shopify_html_signal = (
                                    "shopify.theme" in _html_for_upgrade.lower() or
                                    "cdn.shopify.com" in _html_for_upgrade.lower() or
                                    "myshopify.com" in _html_for_upgrade.lower()
                                )
                                
                                # Combine signals: HTML Signal OR Network CDN Signal
                                if _has_shopify_html_signal or _has_shopify_cdn_signal:
                                    _prev_platform, _prev_conf = platform, conf
                                    platform = "shopify"
                                    conf = 0.95
                                    if not any("Pixel + Theme" in str(e) for e in platform_evidence):
                                        evidence_src = "HTML" if _has_shopify_html_signal else "Network CDN"
                                        platform_evidence.append(
                                            f"Pixel ID {_detected_pixel_id} + Shopify {evidence_src} markers"
                                        )
                                    logger.info(
                                        f"Upgraded platform confidence to Shopify (0.95) due to Pixel + {evidence_src} Signals. "
                                        f"Pixel ID={_detected_pixel_id}; previous={_prev_platform}/{_prev_conf}."
                                    )
                        except Exception as _upgrade_err:
                            logger.debug(f"Cross-signal platform upgrade skipped: {_upgrade_err}")

                        # Persist to Disk for Audit Trail & Future Runs
                        with open(snapshot_path, "w", encoding="utf-8") as sf:
                            json.dump(live_raw, sf, default=str)

                        logger.info(f"Live telemetry captured for {target_name}")

                    except Exception as e:
                        logger.error(f"Telemetry collection failed for {target_name}: {e}")
                        # Fallback: Ensure page.raw exists so scanners don't crash, even if empty
                        if not hasattr(page, 'raw') or not page.raw:
                            page.raw = {"html": html} if html else {}
                        # [SEED: 2399] Mark the failure so recovery cannot price
                        # findings that were never measured.
                        page.raw["_telemetry_failed"] = True
                        page.raw["_telemetry_error"] = str(e)[:500]

                # [SEED: 2399] CROSS-SIGNAL PLATFORM UPGRADE (PIXEL + THEME EVIDENCE)
                # If the L2 telemetry layer discovered a live Meta Pixel ID, that is
                # strong independent evidence of the underlying stack. Combine with
                # Shopify theme markers to override weak/missed fast-fetch fingerprints.
                # Runs before deep scan / fix generation so downstream routing benefits.
                try:
                    _raw_for_upgrade = page.raw if isinstance(page.raw, dict) else {}
                    # Support both flat and nested network_log shapes defensively.
                    _nlog = {}
                    if isinstance(_raw_for_upgrade.get("network_log"), dict):
                        _nlog = _raw_for_upgrade.get("network_log") or {}
                    elif _raw_for_upgrade.get("detected_pixel_id") or _raw_for_upgrade.get("pixel_fired"):
                        _nlog = _raw_for_upgrade

                    _detected_pixel_id = _nlog.get("detected_pixel_id")
                    if _detected_pixel_id:
                        # Combine HTML sources: live_raw html override, snapshot html, fast-fetch html
                        _html_for_upgrade = (
                            (_raw_for_upgrade.get("html") or "")
                            or (html or "")
                        )
                        _html_lower_upgrade = _html_for_upgrade.lower()
                        # Check network requests for Shopify CDN signatures (parity with inline block)
                        _reqs_for_upgrade = _nlog.get("requests", []) or []
                        _has_shopify_cdn_signal = any(
                            "cdn.shopify.com" in (r.get("url", "") if isinstance(r, dict) else "")
                            for r in _reqs_for_upgrade
                        )
                        if (
                            "shopify.theme" in _html_lower_upgrade
                            or "cdn.shopify.com" in _html_lower_upgrade
                            or _has_shopify_cdn_signal
                        ):
                            _prev_platform, _prev_conf = platform, conf
                            platform = "shopify"
                            conf = 0.95
                            if not any("Pixel + Theme" in str(e) for e in platform_evidence):
                                platform_evidence.append(
                                    f"Pixel ID {_detected_pixel_id} + Shopify theme/CDN markers"
                                )
                            logger.info(
                                f"Upgraded platform confidence to Shopify (0.95) due to Pixel + Theme Signals. "
                                f"Pixel ID={_detected_pixel_id}; previous={_prev_platform}/{_prev_conf}."
                            )
                        else:
                            logger.debug(
                                f"Pixel ID {_detected_pixel_id} detected but no Shopify theme/CDN markers; "
                                f"keeping platform={platform} conf={conf}."
                            )
                    elif _nlog.get("pixel_fired"):
                        logger.debug(
                            f"Pixel activity observed for {target_name} but no ID extracted; "
                            f"no platform upgrade applied."
                        )
                except Exception as _upgrade_err:
                    logger.debug(f"Cross-signal platform upgrade skipped for {target_name}: {_upgrade_err}")

                # 3. Execute Deep Scans (L2/L3) with Timeout Protection
                # Now page.raw contains REAL network data, so L2/L3 will find specific leaks.

                def perform_deep_scan():
                    return l2.scan(page) + l3.scan(page)

                try:
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                        future = executor.submit(perform_deep_scan)
                        try:
                            # Increased timeout to 30s to accommodate browser launch + network wait
                            leaks += future.result(timeout=30)
                        except concurrent.futures.TimeoutError:
                            future.cancel()
                            _write_status(job_id, {
                                "status": "running",
                                "progress": min(95, 75 + int(20 * processed / max(limit, 1))),
                                "stage": f"Timeout: Skipping deep telemetry for {page_name}"
                            })
                except Exception as e:
                    logger.error(f"Deep scan error for {page_name}: {e}")

                # --- SAFE FIX GENERATION ---
                try:
                    _pn, _pc, _pe = detector.detect(landing, html, _resp_headers)
                    if _pn and _pc > conf and not (platform != "custom" and conf >= 0.85):
                        platform, conf = _pn, _pc
                        platform_evidence = list(platform_evidence or []) + list(_pe or [])
                        logger.info(f"[PLATFORM] detector -> {platform} ({conf})")
                except Exception as _pde:
                    logger.debug(f"[PLATFORM] detector skipped: {_pde}")
                _hs = str(_resp_headers).lower()
                _COMMERCE_PLATFORMS = {
                    "shopify",
                    "woocommerce",
                    "bigcommerce",
                    "sfcc",
                    "demandware",
                    "magento",
                    "hybris",
                    "commercetools",
                }

                if platform not in _COMMERCE_PLATFORMS or conf < 0.85:
                    for _fp, _pl in (("x-argos-brand","sfcc"),("demandware","sfcc"),
                                     ("dwanonymous","sfcc"),("x-dw-","sfcc"),
                                     ("x-magento","magento"),("x-hybris","hybris"),
                                     ("x-shopid","shopify"),("x-sorting-hat-pod","shopify")):
                        if _fp in _hs:
                            platform, conf = _pl, max(conf, 0.90)
                            platform_evidence = list(platform_evidence or []) + [f"header:{_fp}"]
                            logger.info(f"[PLATFORM] header {_fp} -> {platform} ({conf})")
                            break
                _social_handles, _contact_phones, _contact_pages = [], [], []
                try:
                    from ...shared.email_discovery import (
                        discover_emails_aggressively as _dea,
                        discover_social_handles_from_page as _dsh,
                        discover_phone_numbers_from_page as _dph,
                        crawl_contact_pages_smart as _ccp,
                        parse_sitemap_for_contacts as _psc,
                        _is_valid_business_email as _ivbe,
                    )
                    _agg = _dea(landing, initial_html=html) or []
                    _pool = list(discovered_emails or []) + list(_agg or [])
                    if html:
                        _social_handles = _dsh(html) or []
                        _contact_phones = _dph(html) or []
                    _crawled = _ccp(landing) or []
                    if not _crawled:
                        _crawled = _psc(landing) or []
                    # [P0-D2] Partition by observed content, not by function name:
                    # entries carrying '@' are addresses, the rest are page paths.
                    for _c in _crawled:
                        _s = str(_c)
                        if "@" in _s:
                            _pool.append(_s)
                        else:
                            _contact_pages.append(_s)
                    # Apply the module's OWN validator to the whole pool. The legacy
                    # homepage regex upstream does not filter, so placeholder and
                    # free-mail addresses were reaching the outreach payload.
                    discovered_emails = [e for e in dict.fromkeys(_pool) if _ivbe(str(e))][:5]
                    logger.info(f"[CONTACT] emails={len(discovered_emails)} socials={len(_social_handles)} "
                                f"phones={len(_contact_phones)} pages={len(_contact_pages)}")
                except Exception as _ce:
                    logger.debug(f"[CONTACT] discovery skipped: {_ce}")
                fixes = []
                
                # Determine Context Keywords Safely
                _ctx_keywords = []
                if keyword and keyword.strip():
                    _ctx_keywords = [keyword.strip()]
                else:
                    # Split domain into words: "promixnutrition.com" -> ["promix", "nutrition"]
                    domain_parts = target_name.split('.')
                    # Filter out TLDs and common noise
                    clean_parts = [p for p in domain_parts if len(p) > 2 and p not in ['com', 'net', 'org', 'io', 'co']]
                    _ctx_keywords = clean_parts if clean_parts else [target_name]

                for leak in leaks:
                    try:
                        # [RW-1] Use actual platform for ALL tiers.
                        # L1 creative leaks benefit from vertical-specific strategies
                        # available in Shopify/WooCommerce generators.
                        target_platform = {
                            "shopify": "shopify",
                            "woocommerce": "woocommerce",
                            "bigcommerce": "bigcommerce",
                            "nextjs": "nextjs",
                            "nuxtjs": "nextjs",
                            "nuxt": "nextjs",
                            "headless": "nextjs",
                            "sfcc": "custom",
                            "demandware": "custom",
                            "magento": "custom",
                            "hybris": "custom",
                            "commercetools": "custom",
                            "webflow": "custom",
                            "gatsby": "custom",
                        }.get(platform, "custom")
                        target_confidence = conf
                        
                        fix_obj = forge.generate(
                            leak,
                            target_platform,
                            target_confidence,
                            context_keywords=_ctx_keywords
                        )
                        fixes.append(fix_obj)
                        
                    except PlatformAmbiguousError:
                        # Fallback to custom if platform confidence was too low
                        try:
                            fixes.append(forge.generate(leak, "custom", 0.30, context_keywords=_ctx_keywords))
                        except Exception:
                            pass
                    except Exception as e:
                        logger.error(f"Fix generation failed for leak {leak.id}: {e}")
                        pass

                page.platform = platform
                page.confidence = conf
                page.platform_evidence = platform_evidence
                pack = builder.build(page, leaks, fixes)

                results.append({
                    "page_id": page_id_iter,
                    "page_name": page_name,
                    "platform": platform,
                    "confidence": conf,
                    "leak_count": len(leaks),
                    "estimated_recovery": pack.estimated_recovery,
                    # [FIX] Use static default since OAuth isn't checked in Direct Mode yet
                    "financial_source": ("unquantified" if str(pack.estimated_recovery).startswith("unquantified") else "benchmark_estimated"), 
                    "teardown_path": f"output/{job_id}/{page_id_iter}/teardown.md",
                    # [FIX] Construct path explicitly instead of relying on builder side-effect
                    "evidence_path": f"output/{job_id}/{page_id_iter}/evidence.json",
                    "evidence_mode": "direct_live_probe",
                    # [CRITICAL FIX] Use existing _resp_headers and pre-computed platform_evidence
                    # Do NOT call detector.detect() again here; it risks NameError and redundancy.
                    "platform_evidence": platform_evidence, 
                    "guard_decision": "allowed_direct",
                    # [LOGIC] Derive funnel status from leaks presence
                    "funnel_status": ("checkout_reached" if any(s.get("status") == "checkout_clicked" and s.get("success") for l in leaks for s in ((getattr(l, "evidence", {}) or {}).get("funnel_steps") or [])) else "basket_built" if any(s.get("status") == "basket_built" and s.get("success") for l in leaks for s in ((getattr(l, "evidence", {}) or {}).get("funnel_steps") or [])) else "attempted" if any((getattr(l, "evidence", {}) or {}).get("funnel_steps") for l in leaks) or any(l.signal == "enterprise_security_wall" for l in leaks) else "homepage_only"),  # ale_funnel_status
                    "discovered_emails": discovered_emails,
                    "contact_email": discovered_emails[0] if discovered_emails else None,
                    # [SAFE] select_best_email IS imported at top of file. Safe to call.
                    "email_tier": select_best_email(discovered_emails).get("tier") if discovered_emails else None,
                    "email_score": select_best_email(discovered_emails).get("score") if discovered_emails else None,
                    "social_handles": _social_handles,
                    "contact_phones": _contact_phones,
                    "contact_pages": _contact_pages,
                    "contact_method_priority": "email" if discovered_emails else ("phone" if _contact_phones else ("social" if _social_handles else "none"))
                })
                processed += 1

            with open(f"output/{job_id}/status.json", "w") as f:
                json.dump({"status": "completed", "results": results}, f)
            return # EXIT FUNCTION IMMEDIATELY AFTER DIRECT MODE


        # ========================================================================
        # BRANCH 2: NICHE KEYWORD MODE (Standard Flow)
        # Only executes if direct_url AND page_id are NONE.
        # ========================================================================

        # [SEED: 2399] DYNAMIC RAW POOL SCALING
        _raw_pool_target = max(100, limit * 15)
        _write_status(job_id, {"status": "running", "progress": 7, "stage": "Connecting to Stealth Swarm (Ad Library Fetch)"})

        ads = list(source.search(keyword, country, max_results=_raw_pool_target))
        if not ads:
            with open(f"output/{job_id}/status.json", "w") as f:
                json.dump({"status": "error", "message": "No ads found"}, f)
            return

        repo.upsert_ads(ads)
        _write_status(job_id, {"status": "running", "progress": 20, "stage": f"Extracted {len(ads)} live Meta ads. Grouping by page..."})

        by_page = {}
        for ad in ads:
            if ad.page_id not in by_page:
                by_page[ad.page_id] = []
            by_page[ad.page_id].append(ad)

        for page_id, page_ads in by_page.items():
            if processed >= limit:
                break

            page_name = page_ads[0].page_name
            landing = next((a.landing_url for a in page_ads if a.landing_url), None)

            # [SEED: 2399] Aggressive Enterprise Walled-Garden Filter
            is_invalid_protocol = landing and not landing.startswith(("http://", "https://"))
            if is_invalid_protocol:
                _write_status(job_id, {"status": "running", "progress": min(95, 35 + int(50 * processed / max(limit, 1))), "stage": f"Skipped {page_name} (Invalid URL protocol)"})
                continue

            # [SEED: 2399] SMART ENTERPRISE GUARD
            # Checks both Landing URL and Page Name for Big Brand signatures
            if not landing:
                continue
                
            if is_big_brand_domain(landing) or is_big_brand_domain(page_name):
                 _write_status(job_id, {"status": "running", "progress": min(95, 35 + int(50 * processed / max(limit, 1))), "stage": f"Skipped {page_name} (Enterprise Walled-Garden - Non-SMB)"})
                 continue

            # [SEED: 2399] STRICT SEMANTIC GUARD (FIXED)
            # Prevents false positives like "Furniture Store" appearing in "Skincare" searches.
            
            _k_words = [w for w in keyword.lower().split() if len(w) > 2]
            _signals = list(_k_words)
            _k_clean = keyword.lower().strip()

            # Expand signals using Global Map
            if _k_clean in _EXPANSION_MAP:
                _signals.extend(_EXPANSION_MAP[_k_clean])
            else:
                for key, vals in _EXPANSION_MAP.items():
                    if key in _k_clean or _k_clean in key:
                        _signals.extend(vals)
            
            _signals = list(set(_signals))

            _digital_negatives = ["app", "apk", "download", "play store", "mod", "hack", "cheat", "free download", "install now", "camera app"]
            _neg_in_keyword = any(neg in _k_clean for neg in _digital_negatives)

            _ad_corpus = f"{page_name} {landing or ''}".lower()
            for ad in page_ads:
                _ad_corpus += f" {ad.body or ''} {ad.title or ''}"

            # 1. Hard Block Digital/App Entities
            if not _neg_in_keyword and any(neg in _ad_corpus for neg in _digital_negatives):
                _write_status(job_id, {"status": "running", "progress": min(95, 35 + int(50 * processed / max(limit, 1))), "stage": f"Skipped {page_name} (Digital/App Entity)"})
                continue

            # 2. STRICT RELEVANCE CHECK
            _semantic_overlap = any(sig in _ad_corpus for sig in _signals)

            # 2b. [SEED: 2399] RESELLER/DISTRIBUTOR DOMAIN GUARD
            # If page_name contains a brand token but the landing domain does not,
            # the ad lands on a reseller/distributor (e.g. Avène -> beautycare-iq.com).
            if landing:
                from urllib.parse import urlparse as _urlparse_guard
                _domain_guard = _urlparse_guard(landing).netloc.lower()
                _name_tokens_guard = [t for t in re.split(r"[^a-z0-9]+", page_name.lower()) if len(t) > 3]
                # Strip TLDs and generic words from page_name tokens
                _name_tokens_guard = [t for t in _name_tokens_guard if t not in ("store", "shop", "official", "bath", "co")]
                _domain_matches_name = any(tok in _domain_guard for tok in _name_tokens_guard)
                if _name_tokens_guard and not _domain_matches_name:
                    _write_status(job_id, {"status": "running", "progress": min(95, 35 + int(50 * processed / max(limit, 1))), "stage": f"Skipped {page_name} (Reseller/Distributor domain: {_domain_guard})"})
                    continue
            
            # Define specific category markers that override generic "shop" intent
            # If the user searched for "skincare", only allow pages mentioning skincare/beauty terms.
            # Generic "shop/store" is NO LONGER sufficient alone.
            
            if not _semantic_overlap:
                # Allow ONLY if the page name/title explicitly matches the core keyword tokens
                # e.g., Keyword "skincare" -> Page Name must contain "skin" or "care"
                _core_tokens = [t for t in _k_words if len(t) > 3] # Use significant words only
                _name_match = any(t in page_name.lower() for t in _core_tokens)
                
                if not _name_match:
                     _write_status(job_id, {"status": "running", "progress": min(95, 35 + int(50 * processed / max(limit, 1))), "stage": f"Skipped {page_name} (Low Relevance: No Semantic Match)"})
                     continue


            page = Page(id=page_id, name=page_name, url=landing, ads=page_ads, first_seen=datetime.now(timezone.utc))
            _write_status(job_id, {"status": "running", "progress": min(95, 35 + int(50 * processed / max(limit, 1))), "stage": f"Auditing {page_name} ({processed + 1}/{limit}): L1 creative scan"})


            leaks = list(l1.scan(page))
            platform, conf, platform_evidence = "custom", 0.3, []
            html = None
            discovered_emails = []
            # [SEED:2399] Assigned only inside `if html:` but read unconditionally
            # in results.append — initialise to prevent UnboundLocalError.
            discovered_phones = []
            discovered_social = []
            is_invalid = landing and (not landing.startswith(("http://", "https://")) or "fbgeo" in landing)

            if landing and not is_invalid:
                try:
                    html = None
                    try:
                        from curl_cffi import requests as cffi_requests
                        cffi_resp = cffi_requests.get(landing, impersonate="chrome120", timeout=15)
                        if cffi_resp.status_code == 200 and "challenges.cloudflare.com" not in cffi_resp.text[:2000] and "<title>Just a moment..." not in cffi_resp.text[:2000]:
                            html = cffi_resp.text
                    except Exception: pass

                    if not html:
                        from ...cli import _fetch_html_resilient
                        html = _fetch_html_resilient(landing)

                    if html:
                        from urllib.parse import urlparse
                        domain_lower = urlparse(landing).netloc.lower()
                        if any(m in domain_lower for m in ["ulta.com", "amazon.", "walmart.", "target.", "ebay.", "etsy.com", "tiktok.com", "facebook.com", "instagram.com", "youtube.com"]):
                            platform, conf, platform_evidence = "custom", 0.99, [f"Major enterprise domain ({domain_lower}) - strategic audit applied"]
                        else:
                            platform, conf, platform_evidence = detector.detect(landing, html)

                        from ...shared.email_discovery import discover_emails_aggressively
                        
                        # Use the unified, multi-layered discovery module
                        discovered_emails = discover_emails_aggressively(landing, initial_html=html)
                        
                        # Phase 1: extract phones and social handles in the same pass
                        from ...shared.email_discovery import (
                            discover_phone_numbers_from_page,
                            discover_social_handles_from_page,
                        )
                        discovered_phones = discover_phone_numbers_from_page(html)
                        discovered_social = discover_social_handles_from_page(html)

                        # SMTP verification fallback if the aggressive discovery found nothing
                        if not discovered_emails:
                            try:
                                import dns.resolver, smtplib
                                mx_host = None
                                try:
                                    answers = dns.resolver.resolve(domain_lower, "MX")
                                    mx_host = str(sorted([(r.preference, str(r.exchange)) for r in answers])[0][1]).rstrip(".")
                                except Exception:
                                    mx_host = None
                                
                                if mx_host:
                                    verified = []
                                    for role in ["support@", "info@", "hello@", "contact@", "help@"]:
                                        cand = role + domain_lower
                                        try:
                                            with smtplib.SMTP(mx_host, 25, timeout=8) as smtp:
                                                smtp.helo("probe.adleakengine.com")
                                                smtp.mail("probe@adleakengine.com")
                                                code, _ = smtp.rcpt(cand)
                                                if code == 250:
                                                    verified.append(cand)
                                        except Exception:
                                            continue
                                    if not verified:
                                        # [SEED:2399] Never invent mailboxes. Unverified guesses
                                        # were published as discovered contacts.
                                        verified = []
                                    discovered_emails = verified[:3]
                            except ImportError:
                                pass
                        
                        _write_status(job_id, {"status": "running", "progress": min(95, 58 + int(50 * processed / max(limit, 1))), "stage": f"Auditing {page_name}: platform fingerprinted as {platform}"})

                except Exception:
                    pass

            os.makedirs("output/_evidence", exist_ok=True)
            snapshot_path = f"output/_evidence/{page_id}.json"
            evidence_mode = "live"
            use_snapshot = False
            if os.path.exists(snapshot_path):
                import time as _time
                if _time.time() - os.path.getmtime(snapshot_path) < 86400:
                    try:
                        with open(snapshot_path, "r", encoding="utf-8") as sf:
                            page.raw = json.load(sf)
                        # Reject poisoned snapshots (Cloudflare challenge, empty, WAF block)
                        _snap_html = (page.raw.get("html") or "").lower() if isinstance(page.raw, dict) else ""
                        _snap_poisoned = (
                            not _snap_html
                            or len(_snap_html) < 500
                            or "just a moment" in _snap_html
                            or "challenges.cloudflare.com" in _snap_html
                            or "cdn-cgi/challenge-platform" in _snap_html
                            or "datadome" in _snap_html
                        )
                        if _snap_poisoned:
                            logger.warning(f"Discarding poisoned snapshot for {page_name} (WAF/empty)")
                            try:
                                os.remove(snapshot_path)
                            except Exception:
                                pass
                        else:
                            use_snapshot = True
                            evidence_mode = "snapshot"
                    except Exception:
                        pass
            if not use_snapshot and landing and not is_invalid:
                try:
                    from ...leak_scan.telemetry_collector import TelemetryCollector
                    page.raw = TelemetryCollector().collect(landing)
                    if not html or any(waf in html for waf in ["challenges.cloudflare.com", "<title>Just a moment...", "cdn-cgi/challenge-platform", "DataDome", "Imperva"]):
                        page.raw["fetch_blocked"] = True
                    if html:
                        page.raw["html"] = html
                    with open(snapshot_path, "w", encoding="utf-8") as sf:
                        json.dump(page.raw, sf, default=str)
                    _write_status(job_id, {"status": "running", "progress": min(95, 45 + int(50 * processed / max(limit, 1))), "stage": f"Auditing {page_name}: L2/L3 telemetry captured (live)"})
                except Exception:
                    pass

            # [SEED: 2399] CROSS-SIGNAL PLATFORM UPGRADE (NICHE MODE PARITY)
            # Mirrors Branch 1 logic so niche-mode pages also benefit from
            # pixel+theme evidence when the fast fingerprint missed or under-scored.
            try:
                _raw_for_upgrade = page.raw if isinstance(page.raw, dict) else {}
                _nlog = {}
                if isinstance(_raw_for_upgrade.get("network_log"), dict):
                    _nlog = _raw_for_upgrade.get("network_log") or {}
                elif _raw_for_upgrade.get("detected_pixel_id") or _raw_for_upgrade.get("pixel_fired"):
                    _nlog = _raw_for_upgrade

                _detected_pixel_id = _nlog.get("detected_pixel_id")
                if _detected_pixel_id:
                    _html_for_upgrade = (
                        (_raw_for_upgrade.get("html") or "")
                        or (html or "")
                    )
                    _html_lower_upgrade = _html_for_upgrade.lower()
                    if "shopify.theme" in _html_lower_upgrade or "cdn.shopify.com" in _html_lower_upgrade:
                        _prev_platform, _prev_conf = platform, conf
                        # Do not downgrade an already-stronger classification.
                        if _prev_conf < 0.95 or _prev_platform != "shopify":
                            platform = "shopify"
                            conf = 0.95
                        if not any("Pixel + Theme" in str(e) for e in platform_evidence):
                            platform_evidence.append(
                                f"Pixel ID {_detected_pixel_id} + Shopify theme/CDN markers"
                            )
                        logger.info(
                            f"Upgraded platform confidence to Shopify (0.95) due to Pixel + Theme Signals. "
                            f"Pixel ID={_detected_pixel_id}; previous={_prev_platform}/{_prev_conf}."
                        )
                    else:
                        logger.debug(
                            f"Pixel ID {_detected_pixel_id} detected but no Shopify theme/CDN markers; "
                            f"keeping platform={platform} conf={conf}."
                        )
                elif _nlog.get("pixel_fired"):
                    logger.debug(
                        f"Pixel activity observed for {page_name} but no ID extracted; "
                        f"no platform upgrade applied."
                    )
            except Exception as _upgrade_err:
                logger.debug(f"Cross-signal platform upgrade skipped for {page_name}: {_upgrade_err}")

            # [SEED: 2399] CROSS-PLATFORM TIMEOUT GUARD FOR DEEP SCAN
            if page.raw:
                is_direct_local = bool(direct_url or page_id) # Always false here in Branch 2, but kept for safety
                def perform_deep_scan():
                    return l2.scan(page) + l3.scan(page)

                try:
                    if is_direct_local:
                        import concurrent.futures
                        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                            future = executor.submit(perform_deep_scan)
                            try:
                                leaks += future.result(timeout=20)
                            except concurrent.futures.TimeoutError:
                                future.cancel()
                                _write_status(job_id, {
                                    "status": "running",
                                    "progress": min(95, 75 + int(20 * processed / max(limit, 1))),
                                    "stage": f"Timeout: Skipping deep telemetry for {page_name}"
                                })
                    else:
                        leaks += perform_deep_scan()
                except Exception as e:
                    logger.error(f"Deep scan error for {page_name}: {e}")

            fixes = []
            for leak in leaks:
                try:
                    target_platform = {
                        "shopify": "shopify",
                        "woocommerce": "woocommerce",
                        "bigcommerce": "bigcommerce",
                        "nextjs": "nextjs",
                        "nuxtjs": "nextjs",
                        "nuxt": "nextjs",
                        "headless": "nextjs",
                        "sfcc": "custom",
                        "demandware": "custom",
                        "magento": "custom",
                        "hybris": "custom",
                        "commercetools": "custom",
                        "webflow": "custom",
                        "gatsby": "custom",
                    }.get(platform, "custom")
                    target_confidence = conf
                    fix_obj = forge.generate(
                        leak,
                        target_platform,
                        target_confidence,
                        context_keywords=[keyword],
                    )
                    fixes.append(fix_obj)
                except PlatformAmbiguousError:
                    fixes.append(forge.generate(leak, "custom", conf))
                except Exception:
                    pass

            financial_data = None
            try:
                from ...ingest.graph_financial import get_financial_data_for_page
                financial_data = get_financial_data_for_page(page_id)
            except Exception:
                pass
            if financial_data:
                page.raw = page.raw or {}
                page.raw["financial_data"] = financial_data

            competitor_data = None
            try:
                from ...intelligence.competitor import get_competitor_benchmark
                
                # [SEED: 2399] ENRICH COMPETITOR CONTEXT WITH TRACKING DATA
                # Extract architecture from the first L2 leak if available
                _prospect_arch = "UNKNOWN"
                for l in leaks:
                    if l.tier == "L2" and "tracking_architecture" in l.evidence:
                        _prospect_arch = l.evidence["tracking_architecture"]
                        break
                        
                competitor_data = get_competitor_benchmark(
                    page_id, 
                    niche=keyword, 
                    country=country, 
                    observed_ads=ads,
                    prospect_tracking_architecture=_prospect_arch # <--- NEW PARAM
                )
            except Exception:
                pass
            if competitor_data:
                page.raw = page.raw or {}
                page.raw["competitor_data"] = competitor_data

            page.platform = platform
            page.confidence = conf
            page.platform_evidence = platform_evidence
            pack = builder.build(page, leaks, fixes, financial_data=financial_data)

            try:
                _email_report = select_best_email(discovered_emails)
                _intent_report = classify_intent_from_page(page)
                try:
                    _conf_f = float(conf)
                except Exception:
                    _conf_f = 0.0

                _routing_note = ""
                if platform and platform != "custom" and _conf_f < 0.5:
                    _routing_note = (
                        f"Platform detected as {platform} with low confidence {_conf_f:.2f}. "
                        "Fixes were routed conservatively to avoid applying platform-specific code to an uncertain stack."
                    )
                elif platform == "custom" and _conf_f >= 0.5:
                    _routing_note = (
                        f"Platform classified as custom with confidence {_conf_f:.2f}. "
                        "Generic GTM/server-side fixes were used."
                    )

                _contact_lines = [
                    "",
                    "---",
                    "",
                    "## Outreach Contact Intelligence",
                ]
                if _email_report.get("email"):
                    _contact_lines.extend([
                        f"- **Best public contact email:** {_email_report.get('email')}",
                        f"- **Email tier:** {_email_report.get('tier') or 'none'}",
                        f"- **Email score:** {_email_report.get('score', 0)}",
                        f"- **Recommended use:** {_email_report.get('recommended_use') or 'none'}",
                    ])
                else:
                    _contact_lines.append("- **Best public contact email:** Not captured")

                if discovered_phones:
                    _contact_lines.append(f"- **Phone number(s):** {', '.join(discovered_phones[:3])}")

                if discovered_social:
                    _contact_lines.append("- **Social media handles:**")
                    for s in discovered_social[:5]:
                        _contact_lines.append(f"  - {s['platform'].title()}: {_redact_url(s['url'])}")

                _contact_lines.append(
                    f"- **Prospect intent:** {_intent_report.get('primary') or 'unknown'}"
                )
                _contact_lines.append("")
                _appendix = _contact_lines

                if _routing_note:
                    _appendix.extend([
                        "## Platform Routing Note",
                        _routing_note,
                        "",
                    ])

                if isinstance(competitor_data, dict) and competitor_data.get("relevance"):
                    rel = competitor_data.get("relevance") or {}
                    _appendix.extend([
                        "## Competitor Relevance Guard",
                        f"- **Prospect intent used:** {rel.get('prospect_intent') or 'unknown'}",
                        f"- **Relevant competitors used:** {len(competitor_data.get('competitors', []) or [])}",
                        f"- **Filtered low-value competitors:** {rel.get('filtered_count', 0)}",
                    ])
                    reasons = rel.get("reasons") or []
                    if reasons:
                        _appendix.append("- **Filter reasons:**")
                        for r in reasons[:5]:
                            _appendix.append(f"  - {r}")
                    _appendix.append("")

                with open(f"output/{job_id}/{page_id}/teardown.md", "a", encoding="utf-8") as _tf:
                    _tf.write("\n".join(_appendix))
            except Exception:
                pass

            if competitor_data:
                try:
                    teardown_path = f"output/{job_id}/{page_id}/teardown.md"
                    if os.path.exists(teardown_path):
                        metrics = competitor_data.get("metrics", {}) if isinstance(competitor_data, dict) else {}
                        coverage = competitor_data.get("coverage", {}) if isinstance(competitor_data, dict) else {}
                        competitors = competitor_data.get("competitors", []) if isinstance(competitor_data, dict) else []

                        prospect_count = metrics.get("prospect_ad_count")
                        avg_count = metrics.get("avg_competitor_ads")
                        gap_count = metrics.get("gap")

                        comp_lines = []
                        for c in competitors[:3]:
                            name = c.get("page_name", "Unknown")
                            count = c.get("active_ad_count", 0)
                            media = ", ".join(c.get("media_types", []) or ["unknown"])
                            _p = c.get("profile") or {}
                            _bits = [f"{count} active observed ads", f"media: {media}"]
                            if c.get("creative_strategy"): _bits.append(f"strategy: {c['creative_strategy']}")
                            if _p.get("dominant_hook"): _bits.append(f"hook: {_p['dominant_hook']}")
                            if _p.get("run_days_max") is not None: _bits.append(f"longest-running: {_p['run_days_max']}d")
                            _w = (_p.get("longevity_tiers") or {}).get("winner_60d_plus") or 0
                            if _w: _bits.append(f"{_w} ad(s) at 60d+")
                            if _p.get("distinct_concepts"): _bits.append(f"{_p['distinct_concepts']} distinct concept(s)")
                            if _p.get("funnel_bias"): _bits.append(f"funnel: {_p['funnel_bias']}")
                            _d = _p.get("destination_mix") or {}
                            if _d: _bits.append("destination: " + max(_d, key=_d.get))
                            if _p.get("social_proof_ads"): _bits.append(f"social proof in {_p['social_proof_ads']} ad(s)")
                            if _p.get("offer_ads"): _bits.append(f"offer in {_p['offer_ads']} ad(s)")
                            comp_lines.append(f"- **{name}**: " + " | ".join(_bits))

                        competitor_md = [
                            "",
                            "---",
                            "",
                            "## Competitor Intelligence (Observed Meta Ad Library Pool)",
                            f"- **Niche queried:** {metrics.get('niche', keyword)}",
                            f"- **Country:** {metrics.get('country', country)}",
                            f"- **Prospect active observed ads:** {prospect_count if prospect_count is not None else 'n/a'}",
                            f"- **Top observed competitor average:** {avg_count if avg_count is not None else 'n/a'}",
                            f"- **Observed gap vs top competitors:** {gap_count if gap_count is not None else 'n/a'}",
                            f"- **Coverage:** {coverage.get('observed_ads', len(ads))} ads across {coverage.get('observed_pages', 'n/a')} advertiser pages in this audit pool.",
                            "",
                            "### Top observed competitors in this pool",
                        ]

                        if comp_lines:
                            competitor_md.extend(comp_lines)
                        else:
                            competitor_md.append("- No competing advertiser pages were observed in the current audit pool.")

                        competitor_md.extend([
                            "",
                            "*Note: This benchmark is evidence-based from the live Ad Library pool captured during this audit. It is not a claim of total global ad count unless authenticated Meta API data is connected.*",
                            "",
                        ])

                        _edge = metrics.get("edge_deltas") or []
                        if _edge:
                            competitor_md.extend(["", "### What these peers do differently (observed)"] + [f"- {e}" for e in _edge])
                        _pp = metrics.get("prospect_profile") or {}
                        if _pp:
                            _pb = [f"ads observed: {_pp.get('ads_observed', 0)}"]
                            if _pp.get("dominant_hook"): _pb.append(f"dominant hook: {_pp['dominant_hook']}")
                            if _pp.get("video_share_pct") is not None: _pb.append(f"video share: {_pp['video_share_pct']}%")
                            if _pp.get("run_days_max") is not None: _pb.append(f"longest-running: {_pp['run_days_max']}d")
                            competitor_md.extend(["", "### Your observed creative profile", "- " + " | ".join(_pb)])
                        competitor_md.extend(["", "*Longevity and variant counts are delivery proxies, not proof of profitability. Every figure above is observed in the sampled public Ad Library pool.*", ""])
                        with open(teardown_path, "a", encoding="utf-8") as _cf:
                            _cf.write("\n".join(competitor_md))
                except Exception:
                    pass

            _write_status(job_id, {"status": "running", "progress": min(95, 75 + int(20 * processed / max(limit, 1))), "stage": f"Auditing {page_name}: forging {platform} fixes & teardown"})

            _email_report = select_best_email(discovered_emails)
            results.append({
                "page_id": page_id,
                "page_name": page_name,
                "platform": platform,
                "confidence": conf,
                "leak_count": len(leaks),
                "estimated_recovery": pack.estimated_recovery,
                "financial_source": ("meta_graph_api" if financial_data else ("unquantified" if str(pack.estimated_recovery).startswith("unquantified") else "benchmark_estimated")),
                "teardown_path": f"output/{job_id}/{page_id}/teardown.md",
                "evidence_mode": evidence_mode,
                "platform_evidence": platform_evidence,
                "discovered_emails": discovered_emails,
                "contact_email": _email_report.get("email"),
                "email_tier": _email_report.get("tier"),
                "email_score": _email_report.get("score"),
                "email_reason": _email_report.get("reason"),
                "email_recommended_use": _email_report.get("recommended_use"),
                "discovered_phones": discovered_phones,
                "discovered_social": discovered_social,
                "contact_method_priority": (
                    "email" if _email_report.get("email")
                    else "phone" if discovered_phones
                    else "social" if discovered_social
                    else "none"
                ),
                "competitor_benchmark": competitor_data is not None,
                # [FIX R10] Add missing evidence path for parity with Direct Mode
                "evidence_path": f"output/{job_id}/{page_id}/evidence.json"
            })
            processed += 1

        with open(f"output/{job_id}/status.json", "w") as f:
            json.dump({"status": "completed", "results": results}, f)

    except Exception as e:
        _fail_job(job_id, e, stage="run_scan_pipeline")
        raise

@router.post("/scan/trigger")
async def trigger_scan(request: ScanRequest) -> dict:
    job_id = str(uuid.uuid4())
    os.makedirs(f"output/{job_id}", exist_ok=True)
    status_file = f"output/{job_id}/status.json"

    with open(status_file, "w", encoding="utf-8") as f:
        json.dump({"status": "pending", "progress": 0}, f)

    try:
        logger.info(
            f"[DISPATCH] Queuing scan job {job_id}",
            extra={"stage": "dispatch", "action": "trigger", "job_id": job_id},
        )

        task_result = run_scan_pipeline_task.delay(
            job_id,
            request.keyword,
            request.country,
            request.limit,
            request.direct_url,
            request.page_id,
        )
        celery_task_id = str(getattr(task_result, "id", ""))

        with open(status_file, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "status": "queued",
                    "progress": 5,
                    "job_id": job_id,
                    "celery_task_id": celery_task_id,
                },
                f,
            )

        logger.info(
            f"[DISPATCH] Job {job_id} queued as Celery task {celery_task_id}",
            extra={"stage": "dispatch", "action": "queued", "job_id": job_id},
        )

        return {
            "status": "accepted",
            "job_id": job_id,
            "celery_task_id": celery_task_id,
            "message": "Scan initiated",
        }

    except Exception as e:
        import traceback

        error_payload = {
            "status": "error",
            "job_id": job_id,
            "message": f"Dispatch failure: {e}",
            "exception_type": type(e).__name__,
            "stage": "dispatch",
            "traceback": traceback.format_exc(),
        }

        with open(status_file, "w", encoding="utf-8") as f:
            json.dump(error_payload, f)

        logger.error(
            f"[DISPATCH] Failed to queue job {job_id}: {e}",
            exc_info=True,
            extra={"stage": "dispatch", "action": "failed", "job_id": job_id},
        )

        return {
            "status": "error",
            "job_id": job_id,
            "message": error_payload["message"],
        }

@router.get("/jobs")
def list_jobs() -> dict:
    """[SEED: 2399] Scan history: recent jobs with status + results summaries."""
    base = Path("output")
    jobs = []
    if base.exists():
        for d in sorted(base.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if d.is_dir() and d.name != "_evidence":
                sf = d / "status.json"
                if sf.exists():
                    try:
                        with open(sf, "r", encoding="utf-8") as f:
                            st = json.load(f)
                        jobs.append({
                            "job_id": d.name,
                            "status": st.get("status", "unknown"),
                            "pages": len(st.get("results", [])),
                            "results": st.get("results", []),
                        })
                    except Exception:
                        continue
            if len(jobs) >= 20:
                break
    return {"status": "ok", "jobs": jobs}

@router.get("/scan/status/{job_id}")
def get_scan_status(job_id: str) -> dict:
    status_file = Path(f"output/{job_id}/status.json")
    if status_file.exists():
        try:
            with open(status_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, ValueError):
            # [SEED: 2399] Fallback for race condition while file is being written
            return {"status": "running", "progress": 0, "stage": "Processing scan data..."}
    return {"status": "not_found"}

@router.get("/report/{job_id}/{page_id}/pdf")
async def get_report_pdf(job_id: str, page_id: str):
    """[SEED: 2399] Bulletproof Server-Side PDF (Bypasses Windows Async Crash)."""
    import re as _re_pdf
    import io
    import asyncio
    import concurrent.futures
    from pathlib import Path
    from fastapi.responses import StreamingResponse

    if not _re_pdf.fullmatch(r"[0-9a-zA-Z\-]+", job_id) or not _re_pdf.fullmatch(r"[0-9a-zA-Z\-]+", page_id):
        return {"status": "error", "detail": "Invalid identifiers."}

    md_path = Path(f"output/{job_id}/{page_id}/teardown.md")
    if not md_path.exists(): return {"status": "error", "detail": "Report not found."}

    def _generate_pdf_sync(md_path_str: str) -> bytes:
        from playwright.sync_api import sync_playwright
        import markdown as _md_pdf
        html_body = _md_pdf.markdown(Path(md_path_str).read_text(encoding="utf-8"), extensions=["tables", "fenced_code"])
        css = "body{font-family:sans-serif;max-width:800px;margin:0 auto;padding:40px;color:#111}pre{background:#0f172a;color:#e2e8f0;padding:14px;border-radius:8px;overflow-x:auto}h1,h2,h3{color:#0f172a}"
        full_html = f"<!DOCTYPE html><html><head><style>{css}</style></head><body>{html_body}</body></html>"
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.set_content(full_html)
            pdf_bytes = page.pdf(format="A4", print_background=True)
            browser.close()
        return pdf_bytes

    # Bypass Windows ProactorEventLoop Playwright Crash via ThreadPool
    loop = asyncio.get_running_loop()
    with concurrent.futures.ThreadPoolExecutor() as pool:
        pdf_bytes = await loop.run_in_executor(pool, _generate_pdf_sync, str(md_path))

    return StreamingResponse(io.BytesIO(pdf_bytes), media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={page_id}_audit.pdf"})


@router.get("/report/{job_id}/{page_id}")
def get_report(job_id: str, page_id: str) -> dict:
    """Read the existing on-disk teardown and outreach message for a scanned page."""
    import re as _re
    if not _re.fullmatch(r"[0-9a-zA-Z\-]+", job_id) or not _re.fullmatch(r"[0-9a-zA-Z\-]+", page_id):
        return {"status": "error", "detail": "Invalid identifiers."}
    base = Path("output") / job_id / page_id
    teardown = base / "teardown.md"
    message = base / "message.txt"
    if not teardown.exists():
        return {"status": "error", "detail": "Report not found for this scan."}
    return {
        "status": "ok",
        "teardown": teardown.read_text(encoding="utf-8"),
        "message": message.read_text(encoding="utf-8") if message.exists() else "",
    }

@router.post("/outreach/send")
async def send_outreach(request: dict) -> dict:
    from ...outreach.dispatcher import send_outreach_email
    result = await send_outreach_email(
        to_email=request.get("email", "prospect@example.com"),
        subject=request.get("subject", "Ad Audit"),
        message_text=request.get("message_text", "")
    )
    return result

@router.get("/scan/stream/{job_id}")
async def stream_scan_status(job_id: str):
    """[SEED: 2399] File-based SSE endpoint matching get_scan_status logic."""
    async def event_generator():
        import asyncio, json
        from pathlib import Path
        status_file = Path(f"output/{job_id}/status.json")

        while True:
            if status_file.exists():
                try:
                    with open(status_file, "r", encoding="utf-8") as f:
                        job = json.load(f)
                    yield f"data: {json.dumps(job)}\n\n"
                    if job.get("status") in ["completed", "error", "completed_with_insight"]:
                        break
                except (json.JSONDecodeError, ValueError):
                    yield 'data: {"status": "running", "progress": 0, "stage": "Processing scan data..."}\n\n'
            else:
                yield 'data: {"status": "not_found"}\n\n'
                break
            await asyncio.sleep(2)

    from fastapi.responses import StreamingResponse
    return StreamingResponse(event_generator(), media_type="text/event-stream")