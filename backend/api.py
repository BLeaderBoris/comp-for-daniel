"""HTTP routes of the AI initiative component, taken out of the host app's API Lambda (backend/lambda_handler.py).

The host app's Lambda handler calls handle(event) first and falls through to its own routes when it returns None.
Events are API Gateway proxy events with a Cognito authorizer (claims: sub, email, name, custom:department,
cognito:groups). Three entry points:

  - background events: the async self-invoke that runs the platform recommendation, the similar-initiative check
    and the Copilot prompts after the response is sent (backend/interview/background.py)
  - /api-public: unauthenticated, token-protected owner answers and specialist sign-offs
  - /api: GET ?interview=<id> | ?interviews=mine, and POST {"action": "interview_*" | "review_*", ...}
"""
import json
import logging

logger = logging.getLogger(__name__)

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,x-api-key",
    "Access-Control-Allow-Methods": "OPTIONS,POST,GET",
    "Content-Type": "application/json",
}


def _response(status, body):
    return {"statusCode": status, "headers": CORS_HEADERS, "body": json.dumps(body, default=str)}


def _method(event):
    return (event.get("requestContext", {}).get("http", {}).get("method")
            or event.get("httpMethod", "POST"))


def _parse_body(event):
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64
        body = base64.b64decode(body).decode("utf-8")
    return json.loads(body)


def _claims(event):
    """The caller's Cognito identity: {sub, email, name, username, department}.

    REST API Cognito authorizer: requestContext.authorizer.claims; HTTP API JWT
    authorizer: requestContext.authorizer.jwt.claims. Missing values are None.
    """
    authorizer = (event.get("requestContext") or {}).get("authorizer") or {}
    claims = authorizer.get("claims") or (authorizer.get("jwt") or {}).get("claims") or {}
    username = claims.get("cognito:username") or claims.get("username")
    full = " ".join(p for p in (claims.get("given_name"), claims.get("family_name")) if p)
    return {
        "sub": claims.get("sub"),
        "email": claims.get("email"),
        "name": claims.get("name") or full or username,
        "username": username,
        "department": claims.get("custom:department") or claims.get("department"),
    }


# --- AI initiative interview ---------------------------------------------

def _interview_call(fn):
    """Run an orchestrator call and map its errors to HTTP statuses."""
    from backend.interview import orchestrator, planner
    from backend.interview.knowledge import KnowledgeError
    planner.use_phase(None)   # the phase is per request; a warm container must not carry the last one over
    try:
        return _response(200, fn(orchestrator))
    except orchestrator.InterviewError as exc:
        return _response(exc.status, {"error": exc.message})
    except KnowledgeError as exc:
        logger.exception("interview knowledge error")
        return _response(500, {"error": f"Interview configuration error: {exc}"})
    except (ValueError, TypeError) as exc:
        return _response(400, {"error": str(exc)})
    except Exception:
        logger.exception("interview call failed")
        return _response(500, {"error": "The interview hit an unexpected error. Please try again."})


def _interview_get(event, params):
    claims = _claims(event)
    if not claims["sub"]:
        return _response(401, {"error": "Sign in to use the AI initiative interview."})
    if params.get("interviews") is not None:
        if params["interviews"] != "mine":
            return _response(400, {"error": "Only interviews=mine is supported."})
        return _interview_call(lambda o: o.list_mine(claims, params.get("lang") or "en"))
    return _interview_call(lambda o: o.get(claims, params["interview"]))


