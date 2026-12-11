import unittest
from endpoint import normalize_endpoint


class EndpointTests(unittest.TestCase):
    def test_ip(self):
        self.assertEqual(normalize_endpoint("192.168.0.18"), "http://192.168.0.18:11434")

    def test_hostname(self):
        self.assertEqual(normalize_endpoint("homebrain"), "http://homebrain:11434")

    def test_port(self):
        self.assertEqual(normalize_endpoint("10.0.0.2:12345"), "http://10.0.0.2:12345")

    def test_url(self):
        self.assertEqual(normalize_endpoint("https://example.test/ollama/"), "https://example.test/ollama")

    def test_ipv6(self):
        self.assertEqual(normalize_endpoint("[::1]"), "http://[::1]:11434")

    def test_invalid(self):
        for value in ("", "ftp://server", "http://", "http://a:0", "http://a:99999",
                      "http://user:password@server", "http://server?q=1", "bad host"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_endpoint(value)


if __name__ == "__main__":
    unittest.main()
