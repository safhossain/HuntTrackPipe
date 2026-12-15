"""Subrole_Categories vocabulary: the preferred labels and the aliases that fold into them.

Subroles stay free-form (any label is accepted and stored); this list only steers
the extraction LLM and folds known synonyms. ``normalize_subroles`` is applied to
extracted values and by ``scripts/one_time/migrate_subroles.py`` to old rows.
Labels never contain commas: the column stores them joined with ", ".
"""
from __future__ import annotations

from collections.abc import Iterable

SUBROLE_CATEGORIES: tuple[str, ...] = (
    # Software areas
    "Frontend",
    "Backend",
    "Full-stack",
    "Mobile",
    "APIs",
    "Integrations",
    "Developer Tools",
    "Automation",
    "Web Scraping",
    # Operations and infrastructure
    "DevOps",
    "CI/CD",
    "SRE",
    "Application Support",
    "Cloud",
    "AWS",
    "Azure",
    "Infrastructure as Code",
    "Docker / Kubernetes",
    "Systems Administration",
    "Networking",
    "IT Support",
    "Technical Support",
    # Security, quality, hardware
    "Security",
    "Penetration Testing",
    "QA / Test Automation",
    "Embedded",
    "IoT",
    "Industrial Automation",
    "Game Engines / Graphics",
    # Data
    "Data Engineering",
    "Kafka",
    "SQL",
    "Data Analytics",
    "Business Intelligence",
    "Data Governance",
    "Research",
    # AI
    "Machine Learning",
    "Generative AI",
    "AI Agents",
    "RAG",
    "NLP",
    "Computer Vision",
    # Enterprise platforms
    "Salesforce",
    "ServiceNow",
    "Power Platform",
    # Languages and frameworks
    "Python",
    "Java",
    "JavaScript",
    "TypeScript",
    "C#/.NET",
    "C++",
    "Go",
    "Kotlin",
    "React",
    "Angular",
    "Vue",
    "Node.js",
    "Spring Boot",
    # Business-facing
    "Business Analysis",
    "Solutions Engineering",
)

