// Bacon: the microSD card on the CoreS3. See sd_card.h for the pin story.
#include "sd_card.h"

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <dirent.h>
#include <sys/stat.h>
#include <sys/unistd.h>

#include <cJSON.h>
#include <driver/gpio.h>
#include <driver/sdspi_host.h>
#include <esp_heap_caps.h>
#include <esp_log.h>
#include <esp_memory_utils.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>
#include <freertos/task.h>
#include <esp_rom_gpio.h>
#include <esp_vfs_fat.h>
#include <sdmmc_cmd.h>
#include <soc/spi_periph.h>

#include "display/display.h"

#define TAG "SdCard"

namespace {
constexpr gpio_num_t kShared = GPIO_NUM_35;  // card MISO == display D/C
constexpr gpio_num_t kCardCs = GPIO_NUM_4;
constexpr spi_host_device_t kHost = SPI3_HOST;
constexpr size_t kChunk = 32 * 1024;
constexpr uint64_t kKeepFree = 1ull << 30;  // the cache leaves 1 GB free
}  // namespace

SdCard& SdCard::Get() {
    static SdCard card;
    return card;
}

SdCard::Session::Session() {
    auto& sd = SdCard::Get();
    if (sd.display_ != nullptr) guard_ = new DisplayLockGuard(sd.display_);
    if (++sd.depth_ == 1) sd.EnterLocked();
}

SdCard::Session::~Session() {
    auto& sd = SdCard::Get();
    if (--sd.depth_ == 0) sd.LeaveLocked();
    delete static_cast<DisplayLockGuard*>(guard_);
}

void SdCard::EnterLocked() {
    // A tiny command waits until every queued display transfer has gone out,
    // so the display is done with the D/C pin before the card takes it.
    if (io_ != nullptr) esp_lcd_panel_io_tx_param(io_, 0x00 /* NOP */, nullptr, 0);
    gpio_set_direction(kShared, GPIO_MODE_INPUT);
    esp_rom_gpio_connect_in_signal(kShared, spi_periph_signal[kHost].spiq_in, false);
}

void SdCard::LeaveLocked() {
    gpio_set_direction(kShared, GPIO_MODE_OUTPUT);
}

std::string SdCard::Full(const std::string& rel) const {
    return std::string(kRoot) + "/" + rel;
}

bool SdCard::SafeRel(const std::string& rel) {
    if (rel.empty() || rel[0] == '/' || rel.size() > 120) return false;
    if (rel.find("..") != std::string::npos) return false;
    for (char c : rel) {
        if (!(isalnum(static_cast<unsigned char>(c)) || c == '/' || c == '.' || c == '-' || c == '_')) return false;
    }
    return true;
}

bool SdCard::MountLocked() {
    sdmmc_host_t host = SDSPI_HOST_DEFAULT();
    host.slot = kHost;
    host.max_freq_khz = 20000;
    sdspi_device_config_t slot = SDSPI_DEVICE_CONFIG_DEFAULT();
    slot.gpio_cs = kCardCs;
    slot.host_id = kHost;
    esp_vfs_fat_sdmmc_mount_config_t config = {};
    config.format_if_mount_failed = false;
    config.max_files = 5;
    config.allocation_unit_size = 64 * 1024;
    sdmmc_card_t* card = nullptr;
    esp_err_t err = esp_vfs_fat_sdspi_mount(kRoot, &host, &slot, &config, &card);
    if (err == ESP_OK) {
        card_ = card;
        mounted_ = true;
        present_ = true;
        error_.clear();
        for (const char* d : {"c", "p", "s", "r"}) mkdir(Full(d).c_str(), 0775);
        ESP_LOGI(TAG, "card mounted: %s, %llu MB", card->cid.name,
                 static_cast<unsigned long long>(card->csd.capacity) * card->csd.sector_size / (1024 * 1024));
        return true;
    }
    mounted_ = false;
    // ESP_FAIL: the card answered but holds no FAT volume (new cards come as exFAT).
    present_ = err == ESP_FAIL;
    error_ = present_ ? "card is not FAT32 (format it to use it)" : std::string("no card: ") + esp_err_to_name(err);
    ESP_LOGW(TAG, "%s", error_.c_str());
    return false;
}

