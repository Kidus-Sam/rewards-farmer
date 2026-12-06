"""Search queries from public feeds instead of a language model.

The LLM in this project has one job: produce short strings to type into Bing.
That is worth an Ollama account and a model download if you want it, but it is
not the only way to get a search query, and it is the piece that stops someone
running the bot in five minutes.

Three keyless sources, all stdlib, no new dependencies:

  Google Trends RSS   real queries people are typing right now
  Wikipedia most-read topic seeds, useful when trends is unavailable
  Bing autosuggest    expands a seed into related queries

Autosuggest is what makes the chaining work. Asking Bing what follows a term
gives queries Bing itself expects, which is closer to what the LLM prompt was
reaching for than a model guessing in the dark.

Every source degrades rather than raises. A search that does not happen costs
points; a run that dies costs the rest of the day's points too.
"""

import json
import logging
import os
import random
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

from rewards_farmer.constants import REPO_ROOT

logger = logging.getLogger(__name__)

TRENDS_URL = "https://trends.google.com/trending/rss?geo={geo}"
WIKIPEDIA_URL = "https://en.wikipedia.org/api/rest_v1/feed/featured/{y}/{m:02d}/{d:02d}"
AUTOSUGGEST_URL = "https://api.bing.com/osjson.aspx?query={query}"

# A browser agent: trends and the Wikipedia REST feed both answer differently
# to an unfamiliar client, and one of them refuses outright.
USER_AGENT = (
	"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
	"(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

REQUEST_TIMEOUT = 15

RECENT_QUERIES_PATH = os.path.join(REPO_ROOT, ".recent_queries.json")
RECENT_HISTORY_LIMIT = 500
MAX_PER_TOPIC_STEM = 2

# Words that make a query read as an instruction rather than a search. The
# task descriptions are phrased at the user, "Search on Bing to compare
# checking accounts", and typing that verbatim searches for the sentence.
INSTRUCTION_WORDS = {
	"search", "searching", "bing", "on", "to", "the", "a", "an", "for", "your",
	"you", "use", "using", "find", "get", "with", "and", "or", "of", "in",
	"at", "by", "now", "today", "this", "that", "these", "those", "learn",
	"discover", "explore", "check", "see", "our", "more", "about", "how",
	"points", "point", "pts", "reward", "rewards", "earn", "complete",
	"completed", "daily", "activity", "card", "favorite", "favourite",
	"local", "best", "top", "options", "option", "information",
	"details", "online", "try", "just", "want", "need", "help", "looking",
	"things", "places", "ways", "way", "any", "word",
}

# Common Microsoft Rewards "Explore on Bing" intent categories mapped to concrete,
# entity-specific queries (specific city, game, movie, destination, brand) that
# reliably trigger Bing's quest classifier.
QUEST_KEYWORD_PATTERNS: tuple[tuple[tuple[str, ...], str], ...] = (
	(("lyrics",), "bohemian rhapsody lyrics"),
	(("weather", "forecast"), "seattle weather forecast"),
	(("flight", "flights", "airfare", "airline"), "flights to tokyo"),
	(("hotel", "hotels", "lodging"), "hotels in chicago"),
	(("restaurant", "restaurants", "places to eat", "dining"), "italian restaurants in austin"),
	(("recipe", "recipes", "cook", "cooking"), "chicken alfredo pasta recipe"),
	(("movie", "movies", "showtime", "showtimes", "cinema"), "inception movie cast"),
	(("translate", "translation"), "translate hello to spanish"),
	(("currency", "exchange rate"), "100 usd to eur exchange rate"),
	(("stock", "stocks", "share price"), "msft stock price"),
	(("news", "headline", "headlines"), "nasa space news"),
	(("sport", "sports", "score", "scores"), "lakers game score"),
	(("shopping", "deals", "compare prices", "price"), "sony wh1000xm5 headphones price"),
	(("direction", "directions", "route", "map"), "directions from boston to new york"),
	(("job", "jobs", "career"), "software engineer jobs in seattle"),
	(("define", "definition", "meaning"), "define serendipity"),
	(("calculator", "calculate"), "mortgage calculator 400000"),
	(("health", "workout", "symptoms"), "mediterranean diet breakfast ideas"),
	(("travel", "vacation", "destination", "trip"), "things to do in barcelona"),
	(("flower", "flowers", "florist"), "1800 flowers delivery"),
	(("videogame", "videogames", "video game", "video games", "gaming"), "elden ring gameplay"),
)


def _fetch(url: str) -> str | None:
	"""Body of a GET, or None. Never raises: callers fall through to the next source."""
	request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

	try:
		with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
			return response.read().decode("utf-8", "replace")
	except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError):
		return None


