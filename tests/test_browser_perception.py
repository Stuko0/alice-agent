from tools.browser_perception import (
    api_route_for_login,
    dom_fallback,
    fingerprint_page,
    login_wall,
    observe,
    parse_snapshot,
    resolve_identity,
    truncate_snapshot,
    verification_result,
)

SNAPSHOT = """- generic [ref=e1]:
  - button "Search" [ref=e2]
  - textbox "Inspect a URL" [ref=e3]
  - link "Sitemaps" [ref=e4]
  - text: Google Search Console
"""


def test_parse_snapshot_extracts_actionable_refs():
    elements = parse_snapshot(SNAPSHOT)
    assert len(elements) >= 4
    buttons = [e for e in elements if e["role"] == "button"]
    assert buttons and buttons[0]["ref"] == "e2"
    assert buttons[0]["actionable"] is True
    assert any(e["role"] == "text" and "Search Console" in e["name"] for e in elements)


def test_observe_ranks_exact_name_first():
    results = observe(SNAPSHOT, "Sitemaps")
    assert results
    assert results[0]["name"] == "Sitemaps"
    assert results[0]["ref"] == "e4"
    assert results[0]["identity"]


def test_observe_returns_empty_for_unknown_query():
    assert observe(SNAPSHOT, "nonexistent control xyz") == []


def test_stable_identity_survives_ref_renumbering():
    a = parse_snapshot(SNAPSHOT)
    b = parse_snapshot(SNAPSHOT.replace("ref=e4", "ref=e99"))
    link_a = next(e for e in a if e["name"] == "Sitemaps")
    link_b = next(e for e in b if e["name"] == "Sitemaps")
    assert link_a["ref"] != link_b["ref"]
    from tools.browser_perception import stable_identity

    assert stable_identity(link_a) == stable_identity(link_b)


def test_dom_fallback_ranks_query_lines():
    text = "Rendimiento\nSolicitar indexación de la URL\nConfiguración"
    results = dom_fallback(text, "indexación")
    assert results[0]["name"] == "Solicitar indexación de la URL"


def test_login_wall_detects_sign_in_and_spanish():
    assert login_wall("- textbox \"Password\" [ref=e1]")["detected"] is True
    assert login_wall("Inicia sesión para continuar")["detected"] is True
    assert login_wall("- button \"Submit\" [ref=e2]") is None


def test_resolve_identity_to_current_ref():
    from tools.browser_perception import stable_identity

    old = parse_snapshot(SNAPSHOT)
    target = next(e for e in old if e["name"] == "Sitemaps")
    identity = stable_identity(target)
    new_snapshot = SNAPSHOT.replace("ref=e4", "ref=e77")
    assert resolve_identity(new_snapshot, identity) == "e77"
    assert resolve_identity(new_snapshot, "unknown") is None


def test_api_route_for_google_login():
    route = api_route_for_login('- textbox "Password" [ref=e1]',
                                "https://accounts.google.com/signin")
    assert route["service"] == "google"
    assert "google_api.py" in route["route"]


def test_truncate_snapshot_has_marker_and_counts():
    text = "\n".join(f"- button \"B{i}\" [ref=e{i}]" for i in range(200))
    shortened, meta = truncate_snapshot(text, max_chars=400)
    assert meta["truncated"] is True
    assert meta["omitted_lines"] > 0
    assert meta["total_lines"] == 200
    assert "truncated" in shortened


def test_fingerprint_and_verification():
    assert fingerprint_page("a") != fingerprint_page("b")
    same = verification_result("a", "a", before_url="u", after_url="u",
                               before_title="t", after_title="t")
    assert same["changed"] is False
    changed = verification_result("a", "b", before_url="u1", after_url="u2",
                                  before_title="t1", after_title="t2")
    assert changed["changed"] is True
    assert changed["url_changed"] is True
    assert changed["title_changed"] is True
