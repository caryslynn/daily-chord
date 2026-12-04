"""All the knobs in one place. Most can be overridden with environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "news.db"

REFRESH_MINUTES = int(os.getenv("TECHNEWS_REFRESH_MINUTES", "20"))
MAX_AGE_DAYS = int(os.getenv("TECHNEWS_MAX_AGE_DAYS", "14"))  # older articles get pruned
RESEARCH_MAX_AGE_DAYS = 30
# Public website only: address of the refresh relay (worker/) that lets the Refresh button start
# a full rescan. Set as a GitHub Actions variable; empty means "just check for a newer edition".
REFRESH_RELAY_URL = os.getenv("REFRESH_RELAY_URL", "").rstrip("/")  # research labs post less often, so the Cyber research tab looks back further

# --- AI enrichment -----------------------------------------------------------
# "auto" = use Claude if credentials are found, otherwise fall back to rules.
AI_MODE = os.getenv("TECHNEWS_AI", "auto")            # auto | off
CLAUDE_MODEL = os.getenv("TECHNEWS_MODEL", "claude-opus-5-5")
AI_MAX_PER_REFRESH = int(os.getenv("TECHNEWS_AI_MAX", "40"))  # cost guardrail
AI_BATCH_SIZE = 20

# --- Card categories (shared by the rules engine and Claude) -----------------
CATEGORIES = [
    "Outage",
    "Vulnerability",
    "Breach / Attack",
    "AI Security",
    "AI & Models",
    "Policy & Legal",
    "Corporate & Leadership",   # exec controversies, departures, board fights, layoffs
    "Business",
    "Product",
    "Other",
]

# --- Importance (1-5): how urgent / impactful ---------------------------------
# Shown in the ranking key AND sent to Claude as its scoring rubric, so both agree.
IMPORTANCE_SCALE = {
    5: ("Act today", "Actively exploited vulnerability, breach at a major vendor or AI lab, or a critical AI-security issue."),
    4: ("Know today", "Major AI or security launch, policy change, or a serious flaw in widely used software."),
    3: ("Worth a skim", "Notable industry news that touches security or the big players."),
    2: ("Background", "General tech news with little security or AI angle."),
    1: ("Noise", "Not relevant to security or AI."),
}

# Musical dynamics shown next to each importance level (just for fun).
DYNAMICS = {5: "ff · fortissimo", 4: "f · forte", 3: "mf · mezzo-forte", 2: "p · piano", 1: "pp · pianissimo"}

# --- Relevance (0-100): how close a story is to THIS team's focus ------------
# Relevance deliberately ignores the topic label (importance already uses it), so the two
# sorts answer different questions. It looks for the team's focus in the story text.
RELEVANCE_FOCUS = {
    "AI": (20, r"\b(AI|LLMs?|GenAI|agent\w*|agentic|models?|Copilot|ChatGPT|Claude|Gemini|Grok|Llama|MCP|chatbots?|machine learning)\b"),
    "Security": (20, r"\b(vulnerab\w*|exploit\w*|attack\w*|malware|breach\w*|phishing|CVE-\d+|ransomware|hack\w*|zero-day|backdoor\w*|threat actors?)\b"),
    "AI threats": (25, r"\b(prompt injection|jailbreak\w*|model (theft|poisoning)|data poisoning|deepfake\w*|AI-(powered|assisted|driven) (attack|malware|phishing)\w*|"
                       r"(malicious|rogue|compromised) (AI )?agents?|AI (security|safety|red team\w*))\b"),
}
RELEVANCE_BOTH_BONUS = 10                  # mentions both AI and security
RELEVANCE_COMPANY_POINTS = (15, 5, 25)     # first watchlist company, each extra one, cap
RELEVANCE_SOURCE_POINTS = {"gov": 5, "research": 5}
RELEVANCE_COVERAGE_POINTS = (5, 10)        # per extra independent source, cap
RELEVANCE_SEARCH_POINTS = 10               # search term appears in the headline

# --- Source profiles: used by the accuracy & bias check ----------------------
# type: gov | newsroom | mainstream | research | vendor | aggregator
# company: set when the source belongs to a watchlist company (self-interest check)
# note: one human sentence on who they are and what to keep in mind
SOURCE_PROFILES = {
    "Hacker News": ("aggregator", None, "A link-sharing community. The headline is whatever the poster wrote, so check the actual article."),
    "Ars Technica": ("newsroom", None, "A long-running tech newsroom that knows its technical stuff."),
    "The Verge": ("newsroom", None, "Great on gadgets and big-tech business, lighter on security detail."),
    "TechCrunch": ("newsroom", None, "Startup and funding news, often built from company announcements."),
    "BleepingComputer": ("newsroom", None, "A security newsroom that's usually first and careful with technical detail."),
    "The Hacker News": ("newsroom", None, "Fast security news that often summarizes someone else's research."),
    "Krebs on Security": ("newsroom", None, "An independent investigative reporter with a strong track record."),
    "Dark Reading": ("newsroom", None, "A security trade publication written for industry pros."),
    "The Register Security": ("newsroom", None, "Solid tech reporting with famously cheeky headlines."),
    "Microsoft Security Blog": ("vendor", "Microsoft", "Microsoft's own blog. Accurate on facts, but it's there to make Microsoft look good."),
    "Google Security Blog": ("vendor", "Google", "Google's own blog. Accurate on facts, but it's there to make Google look good."),
    "AWS Security Blog": ("vendor", "Amazon", "Amazon's own blog. Mostly how-tos and product news for AWS."),
    "OpenAI News": ("vendor", "OpenAI", "OpenAI's own announcements, written to present OpenAI in the best light."),
    "NVIDIA Blog": ("vendor", "NVIDIA", "NVIDIA's own blog, mostly product and partnership news."),
    "Unit 42 (Palo Alto)": ("research", "Palo Alto Networks", "Palo Alto's threat researchers. Usually solid work, though they also sell protection against what they find."),
    "Cisco Talos": ("research", "Cisco", "Cisco's threat researchers. Usually solid work, though they also sell protection against what they find."),
    "CISA Advisories": ("gov", None, "The US government's cyber defense agency. As official as it gets."),
    "CNBC Tech": ("newsroom", None, "Business TV's tech desk. Good on money and markets, less on technical detail."),
    # Mainstream outlets. Political lean is how media-bias raters commonly describe them; check
    # allsides.com or adfontesmedia.com for current ratings.
    "CNN": ("mainstream", None, "Big national newsroom, fast on breaking news. Commonly rated as leaning left."),
    "New York Times": ("mainstream", None, "Deep reporting and strong tech coverage, often paywalled. Commonly rated as leaning left."),
    "Fox News": ("mainstream", None, "Big national newsroom with a large audience. Commonly rated as leaning right."),
    "ABC News": ("mainstream", None, "Broadcast network newsroom, good at explaining things for a general audience. Commonly rated as leaning slightly left."),
    "CBS News": ("mainstream", None, "Broadcast network newsroom, good at explaining things for a general audience. Commonly rated as leaning slightly left."),
    "NBC News": ("mainstream", None, "Broadcast network newsroom with solid tech and investigative desks. Commonly rated as leaning slightly left."),
    "Washington Post": ("mainstream", None, "Strong on tech policy and Washington, often paywalled. Commonly rated as leaning left."),
    "BBC News": ("mainstream", None, "UK public broadcaster with a global view. Commonly rated as close to center."),
    "The Guardian": ("mainstream", None, "UK newsroom with strong tech-accountability reporting. Commonly rated as leaning left."),
    "NPR": ("mainstream", None, "US public radio, calm explainer style. Commonly rated as leaning slightly left."),
    "Bloomberg": ("mainstream", None, "Business and markets newsroom, great on money, often paywalled. Commonly rated as close to center."),
    "SecurityWeek": ("newsroom", None, "A security trade newsroom with steady, no-drama coverage."),
    "Breaking Defense": ("newsroom", None, "Defense and national-security reporters. Strong on Pentagon and NSA policy, lighter on tech detail."),
    "CyberScoop": ("newsroom", None, "Cyber policy reporters who cover Washington, agencies and the people behind the rules."),
    "The Record": ("newsroom", None, "Recorded Future's newsroom. Editorially independent, strong on nation-state and policy stories."),
    # Research labs (Cyber research tab). All of them also sell security products.
    "CrowdStrike Blog": ("research", "CrowdStrike", "CrowdStrike's threat researchers and product team. Strong on adversary tracking, and they sell endpoint and identity protection."),
    "Wiz Research": ("research", "Wiz", "Cloud security researchers (Wiz is part of Google). Excellent on cloud and AI-infrastructure flaws; they sell cloud security."),
    "Google Threat Intelligence": ("research", "Google", "Mandiant and Google's threat intel team. Deep nation-state and incident-response work; Google sells security services."),
    "Microsoft Threat Intelligence": ("research", "Microsoft", "Microsoft's threat hunters. Huge visibility across Windows and cloud; Microsoft sells the defenses."),
    "Check Point Research": ("research", "Check Point", "Check Point's research arm. Prolific on malware and weekly threat roundups; they sell network and cloud security."),
    "SentinelLabs": ("research", "SentinelOne", "SentinelOne's research team. Strong on nation-state and AI-related threats; they sell endpoint protection."),
    "Kaspersky Securelist": ("research", "Kaspersky", "Kaspersky's researchers. Top-tier malware analysis; note the company is banned from US government use."),
    "ESET Research": ("research", "ESET", "ESET's WeLiveSecurity blog. Solid malware research mixed with consumer safety tips."),
    "Huntress": ("research", "Huntress", "Researchers focused on small and mid-size businesses; good real-world incident write-ups."),
    "Rapid7": ("research", "Rapid7", "Vulnerability and exposure researchers; they sell vulnerability management and detection."),
    "Trail of Bits": ("research", None, "An independent security research and audit firm. Deep technical work on cryptography, AI and blockchain."),
    "Google Project Zero": ("research", "Google", "Google's elite bug-hunting team. Finds zero-days in everyone's software, including Google's own."),
    "Proofpoint": ("research", "Proofpoint", "Email and phishing threat researchers; they sell email security."),
    "CISA KEV": ("gov", None, "CISA's list of flaws confirmed to be under attack right now. As official as it gets."),
}

# --- Real-world impact --------------------------------------------------------
# Stock tickers for watchlist companies (None = privately held).
TICKERS = {
    "Microsoft": "MSFT", "Google": "GOOGL", "Apple": "AAPL", "Amazon": "AMZN", "Meta": "META",
    "NVIDIA": "NVDA", "CrowdStrike": "CRWD", "Palo Alto Networks": "PANW", "Cisco": "CSCO",
    "Fortinet": "FTNT", "Okta": "OKTA", "Cloudflare": "NET",
    "OpenAI": None, "Anthropic": None, "xAI": None,
}

# Peer groups: used to tell a sector-wide move from a company-specific one.
PEER_GROUPS = {
    "cybersecurity": ["CrowdStrike", "Palo Alto Networks", "Fortinet", "Okta", "Cloudflare", "Cisco"],
    "big tech": ["Microsoft", "Google", "Apple", "Amazon", "Meta", "NVIDIA"],
}
MARKET_BENCHMARK = ("S&P 500", "^GSPC")

# Who a story matters to. A story matches an audience if its topic is listed,
# or its text matches the keyword pattern.
AUDIENCES = {
    "Security teams": {
        "icon": "🛡️", "topics": ["Vulnerability", "Breach / Attack", "AI Security"],
        "keywords": r"\b(patch|CVE|exploit|phishing|ransomware|malware|zero-day)\b",
        "why": "Things to patch, threats to hunt for, attacker techniques to know.",
    },
    "AI builders": {
        "icon": "🤖", "topics": ["AI Security", "AI & Models"],
        "keywords": r"\b(agent\w*|LLM|prompt injection|model|Copilot|ChatGPT|Claude|Gemini)\b",
        "why": "Risks and changes for anyone building or deploying AI tools.",
    },
    "IT admins": {
        "icon": "🖥️", "topics": ["Vulnerability", "Outage"],
        "keywords": r"\b(Windows|Microsoft 365|Azure|AWS|Entra|Okta|Chrome|Android|iOS|macOS|update)\b",
        "why": "Updates and configuration changes for systems they run.",
    },
    "Leadership & legal": {
        "icon": "⚖️", "topics": ["Policy & Legal", "Corporate & Leadership"],
        "keywords": r"\b(regulat\w*|law|lawsuit|fine[sd]?|SEC|FTC|EU|compliance|disclos\w*|ban\w*)\b",
        "why": "Rules, lawsuits, and disclosure duties that change how the business operates.",
    },
    "Investors": {
        "icon": "📈", "topics": ["Business", "Corporate & Leadership"],
        "keywords": r"\b(acqui\w*|funding|IPO|earnings|valuation|stock|shares|layoffs?|revenue)\b",
        "why": "Deals, earnings, and events that can move a company's value.",
    },
    "Everyday users": {
        "icon": "👥", "topics": ["Outage"],
        "keywords": r"\b(iPhone|Android|WhatsApp|Instagram|Facebook|Gmail|password|scam|account|privacy|consumers?)\b",
        "why": "Things that affect people's own phones, accounts, and privacy.",
    },
}

# --- Watchlist: the "big players" -------------------------------------------
# Name -> aliases matched (whole-word, case-insensitive) in titles and summaries.
WATCHLIST = {
    "Microsoft": ["Microsoft", "Azure", "Copilot", "Windows", "Entra", "Satya Nadella", "Nadella"],
    "Google": ["Google", "Alphabet", "Gemini", "DeepMind", "Chrome", "Android", "Mandiant", "Sundar Pichai", "Pichai"],
    "Apple": ["Apple", "iOS", "macOS", "iPhone", "Tim Cook"],
    "Amazon": ["Amazon", "AWS", "Andy Jassy", "Jassy"],
    "Meta": ["Meta", "Facebook", "Instagram", "WhatsApp", "Llama", "Mark Zuckerberg", "Zuckerberg"],
    "OpenAI": ["OpenAI", "ChatGPT", "Sam Altman"],
    "Anthropic": ["Anthropic", "Claude", "Dario Amodei", "Amodei"],
    "NVIDIA": ["NVIDIA", "Nvidia", "Jensen Huang", "Huang"],
    "xAI": ["xAI", "Grok", "Elon Musk", "Musk"],
    "CrowdStrike": ["CrowdStrike", "George Kurtz"],
    "Palo Alto Networks": ["Palo Alto Networks", "Unit 42", "PAN-OS", "Nikesh Arora"],
    "Cisco": ["Cisco", "Talos", "Chuck Robbins"],
    "Fortinet": ["Fortinet", "FortiGate", "FortiOS"],
    "Okta": ["Okta", "Todd McKinnon"],
    "Cloudflare": ["Cloudflare", "Matthew Prince"],
}

# --- AI demand tab --------------------------------------------------------------
# The big AI companies whose security needs we read from the news.
AI_LEADERS = ["OpenAI", "Anthropic", "Google", "Microsoft", "Meta", "NVIDIA", "xAI", "Amazon"]

# Cyber product areas, the news signals that suggest demand for them, and why AI companies care.
# name: (icon, signal regex, why big AI companies would want it, example product types)
DEMAND_AREAS = {
    "AI model & agent security": ("🛡️",
        r"\b(prompt injection|jailbreak\w*|guardrail\w*|agent\w* (secur|hijack|abuse|attack)\w*|MCP|model context protocol|"
        r"AI agents?\W+(\w+\W+){0,5}(attack|exploit|abus|steal|malicious)\w*|red[- ]team\w*)\b",
        "Their products are AI agents that read untrusted content and take actions, so every new jailbreak or agent hijack is a direct product risk.",
        "Prompt-injection firewalls, agent guardrails, MCP/tool-call security, AI red-teaming"),
    "Post-quantum & crypto agility": ("🔐",
        r"\b(post-quantum|quantum-(safe|resistant)|PQC|ML-KEM|ML-DSA|cryptograph\w*|encryption)\b",
        "Government deadlines and AI-driven cryptography research mean their clouds, APIs and chips need new encryption, fast.",
        "Crypto inventory and discovery, PQC migration tooling, key management, HSMs"),
    "Software & model supply chain": ("📦",
        r"\b(supply[- ]chain|malicious (package|extension|npm|PyPI|server)\w*|npm|PyPI|RubyGems|Hugging ?Face|"
        r"typosquat\w*|SBOM|dependenc\w*|open[- ]source (package|librar)\w*|GitHub (repo|action)\w*)\b",
        "They ship code, models and plugins built on huge open-source stacks; a poisoned package or model reaches millions of users.",
        "Package and model scanning, SBOM/AI-BOM, code signing, repo security"),
    "Identity for people & AI agents": ("🪪",
        r"\b(identit\w*|credential\w*|passkey\w*|MFA|multi-factor|OAuth|tokens?|session hijack\w*|device[- ]code|"
        r"non-human identit\w*|service accounts?|account takeover|phishing)\b",
        "AI agents act on users' behalf with real credentials; attackers go after tokens and logins rather than breaking in.",
        "Non-human identity management, phishing-resistant MFA, token protection, ITDR"),
    "Data security & leak prevention": ("💧",
        r"\b(data (theft|leak|exfiltrat|exposure|breach)\w*|exfiltrat\w*|leak\w*|DLP|sensitive data|"
        r"training data|privacy|personal data|confidential)\b",
        "Models and agents touch customer data and their own training data, both prime targets and regulatory landmines.",
        "AI-aware DLP, data security posture (DSPM), privacy and data-access controls"),
    "Cloud & AI infrastructure security": ("🏭",
        r"\b(data cent(er|re)s?|GPUs?|GPU clusters?|Kubernetes|containers?|cloud (secur|misconfig|infra|keys?|credential)\w*|"
        r"model weights|supercomput\w*|AWS keys|access keys)\b",
        "Their crown jewels are GPU clusters and model weights in the cloud, worth billions and targeted by nation-states.",
        "Cloud security (CNAPP), workload protection, model-weight protection, secure enclaves"),
    "Vulnerability & exposure management": ("🩹",
        r"\b(CVE-\d{4}-\d+|zero-day|0-day|vulnerabilit\w*|patch\w*|exploited|KEV|bug bount\w*|AI (found|finds|discover)\w*)\b",
        "AI is finding and weaponizing bugs faster, so patching speed and knowing what's exposed matter more than ever.",
        "Exposure management, AI-assisted patching, attack-surface monitoring"),
    "Detection, response & threat intel": ("📡",
        r"\b(ransomware|APT|nation[- ]state|espionage|threat (actor|intel)\w*|malware|RAT|botnet|SOC|"
        r"incident response|campaign|hackers?)\b",
        "Nation-state groups target AI labs for models and research, and attackers now use AI to run their operations.",
        "AI-powered SOC tools, threat intelligence, EDR/XDR, incident response"),
    "Deepfake & fraud defense": ("🎭",
        r"\b(deepfake\w*|voice clon\w*|synthetic (media|identit)\w*|impersonat\w*|scam\w*|fraud\w*|watermark\w*|"
        r"content provenance|C2PA)\b",
        "Their own models get misused for scams and impersonation, and they face pressure to prove what's AI-generated.",
        "Deepfake detection, watermarking and provenance, fraud prevention"),
    "AI governance & compliance": ("⚖️",
        r"\b(regulat\w*|compliance|AI Act|executive order|governance|oversight|liabilit\w*|"
        r"AI (safety|policy|law|bill|rules?)|directive\w*|mandat\w*)\b",
        "New AI laws and government directives require proof of safety, security testing and reporting.",
        "AI governance platforms, model risk management, compliance automation"),
}
