"""Two visible hands: exact selections, separate gates, and direct controls."""

import os
os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')
import pygame

from motion_music.instrument import GATE_CLOSE, GATE_OPEN, note_name
from motion_music.motion import Motion, clamp

BG = (13, 19, 22)
PANEL = (22, 31, 35)
LINE = (44, 58, 63)
TEXT = (237, 238, 225)
MUTED = (143, 163, 165)
LIME = (208, 246, 133)
CYAN = (103, 210, 204)
ORANGE = (247, 165, 111)


class Dashboard:
    def __init__(self, runtime):
        pygame.display.init()
        pygame.font.init()
        self.screen = pygame.display.set_mode((1200, 850))
        pygame.display.set_caption('Motion to Music — Left: melody / Right: chords')
        self.runtime = runtime
        self.fonts = {}
        self.buttons = []
        self.help_open = False

    def text(self, value, x, y, size=16, color=TEXT, bold=False):
        key = (size, bold)
        if key not in self.fonts:
            self.fonts[key] = pygame.font.SysFont('Helvetica Neue,Arial', size, bold=bold)
        self.screen.blit(self.fonts[key].render(str(value), True, color), (x, y))

    def fit_text(self, value, x, y, width, size=14, color=MUTED):
        text = str(value)
        key = (size, False)
        if key not in self.fonts:
            self.fonts[key] = pygame.font.SysFont('Helvetica Neue,Arial', size)
        while text and self.fonts[key].size(text)[0] > width:
            text = text[:-2]
        self.text(text, x, y, size, color)

    def panel(self, rect):
        pygame.draw.rect(self.screen, PANEL, rect, border_radius=14)

    def button(self, label, rect, command, value=None, active=False, accent=LIME):
        rect = pygame.Rect(rect)
        self.buttons.append((rect, command, value))
        pygame.draw.rect(self.screen, accent if active else PANEL, rect, border_radius=8)
        if not active:
            pygame.draw.rect(self.screen, LINE, rect, width=1, border_radius=8)
        self.text(label, rect.x + 11, rect.y + (rect.h - 14) // 2 - 2, 14,
                  BG if active else TEXT, True)

    def handle(self):
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for rect, command, value in reversed(self.buttons):
                    if self.help_open and command != 'help':
                        continue
                    if rect.collidepoint(event.pos):
                        if command == 'help':
                            self.help_open = not self.help_open
                        else:
                            self.runtime.command(command, value)
                        break
            if event.type == pygame.KEYDOWN:
                if event.key in (pygame.K_h, pygame.K_F1):
                    self.help_open = not self.help_open
                    continue
                if event.key == pygame.K_ESCAPE:
                    self.help_open = False
                    self.runtime.command('panic')
                    continue
                shortcuts = {pygame.K_w: ('watch', None), pygame.K_d: ('demo', None),
                    pygame.K_SPACE: ('play', None), pygame.K_ESCAPE: ('panic', None),
                    pygame.K_c: ('calibrate', None), pygame.K_r: ('record', None),
                    pygame.K_m: ('mute', None), pygame.K_k: ('key', None),
                    pygame.K_s: ('scale', None), pygame.K_UP: ('octave_up', None),
                    pygame.K_t: ('test_sound', None),
                    pygame.K_DOWN: ('octave_down', None), pygame.K_i: ('inversion', None),
                    pygame.K_7: ('seventh', None), pygame.K_LEFTBRACKET: ('volume', -0.05),
                    pygame.K_RIGHTBRACKET: ('volume', 0.05)}
                if event.key in shortcuts:
                    self.runtime.command(*shortcuts[event.key])
        return True

    def hand_panel(self, hand, x, s):
        state = s.get('hands', {}).get(hand, {})
        color = LIME if hand == 'L' else CYAN
        motion = state.get('motion', Motion())
        self.panel((x, 145, 566, 493))
        self.text('LEFT HAND / MELODY' if hand == 'L' else 'RIGHT HAND / CHORDS', x + 20, 162, 19, color, True)
        ready = state.get('ready', False)
        sounding = bool(state.get('active'))
        badge = 'SOUNDING' if sounding else ('READY / SILENT' if ready else
                'CALIBRATING' if state.get('calibrating') else
                'CALIBRATE NEEDED' if state.get('fresh') else 'WAITING')
        self.text(badge, x + 363, 167, 12, color if ready else MUTED, True)
        battery = motion.battery
        bat = '—' if battery in (0, 255) else str(battery) + '%'
        self.text('{:.1f} Hz   /   BAT {}'.format(state.get('rate', 0), bat), x + 20, 195, 13, MUTED)
        self.fit_text(state.get('device', ''), x + 20, 215, 522, 12)
        if state.get('calibrating'):
            status = 'CALIBRATING: hold this wrist still for 1.5 seconds.'
        elif state.get('fresh') and state.get('calibration_error'):
            status = 'Hold still, then click CALIBRATE below.'
        elif ready and not state.get('armed'):
            status = 'Return this wrist to neutral first to arm its forward gate.'
        elif ready:
            status = 'Choose sideways. Tilt forward to sound. Neutral to stop.'
        else:
            status = state.get('status', 'Connect this watch to start.')
        self.fit_text(status, x + 20, 237, 523, 13, ORANGE if state.get('calibration_error') else TEXT)
        self.text(state.get('selected', '—'), x + 20, 266, 52, color, True)
        self.text('SELECTED NOTE' if hand == 'L' else 'SELECTED CHORD', x + 22, 325, 11, MUTED)
        notes = state.get('notes', ())
        self.text(' + '.join(note_name(n) for n in notes) if notes else 'Waiting for readings',
                  x + 210, 296, 17, TEXT)
        self.text('HELD UNTIL YOU RETURN TO NEUTRAL' if sounding else
                  'TILT FORWARD TO SOUND THE SELECTION' if ready else
                  'CONNECT AND CALIBRATE THIS HAND TO PLAY',
                  x + 20, 352, 11, color if sounding else MUTED)
        labels = state.get('labels', [])
        if labels:
            width = 526 / len(labels)
            for i, label in enumerate(labels):
                rect = (int(x + 20 + i * width), 382, int(width - 4), 43)
                selected = i == state.get('index')
                pygame.draw.rect(self.screen, color if selected else BG, rect, border_radius=6)
                self.text(label, rect[0] + 7, 396, 13 if len(label) < 5 else 11,
                          BG if selected else MUTED, True)
        self.text('TILT LEFT', x + 20, 433, 10, MUTED)
        self.text('TILT RIGHT', x + 478, 433, 10, MUTED)
        pitch = motion.pitch * (-1 if state.get('flip_gate') else 1)
        level = clamp(pitch)
        self.text('FORWARD GATE', x + 20, 464, 11, MUTED, True)
        self.text('OPEN' if sounding else 'CLOSED', x + 450, 464, 11, color if sounding else MUTED, True)
        pygame.draw.rect(self.screen, LINE, (x + 20, 488, 526, 8), border_radius=3)
        pygame.draw.rect(self.screen, color, (x + 20, 488, max(1, int(526 * level)), 8), border_radius=3)
        for threshold in (GATE_CLOSE, GATE_OPEN):
            px = x + 20 + int(526 * threshold)
            pygame.draw.line(self.screen, TEXT, (px, 484), (px, 500), width=1)
        self.text('neutral / silent', x + 20, 507, 11, MUTED)
        self.text('~18° starts sound', x + 165, 507, 11, color)
        self.text('deeper tilt = louder', x + 410, 507, 11, MUTED)
        self.button('CALIBRATE', (x + 20, 541, 155, 36), 'calibrate', hand)
        self.button('FLIP LEFT/RIGHT', (x + 185, 541, 171, 36), 'flip_roll', hand,
                    state.get('flip_roll', False), color)
        self.button('FLIP FORWARD', (x + 366, 541, 180, 36), 'flip_gate', hand,
                    state.get('flip_gate', False), color)
        if hand == 'L':
            self.text('Watch A: octave up    B: octave down', x + 20, 595, 14, color)
            self.text('OCT {:+d}'.format(state.get('octave', 0)), x + 438, 595, 13, MUTED)
        else:
            self.text('Watch A: inversion    B: triad / seventh', x + 20, 595, 14, color)
            self.text('INV ' + str(state.get('inversion', 0)), x + 462, 595, 13, MUTED)

    def draw(self):
        s = self.runtime.snapshot
        self.buttons = []
        self.screen.fill(BG)
        self.text('TWO HANDS. YOUR MUSIC.', 24, 20, 29, TEXT, True)
        self.text('LEFT selects melody. RIGHT selects chords. You control every note start and stop.',
                  25, 61, 15, MUTED)
        self.button('CONNECT BOTH  W', (718, 24, 204, 44), 'watch', active=s.get('source') == 'watch', accent=CYAN)
        self.button('DEMO  D', (934, 24, 132, 44), 'demo', active=s.get('source') == 'demo')
        self.button('HELP  H', (1078, 24, 98, 44), 'help')
        self.panel((24, 94, 1152, 36))
        if s.get('audio_error'):
            global_status = s['audio_error']
        elif s.get('muted'):
            global_status = 'LOCAL SOUND MUTED — click UNMUTE SYNTH. MIDI continues.'
        elif s.get('volume', 0.65) == 0:
            global_status = 'LOCAL VOLUME IS ZERO — press ] to raise it.'
        elif not s.get('enabled', True):
            global_status = 'PAUSED — click ENABLE SOUND, return wrists to neutral, then tilt forward.'
        else:
            global_status = s.get('status', 'Starting...')
        self.fit_text(global_status, 39, 104, 1117, 13, TEXT)
        self.hand_panel('L', 24, s)
        self.hand_panel('R', 610, s)
        self.button('KEY: ' + s.get('key', 'C'), (24, 655, 143, 42), 'key')
        self.button(s.get('scale', 'MAJOR'), (177, 655, 143, 42), 'scale')
        self.button('OCT −', (330, 655, 107, 42), 'octave_down')
        self.button('OCT +', (447, 655, 107, 42), 'octave_up')
        seventh = s.get('hands', {}).get('R', {}).get('seventh', False)
        self.button('7TH CHORDS' if seventh else 'TRIAD CHORDS', (610, 655, 172, 42), 'seventh', active=seventh, accent=CYAN)
        self.button('INVERSION', (792, 655, 152, 42), 'inversion')
        self.button('RANGE ±' + str(s.get('range', 45)) + '°', (954, 655, 222, 42), 'range')
        self.button('PAUSE ALL' if s.get('enabled', True) else 'ENABLE SOUND', (24, 713, 187, 44), 'play')
        self.button('CALIBRATE BOTH C', (221, 713, 238, 44), 'calibrate')
        self.button('SAVE RECORDING R' if s.get('recording') else 'RECORD BOTH R', (469, 713, 239, 44),
                    'record', active=s.get('recording', False), accent=ORANGE)
        self.button('UNMUTE SYNTH' if s.get('muted') else 'MUTE SYNTH M', (718, 713, 234, 44),
                    'mute', active=s.get('muted', False), accent=CYAN)
        self.button('SILENCE / ESC', (962, 713, 214, 44), 'panic')
        source = 'SIMULATED HANDS' if s.get('source') == 'demo' else 'REAL WATCH INPUT' if s.get('source') == 'watch' else 'NO INPUT SELECTED'
        self.text(source, 25, 777, 12, ORANGE if s.get('source') == 'demo' else CYAN)
        self.fit_text('AUDIO: ' + s.get('audio_device', 'Preparing...'), 340, 777, 355, 12, CYAN)
        self.button('TEST SOUND T', (718, 768, 180, 34), 'test_sound')
        self.text('VOLUME {}%  [ / ]'.format(int(s.get('volume', 0.65) * 100)), 949, 777, 12, MUTED)
        self.text('MIDI CH 1: MELODY   /   CH 2: CHORDS', 25, 808, 11, MUTED)
        self.fit_text(s.get('midi', 'Preparing MIDI'), 340, 808, 330, 11)
        pygame.draw.rect(self.screen, LINE, (950, 813, 225, 6), border_radius=2)
        pygame.draw.rect(self.screen, CYAN, (950, 813, int(225 * min(1, s.get('peak', 0) * 3)), 6), border_radius=2)
        if self.help_open:
            self.draw_help()
        pygame.display.flip()

    def draw_help(self):
        self.buttons = []
        shade = pygame.Surface((1200, 850), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 190))
        self.screen.blit(shade, (0, 0))
        self.panel((175, 130, 850, 585))
        self.text('PLAY IT WITH TWO HANDS', 205, 157, 26, LIME, True)
        instructions = [
            '1. Wear the L watch on your left wrist and R on your right.',
            '2. CONNECT BOTH. Hold both wrists comfortably still to calibrate.',
            '3. Tilt LEFT sideways to choose a melody note in its strip.',
            '4. Tilt RIGHT sideways to choose a chord in its strip.',
            '5. Tilt either wrist forward ~18° to sound that hand.',
            '6. Return that wrist toward neutral (~9°) to release its sound.',
            '7. Keep it forward and tilt sideways to change a held note/chord.',
            '',
            'If a direction feels reversed, use FLIP LEFT/RIGHT or FLIP FORWARD.',
            'C recalibrates both. Per-hand CALIBRATE affects only that wrist.',
            'KEY + MAJOR/MINOR choose your palette; the strips show exact notes.',
            'R records both hands. Esc silences everything and pauses.',
            'T tests local sound. M mutes local sound only; MIDI continues.',
        ]
        for i, line in enumerate(instructions):
            self.text(line, 205, 210 + i * 30, 16, TEXT if i < 7 else MUTED)
        self.button('CLOSE HELP  H', (751, 651, 239, 42), 'help')

    def screenshot(self, path):
        pygame.image.save(self.screen, str(path))

    def close(self):
        pygame.quit()
