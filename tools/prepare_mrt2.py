"""Apply small, exact patches to an isolated, pinned upstream checkout."""
import argparse
from pathlib import Path
import shutil
import subprocess

UPSTREAM_SHA = '694a545e4ba0b88bf1150137b129582166d3e07f'
ROOT = Path(__file__).resolve().parents[1]


def patch(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise RuntimeError('Upstream patch anchor changed: {}: {!r}'.format(path, old[:90]))
    path.write_text(text.replace(old, new, 1))


def prepare(source):
    source = Path(source)
    sha = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if sha != UPSTREAM_SHA:
        raise RuntimeError('Expected MRT2 {}, got {}'.format(UPSTREAM_SHA, sha))
    # Avoid shallow clones of every upstream branch/tag for large dependencies.
    # These archives contain the same pinned releases and are checksum verified.
    root_cmake = source / 'CMakeLists.txt'
    # This standalone build needs only the engine and Jam; configuring
    # unrelated plugin hosts downloads large SDKs that the app never uses.
    for host in ('mrt2/auv3', 'mrt2/standalone', 'collider', 'hello_mrt2', 'max', 'pd', 'sc'):
        patch(root_cmake, 'add_subdirectory(examples/{})\n'.format(host), '')
    for name, repo, version, digest in (
        ('sentencepiece', 'google/sentencepiece', 'v0.2.0',
         '9970f0a0afee1648890293321665e5b2efa04eaec9f1671fcf8048f456f5bb86'),
        ('tensorflow', 'tensorflow/tensorflow', 'v2.21.0',
         'ef3568bb4865d6c1b2564fb5689c19b6b9a5311572cd1f2ff9198636a8520921'),
    ):
        indent = '  '
        patch(root_cmake,
              '{0}GIT_REPOSITORY https://github.com/{1}.git\n{0}GIT_TAG        {2}\n'.format(indent, repo, version),
              '{0}URL https://codeload.github.com/{1}/tar.gz/refs/tags/{2}\n'
              '{0}URL_HASH SHA256={3}\n'
              '{0}DOWNLOAD_DIR "${{CMAKE_SOURCE_DIR}}/../dependency-archives"\n'
              '{0}DOWNLOAD_NAME {4}-{2}.tar.gz\n'.format(indent, repo, version, digest, name))
    # TensorFlow's own Bazel dependency pin supplies this archive and checksum.
    # Declaring it first also prevents its CMake module from cloning all history.
    patch(root_cmake, 'message(STATUS "Fetching tensorflow-lite... (this may take a long time due to repo size)")', '''FetchContent_Declare(
  eigen
  URL https://storage.googleapis.com/mirror.tensorflow.org/gitlab.com/libeigen/eigen/-/archive/dcbaf2d608f306450f1e74949eb87e9a22a7ef4b/eigen-dcbaf2d608f306450f1e74949eb87e9a22a7ef4b.tar.gz
  URL_HASH SHA256=a71517b3815984c1a8174db1ebc58a17d4f5c23c06e377bbc4a5dfc85855a516
)
FetchContent_Declare(
  ml_dtypes
  URL https://storage.googleapis.com/mirror.tensorflow.org/github.com/jax-ml/ml_dtypes/archive/00d98cd92ade342fef589c0470379abb27baebe9/ml_dtypes-00d98cd92ade342fef589c0470379abb27baebe9.tar.gz
  URL_HASH SHA256=f6e5880666661351e6cd084ac4178ddc4dabcde7e9a73722981c0d1500cf5937
)
FetchContent_Declare(
  protobuf
  URL https://codeload.github.com/protocolbuffers/protobuf/tar.gz/90b73ac3f0b10320315c2ca0d03a5a9b095d2f66
  URL_HASH SHA256=f5ba48be0fd7a32daa6900b9bbf90b1cb0af9fc696ee7d71455149898f46ee46
  DOWNLOAD_DIR "${CMAKE_SOURCE_DIR}/../dependency-archives"
  DOWNLOAD_NAME protobuf-90b73ac3f0b10320315c2ca0d03a5a9b095d2f66.tar.gz
)
message(STATUS "Fetching tensorflow-lite... (this may take a long time due to repo size)")''')
    prepare_jam(source)


def prepare_jam(source):
    jam = source / 'examples/jam'
    for name in ('MotionWatchBridge.h', 'MotionWatchBridge.mm'):
        shutil.copyfile(ROOT / 'native' / name, jam / name)
    cmake = jam / 'CMakeLists.txt'
    patch(cmake, '    JamAppController.mm\n', '    JamAppController.mm\n    MotionWatchBridge.mm\n')
    for relative in ('CMakeLists.txt', 'JamInfo.plist.in'):
        p = jam / relative
        p.write_text(p.read_text().replace('com.google.mrt2.jam', 'org.motiontomusic.jam')
                     .replace('MRT2 - Jam', 'Motion Jam'))
    cmake.write_text(cmake.read_text().replace('$ENV{HOME}/Applications/Motion Jam.app',
                                             '${CMAKE_BINARY_DIR}/Motion Jam.app'))
    app = jam / 'JamApp.mm'
    # Continuous motion has no held MIDI notes. Solo's note gate would mute it.
    patch(app, '    _soloMode.store(savedSoloMode);',
          '    _soloMode.store(NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"] ? NO : savedSoloMode);')
    patch(app, '        shared->pushAudioSamples(outL, outR, frameCount);', '''        float peak = 0.0f;
        for (AVAudioFrameCount i = 0; i < frameCount; ++i)
            peak = std::max(peak, std::max(std::abs(outL[i]), std::abs(outR[i])));
        shared->motionAudioPeak.store(peak, std::memory_order_relaxed);
        shared->pushAudioSamples(outL, outR, frameCount);''')
    patch(app, '    NSString *customResources = [[NSUserDefaults standardUserDefaults] stringForKey:@"MagentaRT_CustomResourcesPath"];',
          '''    // Start with the user's installed Jam settings, then save changes
    // under this app's own bundle ID.
    NSUserDefaults* defaults = [NSUserDefaults standardUserDefaults];
    [defaults registerDefaults:[defaults persistentDomainForName:@"com.google.mrt2.jam"] ?: @{}];
    NSString *customResources = NSProcessInfo.processInfo.environment[@"MOTION_WATCH_RESOURCES"] ?: [defaults stringForKey:@"MagentaRT_CustomResourcesPath"];
    if (customResources) [defaults setObject:customResources forKey:@"MagentaRT_CustomResourcesPath"];''')
    patch(app, '- (void)autoLoadModel {\n    NSString* modelPath = [[NSUserDefaults standardUserDefaults] stringForKey:@"Jam_ModelPath"];',
          '- (void)autoLoadModel {\n    NSString* modelPath = NSProcessInfo.processInfo.environment[@"MOTION_WATCH_MODEL"] ?: [[NSUserDefaults standardUserDefaults] stringForKey:@"Jam_ModelPath"];')
    patch(app, '- (void)setupMIDI {', '- (void)setupMIDI {\n    if (NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"]) return;')
    patch(app, '- (void)menuTogglePlayStop:(id)sender {', '- (void)menuTogglePlayStop:(id)sender {\n    if (NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"]) { [_controller toggleMotionPlaying]; return; }')
    patch(app, '- (void)applicationWillTerminate:(NSNotification*)notification {',
          '- (void)applicationWillTerminate:(NSNotification*)notification {\n    [_controller stopMotionBridge];')
    controller = jam / 'JamAppController.mm'
    patch(controller, '            BOOL solo = valueVal.boolValue;',
          '            BOOL solo = NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"] ? NO : valueVal.boolValue;')
    patch(controller, '#import "JamAppController.h"', '#import "JamAppController.h"\n#import "MotionWatchBridge.h"')
    patch(controller, '    BOOL _isPlaying;\n', '    BOOL _isPlaying;\n    MotionWatchBridge* _motionBridge;\n    BOOL _motionUIReady;\n    BOOL _motionPromptsReady;\n')
    patch(controller, '        if (isDevServerRunning()) {', '        if (!NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"] && isDevServerRunning()) {')
    patch(controller, '    if (_metricsTimer) [_metricsTimer invalidate];', '''    if (!_motionBridge && NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"]) {
        __weak JamAppController* weakSelf = self;
        _motionBridge = [[MotionWatchBridge alloc] initWithEngine:self.engine ready:^BOOL {
            JamAppController* owner = weakSelf;
            return owner && owner->_motionUIReady && owner->_motionPromptsReady;
        } controls:^NSDictionary* {
            JamAppController* owner = weakSelf;
            if (!owner) return @{};
            return @{@"volume": @(owner.engine->get_volume_db()),
                     @"guidance": @([owner readParamFromEngine:4]),
                     @"solo_mode": @(owner.soloMode && owner.soloMode->load(std::memory_order_relaxed)),
                     @"audio_peak": @(owner.sharedState ? owner.sharedState->motionAudioPeak.load(std::memory_order_relaxed) : 0.0f),
                     @"temperature": @([owner readParamFromEngine:0]),
                     @"topk": @([owner readParamFromEngine:1]),
                     @"chaos": @(MIN(1.0f, MAX(0.0f, ([owner readParamFromEngine:0] <= 1.0f
                         ? [owner readParamFromEngine:0] - 0.5f
                         : 0.5f + ([owner readParamFromEngine:0] - 1.0f) / 2.0f)))),
                     @"prompt": owner->_currentPromptText ?: @""};
        } update:^(NSDictionary* state) {
            JamAppController* owner = weakSelf;
            if (!owner) return;
            NSArray* notes = state[@"activeNotes"];
            if (notes && owner.sharedState) {
                for (int n = 0; n < 128; ++n)
                    owner.sharedState->midiNotes[n].store([notes containsObject:@(n)], std::memory_order_relaxed);
            }
            NSNumber* guidance = state[@"motionGuidance"];
            if (guidance && owner.cfgNotesSliderValue)
                owner.cfgNotesSliderValue->store(guidance.floatValue, std::memory_order_relaxed);
            owner->_isPlaying = [state[@"isPlaying"] boolValue];
            [owner sendStateUpdate:state];
        }];
    }
    if (_metricsTimer) [_metricsTimer invalidate];''')
    patch(controller, '// ─── Metrics polling (25 Hz)', '''- (void)stopMotionBridge { [_motionBridge stop]; _motionBridge = nil; }
- (void)toggleMotionPlaying { [_motionBridge requestPlaying:!_isPlaying]; }

// ─── Metrics polling (25 Hz)''')
    patch(controller, '        if ([promptsArray isKindOfClass:[NSArray class]] && self.engine) {',
          '        if ([promptsArray isKindOfClass:[NSArray class]] && self.engine) {\n            _motionPromptsReady = promptsArray.count > 0;')
    patch(controller, '    else if ([type isEqualToString:@"uiReady"]) {',
          '    else if ([type isEqualToString:@"uiReady"]) {\n        _motionUIReady = YES;')
    patch(controller, '    NSString* type = body[@"type"];', '''    NSString* type = body[@"type"];
    if (_motionBridge && [type isEqualToString:@"kbdNote"]) return;
    if (_motionBridge && [type isEqualToString:@"togglePlay"]) {
        [_motionBridge requestPlaying:body[@"value"] ? [body[@"value"] boolValue] : !_isPlaying];
        return;
    }''')
    patch(controller, "    state[@\"prompt\"] = savedPrompt ?: @\"\";",
          "    state[@\"prompt\"] = NSProcessInfo.processInfo.environment[@\"MOTION_ACCOMPANIMENT_PROMPT\"] ?: savedPrompt ?: @\"\";")
    patch(controller, "        NSString* promptToUse = _currentPromptText.length > 0 ? _currentPromptText\n                                : (savedPrompt.length > 0 ? savedPrompt : @\"\");",
          "        NSString* promptToUse = _currentPromptText.length > 0 ? _currentPromptText\n                                : (NSProcessInfo.processInfo.environment[@\"MOTION_ACCOMPANIMENT_PROMPT\"] ?: savedPrompt ?: @\"\");")
    patch(controller, "                    [[NSUserDefaults standardUserDefaults] setObject:prompt forKey:@\"Jam_Prompt\"];",
          "                    if (!NSProcessInfo.processInfo.environment[@\"MOTION_ACCOMPANIMENT_PROMPT\"])\n                        [[NSUserDefaults standardUserDefaults] setObject:prompt forKey:@\"Jam_Prompt\"];")
    header = jam / 'JamAppController.h'
    patch(header, 'struct JamSharedState {',
          'struct JamSharedState {\n    std::atomic<float> motionAudioPeak{0.0f};')
    patch(header, '- (void)restoreSavedParams;', '- (void)restoreSavedParams;\n- (void)stopMotionBridge;\n- (void)toggleMotionPlaying;')
    ui = jam / 'ui/src/App.tsx'
    patch(ui, 'direction: 1 | -1', 'direction: number')
    patch(ui, '    let nextIndex = rockerIndex + direction;', '    let nextIndex = ((rockerIndex + direction) % list.length + list.length) % list.length;')
    patch(ui, '  const handleRockerLeft =', '''  const motionNavigate = useRef(navigatePreset);
  motionNavigate.current = navigatePreset;
  const motionStyleStep = useRef(0);
  const [motionChaos, setMotionChaos] = useState(0.5);

  const handleRockerLeft =''')
    patch(ui, '    window.updateState = (state: any) => {', '''    window.updateState = (state: any) => {
      if (typeof state.motionChaos === 'number') setMotionChaos(state.motionChaos);
      if (Number.isInteger(state.motionStyleStep) && promptInitialized.current) {
        const delta = state.motionStyleStep - motionStyleStep.current;
        motionStyleStep.current = state.motionStyleStep;
        if (delta) motionNavigate.current(delta);
      }''')
    patch(ui, '''          <MidiSelector
            midiSources={midiSources}
            keyboardMidiEnabled={keyboardMidiEnabled}
            onSelectSource={(endpoint) => post({ type: 'selectMidiSource', endpoint })}
            midiActive={activeNotes.length > 0}
          />''', '''          <span style={{ fontSize: 12, letterSpacing: 1, color: '#8ef0e8' }}>
            MOTION INPUT · FOUR DEVICES
          </span>''')
    # The dedicated hand-controller UI has no MIDI selector; remove its unused bindings.
    patch(ui, 'MagentaDropdown, MidiSelector,', 'MagentaDropdown,')
    patch(ui, '  const selectedMidiValue = keyboardMidiEnabled ? 0 : (midiSources.find(s => s.connected)?.endpoint ?? 0xFFFFFFFF);', '')


    patch(ui, '                label="Chaos"', '                label="Chaos"\n                value={motionChaos}')
    elastic = jam / 'ui/src/JamSliderElastic.tsx'
    patch(elastic, '  label: string;', '  label: string;\n  value?: number;')
    patch(elastic, '  label,\n', '  label,\n  value,\n')
    patch(elastic, '  // Keep ref in sync for animation callback', """  useEffect(() => {
    if (value === undefined) return;
    if (animRef.current) cancelAnimationFrame(animRef.current);
    animRef.current = null;
    const next = Math.max(0, Math.min(1, value));
    setFraction(next);
    fractionRef.current = next;
  }, [value]);

  // Keep ref in sync for animation callback""")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    prepare(parser.parse_args().source)
