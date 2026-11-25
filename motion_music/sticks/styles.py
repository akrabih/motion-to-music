"""Map Kalman-filtered wrist motion and the existing leg controls to Magenta."""
import math
from motion_music.sticks.mapping import STICKS, StickMapping, STALE_SECONDS
from motion_music.sticks.melody import CHORDS
from motion_music.sticks.wrists import MotionMelody, SCALE_NAMES, LEFT_CHORDS, FilteredChordSelector
from motion_music.sticks.kalman import WristKalmanMotion
from motion_music.sticks.legs import LegSensor, CoordinatedTurns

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
        self.last_hand_chord = -math.inf
        self.melody = MotionMelody()
        self.left_chord_motion = FilteredChordSelector()
        self.manual_chord = None
        self.chord_preview_until = 0.
        self.left_active = False
        self.wrist_motion = {role:WristKalmanMotion() for role in STICKS}

    @property
    def chord_name(self):
        return LEFT_CHORDS[self.manual_chord][0] if self.manual_chord is not None else CHORDS[self.chord_index][0]

    @property
    def harmony(self):
        return LEFT_CHORDS[self.manual_chord][1] if self.manual_chord is not None else CHORDS[self.chord_index][1]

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
            self.melody.remove(role)
            self.wrist_motion[role] = WristKalmanMotion()
            if role == 'LH':
                self.left_chord_motion = FilteredChordSelector()
                self.chord_preview_until = 0.
                self.left_active = False

    def calibrate(self, role, now):
        if role in STYLE_WATCHES:
            self.unavailable(role)
        else:
            super().calibrate(role,now)

    def disarm(self):
        super().disarm()
        self.melody.reset()
        for motion in self.wrist_motion.values():
            motion.disarm()
        self.left_chord_motion.release()
        self.chord_preview_until = 0.
        self.left_active = False
        self.style_sustain_until = 0.
        self.leg_turns.reset()
        for watch in self.styles.values():
            watch.disarm()

    def feed(self, role, packet, now):
        if role not in STYLE_WATCHES:
            previous = self.limbs[role].last_sample
            super().feed(role, packet, now)
            hand = self.limbs[role]
            fresh = hand.last_sample == now and (previous is None or now > previous)
            if fresh:
                hand.energy = hand.roughness = hand.mapper.drive = 0.
                self.wrist_motion[role].update(packet,now,self.enabled)
                hand.dynamic=self.wrist_motion[role].linear
                hand.rotation=self.wrist_motion[role].rotation
            if self.enabled and fresh:
                motion = self.wrist_motion[role]
                self.melody.feed(role,motion,now)
                if role == 'LH' and self.left_chord_motion.update(motion,now):
                    if self.manual_chord is None:
                        self.manual_chord = next(i for i,c in enumerate(LEFT_CHORDS) if c[0]==self.chord_name)
                    self.manual_chord = (self.manual_chord+1)%len(LEFT_CHORDS)
                    self.chord_preview_until = now+1.
                    self.last_hand_chord = now
                if role=='LH' and motion.stationary and now-self.left_chord_motion.last_trigger>.35:
                    self.chord_preview_until=0.
                hand.status = ('KALMAN READY / SILENT' if not motion.moving else 'PLAYING — filtered motion') if motion.ready else 'HOLD STILL — calibrating Kalman sensors'
                if role == 'LH' and (motion.moving or now<self.chord_preview_until):
                    hand.status = 'PLAYING CHORD — '+self.chord_name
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
        hands = {role:h for role,h in self.limbs.items() if self.enabled
                 and h.last_sample is not None and now-h.last_sample<=.12}
        melody = self.melody.update(hands,self.chord_index,self.fluidity,now)
        if melody:
            activity = self.wrist_motion['RH'].activity
            self.volume = max(self.volume,-24.+min(10.,activity*1.5))
            state['volume'] = self.volume
        hand_phrase = bool(melody)
        chord_preview = (self.enabled and 'LH' in hands and now<self.chord_preview_until)
        left_motion = self.wrist_motion['LH']
        self.left_active = bool(self.enabled and 'LH' in hands and
                                (chord_preview or (left_motion.ready and left_motion.armed and left_motion.moving)))
        footwork = {role: leg for role, leg in self.styles.items()
                    if self.enabled and leg.footwork_active(now)}
        leg_energy = math.sqrt(sum(leg.energy**2 for leg in footwork.values())/2)
        style_phrase = self.enabled and now < self.style_sustain_until
        if footwork:
            state['volume'] = max(state['volume'], -29.+18.*leg_energy)
        if style_phrase:
            state['volume'] = max(state['volume'], -23.)
        if self.left_active:
            state['volume'] = max(state['volume'],-18.)
        state['playing'] = hand_phrase or self.left_active or bool(footwork) or style_phrase
        harmony = self.harmony
        # Left and right steps add the root and fifth below the held chord.
        # The separate pitches preserve alternating attacks in the piano roll.
        bass = [harmony[index]-12 for role, index in (('SL', 0), ('SR', 2))
                if role in footwork and now < footwork[role].step_until]
        # Preserve the leg harmony/bass exactly; right wrist alone plays only melody.
        leg_harmony = harmony if footwork or style_phrase or self.left_active or (self.manual_chord is not None and melody) else ()
        state['notes'] = sorted(set(leg_harmony + tuple(melody) + tuple(bass))) if state['playing'] else []
        state['guidance'] = 2.5+max(self.energy, leg_energy) if state['notes'] else 0.
        return state

    def selection_label(self, role):
        if role in LEG_DEVICES:
            return 'Leg swing {:.0f} deg/s | Twist {:+.0f} deg/s'.format(
                self.styles[role].swing_rate,self.styles[role].yaw_rate)
        motion=self.wrist_motion[role]
        if not motion.ready:
            return 'Hold still for Kalman calibration'
        if role=='LH':
            return 'Chord {} | {} | {}'.format(
                self.chord_name,'PLAYING' if self.left_active else 'SILENT',
                'NEXT GESTURE READY' if self.left_chord_motion.armed else 'Settle to change chord')
        voice=self.melody.voices.get('RH')
        name=SCALE_NAMES[voice.index] if voice else SCALE_NAMES[0]
        return '{} | Motion {:.1f} | {}'.format(name,motion.activity,'PLAYING' if motion.moving else 'REST / SILENT')
