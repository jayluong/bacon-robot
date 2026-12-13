#include "memory_report.h"

#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_memory_utils.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/idf_additions.h>

#include <algorithm>
#include <atomic>
#include <climits>
#include <cstring>

namespace memory_report {
namespace {

const char* TAG = "MemReport";

struct Dip {
    uint32_t at_ms;      // uptime
    uint32_t low;        // the heap's own low-water mark (exact)
    uint32_t free_now;   // free when the sampler saw it
    uint32_t largest;    // largest free block then
    uint32_t flags;      // Activity bits then
};
constexpr int kDips = 12;

struct Minute {
    uint32_t low;        // lowest free seen in the minute
    uint32_t largest;    // smallest largest-free-block seen in the minute
    uint32_t blocks;     // internal blocks in use at the end of the minute
    uint32_t flags;      // Activity bits seen during the minute
};
constexpr int kMinutes = 120;

struct Fail {
    uint32_t at_ms;
    uint32_t size;
    uint32_t caps;
    char task[16];
};
constexpr int kFails = 8;

// Internal allocations of 1 KB or more, newest kept (CONFIG_HEAP_USE_HOOKS).
struct BigAlloc {
    uint32_t tick;       // FreeRTOS ticks (ms at 1000 Hz)
    uint32_t size;
    void* task;          // TaskHandle_t of the caller; its name is looked up when reported
};
constexpr int kBig = 48;
BigAlloc g_big[kBig];
volatile uint32_t g_big_count = 0;   // plain: the hook runs in IRAM; a lost count on a race is harmless

portMUX_TYPE g_mux = portMUX_INITIALIZER_UNLOCKED;
std::function<uint32_t()> g_activity;
Dip g_dips[kDips];
int g_dip_count = 0;
Minute g_minutes[kMinutes];
int g_minute_next = 0;
int g_minute_count = 0;
Fail g_fails[kFails];
std::atomic<uint32_t> g_fail_count{0};
bool g_started = false;

uint32_t UptimeMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

// Runs in whatever task asked for the memory; keep it tiny.
void OnAllocFailed(size_t size, uint32_t caps, const char* /*function*/) {
    const uint32_t n = g_fail_count.fetch_add(1, std::memory_order_relaxed);
    Fail& f = g_fails[n % kFails];
    f.at_ms = UptimeMs();
    f.size = static_cast<uint32_t>(size);
    f.caps = caps;
    const char* name = xTaskGetSchedulerState() == taskSCHEDULER_NOT_STARTED ? "boot" : pcTaskGetName(nullptr);
    strncpy(f.task, name != nullptr ? name : "?", sizeof(f.task) - 1);
    f.task[sizeof(f.task) - 1] = '\0';
}

void Sampler(void*) {
    // Let the rest of the firmware finish starting before asking it anything.
    vTaskDelay(pdMS_TO_TICKS(5000));
    size_t seen_low = heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL);
    Minute cur{UINT32_MAX, UINT32_MAX, 0, 0};
    int64_t minute_start = esp_timer_get_time();
    while (true) {
        const size_t free_now = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
        const size_t low = heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL);
        const uint32_t flags = g_activity ? g_activity() : 0;
        cur.low = std::min<uint32_t>(cur.low, free_now);
        cur.flags |= flags;
        if (low < seen_low) {
            seen_low = low;
            Dip d{UptimeMs(), static_cast<uint32_t>(low), static_cast<uint32_t>(free_now),
                  static_cast<uint32_t>(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL)), flags};
            cur.largest = std::min(cur.largest, d.largest);
            portENTER_CRITICAL(&g_mux);
            if (g_dip_count == kDips) {
                std::memmove(&g_dips[0], &g_dips[1], sizeof(Dip) * (kDips - 1));
                g_dip_count--;
            }
            g_dips[g_dip_count++] = d;
            portEXIT_CRITICAL(&g_mux);
        }
        if (esp_timer_get_time() - minute_start >= 60LL * 1000000) {
            multi_heap_info_t info;
            heap_caps_get_info(&info, MALLOC_CAP_INTERNAL);
            cur.blocks = static_cast<uint32_t>(info.allocated_blocks);
            if (cur.largest == UINT32_MAX) cur.largest = static_cast<uint32_t>(info.largest_free_block);
            portENTER_CRITICAL(&g_mux);
            g_minutes[g_minute_next] = cur;
            g_minute_next = (g_minute_next + 1) % kMinutes;
            g_minute_count = std::min(g_minute_count + 1, kMinutes);
            portEXIT_CRITICAL(&g_mux);
            cur = Minute{UINT32_MAX, UINT32_MAX, 0, 0};
            minute_start = esp_timer_get_time();
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

cJSON* FlagsJson(uint32_t flags) {
    cJSON* a = cJSON_CreateArray();
    if (flags & kVideo) cJSON_AddItemToArray(a, cJSON_CreateString("video"));
    if (flags & kSpeaking) cJSON_AddItemToArray(a, cJSON_CreateString("speaking"));
    if (flags & kListening) cJSON_AddItemToArray(a, cJSON_CreateString("listening"));
    if (flags & kAvatarLoad) cJSON_AddItemToArray(a, cJSON_CreateString("face_load"));
    if (flags & kPreview) cJSON_AddItemToArray(a, cJSON_CreateString("camera"));
    return a;
}

void AddHeap(cJSON* parent, const char* name, uint32_t caps) {
    multi_heap_info_t info;
    heap_caps_get_info(&info, caps);
    cJSON* h = cJSON_AddObjectToObject(parent, name);
    cJSON_AddNumberToObject(h, "total", (double)heap_caps_get_total_size(caps));
    cJSON_AddNumberToObject(h, "free", (double)info.total_free_bytes);
    cJSON_AddNumberToObject(h, "largest", (double)info.largest_free_block);
    cJSON_AddNumberToObject(h, "low", (double)info.minimum_free_bytes);
    cJSON_AddNumberToObject(h, "used_blocks", (double)info.allocated_blocks);
    cJSON_AddNumberToObject(h, "free_blocks", (double)info.free_blocks);
}

}  // namespace
}  // namespace memory_report

