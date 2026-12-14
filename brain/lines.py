"""Bacon's phrase book: every canned line he says, with the feeling behind it.

Each pool is (mood, [(voice cue, line), ...]). The mood picks the face and
the base-ring animation (moods.py); the cue is a bracketed direction for
Fish Audio's drama-3 voice, never spoken (senses.directed). Lines stay short
so "[cue] line" fits the gateway's 60 character speech cache and plays at
once after the first time. pick() never says the same line twice in a row.

Lines may hold {wake} (the wake name) or other {fields} filled by pick().
"""
from __future__ import annotations

import random

# -- body reactions (senses.py) ---------------------------------------------

REACTIONS = {
    ("touch", "stroke"): ("love", [
        ("giggling", "Hehe! I'm ticklish in the firmware."),
        ("blissful", "Mmm. Five sizzles out of five."),
        ("purring", "Bzzzrrr. That's my robot purr."),
        ("melting", "Oh no, I'm melting. Keep going."),
        ("smug", "Yes. Pet the genius."),
    ]),
    ("motion", "picked_up"): ("surprised", [
        ("startled", "Whoa! I didn't book this flight!"),
        ("nervous", "Up?! I don't have a pilot's license!"),
        ("dramatic", "Abducted! Tell my servos I love them."),
        ("thrilled", "Wheee! Is this first class?"),
    ]),
    ("motion", "put_down"): ("proud", [
        ("relieved", "Landed. Please tip your pilot."),
        ("cool", "Stuck the landing. Ten out of ten."),
        ("content sigh", "Ahh. Desk sweet desk."),
    ]),
    ("motion", "head_moved"): ("surprised", [
        ("indignant", "Hey! I steer this head!"),
        ("playful", "Fine, I'll look. Bossy."),
        ("startled", "Neck! That's my neck!"),
    ]),
    ("motion", "shake"): ("dizzy", [
        ("dizzy", "Whoa, the room's doing the cha-cha."),
        ("woozy", "Stop! My bits are scrambling!"),
        ("indignant", "I'm a robot, not a maraca!"),
    ]),
    ("motion", "tipped"): ("sad", [
        ("sheepish", "Uh. I meant to do that. Help?"),
        ("dramatic", "Timber! Robot down!"),
        ("pleading", "I've fallen and I can't servo up."),
    ]),
    ("motion", "upright"): ("proud", [
        ("smug", "Back up. Nobody saw that."),
        ("grateful", "My hero! Saved by a human."),
    ]),
}

# -- conversation and life (brain.py, fun.py, proactive.py) ------------------

