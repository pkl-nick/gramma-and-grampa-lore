"""The pages. Thin adapters: what they show comes from app/services."""

from datetime import date

from flask import Blueprint, Response, abort, render_template, request

from ..services import catch_up, days, photos, storytellers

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
    return _page("today.html", storyteller, record=record, story=days.story_of(record),
                 hello=storytellers.hello(storyteller))


@main.route("/<storyteller_id>/stories")
def stories(storyteller_id):
    storyteller = _storyteller(storyteller_id)
    return _page("stories.html", storyteller, told=days.told_stories(storyteller["id"]))


@main.route("/<storyteller_id>/stories/<day>")
def story(storyteller_id, day):
    storyteller = _storyteller(storyteller_id)
    entry = next((d for d in days.told_stories(storyteller["id"]) if d["day"] == day), None) or abort(404)
    return _page(
        "story.html", storyteller, entry=entry, memory=entry["memory"],
        story=days.story_of(days.get_day(storyteller["id"], day)),
        summary_is_coming=day == storytellers.day_for(storyteller))
