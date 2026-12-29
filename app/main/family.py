"""
The admin page, at /admin: photos, what you know about each grandparent, the daily email, and
the timeline their stories are filling in. When Gramma and Grandpa each have an app, it is the
same page on both.

It is open to anyone, on purpose: the family wanted no password and no secret in the address.
Nothing the grandparents see leads here, only so that they do not end up in it by accident.
"""

import re
from datetime import datetime

from flask import Blueprint, abort, jsonify, render_template, request, url_for

from ..services import catch_up, daily_question, days, knowledge, notes, photos, questions, storytellers, usage, visits
from ..shared_utils.azure_clients import aoai_configured

family = Blueprint("family", __name__, url_prefix="/admin")


@family.after_request
def _always_fresh(response):
    response.headers["Cache-Control"] = "no-store"
    return response


# ── the page ────────────────────────────────────────────────────────────────
def _storyteller(storyteller_id: str) -> dict:
    return storytellers.get(storyteller_id) or abort(404)


def _question(storyteller: dict) -> dict:
    record = days.today_for(storyteller)
    can_change = days.can_change_question(record)
    return {"question": record["card"]["question"], "can_change": can_change,
            "why_not": "" if can_change else f"{storyteller['name']} has already answered this one, so it stays until the next one."
            if days.story_of(record) or record["recordings"] else
            f"This one has already been emailed to {storyteller['name']}, so it stays until the next one."}


def _next(storyteller: dict) -> str:
    """When the next question goes out, in words."""
    day = daily_question.next_on(storyteller)
    when = "today" if day.isoformat() == storytellers.day_for(storyteller) else f"on {day:%A}, {day:%B} {day.day}"
    hour = datetime.strptime(storyteller["send_at"], "%H:%M")
    reminder = " Each one gets a second email on its last day." if storyteller["days_each"] > 1 else ""
    return (f"The next question goes out {when} at {hour.hour % 12 or 12}:{hour:%M %p}.{reminder}" if storyteller["email"]
            else f"Nothing is sent without an email address. The next question would go out {when}.")


def _coming_up(storyteller: dict) -> list:
    return questions.coming_up(storyteller)[:5]


@family.route("", strict_slashes=False)
def page():
    people = [{**person, **_question(person), "coming_up": _coming_up(person), "next": _next(person), "told": days.told_stories(person["id"]),
               "again": days.to_tell_again(person["id"])} for person in storytellers.everyone()]
    return render_template("family.html", people=people, photos=photos.everything(), visits=visits.everything(),
                           writes_questions=aoai_configured(), sends_email=daily_question.email_configured(),
                           sends_text=daily_question.text_configured())


@family.route("/<storyteller_id>", methods=["POST"])
def save(storyteller_id):
    person, form = _storyteller(storyteller_id), request.form
    changed = {**person, "born": int(form["born"] or 0), "about": form["about"].replace("\r\n", "\n").strip(),
               "email": form["email"].strip(), "phone": form.get("phone", person["phone"]).strip(),
               "send_at": form["send_at"], "days_each": min(max(int(form["days_each"] or 3), 1), 30)}
    changed = notes.write(changed, "leave_alone", form["leave_alone"])
    storytellers.save(changed)
    new_notes = any(changed[field] != person[field] for field in ("born", "about", "leave_alone"))
    if new_notes:
        catch_up.soon(person["id"])
    return jsonify(message="Saved.", writing=new_notes and aoai_configured(), next=_next(storytellers.get(person["id"])))


@family.route("/<storyteller_id>/notes", methods=["POST"])
def set_notes(storyteller_id):
    """Puts a box back the way it was, when what was just said has to go."""
    person, field = _storyteller(storyteller_id), request.form["field"]
    if field not in notes.BETWEEN:
        abort(400)
    storytellers.save(notes.write(person, field, request.form["text"].replace("\r\n", "\n")))
    catch_up.soon(person["id"], after=catch_up.AFTER_A_STORY)
    return jsonify(message="Taken out.")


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


@family.route("/<storyteller_id>/stories/<day>/<change>", methods=["POST"])
def change_story(storyteller_id, day, change):
    """Delete a story so they can tell it again, or bring it back."""
    person, changes = _storyteller(storyteller_id), {"start-over": days.start_over, "put-back": days.put_back}
    if change not in changes or not any(entry["day"] == day for entry in knowledge.load(person["id"])):
        abort(404)
    if change == "put-back" and not days.can_bring_back(days.get_day(person["id"], day)):
        return jsonify(message=f"{person['name']} has already told it again.")
    changes[change](person["id"], day)
    catch_up.soon(person["id"], after=catch_up.AFTER_A_STORY)
    where = "on the main page" if day == days.today_for(person)["day"] else "at the top of My Storybook"
    return jsonify(**_question(person), message="It's back." if change == "put-back" else
                   f"Deleted. {person['name']} can tell it again: the question is waiting {where}.")


@family.route("/<storyteller_id>/send-now", methods=["POST"])
def send_now(storyteller_id):
    person, address = _storyteller(storyteller_id), request.form["email"].strip()
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", address):
        return jsonify(message="Fill in an email address above first.")
    try:
        counted = daily_question.send_now(person, address)
    except Exception as e:  # noqa: BLE001 - the reason is what you need to see here
        return jsonify(message=f"It did not go out: {type(e).__name__}: {e}")
    return jsonify(**_question(person), next=_next(person), message=f"Sent to {address}." if counted else
                   f"Sent to {address}, as a test: it is not the address saved for {person['name']}.")


@family.route("/usage")
def usage_numbers():
    return jsonify(usage.plots(min(max(request.args.get("days", 30, int), 0), 3650), request.args.get("who") == "everyone"))


@family.route("/visits/<site>/<device>", methods=["POST"])
def name_device(site, device):
    if site != "all" and not storytellers.get(site):
        abort(404)
    if not visits.name_device("" if site == "all" else site, device, request.form["name"]):
        abort(404)
    return jsonify(message="Saved.")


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
