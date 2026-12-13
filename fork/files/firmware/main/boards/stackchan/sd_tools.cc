// Bacon: the robot's SD card tools. See sd_tools.h.
#include "sd_tools.h"

#include <algorithm>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <sys/unistd.h>

#include <cJSON.h>
#include <esp_app_format.h>
#include <esp_heap_caps.h>
#include <esp_image_format.h>
#include <esp_log.h>
#include <esp_ota_ops.h>
#include <esp_partition.h>
#include <esp_system.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <freertos/idf_additions.h>
#include <mbedtls/sha256.h>

#include "board.h"
#include "display/lvgl_display/lvgl_image.h"
#include "esp_video.h"
#include "display/display.h"
#include "mcp_server.h"
#include "sd_card.h"
#include "settings.h"

#define TAG "SdTools"

namespace {

constexpr size_t kChunk = 16 * 1024;

std::string Hex(const uint8_t* bytes, size_t n) {
    std::string out;
    char b[3];
    for (size_t i = 0; i < n; ++i) {
        std::snprintf(b, sizeof(b), "%02x", bytes[i]);
        out += b;
    }
    return out;
}

std::string DeviceToken() {
    Settings settings("websocket", false);
    return settings.GetString("token");
}

// One background transfer at a time; `job` reports how it went.
struct Job {
    std::mutex mu;
    std::atomic<bool> busy{false};
    std::string kind, path, state = "idle", error;
    size_t bytes = 0, total = 0;
};
Job g_job;

void JobSet(const char* state, const std::string& error = "") {
    std::lock_guard<std::mutex> lock(g_job.mu);
    g_job.state = state;
    g_job.error = error;
}

struct Transfer {
    std::string url, path, sha256;
    size_t size = 0;
    bool upload = false;
};

// Download url -> SD path, hashing as it goes; the file only appears once complete and verified.
std::string Fetch(const Transfer& t) {
    auto& sd = SdCard::Get();
    auto network = Board::GetInstance().GetNetwork();
    if (network == nullptr) return "no_network";
    auto http = network->CreateHttp(0);
    if (http == nullptr) return "http_create_failed";
    http->SetHeader("Authorization", "Bearer " + DeviceToken());
    if (!http->Open("GET", t.url)) return "http_open_failed";
    if (http->GetStatusCode() != 200) {
        http->Close();
        return "http_status_" + std::to_string(http->GetStatusCode());
    }
    const size_t total = t.size ? t.size : http->GetBodyLength();
    {
        std::lock_guard<std::mutex> lock(g_job.mu);
        g_job.total = total;
    }
    sd.MakeRoom(total);
    const std::string tmp = sd.Full(t.path) + ".part";
    FILE* f;
    {
        SdCard::Session session;
        f = fopen(tmp.c_str(), "wb");
    }
    if (f == nullptr) {
        http->Close();
        return "sd_open_failed";
    }
    auto* buf = static_cast<char*>(heap_caps_malloc(kChunk, MALLOC_CAP_SPIRAM));
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    mbedtls_sha256_starts(&sha, 0);
    std::string err;
    size_t got = 0;
    while (buf != nullptr && (total == 0 || got < total)) {
        const int n = http->Read(buf, kChunk);
        if (n < 0) { err = "read_failed"; break; }
        if (n == 0) break;
        mbedtls_sha256_update(&sha, reinterpret_cast<uint8_t*>(buf), n);
        {
            SdCard::Session session;
            if (fwrite(buf, 1, n, f) != static_cast<size_t>(n)) { err = "sd_write_failed"; break; }
        }
        got += n;
        std::lock_guard<std::mutex> lock(g_job.mu);
        g_job.bytes = got;
    }
    http->Close();
    uint8_t digest[32];
    mbedtls_sha256_finish(&sha, digest);
    mbedtls_sha256_free(&sha);
    if (buf == nullptr) err = "oom";
    if (err.empty() && total != 0 && got != total) err = "short_read";
    if (err.empty() && !t.sha256.empty() && Hex(digest, 32) != t.sha256) err = "checksum_mismatch";
    if (buf != nullptr) heap_caps_free(buf);
    SdCard::Session session;
    if (fclose(f) != 0 && err.empty()) err = "sd_close_failed";
    if (err.empty()) {
        unlink(sd.Full(t.path).c_str());
        if (rename(tmp.c_str(), sd.Full(t.path).c_str()) != 0) err = "sd_rename_failed";
    }
    if (!err.empty()) unlink(tmp.c_str());
    return err;
}

// POST an SD file to url (raw body, chunked).
std::string Upload(const Transfer& t) {
    auto& sd = SdCard::Get();
    uint64_t size = 0;
    if (!sd.Exists(t.path, &size)) return "not_found";
    {
        std::lock_guard<std::mutex> lock(g_job.mu);
        g_job.total = size;
    }
    auto network = Board::GetInstance().GetNetwork();
    if (network == nullptr) return "no_network";
    auto http = network->CreateHttp(0);
    if (http == nullptr) return "http_create_failed";
    http->SetHeader("Authorization", "Bearer " + DeviceToken());
    http->SetHeader("Content-Type", "application/octet-stream");
    http->SetHeader("Transfer-Encoding", "chunked");
    if (!http->Open("POST", t.url)) return "http_open_failed";
    FILE* f;
    {
        SdCard::Session session;
        f = fopen(sd.Full(t.path).c_str(), "rb");
    }
    if (f == nullptr) {
        http->Close();
        return "sd_open_failed";
    }
    auto* buf = static_cast<char*>(heap_caps_malloc(kChunk, MALLOC_CAP_SPIRAM));
    std::string err = buf == nullptr ? "oom" : "";
    size_t sent = 0;
    while (err.empty()) {
        size_t n;
        {
            SdCard::Session session;
            n = fread(buf, 1, kChunk, f);
        }
        if (n == 0) break;
        if (http->Write(buf, n) < 0) { err = "http_write_failed"; break; }
        sent += n;
        std::lock_guard<std::mutex> lock(g_job.mu);
        g_job.bytes = sent;
    }
    {
        SdCard::Session session;
        fclose(f);
    }
    if (buf != nullptr) heap_caps_free(buf);
    if (err.empty()) {
        http->Write("", 0);
        if (http->GetStatusCode() != 200) err = "http_status_" + std::to_string(http->GetStatusCode());
    }
    http->Close();
    return err;
}

bool StartTransfer(const Transfer& t, std::string* why) {
    if (g_job.busy.exchange(true)) {
        *why = "busy";
        return false;
    }
    {
        std::lock_guard<std::mutex> lock(g_job.mu);
        g_job.kind = t.upload ? "upload" : "fetch";
        g_job.path = t.path;
        g_job.state = "running";
        g_job.error.clear();
        g_job.bytes = g_job.total = 0;
    }
    auto* arg = new Transfer(t);
    if (xTaskCreate([](void* p) {
            std::unique_ptr<Transfer> t(static_cast<Transfer*>(p));
            const std::string err = t->upload ? Upload(*t) : Fetch(*t);
            ESP_LOGI(TAG, "%s %s: %s", t->upload ? "upload" : "fetch", t->path.c_str(), err.empty() ? "ok" : err.c_str());
            JobSet(err.empty() ? "done" : "failed", err);
            g_job.busy.store(false);
            vTaskDelete(nullptr);
        // Internal-RAM stack: the SD driver sends from the caller's stack.
        }, "sd_xfer", 6144, arg, tskIDLE_PRIORITY + 1, nullptr) != pdPASS) {
        delete arg;
        g_job.busy.store(false);
        JobSet("failed", "task_create_failed");
        *why = "task_create_failed";
        return false;
    }
    return true;
}

cJSON* JobJson() {
    std::lock_guard<std::mutex> lock(g_job.mu);
    cJSON* root = cJSON_CreateObject();
    cJSON_AddStringToObject(root, "kind", g_job.kind.c_str());
    cJSON_AddStringToObject(root, "path", g_job.path.c_str());
    cJSON_AddStringToObject(root, "state", g_job.state.c_str());
    if (!g_job.error.empty()) cJSON_AddStringToObject(root, "error", g_job.error.c_str());
    cJSON_AddNumberToObject(root, "bytes", static_cast<double>(g_job.bytes));
    cJSON_AddNumberToObject(root, "total", static_cast<double>(g_job.total));
    return root;
}

// ---- rescue firmware --------------------------------------------------------

bool RunningImage(const esp_partition_t** part, size_t* len, std::string* id) {
    *part = esp_ota_get_running_partition();
    if (*part == nullptr) return false;
    esp_partition_pos_t pos = {(*part)->address, (*part)->size};
    esp_image_metadata_t meta = {};
    if (esp_image_verify(ESP_IMAGE_VERIFY_SILENT, &pos, &meta) != ESP_OK) return false;
    *len = meta.image_len;
    uint8_t sha[32];
    if (esp_partition_get_sha256(*part, sha) != ESP_OK) return false;
    *id = Hex(sha, 32);
    return true;
}

std::string ReadSmall(const std::string& rel) {
    size_t n = 0;
    uint8_t* data = SdCard::Get().ReadFile(rel, &n);
    std::string out = data != nullptr ? std::string(reinterpret_cast<char*>(data), n) : "";
    if (data != nullptr) heap_caps_free(data);
    return out;
}

// Copy the running firmware to r/fw.bin unless that copy is already there.
std::string SaveRescue() {
    auto& sd = SdCard::Get();
    if (!sd.mounted()) return "no_card";
    const esp_partition_t* part = nullptr;
    size_t len = 0;
    std::string id;
    if (!RunningImage(&part, &len, &id)) return "image_unreadable";
    if (ReadSmall("r/fw.id") == id && sd.Exists("r/fw.bin")) return "";
    auto* buf = static_cast<uint8_t*>(heap_caps_malloc(kChunk, MALLOC_CAP_SPIRAM));
    if (buf == nullptr) return "oom";
    FILE* f;
    {
        SdCard::Session session;
        f = fopen(sd.Full("r/fw.part").c_str(), "wb");
    }
    if (f == nullptr) {
        heap_caps_free(buf);
        return "sd_open_failed";
    }
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    mbedtls_sha256_starts(&sha, 0);
    std::string err;
    for (size_t at = 0; err.empty() && at < len; at += kChunk) {
        const size_t n = std::min(kChunk, len - at);
        if (esp_partition_read(part, at, buf, n) != ESP_OK) { err = "flash_read_failed"; break; }
        mbedtls_sha256_update(&sha, buf, n);
        SdCard::Session session;
        if (fwrite(buf, 1, n, f) != n) err = "sd_write_failed";
    }
    uint8_t digest[32];
    mbedtls_sha256_finish(&sha, digest);
    mbedtls_sha256_free(&sha);
    heap_caps_free(buf);
    {
        SdCard::Session session;
        if (fclose(f) != 0 && err.empty()) err = "sd_close_failed";
        if (err.empty()) {
            unlink(sd.Full("r/fw.bin").c_str());
            if (rename(sd.Full("r/fw.part").c_str(), sd.Full("r/fw.bin").c_str()) != 0) err = "sd_rename_failed";
        } else {
            unlink(sd.Full("r/fw.part").c_str());
        }
    }
    if (err.empty()) {
        const std::string hex = Hex(digest, 32);
        sd.WriteFile("r/fw.sha", reinterpret_cast<const uint8_t*>(hex.data()), hex.size());
        sd.WriteFile("r/fw.id", reinterpret_cast<const uint8_t*>(id.data()), id.size());
        ESP_LOGI(TAG, "rescue copy saved (%u bytes)", static_cast<unsigned>(len));
    }
    return err;
}

void RecordRescue(const std::string& result) {
    Settings settings("sd", true);
    settings.SetString("rescue", result);
}

}  // namespace

