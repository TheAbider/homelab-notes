# Plex and ffmpeg

## When playback buffers

### Find out which side is slow before you change anything

- "Throttle - Going into sloth mode" in Plex's log means the server is ahead of the player.
- A send queue of megabytes toward the player (`tx_queue` in the container's `/proc/net/tcp`) means the network can't take it fast enough.
- `rwnd_limited` in `ss -tin`, run in the container's network namespace, means the player itself isn't keeping up.

### One stream over a lossy line gets a fraction of its speed

On satellite internet, far from the server, a speed test said 100 to 290 Mbit/s and a film of 20 still buffered. A speed test uses many connections to a server nearby. One long connection with CUBIC stayed at 9 Mbit/s. BBR in Plex's network namespace made about 75 out of it.

### Some TVs can't keep up with a high bitrate

The app on one TV gets about 80 Mbit/s at best. The opening of a film hides it, because its bitrate is low. Look at the bitrate per second before you blame the file.

### Streaming boxes have a limit per connection as well

On Wi-Fi, a SHIELD with Android 11 has a receive buffer of 2 MB. Over a long distance that's 60 to 85 Mbit/s, whatever the line can do. On Ethernet the buffer is three times as big.

## Conversions

### "Unable to find a working transcode profile"

Two causes with the same words. With HEVC encoding on, Plex fails on Dolby Vision profile 7. With it off, a 4K Dolby Vision file for a remote player had no way at all. For a film that stops, set that player to 1080p.

### A box can say it plays DTS-HD and then stay silent

Plex believes what the player reports. In the player's app, set Passthrough to Optical, uncheck DTS, close the app and start again. The server then converts the sound.

### LinuxServer's ffmpeg from 7.0 on needs a newer driver than 535

"Driver does not support the required nvenc API version". Look at `NVCODEC=` in the image's Dockerfile before you pull it. Pascal cards stop at driver 580.

## Audio and subtitles

- Plex picks a track in the account's language. For a foreign film, the only one there is can be the director's commentary.
- "Always show subtitles" takes the first full track in that language, and that can be the captions of the dub.
- A show's language settings only count for the owner's account. For another account you can choose per file, with that account's token.
- A language tag can be wrong, and so can "forced". Count the lines of a track before you call it signs only.
- After you replace a file under the same name, Plex may show the old tracks until you analyze the item.

## Smaller things

- "(WAN)" in Plex's request log only means "not the container's own network". What counts as local is the LAN Networks setting.
- A pre-roll needs "Enable Cinema Trailers" in each movie library, not only the path on the Extras page.
- If your files are named by TheTVDB's order, the library has to use that order too. With The Movie Database's order, thousands of episodes had the wrong title.

## ffmpeg and ffprobe

### `-count_packets` gives nothing at all for an empty stream

Not 0. I took "nothing" for "can't tell" and threw away good encodes, after the whole encode.

### Read what a check really prints

A decode check failed 63 of 65 episodes because of one line about repeated timestamps from the null output. The decoder had no complaint. I had already told somebody that their files were broken.

### SSIM compares the wrong frames when the start times differ

One file started its sound 7 ms before the picture, and good encodes scored 0.80 to 0.95. Lined up, one of them had 0.997. If two very different encoders get the same bad score, that's why. Seek by each file's own video timestamps and pair the frames in order (`setpts=N`).

### Compare sound as packets, not decoded

The AC-3 decoder fills silent bands with noise from a running counter. After the seam of a joined file that counter stands somewhere else, and everything "differs" with nothing wrong. `-c copy -f framehash` compares what's really in it. H.264 and H.265 pictures can be compared decoded.

### Read its output with `errors='replace'`

It prints a file's own tags in whatever encoding they were written. One file ended my converter at every run.

### ffsubsync likes the edge of its search range

It scores by a sum, and a smaller overlap can score higher. 94 of 734 files were moved by almost a minute. Score per overlapping frame, and act only on a peak that stands out.