// Called by the heap for every successful allocation. In IRAM and touching only
// internal data: it can run while the flash cache is off, or in an interrupt.
extern "C" IRAM_ATTR void esp_heap_trace_alloc_hook(void* ptr, size_t size, uint32_t caps) {
    using namespace memory_report;
    if (size < 1024 || !esp_ptr_internal(ptr)) return;
    const uint32_t n = g_big_count;
    g_big_count = n + 1;
    BigAlloc& b = g_big[n % kBig];
    b.tick = xTaskGetTickCountFromISR();
    b.size = static_cast<uint32_t>(size);
    b.task = xTaskGetCurrentTaskHandle();
}

namespace memory_report {

void Start(std::function<uint32_t()> activity) {
    if (g_started) return;
    g_started = true;
    g_activity = std::move(activity);
    heap_caps_register_failed_alloc_callback(OnAllocFailed);
    // Stack in PSRAM: this task must not cost the internal memory it watches.
    if (xTaskCreatePinnedToCoreWithCaps(Sampler, "mem_watch", 3072, nullptr, 1, nullptr, 1, MALLOC_CAP_SPIRAM) != pdPASS) {
        ESP_LOGW(TAG, "could not start the memory watcher");
    }
}

cJSON* Report() {
    cJSON* root = cJSON_CreateObject();
    cJSON_AddNumberToObject(root, "uptime_s", (double)(UptimeMs() / 1000));
    cJSON* heaps = cJSON_AddObjectToObject(root, "heaps");
    AddHeap(heaps, "internal", MALLOC_CAP_INTERNAL);
    AddHeap(heaps, "dma", MALLOC_CAP_DMA);
    AddHeap(heaps, "psram", MALLOC_CAP_SPIRAM);

    // Tasks: stack headroom (bytes never used), where the stack lives, CPU share.
    const UBaseType_t n = uxTaskGetNumberOfTasks();
    auto* status = static_cast<TaskStatus_t*>(heap_caps_malloc(sizeof(TaskStatus_t) * (n + 4), MALLOC_CAP_SPIRAM));
    if (status != nullptr) {
        configRUN_TIME_COUNTER_TYPE total_runtime = 0;
        const UBaseType_t got = uxTaskGetSystemState(status, n + 4, &total_runtime);
        std::sort(status, status + got, [](const TaskStatus_t& a, const TaskStatus_t& b) {
            return strcmp(a.pcTaskName, b.pcTaskName) < 0;
        });
        // Big internal allocations, oldest first, with the asking task's name.
        const uint32_t big_total = g_big_count;
        cJSON_AddNumberToObject(root, "big_allocs_total", (double)big_total);
        cJSON* jb = cJSON_AddArrayToObject(root, "big_allocs");
        for (uint32_t k = big_total > kBig ? big_total - kBig : 0; k < big_total; ++k) {
            const BigAlloc b = g_big[k % kBig];
            const char* name = "(task ended)";
            for (UBaseType_t i = 0; i < got; ++i) {
                if (status[i].xHandle == b.task) { name = status[i].pcTaskName; break; }
            }
            cJSON* o = cJSON_CreateObject();
            cJSON_AddNumberToObject(o, "at_s", b.tick * portTICK_PERIOD_MS / 1000.0);
            cJSON_AddNumberToObject(o, "size", (double)b.size);
            cJSON_AddStringToObject(o, "task", name);
            cJSON_AddItemToArray(jb, o);
        }
        cJSON* tasks = cJSON_AddArrayToObject(root, "tasks");
        for (UBaseType_t i = 0; i < got; ++i) {
            const TaskStatus_t& t = status[i];
            cJSON* o = cJSON_CreateObject();
            cJSON_AddStringToObject(o, "name", t.pcTaskName);
            cJSON_AddNumberToObject(o, "prio", (double)t.uxCurrentPriority);
            cJSON_AddNumberToObject(o, "stack_unused", (double)t.usStackHighWaterMark);
            cJSON_AddStringToObject(o, "stack_in", esp_ptr_external_ram(t.pxStackBase) ? "psram" : "internal");
            if (total_runtime > 0) {
                cJSON_AddNumberToObject(o, "cpu_pct", (double)((uint64_t)t.ulRunTimeCounter * 1000 / total_runtime) / 10.0);
            }
            cJSON_AddItemToArray(tasks, o);
        }
        heap_caps_free(status);
    }

    // Copies go in PSRAM: the tool runs on a task with a small stack.
    auto* dips = static_cast<Dip*>(heap_caps_malloc(sizeof(Dip) * kDips, MALLOC_CAP_SPIRAM));
    auto* minutes = static_cast<Minute*>(heap_caps_malloc(sizeof(Minute) * kMinutes, MALLOC_CAP_SPIRAM));
    int dip_count = 0, minute_count = 0, minute_next = 0;
    if (dips != nullptr && minutes != nullptr) {
        portENTER_CRITICAL(&g_mux);
        dip_count = g_dip_count;
        std::memcpy(dips, g_dips, sizeof(Dip) * dip_count);
        minute_count = g_minute_count;
        minute_next = g_minute_next;
        std::memcpy(minutes, g_minutes, sizeof(Minute) * kMinutes);
        portEXIT_CRITICAL(&g_mux);
    }

    cJSON* jd = cJSON_AddArrayToObject(root, "dips");   // each new low of internal memory, oldest first
    for (int i = 0; i < dip_count; ++i) {
        cJSON* o = cJSON_CreateObject();
        cJSON_AddNumberToObject(o, "at_s", dips[i].at_ms / 1000.0);
        cJSON_AddNumberToObject(o, "low", (double)dips[i].low);
        cJSON_AddNumberToObject(o, "free_now", (double)dips[i].free_now);
        cJSON_AddNumberToObject(o, "largest", (double)dips[i].largest);
        cJSON_AddItemToObject(o, "doing", FlagsJson(dips[i].flags));
        cJSON_AddItemToArray(jd, o);
    }
    // One row per minute, oldest first: [lowest free, smallest largest block, blocks in use, activity bits].
    cJSON* jm = cJSON_AddArrayToObject(root, "minutes");
    for (int i = 0; i < minute_count; ++i) {
        const Minute& m = minutes[(minute_next - minute_count + i + kMinutes) % kMinutes];
        cJSON* row = cJSON_CreateArray();
        cJSON_AddItemToArray(row, cJSON_CreateNumber(m.low));
        cJSON_AddItemToArray(row, cJSON_CreateNumber(m.largest));
        cJSON_AddItemToArray(row, cJSON_CreateNumber(m.blocks));
        cJSON_AddItemToArray(row, cJSON_CreateNumber(m.flags));
        cJSON_AddItemToArray(jm, row);
    }
    cJSON_AddStringToObject(root, "minute_bits", "1 video, 2 speaking, 4 listening, 8 face load, 16 camera");
    if (dips != nullptr) heap_caps_free(dips);
    if (minutes != nullptr) heap_caps_free(minutes);

    const uint32_t fail_total = g_fail_count.load(std::memory_order_relaxed);
    cJSON_AddNumberToObject(root, "failed_allocs", (double)fail_total);
    cJSON* jf = cJSON_AddArrayToObject(root, "recent_failures");
    for (uint32_t k = fail_total > kFails ? fail_total - kFails : 0; k < fail_total; ++k) {
        const Fail& f = g_fails[k % kFails];
        cJSON* o = cJSON_CreateObject();
        cJSON_AddNumberToObject(o, "at_s", f.at_ms / 1000.0);
        cJSON_AddNumberToObject(o, "size", (double)f.size);
        cJSON_AddStringToObject(o, "where", (f.caps & MALLOC_CAP_SPIRAM) ? "psram" : ((f.caps & MALLOC_CAP_DMA) ? "dma" : "internal"));
        cJSON_AddNumberToObject(o, "caps", (double)f.caps);
        cJSON_AddStringToObject(o, "task", f.task);
        cJSON_AddItemToArray(jf, o);
    }
    return root;
}

}  // namespace memory_report