namespace {
void RunRescue() {
    Display* display = nullptr;  // no screen messages: this runs early and must stay small
    auto& sd = SdCard::Get();
    if (!sd.mounted()) return;
    std::string trigger;
    for (const char* name : {"RESCUE", "RESCUE.TXT", "RESCUE.txt", "rescue", "rescue.txt"}) {
        if (sd.Exists(name)) {
            trigger = name;
            break;
        }
    }
    if (trigger.empty()) return;
    sd.Remove(trigger);  // one attempt per request, so a bad copy cannot loop
    uint64_t size = 0;
    const std::string want = ReadSmall("r/fw.sha");
    if (!sd.Exists("r/fw.bin", &size) || size == 0 || want.size() != 64) {
        ESP_LOGE(TAG, "rescue requested but there is no rescue copy");
        RecordRescue("no rescue copy");
        if (display != nullptr) display->ShowNotification("No rescue firmware on the card", 10000);
        return;
    }
    if (display != nullptr) display->ShowNotification("Restoring rescue firmware...", 60000);
    // A build that has not been confirmed yet (just installed) may not start
    // another install. It is being replaced, so confirm it first.
    esp_ota_img_states_t state = ESP_OTA_IMG_UNDEFINED;
    const esp_partition_t* running = esp_ota_get_running_partition();
    if (running != nullptr && esp_ota_get_state_partition(running, &state) == ESP_OK &&
        state == ESP_OTA_IMG_PENDING_VERIFY) {
        esp_ota_mark_app_valid_cancel_rollback();
    }
    const esp_partition_t* target = esp_ota_get_next_update_partition(nullptr);
    esp_ota_handle_t ota = 0;
    if (target == nullptr || esp_ota_begin(target, OTA_SIZE_UNKNOWN, &ota) != ESP_OK) {
        ESP_LOGE(TAG, "rescue: cannot open the update partition");
        RecordRescue("cannot open update partition");
        return;
    }
    auto* buf = static_cast<uint8_t*>(heap_caps_malloc(kChunk, MALLOC_CAP_SPIRAM));
    FILE* f;
    {
        SdCard::Session session;
        f = fopen(sd.Full("r/fw.bin").c_str(), "rb");
    }
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    mbedtls_sha256_starts(&sha, 0);
    bool ok = buf != nullptr && f != nullptr;
    while (ok) {
        size_t n;
        {
            SdCard::Session session;
            n = fread(buf, 1, kChunk, f);
        }
        if (n == 0) break;
        mbedtls_sha256_update(&sha, buf, n);
        ok = esp_ota_write(ota, buf, n) == ESP_OK;
        vTaskDelay(1);  // let the idle task run: a 4 MB write in one go trips the watchdog
    }
    uint8_t digest[32];
    mbedtls_sha256_finish(&sha, digest);
    mbedtls_sha256_free(&sha);
    if (f != nullptr) {
        SdCard::Session session;
        fclose(f);
    }
    if (buf != nullptr) heap_caps_free(buf);
    ok = ok && Hex(digest, 32) == want;
    if (!ok) {
        esp_ota_abort(ota);
        ESP_LOGE(TAG, "rescue: copy failed or did not match its checksum");
        RecordRescue("copy failed or checksum mismatch");
        if (display != nullptr) display->ShowNotification("Rescue firmware is damaged", 10000);
        return;
    }
    if (esp_ota_end(ota) != ESP_OK || esp_ota_set_boot_partition(target) != ESP_OK) {
        ESP_LOGE(TAG, "rescue: image rejected");
        RecordRescue("image rejected");
        return;
    }
    ESP_LOGW(TAG, "rescue firmware installed; restarting");
    RecordRescue(std::string("installed into ") + target->label);
    vTaskDelay(pdMS_TO_TICKS(1000));
    esp_restart();
}
}  // namespace