namespace {
struct SdJob {
    const std::function<void()>* fn;
    SemaphoreHandle_t done;
};
}  // namespace

void SdCard::Call(const std::function<void()>& fn) {
    int probe = 0;
    if (!esp_ptr_external_ram(&probe)) {
        fn();
        return;
    }
    if (worker_queue_ == nullptr) {
        // Made on first use, not at boot: its internal-RAM stack is memory
        // that live video needs (4 Dec 2026: 7 KB left with it always there).
        QueueHandle_t queue = xQueueCreate(4, sizeof(SdJob));
        if (queue == nullptr || xTaskCreate([](void* arg) {
                auto q = static_cast<QueueHandle_t>(arg);
                SdJob job;
                while (true) {
                    if (xQueueReceive(q, &job, portMAX_DELAY) == pdTRUE) {
                        (*job.fn)();
                        xSemaphoreGive(job.done);
                    }
                }
            }, "sd_worker", 4608, queue, tskIDLE_PRIORITY + 3, nullptr) != pdPASS) {
            if (queue != nullptr) vQueueDelete(queue);
            ESP_LOGE(TAG, "no memory for the SD helper task");
            return;
        }
        worker_queue_ = queue;
    }
    SdJob job{&fn, xSemaphoreCreateBinary()};
    if (job.done == nullptr) return;
    xQueueSend(static_cast<QueueHandle_t>(worker_queue_), &job, portMAX_DELAY);
    xSemaphoreTake(job.done, portMAX_DELAY);
    vSemaphoreDelete(job.done);
}

void SdCard::Init(Display* display, esp_lcd_panel_io_handle_t io) {
    display_ = display;
    io_ = io;
    Session session;
    MountLocked();
}

bool SdCard::Format(std::string* error) {
    Session session;
    esp_err_t err;
    if (mounted_) {
        err = esp_vfs_fat_sdcard_format(kRoot, static_cast<sdmmc_card_t*>(card_));
        if (err == ESP_OK) {
            for (const char* d : {"c", "p", "s", "r"}) mkdir(Full(d).c_str(), 0775);
        }
    } else {
        sdmmc_host_t host = SDSPI_HOST_DEFAULT();
        host.slot = kHost;
        host.max_freq_khz = 20000;
        sdspi_device_config_t slot = SDSPI_DEVICE_CONFIG_DEFAULT();
        slot.gpio_cs = kCardCs;
        slot.host_id = kHost;
        esp_vfs_fat_sdmmc_mount_config_t config = {};
        config.format_if_mount_failed = true;
        config.max_files = 5;
        config.allocation_unit_size = 64 * 1024;
        sdmmc_card_t* card = nullptr;
        err = esp_vfs_fat_sdspi_mount(kRoot, &host, &slot, &config, &card);
        if (err == ESP_OK) {
            card_ = card;
            mounted_ = present_ = true;
            error_.clear();
            for (const char* d : {"c", "p", "s", "r"}) mkdir(Full(d).c_str(), 0775);
        }
    }
    if (err != ESP_OK && error != nullptr) *error = esp_err_to_name(err);
    return err == ESP_OK;
}

uint64_t SdCard::FreeBytes() {
    if (!mounted_) return 0;
    uint64_t total = 0, free_bytes = 0;
    Session session;
    if (esp_vfs_fat_info(kRoot, &total, &free_bytes) != ESP_OK) return 0;
    return free_bytes;
}

std::string SdCard::StatusJson() {
    cJSON* root = cJSON_CreateObject();
    cJSON_AddBoolToObject(root, "present", present_);
    cJSON_AddBoolToObject(root, "mounted", mounted_);
    if (!error_.empty()) cJSON_AddStringToObject(root, "error", error_.c_str());
    if (mounted_) {
        uint64_t total = 0, free_bytes = 0;
        {
            Session session;
            esp_vfs_fat_info(kRoot, &total, &free_bytes);
        }
        cJSON_AddNumberToObject(root, "total_mb", static_cast<double>(total / (1024 * 1024)));
        cJSON_AddNumberToObject(root, "free_mb", static_cast<double>(free_bytes / (1024 * 1024)));
    }
    char* text = cJSON_PrintUnformatted(root);
    std::string out = text != nullptr ? text : "{}";
    cJSON_free(text);
    cJSON_Delete(root);
    return out;
}

