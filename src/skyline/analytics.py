"""Post-conversation summaries and lead scoring."""

from skyline.domain import CallRecord


def finalize(call: CallRecord) -> None:
    caller = [line.text for line in call.transcript if line.role == "caller"]
    text = " ".join(caller).casefold()
    positive = sum(text.count(word) for word in ("thank", "great", "perfect", "interested"))
    negative = sum(text.count(word) for word in ("angry", "disappointed", "frustrated", "bad"))
    call.sentiment = (
        "positive" if positive > negative else "negative" if negative > positive else "neutral"
    )
    call.viewings_booked = call.tools.count("book_viewing")
    if call.viewings_booked:
        call.lead_score, call.lead_score_reason = "hot", "A viewing was booked"
    elif call.handoff:
        call.lead_score, call.lead_score_reason = "warm", "A human advisor was requested"
    elif call.intent == "property_search":
        call.lead_score, call.lead_score_reason = "warm", "Property requirements were discussed"
    else:
        call.lead_score, call.lead_score_reason = "cold", "No viewing or property search recorded"
    topic = call.intent.replace("_", " ")
    call.summary = f"Caller discussed {topic} across {len(caller)} turn(s)."
    if call.criteria.area:
        call.summary += f" Preferred area was {call.criteria.area}."
    if call.viewings_booked:
        call.summary += f" {call.viewings_booked} viewing request(s) were booked."
    if call.handoff:
        call.summary += " A human handoff was requested."
