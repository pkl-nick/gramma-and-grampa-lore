"""
The family's page: photos, what you know about each grandparent, the daily email, and the
timeline their stories are filling in. When Gramma and Grandpa each have an app, it is the
same page on both.

Its address is the only lock on it: /family/<FAMILY_PAGE_KEY>. So nothing the grandparents
see may lead here or mention the key, and no link from here may give it away.
"""

import hmac

from flask import Blueprint, abort, jsonify, render_template, request, url_for

from ..copilot.config import COPILOT_CONFIG
from ..services import catch_up, daily_question, days, knowledge, photos, questions, storytellers
from ..shared_utils.azure_clients import aoai_configured

family = Blueprint("family", __name__, url_prefix="/family/<key>")

SHORTEST_KEY = 20       # anything shorter could be guessed

TIMEZONES = {
    "America/St_Johns": "Newfoundland", "America/Halifax": "Atlantic", "America/New_York": "Eastern",
    "America/Chicago": "Central", "America/Denver": "Mountain", "America/Phoenix": "Arizona",
    "America/Los_Angeles": "Pacific", "America/Anchorage": "Alaska", "Pacific/Honolulu": "Hawaii",
}


# ── the private address ─────────────────────────────────────────────────────
def is_on() -> bool:
    return len(COPILOT_CONFIG["family_page_key"]) >= SHORTEST_KEY


@family.url_value_preprocessor
def _check_key(_endpoint, values):
    """A wrong key ends up where any other wrong address does."""
    if not hmac.compare_digest(values.pop("key").encode(), COPILOT_CONFIG["family_page_key"].encode()) or not is_on():
        abort(404)


@family.url_defaults
def _add_key(_endpoint, values):
    values["key"] = COPILOT_CONFIG["family_page_key"]


@family.after_request
def _give_nothing_away(response):
    response.headers.update({"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response


# ── the page ────────────────────────────────────────────────────────────────
def _storyteller(storyteller_id: str) -> dict:
    return storytellers.get(storyteller_id) or abort(404)


def _question(storyteller: dict) -> dict:
    record = days.today_for(storyteller)
    return {"question": record["card"]["question"], "can_change": days.can_change_question(record)}


def _coming_up(storyteller: dict) -> list:
    return questions.coming_up(storyteller)[:5]


@family.route("", strict_slashes=False)
def page():
    people = [{**person, **_question(person), "coming_up": _coming_up(person)} for person in storytellers.everyone()]
    return render_template("family.html", people=people, photos=photos.everything(), timezones=TIMEZONES,
                           address_of=storytellers.address_of,
                           writes_questions=aoai_configured(), sends_email=daily_question.email_configured(),
                           sends_text=daily_question.text_configured())


@family.route("/<storyteller_id>", methods=["POST"])
def save(storyteller_id):
    person, form = _storyteller(storyteller_id), request.form
    changed = {**person, "born": int(form["born"] or 0), "about": form["about"].strip(),
               "email": form["email"].strip(), "phone": form.get("phone", person["phone"]).strip(),
               "send_at": form["send_at"], "timezone": form["timezone"],
               "leave_alone": [line.strip() for line in form["leave_alone"].splitlines() if line.strip()]}
    storytellers.save(changed)
    new_notes = any(changed[field] != person[field] for field in ("born", "about", "leave_alone"))
    if new_notes:
        catch_up.soon(person["id"])
    return jsonify(message="Saved.", writing=new_notes and aoai_configured())


@family.route("/<storyteller_id>/timeline")
def timeline(storyteller_id):
    person = _storyteller(storyteller_id)
    return render_template("timeline.html", person=person,
                           timeline=knowledge.timeline(person, knowledge.load(person["id"])))


@family.route("/<storyteller_id>/coming-up")
def coming_up(storyteller_id):
    return jsonify(questions=_coming_up(_storyteller(storyteller_id)))


@family.route("/<storyteller_id>/another", methods=["POST"])
def another(storyteller_id):
    person = _storyteller(storyteller_id)
    days.change_question(person)
    catch_up.soon(person["id"])
    return jsonify(**_question(person), questions=_coming_up(person), message="Changed.")


@family.route("/<storyteller_id>/trial", methods=["POST"])
def trial(storyteller_id):
    try:
        return jsonify(message=f"Sent to {daily_question.send_trial(_storyteller(storyteller_id))}.")
    except Exception as e:  # noqa: BLE001 - the reason is what you need to see here
        return jsonify(message=f"Gmail did not take it: {type(e).__name__}: {e}")


# ── photos ──────────────────────────────────────────────────────────────────
@family.route("/photos", methods=["POST"])
def add_photo():
    jpeg = request.get_data()
    if not (jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9")):
        abort(400)          # not a whole JPEG: it would leave a hole in the slideshow
    photo, is_new = photos.add(jpeg, float(request.args["shape"]))
    return jsonify(**photo, src=url_for("main.photo", photo_id=photo["id"]), new=is_new)


@family.route("/photos/<photo_id>/remove", methods=["POST"])
def remove_photo(photo_id):
    photos.remove(photo_id)
    return jsonify(message="Removed.")
