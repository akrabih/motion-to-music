// Local four-watch adapter for Magenta RealTime 2 Jam. See THIRD_PARTY.md.
#import "MotionWatchBridge.h"
#include <arpa/inet.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#include <cmath>

@implementation MotionWatchBridge {
    magentart::core::RealtimeRunner* _engine;
    int _socket;
    NSString* _token;
    NSTimer* _timer;
    BOOL (^_ready)(void);
    NSDictionary* (^_controls)(void);
    void (^_update)(NSDictionary*);
    uint64_t _sequence;
    uint64_t _transportSequence;
    uint64_t _controllerRequestSequence;
    BOOL _transportEnabled;
    NSTimeInterval _lastPacket;
    BOOL _notes[128];
    BOOL _boostingDrums;
    float _drumsBaseline;
    float _drumsApplied;
}

- (instancetype)initWithEngine:(magentart::core::RealtimeRunner*)engine
                         ready:(BOOL (^)(void))ready
                      controls:(NSDictionary* (^)(void))controls
                        update:(void (^)(NSDictionary*))update {
    if (!(self = [super init])) return nil;
    _socket = -1;
    NSDictionary* env = NSProcessInfo.processInfo.environment;
    _token = env[@"MOTION_WATCH_TOKEN"];
    int port = [env[@"MOTION_WATCH_PORT"] intValue];
    if (_token.length < 16 || port < 1024 || port > 65535) return nil;
    _engine = engine;
    _ready = [ready copy];
    _controls = [controls copy];
    _update = [update copy];
    _transportEnabled = YES;
    _socket = socket(AF_INET, SOCK_DGRAM, 0);
    if (_socket < 0) return nil;
    struct sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(_socket, (struct sockaddr*)&addr, sizeof(addr)) != 0 ||
        fcntl(_socket, F_SETFL, O_NONBLOCK) != 0) {
        NSLog(@"Jam watch bridge: cannot bind loopback port %d", port);
        [self stop];
        return nil;
    }
    __weak MotionWatchBridge* weakSelf = self;
    _timer = [NSTimer timerWithTimeInterval:0.02 repeats:YES block:^(NSTimer* timer) {
        [weakSelf poll];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    NSLog(@"Jam watch bridge listening on 127.0.0.1:%d", port);
    return self;
}

static BOOL numberInRange(id value, double low, double high) {
    return [value isKindOfClass:NSNumber.class] &&
           std::isfinite([value doubleValue]) && [value doubleValue] >= low && [value doubleValue] <= high;
}

- (void)applyDrumBoost:(float)boost {
    float current = _engine->get_cfg_drums();
    if (!_boostingDrums || std::abs(current - _drumsApplied) > 0.001f) {
        _drumsBaseline = current;
    }
    if (boost > 0.0f) {
        _drumsApplied = std::fmin(5.0f, _drumsBaseline + boost);
        _engine->set_cfg_drums(_drumsApplied);
        _boostingDrums = YES;
    } else if (_boostingDrums) {
        _engine->set_cfg_drums(_drumsBaseline);
        _boostingDrums = NO;
    }
}

- (void)silence {
    [self applyDrumBoost:0.0f];
    for (int n = 0; n < 128; ++n) {
        if (_notes[n]) _engine->set_note_off(n);
        _notes[n] = NO;
    }
    _engine->set_bypass(true);
    _update(@{@"activeNotes": @[], @"isPlaying": @NO});
}

- (void)requestPlaying:(BOOL)playing {
    _transportEnabled = playing;
    ++_transportSequence;
    if (!playing) [self silence];
}

- (void)poll {
    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
    for (int count = 0; count < 128; ++count) {
        char buffer[8192];
        struct sockaddr_in peer = {};
        socklen_t peerSize = sizeof(peer);
        ssize_t len = recvfrom(_socket, buffer, sizeof(buffer), 0, (struct sockaddr*)&peer, &peerSize);
        if (len < 0) break;
        if (peer.sin_addr.s_addr != htonl(INADDR_LOOPBACK)) continue;
        id raw = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:buffer length:(NSUInteger)len] options:0 error:nil];
        if (![raw isKindOfClass:NSDictionary.class]) continue;
        NSDictionary* p = raw;
        if (![p[@"token"] isKindOfClass:NSString.class] || ![p[@"token"] isEqualToString:_token]) continue;
        if (!numberInRange(p[@"v"], 2, 2) || !numberInRange(p[@"seq"], 1, 9007199254740991.0)) continue;
        uint64_t sequence = [p[@"seq"] unsignedLongLongValue];
        if (sequence <= _sequence) continue;
        NSArray* notes = p[@"notes"];
        if (![notes isKindOfClass:NSArray.class] || notes.count > 128 ||
            !numberInRange(p[@"guidance"], 0, 5) || !numberInRange(p[@"volume"], -60, 0) ||
            !numberInRange(p[@"style_step"], -1000000, 1000000) ||
            [p[@"style_step"] doubleValue] != [p[@"style_step"] intValue] ||
            !numberInRange(p[@"playing"], 0, 1) ||
            !numberInRange(p[@"volume_active"], 0, 1) || !numberInRange(p[@"guidance_active"], 0, 1)) continue;
        BOOL desired[128] = {};
        BOOL valid = YES;
        for (id note in notes) {
            if (!numberInRange(note, 0, 127) || [note doubleValue] != [note intValue]) { valid = NO; break; }
            desired[[note intValue]] = YES;
        }
        if (!valid) continue;
        if (p[@"drum_boost"] && !numberInRange(p[@"drum_boost"], 0, 4)) continue;
        if ((p[@"chaos"] || p[@"chaos_active"]) &&
            (!numberInRange(p[@"chaos"], 0, 1) || !numberInRange(p[@"chaos_active"], 0, 1))) continue;
        if ((p[@"transport_request_seq"] || p[@"transport_request_playing"]) &&
            (!numberInRange(p[@"transport_request_seq"], 0, 9007199254740991.0) ||
             [p[@"transport_request_seq"] doubleValue] != [p[@"transport_request_seq"] unsignedLongLongValue] ||
             !numberInRange(p[@"transport_request_playing"], 0, 1))) continue;
        _sequence = sequence;
        _lastPacket = now;
        uint64_t requestSequence = [p[@"transport_request_seq"] unsignedLongLongValue];
        if (requestSequence > _controllerRequestSequence) {
            _controllerRequestSequence = requestSequence;
            [self requestPlaying:[p[@"transport_request_playing"] boolValue]];
        }
        BOOL ready = _engine->is_loaded() && _ready();
        BOOL playing = ready && _transportEnabled && [p[@"playing"] boolValue];
        [self applyDrumBoost:playing ? [p[@"drum_boost"] floatValue] : 0.0f];
        NSMutableArray* activeNotes = [NSMutableArray array];
        for (int n = 0; n < 128; ++n) {
            BOOL on = playing && desired[n];
            if (on && !_notes[n]) _engine->set_note_on(n);
            if (!on && _notes[n]) _engine->set_note_off(n);
            _notes[n] = on;
            if (on) [activeNotes addObject:@(n)];
        }
        if (ready && [p[@"volume_active"] boolValue]) _engine->set_volume_db([p[@"volume"] floatValue]);
        _engine->set_bypass(!playing);
        NSMutableDictionary* update = [@{@"activeNotes": activeNotes, @"isPlaying": @(playing)} mutableCopy];
        if (ready) {
            update[@"motionStyleStep"] = p[@"style_step"];
            if ([p[@"guidance_active"] boolValue]) update[@"motionGuidance"] = p[@"guidance"];
            if ([p[@"chaos_active"] boolValue]) {
                double c = [p[@"chaos"] doubleValue];
                float temperature = c <= 0.5 ? 0.5 + c : 1.0 + (c - 0.5) * 2.0;
                int topk = (int)std::round(c <= 0.5 ? 10 + c * 180 : 100 + (c - 0.5) * 800);
                _engine->set_temperature(temperature);
                _engine->set_top_k(topk);
                update[@"motionChaos"] = @(c);
            }
        }
        _update(update);
        auto metrics = _engine->get_metrics();
        NSMutableDictionary* response = [@{@"v": @2, @"token": _token, @"seq": @(_sequence),
            @"ready": @(ready), @"playing": @(playing), @"frame_ms": @(metrics.transformer_ms),
            @"active_notes": activeNotes, @"drums_guidance": @(_engine->get_cfg_drums()),
            @"controller_request_seq": @(_controllerRequestSequence),
            @"transport_seq": @(_transportSequence), @"transport_playing": @(_transportEnabled)} mutableCopy];
        [response addEntriesFromDictionary:_controls()];
        NSData* reply = [NSJSONSerialization dataWithJSONObject:response options:0 error:nil];
        sendto(_socket, reply.bytes, reply.length, 0, (struct sockaddr*)&peer, peerSize);
    }
    if (_lastPacket > 0 && now - _lastPacket > 0.8) {
        [self silence];
        _lastPacket = 0;
    }
}

- (void)stop {
    [_timer invalidate];
    _timer = nil;
    if (_engine) [self silence];
    if (_socket >= 0) { close(_socket); _socket = -1; }
}

- (void)dealloc { [self stop]; }
@end
