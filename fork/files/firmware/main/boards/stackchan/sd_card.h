// Bacon: the microSD card on the CoreS3.
//
// The card sits on the display's SPI bus, and its data-out line (MISO) is the
// same pin as the display's data/command line (GPIO 35). The two can never run
// at once: every card operation holds the display lock, waits for queued
// display transfers to finish, turns GPIO 35 into an input for the card, and
// hands it back as an output when done. Use SdCard::Session around any file
// access under SdCard::kRoot.
//
// Layout on the card (all names are ours; nothing else is touched):
//   /sd/c/<sha256 hex>     content cache: face sets, video frame files, blobs
//   /sd/p/<name>.jpg       photos kept on the robot
//   /sd/s/<name>           the robot's "soul" (encrypted profile backups)
//   /sd/r/fw.bin, fw.sha   rescue firmware (last known-good build)
//   /sd/RESCUE             present at boot: reinstall the rescue firmware
#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

#include <esp_lcd_panel_io.h>

class Display;

class SdCard {
public:
    static constexpr const char* kRoot = "/sd";

    struct Entry {
        std::string name;
        uint64_t size;
        bool dir;
    };

    // Holds the display and the shared pin for the card. Keep it short:
    // the face does not move while one is open.
    class Session {
    public:
        Session();
        ~Session();
        Session(const Session&) = delete;
        Session& operator=(const Session&) = delete;
    private:
        void* guard_ = nullptr;  // DisplayLockGuard*
    };

    static SdCard& Get();

    // Called once by the board after the display exists. Never formats.
    void Init(Display* display, esp_lcd_panel_io_handle_t io);

    bool mounted() const { return mounted_; }
    const std::string& error() const { return error_; }
    std::string StatusJson();

    // Erases the card and makes one FAT32 volume. Only on request.
    bool Format(std::string* error);

    // Paths are relative to kRoot ("c/abc..."); ".." is refused.
    bool Exists(const std::string& rel, uint64_t* size = nullptr);
    bool List(const std::string& rel, std::vector<Entry>* out);
    bool Remove(const std::string& rel);
    // Whole-file helpers that open their own sessions in chunks.
    bool WriteFile(const std::string& rel, const uint8_t* data, size_t len);
    uint8_t* ReadFile(const std::string& rel, size_t* len);  // PSRAM buffer, caller frees
    // Frees the oldest files in c/ until `need` bytes are free.
    void MakeRoom(uint64_t need);
    uint64_t FreeBytes();

    // Runs fn where the SD driver can work. The driver sends from the
    // calling task's stack, which must be in internal RAM: from a task whose
    // stack is in PSRAM (video, transfers) fn runs on a small helper task.
    // fn must open its own Session.
    void Call(const std::function<void()>& fn);

    std::string Full(const std::string& rel) const;
    static bool SafeRel(const std::string& rel);

private:
    SdCard() = default;
    bool MountLocked();
    void EnterLocked();
    void LeaveLocked();

    Display* display_ = nullptr;
    esp_lcd_panel_io_handle_t io_ = nullptr;
    void* card_ = nullptr;  // sdmmc_card_t*
    bool mounted_ = false;
    bool present_ = false;
    std::string error_;
    int depth_ = 0;
    void* worker_queue_ = nullptr;  // QueueHandle_t
    friend class Session;
};
