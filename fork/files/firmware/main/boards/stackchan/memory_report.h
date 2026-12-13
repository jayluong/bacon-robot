// Bacon: where the robot's memory goes (7 Dec 2026).
//
// A small sampler task watches the internal heap's low-water mark every
// 20 ms. Each time it drops to a new low, the moment is recorded with what
// the robot was doing (video, speaking, listening, loading a face, camera
// preview). It also keeps the lowest point of each of the last 120 minutes and
// the number of internal blocks in use (a count that only ever grows is a
// leak), and remembers allocations that failed. Report() adds the heaps and
// every task's stack, for the self.memory.report tool.
#pragma once

#include <cJSON.h>
#include <cstdint>
#include <functional>

namespace memory_report {

enum Activity : uint32_t {
    kVideo = 1,
    kSpeaking = 2,
    kListening = 4,
    kAvatarLoad = 8,
    kPreview = 16,
};

// Starts the sampler. `activity` returns the Activity bits for right now.
void Start(std::function<uint32_t()> activity);

// The whole report as JSON; the caller owns it.
cJSON* Report();

}  // namespace memory_report