_INTERVIEW_ACTIONS = {
    "interview_start": lambda o, c, p: o.start(c, p.get("company_id") or "default",
                                               p.get("language_mode") or "auto", p.get("language")),
    "interview_set_language": lambda o, c, p: o.set_language(c, p.get("initiative_id"), p.get("language_mode")),
    "interview_turn": lambda o, c, p: _shielded(p.get("message")) or o.turn(
        c, p.get("initiative_id"), p.get("message"), client_turn_id=p.get("client_turn_id")),
    "interview_card_answer": lambda o, c, p: o.card_answer(c, p.get("initiative_id"), p.get("card_id"),
                                                           p.get("answers"), client_turn_id=p.get("client_turn_id")),
    "interview_submit": lambda o, c, p: o.submit(c, p.get("initiative_id")),
    # Change one answer from the summary panel (the question comes back on its own card).
    "interview_edit_answer": lambda o, c, p: o.edit_answer(c, p.get("initiative_id"), p.get("question_id")),
    # The Copilot path: write the ready-to-paste prompts again.
    "interview_prompts_rewrite": lambda o, c, p: _interview_prompts().rewrite(c, p.get("initiative_id")),
    # Approved Power Platform initiatives: write the build guide (again), and tick a step of it off.
    "interview_pp_guide": lambda o, c, p: _interview_pp_guide().rewrite(c, p.get("initiative_id")),
    "interview_pp_step": lambda o, c, p: _interview_pp_guide().tick(c, p.get("initiative_id"), p.get("step_id"),
                                                                    p.get("done")),
    # Session 09: uploads (presigned PUT, then parse + PII gate + findings on a confirm card).
    "interview_upload_url": lambda o, c, p: _interview_uploads().upload_url(
        c, p.get("initiative_id"), p.get("filename"), p.get("size")),
    "interview_upload_done": lambda o, c, p: _interview_uploads().upload_done(
        c, p.get("initiative_id"), p.get("s3_key"), pii_confirmed=p.get("pii_confirmed") is True,
        discard=p.get("discard") is True, client_turn_id=p.get("client_turn_id")),
}


def _interview_uploads():
    from backend.interview import uploads
    return uploads


def _interview_prompts():
    from backend.interview import prompts
    return prompts


def _interview_pp_guide():
    from backend.interview import pp_guide
    return pp_guide


def _shielded(*texts):
    """Bedrock guardrail on typed text (backend/interview/shield.py): raises InterviewError when blocked; else None."""
    from backend.interview import shield
    shield.check(*texts)


def _interview_post(event, payload):
    action = _INTERVIEW_ACTIONS.get(payload.get("action"))
    if action is None:
        return _response(400, {"error": f"Unknown action {payload.get('action')!r}."})
    claims = _claims(event)
    if not claims["sub"]:
        return _response(401, {"error": "Sign in to use the AI initiative interview."})
    return _interview_call(lambda o: action(o, claims, payload))


# --- AI initiative interview, phase 2 (session 10) ------------------------
# Owner answers (public, token-protected), the reviewer console (Cognito group
# from the cognito:groups claim), employee follow-ups, re-assessment, the PDF.

def _groups(event):
    authorizer = (event.get("requestContext") or {}).get("authorizer") or {}
    claims = authorizer.get("claims") or (authorizer.get("jwt") or {}).get("claims") or {}
    return claims.get("cognito:groups")


def _is_public(event):
    """The unauthenticated /api-public resource (no Cognito authorizer; API key only)."""
    resource = event.get("resource") or (event.get("requestContext") or {}).get("resourcePath") or ""
    return resource.lstrip("/").startswith("api-public")


def _owner_call(fn):
    """Token-protected owner answers: map router errors to HTTP statuses."""
    from backend.interview import router
    from backend.interview.orchestrator import InterviewError
    try:
        return _response(200, fn(router))
    except (router.RequestError, InterviewError) as exc:   # InterviewError: the guardrail blocked the comment
        return _response(exc.status, {"error": exc.message})
    except Exception:
        logger.exception("interview owner request failed")
        return _response(500, {"error": "Something went wrong. Please try again."})


def _review_call(fn):
    from backend.interview import review
    return _interview_call(lambda _o: fn(review))


_OWNER_ACTIONS = {
    "interview_owner_answer": lambda r, p: _shielded(p.get("comment")) or r.owner_answer(
        p.get("token"), p.get("value"), p.get("comment")),
    "interview_signoff": lambda r, p: _shielded(p.get("note")) or r.signoff_answer(
        p.get("token"), p.get("outcome"), p.get("note"), p.get("conditions"), p.get("name")),
}

