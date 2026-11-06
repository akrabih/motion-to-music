"""Interaction checks for the native window, without devices or audio."""

import os
os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pygame

from motion_music.dashboard import Dashboard


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.runtime = SimpleNamespace(snapshot={}, command=Mock())
        self.window = Dashboard(self.runtime)
        pygame.event.clear()

    def tearDown(self):
        self.window.close()

    def click(self, position):
        pygame.event.post(pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, button=1, pos=position))

    def key(self, key):
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))

    def test_help_blocks_clicks_on_hidden_controls(self):
        self.window.draw()
        hidden_control = next(rect for rect, command, hand in self.window.buttons
                              if command == 'calibrate' and hand == 'L')
        self.window.help_open = True
        self.window.draw()
        self.click(hidden_control.center)
        self.window.handle()
        self.runtime.command.assert_not_called()
        self.assertTrue(self.window.help_open)
        self.assertTrue(all(command == 'help' for _, command, _ in self.window.buttons))

    def test_open_help_then_click_same_event_batch_is_also_modal(self):
        self.window.draw()
        hidden_control = next(rect for rect, command, hand in self.window.buttons
                              if command == 'calibrate' and hand == 'R')
        # The event guard matters before draw() can replace the old hitboxes.
        self.key(pygame.K_h)
        self.click(hidden_control.center)
        self.window.handle()
        self.assertTrue(self.window.help_open)
        self.runtime.command.assert_not_called()

    def test_help_close_button_closes_without_command(self):
        self.window.help_open = True
        self.window.draw()
        close_button = next(rect for rect, command, _ in self.window.buttons
                            if command == 'help')
        self.click(close_button.center)
        self.window.handle()
        self.assertFalse(self.window.help_open)
        self.runtime.command.assert_not_called()

    def test_escape_panics_and_closes_help(self):
        self.window.help_open = True
        self.key(pygame.K_ESCAPE)
        self.window.handle()
        self.assertFalse(self.window.help_open)
        self.runtime.command.assert_called_once_with('panic')

    def test_escape_panics_when_help_is_closed(self):
        self.key(pygame.K_ESCAPE)
        self.window.handle()
        self.runtime.command.assert_called_once_with('panic')

    def test_ready_but_unarmed_hand_gets_neutral_guidance(self):
        self.runtime.snapshot = {'hands': {'L': {
            'ready': True, 'fresh': True, 'armed': False,
        }}}
        with patch.object(self.window, 'fit_text') as draw_text:
            self.window.hand_panel('L', 24, self.runtime.snapshot)
        messages = [call.args[0] for call in draw_text.call_args_list]
        self.assertTrue(any('neutral' in message and 'arm' in message for message in messages))

    def test_ready_armed_hand_gets_playing_guidance(self):
        self.runtime.snapshot = {'hands': {'L': {
            'ready': True, 'fresh': True, 'armed': True,
        }}}
        with patch.object(self.window, 'fit_text') as draw_text:
            self.window.hand_panel('L', 24, self.runtime.snapshot)
        messages = [call.args[0] for call in draw_text.call_args_list]
        self.assertTrue(any('Tilt forward to sound' in message for message in messages))
        self.assertFalse(any('first to arm' in message for message in messages))


if __name__ == '__main__':
    unittest.main()