# alias (any case) -> preferred label, or None to drop a label that says nothing
# about the role (e.g. "Software Development"). Built from the labels in use.
SUBROLE_ALIASES: dict[str, str | None] = {
    # Software areas
    "front-end": "Frontend", "front end": "Frontend", "front-end development": "Frontend",
    "ui development": "Frontend", "web ui": "Frontend", "html/css": "Frontend", "cms": "Frontend",
    "webflow": "Frontend",
    "back-end": "Backend", "back end": "Backend", "backend development": "Backend", "backend services": "Backend",
    "server-side software": "Backend", "microservices": "Backend",
    "full stack": "Full-stack", "fullstack": "Full-stack", "full-stack development": "Full-stack",
    "full-stack engineering": "Full-stack", "full-stack web development": "Full-stack",
    "web applications": "Full-stack",
    "mobile app development": "Mobile", "android": "Mobile", "ios": "Mobile", "react native": "Mobile",
    "rest apis": "APIs", "restful apis": "APIs", "rest api": "APIs", "back-end apis": "APIs", "graphql": "APIs",
    "api integrations": "Integrations", "rest api integration": "Integrations", "systems integration": "Integrations",
    "cloud integration": "Integrations", "marketing apis": "Integrations",
    "developer tooling": "Developer Tools", "developer_tooling": "Developer Tools",
    "internal developer tools": "Developer Tools",
    "workflow automation": "Automation", "gtm engineering": "Automation",
    "browser automation": "Web Scraping",
    # Operations and infrastructure
    "site reliability engineering": "SRE", "production support": "Application Support",
    "l3 application support": "Application Support", "service operations": "Application Support",
    "systems support": "Application Support",
    "github actions": "CI/CD",
    "cloud engineering": "Cloud", "cloud computing": "Cloud", "cloud architecture": "Cloud",
    "cloud deployment": "Cloud", "infrastructure": "Cloud",
    "aws lambda": "AWS", "azure functions": "Azure", "azure ai": "Azure",
    "terraform": "Infrastructure as Code", "ansible": "Infrastructure as Code", "iac": "Infrastructure as Code",
    "docker": "Docker / Kubernetes", "kubernetes": "Docker / Kubernetes",
    "linux": "Systems Administration", "unix/linux shell scripting": "Systems Administration",
    "windows server": "Systems Administration", "active directory": "Systems Administration",
    "network engineering": "Networking", "computer networking": "Networking",
    "it service support": "IT Support", "device deployment": "IT Support", "help desk": "IT Support",
    "mobile device management": "IT Support",
    "customer support": "Technical Support",
    # Security, quality, hardware
    "security operations": "Security", "cryptography": "Security", "cybersecurity": "Security",
    "red team": "Penetration Testing",
    "test automation": "QA / Test Automation", "quality engineering": "QA / Test Automation",
    "hardware testing": "QA / Test Automation", "qa": "QA / Test Automation",
    "arduino": "Embedded", "safety-critical software": "Embedded", "railway signaling": "Embedded",
    "automation software": "Industrial Automation", "data acquisition": "Industrial Automation",
    "mechatronics": "Industrial Automation", "plc": "Industrial Automation",
    "engine": "Game Engines / Graphics", "graphics": "Game Engines / Graphics",
    # Data
    "etl": "Data Engineering", "etl pipelines": "Data Engineering",
    "data modernization and migration": "Data Engineering", "bioinformatics": "Data Engineering",
    "apache kafka": "Kafka",
    "mysql": "SQL", "postgresql": "SQL", "clickhouse": "SQL",
    "statistical analysis": "Data Analytics", "sales analytics": "Data Analytics",
    "power bi": "Business Intelligence", "tableau": "Business Intelligence",
    "data visualization": "Business Intelligence",
    "quantitative and qualitative research": "Research", "survey research": "Research",
    "market research": "Research",
    # AI
    "ai/ml": "Machine Learning", "ai": "Machine Learning", "artificial intelligence": "Machine Learning",
    "machine learning platform": "Machine Learning", "pytorch": "Machine Learning",
    "ai model evaluation": "Machine Learning", "ai & data": "Machine Learning",
    "large language models": "Generative AI", "llm": "Generative AI", "llms": "Generative AI",
    "ai-enabled delivery": "Generative AI",
    "llm agents": "AI Agents", "agentic ai": "AI Agents",
    "ai/agentic workflows": "AI Agents", "ai workflows": "AI Agents", "langchain": "AI Agents",
    "natural language processing": "NLP",
    # Enterprise platforms
    "salesforce marketing cloud": "Salesforce", "journey builder": "Salesforce", "ampscript": "Salesforce",
    "agentforce": "Salesforce", "microsoft copilot studio": "Power Platform",
    # Languages and frameworks
    "core java 8": "Java", "java/scala": "Java",
    "c#": "C#/.NET", ".net": "C#/.NET", ".net/c#": "C#/.NET", "c# (.net core)": "C#/.NET", "wpf": "C#/.NET",
    "reactjs": "React", "next.js": "React",
    "vue.js": "Vue",
    "nest": "Node.js", "nestjs": "Node.js",
    "java/spring": "Spring Boot", "java spring boot": "Spring Boot", "spring framework": "Spring Boot",
    "hibernate/jpa": "Spring Boot",
    "fastapi": "Python", "django": "Python",
    # Business-facing
    "systems analysis": "Business Analysis",
    "customer success": "Solutions Engineering",
    # Too generic or one-off: dropped
    "software development": None, "software engineering": None, "applications development": None,
    "platform development": None, "saas": None, "education": None, "strategy": None, "operations": None,
    "project management": None, "trust and safety": None, "rail operations planning": None,
    "counterparty credit risk applications": None, "financial data science": None,
}

_CANONICAL = {label.casefold(): label for label in SUBROLE_CATEGORIES}


def normalize_subrole(label: str) -> str | None:
    """Preferred label for ``label``; unknown labels are kept as written (trimmed)."""
    cleaned = " ".join(str(label).split()).strip(" ,")
    if not cleaned:
        return None
    key = cleaned.casefold()
    if key in _CANONICAL:
        return _CANONICAL[key]
    if key in SUBROLE_ALIASES:
        return SUBROLE_ALIASES[key]
    return cleaned


def normalize_subroles(labels: Iterable[str], limit: int | None = None) -> list[str]:
    """Fold aliases, drop empties and duplicates (first wins), keep order, cap at ``limit``."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in labels:
        if raw is None:
            continue
        label = normalize_subrole(raw)
        if label and label.casefold() not in seen:
            seen.add(label.casefold())
            out.append(label)
    return out[:limit] if limit is not None else out


def split_subroles(cell: str | None) -> list[str]:
    """Split a stored ``Subrole_Categories`` cell ("A, B, C")."""
    return [part.strip() for part in str(cell or "").split(",") if part.strip()]
