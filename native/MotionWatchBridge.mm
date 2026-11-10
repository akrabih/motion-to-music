// Local four-watch adapter for Magenta RealTime 2. See THIRD_PARTY.md.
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
    void (^_update)(NSDictionary*);
    uint64_t _sequence;
    NSTimeInterval _lastPacket;
    BOOL _notes[128];
    BOOL _playing;
}

- (instancetype)initWithEngine:(magentart::core::RealtimeRunner*)engine
                         ready:(BOOL (^)(void))ready
                        update:(void (^)(NSDictionary*))update {
    if (!(self = [super init])) return nil;
    _socket = -1;
    NSDictionary* env = NSProcessInfo.processInfo.environment;
    _token = env[@"MOTION_WATCH_TOKEN"];
    int port = [env[@"MOTION_WATCH_PORT"] intValue];
    if (_token.length < 16 || port < 1024 || port > 65535) return nil;
    _engine = engine;
    _ready = [ready copy];
    _update = [update copy];
    _socket = socket(AF_INET, SOCK_DGRAM, 0);
    if (_socket < 0) return nil;
    struct sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(_socket, (struct sockaddr*)&addr, sizeof(addr)) != 0 ||
        fcntl(_socket, F_SETFL, O_NONBLOCK) != 0) {
        NSLog(@"Motion bridge: cannot bind loopback port %d", port);
        [self stop];
        return nil;
    }
    __weak MotionWatchBridge* weakSelf = self;
    _timer = [NSTimer timerWithTimeInterval:0.02 repeats:YES block:^(NSTimer* timer) {
        [weakSelf poll];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
    NSLog(@"Motion bridge listening on 127.0.0.1:%d", port);
    return self;
}

static BOOL numberInRange(id value, double low, double high) {
    return [value isKindOfClass:NSNumber.class] &&
           std::isfinite([value doubleValue]) && [value doubleValue] >= low && [value doubleValue] <= high;
}

- (void)silence {
    for (int n = 0; n < 128; ++n) {
        if (_notes[n]) _engine->set_note_off(n);
        _notes[n] = NO;
    }
    _engine->set_bypass(true);
    _playing = NO;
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
        NSData* data = [NSData dataWithBytes:buffer length:(NSUInteger)len];
        id raw = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        if (![raw isKindOfClass:NSDictionary.class]) continue;
        NSDictionary* p = raw;
        if (![p[@"token"] isKindOfClass:NSString.class] || ![p[@"token"] isEqualToString:_token]) continue;
        if (!numberInRange(p[@"v"], 1, 1) || !numberInRange(p[@"seq"], 1, 9007199254740991.0)) continue;
        uint64_t sequence = [p[@"seq"] unsignedLongLongValue];
        if (sequence <= _sequence) continue;
        NSArray* xy = p[@"xy"];
        NSArray* notes = p[@"notes"];
        if (![xy isKindOfClass:NSArray.class] || xy.count != 2 ||
            !numberInRange(xy[0], 0, 1) || !numberInRange(xy[1], 0, 1) ||
            !numberInRange(p[@"guidance"], 0, 5) || ![p[@"playing"] isKindOfClass:NSNumber.class] ||
            ![notes isKindOfClass:NSArray.class] || notes.count > 128) continue;
        BOOL desired[128] = {};
        BOOL valid = YES;
        for (id note in notes) {
            if (!numberInRange(note, 0, 127) || [note doubleValue] != [note intValue]) { valid = NO; break; }
            desired[[note intValue]] = YES;
        }
        if (!valid) continue;
        _sequence = sequence;
        _lastPacket = now;
        BOOL ready = _engine->is_loaded() && _ready();
        BOOL playing = ready && [p[@"playing"] boolValue];
        for (int n = 0; n < 128; ++n) {
            BOOL on = playing && desired[n];
            if (on && !_notes[n]) _engine->set_note_on(n);
            if (!on && _notes[n]) _engine->set_note_off(n);
            _notes[n] = on;
        }
        _engine->set_cfg_notes([p[@"guidance"] floatValue]);
        _engine->set_bypass(!playing);
        _playing = playing;
        _update(@{@"motionXY": xy, @"isPlaying": @(playing)});
        auto metrics = _engine->get_metrics();
        NSDictionary* response = @{@"v": @1, @"token": _token, @"seq": @(_sequence),
                                  @"ready": @(ready), @"playing": @(playing),
                                  @"frame_ms": @(metrics.transformer_ms),
                                  @"dropped_frames": @(metrics.dropped_frames)};
        NSData* reply = [NSJSONSerialization dataWithJSONObject:response options:0 error:nil];
        sendto(_socket, reply.bytes, reply.length, 0, (struct sockaddr*)&peer, peerSize);
    }
    // This watchdog is independent of Python. Even a killed/hung controller
    // cannot leave notes held or the generated audio playing indefinitely.
    if (_lastPacket > 0 && now - _lastPacket > 0.8) {
        [self silence];
        _lastPacket = 0;
        _update(@{@"isPlaying": @NO});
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
