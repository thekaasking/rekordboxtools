from scdownloader.freedl import classify
from scdownloader.soundcloud import Track


def track(title="Song", **fields) -> Track:
    return Track("https://soundcloud.com/a/b", title, "A", "A", 100, **fields)


def test_native_download_button():
    verdict = classify(track(downloadable=True))
    assert verdict.status == "free"
    assert verdict.links[0].kind == "soundcloud"


def test_gate_in_description_without_scheme():
    verdict = classify(track(description="grab it: hypeddit.com/abc/xyz."))
    assert verdict.status == "free"
    assert verdict.links[0].url == "https://hypeddit.com/abc/xyz"


def test_free_wording_on_the_line_above_a_link():
    verdict = classify(track(description="FREE DOWNLOAD:\n\nhttps://artist.example/get"))
    assert verdict.status == "free"


def test_shortener_is_followed():
    verdict = classify(
        track(purchase_url="https://bit.ly/x"),
        resolve=lambda url: ("https://hypeddit.com/t", False),
    )
    assert (verdict.status, verdict.links[0].kind) == ("free", "gate")


def test_store_links_are_not_free():
    verdict = classify(
        track(
            purchase_url="https://www.beatport.com/track/1",
            description="https://open.spotify.com/track/1 https://instagram.com/me",
        )
    )
    assert (verdict.status, verdict.links) == ("none", [])


def test_buy_link_on_a_track_titled_free():
    verdict = classify(
        track("Song (Free DL)", purchase_url="https://fanlink.tv/x", purchase_title="Stream")
    )
    assert verdict.status == "free"


def test_unclear_cases_ask_for_a_human():
    assert classify(track("Song [free download]")).status == "check"
    dead = classify(
        track(purchase_url="https://hypeddit.com/gone"), resolve=lambda url: (url, True)
    )
    assert dead.status == "check"


def test_gate_sc_is_unwrapped():
    url = "https://gate.sc?url=https%3A%2F%2Fhypeddit.com%2Fz&token=1"
    assert classify(track(purchase_url=url)).links[0].url == "https://hypeddit.com/z"
