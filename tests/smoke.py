"""Exercise a freshly seeded, disposable Compose stack without following redirects."""

from http.client import HTTPConnection

browser = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/128.0",
    "Accept-Language": "en",
}


def check(path, expected, headers):
    conn = HTTPConnection("127.0.0.1", 8000, timeout=10)
    try:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        print(path, response.status, response.getheader("Location"))
        assert response.status == expected
        if expected == 307:
            assert response.getheader("Location") == "https://example.org/"
        response.read()
    finally:
        conn.close()


if __name__ == "__main__":
    check("/abc", 307, browser)
    check("/abc", 307, browser)
    check("/abc", 404, {**browser, "Purpose": "prefetch"})
    check("/abc", 404, {"User-Agent": "TelegramBot"})
    check("/missing", 404, browser)
