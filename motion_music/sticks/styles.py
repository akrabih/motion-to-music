"""Map wrist gestures, leg twists and footwork to Magenta controls."""
import math
from motion_music.sticks.mapping import STICKS, StickMapping, STALE_SECONDS
from motion_music.sticks.melody import CHORDS, DanceMelody
from motion_music.sticks.legs import LegSensor, CoordinatedTurns
from motion_music.sticks.gestures import HandChordGesture

LEG_DEVICES = {'SL':'M5StickC-IMU-01-L','SR':'M5StickC-IMU-01-R'}
STYLE_WATCHES = LEG_DEVICES  # Compatibility name for existing receiver/demo imports.
DEVICES = dict(STICKS,**LEG_DEVICES)


class FourDeviceMapping(StickMapping):
    def __init__(self):
        super().__init__()
        self.sample_gap = .25  # Tolerate brief scheduling gaps with four BLE streams.
        self.styles = {role:LegSensor() for role in LEG_DEVICES}
        self.leg_turns = CoordinatedTurns()
        self.style_sustain_until = 0.
        self.chord_index = 0
        self.chord_source = ''
        self.hand_chords = {role: HandChordGesture() for role in STICKS}
        self.last_hand_chord = -math.inf
        self.chord_sustain_until = 0.
        self.melody = DanceMelody()
        self.phrase_until = 0.

    @property
    def devices(self):
        return dict(self.limbs,**self.styles)

    def unavailable(self, role):
        if role in STYLE_WATCHES:
            self.styles[role] = LegSensor()
            self.leg_turns.reset()
            self.style_sustain_until = 0.
        else:
            super().unavailable(role)
            self.hand_chords[role] = HandChordGesture()
            if self.chord_source == role:
                self.chord_sustain_until = 0.

    def calibrate(self, role, now):
        if role in STYLE_WATCHES:
            self.unavailable(role)
        else:
            super().calibrate(role,now)

    def disarm(self):
        super().disarm()
        self.melody.reset()
        self.phrase_until = 0.
        self.chord_sustain_until = 0.
        self.style_sustain_until = 0.
        self.leg_turns.reset()
        for gesture in self.hand_chords.values():
            gesture.release()
        for watch in self.styles.values():
            watch.disarm()

    def feed(self, role, packet, now):
        if role not in STYLE_WATCHES:
            previous = self.limbs[role].last_sample
            super().feed(role, packet, now)
            hand = self.limbs[role]
            if self.enabled and hand.armed and hand.last_sample == now and (previous is None or now > previous):
                changed = self.hand_chords[role].update((packet.ax, packet.ay, packet.az), hand.rotation, now)
                if changed and now - self.last_hand_chord >= .65:
                    self.chord_index = (self.chord_index + 1) % len(CHORDS)
                    self.chord_source = role
                    self.last_hand_chord = now
                    self.chord_sustain_until = now + 1.2
            return
        watch = self.styles[role]
        if packet.role != (0 if role=='SL' else 1) or not all(math.isfinite(v) for v in
                (packet.ax,packet.ay,packet.az,packet.gx,packet.gy,packet.gz)):
            self.unavailable(role)
            self.styles[role].status = 'Invalid gyro data or wrong device role'
            return
        if watch.last_sample is not None:
            if now<=watch.last_sample:
                return
            if now-watch.last_sample>self.sample_gap:
                self.unavailable(role)
                watch = self.styles[role]
        watch.feed(packet,now,self.enabled)

    def tick(self, now):
        for role,watch in list(self.styles.items()):
            if watch.last_sample is not None and now-watch.last_sample>STALE_SECONDS:
                self.unavailable(role)
                self.styles[role].status = 'Leg sensor unavailable — structural changes disabled'
        style_changes,chord_changes = self.leg_turns.update(
            [self.styles[role] for role in LEG_DEVICES],now,self.enabled)
        self.style_step += style_changes
        if style_changes:
            self.style_sustain_until = now+1.2
        if chord_changes and now - self.last_hand_chord >= .45:
            self.chord_index = (self.chord_index + chord_changes) % len(CHORDS)
            self.chord_source = 'legs'
        state = super().tick(now)
        hands = [h for h in self.limbs.values() if self.enabled and h.ready and h.armed
                 and h.last_sample is not None and now-h.last_sample<=self.sample_gap]
        melody = self.melody.update(hands,self.chord_index,self.fluidity,now)
        if melody:
            self.phrase_until = now+.4
            # Brief accents must sound immediately, rather than being lost
            # behind the continuous-motion startup gate. Let release fade.
            self.volume = max(self.volume,-26+12*max(h.mapper.drive for h in hands))
            state['volume'] = self.volume
        hand_phrase = bool(hands) and (state['playing'] or now < self.phrase_until)
        hand_chord = bool(hands) and now < self.chord_sustain_until
        footwork = {role: leg for role, leg in self.styles.items()
                    if self.enabled and leg.footwork_active(now)}
        leg_energy = math.sqrt(sum(leg.energy**2 for leg in footwork.values())/2)
        style_phrase = self.enabled and now < self.style_sustain_until
        if footwork:
            state['volume'] = max(state['volume'], -29.+18.*leg_energy)
        if style_phrase:
            state['volume'] = max(state['volume'], -23.)
        if hand_chord:
            state['volume'] = max(state['volume'], -22.)
        state['playing'] = hand_phrase or hand_chord or bool(footwork) or style_phrase
        harmony = CHORDS[self.chord_index][1]
        # Left and right steps add the root and fifth below the held chord.
        # The separate pitches preserve alternating attacks in the piano roll.
        bass = [harmony[index]-12 for role, index in (('SL', 0), ('SR', 2))
                if role in footwork and now < footwork[role].step_until]
        state['notes'] = sorted(set(harmony + tuple(melody) + tuple(bass))) if state['playing'] else []
        state['guidance'] = 2.5+max(self.energy, leg_energy) if state['notes'] else 0.
        return state

    def selection_label(self, role):
        if role in LEG_DEVICES:
            return 'Leg swing {:.0f} deg/s | Twist {:+.0f} deg/s'.format(
                self.styles[role].swing_rate,self.styles[role].yaw_rate)
        return '{} phrase | Chord {} | {} attacks'.format(
            self.limbs[role].gesture.kind.upper(),CHORDS[self.chord_index][0],self.melody.attacks)