def trending_queries(geo: str = "US") -> list[str]:
	"""Queries currently trending on Google, most popular first.

	These are real searches rather than descriptions of searches, which is
	exactly the shape wanted here.
	"""
	body = _fetch(TRENDS_URL.format(geo=urllib.parse.quote(geo)))

	if not body:
		return []
	logger.info("Fetched %d bytes from Google Trends", len(body))
	# The channel carries a <title> of its own before any item, so the first
	# match is the feed name rather than a query.
	titles = re.findall(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", body, re.S)

	return [_clean(t) for t in titles[1:] if _clean(t)]


def wikipedia_topics(days_ago: int = 1) -> list[str]:
	"""Most-read Wikipedia articles, as topic seeds.

	Yesterday by default: today's feed is not published until the day is over.
	"""
	day = date.today() - timedelta(days=days_ago)
	body = _fetch(WIKIPEDIA_URL.format(y=day.year, m=day.month, d=day.day))

	if not body:
		return []

	try:
		payload = json.loads(body)
	except json.JSONDecodeError:
		return []

	articles = payload.get("mostread", {}).get("articles", [])
	titles = [a.get("titles", {}).get("normalized", "") for a in articles]

	# Wikipedia's own chrome outranks real topics most days.
	skipped = ("Main Page", "Special:", "Wikipedia:", "Portal:")

	return [
		_clean(t) for t in titles
		if t and not t.startswith(skipped) and _clean(t)
	]


def suggestions(seed: str) -> list[str]:
	"""What Bing suggests for a term, which is what Bing expects to be asked."""
	if not seed.strip():
		return []

	body = _fetch(AUTOSUGGEST_URL.format(query=urllib.parse.quote(seed)))

	if not body:
		return []

	logger.info("Fetched %d bytes from Bing autosuggest for %r", len(body), seed)
	try:
		payload = json.loads(body)
	except json.JSONDecodeError:
		return []

	# Opensearch shape: [term, [suggestions], ...]
	if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
		return []

	return [_clean(s) for s in payload[1] if _clean(s)]


def wordlist_queries(count: int) -> list[str]:
	"""Seeds from nouns.txt, the last resort when nothing is reachable.

	Read here rather than borrowed from llm_utils so that a trends-only install
	never has to import the model client.
	"""
	try:
		with open(os.path.join(REPO_ROOT, "nouns.txt"), encoding="utf-8") as handle:
			nouns = [line.strip().lower() for line in handle if len(line.strip()) >= 3]
	except OSError:
		return []

	if not nouns:
		return []

	return random.sample(nouns, min(count, len(nouns)))


def _clean(text: str) -> str:
	"""Strip markup, collapse whitespace and drop punctuation Bing does not need."""
	text = re.sub(r"<[^>]+>", " ", text or "")
	text = re.sub(r"[\"'?!,;:]", " ", text)

	return " ".join(text.split()).strip().lower()


def direct_keywords_from_description(description: str) -> str | None:
	"""Extract direct content keywords from a card description, stripping instructions and numbers."""
	words = [
		w
		for w in _clean(description).split()
		if w not in INSTRUCTION_WORDS and not w.isdigit()
	]
	if not words:
		return None
	return " ".join(words[:5])


def match_quest_keyword_query(description: str) -> str | None:
	"""Return a concrete query when a known Rewards quest intent pattern matches."""
	cleaned = _clean(description)
	if not cleaned:
		return None

	padded = f" {cleaned} "
	for triggers, query in QUEST_KEYWORD_PATTERNS:
		for trigger in triggers:
			if f" {trigger} " in padded:
				return query

	return None


def query_from_task_description(description: str) -> str | None:
	"""A search query for a task phrased as an instruction.

	Matches known Rewards quest intents first, then extracts content keywords
	and only accepts a Bing autosuggest expansion if it preserves at least one
	keyword from the seed so autosuggest cannot drift off-topic.
	"""
	matched = match_quest_keyword_query(description)
	if matched:
		return matched

	seed = direct_keywords_from_description(description)
	if not seed:
		return None

	seed_tokens = set(seed.split())
	options = suggestions(seed)
	for option in options:
		if any(token in option.split() for token in seed_tokens):
			return option

	return seed


def _load_recent_queries(path: str | None = None) -> list[str]:
	"""Load recently searched queries from disk so rounds and re-runs don't repeat them."""
	target = RECENT_QUERIES_PATH if path is None else path
	if not target or not os.path.isfile(target):
		return []
	try:
		with open(target, encoding="utf-8") as handle:
			data = json.load(handle)
		if isinstance(data, list):
			return [q for q in data if isinstance(q, str) and q.strip()]
	except (OSError, json.JSONDecodeError):
		pass
	return []


def _save_recent_queries(queries_list: list[str], path: str | None = None) -> None:
	"""Persist a rolling window of recent queries (best-effort; never fails a run)."""
	target = RECENT_QUERIES_PATH if path is None else path
	if not target:
		return
	trimmed = queries_list[-RECENT_HISTORY_LIMIT:]
	try:
		with open(target, "w", encoding="utf-8") as handle:
			json.dump(trimmed, handle, indent=2)
	except OSError:
		pass


def _topic_stem(query: str) -> str:
	"""Leading token used to cap repetitive expansions of the same topic in one batch."""
	tokens = query.split()
	return tokens[0] if tokens else ""


def related_queries(count: int, seed: str | None = None, history_path: str | None = None) -> list[str]:
	"""`count` diverse, non-repetitive queries across trends, Wikipedia, and autosuggest.

	Shuffles candidates, caps consecutive expansions per topic stem, mixes in
	random `nouns.txt` seeds expanded via Bing autosuggest, and persists a
	rolling history so later rounds and runs do not loop on the same queries.
	"""
	recent = _load_recent_queries(history_path)
	seen: set[str] = set(recent)
	collected: list[str] = []
	stem_counts: dict[str, int] = {}

	def take(candidates, limit: int | None = None) -> bool:
		pool = list(candidates)
		random.shuffle(pool)
		added = 0
		for raw in pool:
			candidate = _clean(raw)
			if not candidate or candidate in seen or len(candidate) <= 2:
				continue
			stem = _topic_stem(candidate)
			if stem_counts.get(stem, 0) >= MAX_PER_TOPIC_STEM:
				continue
			seen.add(candidate)
			stem_counts[stem] = stem_counts.get(stem, 0) + 1
			collected.append(candidate)
			added += 1

			if len(collected) >= count:
				return True
			if limit is not None and added >= limit:
				return False
		return False

	if seed:
		take(suggestions(seed), limit=MAX_PER_TOPIC_STEM)

	if len(collected) < count:
		take(trending_queries())

	if len(collected) < count:
		# Sample recent Wikipedia days so daily runs don't hit the exact same list.
		for days_ago in random.sample((1, 2, 3), 2):
			if take(wikipedia_topics(days_ago=days_ago)):
				break

	# Mix random wordlist nouns with collected terms for Bing autosuggest expansion,
	# capping each seed to MAX_PER_TOPIC_STEM suggestions to prevent single-topic loops.
	if len(collected) < count:
		expansion_seeds = list(collected)
		expansion_seeds.extend(wordlist_queries(max(count, 15)))
		random.shuffle(expansion_seeds)

		for term in expansion_seeds:
			if len(collected) >= count:
				break
			take(suggestions(term), limit=MAX_PER_TOPIC_STEM)

	# Final fallback if network feeds are exhausted and history filtered everything else.
	if len(collected) < count:
		take(wordlist_queries(count * 2))

	result = collected[:count]
	random.shuffle(result)

	if result:
		_save_recent_queries(recent + result, history_path)

	return result
