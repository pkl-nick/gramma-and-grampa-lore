"""The pages. Thin adapters: what they show comes from app/services."""

import io
from datetime import date
from urllib.parse import quote

from flask import Blueprint, Response, abort, jsonify, render_template, request, send_file, url_for

from ..copilot.config import COPILOT_CONFIG
from ..services import catch_up, chat, days, knowledge, photos, storytellers, visits
from ..shared_utils.azure_clients import aoai_configured
from .addresses import link

main = Blueprint("main", __name__)


@main.app_template_filter()
def long_date(day: str) -> str:
    """2026-12-23 -> Wednesday, December 23"""
    when = date.fromisoformat(day)
    return f"{when:%A}, {when:%B} {when.day}"


@main.app_template_filter()
def month(day: str) -> str:
    return f"{date.fromisoformat(day):%B %Y}"


@main.app_template_filter()
def paragraphs(story: str) -> list:
    return story.split("\n\n") if story else []


def _storyteller(storyteller_id: str) -> dict:
    return storytellers.get(storyteller_id.lower()) or abort(404)


def _told(record: dict) -> dict:
    """The story for the page to show, and what its script has to know to change it."""
    told = days.told_so_far(record)
    return {"story": told.pop("story"), "told": {**told, "put_back": days.can_bring_back(record)}}


def _page(template: str, storyteller: dict, **shown) -> str:
    """One of the grandparents' pages, with today's photos behind it."""
    return render_template(template, storyteller=storyteller,
                           collage=photos.for_day(storytellers.day_for(storyteller)), **shown)


@main.route("/")
def home():
    """The page of the one whose address this is, or else the names to choose from."""
    owner = storytellers.at(request.host)
    if owner:
        return today(owner["id"])
    people = storytellers.everyone()
    return _page("home.html", people[0], people=people)


@main.app_errorhandler(404)
def not_found(_error):
    return home(), 404


@main.route("/photos/<photo_id>")
def photo(photo_id):
    jpeg = photos.read(photo_id) or abort(404)
    # A photo never changes, so a tablet only has to load it once.
    return Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


@main.route("/<storyteller_id>")
@main.route("/<storyteller_id>/<day>")
def today(storyteller_id, day=""):
    storyteller = _storyteller(storyteller_id)
    record = days.question_for(storyteller, day)
    catch_up.soon(storyteller["id"])
    return _page("today.html", storyteller, record=record, **_told(record),
                 hello=storytellers.hello(storyteller))


@main.route("/<storyteller_id>/stories")
def stories(storyteller_id):
    storyteller = _storyteller(storyteller_id)
    return _page("stories.html", storyteller, told=days.told_stories(storyteller["id"]),
                 again=days.to_tell_again(storyteller["id"]))


@main.route("/<storyteller_id>/stories/<day>")
def story(storyteller_id, day):
    storyteller = _storyteller(storyteller_id)
    entry = next((d for d in days.told_stories(storyteller["id"]) if d["day"] == day), None) or abort(404)
    return _page(
        "story.html", storyteller, entry=entry, memory=entry["memory"],
        **_told(days.get_day(storyteller["id"], day)),
        summary_is_coming=day == days.today_for(storyteller)["day"])


@main.route("/<storyteller_id>/stories/<day>/voice.wav")
def voice(storyteller_id, day):
    """The story as they told it, for the play buttons on the admin page and in the chat."""
    storyteller = _storyteller(storyteller_id)
    if not any(entry["day"] == day for entry in days.told_stories(storyteller["id"])):
        abort(404)
    mark, wav = days.voice_of(storyteller["id"], day) or abort(404)
    # An iPhone only plays what it can ask for in pieces, which `conditional` takes care of.
    return send_file(io.BytesIO(wav), mimetype="audio/wav", conditional=True, etag=mark, max_age=0)


