// Bacon: what the robot does with its microSD card (see sd_card.h).
//
//   self.sd                one MCP tool, `op` picks the action (status, list,
//                          has, delete, fetch, upload, job, photo, format,
//                          rescue_save, soul_key_get, soul_key_set)
//   SdRescueAtBoot         reinstalls r/fw.bin when /sd/RESCUE exists
//   StartSdRescueSaver     after an hour of healthy running, keeps a copy of
//                          this firmware as r/fw.bin (the rescue copy)
#pragma once

class Display;
class EspVideo;

void RegisterSdTools(EspVideo* camera);
void SdRescueAtBoot(Display* display);
void StartSdRescueSaver();
