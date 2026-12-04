import unittest

from automation.smoke import smoke


class ServiceTests(unittest.TestCase):
    def test_existing_routes(self):
        smoke(require_health=False)
