import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from odin.memory import history, list_messages, save_turn


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tenant = "tenant-1"
        self.conversation_id = uuid4()
        self.connection_mock = MagicMock()

        @contextmanager
        def fake_connection():
            yield self.connection_mock

        self.connection_context = fake_connection

    @patch("odin.memory.settings")
    def test_history_loads_recent_turns_in_chronological_order(
        self, settings_mock
    ):
        self.connection_mock.execute.return_value.fetchall.return_value = [
            {"role": "user", "content": "question"},
            {"role": "assistant", "content": "answer"},
        ]
        settings_mock.return_value = SimpleNamespace(MEMORY_TURNS=3)

        with patch("odin.memory.connection", self.connection_context):
            messages = history(self.tenant, self.conversation_id)

        self.assertEqual(len(messages), 2)
        params = self.connection_mock.execute.call_args.args[1]
        self.assertEqual(params, (self.tenant, self.conversation_id, 6))

    def test_save_turn_inserts_user_and_assistant_messages_together(self):
        with patch("odin.memory.connection", self.connection_context):
            save_turn(self.tenant, self.conversation_id, "question", "answer")

        query, params = self.connection_mock.execute.call_args.args
        self.assertIn("'user'", query)
        self.assertIn("'assistant'", query)
        self.assertEqual(
            params,
            (
                self.tenant,
                self.conversation_id,
                "question",
                self.tenant,
                self.conversation_id,
                "answer",
            ),
        )

    def test_list_messages_scopes_to_tenant_and_conversation(self):
        self.connection_mock.execute.return_value.fetchall.return_value = []
        with patch("odin.memory.connection", self.connection_context):
            self.assertEqual(
                list_messages(self.tenant, self.conversation_id),
                [],
            )

        query, params = self.connection_mock.execute.call_args.args
        self.assertIn("LIMIT 100", query)
        self.assertEqual(params, (self.tenant, self.conversation_id))


if __name__ == "__main__":
    unittest.main()