bool SdCard::Exists(const std::string& rel, uint64_t* size) {
    if (!mounted_ || !SafeRel(rel)) return false;
    struct stat st = {};
    Session session;
    if (stat(Full(rel).c_str(), &st) != 0 || S_ISDIR(st.st_mode)) return false;
    if (size != nullptr) *size = static_cast<uint64_t>(st.st_size);
    return true;
}

bool SdCard::List(const std::string& rel, std::vector<Entry>* out) {
    if (!mounted_ || !SafeRel(rel)) return false;
    Session session;
    DIR* dir = opendir(Full(rel).c_str());
    if (dir == nullptr) return false;
    while (struct dirent* e = readdir(dir)) {
        Entry entry{e->d_name, 0, e->d_type == DT_DIR};
        if (!entry.dir) {
            struct stat st = {};
            if (stat((Full(rel) + "/" + e->d_name).c_str(), &st) == 0) entry.size = static_cast<uint64_t>(st.st_size);
        }
        out->push_back(entry);
    }
    closedir(dir);
    return true;
}

bool SdCard::Remove(const std::string& rel) {
    if (!mounted_ || !SafeRel(rel)) return false;
    Session session;
    return unlink(Full(rel).c_str()) == 0;
}

bool SdCard::WriteFile(const std::string& rel, const uint8_t* data, size_t len) {
    if (!mounted_ || !SafeRel(rel)) return false;
    MakeRoom(len);
    const std::string tmp = Full(rel) + ".tmp";
    FILE* f;
    {
        Session session;
        f = fopen(tmp.c_str(), "wb");
    }
    if (f == nullptr) return false;
    bool ok = true;
    for (size_t at = 0; ok && at < len; at += kChunk) {
        const size_t n = std::min(kChunk, len - at);
        Session session;
        ok = fwrite(data + at, 1, n, f) == n;
    }
    Session session;
    ok = fclose(f) == 0 && ok;
    if (ok) {
        unlink(Full(rel).c_str());
        ok = rename(tmp.c_str(), Full(rel).c_str()) == 0;
    }
    if (!ok) unlink(tmp.c_str());
    return ok;
}

uint8_t* SdCard::ReadFile(const std::string& rel, size_t* len) {
    *len = 0;
    if (!mounted_ || !SafeRel(rel)) return nullptr;
    FILE* f;
    long size = 0;
    {
        Session session;
        f = fopen(Full(rel).c_str(), "rb");
        if (f != nullptr && fseek(f, 0, SEEK_END) == 0) size = ftell(f);
        if (f != nullptr) fseek(f, 0, SEEK_SET);
    }
    if (f == nullptr) return nullptr;
    uint8_t* buf = size > 0 ? static_cast<uint8_t*>(heap_caps_malloc(size, MALLOC_CAP_SPIRAM)) : nullptr;
    bool ok = buf != nullptr;
    for (size_t at = 0; ok && at < static_cast<size_t>(size); at += kChunk) {
        const size_t n = std::min(kChunk, static_cast<size_t>(size) - at);
        Session session;
        ok = fread(buf + at, 1, n, f) == n;
    }
    {
        Session session;
        fclose(f);
    }
    if (!ok) {
        if (buf != nullptr) heap_caps_free(buf);
        return nullptr;
    }
    *len = static_cast<size_t>(size);
    return buf;
}

void SdCard::MakeRoom(uint64_t need) {
    if (!mounted_ || FreeBytes() >= need + kKeepFree) return;
    std::vector<std::pair<time_t, std::string>> files;
    {
        Session session;
        DIR* dir = opendir(Full("c").c_str());
        if (dir == nullptr) return;
        while (struct dirent* e = readdir(dir)) {
            struct stat st = {};
            const std::string path = Full("c") + "/" + e->d_name;
            if (e->d_type != DT_DIR && stat(path.c_str(), &st) == 0) files.emplace_back(st.st_mtime, path);
        }
        closedir(dir);
    }
    std::sort(files.begin(), files.end());
    for (const auto& [when, path] : files) {
        if (FreeBytes() >= need + kKeepFree) break;
        Session session;
        unlink(path.c_str());
        ESP_LOGI(TAG, "cache full: removed %s", path.c_str());
    }
}
