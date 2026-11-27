import unittest

from direct_mcp import infer_image_query, parse_direct_mcp_mention, resolve_direct_mcp_call


class DirectMcpTests(unittest.TestCase):
    def setUp(self):
        self.servers = {
            "web-research": {},
            "music": {},
            "image-search": {},
            "github": {"enabled": False},
        }

    def test_only_a_leading_configured_mention_selects_direct_mode(self):
        self.assertEqual(
            parse_direct_mcp_mention("@web-research release notes", self.servers),
            ("web-research", "release notes"),
        )
        self.assertEqual(parse_direct_mcp_mention("@MUSIC pause", self.servers), ("music", "pause"))
        self.assertEqual(parse_direct_mcp_mention("@github list repos", self.servers), ("github", "list repos"))
        self.assertIsNone(parse_direct_mcp_mention("ask about @music later", self.servers))
        self.assertIsNone(parse_direct_mcp_mention("@unknown search", self.servers))

    def test_web_research_maps_query_without_model_routing(self):
        self.assertEqual(
            resolve_direct_mcp_call("web-research", "release notes"),
            ("web_search", {"query": "release notes", "max_sources": 6, "max_images": 4}),
        )

    def test_image_search_maps_query_to_image_tool(self):
        self.assertEqual(
            resolve_direct_mcp_call("image-search", "mountain landscapes"),
            ("search_images", {"query": "mountain landscapes", "max_results": 12, "safe_search": "Moderate"}),
        )

    def test_missing_image_query_can_be_recovered_from_user_request(self):
        self.assertEqual(infer_image_query("show me ana de aramas pics"), "ana de aramas")
        self.assertEqual(infer_image_query("Could you find pictures of Minecraft?"), "Minecraft")
        self.assertIsNone(infer_image_query("show me some pics"))

    def test_music_maps_playback_commands_deterministically(self):
        self.assertEqual(resolve_direct_mcp_call("music", "play music Green Day"), ("play_music", {"query": "Green Day"}))
        self.assertEqual(resolve_direct_mcp_call("music", "pause music"), ("pause_music", {"action": "pause"}))
        self.assertEqual(resolve_direct_mcp_call("music", "resume"), ("pause_music", {"action": "resume"}))
        self.assertEqual(resolve_direct_mcp_call("music", "stop"), ("stop_music", {}))
        self.assertIsNone(resolve_direct_mcp_call("music", ""))


if __name__ == "__main__":
    unittest.main()