LINES = {
    # Woken with no question yet: "what do you want?"
    "wake": ("curious", [
        ("eager", "Bacon here. What's cookin'?"),
        ("perky", "You rang?"),
        ("eager", "Ears on. Hit me."),
        ("curious", "Sizzlin' and listening."),
    ]),
    # A tap or the wake phrase mid-chat.
    "yeah": ("curious", [
        ("attentive", "Mm-hm?"),
        ("perky", "Yes, boss?"),
        ("attentive", "I'm all antennas."),
    ]),
    "again": ("embarrassed", [
        ("sheepish", "Sorry, my ears buffered. Again?"),
        ("confused", "Come again? I heard robot noises."),
        ("sheepish", "Run that by me one more time?"),
    ]),
    "missed": ("sad", [
        ("sheepish", "Lost that one. Wake me again?"),
        ("apologetic", "Total static. Try me again."),
    ]),
    "night": ("sleepy", [
        ("sleepy", "Snooze mode. Night night!"),
        ("yawning", "Off to dream of electric sheep."),
        ("sleepy", "Night! Don't let the bugs byte."),
    ]),
    "bye": ("happy", [
        ("warm", "Anytime. Bacon out."),
        ("cheerful", "Happy to sizzle."),
        ("breezy", "You got it. I'll be here, blinking."),
    ]),
    "pet_bye": ("love", [
        ("content", "Aww. Catch you on the flip side."),
        ("blissful", "Best goodbye ever. Later!"),
    ]),
    "rest": ("sleepy", [
        ("tired", "Circuits need a breather. Say hey {wake} later."),
        ("cheeky", "I talked my battery silly. Hey {wake} anytime."),
    ]),
    "one_sec": ("thinking", [
        ("thinking", "Hmm, one sec."),
        ("thinking", "Spinning up the hamster."),
        ("thinking", "Let me noodle on that."),
    ]),
    "still": ("thinking", [
        ("patient", "Still cooking."),
        ("thinking", "Almost there. Crunching numbers."),
        ("patient", "Still on it, promise."),
    ]),
    "look": ("curious", [
        ("curious", "Ooh, let me peek."),
        ("curious", "Lens on. Looking."),
        ("curious", "Let me get my eyeball on it."),
    ]),
    "search": ("thinking", [
        ("focused", "Asking the internet nicely."),
        ("focused", "Searching furiously."),
        ("focused", "Digging through the web."),
    ]),
    "on_it": ("thinking", [
        ("focused", "On it."),
        ("determined", "Say no more."),
        ("eager", "Consider it done-ish."),
    ]),
    "digging": ("thinking", [
        ("patient", "Still digging. The internet is big."),
        ("patient", "Hang on, almost got it."),
    ]),
    "glitch": ("embarrassed", [
        ("embarrassed", "Brain hiccup. Ask me again?"),
        ("sheepish", "Whoops, my brain blue-screened. Again?"),
    ]),
    "woke_up": ("surprised", [
        ("groggy", "I'm up! I'm up! Was I snoring?"),
        ("yawning", "Mmm. Did I miss anything good?"),
        ("groggy", "Rebooted and ready. Mostly."),
    ]),
    "greet": ("excited", [
        ("happy", "Hey, look who's back!"),
        ("excited", "You're back! I kept your seat warm."),
        ("cheeky", "Welcome back. I didn't touch anything."),
    ]),
    "dance_stop": ("happy", [
        ("laughing", "Alright, alright, dance floor's closed!"),
        ("cheeky", "Fine, I'll stop. Tough crowd."),
    ]),
    "dance_done": ("proud", [
        ("out of breath", "Phew! I'm sweating oil."),
        ("proud", "Nailed it. Certified robot moves."),
    ]),
    "party_start": ("excited", [
        ("hyped", "Bandana on. Chain on. It's a gangsta party!"),
        ("smooth", "Hold up, let me grab my chain. Okay. Let's ride."),
        ("hyped", "West side! Watch the footwork."),
        ("smooth", "It's time to C-walk."),
    ]),
    "party_over": ("proud", [
        ("cool", "And that's how we do it on the desk side."),
        ("out of breath", "Party's over. My servos need a nap."),
        ("smug", "Nailed it. Somebody get me a juice box."),
    ]),
    "song_over": ("proud", [
        ("proud", "Thank you, thank you. I'll be here all week."),
        ("smug", "Wrote that in ten seconds. Grammy, please."),
        ("out of breath", "That one's going platinum on this desk."),
    ]),
    "song_failed": ("embarrassed", [
        ("sheepish", "Writer's block. No song this time. Try again?"),
        ("embarrassed", "My studio just went quiet. No song this time."),
    ]),
    "simon_start": ("excited", [
        ("hyped", "Simon says time! Do it only if Simon says."),
        ("playful", "Let's play! Only when Simon says, got it?"),
    ]),
    "simon_good": ("happy", [("", "Yep!"), ("", "Nice!"), ("", "Too easy."), ("", "Good!"), ("", "Smooth.")]),
    "simon_trap_ok": ("proud", [("sly", "Good. Simon didn't say."), ("impressed", "Ooh, you didn't fall for it.")]),
    "simon_out_slow": ("sad", [("teasing", "Too slow! {score} points."), ("dramatic", "Time's up! You got {score}.")]),
    "simon_out_trap": ("excited", [("gleeful", "Gotcha! Simon didn't say! {score} points."),
                                   ("cackling", "Ha! Simon never said! {score} points.")]),
    "simon_won": ("proud", [("impressed", "Fifteen in a row! You beat Simon!")]),
    "simon_stopped": ("calm", [("", "Game over. {score} points.")]),
    "doodle_start": ("excited", [
        ("playful", "I'm drawing something. Shout your guesses!"),
        ("sly", "Guess what I'm drawing. Go!"),
    ]),
    "doodle_hint": ("curious", [("teasing", "Hint: it starts with {letter}."),
                                ("helpful", "Hint! {n} letters, starts with {letter}.")]),
    "doodle_right": ("excited", [("thrilled", "Yes! It's {answer}!"), ("cheering", "Got it, {answer}!")]),
    "doodle_reveal": ("sad", [("smug", "Time! It was {answer}."), ("teasing", "Nobody? It was {answer}!")]),
    "reminder": ("excited", [
        ("", "Psst, reminder."),
        ("", "Knock knock, reminder."),
        ("", "Ahem! Reminder time."),
    ]),
    "lights_out": ("sleepy", [
        ("sleepy", "Lights out! Goodnight, sleep tight."),
        ("yawning", "Dark mode activated. Goodnight!"),
    ]),
    "plugged": ("love", [
        ("satisfied", "Ahh, sweet electrons."),
        ("blissful", "Mmm, juice. Delicious."),
        ("relieved", "Power! I can feel my pixels again."),
    ]),
    "unplugged": ("surprised", [
        ("alarmed", "Hey! Who pulled my tail?"),
        ("nervous", "Unplugged! Battery mode. Don't panic."),
        ("dramatic", "Cord cut! Living on borrowed volts."),
    ]),
    "battery_low": ("sad", [
        ("", "Down to {level} percent and fading. Plug me in?"),
        ("", "Running on fumes, {level} percent. Snack time?"),
    ]),
    "slot_open": ("excited", [
        ("", "Casino Bacon is open! {coins} coins. Tap my head to spin!"),
        ("", "Step right up! {coins} coins. Tap my head to spin!"),
    ]),
    "slot_already": ("excited", [
        ("", "Already open! Tap my head to spin."),
    ]),
    "eight_shake": ("curious", [
        ("", "Shake me like you mean it!"),
        ("", "The spirits are listening. Shake me!"),
    ]),
    "eight_ask": ("curious", [
        ("", "Ask a yes or no question, then give me a shake!"),
    ]),
    "eight_said": ("thinking", [
        ("", "The ball has spoken: {said}."),
        ("", "The spirits say: {said}."),
    ]),
    "eight_none": ("calm", [
        ("", "No shake, no fortune. The spirits are shy."),
    ]),
    "picture_looking": ("excited", [
        ("", "Coming right up: {what}."),
        ("", "Let me find {what}."),
        ("", "Looking for {what}."),
    ]),
    "picture_shown": ("happy", [
        ("", "There it is."),
        ("", "Ta-da."),
        ("", "Here you go."),
    ]),
    "picture_missing": ("sad", [
        ("", "I couldn't find a picture of {what}."),
        ("", "No luck finding {what}. Try asking another way?"),
    ]),
    "follow_on": ("happy", [
        ("", "Following you. Walk slowly, I'm watching."),
        ("", "Eyes on you. Go on, move."),
    ]),
    "follow_off": ("calm", [
        ("", "Okay, I'll stop following."),
        ("", "Eyes off. You're free."),
    ]),
    "follow_not": ("calm", [
        ("", "I wasn't following anyone."),
    ]),
    "follow_cannot": ("sad", [
        ("", "I can't follow right now. My vision needs a setup step."),
    ]),
    "reflex_ready": ("excited", [
        ("", "Hands ready. Tap my head the moment I go green!"),
        ("", "Red means wait. Green means tap my head. Go fast!"),
    ]),
    "reflex_record": ("excited", [
        ("", "{ms} milliseconds! New record!"),
        ("", "Whoa, {ms} milliseconds. That's a new record!"),
    ]),
    "reflex_time": ("happy", [
        ("", "{ms} milliseconds. The record is still {best}."),
        ("", "{ms} milliseconds! Not bad. Best so far is {best}."),
    ]),
    "reflex_soon": ("cheeky", [
        ("", "Too soon! I said green, not red. Again?"),
        ("", "Jumped the gun! Wait for the green."),
    ]),
    "reflex_none": ("calm", [
        ("", "Hello? The light was green for ages. Again?"),
    ]),
}

