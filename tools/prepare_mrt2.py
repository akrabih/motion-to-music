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
    # Caller resets only this tool-owned cache, never a user's working checkout.
    for name in ('MotionWatchBridge.h', 'MotionWatchBridge.mm'):
        shutil.copyfile(ROOT / 'native' / name, source / 'examples/collider' / name)
    cmake = source / 'examples/collider/CMakeLists.txt'
    patch(cmake, '    ColliderAppController.mm\n', '    ColliderAppController.mm\n    MotionWatchBridge.mm\n')
    # Build/deploy to a distinct bundle; existing Jam and Collider are untouched.
    for relative in ('examples/collider/CMakeLists.txt', 'examples/collider/ColliderInfo.plist.in'):
        p = source / relative
        p.write_text(p.read_text().replace('com.google.mrt2.collider', 'org.motiontomusic.collider')
                     .replace('MRT2 - Collider', 'Motion Collider'))
    cmake.write_text(cmake.read_text().replace('$ENV{HOME}/Applications/Motion Collider.app',
                                             '${CMAKE_BINARY_DIR}/Motion Collider.app'))
    app = source / 'examples/collider/ColliderApp.mm'
    patch(app, '    NSString *customResources = [[NSUserDefaults standardUserDefaults] stringForKey:@"MagentaRT_CustomResourcesPath"];',
          '    NSString *customResources = NSProcessInfo.processInfo.environment[@"MOTION_WATCH_RESOURCES"] ?: [[NSUserDefaults standardUserDefaults] stringForKey:@"MagentaRT_CustomResourcesPath"];\n    if (customResources) [[NSUserDefaults standardUserDefaults] setObject:customResources forKey:@"MagentaRT_CustomResourcesPath"];')
    patch(app, '- (void)autoLoadModel {\n    NSString* modelPath = [[NSUserDefaults standardUserDefaults] stringForKey:@"Collider_ModelPath"];',
          '- (void)autoLoadModel {\n    NSString* modelPath = NSProcessInfo.processInfo.environment[@"MOTION_WATCH_MODEL"] ?: [[NSUserDefaults standardUserDefaults] stringForKey:@"Collider_ModelPath"];')
    patch(app, '- (void)menuTogglePlayStop:(id)sender {', '- (void)menuTogglePlayStop:(id)sender {\n    if (NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"]) return;')
    patch(app, '- (void)setupMIDI {', '- (void)setupMIDI {\n    if (NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"]) return;')
    patch(app, '- (void)applicationWillTerminate:(NSNotification*)notification {',
          '- (void)applicationWillTerminate:(NSNotification*)notification {\n    [self->_controller stopMotionBridge];')
    controller = source / 'examples/collider/ColliderAppController.mm'
    patch(controller, '        if (isDevServerRunning()) {', '        if (!NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"] && isDevServerRunning()) {')
    patch(controller, '#import "ColliderAppController.h"', '#import "ColliderAppController.h"\n#import "MotionWatchBridge.h"')
    patch(controller, '    BOOL _isPlaying;\n', '    BOOL _isPlaying;\n    MotionWatchBridge* _motionBridge;\n    BOOL _motionUIReady;\n    BOOL _motionPromptsReady;\n')
    patch(controller, '    if (_metricsTimer) [_metricsTimer invalidate];', '''    if (!_motionBridge && NSProcessInfo.processInfo.environment[@"MOTION_WATCH_TOKEN"]) {
        __weak ColliderAppController* weakSelf = self;
        _motionBridge = [[MotionWatchBridge alloc] initWithEngine:self.engine ready:^BOOL {
            ColliderAppController* strongSelf = weakSelf;
            return strongSelf && strongSelf->_motionUIReady && strongSelf->_motionPromptsReady;
        } update:^(NSDictionary* state) {
            [weakSelf sendStateUpdate:state];
        }];
    }
    if (_metricsTimer) [_metricsTimer invalidate];''')
    patch(controller, '// ─── Parameter bridging', '- (void)stopMotionBridge { [_motionBridge stop]; _motionBridge = nil; }\n\n// ─── Parameter bridging')
    patch(controller, '        if ([promptsArray isKindOfClass:[NSArray class]] && self.engine) {',
          '        if ([promptsArray isKindOfClass:[NSArray class]] && self.engine) {\n            _motionPromptsReady = NO;\n            for (NSDictionary* p in promptsArray) { if ([p[@"text"] length] > 0) _motionPromptsReady = YES; }')
    patch(controller, '    else if ([type isEqualToString:@"uiReady"]) {',
          '    else if ([type isEqualToString:@"uiReady"]) {\n        _motionUIReady = YES;')
    # The standalone session's dashboard owns transport and notes. Do not let
    # incidental keyboard input add unowned notes to the same inference engine.
    patch(controller, '    NSString* type = body[@"type"];', '''    NSString* type = body[@"type"];
    if (_motionBridge && ([type isEqualToString:@"noteOn"] || [type isEqualToString:@"noteOff"] ||
                          [type isEqualToString:@"kbdNote"] || [type isEqualToString:@"togglePlay"])) return;''')
    header = source / 'examples/collider/ColliderAppController.h'
    patch(header, '- (void)restoreSavedParams;', '- (void)restoreSavedParams;\n- (void)stopMotionBridge;')
    ui = source / 'examples/collider/ui/src/App.tsx'
    patch(ui, '    window.updateState = (state: any) => {', '''    window.updateState = (state: any) => {
      if (Array.isArray(state.motionXY) && state.motionXY.length === 2) {
        const rect = collisionBoundaryRef.current?.getBoundingClientRect();
        if (rect && rect.width > 0 && rect.height > 0) {
          const pad = 30;
          setListener({
            x: rect.left + pad + state.motionXY[0] * Math.max(0, rect.width - 2 * pad),
            y: rect.top + pad + state.motionXY[1] * Math.max(0, rect.height - 2 * pad),
          });
        }
      }''')
    # Deterministic initial prompts rather than a different random setup per run.
    patch(ui, 'const INITIAL_PROMPT_LABELS = SHUFFLED_SUGGESTIONS.slice(0, 3);',
          "const INITIAL_PROMPT_LABELS = ['Polka Accordion', 'Ambient Pad Synthesizer', 'Cavernous Endless Reverb Electric Guitar Swells'];")
    patch(ui, '        physicsSpeed={physicsSpeed}', '        physicsEnabled={false}\n        physicsSpeed={physicsSpeed}')
    spec = source / 'examples/collider/.agents/rules/collider_interactions.md'
    spec.write_text(spec.read_text() + '''\n## Four-watch performance variant\n\n- Left wrist tilt moves the white listener horizontally and vertically; neutral holds position.\n- Right wrist and left leg select notes/chords while released, then lock them on forward tilt until neutral.\n- Right leg controls note guidance; it does not crossfade audio streams.\n- The separate watch dashboard owns transport. Generation starts after model/UI readiness and watch calibration.\n- Loss of controller updates pauses generation and releases all held notes.\n- Prompt positions remain still after dragging; throwing is disabled in the watch variant.\n''')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    prepare(parser.parse_args().source)
