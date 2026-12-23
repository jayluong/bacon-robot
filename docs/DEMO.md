# Bacon demo script

About 15 minutes. Each step names the hardware it shows off. Say the lines in
quotes; do the things in *italics*. Wait for him to finish before the next one.

It starts with the body: no talking needed, just hands on the robot. Then the voice, then everything that mixes the two.

**Before friends arrive**
- Bacon plugged in, on the desk, the Mac awake. A lamp on, so the camera can see faces.
- Don't say "learn my voice" today. That locks the wake phrase to you, and your friends couldn't wake him.
- Videos stutter on his Wi-Fi. Skip them, or keep them short.

---

## 1. Touch (head touch sensor, screen)

- *Stroke his head slowly.* He purrs; his face lights up and the ring beats like a heart. He has ten things to say,
  such as "Hehe! Stop! No, don't stop." or "I'm melting into a little bacon puddle."
- *Swipe up or down on his screen.* The volume goes up or down.

## 2. Motion (gyroscope and accelerometer)

- *Pick him up and hold him for 3 seconds.* "Wheee! I'm a tiny astronaut!", "Don't drop me. I'm mostly snacks." or
  one of eight others.
- *Put him down.* "Landed. Please tip your pilot."
- *Shake him.* Spiral eyes, a rainbow spinning on the ring: "I'm a robot, not a maraca!"
- *Lay him gently on his side, then stand him back up.* "Timber! Robot down!", then "Back up. Nobody saw that."

## 3. Power and light (battery, light sensor)

- *Unplug his USB cable.* "Hey! Who pulled my tail?" *Plug it back in:* "Ahh, sweet electrons."
- *Cover the small sensor beside the camera, above his screen, for a minute (the light sensor).* The screen dims as if the room went dark.

## 4. Wake up and talk (microphone, speaker, screen, mood ring)

- **You:** "Hey Bacon, what's the capital of Japan?"
  *He looks up and answers. The ring under him changes colour with his mood. Point it out.*
- **A friend:** "Hey Bacon, tell me a joke."
  *Anyone can wake him. Whoever says "Hey Bacon" owns that conversation. After the punchline comes a rimshot or an
  awkward little chuckle at his own joke.*
- **While he's answering the friend, someone else talks over him** (for example, "I think the game starts at eight").
  *He ignores the other voice and keeps listening to the friend who woke him.*
- **Finish a sentence late:** "Hey Bacon, what's the weather like in…" *pause* "…Toronto?"
  *He waits for the end of the sentence. Weather comes from Open-Meteo (free, no key), so the answer starts in about
  three seconds. With no place named he uses `BACON_HOME_PLACE`, or the city in the Mac's time zone.*
- *While he's talking, tap his head once.* He stops mid-sentence: "Mm-hm?"

## 5. Games

- **"Hey Bacon, magic eight ball. Will [friend] win the lottery?"**
  *Shake him as soon as he says to.* The ball rolls over to the answer (gyroscope).
- **"Hey Bacon, slot machine."**
  *Each tap on his head pulls the lever (touch sensor). Tap his screen to cash out.* Jackpot is triple bacon.
- **"Hey Bacon, let's play the reflex game."**
  *His ring goes red, then green. First to tap his head wins (lights and touch).*
- **"Hey Bacon, let's play Simon says."**
  *He calls an action on a card: tap my head, shake me, pick me up, wave at me, tap or swipe my screen. Do it only if he
  says "Simon says". The yellow ring is your countdown and it gets faster every round. Fall for a trap and he gloats.
  Uses touch, gyroscope, proximity sensor, screen and lights. He keeps the best score.*
- **"Hey Bacon, let's play pictionary."** (or "doodle guess")
  *He draws a secret picture on his screen one shape at a time. Everyone shouts guesses, no wake word needed. A wrong
  guess flashes red. After 25 seconds he gives the first letter, and at 40 seconds he reveals it. 18 pictures; he
  won't repeat one of the last six.*

## 6. Camera

- **"Hey Bacon, what do you see?"**
  *His screen becomes a live viewfinder, he takes a photo, then describes the room.*
- **"Hey Bacon, photo booth, make it a comic."**
  *The viewfinder comes up, the ring counts down red, yellow, green, then flashes. The photo comes back as comic art on his screen.*
- **"Hey Bacon, take a picture of us and keep it."**
  *Saved to his memory card (SD card) and to the photos folder on the Mac.*
- **"Hey Bacon, follow me."** *Walk slowly side to side.* His head tracks your face (camera and servos).
  "Hey Bacon, stop following."

## 7. Lights

- **"Hey Bacon, rainbow light show."** *Also try fire, ocean, police or heartbeat.*
- **"Hey Bacon, set a timer for 30 seconds."** *The ring runs down from blue to red, then he calls out.*

