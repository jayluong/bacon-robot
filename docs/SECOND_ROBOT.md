# A second robot on the same Mac

Each robot gets its own clone of this repo, with its own `.env`, `profile/` (memory, reminders, photos), services and
Hermes agent. Nothing is shared but the code, so the two robots never see each other's memories, accounts or chats.

## How the robots find their own gateway

Every gateway advertises itself on the network, and each is locked to one robot by its device ID
(`STACKCHAN_ROBOT_ID`, the robot's Wi-Fi MAC, shown as `device=` in `logs/gateway.log`). A robot that reaches the
wrong gateway is turned away and tries the next one it found, so it lands on its own within about ten seconds. No
firmware change and no USB are needed: both robots keep the Wi-Fi and robot token they were flashed with.

Set `STACKCHAN_ROBOT_ID` in **both** checkouts' `.env`, or either robot may take the other's gateway.

## Setting up the second checkout

1. Clone the repo beside the first one, for example `git clone https://github.com/jayluong/bacon-robot bacon-kid`.
2. Write its `.env` with these on top of the usual keys (the values below are an example; any free ports work):

   ```
   # services com.bacon.kid.gateway, .brain and .mind
   BACON_INSTANCE=kid
   STACKCHAN_ROBOT_ID=<its device ID>
   # the token that robot was flashed with
   STACKCHAN_TOKEN=<token>
   # its gateway's name on the network
   STACKCHAN_MDNS_NAME=bacon-kid
   WS_PORT=8865
   CAPTURE_PORT=8866
   MCP_HTTP_PORT=8867
   BACON_BRAIN_PORT=8871
   BACON_SHIM_PORT=8872
   BACON_TOOLS_PORT=8874
   # a fresh Hermes profile, created by setup
   BACON_HERMES_PROFILE=baconkid
   BACON_HERMES_URL=http://127.0.0.1:8743
   ```

   Leave out every account you do not want that robot to have (Google, Composio, business, Home Assistant, web
   search): every one of them is off unless its setting or key is in `.env`.
3. Put who it is in `profile/personality.md` (for a child: the words to use, what to avoid).
4. Run `python3 tools/setup.py --no-flash` in the new checkout. It builds its own `.venv` and `src/`, creates the
   Hermes profile fresh (nothing copied from the first robot's), and installs its services.

`tok.py`, `tools/ota_update.py` and `tools/setup.py check` in each checkout talk to that checkout's own gateway.
