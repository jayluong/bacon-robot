#!/usr/bin/env python3
"""Run one service with project-local configuration. Never reads a home .env."""
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
SAFE_ENV = {'PATH', 'HOME', 'USER', 'TMPDIR', 'LANG', 'LC_ALL', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
            'SYSTEMROOT', 'DYLD_FALLBACK_LIBRARY_PATH', 'HF_HOME',
            # A container image sets these: models are inside it, and its file system may be read-only.
            'HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'PYTHONDONTWRITEBYTECODE', 'PYTHONUNBUFFERED'}
PREFIXES = ('BACON_', 'STACKCHAN_', 'MCP_HTTP_', 'VISION_', 'COMPOSIO_')
KEYS = {'ANTHROPIC_API_KEY', 'FISH_AUDIO_API_KEY', 'FIRECRAWL_API_KEY', 'GOOGLE_ACCESS_TOKEN',
        'GOOGLE_API_KEY', 'STRIPE_SECRET_KEY', 'GUMROAD_ACCESS_TOKEN', 'YOUTUBE_ACCESS_TOKEN', 'HOST', 'WS_PORT', 'CAPTURE_PORT',
        # A gateway that speaks the Anthropic Messages format (for example LiteLLM in front of local models).
        'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_MODEL', 'ANTHROPIC_DEFAULT_OPUS_MODEL',
        'ANTHROPIC_DEFAULT_SONNET_MODEL', 'ANTHROPIC_DEFAULT_HAIKU_MODEL', 'CLAUDE_CODE_ATTRIBUTION_HEADER',
        # Where the Claude sign-in lives when BACON_CLAUDE_LOGIN=1.
        'CLAUDE_CONFIG_DIR'}


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ''
    if mode not in ('gateway', 'brain', 'mind', 'doctor'):
        raise SystemExit('Usage: python tools/run.py gateway|brain|mind|doctor')
    # No interpolation: values cannot expand or import unrelated shell secrets.
    local = {k: v for k, v in dotenv_values(ROOT / '.env', interpolate=False).items() if v is not None}
    accepted = lambda key: key in KEYS or key.startswith(PREFIXES)
    env = {k: v for k, v in os.environ.items() if k in SAFE_ENV or accepted(k)}
    env.update({k: v for k, v in local.items() if accepted(k)})
    if mode == 'doctor':
        for key in ('STACKCHAN_TOKEN', 'ANTHROPIC_API_KEY', 'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'FISH_AUDIO_API_KEY', 'STACKCHAN_FISH_VOICE_OWNER'):
            print(key + (' configured' if env.get(key) else ' missing'))
        print('Upstream source ' + ('present' if (ROOT / 'src/gateway').is_dir() else 'missing'))
        return
    if mode == 'mind':
        raise SystemExit(mind(env))
    if len(env.get('STACKCHAN_TOKEN', '')) < 32:
        raise SystemExit('Create a strong device token with python tools/configure.py first.')
    # The agent needs one of: an API key, a gateway token, or the owner's Claude sign-in.
    if mode == 'brain' and not (env.get('ANTHROPIC_API_KEY') or env.get('ANTHROPIC_AUTH_TOKEN')
                                or env.get('BACON_CLAUDE_LOGIN') == '1'):
        raise SystemExit('Add ANTHROPIC_API_KEY, or ANTHROPIC_BASE_URL with ANTHROPIC_AUTH_TOKEN, '
                         'or BACON_CLAUDE_LOGIN=1 to .env for the agent.')
    # Voice engine: fish (the kit's default), elevenlabs, local (self-hosted voices, tts/openai_speech.py), edge-tts, or say (this Mac's own voice, no account).
    engine = env.get('BACON_TTS_ENGINE', 'fish')
    if mode == 'gateway' and engine == 'fish' and not all(env.get(k) for k in ('FISH_AUDIO_API_KEY', 'STACKCHAN_FISH_VOICE_OWNER')):
        raise SystemExit('Add your Fish API key and your own voice ID to .env, or set BACON_TTS_ENGINE.')
    if mode == 'gateway' and engine == 'local' and not (env.get('STACKCHAN_SPEECH_URL') and env.get('STACKCHAN_SPEECH_KEY')):
        raise SystemExit('Add STACKCHAN_SPEECH_URL and STACKCHAN_SPEECH_KEY (your self-hosted speech server) to .env.')
    if mode == 'gateway' and engine == 'elevenlabs' and not env.get('STACKCHAN_ELEVENLABS_KEY'):
        raise SystemExit('Add STACKCHAN_ELEVENLABS_KEY and STACKCHAN_ELEVEN_VOICE_OWNER to .env.')
    env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
    env['PYTHONPATH'] = str(ROOT / 'src/gateway')
    # A second robot's checkout on the same Mac sets its own ports in its .env (docs/SECOND_ROBOT.md).
    brain_url = f"http://127.0.0.1:{env.get('BACON_BRAIN_PORT', '8771')}"
    env.setdefault('BACON_GATEWAY_MCP', f"http://127.0.0.1:{env.get('MCP_HTTP_PORT', '8767')}/mcp")
    env.update({'STACKCHAN_TTS_ENGINE': engine, 'STACKCHAN_AUDIO_HOOK_MODE': 'wake',
                'STACKCHAN_AUDIO_HOOK_URL': f'{brain_url}/wake',
                'STACKCHAN_EVENTS_HOOK_URL': f'{brain_url}/event',
                'STACKCHAN_EARS_HOOK_URL': f'{brain_url}/utterance',
                'STACKCHAN_EARS': '1', 'STACKCHAN_EARS_MODEL': 'small.en', 'STACKCHAN_LISTEN_GATE': '1'})
    os.chdir(ROOT)
    command = [sys.executable, str(ROOT / 'brain/brain.py')] if mode == 'brain' else [str(Path(sys.executable).parent / 'stackchan-mcp'), 'serve', '--transport', 'streamable-http']
    if mode == 'brain' and env.get('ANTHROPIC_BASE_URL') and env.get('BACON_SHIM', '1') != '0':
        raise SystemExit(brain_behind_shim(command, env))
    if mode == 'gateway' and env.get('BACON_FRONT_PORT'):
        raise SystemExit(gateway_behind_front(command, env))
    os.execve(command[0], command, env)


def wait_for_port(port, why):
    """Wait, as long as it takes, for something on this machine to listen on a port."""
    told = False
    while True:
        try:
            socket.create_connection(('127.0.0.1', port), timeout=0.5).close()
            return
        except OSError:
            if not told:
                print(f'waiting for port {port} ({why})', flush=True)
                told = True
            time.sleep(2)


def gateway_behind_front(command, env):
    """A platform that gives an app one port: deploy/front.py listens on BACON_FRONT_PORT and
    passes the robot's WebSocket and its camera uploads on to the gateway's two ports."""
    front = subprocess.Popen([sys.executable, str(ROOT / 'deploy/front.py')], env=env)
    try:
        gateway = subprocess.Popen(command, env=env)
        signal.signal(signal.SIGTERM, lambda *_: gateway.terminate())
        while True:
            try:
                return gateway.wait()
            except KeyboardInterrupt:
                continue
    finally:
        front.terminate()


def mind(env):
    """Bacon's mind in a container: a Hermes gateway whose home is on the profile volume.
    (On the desk Mac the mind is the launchd service com.bacon.mind, tools/run-mind.sh.)
    Settings: ANTHROPIC_BASE_URL and ANTHROPIC_AUTH_TOKEN (the model gateway), BACON_HERMES_KEY
    and BACON_TOOLS_TOKEN (the same two values the brain container has)."""
    missing = [k for k in ('ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'BACON_HERMES_KEY', 'BACON_TOOLS_TOKEN') if not env.get(k)]
    if missing:
        return 'The mind needs these settings: ' + ', '.join(missing)
    home = Path(env.get('BACON_HERMES_HOME') or Path(env.get('BACON_PROFILE', str(ROOT / 'profile'))) / 'hermes')
    home.mkdir(parents=True, exist_ok=True)
    tools_port = int(env.get('BACON_TOOLS_PORT', '8774'))
    api_port = int(env.get('BACON_HERMES_PORT', '8643'))
    # Persona, model and tool list are written fresh at every start, so a new image brings them along.
    # Hermes ties its program to the data root it was installed with (/opt/hermes in the image), so
    # his own home is a profile of that root, and the profile folder is a link to the volume.
    root = Path(env.get('BACON_HERMES_ROOT', '/opt/hermes'))
    link = root / 'profiles' / 'bacon'
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.is_symlink() and not link.exists():
        link.symlink_to(home)
    setup = subprocess.run([sys.executable, str(ROOT / 'tools/hermes_setup.py'), '--home', str(home), '--from-env',
                            '--api-port', str(api_port),
                            '--tools-url', f'http://127.0.0.1:{tools_port}/mcp'], env={**os.environ, **env})
    if setup.returncode:
        return setup.returncode
    # Hermes parks the body's tool server if it cannot reach it at startup, and Bacon then has no body.
    wait_for_port(tools_port, "the brain's tool server")
    run = {**env, 'HERMES_HOME': str(root), 'HOME': str(root), 'PYTHONDONTWRITEBYTECODE': '1', 'API_SERVER_ENABLED': 'true',
           'API_SERVER_HOST': env.get('BACON_HERMES_HOST', '127.0.0.1'), 'API_SERVER_PORT': str(api_port),
           'API_SERVER_KEY': env['BACON_HERMES_KEY'], 'BACON_LITELLM_KEY': env['ANTHROPIC_AUTH_TOKEN']}
    hermes = env.get('BACON_HERMES_BIN', 'hermes')
    os.execvpe(hermes, [hermes, '-p', 'bacon', 'gateway', 'run'], run)


def brain_behind_shim(command, env):
    """Local model servers reject the system messages the agent sends mid-conversation.
    Start the loopback adapter (tools/anthropic_shim.py), point the agent at it, and
    stop it when the brain exits. BACON_SHIM=0 talks to the gateway directly."""
    port = int(env.get('BACON_SHIM_PORT', '8772'))
    shim = subprocess.Popen([sys.executable, str(ROOT / 'tools/anthropic_shim.py'), str(port)],
                            env={**env, 'UPSTREAM': env['ANTHROPIC_BASE_URL']})
    try:
        for _ in range(50):
            if shim.poll() is not None:
                raise SystemExit(f'The gateway adapter could not start on port {port}. Is another brain running?')
            try:
                socket.create_connection(('127.0.0.1', port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        brain = subprocess.Popen(command, env={**env, 'BACON_LITELLM_URL': env['ANTHROPIC_BASE_URL'],
                                               'ANTHROPIC_BASE_URL': f'http://127.0.0.1:{port}'})
        # Ctrl+C reaches the brain through the terminal; a plain kill of this launcher must reach it too.
        signal.signal(signal.SIGTERM, lambda *_: brain.terminate())
        while True:
            try:
                return brain.wait()
            except KeyboardInterrupt:
                continue  # the brain got the same Ctrl+C; wait for it to finish
    finally:
        shim.terminate()


if __name__ == '__main__':
    main()
