"""What the models fill in, with just enough in it to be valid."""


def notes(title="The radio", **changes) -> dict:
    return {"title": title, "summary": f"You told about {title.lower()}.", "chapters": ["Childhood"],
            "moments": [], "people": [], "places": [], "weight": "light", "threads": [], "answered_threads": [],
            "leave_alone": [], **changes}


def card(question, **changes) -> dict:
    return {"mode": "deeper", "grows_from": "the radio", "thread": "", "chapter": "Childhood", "door": "object",
            "depth": "warm", "story_it_opens": "A night by the radio.", "question": question, **changes}


def cards(*questions) -> dict:
    return {"cards": [card(q) if isinstance(q, str) else q for q in questions]}
