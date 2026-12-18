"""Tests for the terms acceptance gate (issue #861).

Task 1.1: TermsSettings validation (D1) and session acceptance (D2).
Task 2.1: Gate on the three chat routes (D3, D4, D7).
"""

import ast
import re
from pathlib import Path

import pytest
from flask import Flask

import src.interfaces.chat_app.app as app_module
import src.interfaces.chat_app.terms_gate as terms_gate
from src.interfaces.chat_app.app import FlaskAppWrapper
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


# ── Task 2.1 — Gate on the three chat routes ─────────────────────────────────


def _wrapper(settings, auth_enabled=True):
    wrapper = object.__new__(FlaskAppWrapper)
    wrapper.auth_enabled = auth_enabled
    wrapper.sso_enabled = False
    wrapper.terms_settings = settings
    return wrapper


def _app(wrapper):
    app = Flask(app_module.__name__)
    app.secret_key = "test-secret"
    ran = []

    @app.route("/login")
    def login():
        return "login page", 200

    @app.route("/terms")
    def terms():
        return "terms page", 200

    def chat_view():
        ran.append("chat")
        return "chat page", 200

    def api_view():
        ran.append("api")
        return "ok", 200

    def stream_view():
        ran.append("stream")
        return "ok", 200

    app.add_url_rule(
        "/chat", "index", wrapper.require_auth(wrapper.require_terms(chat_view))
    )
    app.add_url_rule(
        "/api/get_chat_response",
        "get_chat_response",
        wrapper.require_auth(wrapper.require_terms(api_view)),
        methods=["POST"],
    )
    app.add_url_rule(
        "/api/get_chat_response_stream",
        "get_chat_response_stream",
        wrapper.require_auth(wrapper.require_terms(stream_view)),
        methods=["POST"],
    )
    return app, ran


def _login(client):
    with client.session_transaction() as sess:
        sess["logged_in"] = True


_ENABLED = TermsSettings.from_chat_app_config(
    {"terms": {"require_acceptance": True, "version": "2026-12"}}
)


class TestGateOff:
    """Gate disabled (TermsSettings()) — chat routes pass through."""

    def setup_method(self):
        wrapper = _wrapper(TermsSettings())
        app, self.ran = _app(wrapper)
        self.client = app.test_client()
        _login(self.client)

    def test_chat_is_200(self):
        assert self.client.get("/chat").status_code == 200

    def test_api_chat_response_is_200(self):
        assert self.client.post("/api/get_chat_response", json={}).status_code == 200

    def test_api_chat_response_stream_is_200(self):
        assert (
            self.client.post("/api/get_chat_response_stream", json={}).status_code
            == 200
        )

    def test_api_chat_response_never_403(self):
        assert self.client.post("/api/get_chat_response", json={}).status_code != 403

    def test_api_chat_response_stream_never_403(self):
        assert (
            self.client.post("/api/get_chat_response_stream", json={}).status_code
            != 403
        )


class TestGateOnNotAccepted:
    """Gate enabled, signed in, terms not accepted."""

    def setup_method(self):
        wrapper = _wrapper(_ENABLED)
        app, self.ran = _app(wrapper)
        self.client = app.test_client()
        _login(self.client)

    def test_chat_redirects_to_terms(self):
        resp = self.client.get("/chat")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/terms")

    def test_api_chat_response_is_403(self):
        resp = self.client.post("/api/get_chat_response", json={})
        assert resp.status_code == 403
        assert resp.get_json() == {
            "error": "TermsNotAccepted",
            "message": "Accept the terms at /terms before you chat",
        }

    def test_api_chat_response_stream_is_403(self):
        resp = self.client.post("/api/get_chat_response_stream", json={})
        assert resp.status_code == 403
        assert resp.get_json() == {
            "error": "TermsNotAccepted",
            "message": "Accept the terms at /terms before you chat",
        }

    def test_chat_response_view_did_not_run(self):
        self.client.post("/api/get_chat_response", json={})
        assert "api" not in self.ran

    def test_chat_response_stream_view_did_not_run(self):
        self.client.post("/api/get_chat_response_stream", json={})
        assert "stream" not in self.ran


class TestGateOnSignedOut:
    """Gate enabled, auth on, signed out — require_auth wins before require_terms."""

    def setup_method(self):
        wrapper = _wrapper(_ENABLED, auth_enabled=True)
        app, self.ran = _app(wrapper)
        self.client = app.test_client()

    def test_chat_redirects_to_login(self):
        resp = self.client.get("/chat")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/login")

    def test_api_chat_response_is_401_not_403(self):
        resp = self.client.post("/api/get_chat_response", json={})
        assert resp.status_code == 401