_REVIEW_ACTIONS = {
    "review_list": lambda r, c, p: r.review_list(c, p.get("status")),
    "review_get": lambda r, c, p: r.review_get(c, p.get("initiative_id")),
    "review_decide": lambda r, c, p: r.review_decide(c, p.get("initiative_id"), p.get("decision"),
                                                     p.get("conditions"), p.get("note"), p.get("record")),
    "review_prioritize": lambda r, c, p: r.review_prioritize(c, p.get("initiative_id"), p.get("priority"),
                                                             p.get("quarter"), p.get("note")),
    "review_signoff": lambda r, c, p: r.review_signoff(c, p.get("initiative_id"), p.get("op"), p.get("approver"),
                                                       p.get("outcome"), p.get("note"), p.get("conditions")),
    "review_override_tier": lambda r, c, p: r.review_override_tier(c, p.get("initiative_id"), p.get("tier"),
                                                                   p.get("reason")),
    "review_ask": lambda r, c, p: r.review_ask(c, p.get("initiative_id"), p.get("text")),
    "review_request_link": lambda r, c, p: r.review_request_link(c, p.get("initiative_id"), p.get("request_id")),
    "review_classify": lambda r, c, p: r.review_classify(c, p.get("initiative_id")),
    "review_similar": lambda r, c, p: r.review_similar(c, p.get("initiative_id")),
    "interview_reply": lambda r, c, p: _shielded(p.get("message")) or r.reply(c, p.get("initiative_id"),
                                                                          p.get("message")),
    "interview_reassess": lambda r, c, p: r.reassess(c, p.get("initiative_id"), p.get("changes")),
    "interview_pdf": lambda r, c, p: r.pdf_link(c, p.get("initiative_id")),
    "interview_declare": lambda r, c, p: r.declare(c, p.get("initiative_id")),
    "interview_continue": lambda r, c, p: r.continue_interview(c, p.get("initiative_id")),
}


def _phase2_post(event, payload):
    """Session 10 POST actions, or None when the action is not one of them."""
    name = payload.get("action")
    if name in _OWNER_ACTIONS:
        return _owner_call(lambda r: _OWNER_ACTIONS[name](r, payload))
    if name in _REVIEW_ACTIONS:
        # `review_lang`: the review console's language, for the text the server writes for reviewers (display only).
        claims = {**_claims(event), "groups": _groups(event), "review_lang": payload.get("lang")}
        if not claims["sub"]:
            return _response(401, {"error": "Sign in first."})
        return _review_call(lambda r: _REVIEW_ACTIONS[name](r, claims, payload))
    return None


def _public(event):
    """/api-public: only the token-protected owner calls; everything else is refused."""
    method = _method(event)
    if method == "GET":
        token = (event.get("queryStringParameters") or {}).get("owner_request")
        if not token:
            return _response(404, {"error": "Not found."})
        return _owner_call(lambda r: r.owner_view(token))
    try:
        payload = _parse_body(event)
    except Exception as exc:
        return _response(400, {"error": f"Invalid JSON body: {exc}"})
    if payload.get("action") not in _OWNER_ACTIONS:
        return _response(404, {"error": "Not found."})
    return _phase2_post(event, payload)


# --- Entry point --------------------------------------------------------

def handle(event):
    """The component's response to event, or None when the event is not one of its routes."""
    from backend.interview import background
    if background.is_event(event):   # async self-invoke: platform recommendation / Copilot prompts
        return background.handle(event)
    method = _method(event)
    if _is_public(event):
        return _public(event)
    if method == "GET":
        params = event.get("queryStringParameters") or {}
        # AI initiative interview: resume one, or list the caller's initiatives
        if params.get("interview") or params.get("interviews") is not None:
            return _interview_get(event, params)
        return None
    try:
        payload = _parse_body(event)
    except Exception:
        return None
    phase2 = _phase2_post(event, payload)
    if phase2 is not None:
        return phase2
    if str(payload.get("action") or "").startswith("interview_"):
        return _interview_post(event, payload)
    return None


def handler(event, context=None):
    """Standalone Lambda entry point (and the tests): the component's routes, else 404."""
    if _method(event) == "OPTIONS":
        return _response(200, {"ok": True})
    return handle(event) or _response(404, {"error": "Not found."})