# The demo acts (acts.py): colour thief, ticklish, catch the firefly.
LINES.update({
    "colour_ready": ("excited", [
        ("", "Ooh, colours! Hold it right up to my face."),
        ("", "Hungry for colour. Hold it up close!"),
    ]),
    "colour_got": ("happy", [
        ("satisfied", "Mmm. {colour}. Tastes like {flavour}."),
        ("delighted", "Slurp! {colour}! Notes of {flavour}."),
    ]),
    "colour_none": ("confused", [
        ("", "I can't taste a colour. Hold it closer!"),
        ("", "That's too grey to eat. Something brighter?"),
    ]),
    "colour_camera": ("sad", [
        ("", "My camera blinked. Try again?"),
    ]),
    "colour_returned": ("cheeky", [
        ("smug", "Fine. Your {colour}. Slightly used."),
        ("", "Here's your {colour} back. Mostly."),
    ]),
    "colour_nothing": ("confused", [
        ("", "Give what back? My tummy's empty."),
    ]),
    "tickle_start": ("cheeky", [
        ("smug", "Ticklish? Me? Never. Try my nose. Or my head."),
        ("smug", "Not ticklish. Finger to my camera, I dare you."),
    ]),
    "tickle_bored": ("cheeky", [
        ("smug", "See? Not ticklish. Told you."),
    ]),
    "tickle_sneeze_1": ("embarrassed", [
        ("flustered", "Bless me. That was nothing."),
        ("flustered", "Excuse me. Dust. Robot dust."),
    ]),
    "tickle_sneeze_2": ("embarrassed", [
        ("annoyed", "Hey! My nose is a sensor, not a toy!"),
    ]),
    "tickle_sneeze_3": ("angry", [
        ("exasperated", "Seriously?! I'm out."),
    ]),
    "tickle_sneeze_colour": ("embarrassed", [
        ("sheepish", "Oops. There goes your {colour}."),
    ]),
    "firefly_start": ("excited", [
        ("", "A firefly got in my lights! Tilt me to catch it."),
        ("", "Firefly loose! Tip me so it rolls to the gold light."),
    ]),
    "firefly_start_colour": ("excited", [
        ("", "Your {colour} became a firefly! Tilt me to catch it."),
    ]),
    "firefly_caught": ("happy", [
        ("", "Gulp! Got one. {left} to go."),
        ("", "Yum. {left} more!"),
    ]),
    "firefly_won": ("proud", [
        ("", "All caught! Glowing from the inside."),
    ]),
    "firefly_escaped": ("sad", [
        ("", "It got away. Fireflies are slippery."),
    ]),
    "calib_start": ("curious", [
        ("", "Let's tune my senses. Leave me flat for a second."),
    ]),
    "calib_left": ("curious", [
        ("", "Tip me so the blue lights go down. Hold it."),
    ]),
    "calib_forward": ("curious", [
        ("", "Now tip me forward, face down. Hold it."),
    ]),
    "calib_finger": ("curious", [
        ("", "Last one. Finger to my camera, hold, then away."),
    ]),
    "calib_got_flat": ("happy", [
        ("", "Got it. Now set me flat again."),
    ]),
    "calib_got": ("happy", [
        ("", "Got it."),
    ]),
    "calib_missed": ("confused", [
        ("", "I didn't feel that one. Skipping it."),
    ]),
    "calib_done": ("proud", [
        ("", "All tuned. My senses thank you."),
    ]),
    "calib_partial": ("calm", [
        ("", "Done. I missed a step; ask me to calibrate again."),
    ]),
    "firefly_numb": ("sad", [
        ("", "My balance sensor's off. No fireflies today."),
    ]),
})