class TestGateOnAccepted:
    """Gate enabled — session acceptance state determines access."""

    def _client_with_session_version(self, session_version):
        wrapper = _wrapper(_ENABLED)
        app, ran = _app(wrapper)
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["logged_in"] = True
            sess[ACCEPTED_VERSION_KEY] = session_version
        return client

    def test_chat_is_200_when_accepted(self):
        assert (
            self._client_with_session_version("2026-12").get("/chat").status_code == 200
        )

    def test_chat_redirects_when_version_stale(self):
        resp = self._client_with_session_version("A").get("/chat")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/terms")


class TestGateOnAuthOff:
    """Gate on, auth disabled: gate is independent of auth."""

    def test_chat_redirects_to_terms_when_auth_off(self):
        wrapper = _wrapper(_ENABLED, auth_enabled=False)
        app, ran = _app(wrapper)
        client = app.test_client()
        resp = client.get("/chat")
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/terms")


# ── AST helpers ───────────────────────────────────────────────────────────────


def _handler_expr_for_route(source, route):
    """Return ast.unparse of the handler argument for a route's add_endpoint call."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_endpoint"
            and len(node.args) >= 3
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == route
        ):
            return ast.unparse(node.args[2])
    return None


def _assert_chat_handler_wrapped(source):
    actual = _handler_expr_for_route(source, "/chat")
    assert actual == "self.require_auth(self.require_terms(self.index))"


def _init_line_numbers(source):
    """Return (chat_app_config_line, terms_settings_line, first_add_endpoint_line) for FlaskAppWrapper.__init__."""
    tree = ast.parse(source)
    for cls_node in ast.walk(tree):
        if not (
            isinstance(cls_node, ast.ClassDef) and cls_node.name == "FlaskAppWrapper"
        ):
            continue
        for func_node in cls_node.body:
            if not (
                isinstance(func_node, ast.FunctionDef) and func_node.name == "__init__"
            ):
                continue
            chat_app_line = None
            terms_settings_line = None
            first_add_endpoint_line = None
            for node in ast.walk(func_node):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if (
                            isinstance(target, ast.Attribute)
                            and target.attr == "chat_app_config"
                        ):
                            chat_app_line = node.lineno
                        if (
                            isinstance(target, ast.Attribute)
                            and target.attr == "terms_settings"
                        ):
                            if "TermsSettings.from_chat_app_config" in ast.unparse(
                                node.value
                            ):
                                terms_settings_line = node.lineno
                if (
                    isinstance(node, ast.Expr)
                    and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Attribute)
                    and node.value.func.attr == "add_endpoint"
                ):
                    if (
                        first_add_endpoint_line is None
                        or node.lineno < first_add_endpoint_line
                    ):
                        first_add_endpoint_line = node.lineno
            return chat_app_line, terms_settings_line, first_add_endpoint_line
    return None, None, None


def _assert_init_ordering(source):
    cfg_line, ts_line, ep_line = _init_line_numbers(source)
    assert cfg_line is not None, "self.chat_app_config assignment not found in __init__"
    assert ts_line is not None, "self.terms_settings assignment not found in __init__"
    assert ep_line is not None, "add_endpoint call not found in __init__"
    assert cfg_line < ts_line < ep_line


class TestAstRouteRegistration:
    """D7: chat routes use require_auth(require_terms(...)), /terms stays unwrapped."""

    _SOURCE = Path(app_module.__file__).read_text()

    @pytest.mark.parametrize(
        "route,expected",
        [
            ("/chat", "self.require_auth(self.require_terms(self.index))"),
            (
                "/api/get_chat_response",
                "self.require_auth(self.require_terms(self.get_chat_response))",
            ),
            (
                "/api/get_chat_response_stream",
                "self.require_auth(self.require_terms(self.get_chat_response_stream))",
            ),
            ("/terms", "self.require_auth(self.terms)"),
        ],
    )
    def test_handler_shape(self, route, expected):
        assert _handler_expr_for_route(self._SOURCE, route) == expected

    def test_missing_require_terms_is_caught(self):
        source = 'self.add_endpoint("/chat", "index", self.require_auth(self.index))'
        with pytest.raises(AssertionError):
            _assert_chat_handler_wrapped(source)


class TestAstInitOrdering:
    """D7: terms_settings is assigned in __init__ after chat_app_config and before the first route."""

    def test_ordering_in_app_module(self):
        source = Path(app_module.__file__).read_text()
        _assert_init_ordering(source)

    def test_swapped_order_is_caught(self):
        source = """
class FlaskAppWrapper:
    def __init__(self):
        self.terms_settings = TermsSettings.from_chat_app_config(self.chat_app_config)
        self.chat_app_config = self.config["services"]["chat_app"]
        self.add_endpoint("/chat", "index", self.require_auth(self.index))
"""
        with pytest.raises(AssertionError):
            _assert_init_ordering(source)


class TestTermsSettingsImport:
    """D7: app.py re-exports TermsSettings so the same class is used throughout."""

    def test_app_module_terms_settings_is_terms_gate_class(self):
        assert app_module.TermsSettings is terms_gate.TermsSettings