void SdRescueAtBoot(Display*) {
    // Its own task with an internal-RAM stack (the SD driver needs one, and
    // the main task's stack is too small for this), a few seconds after boot.
    //
    // OFF by default (4 Dec 2026): in three tests the install from the card
    // panicked part-way (no serial log to say why). Settings "sd"/"rescue_on"
    // = "1" turns it back on for debugging with a USB console attached.
    // Until then a RESCUE file is only removed and noted in sd status.
    xTaskCreate([](void*) {
        vTaskDelay(pdMS_TO_TICKS(3000));
        bool on;
        {
            Settings settings("sd", false);
            on = settings.GetString("rescue_on") == "1";
        }
        if (on) {
            RunRescue();
        } else {
            for (const char* name : {"RESCUE", "RESCUE.TXT", "rescue", "rescue.txt"}) {
                if (SdCard::Get().Exists(name)) {
                    SdCard::Get().Remove(name);
                    RecordRescue("restore from card is turned off (rescue_on)");
                }
            }
        }
        vTaskDelete(nullptr);
    }, "sd_rescue_boot", 8192, nullptr, tskIDLE_PRIORITY + 2, nullptr);
}

void StartSdRescueSaver() {
    // An hour of healthy running first. A timer, so no task (and no
    // internal-RAM stack) sits waiting for the hour.
    static esp_timer_handle_t timer = nullptr;
    esp_timer_create_args_t args = {};
    args.callback = [](void*) {
        xTaskCreate([](void*) {
        const esp_partition_t* running = esp_ota_get_running_partition();
        esp_ota_img_states_t state = ESP_OTA_IMG_UNDEFINED;
        if (running != nullptr && esp_ota_get_state_partition(running, &state) == ESP_OK &&
            state == ESP_OTA_IMG_PENDING_VERIFY) {
            ESP_LOGW(TAG, "rescue copy skipped: this build is not confirmed yet");
        } else {
            const std::string err = SaveRescue();
            if (!err.empty()) ESP_LOGW(TAG, "rescue copy failed: %s", err.c_str());
        }
        vTaskDelete(nullptr);
        }, "sd_rescue", 6144, nullptr, tskIDLE_PRIORITY + 1, nullptr);  // internal-RAM stack
    };
    args.name = "sd_rescue";
    if (timer == nullptr && esp_timer_create(&args, &timer) == ESP_OK) {
        esp_timer_start_once(timer, 60ULL * 60 * 1000 * 1000);
    }
}

