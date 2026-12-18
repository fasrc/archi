"""Tests for the terms acceptance gate (issue #861).

Task 1.1: TermsSettings validation (D1) and session acceptance (D2).
"""

import re

import pytest

from src.interfaces.chat_app.terms_gate import (
    ACCEPTED_VERSION_KEY,
    TermsSettings,
    from_chat_app_config,
    has_accepted,
    record_acceptance,
)


class TestAbsentBlockIsDisabled:
    """D1 rule 1: missing/null terms block gives a disabled TermsSettings."""

    @pytest.mark.parametrize(
        "cfg",
        [
            {},
            {"terms": None},
            None,
        ],
    )
    def test_absent_block_is_disabled(self, cfg):
        settings = from_chat_app_config(cfg)

        assert settings == TermsSettings()
        assert settings.require_acceptance is False

    def test_has_accepted_is_true_when_disabled(self):
        settings = from_chat_app_config({})

        assert has_accepted({}, settings) is True


class TestEnabledBlock:
    """D1: a fully populated enabled block is parsed and stripped correctly."""

    def test_enabled_block_strips_values(self):
        cfg = {
            "terms": {
                "require_acceptance": True,
                "version": " 2026-12 ",
                "disclaimer": " D ",
                "contact": " C ",
            }
        }
        settings = from_chat_app_config(cfg)

        assert settings.require_acceptance is True
        assert settings.version == "2026-12"
        assert settings.disclaimer == "D"
        assert settings.contact == "C"

    def test_require_acceptance_false_with_no_version_is_valid(self):
        settings = from_chat_app_config({"terms": {"require_acceptance": False}})

        assert settings.require_acceptance is False
        assert settings.version is None

    def test_blank_disclaimer_gives_none(self):
        cfg = {"terms": {"require_acceptance": False, "disclaimer": "   "}}
        settings = from_chat_app_config(cfg)

        assert settings.disclaimer is None


class TestValidationErrors:
    """D1 rules 2-5: invalid terms blocks raise ValueError with the full key path."""

    @pytest.mark.parametrize(
        "cfg,path",
        [
            # rule 2: terms is not a Mapping
            ({"terms": "yes"}, "services.chat_app.terms"),
            ({"terms": ["a"]}, "services.chat_app.terms"),
            # rule 3: require_acceptance is not bool/None
            (
                {"terms": {"require_acceptance": "true", "version": "v1"}},
                "services.chat_app.terms.require_acceptance",
            ),
            (
                {"terms": {"require_acceptance": 1, "version": "v1"}},
                "services.chat_app.terms.require_acceptance",
            ),
            # rule 4: disclaimer not str/None
            (
                {"terms": {"require_acceptance": False, "disclaimer": 5}},
                "services.chat_app.terms.disclaimer",
            ),
            # rule 4: contact not str/None
            (
                {"terms": {"require_acceptance": False, "contact": ["x"]}},
                "services.chat_app.terms.contact",
            ),
            # rule 5: require_acceptance True but version absent
            (
                {"terms": {"require_acceptance": True}},
                "services.chat_app.terms.version",
            ),
            # rule 5: version is None
            (
                {"terms": {"require_acceptance": True, "version": None}},
                "services.chat_app.terms.version",
            ),
            # rule 5: version is empty string
            (
                {"terms": {"require_acceptance": True, "version": ""}},
                "services.chat_app.terms.version",
            ),
            # rule 5: version is whitespace only
            (
                {"terms": {"require_acceptance": True, "version": "   "}},
                "services.chat_app.terms.version",
            ),
            # rule 5: version is not a string
            (
                {"terms": {"require_acceptance": True, "version": 2026}},
                "services.chat_app.terms.version",
            ),
        ],
    )
    def test_invalid_block_raises_value_error(self, cfg, path):
        with pytest.raises(ValueError, match=re.escape(path)):
            from_chat_app_config(cfg)

    @pytest.mark.parametrize(
        "cfg",
        [
            {"terms": "yes"},
            {"terms": ["a"]},
        ],
    )
    def test_terms_type_error_does_not_name_sub_keys(self, cfg):
        """The message names `services.chat_app.terms` without any sub-key path."""
        sub_keys = [
            "services.chat_app.terms.version",
            "services.chat_app.terms.require_acceptance",
            "services.chat_app.terms.disclaimer",
            "services.chat_app.terms.contact",
        ]
        with pytest.raises(ValueError) as exc_info:
            from_chat_app_config(cfg)

        message = str(exc_info.value)
        for sub in sub_keys:
            assert sub not in message


class TestSessionAcceptance:
    """D2: has_accepted and record_acceptance."""

    def _enabled_settings(self, version="2026-12"):
        return from_chat_app_config(
            {"terms": {"require_acceptance": True, "version": version}}
        )

    def test_has_accepted_false_for_empty_session(self):
        settings = self._enabled_settings()

        assert has_accepted({}, settings) is False

    def test_has_accepted_true_after_record_acceptance(self):
        settings = self._enabled_settings()
        session = {}
        record_acceptance(session, settings)

        assert has_accepted(session, settings) is True

    def test_record_acceptance_sets_version_key(self):
        settings = self._enabled_settings(version="2026-12")
        session = {}
        record_acceptance(session, settings)

        assert session[ACCEPTED_VERSION_KEY] == "2026-12"

    def test_has_accepted_false_for_stale_version(self):
        settings = self._enabled_settings(version="B")
        session = {ACCEPTED_VERSION_KEY: "A"}

        assert has_accepted(session, settings) is False
