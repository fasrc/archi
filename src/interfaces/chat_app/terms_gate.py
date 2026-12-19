"""Terms acceptance gate for the chat app (issue #861).

TermsSettings validates the ``services.chat_app.terms`` config block.
Session helpers track whether the signed-in user has accepted.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from flask import abort, jsonify, redirect, url_for

from src.utils.rbac import is_api_request

ACCEPTED_VERSION_KEY = "terms_accepted_version"


@dataclass(frozen=True)
class TermsSettings:
    require_acceptance: bool = False
    version: str | None = None
    disclaimer: str | None = None
    contact: str | None = None

    @classmethod
    def from_chat_app_config(cls, cfg: Mapping | None) -> "TermsSettings":
        return from_chat_app_config(cfg)


def from_chat_app_config(cfg: Mapping | None) -> "TermsSettings":
    # Rule 1: absent or null terms block → gate off.
    if cfg is None or not isinstance(cfg, Mapping):
        return TermsSettings()
    terms = cfg.get("terms")
    if terms is None:
        return TermsSettings()

    # Rule 2: terms must be a Mapping.
    if not isinstance(terms, Mapping):
        raise ValueError(
            "services.chat_app.terms must be a mapping, got " f"{type(terms).__name__}"
        )

    # Rule 3: require_acceptance — absent/None → False; bool → itself; else error.
    raw_req = terms.get("require_acceptance")
    if raw_req is None:
        require_acceptance = False
    elif isinstance(raw_req, bool):
        require_acceptance = raw_req
    else:
        raise ValueError(
            "services.chat_app.terms.require_acceptance must be a boolean or null, "
            f"got {type(raw_req).__name__}"
        )

    # Rule 4: disclaimer and contact — absent/None → None; str → stripped or None; else error.
    def _str_or_none(key):
        val = terms.get(key)
        if val is None:
            return None
        if not isinstance(val, str):
            raise ValueError(
                f"services.chat_app.terms.{key} must be a string or null, "
                f"got {type(val).__name__}"
            )
        stripped = val.strip()
        return stripped if stripped else None

    disclaimer = _str_or_none("disclaimer")
    contact = _str_or_none("contact")

    # Rule 5: version — required when require_acceptance is True.
    raw_ver = terms.get("version")
    if require_acceptance:
        if raw_ver is None or not isinstance(raw_ver, str) or not raw_ver.strip():
            raise ValueError(
                "services.chat_app.terms.version must be a non-empty string "
                "when require_acceptance is true"
            )
        version = raw_ver.strip()
    else:
        if isinstance(raw_ver, str):
            stripped = raw_ver.strip()
            version = stripped if stripped else None
        else:
            version = None

    return TermsSettings(
        require_acceptance=require_acceptance,
        version=version,
        disclaimer=disclaimer,
        contact=contact,
    )


def has_accepted(session, settings: TermsSettings) -> bool:
    if not settings.require_acceptance:
        return True
    return session.get(ACCEPTED_VERSION_KEY) == settings.version


def record_acceptance(session, settings: TermsSettings) -> None:
    session[ACCEPTED_VERSION_KEY] = settings.version


def terms_page_context(session, settings: TermsSettings) -> dict:
    return {
        "terms_disclaimer": settings.disclaimer,
        "terms_contact": settings.contact,
        "terms_version": settings.version,
        "terms_show_accept_form": settings.require_acceptance
        and not has_accepted(session, settings),
    }


def accept_response(session, settings: TermsSettings, submitted_version=None):
    """Record acceptance of the version that the posted form was rendered for.

    A form rendered for an earlier version (or a post with no version) sends the
    caller back to /terms, so that nobody accepts a version they never saw.
    """
    if not settings.require_acceptance:
        abort(404)
    if submitted_version != settings.version:
        return redirect(url_for("terms"))
    record_acceptance(session, settings)
    return redirect(url_for("index"))


def terms_refusal(session, settings: TermsSettings):
    """Return a refusal response if the caller has not accepted the terms, else None."""
    if has_accepted(session, settings):
        return None
    if is_api_request():
        return (
            jsonify(
                {
                    "error": "TermsNotAccepted",
                    "message": "Accept the terms at /terms before you chat",
                }
            ),
            403,
        )
    return redirect(url_for("terms"))