void RegisterSdTools(EspVideo* camera) {
    auto& mcp = McpServer::GetInstance();
    mcp.AddTool(
        "self.sd",
        "Bacon microSD card. op: status | list (path) | has (path) | delete (path) | "
        "fetch (url, path, size, sha256: download into the card in the background) | "
        "upload (path, url: POST a card file in the background) | job (progress of fetch/upload) | "
        "photo (name: capture and keep p/<name>.jpg) | format (confirm=\"erase\") | "
        "rescue_save | soul_key_get | soul_key_set (value). Paths are relative to the card.",
        PropertyList({
            Property("op", kPropertyTypeString),
            Property("path", kPropertyTypeString, std::string()),
            Property("url", kPropertyTypeString, std::string()),
            Property("sha256", kPropertyTypeString, std::string()),
            Property("name", kPropertyTypeString, std::string()),
            Property("confirm", kPropertyTypeString, std::string()),
            Property("value", kPropertyTypeString, std::string()),
            Property("size", kPropertyTypeInteger, 0, 0, 0x7fffffff),
        }),
        [camera](const PropertyList& props) -> ReturnValue {
            auto& sd = SdCard::Get();
            const std::string op = props["op"].value<std::string>();
            const std::string path = props["path"].value<std::string>();
            cJSON* root = nullptr;
            auto fail = [](const std::string& why) {
                cJSON* r = cJSON_CreateObject();
                cJSON_AddBoolToObject(r, "ok", false);
                cJSON_AddStringToObject(r, "error", why.c_str());
                return r;
            };
            auto okj = []() {
                cJSON* r = cJSON_CreateObject();
                cJSON_AddBoolToObject(r, "ok", true);
                return r;
            };
            if (op == "status") {
                cJSON* st = cJSON_Parse(sd.StatusJson().c_str());
                if (st == nullptr) st = cJSON_CreateObject();
                const esp_partition_t* running = esp_ota_get_running_partition();
                cJSON_AddStringToObject(st, "running", running != nullptr ? running->label : "?");
                Settings settings("sd", false);
                cJSON_AddStringToObject(st, "last_rescue", settings.GetString("rescue").c_str());
                return st;
            }
            if (op == "format") {
                if (props["confirm"].value<std::string>() != "erase") return fail("confirm must be \"erase\"");
                std::string why;
                return sd.Format(&why) ? okj() : fail(why);
            }
            if (op == "soul_key_get") {
                Settings settings("soul", false);
                root = okj();
                cJSON_AddStringToObject(root, "value", settings.GetString("key").c_str());
                return root;
            }
            if (op == "soul_key_set") {
                Settings settings("soul", true);
                settings.SetString("key", props["value"].value<std::string>());
                return okj();
            }
            if (op == "job") return JobJson();
            if (!sd.mounted()) return fail(sd.error().empty() ? "no card" : sd.error());
            if (op == "list") {
                std::vector<SdCard::Entry> entries;
                if (!sd.List(path.empty() ? "c" : path, &entries)) return fail("cannot list");
                root = okj();
                cJSON* arr = cJSON_AddArrayToObject(root, "entries");
                for (const auto& e : entries) {
                    cJSON* item = cJSON_CreateObject();
                    cJSON_AddStringToObject(item, "name", e.name.c_str());
                    cJSON_AddNumberToObject(item, "size", static_cast<double>(e.size));
                    if (e.dir) cJSON_AddBoolToObject(item, "dir", true);
                    cJSON_AddItemToArray(arr, item);
                }
                return root;
            }
            if (op == "has") {
                uint64_t size = 0;
                const bool exists = sd.Exists(path, &size);
                root = okj();
                cJSON_AddBoolToObject(root, "exists", exists);
                cJSON_AddNumberToObject(root, "size", static_cast<double>(size));
                return root;
            }
            if (op == "delete") return sd.Remove(path) ? okj() : fail("not deleted");
            if (op == "fetch" || op == "upload") {
                if (!SdCard::SafeRel(path)) return fail("bad path");
                Transfer t;
                t.url = props["url"].value<std::string>();
                t.path = path;
                t.sha256 = props["sha256"].value<std::string>();
                t.size = static_cast<size_t>(props["size"].value<int>());
                t.upload = op == "upload";
                if (t.url.empty()) return fail("url missing");
                std::string why;
                return StartTransfer(t, &why) ? okj() : fail(why);
            }
            if (op == "photo") {
                if (camera == nullptr) return fail("no camera");
                std::string name = props["name"].value<std::string>();
                if (name.empty()) name = "photo-" + std::to_string(esp_log_timestamp());
                const std::string rel = "p/" + name + ".jpg";
                if (!SdCard::SafeRel(rel)) return fail("bad name");
                if (!camera->Capture()) return fail("capture failed");
                uint8_t* jpeg = nullptr;
                size_t len = 0;
                if (!camera->EncodeJpeg(&jpeg, &len)) return fail("encode failed");
                const bool saved = sd.WriteFile(rel, jpeg, len);
                free(jpeg);
                if (!saved) return fail("write failed");
                root = okj();
                cJSON_AddStringToObject(root, "path", rel.c_str());
                cJSON_AddNumberToObject(root, "size", static_cast<double>(len));
                return root;
            }
            if (op == "rescue_save") {
                const std::string err = SaveRescue();
                return err.empty() ? okj() : fail(err);
            }
            return fail("unknown op");
        });
}
