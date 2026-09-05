import unittest

from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetMe

from telegram_bot.ui import _last_ui_messages, present_ui, safe_delete_message


class FakeUser:
    def __init__(self, user_id: int) -> None:
        self.id = user_id


class FakeChat:
    def __init__(self, chat_id: int) -> None:
        self.id = chat_id


class FakeMessage:
    def __init__(
        self,
        user_id: int = 42,
        chat_id: int = 7,
        message_id: int = 1,
        bot=None,
    ) -> None:
        self.from_user = FakeUser(user_id)
        self.chat = FakeChat(chat_id)
        self.message_id = message_id
        self.bot = bot
        self.answers: list[FakeMessage] = []
        self.deleted = False

    async def answer(self, text: str, reply_markup=None):
        sent = FakeMessage(
            user_id=self.from_user.id,
            chat_id=self.chat.id,
            message_id=200,
            bot=self.bot,
        )
        sent.text = text
        sent.reply_markup = reply_markup
        self.answers.append(sent)
        return sent

    async def delete(self) -> None:
        self.deleted = True


class FakeBot:
    def __init__(self, *, edit_fails: bool = False, delete_fails: bool = False):
        self.edit_fails = edit_fails
        self.delete_fails = delete_fails
        self.edits: list[dict[str, object]] = []
        self.deletes: list[dict[str, int]] = []

    async def edit_message_text(self, **kwargs):
        self.edits.append(kwargs)
        if self.edit_fails:
            raise TelegramBadRequest(
                method=GetMe(), message="message to edit not found"
            )

    async def delete_message(self, **kwargs):
        self.deletes.append(kwargs)
        if self.delete_fails:
            raise TelegramBadRequest(method=GetMe(), message="message not found")


class UiPresentationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        _last_ui_messages.clear()

    def tearDown(self) -> None:
        _last_ui_messages.clear()

    async def test_reuses_previous_ui_and_deletes_reply_command(self) -> None:
        bot = FakeBot()
        source = FakeMessage(message_id=101, bot=bot)
        _last_ui_messages[(7, 42)] = 99

        sent = await present_ui(source, "Profile", bot=bot)

        self.assertIsNone(sent)
        self.assertEqual(bot.edits[0]["message_id"], 99)
        self.assertTrue(source.deleted)
        self.assertEqual(_last_ui_messages[(7, 42)], 99)

    async def test_sends_and_remembers_new_ui_when_edit_is_rejected(self) -> None:
        bot = FakeBot(edit_fails=True, delete_fails=True)
        source = FakeMessage(message_id=101, bot=bot)
        _last_ui_messages[(7, 42)] = 99

        sent = await present_ui(source, "Sets", bot=bot)

        self.assertIsNotNone(sent)
        self.assertEqual(sent.message_id, 200)
        self.assertTrue(source.deleted)
        self.assertEqual(_last_ui_messages[(7, 42)], 200)

    async def test_missing_delete_method_is_best_effort(self) -> None:
        class NoDeleteMessage:
            pass

        source = NoDeleteMessage()
        source.from_user = FakeUser(42)
        source.chat = FakeChat(7)
        source.message_id = 101
        source.bot = None

        self.assertFalse(await safe_delete_message(source))