@main.route("/seen", methods=["POST"])
def seen():
    """What a page tells about a visit (static/js/visit.js). The cookie is how we know a device again."""
    sent = request.get_json(silent=True)
    if not isinstance(sent, dict) or (request.content_length or 0) > 2000:
        abort(400)
    try:
        device = visits.note(storytellers.id_at(request.host), request.cookies.get("device", ""), sent,
                             request.headers.get("User-Agent", ""), request.headers.get("X-Forwarded-For", ""))
    except ValueError:
        abort(400)
    response = Response(status=204)
    response.set_cookie("device", device, max_age=400 * 24 * 3600, httponly=True, samesite="Lax",
                        secure=COPILOT_CONFIG["app_base_url"].startswith("https://"))
    return response


# ── second thoughts ─────────────────────────────────────────────────────────
def _changed(storyteller_id: str, day: str, change, *args):
    """Change the story of a day, and have it read again once they are done with it."""
    storyteller = _storyteller(storyteller_id)
    if not any(entry["day"] == day for entry in knowledge.load(storyteller["id"])):
        abort(404)
    record = change(storyteller["id"], day, *args)
    catch_up.soon(storyteller["id"], after=catch_up.AFTER_A_STORY)
    return jsonify(days.told_so_far(record))


@main.route("/<storyteller_id>/<day>/words", methods=["POST"])
def words(storyteller_id, day):
    sent = request.get_json(silent=True)
    if not isinstance(sent, dict) or not isinstance(sent.get("text"), str) or not isinstance(sent.get("parts"), list):
        abort(400)
    return _changed(storyteller_id, day, days.edit_story, sent["text"], sent["parts"])


@main.route("/<storyteller_id>/<day>/undo", methods=["POST"])
def undo(storyteller_id, day):
    return _changed(storyteller_id, day, days.undo)


@main.route("/<storyteller_id>/<day>/start-over", methods=["POST"])
def start_over(storyteller_id, day):
    return _changed(storyteller_id, day, days.start_over)


@main.route("/<storyteller_id>/<day>/put-back", methods=["POST"])
def put_back(storyteller_id, day):
    return _changed(storyteller_id, day, days.put_back)


# ── the family's chat ───────────────────────────────────────────────────────
@main.route("/chat")
def ask():
    """Opens on the one whose address this is. The other one can be asked from there too."""
    people = storytellers.everyone()
    asked = storytellers.at(request.host) or people[0]
    return render_template("chat.html", asked=asked, people=people, addresses=[
        {"id": p["id"], "name": p["name"], "address": url_for("main.answer", storyteller_id=p["id"])} for p in
        sorted(people, key=lambda p: p["id"] != asked["id"])])


@main.route("/chat/<storyteller_id>", methods=["POST"])
def answer(storyteller_id):
    storyteller, sent = _storyteller(storyteller_id), request.get_json(silent=True)
    try:
        said = chat.conversation(storyteller, sent.get("messages") if isinstance(sent, dict) else None)
    except ValueError:
        abort(400)
    if not aoai_configured():
        return jsonify(error="The chat is not connected to Azure OpenAI yet."), 503
    try:
        found = chat.answer(storyteller, said)
    except Exception as e:  # noqa: BLE001 - whoever is waiting needs an answer, and the log the reason
        print(f"[chat] {type(e).__name__}: {e}")
        if getattr(e, "status_code", None) == 400:
            return jsonify(error="I can't answer that one. Try asking it another way."), 422
        return jsonify(error="I couldn't get to the stories just now. Please try again in a minute."), 503
    return jsonify(answer=found["answer"], passages=[
        {"title": p["title"], "day": long_date(p["day"]), "quote": p["quote"],
         "address": link("main.story", storyteller_id=storyteller["id"], day=p["day"]) + _marked(p["quote"]),
         **({"voice": link("main.voice", storyteller_id=storyteller["id"], day=p["day"]), "start": p["start"], "end": p["end"]}
            if "start" in p else {})} for p in found["passages"]])


def _marked(words: str) -> str:
    """The end of an address that has the browser go to these words and mark them. The first and
    the last few are enough, and work across paragraphs too."""
    words = words.split()
    ends = [words] if len(words) <= 8 else [words[:4], words[-4:]]
    return "#:~:text=" + ",".join(quote(" ".join(end), safe="").replace("-", "%2D") for end in ends)
