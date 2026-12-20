# Trip Studio | Rohit's reusable edit desk

Open this entire extracted folder in Antigravity. Keep this root for future trips.
1. Paste prompts/01-setup.txt once. Review proposed installs. Read the resulting tools/status.md.
2. Drop originals into projects/BoysTrip/raw/videos and photos. Voice notes go into voice. Day or phone subfolders are fine. Either video or stills alone also works.
3. Add songs to assets/music by mood. Put short sounds in sfx, transparent PNG or SVG graphics in stickers, overlay clips in motion, licensed fonts in fonts and optional .cube files in luts. Add credits to assets/credits.csv. Empty folders are fine.
4. Watch styles/motion/Timing.mp4. Add examples you like to styles/clips, frames, captions or motion. Mark the details to borrow in styles/notes.csv. These examples never enter the final cut.
5. Paste prompts/02-edit.txt. Add personal instructions at the end. Everything in brief.md and cues.csv is optional. Use prompts/03-revise.txt for changes.
6. Next trip, run python tools/trip.py new Goa (or ask the agent to do it), then use the same prompt with Goa in place of BoysTrip. Shared assets stay in place. For trip-specific songs create projects/Goa/assets/music and prefer these over the shared tracks.

## Precise edits
Use seconds or HH:MM:SS.mmm. Source times refer to the original. Timeline times refer to the previous export or a requested position in the new cut. Example rows for cues.csv follow. Replace filenames with real paths relative to the project. Blank cells are intentional.

    source,raw/videos/car.mp4,12,19,keep,Keep the full joke and laugh
    source,raw/videos/car.mp4,20,25,exclude,Private conversation
    timeline,raw/photos/group.jpg,00:00:08,00:00:11,insert,Show everyone
    timeline,assets/music/drive/road.mp3,00:00:11,00:00:30,music,Align first chorus to arrival
    timeline,assets/stickers/arrow.svg,00:00:14,00:00:15,overlay,Point at the backpack

Shared assets paths start at the studio root if absent from the project. Identify Rohit or friends with a known clip and time in the brief if needed. Do not rely on guessed identities.

This is an agent-driven template. The Python helper scaffolds projects and probes media. Antigravity builds and executes the creative render using the setup and editing prompts. No applications, songs or personal footage are packaged.
