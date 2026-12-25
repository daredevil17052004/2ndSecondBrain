import asyncio
import calendar
import json
import re
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text

from . import store
from .models import EMBED_MODEL, interpret_dates, query_vector, words

MONTHS = {month.casefold(): index for index, month in enumerate(calendar.month_name) if month}
DATE = r"\d{4}-\d{2}-\d{2}"
TIME_EXPRESSION = re.compile(
    rf"\b(?:(?:from|between) ({DATE}) (?:to|through|and) ({DATE})|({DATE})|last (week|month|year|quarter)|this (week|month|year|quarter)|"
    rf"(yesterday|today)|(?:in|during|from) ({'|'.join(MONTHS)})(?: (\d{{4}}))?)\b", re.I)
RELATIVE_RANGE = re.compile(r"\b(?:last|past|previous) (\d{1,3}) (days?|weeks?)\b", re.I)
DATE_HINT = re.compile(r"\b(?:last|previous|this|next|past) (?:\w+ )?"
                       r"(?:days?|weeks?|months?|quarters?|years?|weekends?|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)


def time_range(question, zone, reference=None):
    tz = ZoneInfo(zone)
    today = (reference or store.now()).astimezone(tz).date()
    relative = RELATIVE_RANGE.search(question)
    utc = lambda value: datetime.combine(value, time.min, tz).astimezone(timezone.utc)
    if relative:
        count = int(relative[1]) * (7 if relative[2].lower().startswith("week") else 1)
        if count < 1 or count > 3660:
            raise ValueError("Choose a time range between one day and ten years.")
        clean = (question[:relative.start()] + question[relative.end():]).strip()
        return clean, utc(today-timedelta(days=count-1)), utc(today+timedelta(days=1))
    match = TIME_EXPRESSION.search(question)
    if not match:
        return question, None, None
    from_date, through_date, exact, previous, current, day, month, year = match.groups()
    if from_date:
        start = date.fromisoformat(from_date)
        end = date.fromisoformat(through_date) + timedelta(days=1)
        if start >= end:
            raise ValueError("The start date must be before or equal to the end date.")
    elif exact or day:
        start = date.fromisoformat(exact) if exact else today - timedelta(days=day.lower() == "yesterday")
        end = start + timedelta(days=1)
    else:
        unit = (previous or current or "month").lower()
        if unit == "week":
            start = today - timedelta(days=today.weekday() + (7 if previous else 0))
            end = start + timedelta(days=7)
        elif unit == "year":
            start = date(today.year - bool(previous), 1, 1)
            end = date(start.year + 1, 1, 1)
        elif unit == "quarter":
            month_index = ((today.month-1)//3)*3 - (3 if previous else 0)
            year, month_index = divmod(today.year*12 + month_index, 12)
            end_year, end_month = divmod(year*12 + month_index + 3, 12)
            start, end = date(year, month_index+1, 1), date(end_year, end_month+1, 1)
        else:
            start = today.replace(day=1)
            if previous:
                start = (start - timedelta(days=1)).replace(day=1)
            if month:
                number = MONTHS[month.lower()]
                start = date(int(year) if year else today.year - (number > today.month), number, 1)
            end = (start + timedelta(days=32)).replace(day=1)
    return (question[:match.start()] + question[match.end():]).strip(), utc(start), utc(end)


def candidates(user_id, terms, vector, start, end, kind, overview):
    c, d = store.chunks, store.documents
    filters = [c.c.user_id == user_id, d.c.user_id == user_id, d.c.status == "ready", c.c.embed_model == EMBED_MODEL]
    effective = func.coalesce(d.c.source_date, d.c.ingested_at)
    if start:
        filters.extend([effective >= start, effective < end])
    if kind:
        filters.append(d.c.type == kind)
    base = select(c.c.id, c.c.document_id, c.c.position, c.c.text, c.c.heading, c.c.page,
                  d.c.title, d.c.type, d.c.url, effective.label("date")).join(d).where(*filters)
    with store.engine.connect() as db:
        if overview:
            return [dict(row, score=1) for row in db.execute(base.order_by(effective, c.c.document_id, c.c.position)).mappings()]
        if store.POSTGRES:
            db.execute(text("SET LOCAL hnsw.iterative_scan = 'strict_order'"))
            vector_distance = c.c.embedding.op("<=>")(str(vector))
            vector_results = list(db.execute(base.add_columns(vector_distance.label("distance"))
                                             .order_by(vector_distance).limit(30)).mappings())
            search = func.to_tsquery(text("'english'"), " | ".join(terms)) if terms else None
            keyword = func.to_tsvector(text("'english'"), c.c.heading + " " + c.c.text)
            keyword_results = (list(db.execute(base.where(keyword.op("@@")(search))
                               .order_by(func.ts_rank_cd(keyword, search).desc()).limit(30)).mappings()) if terms else [])
            vector_results = [(row, 1-row["distance"]) for row in vector_results if row["distance"] is not None]
        else:
            matches = []
            for row in db.execute(base.add_columns(c.c.embedding)).mappings():
                score = sum(left * right for left, right in zip(vector, json.loads(row["embedding"])))
                keyword = len(set(terms).intersection(words(f'{row["title"]} {row["heading"]} {row["text"]}')))
                matches.append((row, score, keyword))
            vector_results = [(row, score) for row, score, _ in sorted(matches, key=lambda x: -x[1])[:30]]
            keyword_results = [row for row, _, score in sorted(matches, key=lambda x: -x[2])[:30] if score]
        rows, rank, similarity = {}, Counter(), {}
        for position, (row, score) in enumerate(vector_results):
            similarity[row["id"]] = score
            if EMBED_MODEL.startswith("hashed"):
                # A hash bucket collision is never standalone evidence of relevance.
                matched = set(terms).intersection(words(f'{row["title"]} {row["heading"]} {row["text"]}'))
                relevant = bool(matched) and score >= .12
            else:
                relevant = score >= .45
            if relevant:
                rows[row["id"]] = row
                rank[row["id"]] += 1/(60+position)
        for position, row in enumerate(keyword_results):
            rows[row["id"]] = row
            rank[row["id"]] += 1/(60+position)
        ranked = []
        for key, row in rows.items():
            title_match = len(set(terms).intersection(words(row["title"])))
            overlap = len(set(terms).intersection(words(row["text"])))
            score = rank[key] + .015 * title_match + .012 * overlap + .02 * max(0, similarity.get(key, 0))
            ranked.append(dict(row, score=score))
        result, seen, counts = [], set(), Counter()
        for row in sorted(ranked, key=lambda item: -item["score"]):
            signature = " ".join(row["text"].casefold().split())
            document = row["document_id"]
            if signature in seen or counts[document] >= 2:
                continue
            seen.add(signature)
            counts[document] += 1
            result.append(row)
            if len(result) == 6:
                break
        selected = {row["id"] for row in result}
        for row in result:
            neighbors = list(db.execute(base.where(c.c.document_id == row["document_id"],
                        c.c.heading == row["heading"], c.c.position.in_([row["position"]-1, row["position"]+1]))
                        .order_by(c.c.position)).mappings())
            before = [s["text"][-350:] for s in neighbors if s["id"] not in selected and s["position"] < row["position"]]
            after = [s["text"][:350] for s in neighbors if s["id"] not in selected and s["position"] > row["position"]]
            row["text"] = "\n".join([*before, row["text"], *after])
    if start:
        result.sort(key=lambda row: row["date"])
    return result


async def retrieve(user_id, question, zone, kind, previous_question=None):
    query, start, end = time_range(question, zone)
    hint = DATE_HINT.search(query) if start is None else None
    if hint:
        tz = ZoneInfo(zone)
        resolved = await interpret_dates(question, store.now().astimezone(tz).date())
        try:
            first = date.fromisoformat(resolved["start"])
            last = date.fromisoformat(resolved["end"])
            if not 1 <= (last-first).days <= 3660:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise ValueError("I couldn’t resolve that time range. Try explicit dates in YYYY-MM-DD format.") from None
        start, end = (datetime.combine(value, time.min, tz).astimezone(timezone.utc) for value in (first, last))
        query = (query[:hint.start()] + query[hint.end():]).strip()
    overview = bool(start and re.search(r"\b(summari[sz]e|summary|recap|overview)\b", query, re.I))
    if previous_question and re.match(r"^(and|what about|how about|why|when|who|did they)\b", query, re.I):
        prior, prior_start, prior_end = time_range(previous_question, zone)
        query = f"{prior}. {query}"
        if start is None:
            start, end = prior_start, prior_end
    terms = list(dict.fromkeys(words(query)))[:30]
    if not terms and start:
        overview = True
    if not terms and not overview:
        return [], False
    vector = None if overview else await query_vector(query)
    sources = await asyncio.to_thread(candidates, user_id, terms, vector, start, end, kind, overview)
    for index, source in enumerate(sources, 1):
        for field in ("distance", "embedding"):
            source.pop(field, None)
        source.update(label=index, date=source["date"].date().isoformat())
    return sources, overview