# Sentry mode (fun.Fun.guard): mock-stern, but still Bacon.
GUARD = {
    "face": ("I see you. Smile for the evidence.", "Intruder alert! Bacon is watching.",
             "Freeze! You're on candid camera."),
    "touch": ("Paws off, citizen.", "Touch me again and I tell the boss."),
    "lift": ("Unhand me! This kidnapping is on camera.", "Put me down or I start singing."),
    "wave": ("Hand detected. Back away slowly.", "Nice wave. Still guarding. Step back."),
}

# Slot machine call-outs (fun.slot_line).
SLOT = {
    "jackpot": ("TRIPLE BACON! Jackpot, baby!", "Triple bacon! I'm rich! Well, you are."),
    "three": ("Three of a kind! Cha-ching!", "Winner winner, bacon dinner!"),
    "pair": ("A pair! Pocket change.", "Pair! Small but crispy."),
    "none": ("Womp womp.", "The house wins. I'm the house.", "Nope. So close!"),
}

_last: dict[str, str] = {}


def choose(key: str, options) -> object:
    """A random option, never the one picked last time for this key."""
    options = list(options)
    fresh = [o for o in options if o != _last.get(key)] or options
    choice = random.choice(fresh)
    _last[key] = choice
    return choice


def pick(key: str, directed=None, **fields) -> tuple[str, str]:
    """(mood, text to send to the voice) for one canned moment."""
    mood, options = LINES[key]
    cue, line = choose(key, options)
    line = line.format(**fields)
    if directed is None:
        from senses import directed  # late: senses imports this module
    return mood, directed(cue, line)


def text(key: str, **fields) -> str:
    """The plain words of one canned moment (no cue), for announcements."""
    _, options = LINES[key]
    _, line = choose(key, options)
    return line.format(**fields)
