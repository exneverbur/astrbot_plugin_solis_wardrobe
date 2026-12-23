"""Test standalone photo commands without starting a live chat adapter."""
import asyncio
import importlib
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


class StandaloneReplyTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        def decorator(*args, **kwargs):
            return lambda fn: fn

        filters = NS(command=decorator, event_message_type=decorator, llm_tool=decorator)
        modules = {
            'astrbot.api': NS(AstrBotConfig=dict, logger=Mock()),
            'astrbot.api.event': NS(AstrMessageEvent=object, MessageChain=list, filter=filters),
            'astrbot.api.event.filter': NS(EventMessageType=NS(ALL=1)),
            'astrbot.api.message_components': NS(Image=NS(fromFileSystem=str), Plain=str),
            'astrbot.api.star': NS(Context=object, Star=object, StarTools=object),
            'astrbot.api.web': Mock(),
        }
        # Patch only the adapter entries; re-importing NumPy after clearing sys.modules is unsafe.
        sentinel = object()
        modules['astrbot_plugin_solis_wardrobe.main'] = sentinel
        for name, stub in modules.items():
            old = sys.modules.get(name)
            if old is None:
                cls.addClassCleanup(sys.modules.pop, name, None)
            else:
                cls.addClassCleanup(sys.modules.__setitem__, name, old)
            if stub is sentinel:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = stub
        cls.plugin_class = importlib.import_module('astrbot_plugin_solis_wardrobe.main').SolisWardrobePlugin

    def setUp(self):
        self.plugin = plugin = object.__new__(self.plugin_class)
        self.cfg = {'enabled': True, 'use_llm': True, 'provider_id': 'chat'}
        plugin.storage = NS(get_settings=lambda: {'standalone_reply': self.cfg})
        plugin.solis_bridge = NS(is_linked=False, read_solis_context=AsyncMock(return_value={}))
        plugin.config = {}
        plugin.logger = Mock()
        self.chat = AsyncMock(return_value=NS(completion_text='我找个好看的角度～'))
        plugin.context = NS(get_provider_by_id=lambda pid: NS(text_chat=self.chat))
        self.actions = []

        async def generate(**kwargs):
            self.actions.append('shoot')
            await asyncio.sleep(0.05)
            return {'file_path': 'photo.png'}

        plugin.service = NS(generate_photo=generate, get_photo_presets=lambda: {'selfie': {'label': '自拍'}})
        self.event = NS(message_str='/自拍', send=AsyncMock(side_effect=self.actions.append), chain_result=list)

    async def test_concurrent_start_and_separate_completion(self):
        results = [r async for r in self.plugin.cmd_selfie(self.event)]
        self.assertEqual(self.actions, ['shoot', ['我找个好看的角度～']])
        self.assertEqual(results[0][0], 'photo.png')
        self.assertIn('还没有拍完', self.chat.await_args_list[0].kwargs['prompt'])
        self.assertNotIn('image_urls', self.chat.await_args_list[0].kwargs)
        self.assertEqual(self.chat.await_args_list[1].kwargs['image_urls'], ['photo.png'])

    async def test_disabled_and_linked_skip_announcement(self):
        for linked, enabled in [(False, False), (True, True)]:
            self.plugin.solis_bridge.is_linked = linked
            self.cfg['enabled'] = enabled
            await self.plugin._exec_photo(self.event, mode='selfie', intent='')
        self.assertEqual(self.actions, ['shoot', 'shoot'])
        self.chat.assert_not_awaited()

    async def test_fallback_and_failed_send_do_not_cancel_shoot(self):
        self.chat.side_effect = TimeoutError()
        await self.plugin._exec_photo(self.event, mode='selfie', intent='')
        self.assertIn('这就拍', self.actions[1][0])
        self.event.send.side_effect = RuntimeError('offline')
        await self.plugin._exec_photo(self.event, mode='selfie', intent='')
        self.assertEqual(self.actions.count('shoot'), 2)

    async def test_slow_reply_cancelled_when_image_ready(self):
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def slow(**kwargs):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def generate(**kwargs):
            await started.wait()
            return {"file_path": "photo.png"}

        self.chat.side_effect = slow
        self.plugin.service.generate_photo = generate
        await asyncio.wait_for(self.plugin._exec_photo(self.event, mode="selfie", intent=""), 1)
        self.assertTrue(cancelled.is_set())
        self.event.send.assert_not_awaited()
