// Local four-watch adapter for Magenta RealTime 2. See THIRD_PARTY.md.
#pragma once
#import <Foundation/Foundation.h>
#include <magentart/realtime_runner.h>

@interface MotionWatchBridge : NSObject
- (instancetype)initWithEngine:(magentart::core::RealtimeRunner*)engine
                         ready:(BOOL (^)(void))ready
                        update:(void (^)(NSDictionary*))update;
- (void)stop;
@end
