import urllib.robotparser
from urllib.parse import urlparse
import urllib.request


TRAINING_BOTS = ("GPTBot", "ClaudeBot", "Google-Extended", "CCBot")
SEARCH_BOTS = ("OAI-SearchBot", "Claude-SearchBot", "PerplexityBot", "Googlebot", "Bingbot")
USER_FETCH_BOTS = ("ChatGPT-User", "Claude-User", "Perplexity-User")


def check_crawler_access(url, timeout=10):
    origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    robots_url = origin + "/robots.txt"
    rp = urllib.robotparser.RobotFileParser()
    try:
        with urllib.request.urlopen(robots_url, timeout=timeout) as resp:
            if resp.status == 404:
                return {"status": "allowed", "robots_url": robots_url, "training": "allowed", "search": "allowed", "user_fetch": "may_ignore", "limitation": "A CDN or firewall can block bots even when robots.txt allows them; this check cannot see that."}
            data = resp.read().decode("utf-8", errors="replace")
            rp.parse(data.splitlines())
    except Exception:
        return {"status": "UNAVAILABLE", "robots_url": robots_url, "limitation": "A CDN or firewall can block bots even when robots.txt allows them; this check cannot see that."}

    training_blocked = [b for b in TRAINING_BOTS if not rp.can_fetch(b, url)]
    search_blocked = [b for b in SEARCH_BOTS if not rp.can_fetch(b, url)]

    return {
        "status": "allowed" if not search_blocked else "blocked_search",
        "robots_url": robots_url,
        "training_blocked": training_blocked,
        "search_blocked": search_blocked,
        "training_policy": "blocked" if training_blocked else "allowed",
        "user_fetch": "may_ignore",
        "limitation": "A CDN or firewall can block bots even when robots.txt allows them; this check cannot see that.",
    }