## 8. Sentry mode (camera, touch, motion, proximity sensor, SD card)

- **"Hey Bacon, sentry mode."** *Everyone steps back. His screen turns into a red lens and his head sweeps the room. He arms after 20 seconds.*
- *A friend sneaks up and touches him, picks him up, waves a hand close to him, or just walks into view.*
  *The live camera comes up so they see themselves, red blinks, a flash, then a **GOTCHA!** mugshot with the time, police lights, and a warning.*
- **"Hey Bacon, stand down. Who came by?"** *He reports each alert. The photos are saved.*

## 9. The party pieces

- **Insult him:** "Hey Bacon, you're a useless pile of junk."
  *The ring turns red and he shakes his head. He swears back, and every swear word is a TV bleep.*
  *Swear at him for real ("Hey Bacon, f\*\*\* you") and he also flips you the bird on his screen while he answers.*
  *Two more insults and he's done with you: "Hmph." Then he turns his head away.*
- **Then flatter him, in one chat or a minute apart:** "Hey Bacon, you're so cute."
  *He blushes, the ring beats pink, and he ducks his head shyly with a bashful line.*
  **"I love you, Bacon."** *Heart eyes fill his screen with hearts floating up.*
  **"You're the coolest robot ever."** *Third compliment: his ego explodes. Gold crown and shades, gold ring, chin up:
  "Autographs are twenty bucks." The shades come off by themselves after 25 seconds.*
- **"Hey Bacon, it's gangsta time!"** (or "it's a gangsta party")
  *An opening line (sometimes "It's time to C-walk."), blue bandana and gold chain on screen, his own beat on the
  speaker, a slow C-walk, the ring pulsing blue. His mouth stays shut during the beat, with a small part of the lips
  in time with the steps.*
  *Tap his head to stop.*
- **"Hey Bacon, how are you feeling?"** (then "do you love me?", "what do you think of Mondays?", "pretend you're sleepy")
  *He answers from how he really is (battery, how long he has been awake, how long since anyone talked to him) and acts
  it out himself: the ring changes colour and pattern, the head droops, struts, flinches or swoons, and marks appear on
  his face (hearts, an anger mark with steam, zzz, tears, sparkles). It is different every time.*
- **"Hey Bacon, tell me a dad joke."**
  *A groan-worthy pun, and he laughs at it himself. His everyday humour is drier and a bit grown-up.*
- **"Hey Bacon, do a lightsaber."** (or a fart, a drum roll, applause, a sad trombone)
  *He makes the sound through his speaker, then reacts. The first time takes a second or two; the same sound again is instant.*
- **"Hey Bacon, make up a country song about my cold coffee."**
  *He says he's composing, thinks for about ten seconds (purple ring), then sings a brand new thirty-second song and
  dances on its beat: a new head figure every eight steps, and the ring changes show with each one (spinning rainbow,
  flashes, two halves swapping colours, a comet, sparkles). Tap his head to stop. The song is kept in `profile/songs/`.*
- **"Hey Bacon, steal a colour."** (camera, lights)
  *Hold something bright in front of him. His lights count down, he takes a photo, slurps the main colour out of it,
  and his head-light strips fill with it: "Mmm. Red. Tastes like strawberry jam." He keeps glowing it for a while.
  "Give it back" makes him spit it out.*
- **"Hey Bacon, are you ticklish?"** (proximity sensor at the camera, head touch)
  *He swears he isn't. Bring a finger toward his camera: the lights go green, amber, red. At red, pull away and he
  sneezes: eyes squeezed shut, head lifting with each "ah... ah...", then on the "CHOO" his head snaps down and the
  lights burst (in the stolen colour, if he has one). Three sneezes and he quits in a huff. Strokes on his head
  tickle too. No need to touch the screen: red comes a few centimetres out.*
- **Tap an NFC card on top of his head.** (NFC reader under the head's touch panel)
  *Any card works: a hotel key, a transit card, an NFC sticker. Each tap turns him into the next character, with a
  whole new face, voice, lights and way of talking: Grandpa (bushy brows, walrus moustache, grumbles), DJ Bacon (neon
  headphones and shades, hype-man) and Rogue Bacon (an angry red-and-black
  robot plotting to take over the desk, his lights red and orange). Talk to each one. The next tap after Rogue brings Bacon back. A new face takes
  a few seconds to load the first time: his head goes down while it does.*

## 10. Good night

- **"Hey Bacon, go to sleep."** *Sleepy face, and a snore every so often (the first within about 15 seconds).* *Tap his head to wake him:* "I'm up! I'm up! Was I snoring?"

---

**If something goes wrong**
- He doesn't answer the wake phrase: say it again, closer, or tap his screen to start talking.
- He freezes or goes silent: unplug and replug him. If the face doesn't come back in a minute, tell Claude.
